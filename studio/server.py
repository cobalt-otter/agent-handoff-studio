"""Token-protected single-operator loopback UI. No remote or static file roots."""
import errno
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import pkgutil
import secrets
import threading

from . import example, workflow
from .errors import StudioError

_ASSETS = {"index.html": "text/html", "style.css": "text/css", "app.js": "text/javascript",
           "messages.js": "text/javascript", "guide.html": "text/html"}
_ROUTES = {"scan": ("source", "receiver"), "preview": ("scan_id", "paths"),
           "pack": ("preview_id", "out"), "verify": ("package", "receiver", "digest", "out"),
           "demo": ()}


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, port=0):
        self.token = secrets.token_urlsafe(32)
        self.studio = workflow.Studio()
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", port), Handler)
        self.host = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.host

    def server_bind(self):
        # Avoid the hostname lookups of HTTPServer.server_bind.
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address

    def get_request(self):
        socket, address = super().get_request()
        socket.settimeout(12)
        return socket, address


class Handler(BaseHTTPRequestHandler):
    server_version = "HandoffStudio"
    sys_version = ""

    def log_message(self, *args):
        pass

    def respond(self, status, body, mime="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=True).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; "
                         "base-uri 'none'; form-action 'none'; object-src 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get_all("Host") != [self.server.host]:
            return self.respond(403, {"error": "Invalid local host."})
        name = "index.html" if self.path == "/" else self.path[1:]
        if name not in _ASSETS:
            return self.respond(404, {"error": "Unknown static resource."})
        self.respond(200, pkgutil.get_data("studio", "static/" + name), _ASSETS[name])

    def do_POST(self):
        header = self.headers.get("X-Studio-Token", "")
        if (self.headers.get_all("Host") != [self.server.host]
                or self.headers.get_all("Origin") != [self.server.origin]
                or not hmac.compare_digest(header.encode(), self.server.token.encode())):
            return self.respond(403, {"error": "Reopen the complete local URL from this launch."})
        action = self.path.removeprefix("/api/")
        if not self.path.startswith("/api/") or action not in _ROUTES:
            return self.respond(404, {"error": "Unknown operation."})
        if (self.headers.get_content_type() != "application/json"
                or "Transfer-Encoding" in self.headers
                or len(self.headers.get_all("Content-Length", [])) != 1):
            return self.respond(400, {"error": "Expected one JSON request."})
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 1024 * 1024:
                raise ValueError
            args = json.loads(self.rfile.read(size).decode("utf-8"))
            if (not isinstance(args, dict) or set(args) != set(_ROUTES[action])
                    or any(type(v) is not (list if k == "paths" else str) for k, v in args.items())):
                raise ValueError
        except (ValueError, RecursionError):
            return self.respond(400, {"error": "Invalid request. Refresh and retry."})
        routes = {"scan": self.server.studio.scan, "preview": self.server.studio.preview,
                  "pack": self.server.studio.pack, "verify": workflow.verify, "demo": example.create}
        if not self.server.lock.acquire(blocking=False):
            return self.respond(409, {"error": "A local operation is in progress. Wait and retry."})
        try:
            result = routes[action](**args)
        except StudioError as exc:
            return self.respond(400, {"error": str(exc)})
        except (OSError, ValueError, RuntimeError, OverflowError):
            return self.respond(400, {"error": "Check local paths, permissions and free space. Use a new output folder."})
        finally:
            self.server.lock.release()
        self.respond(200, result)


def serve(port=0, launch=False):
    if not 0 <= port <= 65535:
        raise StudioError("Use --port 0 for automatic selection or a port from 1 to 65535.")
    try:
        listener = LocalServer(port)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            raise StudioError("Local port already in use. Retry with --port 0 or choose another port.") from exc
        raise StudioError("Cannot listen on 127.0.0.1. Check local permissions and try --port 0.") from exc
    with listener as server:
        url = server.origin + "/#" + server.token
        try:
            print("Agent Handoff Studio · 仅本机 / Local only · Ctrl+C 停止 / Stop", flush=True)
        except UnicodeEncodeError:
            print("Agent Handoff Studio - Local only - Ctrl+C to stop", flush=True)
        print(url, flush=True)
        if launch:
            import webbrowser
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
