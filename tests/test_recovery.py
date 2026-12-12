"""Controlled interruption at publication boundaries and recovery into fresh folders."""
import errno
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from studio import example, workflow
from studio.errors import StudioError
from studio.recovery import audit
from studio.sandbox import NewFolder


def stable_snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root = Path(base.name).resolve()
        demo = example.create(self.root / "trial")
        self.source = Path(demo["source"])
        self.receiver = Path(demo["receiver"])
        self.out = Path(demo["out"])
        self.app = workflow.Studio()
        scan = self.app.scan(self.source, self.receiver)
        self.key = self.app.preview(scan["scan_id"], ["checks/render.txt"])["preview_id"]

    def test_disk_full_after_archive_no_marker_and_replay_into_new_folder(self):
        before = stable_snapshot(self.source), stable_snapshot(self.receiver)
        write = NewFolder.write
        def interrupted(folder, name, data):
            if name == "report.json":
                raise OSError(errno.ENOSPC, "Injected out-of-space error")
            return write(folder, name, data)
        with patch.object(NewFolder, "write", interrupted):
            with self.assertRaises(OSError):
                self.app.pack(self.key, self.out)
        original = stable_snapshot(self.out)
        status = audit(self.out)
        self.assertEqual(status["state"], "INCOMPLETE")
        self.assertTrue(status["zip_structurally_valid"])
        self.assertEqual(status["marker"], "missing")
        with self.assertRaises(StudioError):
            self.app.pack(self.key, self.out)
        retry = self.root / "retry"
        result = self.app.pack(self.key, retry)
        self.assertEqual(stable_snapshot(self.out), original)
        self.assertEqual(audit(retry)["state"], "COMPLETE")
        proof = self.root / "verified"
        checked = workflow.verify(self.out / "handoff.zip", self.receiver, result["digest"], proof)
        self.assertEqual(checked["verdict"], "MATCH")
        self.assertEqual(audit(proof)["state"], "COMPLETE")
        self.assertEqual(before, (stable_snapshot(self.source), stable_snapshot(self.receiver)))

    def test_damaged_member_missing_note_and_untrusted_sums(self):
        self.app.pack(self.key, self.out)
        (self.out / "handoff.txt").rename(self.out / "retained.txt")
        self.assertEqual(audit(self.out)["state"], "INCOMPLETE")
        (self.out / "handoff.txt").write_bytes(b"replaced")
        self.assertEqual(audit(self.out)["state"], "DAMAGED")
        with (self.out / "SHA256SUMS").open("a") as sums:
            sums.write("0" * 64 + "  ../outside\n")
        self.assertEqual(audit(self.out)["marker"], "invalid")
        with (self.out / "handoff.zip").open("r+b") as archive:
            archive.truncate(64)
        self.assertFalse(audit(self.out)["zip_structurally_valid"])
        with self.assertRaises(StudioError):
            workflow.verify(self.out / "handoff.zip", self.receiver)

    def test_receiving_report_failure_is_recoverable_without_repacking(self):
        self.app.pack(self.key, self.out)
        package = self.out / "handoff.zip"
        immutable = stable_snapshot(self.out)
        with patch.object(NewFolder, "complete", side_effect=OSError(errno.EIO, "Injected sync error")):
            with self.assertRaises(OSError):
                workflow.verify(package, self.receiver, out=self.root / "partial")
        self.assertEqual(audit(self.root / "partial")["state"], "INCOMPLETE")
        workflow.verify(package, self.receiver, out=self.root / "recovered")
        self.assertEqual(audit(self.root / "recovered")["state"], "COMPLETE")
        self.assertEqual(immutable, stable_snapshot(self.out))
