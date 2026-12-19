"""Actionable CLI errors should identify the field without exposing local paths."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from studio import example
from tools import build


class OperatorErrors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        example.create(self.root / "pair")
        self.app = self.root / "app.pyz"
        self.app.write_bytes(build.application())

    def failure(self, *args):
        result = subprocess.run([sys.executable, "-I", "-B", self.app, *args], cwd=self.root,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(result.stdout)
        self.assertNotIn(str(self.root), result.stderr)
        self.assertNotIn("absent-input", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def test_source_and_receiver_are_distinguished(self):
        self.assertIn("Source workspace", self.failure("scan", "absent-input"))
        self.assertIn("Receiver workspace", self.failure("scan", "pair/source", "--receiver", "absent-input"))
        self.assertIn("Receiver workspace", self.failure("preview", "pair/source", "--pick", "dist/model.txt",
                                                         "--receiver", "pair/receiver/dist"))

    def test_missing_zip_is_reported_before_the_receiver_is_inspected(self):
        error = self.failure("verify", "absent-input.zip", "--receiver", "absent-input")
        self.assertIn("handoff.zip", error)
        self.assertNotIn("output folder", error)

    def test_invalid_port_explains_range_before_startup(self):
        for port in ("-1", "65536"):
            with self.subTest(port=port):
                error = self.failure("serve", "--port", port)
                self.assertIn("--port", error)
                self.assertIn("65535", error)
                self.assertNotIn("output folder", error)
