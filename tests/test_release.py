"""Release-profile checks run against artifacts compiled from this checkout only."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

from studio import __version__, example, workflow
from studio.errors import StudioError
from studio.sandbox import local_path
from tools import build


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def test_reproducible_release_and_links(self):
        first = self.root / "build one"
        second = self.root / "build two"
        build.build(first, False)
        build.build(second, False)
        self.assertEqual((first / "SHA256SUMS").read_bytes(), (second / "SHA256SUMS").read_bytes())
        for row in (first / "SHA256SUMS").read_text().splitlines():
            digest, name = row.split("  ")
            self.assertEqual(hashlib.sha256((first / name).read_bytes()).hexdigest(), digest)
        for doc in first.rglob("*.md"):
            for link in re.findall(r"\]\(([^)]+)\)", doc.read_text(encoding="utf8")):
                if not link.startswith("https://"):
                    self.assertTrue((doc.parent / link.split("#")[0]).is_file(), link)
        with ZipFile(first / f"agent-handoff-studio-{__version__}.zip") as z:
            self.assertIsNone(z.testzip())
            prefix = "agent-handoff-studio/"
            self.assertTrue(z.getinfo(prefix + build.START).external_attr >> 16 & 0o111)
            self.assertIn(prefix + "guide.html", z.namelist())
            self.assertIn(prefix + "style.css", z.namelist())
            for name in ("LICENSE", "NOTICE.md", "examples/path-map.json", "tools/verify_posix.py"):
                self.assertEqual(z.read(prefix + name), (build.ROOT / name).read_bytes())
            self.assertTrue(all(n.startswith(prefix) and ".." not in n for n in z.namelist()))
        with self.assertRaises(FileExistsError):
            build.build(first, False)

    def test_directory_only_license_and_reviewed_program_contents(self):
        out = self.root / "portable 工作台"
        build.build(out, False, directory_only=True)
        self.assertFalse(list(out.glob("*.zip")))
        self.assertTrue((out / "tools/verify_posix.py").is_file())
        self.assertTrue((out / "examples/path-map.json").is_file())
        with ZipFile(out / build.APP) as app:
            for name in ("LICENSE", "NOTICE.md"):
                self.assertEqual(app.read(name), (build.ROOT / name).read_bytes())
                self.assertEqual(app.read(name), (out / name).read_bytes())
            self.assertIn(b"MIT License", app.read("LICENSE"))
            self.assertTrue(all(item.compress_type == ZIP_STORED for item in app.infolist()))
            self.assertEqual(set(app.namelist()), {"__main__.py", "LICENSE", "NOTICE.md"}
                             | {"studio/" + m + ".py" for m in build.MODULES}
                             | {"studio/static/" + f for f in build.STATIC})

    def test_build_ignores_unrelated_scripts_and_refuses_linked_inputs(self):
        import shutil
        snapshot = self.root / "source"
        from io import BytesIO
        with ZipFile(BytesIO(build.application())) as app:
            for name in app.namelist():
                if name != "__main__.py":
                    (snapshot / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(build.ROOT / name, snapshot / name)
        expected = build.application()
        with patch.object(build, "ROOT", snapshot):
            (snapshot / "studio/private-draft.py").write_bytes(b"synthetic")
            (snapshot / "studio/static/scratch.js").write_bytes(b"synthetic")
            self.assertEqual(build.application(), expected)
            (snapshot / "NOTICE.md").rename(snapshot / "saved-notice")
            (snapshot / "NOTICE.md").symlink_to("saved-notice")
            with self.assertRaisesRegex(ValueError, "links"):
                build.application()

    def test_zipapp_boots_with_zlib_import_disabled(self):
        artifact = self.root / "app.pyz"
        artifact.write_bytes(build.application())
        script = ("import runpy, sys; sys.modules['zlib'] = None; sys.argv.pop(0); "
                  "runpy.run_path(sys.argv[0], run_name='__main__')")
        result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(artifact),
                                 "demo", "--out", "no-compressor"], timeout=20,
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(Path(json.loads(result.stdout)["source"]).is_dir())

    def test_standalone_cli_exercise_in_unrelated_directory(self):
        out = self.root / "binaries"
        build.build(out, True)
        def call(*args):
            result = subprocess.run([sys.executable, "-I", str(out / build.APP), *args],
                                    cwd=self.root, timeout=20, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        demo = call("demo", "--out", "practice")
        send = call("pack", demo["source"], "--pick", "checks/render.txt", "--out", demo["out"])
        self.assertEqual(call("audit", demo["out"])["state"], "COMPLETE")
        accepted = call("verify", send["package"], "--receiver", demo["receiver"],
                        "--digest", send["digest"])
        self.assertEqual(accepted["verdict"], "MATCH")

    def test_failed_review_identifies_local_choice_without_disclosing_bytes(self):
        pair = example.create(self.root / "pair")
        source = Path(pair["source"])
        (source / "dist" / "trace.txt").write_bytes(b"BUILD_PASSWORD=synthetic-marker")
        app = workflow.Studio()
        scan = app.scan(source)
        with self.assertRaises(StudioError) as caught:
            app.preview(scan["scan_id"], ["checks/render.txt", "dist/trace.txt"])
        self.assertIn("dist/trace.txt", str(caught.exception))
        self.assertNotIn("synthetic-marker", str(caught.exception))
        self.assertIsNone(app.preview_id)
        self.assertFalse(Path(pair["out"]).exists())

    def test_platform_policy_only(self):
        with patch("studio.sandbox.sys.platform", "win32"):
            with self.assertRaises(StudioError):
                local_path(".")
