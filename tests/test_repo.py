"""Inventories against synthetic Git repositories, no global Git state."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import unicodedata

from studio import repo
from studio.errors import StudioError
from studio.policy import MAX_FILE


@unittest.skipUnless(sys.platform in ("darwin", "linux"), "POSIX worktree support")
class RepositoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "checkout 空"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write(".gitignore", "dist/*\n!dist/visible\n*.log\nnode_modules/\n:(glob)*\n")
        self.write("dist/kept", "tracked despite ignore")
        self.write("tracked", "original")
        self.git("add", "-f", ".gitignore", "dist/kept", "tracked")
        self.git("commit", "-qm", "fixture")

    def git(self, *args, data=None, cwd=None):
        return subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
             "-c", "core.hooksPath=" + os.devnull, *args],
            cwd=cwd or self.root, input=data, capture_output=True, text=True, check=True,
            env={"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": ""},
        ).stdout.strip()

    def write(self, name, value="sample"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def rows(self):
        result = repo.inspect_repo(self.root)
        json.dumps(result, allow_nan=False)
        names = [row["path"] for row in result["files"]]
        self.assertEqual(names, sorted(set(names)))
        return {row["path"]: row for row in result["files"]}

    def test_native_ignore_precedence_and_unusual_names(self):
        self.write(".git/info/exclude", "local-only\n")
        for path in ("local-only", "dist/output", "dist/visible", "other/output",
                     "tab\there.log", "line\nbreak", ":(glob)hey", "文件 名", "-dash"):
            self.write(path)
        self.write("dist/kept", "modified")
        rows = self.rows()
        for name in ("local-only", "dist/output", "tab\there.log", ":(glob)hey"):
            self.assertEqual(rows[name]["kind"], "ignored")
        for name in ("dist/visible", "other/output", "line\nbreak", "文件 名", "-dash"):
            self.assertEqual(rows[name]["kind"], "untracked")
        self.assertEqual(rows["line\nbreak"]["blocked"], "unsafe")
        self.assertEqual(rows["dist/kept"], dict(path="dist/kept", kind="tracked",
                                                 size=8, blocked=None))

    def test_relative_root_and_detached_head(self):
        self.write(".worktreeinclude")
        expected = self.git("rev-parse", "HEAD")
        base = repo.identity(Path(os.path.relpath(self.root)))
        self.assertEqual(base, dict(root=str(self.root), head=expected, branch="main",
                                    tree=self.git("rev-parse", "HEAD^{tree}"), include=True))
        self.assertEqual(repo.common_dir(self.root), self.root / ".git")
        self.git("update-ref", "--no-deref", "HEAD", expected)
        result = repo.inspect_repo(self.root)
        self.assertIsNone(result["branch"])
        self.assertIn(dict(path=str(self.root), head=expected, branch=None), result["worktrees"])

    def test_submodule_nested_repo_links_and_pruning(self):
        head = self.git("rev-parse", "HEAD")
        self.git("update-index", "--add", "--cacheinfo", "160000," + head + ",sub")
        for path in ("sub/hidden", "nested/.git/config", "nested/hidden", "node_modules/pkg/a",
                     ".ssh/hidden", ".env", "bare/HEAD", "bare/refs/x", "bare/objects/x"):
            self.write(path)
        target = self.write("real")
        os.link(target, self.root / "alias")
        os.mkfifo(self.root / "pipe")
        (self.root / "file-link").symlink_to(target)
        (self.root / "dir-link").symlink_to(self.base, target_is_directory=True)
        rows = self.rows()
        self.assertEqual(rows["sub"]["kind"], "submodule")
        for name, reason in {"sub": "submodule", "nested": "nested", "bare": "nested",
                             "node_modules": "cache", ".ssh": "sensitive", ".env": "sensitive",
                             "file-link": "link", "dir-link": "link", "pipe": "special",
                             "real": "hardlink", "alias": "hardlink"}.items():
            self.assertEqual(rows[name]["blocked"], reason, name)
            self.assertFalse(any(path.startswith(name + "/") for path in rows))
        self.assertEqual(rows["node_modules"]["kind"], "ignored")

    def test_missing_conflict_and_index_link(self):
        (self.root / "tracked").rename(self.root / "moved")
        oid = self.git("rev-parse", "HEAD:tracked")
        self.write("unmerged")
        self.write("was-link")
        self.git("update-index", "--index-info", data=(
            f"100644 {oid} 1\tunmerged\n100644 {oid} 2\tunmerged\n120000 {oid}\twas-link\n"))
        rows = self.rows()
        self.assertEqual(rows["tracked"]["blocked"], "missing")
        self.assertEqual(rows["unmerged"]["blocked"], "conflict")
        self.assertEqual(rows["was-link"]["blocked"], "link")

    def test_index_boundary_includes_committed_removals_and_uncommitted_additions(self):
        self.git("update-index", "--force-remove", "tracked")
        self.write("new.txt", "new staged artifact")
        self.git("add", "new.txt")
        self.write("dist/kept", "changed")
        self.git("add", "-f", "dist/kept")
        rows = self.rows()
        self.assertEqual(rows["tracked"]["kind"], "tracked")
        self.assertEqual(rows["tracked"]["blocked"], "head_only")
        for path in ("new.txt", "dist/kept"):
            self.assertEqual(rows[path]["blocked"], "staged")

    def test_removed_gitlink_still_shields_its_working_directory(self):
        head = self.git("rev-parse", "HEAD")
        self.git("update-index", "--add", "--cacheinfo", "160000," + head + ",sub")
        self.git("commit", "-qm", "gitlink")
        self.git("update-index", "--force-remove", "sub")
        self.write("sub/build.out", "synthetic nested file")
        rows = self.rows()
        self.assertEqual(rows["sub"]["kind"], "submodule")
        self.assertNotIn("sub/build.out", rows)

    def test_macos_git_precomposition_maps_to_scandir(self):
        decomposed = unicodedata.normalize("NFD", "résumé.bin")
        self.write(decomposed)
        self.git("add", "--", decomposed)
        self.git("commit", "-qm", "unicode fixture")
        actual = next(name for name in os.listdir(self.root) if name.endswith(".bin"))
        rows = self.rows()
        self.assertEqual(rows[actual]["kind"], "tracked")
        self.assertIsNone(rows[actual]["blocked"])
        self.assertEqual([p for p in rows if p.endswith(".bin")], [actual])

    def test_large_preview_and_entry_limit(self):
        with (self.root / "big").open("wb") as stream:
            stream.truncate(MAX_FILE + 1)
        row = self.rows()["big"]
        self.assertEqual((row["size"], row["blocked"]), (MAX_FILE + 1, "oversize"))
        with patch.object(repo, "MAX_ENTRIES", 3):
            with self.assertRaises(StudioError):
                self.rows()

    def test_no_global_config_filters_monitor_or_index_writes(self):
        sentinel = self.base / "executed"
        command = f"touch '{sentinel}'"
        monitor = self.write("monitor", "#!/bin/sh\n" + command + "\n")
        monitor.chmod(0o700)
        self.git("config", "core.fsmonitor", str(monitor))
        self.git("config", "filter.fixture.clean", command)
        self.write(".gitattributes", "* filter=fixture\n")
        self.write("tracked", "different length")
        index = self.root / ".git/index"
        before = (index.stat().st_mtime_ns, index.read_bytes())
        output = self.base / "trace"
        with patch.dict(os.environ, {"GIT_DIR": "/does/not/exist", "GIT_TRACE": str(output),
                                     "GIT_CONFIG_GLOBAL": "/no/such/file",
                                     "GIT_CONFIG_COUNT": "99", "GIT_INDEX_FILE": "/bad/index"}):
            self.assertEqual(self.rows()["tracked"]["size"], 16)
        self.assertFalse(sentinel.exists())
        self.assertFalse(output.exists())
        self.assertEqual(before, (index.stat().st_mtime_ns, index.read_bytes()))

    def test_split_index_is_rejected_without_touching_mtimes(self):
        self.git("update-index", "--split-index")
        shared = next((self.root / ".git").glob("sharedindex.*"))
        before = shared.stat().st_mtime_ns
        with self.assertRaisesRegex(StudioError, "Split indexes"):
            self.rows()
        self.assertEqual(before, shared.stat().st_mtime_ns)

    def test_unsafe_includes_and_config_worktree_refused(self):
        self.write(".git/config.worktree", '[includeIf "gitdir:**"]\npath = sensitive-file\n')
        with self.assertRaisesRegex(StudioError, "includes"):
            self.rows()

    def test_unsafe_local_config_refused_before_git_discovery(self):
        with (self.root / ".git/config").open("a") as stream:
            stream.write("[InClUdE]\nPaTh = /untrusted\n")
        with self.assertRaisesRegex(StudioError, "includes"):
            self.rows()

    def test_symlink_ancestor_and_redirected_metadata(self):
        link = self.base / "alias"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(StudioError):
            repo.inspect_repo(link / "dist" / "..")
        (self.root / ".git/objects/info/alternates").symlink_to(self.root / "tracked")
        with self.assertRaises(StudioError):
            self.rows()

    def test_bundle_verification_and_advertised_tip_are_separate(self):
        target = self.base / "snapshot.bundle"
        self.git("bundle", "create", str(target), "--all")
        self.assertEqual(repo.bundle_info(self.root, target), dict(verified=True, contains_head=True))
        self.git("commit", "--allow-empty", "-qm", "next")
        self.assertEqual(repo.bundle_info(self.root, target), dict(verified=True, contains_head=False))
        link = self.base / "link.bundle"
        link.symlink_to(target)
        with self.assertRaises(StudioError):
            repo.bundle_info(self.root, link)

    def test_incremental_bundle_missing_base(self):
        target = self.base / "increment.bundle"
        self.git("commit", "--allow-empty", "-qm", "next")
        self.git("bundle", "create", str(target), "HEAD~1..HEAD")
        other = self.base / "unrelated"
        other.mkdir()
        self.git("init", "-q", "-b", "other", cwd=other)
        self.git("commit", "--allow-empty", "-qm", "unrelated", cwd=other)
        self.assertEqual(repo.bundle_info(other, target), dict(verified=False, contains_head=False))

    def test_unborn_repository_and_nonroot(self):
        empty = self.base / "empty"
        empty.mkdir()
        self.git("init", "-q", "-b", "new", cwd=empty)
        for path in (empty, self.root / "dist"):
            with self.assertRaises(StudioError):
                repo.inspect_repo(path)
