"""Exercise the shipped offline verification command without a source tree or port."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools import build


@unittest.skipUnless(sys.platform in ("darwin", "linux"), "POSIX probe")
class PortableProbeTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.cwd = Path(scratch.name).resolve()
        self.release = Path("portable 交接")
        build.build(self.cwd / self.release, False, directory_only=True)

    def probe(self, expected, *args):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", self.release / "tools/verify_posix.py", *args],
            cwd=self.cwd, timeout=90, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stdout)
        self.assertEqual(result.stderr, b"")
        self.assertNotIn(b"/", result.stdout)
        return json.loads(result.stdout)

    def test_release_requires_explicit_regular_zipapp(self):
        self.assertIn("--pyz", self.probe(1)["error"])
        (self.cwd / "alias.pyz").symlink_to(self.release / build.APP)
        self.assertFalse(self.probe(1, "--pyz", "alias.pyz")["ok"])

    def test_relative_zipapp_proves_expected_drift(self):
        app = self.release / build.APP
        evidence = self.probe(0, "--pyz", app)
        self.assertTrue(evidence["ok"])
        self.assertEqual(evidence["pyz_sha256"], sha256((self.cwd / app).read_bytes()).hexdigest())
        self.assertEqual(evidence["verdict"], "DRIFT")
        self.assertEqual(evidence["receiver"], {"match": 1, "different": 1, "missing": 1})
        self.assertIsNone(evidence["served"])
