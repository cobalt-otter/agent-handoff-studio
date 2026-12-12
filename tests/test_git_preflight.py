"""A missing Git executable must leave the practice destination free for retry."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from studio import example
from studio.errors import StudioError
from tools import build


@unittest.skipUnless(sys.platform in ("darwin", "linux"), "POSIX practice pair")
class GitPreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "demo.pyz"
        self.app.write_bytes(build.application())

    def invoke(self, *args, path=""):
        env = {"PATH": path, "HOME": str(self.root), "TMPDIR": str(self.root),
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": ""}
        return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *args], cwd=self.root,
                              env=env, capture_output=True, timeout=30)

    def test_cli_demo_can_retry_same_destination_after_git_is_restored(self):
        command = [self.app, "demo", "--out", "practice"]
        failed = self.invoke(*command)
        self.assertEqual(failed.returncode, 2)
        self.assertIn(b"Install Git", failed.stderr)
        self.assertFalse((self.root / "practice").exists())
        retry = self.invoke(*command, path=os.environ.get("PATH", os.defpath))
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertTrue((self.root / "practice" / "receiver" / ".git").is_dir())

    def test_ui_example_reserves_no_temporary_folder_for_unusable_git(self):
        with patch.object(example.tempfile, "gettempdir", return_value=str(self.root)):
            for git in (None, "relative/git"):
                with self.subTest(git=git), patch.object(example.shutil, "which", return_value=git):
                    with self.assertRaisesRegex(StudioError, "Install Git"):
                        example.create()
                    self.assertEqual(list(self.root.iterdir()), [self.app])

    def test_probe_explains_how_to_restore_git_without_printing_paths(self):
        probe = build.ROOT / "tools" / "verify_posix.py"
        failed = self.invoke(probe, "--pyz", self.app)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(failed.stderr, b"")
        self.assertNotIn(b"/", failed.stdout)
        evidence = json.loads(failed.stdout)
        self.assertFalse(evidence["ok"])
        self.assertEqual(evidence["stage"], "git")
        self.assertIn("Install Git 2.39+", evidence["error"])
        self.assertIn("PATH", evidence["error"])
