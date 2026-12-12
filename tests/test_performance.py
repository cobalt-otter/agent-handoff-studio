"""A faster negative result must not silently lose a credential check."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from studio import policy, example, workflow
from studio.errors import StudioError


class ScannerTests(unittest.TestCase):
    def test_fast_path_matches_every_marker_family_at_window_edges(self):
        markers = [
            b"-----BEGIN RSA PRIVATE KEY-----", b"AKIA"+b"X"*16, b"ASIA"+b"Z"*16,
            *(b"gh"+bytes([k])+b"_".join([b"",b"x"*25]) for k in b"pousr"),
            b"github_pat_"+b"x"*25, b"sk-proj-"+b"Z"*22, b"xoxb-"+b"x"*16,
            b"Authorization: sample", b"My_API_KEY=fixture", b"token : synthetic",
            b"BUILD_PASSWORD=fixture", b"passwd=fixture", b"secret=fixture",
            b"Bearer FFFFFFFF", b"scheme://fixture:synthetic@example.invalid",
        ]
        for marker in markers:
            self.assertTrue(policy._SECRET.search(marker), marker[:6])
            for prefix in (1, policy._WINDOW-12, policy._WINDOW-1, policy._WINDOW):
                with self.subTest(prefix=prefix, family=marker[:6]):
                    data = b" " * prefix + marker + b" " * policy._WINDOW
                    with self.assertRaises(StudioError):
                        policy.guard_content(data)


class ReceivingBudgetTests(unittest.TestCase):
    def test_smaller_claim_never_reads_larger_file_and_marker_blocks_equal_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            pair = example.create(Path(tmp).resolve() / "pair")
            path = "dist/model.txt"
            marker = b"BUILD_PASSWORD=synthetic"
            (Path(pair["source"]) / path).write_bytes(b"x" * len(marker))
            session = workflow.Studio()
            scan = session.scan(pair["source"])
            plan = session.preview(scan["scan_id"], [path])
            package = session.pack(plan["preview_id"], pair["out"])
            received = Path(pair["receiver"]) / path
            with received.open("wb") as large:
                large.truncate(128 * 1024**2)
            with patch.object(workflow, "measure", side_effect=AssertionError("Unneeded read")):
                status = workflow.verify(package["package"], pair["receiver"])
            self.assertEqual(status["verdict"], "DRIFT")
            self.assertEqual(status["items"][0]["reason"], "size")
            self.assertNotIn("receiver_sha256", status["items"][0])
            received.write_bytes(marker)
            status = workflow.verify(package["package"], pair["receiver"])
            self.assertEqual(status["verdict"], "INCOMPLETE")
            self.assertEqual(status["items"][0]["reason"], "sensitive")
            self.assertNotIn("receiver_sha256", status["items"][0])
