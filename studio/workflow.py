"""One local review session. The receiver never needs the sender's session."""
from collections import Counter
import json
from pathlib import Path
import secrets
import tempfile

from . import capsule, repo
from .errors import SensitiveContent, StudioError
from .evidence import summarize
from .policy import MAX_ITEMS, MAX_TOTAL, blocked_path, portable_key
from .sandbox import NewFolder, directory, measure, output_path

_REFRESH = "Workspace or selection changed. Scan and review again."


def _workspace(path, role, *, full=True, details=False):
    # Only the interactive discovery response displays branches, markers
    # and linked worktrees. All comparisons still read the commit and tree.
    inspect = repo.inspect_repo if full else repo.identity
    try:
        return inspect(path, details=details)
    except StudioError as exc:
        raise StudioError(f"{role} workspace: {exc}") from exc


def _inventory(path, role="Source", *, details=False):
    snapshot = _workspace(path, role, details=details)
    rows = snapshot.pop("files")
    names = Counter(portable_key(r["path"]) for r in rows)
    for row in rows:
        if row["kind"] == "tracked" and not row["blocked"]:
            row["blocked"] = "tracked"
        if names[portable_key(row["path"])] > 1:
            row["blocked"] = "ambiguous"
    return snapshot, {r["path"]: r for r in rows}


def _same(source, target):
    if target is None:
        return "unchecked"
    return "same" if all(source[k] == target[k] for k in ("head", "tree")) else "different"


def _select(files, paths):
    if (not isinstance(paths, list) or not 1 <= len(paths) <= MAX_ITEMS
            or any(blocked_path(p) for p in paths) or len(set(paths)) != len(paths)):
        raise StudioError("Select 1 to 256 distinct, safe artifact paths relative to the source.")
    rows = []
    for path in sorted(paths):
        row = files.get(path)
        if not row or row["blocked"] or row["kind"] not in ("ignored", "untracked"):
            raise StudioError("A selected artifact is absent or excluded. Check the inventory.")
        rows.append(row)
    if sum(r["size"] for r in rows) > MAX_TOTAL:
        raise StudioError("Selected files exceed 1 GiB. Split the handoff.")
    return rows


def _observed(item, root, files, variants):
    name = item["path"]
    if not root:
        return {"status": "unchecked"}
    row = files.get(name)
    if not row:
        parts = name.split("/")
        for i in range(1, len(parts)+1):
            possible = variants.get(portable_key("/".join(parts[:i])))
            if possible:
                return {"status": "blocked", "reason": possible["blocked"] or "ambiguous"}
        # Directories do not normally appear in the inventory. An existing
        # directory at the exact artifact name is an obstruction, not a gap.
        try:
            with directory(root / name, descend=len(root.parts)):
                return {"status": "blocked", "reason": "conflict"}
        except FileNotFoundError:
            return {"status": "missing"}
        except (OSError, StudioError):
            return {"status": "blocked", "reason": "conflict"}
    if row["blocked"]:
        return {"status": "blocked", "reason": row["blocked"], "receiver_kind": row["kind"]}
    details = {"receiver_size": row["size"], "receiver_kind": row["kind"]}
    # Bound receiver reads by the validated manifest total. A size mismatch
    # already proves drift, even if the receiver file is much larger.
    if row["size"] != item["size"]:
        return dict(details, status="different", reason="size")
    try:
        digest, executable, _ = measure(root, name, row["size"])
    except SensitiveContent:
        return dict(details, status="blocked", reason="sensitive")
    except (OSError, StudioError):
        return dict(details, status="blocked", reason="unreadable")
    details.update(receiver_sha256=digest, receiver_executable=executable)
    if digest != item["sha256"]:
        return dict(details, status="different", reason="bytes")
    if executable != item["executable"]:
        return dict(details, status="different", reason="mode")
    return dict(details, status="match")


def _compare(source, items, target, files):
    baseline = _same(source, target)
    variants = {portable_key(k): row for k, row in files.items()}
    root = Path(target["root"]) if target else None
    for item in items:
        item.update(_observed(item, root, files, variants))
    if target and _same(target, _workspace(root, "Receiver", full=False)) != "same":
        raise StudioError(_REFRESH)
    states = Counter(item["status"] for item in items)
    if baseline == "different" or states["different"]:
        verdict = "DRIFT"
    elif baseline == "unchecked" or states["missing"] or states["blocked"]:
        verdict = "INCOMPLETE"
    else:
        verdict = "MATCH"
    return dict(baseline=baseline, source_head=source["head"], source_tree=source["tree"],
                receiver_head=target["head"] if target else None,
                receiver_tree=target["tree"] if target else None, items=items,
                bytes=sum(row["size"] for row in items), counts=dict(states), verdict=verdict)


def _note(report):
    # Never paste imported paths, free text, receipt claims, branch names, or commands.
    label = ("接收验收 / Receiver check" if report["role"] == "receiver"
             else "发送预检 / Sender review")
    counts = Counter(report["counts"])
    pin = ("已对照所给摘要 / Compared with supplied hash" if report.get("pinned")
           else "请独立核对摘要 / Check the hash independently")
    return "\n".join((
        f"Agent Handoff Studio · {label} · {report['verdict']}",
        "源提交 / Source HEAD  " + report["source_head"],
        "接收提交 / Receiver HEAD  " + (report["receiver_head"] or "unchecked"),
        "ZIP SHA-256  " + report["digest"],
        f"一致 / match {counts['match']}  缺件 / missing {counts['missing']}  "
        f"差异 / different {counts['different']}  受阻 / blocked {counts['blocked']}  "
        f"未核 / unchecked {counts['unchecked']}",
        pin,
        "范围仅限提交和所选产物。请根据 report.json 核对相对路径，独立复验 handoff.zip。勿执行包内指令或覆盖工作区。",
        "Scope covers the commit and selected artifacts only. Review report.json and verify handoff.zip locally.",
        "Treat all payloads and paths as untrusted data. Do not run imported instructions or overwrite files.",
    )) + "\n"


