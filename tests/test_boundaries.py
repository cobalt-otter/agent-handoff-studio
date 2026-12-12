"""Synthetic checks for file selection, streaming inspection and private output."""
import hashlib
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from studio import policy, sandbox
from studio.errors import StudioError


class DisclosureTests(unittest.TestCase):
    def test_portable_names_and_collisions(self):
        for name in ("dist/工具 1.2.zip", "test-results/receipt.json", "-build.log"):
            self.assertIsNone(policy.blocked_path(name))
        for alias in ("DIST/CAFÉ.txt", "dist/cafe\u0301.txt", "Ｄｉｓｔ/café.TXT"):
            self.assertEqual(policy.portable_key(alias), "dist/café.txt")
        self.assertNotEqual(policy.portable_key("a/app"), policy.portable_key("b/app"))

    def test_unsafe_paths(self):
        for name in (None, 1, "", ".", "../report", "a/../b", "/tmp/file", "a//b", "d/./b",
                     "d/", "d\\b", "C:/dir/app", "file:stream", "a?b", "file.", "a /b",
                     "d/ con", "CON .txt", "d/NuL.txt", "d/COM¹.log", "AUX/a", "lpt9",
                     "a\nb", "a\0b",
                     "a\u202eb", "a\udcff", "a／b", "．．/b", "a/" * 64 + "b",
                     "字" * 86, "/".join(["a" * 210] * 5)):
            with self.subTest(name=name):
                self.assertEqual(policy.blocked_path(name), "unsafe")

    def test_protected_names_and_ancestors(self):
        for name in (".env.production", "ＳＥＣＲＥＴＳ/data", "Id_Ed25519.pub",
                     ".ssh/config", ".aws/config", ".git-credentials", "keychain",
                     "client.P12", "signing.pem", "signing.pem.bak", "id_dsa~", ".npmrc", "user.Credentials.JSON",
                     ".netrc.bak", ".npmrc.local", ".npmrc~", ".pypirc.orig", ".dockercfg",
                     "ghp_" + "X" * 24 + ".txt", "AKIA" + "Z" * 16 + ".txt"):
            with self.subTest(name=name):
                self.assertEqual(policy.blocked_path("dist/" + name), "sensitive")
        for name in (".git/HEAD", ".WORKTREEINCLUDE", "docs/AGENTS.md", ".gitmodules"):
            self.assertEqual(policy.blocked_path(name), "policy")
        self.assertEqual(policy.blocked_path("src/node_modules/dist/app"), "cache")

    def test_synthetic_markers_without_content_in_errors(self):
        for marker in (b"ghp_" + b"X" * 24, b"AKIA" + b"Z" * 16,
                       b"-----BEGIN " + b"OPENSSH PRIVATE KEY-----",
                       b'"api_key": "dummy-value"', b"Bearer " + b"x" * 16,
                       b"https://fixture:dummy@example.invalid",
                       b"BUILD_PASSWORD=synthetic", b"EXAMPLE_API_KEY=synthetic",
                       b"MY_ACCESS_TOKEN=synthetic", b"DEMO_CLIENT_SECRET=synthetic"):
            with self.subTest(marker=marker[:6]):
                with self.assertRaises(StudioError) as caught:
                    policy.guard_content(b"trace\x00\n" + marker + b"\n")
                self.assertNotIn(marker.decode(), str(caught.exception))
                self.assertNotIn("synthetic", str(caught.exception))
        policy.guard_content(b"Password reset requested\nCount of API keys: 0\n")


