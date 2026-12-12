"""Read regular files by descriptor. Publish only into private, new folders."""
import hashlib
import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path

from .errors import StudioError
from .policy import OVERLAP, MAX_FILE, blocked_path, guard_content

BLOCK = 1024 * 1024
_DIR_FD_OPS = frozenset((os.open, os.mkdir, os.stat))


def require_platform():
    """Check before dispatch. Never substitute weaker flags on unsupported hosts."""
    if sys.platform == "win32" or os.name == "nt":
        reason = "Native Windows is unsupported."
        reason_zh = "暂不支持原生 Windows。"
    elif (sys.platform not in ("linux", "darwin") or os.name != "posix"
          or not all(getattr(os, name, 0) for name in ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK"))
          or not _DIR_FD_OPS.issubset(getattr(os, "supports_dir_fd", ()))
          or os.stat not in getattr(os, "supports_follow_symlinks", ())
          or os.scandir not in getattr(os, "supports_fd", ())):
        reason = "Unsupported platform or missing POSIX file safeguards."
        reason_zh = "当前平台不受支持，或 Python 缺少必要的 POSIX 文件访问保护。"
    else:
        return
    raise StudioError(
        f"{reason} Use Python 3.9+ on macOS or Linux with directory descriptors and O_NOFOLLOW.\n"
        f"{reason_zh}请在支持目录文件描述符和 O_NOFOLLOW 的 macOS 或 Linux 上使用 Python 3.9+。")


def _read_flags():
    return os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def local_path(value):
    require_platform()
    if not isinstance(value, (str, Path)) or not str(value).strip() or "\x00" in str(value):
        raise StudioError("Enter a local path.")
    # Do not normalize away a symlink/.. pair. Resolve only system-owned aliases.
    path = Path(value).expanduser().absolute()
    if sys.platform == "darwin" and len(path.parts) >= 2 and path.parts[1] in ("tmp", "var", "etc"):
        alias = Path("/", path.parts[1])
        if alias.is_symlink() and alias.resolve() == Path("/private", alias.name):
            path = Path("/private", *path.parts[1:])
    cursor = Path("/")
    for part in path.parts[1:]:
        if part == "..":
            cursor = cursor.parent
        else:
            cursor /= part
            if cursor.is_symlink():
                raise StudioError("Use a direct path without symbolic links.")
    return cursor


@contextmanager
def directory(path, *, descend=None):
    require_platform()
    flags = _read_flags() | os.O_DIRECTORY
    descriptor = os.open("/", flags)
    try:
        for index, name in enumerate(path.parts[1:], 1):
            child = os.open(name, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            if descend is not None and index >= descend:
                def present(key):
                    try:
                        os.stat(key, dir_fd=descriptor, follow_symlinks=False)
                        return True
                    except FileNotFoundError:
                        return False
                if present(".git") or all(present(key) for key in ("HEAD", "objects", "refs")):
                    raise StudioError("Cannot cross a nested repository.")
        yield descriptor
    finally:
        os.close(descriptor)


def stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mode,
            info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)


@contextmanager
def regular(path, limit, *, root=None):
    """No symlinks, hardlinks, special files, or crossing into nested checkouts."""
    with directory(path.parent, descend=len(root.parts) if root else None) as parent:
        before = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise StudioError("Expected a size-limited regular file with one link.")
        with os.fdopen(os.open(path.name, _read_flags(), dir_fd=parent), "rb") as handle:
            def stable():
                now = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                if stamp(os.fstat(handle.fileno())) != stamp(before) or stamp(now) != stamp(before):
                    raise StudioError("A file changed during inspection. Scan again.")
            stable()
            yield handle, before
            stable()


def digest_file(handle):
    handle.seek(0)
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(BLOCK), b""):
        digest.update(chunk)
    return digest.hexdigest()


def measure(root, name, size, sink=None, *, collect=False):
    """Stream a selected file once. A sink must be private until all checks pass."""
    if blocked_path(name):
        raise StudioError("This path cannot be shared.")
    accumulator = bytearray() if collect and name.lower().endswith(".json") and size <= BLOCK else None
    with regular(root / name, MAX_FILE, root=root) as (stream, info):
        if info.st_size != size:
            raise StudioError("File size changed. Scan again.")
        digest, count, tail = hashlib.sha256(), 0, b""
        while True:
            data = stream.read(BLOCK)
            if not data:
                break
            count += len(data)
            if count > size:
                raise StudioError("File grew during inspection. Scan again.")
            guard_content(tail + data)
            tail = data[-OVERLAP:]
            digest.update(data)
            if accumulator is not None:
                accumulator.extend(data)
            if sink is not None:
                sink.write(data)
        if count != size:
            raise StudioError("File changed while reading. Scan again.")
        return digest.hexdigest(), bool(info.st_mode & 0o111), accumulator


def output_path(value, forbidden=()):
    path = local_path(value)
    if any(blocked_path(part) == "sensitive" for part in path.parts[1:]):
        raise StudioError("Choose a destination outside sensitive folders.")
    if not path.name or path.exists() or not path.parent.is_dir():
        raise StudioError("Choose a new folder under an existing directory. Existing folders are never reused.")
    for parent in path.parents:
        if (parent.name.casefold() == ".git" or (parent / ".git").is_symlink()
                or (parent / ".git").exists() or ((parent / "HEAD").is_file()
                and (parent / "objects").is_dir() and (parent / "refs").is_dir())):
            raise StudioError("Choose an output folder outside Git workspaces and metadata.")
        for root in forbidden:
            if parent == root or parent.samefile(root):
                raise StudioError("Choose an output folder outside both workspaces.")
    return path


class NewFolder:
    """Create-only writer pinned to a directory handle. SHA256SUMS is written last."""

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        with directory(self.path.parent) as parent:
            os.mkdir(self.path.name, 0o700, dir_fd=parent)
            self.fd = os.open(self.path.name, _read_flags() | os.O_DIRECTORY, dir_fd=parent)
        self.sums = []
        return self

    def __exit__(self, *args):
        os.close(self.fd)

    def write(self, name, source):
        if blocked_path(name) or "/" in name:
            raise StudioError("Output must use a safe leaf name.")
        digest = hashlib.sha256()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(name, flags, 0o600, dir_fd=self.fd), "wb") as dest:
            for chunk in iter(lambda: source.read(BLOCK), b""):
                dest.write(chunk)
                digest.update(chunk)
            dest.flush()
            os.fsync(dest.fileno())
        self.sums.append(digest.hexdigest() + "  " + name + "\n")
        return digest.hexdigest()

    def text(self, name, value):
        from io import BytesIO
        return self.write(name, BytesIO(value.encode("utf-8")))

    def complete(self):
        self.text("SHA256SUMS", "".join(self.sums))
        os.fsync(self.fd)
