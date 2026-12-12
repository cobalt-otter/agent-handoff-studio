"""Check the offline path map as data against a freshly generated practice pair."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

from studio import example, workflow
from studio.errors import StudioError


MAP = Path(__file__).resolve().parents[1] / "examples" / "path-map.json"
PICKS = {"checks/render.txt", "dist/model.txt", "dist/viewer.html"}
EXCLUDED = {"checks", "dist", ".env.practice", ".gitignore", ".worktreeinclude", "README.md"}


@unittest.skipUnless(sys.platform in ("darwin", "linux"), "POSIX local workspaces")
class PathMappingTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.pair = example.create(Path(scratch.name).resolve() / "practice 交接")
        self.session = workflow.Studio()
        self.scan = self.session.scan(self.pair["source"], self.pair["receiver"])

    def contents(self, side):
        # Derive names from the synthetic filesystem. Never open a path supplied by JSON.
        root = Path(self.pair[side])
        found = {}
        for directory in (root, root / "checks", root / "dist"):
            for path in directory.iterdir():
                if path.name != ".git":
                    self.assertFalse(path.is_symlink())
                    found[path.relative_to(root).as_posix()] = path
        return found

    def test_map_matches_practice_pair_and_independent_verification(self):
        data = json.loads(MAP.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"format", "entries", "verdict"})
        self.assertEqual(data["format"], "handoff-example/1")
        self.assertEqual(data["verdict"], "DRIFT")
        source, receiver = self.contents("source"), self.contents("receiver")
        self.assertEqual(set(source), PICKS | EXCLUDED)
        self.assertCountEqual([e["path"] for e in data["entries"]], source.keys())
        self.assertEqual(set(receiver), set(source) - {".env.practice", "dist/viewer.html"})
        rows = {r["path"]: r for r in self.scan["files"]}
        self.assertEqual(set(rows), set(source) - {"checks", "dist"})
        self.assertEqual(rows[".env.practice"]["blocked"], "sensitive")
        expected = {}
        entries = {entry["path"]: entry for entry in data["entries"]}
        for name, path in source.items():
            with self.subTest(path=name):
                entry = entries[name]
                self.assertEqual(set(entry),
                                 {"path", "type", "source", "receiver", "kind", "selected"})
                self.assertEqual(entry["source"], "present")
                self.assertIs(entry["selected"], name in PICKS)
                if path.is_dir():
                    self.assertEqual(entry["type"], "directory")
                    self.assertTrue(receiver[name].is_dir())
                    # Directory equality means presence only. Each child has its own result.
                    self.assertEqual(entry["receiver"], "same")
                    children = {r["kind"] for p, r in rows.items() if p.startswith(name + "/")}
                    self.assertEqual(children, {entry["kind"]})
                    continue
                self.assertEqual(entry["type"], "file")
                self.assertTrue(path.is_file())
                self.assertEqual(entry["kind"], rows[name]["kind"])
                self.assertEqual(bool(rows[name]["blocked"]), name not in PICKS)
                state = "missing"
                if name in receiver:
                    self.assertTrue(receiver[name].is_file())
                    same = path.read_bytes() == receiver[name].read_bytes()
                    state = "same" if same else "different"
                self.assertEqual(entry["receiver"], state)
                if entry["selected"]:
                    expected[name] = "match" if state == "same" else state

        review = self.session.preview(self.scan["scan_id"], sorted(expected))
        sent = self.session.pack(review["preview_id"], self.pair["out"])
        received = workflow.verify(sent["package"], self.pair["receiver"], sent["digest"])
        for result in (review, received):
            self.assertEqual(result["baseline"], "same")
            self.assertEqual(result["verdict"], data["verdict"])
            self.assertEqual(result["counts"], {"match": 1, "different": 1, "missing": 1})
            self.assertEqual({i["path"]: i["status"] for i in result["items"]}, expected)

    def test_only_explicit_files_travel_even_with_worktreeinclude(self):
        scan_id = self.scan["scan_id"]
        for excluded in sorted(EXCLUDED):
            with self.subTest(path=excluded), self.assertRaises(StudioError):
                self.session.preview(scan_id, ["dist/model.txt", excluded])
        review = self.session.preview(scan_id, ["dist/model.txt"])
        sent = self.session.pack(review["preview_id"], self.pair["out"])
        with ZipFile(sent["package"]) as archive:
            self.assertEqual(archive.namelist(), ["manifest.json", "payload/dist/model.txt"])
        report = json.loads(Path(sent["report"]).read_text(encoding="utf-8"))
        self.assertEqual(report["excluded_counts"],
                         {"not_selected": 2, "policy": 2, "sensitive": 1, "tracked": 1})
