"""Local, read-only Git inventory for ordinary and linked POSIX worktrees.

The user selects an existing local checkout with trusted Git internals. We
never run Git in an imported directory, checkout files, or inspect working
file contents. Git itself reads metadata, commit objects and ignore rules.
A hostile or concurrently rewritten .git database is outside this boundary.
"""
import os
from pathlib import Path
import re
import selectors
import shutil
import stat
import subprocess
import sys
import time
import unicodedata

from .errors import StudioError
from .policy import MAX_FILE, blocked_path, inventory_checker, portable_key
from .sandbox import directory as open_directory, local_path

MAX_ENTRIES = 50_000
MAX_BYTES = 16 * 1024 * 1024
TIMEOUT = 15
_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_UNSAFE = "Unsupported or unsafe Git metadata. Use a conventional local checkout."


def _existing(path):
    path = local_path(path)
    path.stat()
    return path


def _regular(path, limit=None):
    """If present, require a private regular file, never a link or FIFO."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            (limit is not None and info.st_size > limit)):
        raise StudioError(_UNSAFE)
    return True


def _pointer(path):
    if not _regular(path, 8192):
        raise StudioError(_UNSAFE)
    return path.read_text(encoding="utf-8").rstrip("\r\n")


def _layout(root):
    root = _existing(root)
    dotgit = root / ".git"
    if dotgit.is_symlink():
        raise StudioError(_UNSAFE)
    if dotgit.is_dir():
        if _regular(dotgit / "commondir"):
            raise StudioError(_UNSAFE)
        return root, dotgit, dotgit
    if not dotgit.exists():
        raise StudioError("Select the root of a Git worktree with an existing commit.")
    pointer = _pointer(dotgit)
    if not pointer.startswith("gitdir: "):
        raise StudioError(_UNSAFE)
    local = _existing(root / pointer[8:])
    if local.parent.name != "worktrees" or local.parent.parent.name != ".git":
        raise StudioError(_UNSAFE)
    common = _existing(local / _pointer(local / "commondir"))
    if common != local.parent.parent or _existing(local / _pointer(local / "gitdir")) != dotgit:
        raise StudioError(_UNSAFE)
    return root, local, common


def common_dir(root: Path) -> Path:
    """Return the containing repository's .git directory, including for links."""
    try:
        return _layout(root)[2]
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise StudioError(_UNSAFE) from exc


def _exchange(process, data):
    """Bound both pipes without buffering unlimited Git output or temp files."""
    deadline = time.monotonic() + TIMEOUT
    output = bytearray()
    pending = memoryview(data)
    with selectors.DefaultSelector() as streams:
        streams.register(process.stdout, selectors.EVENT_READ)
        if pending:
            streams.register(process.stdin, selectors.EVENT_WRITE)
        while streams.get_map():
            events = streams.select(deadline - time.monotonic())
            if not events or time.monotonic() > deadline:
                raise StudioError("Local Git exceeded the time limit.")
            for key, event in events:
                if event == selectors.EVENT_WRITE:
                    pending = pending[os.write(key.fd, pending[:512]):]
                    if not pending:
                        streams.unregister(key.fileobj)
                        key.fileobj.close()
                else:
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        streams.unregister(key.fileobj)
                    output += chunk
                    if len(output) > MAX_BYTES:
                        raise StudioError("Git output exceeds the 16 MiB preview limit.")
    process.wait(timeout=deadline - time.monotonic())
    return bytes(output).decode("utf-8")


