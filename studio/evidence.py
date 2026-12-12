"""Recognize offline receipt formats. A summary describes claims, never trust."""

import json
import re
from typing import Optional


_PREFLIGHT = {
    "process", "network", "cwd", "path", "read_capability", "write_capability",
    "git_repo", "git_status", "git_remote", "model", "effort", "goal",
    "remote_visibility", "connector_account", "connector_repository", "local_push_auth",
}
_SHIP = {"local", "main", "tag", "ci", "assets"}
_ACTION_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}")


def _require(condition):
    if not condition:
        raise ValueError("Unrecognized receipt")


def _unique(pairs):
    obj = dict(pairs)
    _require(len(pairs) == len(obj))
    return obj


def _integer(token):
    _require(len(token) <= 19)
    return int(token)


def _reject_number(token):
    raise ValueError("Unexpected number")


def _limit_depth(data):
    # Skip escaped bytes and quoted text before handing input to the JSON decoder.
    depth = 0
    quoted = False
    for token in re.finditer(rb'\\.|["{}\[\]]', data):
        char = token.group()
        if char == b'"':
            quoted = not quoted
        elif not quoted and char in (b"{", b"["):
            depth += 1
            _require(depth <= 16)
        elif not quoted and char in (b"}", b"]"):
            depth -= 1
            _require(depth >= 0)


def loads_bounded(data: bytes, *, max_bytes: int) -> dict:
    """Decode a size-limited UTF-8 object with unique keys and integer-only numbers."""
    _require(type(data) is bytes and len(data) <= max_bytes and data.lstrip().startswith(b"{"))
    _limit_depth(data)
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique,
                      parse_int=_integer, parse_float=_reject_number, parse_constant=_reject_number)


def _fields(obj, required, optional=()):
    _require(isinstance(obj, dict) and required <= obj.keys() <= required.union(optional))


def _preflight(obj):
    _fields(obj, {"schema_version", "tool_version", "requested", "scope", "checks", "required", "unmet"})
    _require(obj["tool_version"] == "1.0.0")
    _fields(obj["requested"], {"model", "effort"})
    _fields(obj["scope"], {"run_id", "github_repository"})
    for group in ("requested", "scope"):
        _require(all(v is None or isinstance(v, str) for v in obj[group].values()))

    checks = obj["checks"]
    _fields(checks, _PREFLIGHT)
    statuses = []
    labels = ("verified", "blocked", "unknown")
    for check in checks.values():
        _fields(check, {"status", "source", "detail", "suggestion"}, {"observed"})
        _require(all(isinstance(v, str) for v in check.values()) and check["status"] in labels)
        statuses.append(check["status"])

    required = obj["required"]
    _require(isinstance(required, list) and len(required) <= len(checks))
    _require(all(k in checks for k in required) and required == sorted(set(required)))
    _require(obj["unmet"] == [k for k in required if checks[k]["status"] != "verified"])
    counts = " / ".join(f"{statuses.count(s)} {s}" for s in labels)
    return "RunPreflight · reported " + counts


def _ship(obj):
    _fields(obj, {"schema_version", "repository", "target", "overall", "checks"},
            {"source", "collected_at", "collection_notes"})
    _require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}", obj["repository"]))
    _require(obj["repository"].split("/")[1] not in (".", ".."))
    _require(all(isinstance(obj.get(k, ""), str) for k in ("source", "collected_at")))
    notes = obj.get("collection_notes", [])
    _require(isinstance(notes, list) and all(isinstance(n, str) for n in notes))
    _fields(obj["target"], {"sha", "tree"})
    ids = [oid for oid in obj["target"].values() if oid is not None]
    _require(all(re.fullmatch(r"[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?", oid) for oid in ids))
    _require(len({len(oid) for oid in ids}) <= 1)

    checks = obj["checks"]
    _require(isinstance(checks, list) and len(checks) == len(_SHIP))
    statuses = {}
    for check in checks:
        _fields(check, {"id", "status", "proof", "summary", "next_action"})
        _require(isinstance(check["proof"], dict))
        _require(all(isinstance(check[k], str) for k in ("summary", "next_action")))
        _require(check["status"] in ("pass", "drift", "unknown"))
        statuses[check["id"]] = check["status"]
    _require(statuses.keys() == _SHIP)
    overall = next(s for s in ("drift", "unknown", "pass") if s in statuses.values())
    _require(overall == obj["overall"])
    return f"ShipReceipt · reported {overall.upper()} / assets {statuses['assets'].upper()}"


def _action(obj):
    # ActionReceipt 1.0 emits no schema field. Match its six fields exactly.
    _fields(obj, {"key", "expected", "timeline", "recorded_effects", "verdict", "outcome"})
    _require(_ACTION_ID.fullmatch(obj["key"]))
    expected, count = obj["expected"], obj["recorded_effects"]
    _require(type(expected) is int and expected in (0, 1))
    timeline = obj["timeline"]
    _require(isinstance(timeline, list) and 1 <= len(timeline) <= 256)
    previous = 0
    attempts = {}
    for row in timeline:
        _fields(row, {"at", "type", "attempt", "detail"})
        tick, kind, attempt = row["at"], row["type"], row["attempt"]
        _require(type(tick) is int and previous <= tick <= 1_000_000)
        previous = tick
        _require(isinstance(row["detail"], str) and _ACTION_ID.fullmatch(attempt))
        _require(kind in ("request", "commit", "cancel", "ack", "lost"))
        _require((attempt not in attempts) == (kind == "request"))
        events = attempts.setdefault(attempt, set())
        _require(kind not in events and not (kind == "commit" and count is None))
        _require(kind not in ("ack", "lost") or events.isdisjoint({"ack", "lost"}))
        events.add(kind)

    if count is None:
        verdict, outcome = "UNKNOWN", "unknown"
    else:
        _require(type(count) is int and 0 <= count < 2**63)
        _require(all(events & {"commit", "cancel"} for events in attempts.values()))
        verdict = "PASS" if count == expected else "FAIL"
        outcome = "zero" if count == 0 else "one" if count == 1 else "multiple"
    _require(obj["verdict"] == verdict and obj["outcome"] == outcome)
    recorded = "unknown" if count is None else str(count)
    return f"ActionReceipt · reported {verdict} / effects {recorded} / expected {expected}"


def summarize(data: bytes) -> Optional[str]:
    """Return a fixed-vocabulary label for a recognized UTF-8 JSON receipt."""
    try:
        obj = loads_bounded(data, max_bytes=1024 * 1024)
        if "schema_version" not in obj:
            return _action(obj)
        _require(type(obj["schema_version"]) is int and obj["schema_version"] == 1)
        return _preflight(obj) if "tool_version" in obj else _ship(obj)
    except (ValueError, TypeError, RecursionError):
        return None
