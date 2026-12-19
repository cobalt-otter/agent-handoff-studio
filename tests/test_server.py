"""Local API acceptance without a browser, credentials or network access."""
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from studio.server import LocalServer
from studio.example import create


class LoopbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = LocalServer()
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=1)

    def request(self, path, body=None, extra=None):
        connection = HTTPConnection(self.server.host, timeout=10)
        headers = {"X-Studio-Token": self.server.token, "Origin": self.server.origin,
                   "Content-Type": "application/json"}
        headers.update(extra or {})
        try:
            if body is None:
                connection.request("GET", path, headers=headers)
            else:
                connection.request("POST", path, body=json.dumps(body), headers=headers)
            response = connection.getresponse()
            raw = response.read()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertIn("frame-ancestors 'none'", response.getheader("Content-Security-Policy"))
            self.assertNotIn(self.server.token.encode(), raw)
            return response.status, json.loads(raw) if body is not None else raw
        finally:
            connection.close()

    def test_busy_port_suggests_automatic_selection_without_a_session_url(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        import sys
        from studio import __main__ as cli

        args = ["studio", "serve", "--port", str(self.server.server_port)]
        output, error = StringIO(), StringIO()
        with patch.object(sys, "argv", args), redirect_stdout(output), redirect_stderr(error):
            self.assertEqual(cli.main(), 2)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("--port 0", error.getvalue())
        self.assertIn("in use", error.getvalue())
        self.assertNotIn("output folder", error.getvalue())

    def test_no_external_origins_no_directory_serving(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        for path in ("/", "/index.html", "/style.css", "/app.js", "/messages.js", "/guide.html"):
            self.assertEqual(self.request(path)[0], 200)
        for path in ("/report.json", "/../workflow.py", "/api/scan", "/%2e%2e/repo.py", "/.git/config"):
            self.assertEqual(self.request(path)[0], 404)
        for extra in ({"Origin": "null"}, {"Origin": "http://localhost:9000"},
                      {"Host": "example.invalid"}, {"X-Studio-Token": "wrong"}):
            self.assertEqual(self.request("/api/demo", {}, extra)[0], 403)
        self.assertEqual(self.request("/api/demo", {}, {"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.request("/api/demo", {"out": "example"})[0], 400)
        self.assertEqual(self.request("/api/execute", {})[0], 404)
        with self.server.lock:
            self.assertEqual(self.request("/api/demo", {})[0], 409)

    def test_exercise_two_sessions_and_replay_protection(self):
        def call(name, status=200, **payload):
            code, value = self.request("/api/" + name, payload)
            self.assertEqual(code, status, value)
            return value
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            with patch("studio.server.example.create", side_effect=lambda: create(root / "trial")):
                demo = call("demo")
            args = dict(source=demo["source"], receiver=demo["receiver"])
            first = call("scan", **args)
            second = call("scan", **args)
            call("preview", 400, scan_id=first["scan_id"], paths=["dist/model.txt"])
            call("preview", 400, scan_id=second["scan_id"], paths=[".env.practice"])
            preview = call("preview", scan_id=second["scan_id"], paths=["dist/model.txt"])
            call("pack", 400, preview_id=preview["preview_id"], out=demo["receiver"])
            packed = call("pack", preview_id=preview["preview_id"], out=demo["out"])
            call("pack", 400, preview_id=preview["preview_id"], out=str(root / "again"))
            result = call("verify", package=packed["package"], receiver=demo["receiver"],
                          digest=packed["digest"], out="")
            self.assertEqual(result["verdict"], "DRIFT")
            self.assertEqual(result["counts"], {"different": 1})


class ConsoleTests(unittest.TestCase):
    def test_ascii_only_terminal_still_prints_one_usable_local_url(self):
        from contextlib import redirect_stdout
        from io import BytesIO, TextIOWrapper
        from studio.server import serve
        output = TextIOWrapper(BytesIO(), encoding="ascii", errors="strict")
        self.addCleanup(output.close)
        with patch("studio.server.LocalServer") as fake, redirect_stdout(output):
            server = fake.return_value.__enter__.return_value
            server.origin = "http://127.0.0.1:12345"
            server.token = "synthetic"
            serve()
        server.serve_forever.assert_called_once()
        banner, url = output.buffer.getvalue().decode("ascii").splitlines()
        self.assertIn("Ctrl+C", banner)
        self.assertEqual(url, "http://127.0.0.1:12345/#synthetic")
