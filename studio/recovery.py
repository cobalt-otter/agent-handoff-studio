"""Diagnose interrupted output sets without trusting filenames from a checksum file."""
import hashlib
import re

from . import capsule
from .errors import StudioError
from .evidence import loads_bounded
from .policy import blocked_path
from .sandbox import BLOCK, digest_file, local_path, regular

_REPORTS = ("report.json", "handoff.txt")
_SENDER = ("handoff.zip",) + _REPORTS


def _expected(path):
    with regular(path, 1024) as (handle, _):
        data = handle.read(1025).decode("ascii")
    for names in (_SENDER, _REPORTS):
        pattern = "".join("([0-9a-f]{64})  " + re.escape(name) + "\n" for name in names)
        match = re.fullmatch(pattern, data)
        if match:
            return dict(zip(names, match.groups()))
    raise StudioError("Checksum set has an unexpected structure.")


def _report(path):
    """Read the report once. Only a known role and ZIP identity inform recovery."""
    with regular(path, 4 * BLOCK) as (stream, info):
        raw = stream.read(info.st_size + 1)
        if len(raw) != info.st_size:
            raise StudioError("Report changed during inspection.")
    report = loads_bounded(raw, max_bytes=4 * BLOCK)
    if (report.get("format") != "handoff-report/1"
            or report.get("role") not in ("sender", "receiver")
            or not isinstance(report.get("digest"), str)
            or not re.fullmatch("[0-9a-f]{64}", report["digest"])):
        raise StudioError("Invalid Studio report header.")
    return hashlib.sha256(raw).hexdigest(), report["role"], report["digest"]


def _next_step(state, role, conflicts):
    if state == "COMPLETE":
        if role == "sender":
            return "Run verify with handoff.zip, the receiving checkout and an independent SHA-256."
        return "Check the receiving verdict in report.json."
    steps = []
    if "role" in conflicts:
        steps.append("report.json and SHA256SUMS disagree about the sender or receiver role.")
    if "zip_digest" in conflicts:
        steps.append("The ZIP SHA-256 in report.json conflicts with this output set.")
    if role == "sender":
        steps.append("Keep this folder. Review the selection and run pack again with a new --out folder.")
    elif role == "receiver":
        steps.append("Keep this folder. Run verify again with the original ZIP and a new --out folder.")
    else:
        steps.append("Check the output folder you chose. Keep any existing files and retry in a new folder.")
    return " ".join(steps)


def audit(folder):
    root = local_path(folder)
    if root.suffix.lower() == ".zip" and not root.is_dir():
        raise StudioError("Audit the Studio output folder. To check a ZIP against a checkout, use verify.")
    if (not root.is_dir() or any(blocked_path(p) == "sensitive" or p == ".git"
                                 for p in root.parts[1:])):
        raise StudioError("Choose a local Studio export folder outside protected locations.")
    try:
        expected = _expected(root / "SHA256SUMS")
        marker = "present"
    except FileNotFoundError:
        expected, marker = {}, "missing"
    except (OSError, ValueError):
        expected, marker = {}, "invalid"

    checks = {}
    report_role = report_digest = zip_digest = None
    for name in _SENDER:
        path = root / name
        try:
            if name == "handoff.zip":
                _, digest = capsule.load(path)
                zip_digest = digest
            elif name == "report.json":
                digest, report_role, report_digest = _report(path)
            else:
                with regular(path, 4 * BLOCK) as (stream, _):
                    digest = digest_file(stream)
            checks[name] = ("unconfirmed" if name not in expected else
                            "match" if digest == expected[name] else "different")
        except FileNotFoundError:
            checks[name] = "missing"
        except (OSError, ValueError, RecursionError):
            checks[name] = "invalid"

    # A sender's ZIP may be missing even when only the two report lines of
    # SHA256SUMS survived. A receiver's report directory needs no local ZIP.
    marker_role = None
    if expected:
        marker_role = "sender" if "handoff.zip" in expected else "receiver"
    if checks["handoff.zip"] == "missing" and "sender" not in (report_role, marker_role):
        del checks["handoff.zip"]
    valid_zip = zip_digest is not None if "handoff.zip" in checks else None
    role = report_role or marker_role or ("sender" if "handoff.zip" in checks else "unknown")
    conflicts = []
    if report_role and marker_role and report_role != marker_role:
        conflicts.append("role")
    if report_digest and any(value and value != report_digest
                             for value in (zip_digest, expected.get("handoff.zip"))):
        conflicts.append("zip_digest")

    if conflicts or marker == "invalid" or set(checks.values()) & {"different", "invalid"}:
        state = "DAMAGED"
    elif marker == "present" and all(v == "match" for v in checks.values()):
        state = "COMPLETE"
    else:
        state = "INCOMPLETE"
    return dict(state=state, marker=marker, checks=checks, zip_structurally_valid=valid_zip,
                role=role, conflicts=conflicts, next_step=_next_step(state, role, conflicts))