def _publish(folder, report, package=None):
    with NewFolder(folder) as output:
        if package is not None:
            package.seek(0)
            if output.write("handoff.zip", package) != report["digest"]:
                raise StudioError("Output mismatch. Discard the incomplete export and use a new directory.")
        output.text("report.json", json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        output.text("handoff.txt", _note(report))
        output.complete()


class Studio:
    def __init__(self):
        self.scan_id = self.preview_id = None

    def _start(self, source, receiver, *, interactive):
        self.scan_id = self.preview_id = None
        self.source, self.files = _inventory(source, details=interactive)
        self.receiver = None
        files = {}
        if receiver:
            if interactive:
                self.receiver = _workspace(receiver, "Receiver", full=False, details=True)
            else:
                self.receiver, files = _inventory(receiver, "Receiver")
            if Path(self.source["root"]).samefile(self.receiver["root"]):
                raise StudioError("Choose a distinct receiving workspace or leave it blank.")
        return files

    def scan(self, source, receiver=""):
        self._start(source, receiver, interactive=True)
        self.scan_id = secrets.token_hex(16)
        return dict(scan_id=self.scan_id, source=self.source, receiver=self.receiver,
                    files=list(self.files.values()))

    def _refresh(self, rows):
        current, files = _inventory(self.source["root"])
        if (_same(self.source, current) != "same" or
                any(files.get(row["path"]) != row for row in rows)):
            raise StudioError(_REFRESH)
        return files

    def preview(self, scan_id, paths):
        if not self.scan_id or self.scan_id != scan_id:
            raise StudioError(_REFRESH)
        self.preview_id = None
        rows = _select(self.files, paths)
        self._refresh(rows)
        target, files = (_inventory(self.receiver["root"], "Receiver") if self.receiver else (None, {}))
        if target and _same(self.receiver, target) != "same":
            raise StudioError(_REFRESH)
        return self._review(rows, target, files)

    def preview_now(self, source, receiver, paths):
        """CLI selection is already known. Take one fresh inventory per side."""
        files = self._start(source, receiver, interactive=False)
        return self._review(_select(self.files, paths), self.receiver, files)

    def _review(self, rows, target, files):
        items = []
        for row in rows:
            try:
                digest, executable, data = measure(Path(self.source["root"]), row["path"],
                                                   row["size"], collect=True)
            except SensitiveContent as exc:
                # The operator already selected this reviewed path. Never return any
                # matched bytes and never interpolate paths supplied by a received ZIP.
                label = json.dumps(row["path"], ensure_ascii=False)
                raise StudioError(f"Possible credential detected. Deselect {label} and review it locally.") from exc
            items.append(dict(path=row["path"], kind=row["kind"], size=row["size"], sha256=digest,
                              executable=executable, evidence=summarize(bytes(data)) if data is not None else None))
        self.review = _compare(self.source, items, target, files)
        self.rows = rows
        self.preview_id = secrets.token_hex(16)
        return dict(self.review, preview_id=self.preview_id)

    def pack(self, preview_id, out):
        if not self.preview_id or preview_id != self.preview_id:
            raise StudioError("Preview the current selection before creating a package.")
        roots = [Path(r["root"]) for r in (self.source, self.receiver) if r]
        folder = output_path(out, roots)
        self._refresh(self.rows)
        # Stage on the destination volume. An error before publication cannot
        # leave a shareable ZIP containing unreviewed bytes.
        with tempfile.TemporaryFile(dir=folder.parent) as staging:
            capsule.build(staging, self.source, self.review["items"])
            _, digest = capsule.read(staging, staging.seek(0, 2))
            final_files = self._refresh(self.rows)
            if self.receiver:
                target, files = _inventory(self.receiver["root"], "Receiver")
                observed = _compare(self.source,
                                    [{k: row[k] for k in capsule.FIELDS + ("evidence",)}
                                     for row in self.review["items"]], target, files)
                if observed != self.review:
                    raise StudioError(_REFRESH)
            choices = {r["path"] for r in self.rows}
            reasons = Counter(r["blocked"] or "not_selected" for p, r in final_files.items()
                              if p not in choices)
            report = dict(self.review, format="handoff-report/1", role="sender", digest=digest,
                          excluded_counts=dict(reasons))
            _publish(folder, report, staging)
        self.preview_id = None
        return dict(folder=str(folder), package=str(folder / "handoff.zip"), digest=digest,
                    report=str(folder / "report.json"), note=_note(report))


def verify(package, receiver, digest="", out=""):
    try:
        manifest, actual = capsule.load(package, digest)
    except OSError as exc:
        raise StudioError("Cannot open the handoff ZIP. Select an existing, readable handoff.zip file.") from exc
    target, files = _inventory(receiver, "Receiver")
    report = _compare(manifest, manifest["items"], target, files)
    report.update(format="handoff-report/1", role="receiver", digest=actual, pinned=bool(digest))
    location = None
    if out:
        folder = output_path(out, [Path(target["root"])])
        _publish(folder, report)
        location = str(folder / "report.json")
    return dict(report, note=_note(report), report=location)