@unittest.skipUnless(sys.platform in ("darwin", "linux"), "POSIX descriptor support")
class FileBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "工作 区"
        self.root.mkdir()
        (self.root / ".git").mkdir()

    def test_reject_disallowed_paths_before_open(self):
        with patch.object(sandbox, "regular", side_effect=AssertionError("unexpected read")):
            for name in (".env", "dist/.ssh/id_rsa", "../outside", str(self.base / "app")):
                with self.assertRaises(StudioError):
                    sandbox.measure(self.root, name, 0)

    def test_marker_spans_real_chunk_boundary(self):
        path = self.root / "output.bin"
        data = b"\x00" * (sandbox.BLOCK - 5) + b"ghp_" + b"X" * 24
        path.write_bytes(data)
        with self.assertRaisesRegex(StudioError, "credential"):
            sandbox.measure(self.root, path.name, len(data))

    def test_clean_stream_and_bounded_receipt_collection(self):
        path = self.root / "report.json"
        for data in (b"{}", b" " * sandbox.BLOCK + b"{}"):
            path.write_bytes(data)
            path.chmod(0o700)
            sink = io.BytesIO()
            digest, executable, receipt = sandbox.measure(
                self.root, path.name, len(data), sink, collect=True)
            self.assertEqual(sink.getvalue(), data)
            self.assertEqual(digest, hashlib.sha256(data).hexdigest())
            self.assertTrue(executable)
            self.assertEqual(receipt, data if len(data) <= sandbox.BLOCK else None)
            with self.assertRaises(StudioError):
                sandbox.measure(self.root, path.name, len(data) - 1)

    def test_links_in_leaf_or_parent(self):
        target = self.base / "outside"
        target.write_bytes(b"demo")
        (self.root / "file-link").symlink_to(target)
        (self.root / "dir-link").symlink_to(self.base, target_is_directory=True)
        os.link(target, self.root / "hard-link")
        for name in ("file-link", "dir-link/outside", "hard-link"):
            with self.subTest(name=name), self.assertRaises((OSError, StudioError)):
                sandbox.measure(self.root, name, 4)
        with self.assertRaises(StudioError):
            sandbox.local_path(self.root / "dir-link" / ".." / "publish")

    def test_nested_repository_markers_checked_again_when_reading(self):
        for kind in ("folder", "pointer", "dangling", "bare"):
            nested = self.root / kind
            nested.mkdir()
            marker = nested / ".git"
            if kind == "folder":
                marker.mkdir()
            elif kind == "pointer":
                marker.write_bytes(b"gitdir: unused")
            elif kind == "dangling":
                marker.symlink_to(self.base / "missing")
            else:
                (nested / "HEAD").write_bytes(b"ref: refs/heads/main\n")
                (nested / "objects").mkdir()
                (nested / "refs").mkdir()
            (nested / "report").write_bytes(b"demo")
            with self.subTest(kind=kind), self.assertRaises(StudioError):
                sandbox.measure(self.root, kind + "/report", 4)

    def test_fifo_directory_and_oversize_sparse_file_never_opened(self):
        os.mkfifo(self.root / "pipe")
        (self.root / "folder").mkdir()
        with (self.root / "huge").open("wb") as handle:
            handle.truncate(policy.MAX_FILE + 1)
        original = os.open

        def validate_open(name, flags, *args, **kwargs):
            self.assertTrue(flags & os.O_DIRECTORY, "opened disallowed file")
            return original(name, flags, *args, **kwargs)

        with patch.object(os, "open", side_effect=validate_open):
            for name in ("pipe", "folder", "huge"):
                with self.subTest(name=name), self.assertRaises(StudioError):
                    sandbox.measure(self.root, name, (self.root / name).stat().st_size)

    def test_same_size_replacement_during_read_is_detected(self):
        old = self.root / "report"
        new = self.root / "replacement"
        old.write_bytes(b"old")
        new.write_bytes(b"new")
        with self.assertRaises(StudioError):
            with sandbox.regular(old, 3, root=self.root) as (stream, _):
                new.replace(old)
                self.assertEqual(stream.read(), b"old")

    def test_output_rejects_workspaces_metadata_and_links(self):
        other = self.base / "other"
        other.mkdir()
        link = self.base / "linked"
        link.symlink_to(other, target_is_directory=True)
        bare = self.base / "bare"
        bare.mkdir()
        (bare / "HEAD").touch()
        (bare / "refs").mkdir()
        (bare / "objects").mkdir()
        for parent in (self.root, self.root / ".git", other, link, bare, self.base / "missing"):
            with self.subTest(parent=parent), self.assertRaises(StudioError):
                sandbox.output_path(parent / "release", forbidden=(other,))

    def test_create_only_even_if_another_writer_won_the_race(self):
        path = sandbox.output_path(self.base / "release")
        path.mkdir()
        sentinel = path / "report"
        sentinel.write_bytes(b"keep")
        with self.assertRaises(StudioError):
            sandbox.output_path(path)
        with self.assertRaises((FileExistsError, StudioError)):
            with sandbox.NewFolder(path):
                self.fail("existing output reused")
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_private_output_and_completion_marker(self):
        path = sandbox.output_path(self.base / "release")
        with sandbox.NewFolder(path) as output:
            output.text("report", "sample")
            with self.assertRaises((FileExistsError, StudioError)):
                output.text("report", "replacement")
            self.assertFalse((path / "SHA256SUMS").exists())
            output.complete()
        self.assertEqual((path / "report").read_bytes(), b"sample")
        digest = hashlib.sha256(b"sample").hexdigest()
        self.assertEqual((path / "SHA256SUMS").read_text(), digest + "  report\n")
        for item in (path, path / "report", path / "SHA256SUMS"):
            self.assertEqual(stat.S_IMODE(item.stat().st_mode) & 0o077, 0)

    def test_writer_only_creates_leaf_names(self):
        path = self.base / "release"
        with sandbox.NewFolder(path) as output:
            for name in ("../sibling", str(self.base / "absolute")):
                with self.subTest(name=name), self.assertRaises(StudioError):
                    output.text(name, "sample")
        self.assertFalse((self.base / "sibling").exists())
        self.assertFalse((self.base / "absolute").exists())
        self.assertFalse((path / "SHA256SUMS").exists())

    def test_interrupted_write_never_marks_complete_or_reuses_output(self):
        path = sandbox.output_path(self.base / "release")
        stream = Mock()
        stream.read.side_effect = [b"part", OSError()]
        with self.assertRaises(OSError):
            with sandbox.NewFolder(path) as output:
                output.write("handoff.zip", stream)
                output.complete()
        self.assertFalse((path / "SHA256SUMS").exists())
        with self.assertRaises(StudioError):
            sandbox.output_path(path)
