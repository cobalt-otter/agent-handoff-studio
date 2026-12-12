"""Bound redundant Git reads without using timing thresholds or weakening freshness."""
from argparse import Namespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from studio import __main__, example, policy, repo, workflow
from studio.errors import StudioError


class ReviewCost(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pair = example.create(Path(temp.name).resolve() / "pair")
        self.args = Namespace(**self.pair, command="preview", pick=["dist/model.txt"])

    def test_one_shot_preview_uses_one_fresh_inventory_per_side(self):
        with patch.object(repo, "inspect_repo", wraps=repo.inspect_repo) as scans:
            result, status = __main__.run(self.args)
            self.assertEqual(status, 0)
            self.assertEqual(result["counts"], {"different": 1})
            self.assertEqual(result["items"][0]["reason"], "bytes")
            self.assertEqual([str(call.args[0]) for call in scans.call_args_list],
                             [self.args.source, self.args.receiver])

    def test_only_discovery_needs_a_worktree_list(self):
        with patch.object(repo._Repo, "worktrees", autospec=True, return_value=[]) as listing:
            self.args.command = "scan"
            result, _ = __main__.run(self.args)
            self.assertIn("worktrees", result["source"])
            self.assertEqual(listing.call_count, 1)
            self.args.command = "pack"
            sent, _ = __main__.run(self.args)
            checked = workflow.verify(sent["package"], self.args.receiver, sent["digest"])
            self.assertEqual(checked["verdict"], "DRIFT")
            self.assertEqual(listing.call_count, 1)

    def test_interactive_preview_rechecks_changed_git_boundaries(self):
        studio = workflow.Studio()
        scan = studio.scan(self.args.source, self.args.receiver)
        (Path(self.args.source) / ".gitignore").write_bytes(b"")
        with self.assertRaisesRegex(StudioError, "changed"):
            studio.preview(scan["scan_id"], self.args.pick)

    def test_command_rechecks_source_after_staging_before_publication(self):
        self.args.command = "pack"
        build = workflow.capsule.build

        def simulated_change(*args):
            build(*args)
            (Path(self.args.source) / ".gitignore").write_bytes(b"")

        with patch.object(workflow.capsule, "build", simulated_change):
            with self.assertRaisesRegex(StudioError, "changed"):
                __main__.run(self.args)
        self.assertFalse(Path(self.args.out).exists())

    def test_separate_commands_never_reuse_content_or_classification(self):
        first, _ = __main__.run(self.args)
        (Path(self.args.source) / "dist/model.txt").write_bytes(b"fold 3\n")
        (Path(self.args.source) / ".gitignore").write_bytes(b"")
        second, _ = __main__.run(self.args)
        self.assertEqual(first["items"][0]["kind"], "ignored")
        self.assertEqual(second["items"][0]["kind"], "untracked")
        self.assertEqual(second["verdict"], "MATCH")


class InventoryPolicy(unittest.TestCase):
    def test_component_reuse_preserves_whole_path_limits_and_all_ancestors(self):
        check = policy.inventory_checker()
        for prefix in ("dist/", "dist/日志/", ".env/", "node_modules/", ".git/", "a/" * 64,
                       ("x" * 254 + "/") * 4):
            for name in ("result.txt", "cache.json", ".netrc", "file.", "CON", "a" * 256,
                         "first/second.txt", "zero\u200bwidth", "docs/../note", "ＡＵＸ"):
                with self.subTest(prefix=prefix[:14], name=name[:15]):
                    self.assertEqual(check(prefix + name), policy.blocked_path(prefix + name))
