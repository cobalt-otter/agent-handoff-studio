"""Independent synthetic records with deliberately untrusted display fields."""

import json
import unittest

from studio.evidence import summarize


def encode(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def preflight():
    names = ("process network cwd path read_capability write_capability git_repo git_status "
             "git_remote model effort goal remote_visibility connector_account "
             "connector_repository local_push_auth").split()
    checks = {name: dict(status="unknown", source="none", detail="", suggestion="") for name in names}
    checks["cwd"].update(status="verified", observed="/fictional/worktree")
    checks["git_repo"].update(status="blocked")
    return dict(schema_version=1, tool_version="1.0.0", checks=checks,
                requested=dict(model=None, effort=None), scope=dict(run_id=None, github_repository=None),
                required=["cwd", "network"], unmet=["network"])


def ship():
    checks = [dict(id=name, status="pass", proof={}, summary="Untrusted", next_action="")
              for name in ("local", "main", "tag", "ci", "assets")]
    return dict(schema_version=1, repository="demo/boat", target=dict(sha="a" * 40, tree="b" * 40),
                overall="pass", source="bundled synthetic example", checks=checks)


def action():
    return dict(key="fictional", expected=1, recorded_effects=1, outcome="one", verdict="PASS",
                timeline=[dict(at=1, type="request", attempt="first", detail="Request issued"),
                          dict(at=2, type="commit", attempt="first", detail="Untrusted")])


class ReceiptTests(unittest.TestCase):
    def test_preflight_counts_and_gate(self):
        obj = preflight()
        self.assertEqual(summarize(encode(obj)), "RunPreflight · reported 1 verified / 1 blocked / 14 unknown")
        for change in (dict(tool_version="2.0.0"), dict(scope={}), dict(required=["nonexistent"]),
                       dict(required=["network", "network"]), dict(unmet=[]), dict(required=[[]])):
            self.assertIsNone(summarize(encode({**obj, **change})))
        obj["checks"]["effort"]["status"] = "VERIFIED"
        self.assertIsNone(summarize(encode(obj)))
        del obj["checks"]["effort"]
        self.assertIsNone(summarize(encode(obj)))

    def test_ship_status_precedence_and_metadata(self):
        obj = ship()
        obj.update(collected_at="2026-01-02T03:04:05Z", collection_notes=["Do not echo"])
        self.assertEqual(summarize(encode(obj)), "ShipReceipt · reported PASS / assets PASS")
        obj["checks"][-1]["status"] = "unknown"
        self.assertIsNone(summarize(encode(obj)))
        obj["overall"] = "unknown"
        self.assertEqual(summarize(encode(obj)), "ShipReceipt · reported UNKNOWN / assets UNKNOWN")
        obj["checks"][1]["status"] = obj["overall"] = "drift"
        self.assertEqual(summarize(encode(obj)), "ShipReceipt · reported DRIFT / assets UNKNOWN")
        obj["checks"][1]["id"] = "assets"
        self.assertIsNone(summarize(encode(obj)))

    def test_ship_invalid_checks_and_target(self):
        obj = ship()
        for value in (False, 2, "1", 1.0, None):
            self.assertIsNone(summarize(encode(dict(obj, schema_version=value))))
        for value in (None, {}, dict(sha=False, tree=None), dict(sha="a" * 40, tree="b" * 64)):
            self.assertIsNone(summarize(encode(dict(obj, target=value))))
        for name, value in (("status", "passed"), ("id", []), ("proof", 0), ("summary", False)):
            obj = ship()
            obj["checks"][0][name] = value
            self.assertIsNone(summarize(encode(obj)))

    def test_action_outcome_consistency(self):
        obj = action()
        self.assertEqual(summarize(encode(obj)), "ActionReceipt · reported PASS / effects 1 / expected 1")
        for change in (dict(expected=True), dict(expected=2), dict(outcome="zero"), dict(verdict="FAIL"),
                       dict(recorded_effects=True), dict(recorded_effects=1.0), dict(timeline=[]),
                       dict(recorded_effects=2**63, outcome="multiple", verdict="FAIL")):
            self.assertIsNone(summarize(encode({**obj, **change})))
        obj.update(outcome="multiple", verdict="FAIL", recorded_effects=2)
        self.assertEqual(summarize(encode(obj)), "ActionReceipt · reported FAIL / effects 2 / expected 1")

    def test_action_zero_and_unknown(self):
        obj = action()
        obj.update(expected=0, outcome="zero", recorded_effects=0)
        obj["timeline"][1]["type"] = "cancel"
        self.assertEqual(summarize(encode(obj)), "ActionReceipt · reported PASS / effects 0 / expected 0")
        obj.update(outcome="unknown", verdict="UNKNOWN", recorded_effects=None)
        self.assertEqual(summarize(encode(obj)), "ActionReceipt · reported UNKNOWN / effects unknown / expected 0")
        obj["timeline"][1]["type"] = "commit"
        self.assertIsNone(summarize(encode(obj)))

    def test_action_malformed_timeline(self):
        for name, value in (("at", 0), ("at", True), ("attempt", "missing"), ("type", "request"),
                            ("type", "execute"), ("type", "ack"), ("detail", [])):
            obj = action()
            obj["timeline"][1][name] = value
            self.assertIsNone(summarize(encode(obj)))

    def test_text_and_paths_never_rendered(self):
        for build, label in ((preflight, "RunPreflight"), (ship, "ShipReceipt"), (action, "ActionReceipt")):
            obj = build()
            payload = '"\\' + "{{[" * 40 + "演示<script>doSomething()</script>\n/fictional"
            if build is preflight:
                obj["checks"]["cwd"]["observed"] = payload
            elif build is ship:
                obj["checks"][1]["proof"] = dict(nested=[dict(text=payload)])
            else:
                obj["timeline"][1]["detail"] = payload
            summary = summarize(encode(obj))
            self.assertTrue(summary.startswith(label))
            self.assertEqual(summary, summarize(encode(build())))

    def test_invalid_or_ambiguous_json(self):
        for build in (ship, action, preflight):
            obj = build()
            for key in obj:
                partial = obj.copy()
                del partial[key]
                if key != "source":
                    self.assertIsNone(summarize(encode(partial)))
            self.assertIsNone(summarize(encode(dict(obj, unsupported=None))))
            self.assertIsNone(summarize(encode(obj) + b"{}"))
        duplicate = encode(action()).replace(b'"at": 1', b'"at": 0, "at": 1')
        for data in (b"", None, "{}", b"{", b"[]", b"1", b"{}", b'{"bad":"\xff"}', duplicate,
                     b'{"k":' + b"[" * 10000 + b"]" * 10000 + b"}",
                     b'{"k":' + b"1" * 50000 + b"}"):
            self.assertIsNone(summarize(data))
        obj = ship()
        deep = []
        for _ in range(16):
            deep = [deep]
        for value in (float("inf"), float("nan"), 1.0, deep):
            obj["checks"][1]["proof"]["v"] = value
            self.assertIsNone(summarize(encode(obj)))

    def test_size_boundary(self):
        data = encode(action()).ljust(1024 * 1024)
        self.assertIsNotNone(summarize(data))
        self.assertIsNone(summarize(data + b" "))