class _Repo:
    def __init__(self, root):
        self.root, self.local, self.common = _layout(root)
        self.git = shutil.which("git")
        if not self.git or not Path(self.git).is_absolute():
            raise StudioError("Install Git on an absolute PATH before inspecting worktrees.")
        for folder in ("objects", "objects/info", "objects/pack", "info", "refs", "refs/heads", "worktrees"):
            if (self.common / folder).is_symlink():
                raise StudioError(_UNSAFE)
        for name in ("objects/info/alternates", "objects/info/http-alternates"):
            if _regular(self.common / name):
                raise StudioError(_UNSAFE)
        # Even a read-only ls-files refreshes sharedindex.* mtimes in Git.
        # Detect these files before invoking Git, including stale split bases.
        for directory in {self.local, self.common}:
            with os.scandir(directory) as entries:
                if any(entry.name.casefold().startswith("sharedindex.") for entry in entries):
                    raise StudioError("Split indexes are unsupported. Use a separate full-index checkout.")
        _regular(self.local / "index")
        _regular(self.local / "HEAD", 8192)
        _regular(self.common / "packed-refs")
        _regular(self.common / "info/exclude", MAX_BYTES)
        for path in {self.common / "config", self.common / "config.worktree",
                     self.local / "config.worktree"}:
            if _regular(path, 1024 * 1024):
                # Read names only, with no repository discovery or config includes.
                _, keys = self.run("config", "--file", str(path), "--no-includes",
                                   "--name-only", "--list", "-z", isolated=True)
                for key in keys.lower().split("\0"):
                    if (key.startswith(("include.", "includeif.")) or
                            key in ("core.worktree", "core.excludesfile", "extensions.partialclone")
                            or key.endswith(".promisor")):
                        raise StudioError("Git config includes, redirected worktrees, custom "
                                          "excludes and partial clones are unsupported.")

    def run(self, *args, data=b"", allowed=(0,), isolated=False):
        env = {
            "PATH": os.defpath, "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1",
            "GIT_ALLOW_PROTOCOL": "", "GIT_DIR": os.devnull if isolated else str(self.local),
        }
        if not isolated:
            env["GIT_WORK_TREE"] = str(self.root)
        command = [
            self.git, "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false",
            "-c", "core.hooksPath=" + os.devnull, "-c", "core.excludesFile=" + os.devnull,
            "-c", "core.attributesFile=" + os.devnull, "-c", "credential.helper=",
            "-c", "protocol.allow=never", "-c", "maintenance.auto=false",
            "-c", "core.splitIndex=false", *args,
        ]
        with subprocess.Popen(command, cwd=self.root, env=env,
                              stdin=subprocess.PIPE if data else subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                result = _exchange(proc, data)
            finally:
                if proc.poll() is None:
                    proc.kill()
            if proc.returncode not in allowed:
                raise StudioError("Git could not inspect this checkout. Check the Git version, "
                                  "permissions and committed HEAD.")
            return proc.returncode, result

    def identity(self, *, details=True):
        _, head = self.run("rev-parse", "--verify", "HEAD^{commit}")
        head = head.strip()
        if not _OID.fullmatch(head):
            raise StudioError(_UNSAFE)
        _, tree = self.run("rev-parse", "--verify", head + "^{tree}")
        if not _OID.fullmatch(tree.strip()):
            raise StudioError(_UNSAFE)
        result = dict(root=str(self.root), head=head, tree=tree.strip())
        if details:
            _, ref = self.run("symbolic-ref", "--quiet", "HEAD", allowed=(0, 1))
            marker = self.root / ".worktreeinclude"
            result.update(branch=ref.strip().removeprefix("refs/heads/") or None,
                          include=not marker.is_symlink() and marker.is_file())
        return result

    def worktrees(self):
        _, records = self.run("worktree", "list", "--porcelain", "-z")
        result = []
        for record in records.split("\0\0"):
            if not record:
                continue
            fields = dict(field.split(" ", 1) for field in record.split("\0") if " " in field)
            head = fields.get("HEAD")
            if "worktree" not in fields or (head and not _OID.fullmatch(head)):
                raise StudioError(_UNSAFE)
            result.append(dict(path=fields["worktree"], head=head if head and int(head, 16) else None,
                               branch=fields.get("branch", "").removeprefix("refs/heads/") or None))
        return result

    def tracked(self, check_path):
        # The index can differ from HEAD. A staged removal must never turn a
        # previously committed path or gitlink into an eligible local artifact.
        _, tree = self.run("ls-tree", "-rz", "HEAD")
        committed = {}
        for entry in tree.split("\0"):
            if not entry:
                continue
            metadata, _, path = entry.partition("\t")
            mode, _, oid = metadata.split(" ")
            committed[path] = (mode, oid)
            if len(committed) > MAX_ENTRIES:
                raise StudioError("Committed tree exceeds the 50,000 entry limit.")
        _, entries = self.run("ls-files", "--stage", "-z")
        result = {}
        for entry in entries.split("\0"):
            if not entry:
                continue
            metadata, _, path = entry.partition("\t")
            mode, oid, stage = metadata.split(" ")
            prior = committed.get(path)
            gitlink = mode == "160000" or (prior and prior[0] == "160000")
            kind = "submodule" if gitlink else "tracked"
            reason = "submodule" if gitlink else check_path(path)
            if not reason and prior != (mode, oid):
                reason = "staged"
            if mode == "120000":
                reason = "link"
            if stage != "0":
                reason = "conflict"
            result[path] = dict(path=path, kind=kind, size=None, blocked=reason or "missing")
            if len(result) > MAX_ENTRIES:
                raise StudioError("Inventory exceeds the 50,000 entry limit.")
        for path, (mode, _) in committed.items():
            if path not in result:
                gitlink = mode == "160000"
                result[path] = dict(path=path, kind="submodule" if gitlink else "tracked",
                                    size=None, blocked="submodule" if gitlink else "head_only")
                if len(result) > MAX_ENTRIES:
                    raise StudioError("Inventory exceeds the 50,000 entry limit.")
        return result

    def classify(self, rows):
        # check-ignore cannot use --literal-pathspecs. Prefixing ./ protects
        # names beginning with ':' from Git's pathspec magic parser.
        data = bytearray()
        for path, row in rows.items():
            if row["kind"] == "untracked":
                data += b"./" + path.encode("utf-8") + b"\0"
                if len(data) > MAX_BYTES:
                    raise StudioError("File names exceed the 16 MiB preview limit.")
        if data:
            _, ignored = self.run("check-ignore", "--no-index", "-z", "--stdin",
                                  data=data, allowed=(0, 1))
            for name in ignored.split("\0"):
                if name:
                    if not name.startswith("./") or name[2:] not in rows:
                        raise StudioError(_UNSAFE)
                    rows[name[2:]]["kind"] = "ignored"


def _at(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _inventory(repo):
    check_path = inventory_checker()
    rows = repo.tracked(check_path)
    # Decomposed and case-variant names on macOS can address a tracked
    # gitlink or symlink. Never descend on a possible alias.
    aliases = {portable_key(p): p for p in rows} if sys.platform == "darwin" else {}
    visited = 0
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def scan(directory, prefix):
        nonlocal visited
        rules = _at(directory, ".gitignore")
        if rules and (not stat.S_ISREG(rules.st_mode) or rules.st_nlink != 1
                      or rules.st_size > MAX_BYTES):
            raise StudioError("Unsafe or oversized .gitignore. Check local ignore rules.")
        with os.scandir(directory) as entries:
            for entry in entries:
                name = entry.name
                if name == ".git":
                    continue
                visited += 1
                if visited > MAX_ENTRIES:
                    raise StudioError("Inventory exceeds the 50,000 entry limit.")
                path = prefix + name
                tracked = rows.get(path)
                alias = aliases.get(portable_key(path)) if aliases else None
                if not tracked and alias and alias in rows and (
                        unicodedata.normalize("NFC", alias) == unicodedata.normalize("NFC", path)):
                    tracked = rows[path] = rows.pop(alias)
                    tracked["path"] = path
                if tracked and tracked["kind"] == "submodule":
                    continue
                reason = check_path(path)
                if not tracked and alias:
                    reason = "conflict"
                if tracked and tracked["blocked"] in ("link", "conflict", "staged", "head_only"):
                    reason = tracked["blocked"]
                info = _at(directory, name)
                size = None
                if info is None:
                    reason = "missing"
                elif stat.S_ISLNK(info.st_mode):
                    reason = "link"
                elif stat.S_ISDIR(info.st_mode):
                    if tracked:
                        reason = reason or "conflict"
                    if not reason:
                        try:
                            child = os.open(name, flags, dir_fd=directory)
                        except PermissionError:
                            reason = "unreadable"
                        else:
                            try:
                                if _at(child, ".git") or all(_at(child, n) for n in
                                                             ("HEAD", "objects", "refs")):
                                    reason = "nested"
                                else:
                                    scan(child, path + "/")
                                    continue
                            finally:
                                os.close(child)
                elif stat.S_ISREG(info.st_mode):
                    size = info.st_size
                    if info.st_nlink != 1:
                        reason = "hardlink"
                    elif not info.st_mode & 0o444:
                        reason = "unreadable"
                    elif size > MAX_FILE:
                        reason = reason or "oversize"
                else:
                    reason = "special"
                rows[path] = dict(path=path, kind="tracked" if tracked else "untracked",
                                  size=size, blocked=reason)
                if len(rows) > MAX_ENTRIES:
                    raise StudioError("Inventory exceeds the 50,000 entry limit.")

    with open_directory(repo.root) as directory:
        scan(directory, "")
    repo.classify(rows)
    return [rows[path] for path in sorted(rows)]


def _inspect(root, full, details):
    try:
        repo = _Repo(root)
        result = repo.identity(details=details)
        if full:
            if details:
                result["worktrees"] = repo.worktrees()
            result["files"] = _inventory(repo)
            if result["head"] != repo.run("rev-parse", "--verify", "HEAD^{commit}")[1].strip():
                raise StudioError("HEAD changed during inspection. Refresh the inventory.")
        return result
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise StudioError("Select the root of an existing Git worktree. Check the directory path.") from exc
    except (OSError, UnicodeError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise StudioError("Cannot read this repository safely. Check paths, UTF-8 and permissions.") from exc


def identity(root: Path, *, details=True) -> dict:
    return _inspect(root, False, details)


def inspect_repo(root: Path, *, details=True) -> dict:
    return _inspect(root, True, details)


def bundle_info(root: Path, bundle: Path) -> dict:
    """Check native bundle prerequisites and advertised tips, not pack integrity."""
    try:
        repo = _Repo(root)
        path = _existing(bundle)
        if (path.suffix.lower() != ".bundle" or blocked_path(path.name)
                or any(blocked_path(part) == "sensitive" for part in path.parts[1:-1])
                or not _regular(path)):
            raise StudioError("Select a regular, non-sensitive .bundle file.")
        head = repo.identity()["head"]
        status, _ = repo.run("bundle", "verify", "--quiet", str(path), allowed=(0, 1))
        _, tips = repo.run("bundle", "list-heads", str(path))
        return dict(verified=status == 0,
                    contains_head=any(line.partition(" ")[0] == head for line in tips.split("\n")))
    except (OSError, UnicodeError, RuntimeError, subprocess.TimeoutExpired) as exc:
        raise StudioError("Cannot read the selected Git bundle safely.") from exc
