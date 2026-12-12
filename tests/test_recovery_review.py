"""Offline audits of partial copies assembled from genuine synthetic exports."""
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from studio import example, workflow
from studio.errors import StudioError
from studio.recovery import audit


class RecoveryReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name).resolve()
        pair = example.create(cls.root / "practice")
        cls.sender = cls.root / "sender"
        cls.receiver = cls.root / "receiver"
        cls.other = cls.root / "other"
        app = workflow.Studio()
        for folder, artifact in ((cls.sender, "checks/render.txt"), (cls.other, "dist/model.txt")):
            scan = app.scan(pair["source"], pair["receiver"])
            review = app.preview(scan["scan_id"], [artifact])
            app.pack(review["preview_id"], folder)
        workflow.verify(cls.sender / "handoff.zip", pair["receiver"], out=cls.receiver)

    def copy_reports(self, original):
        folder = Path(tempfile.mkdtemp(dir=self.root))
        for name in ("report.json", "handoff.txt"):
            (folder / name).write_bytes((original / name).read_bytes())
        return folder

    def test_partial_sender_copy_cannot_pass_as_receiver_at_cli(self):
        folder = self.copy_reports(self.sender)
        # Only the two report lines made it into the copy of the checksum list.
        sums = (self.sender / "SHA256SUMS").read_bytes().splitlines(keepends=True)
        (folder / "SHA256SUMS").write_bytes(b"".join(sums[1:]))
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        result = subprocess.run([sys.executable, "-B", "-m", "studio", "audit", str(folder)],
                                cwd=Path(__file__).resolve().parents[1], timeout=15,
                                capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 1, result.stderr)
        status = json.loads(result.stdout)
        self.assertEqual(status["state"], "DAMAGED")
        self.assertEqual(status["checks"]["handoff.zip"], "missing")
        self.assertIn("role", status["conflicts"])
        self.assertIn("SHA256SUMS", status["next_step"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in folder.iterdir()})

    def test_interrupted_reports_need_different_recovery_actions(self):
        for source, command in ((self.sender, "pack"), (self.receiver, "verify")):
            # Every proper subset covers interrupted exports and partial copies.
            names = sorted(p.name for p in source.iterdir())
            for size in range(len(names)):
                for subset in combinations(names, size):
                    with self.subTest(role=source.name, remaining=subset):
                        folder = Path(tempfile.mkdtemp(dir=self.root))
                        for name in subset:
                            (folder / name).write_bytes((source / name).read_bytes())
                        status = audit(folder)
                        known = bool(set(subset) - {"handoff.txt"})
                        self.assertEqual(status["state"], "INCOMPLETE")
                        self.assertEqual(status["role"], source.name if known else "unknown")
                        if known:
                            self.assertIn(command, status["next_step"])
                        self.assertIn("new", status["next_step"])
                        self.assertEqual("handoff.zip" in status["checks"], known and source == self.sender)

    def test_reports_and_package_from_different_exports(self):
        folder = self.copy_reports(self.sender)
        (folder / "handoff.zip").write_bytes((self.other / "handoff.zip").read_bytes())
        other_sums = (self.other / "SHA256SUMS").read_bytes().splitlines(keepends=True)
        sums = (self.sender / "SHA256SUMS").read_bytes().splitlines(keepends=True)
        (folder / "SHA256SUMS").write_bytes(other_sums[0] + b"".join(sums[1:]))
        status = audit(folder)
        self.assertEqual(set(status["checks"].values()), {"match"})
        self.assertTrue(status["zip_structurally_valid"])
        self.assertEqual(status["state"], "DAMAGED")
        self.assertIn("zip_digest", status["conflicts"])
        self.assertIn("SHA-256", status["next_step"])

    def test_truncated_report_without_marker_is_invalid(self):
        folder = self.copy_reports(self.receiver)
        (folder / "report.json").write_bytes(b'{"format":"handoff-report/1",')
        status = audit(folder)
        self.assertEqual(status["state"], "DAMAGED")
        self.assertEqual(status["checks"]["report.json"], "invalid")
        self.assertEqual(status["role"], "unknown")

    def test_invalid_report_identity_is_never_echoed(self):
        for field in ("format", "role", "digest"):
            with self.subTest(field=field):
                folder = self.copy_reports(self.receiver)
                path = folder / "report.json"
                report = json.loads(path.read_bytes())
                report[field] = "unrecognized-synthetic-value"
                path.write_bytes(json.dumps(report).encode())
                status = audit(folder)
                self.assertEqual(status["state"], "DAMAGED")
                self.assertEqual(status["role"], "unknown")
                self.assertNotIn(report[field], json.dumps(status))

    def test_complete_sets_and_zip_instead_of_folder(self):
        for folder in (self.sender, self.other, self.receiver):
            status = audit(folder)
            self.assertEqual(status["state"], "COMPLETE")
            self.assertEqual(status["conflicts"], [])
            self.assertEqual(status["role"], "receiver" if folder == self.receiver else "sender")
        with self.assertRaisesRegex(StudioError, "verify"):
            audit(self.sender / "handoff.zip")
