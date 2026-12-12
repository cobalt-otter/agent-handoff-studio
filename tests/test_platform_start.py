"""Synthetic platform gates, including the isolated zipapp entry point."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from studio import __main__ as cli, __version__, sandbox
from studio.errors import StudioError
from tools import build


class PlatformStartTests(unittest.TestCase):
    def assert_refused(self, *args):
        output, error = StringIO(), StringIO()
        server = Mock()
        with patch.object(sys, "argv", ["studio", *args]), patch.object(cli, "run") as run, \
                patch.dict(sys.modules, {"studio.server": server}), \
                redirect_stdout(output), redirect_stderr(error):
            status = cli.main()
        server.serve.assert_not_called()
        run.assert_not_called()
        self.assertEqual(status, 2)
        self.assertEqual(output.getvalue(), "")
        for fragment in ("macOS", "Linux", "O_NOFOLLOW", "请"):
            self.assertIn(fragment, error.getvalue())
        return error.getvalue()

    def test_simulated_windows_refuses_every_operation_before_dispatch(self):
        commands = ((), ("serve",), ("serve", "--open"), ("demo", "--out", "new"),
                    ("scan", "source"), ("preview", "source", "--pick", "dist/file"),
                    ("pack", "source", "--pick", "dist/file", "--out", "new"),
                    ("verify", "handoff.zip", "--receiver", "dst", "--out", "new"),
                    ("audit", "report"), ("bundle", "source", "local.bundle"))
        for args in commands:
            with self.subTest(args=args), patch.object(sys, "platform", "win32"):
                message = self.assert_refused(*args)
                self.assertIn("Native Windows", message)
                self.assertIn("原生 Windows", message)

    @unittest.skipUnless(sys.platform in ("darwin", "linux"), "POSIX descriptor checks")
    def test_missing_file_guards_stop_startup_and_direct_access(self):
        missing = (("O_NOFOLLOW", 0), ("O_DIRECTORY", 0), ("O_NONBLOCK", 0),
                   ("supports_dir_fd", os.supports_dir_fd - {os.open}),
                   ("supports_dir_fd", os.supports_dir_fd - {os.stat}),
                   ("supports_dir_fd", os.supports_dir_fd - {os.mkdir}),
                   ("supports_follow_symlinks", os.supports_follow_symlinks - {os.stat}),
                   ("supports_fd", os.supports_fd - {os.scandir}))
        for feature, value in missing:
            with self.subTest(feature=feature), patch.object(os, feature, value):
                self.assert_refused("serve", "--open")
                with self.assertRaises(StudioError):
                    sandbox.local_path(".")
                with self.assertRaises(StudioError), sandbox.directory(Path("/")):
                    self.fail("opened directory without required guards")

    def test_isolated_zipapp_simulated_windows_allows_help_and_version(self):
        # Drop the POSIX-only constants before importing any Studio module.
        program = """
import os, runpy, sys
# Resolve host CLI dependencies first. On 3.15, argparse lazily imports
# shutil, whose Windows branch needs a real _winapi module.
import argparse, shutil
sys.platform = "win32"
for name in ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK"):
    if hasattr(os, name):
        delattr(os, name)
sys.modules["studio.server"] = None
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / "交接 studio.pyz"
            app.write_bytes(build.application())
            for args, expected in ((("--help",), "serve"), (("serve", "--help"), "--open"),
                                   (("--version",), __version__), ((), None)):
                with self.subTest(args=args):
                    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c",
                                             program, str(app), *args], cwd=folder,
                                            capture_output=True, encoding="utf-8", timeout=10)
                    if expected is None:
                        self.assertEqual(result.returncode, 2, result.stderr)
                        self.assertIn("原生 Windows", result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn(expected, result.stdout)
            self.assertEqual(list(Path(folder).iterdir()), [app])
