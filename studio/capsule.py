"""A strict, deterministic ZIP profile. Imported paths never become writes."""
import hashlib
import json
import re
import stat
import struct
from pathlib import Path
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from .errors import StudioError
from .evidence import summarize
from .policy import OVERLAP, MAX_FILE, MAX_ITEMS, MAX_TOTAL, blocked_path, guard_content, portable_key
from .sandbox import BLOCK, digest_file, local_path, measure, regular

FORMAT = "agent-handoff/1"
MANIFEST = "manifest.json"
MAX_MANIFEST = 2 * BLOCK
MAX_CENTRAL = 512 * 1024
MAX_PACKAGE = MAX_TOTAL + 4 * BLOCK
FIELDS = ("path", "kind", "size", "sha256", "executable")
_HEX = re.compile("[a-f0-9]{64}")
_OID = re.compile("[a-f0-9]{40}(?:[a-f0-9]{24})?")
_INVALID = "Invalid or damaged handoff ZIP. Request a fresh package and its SHA-256."


def _require(condition):
    if not condition:
        raise StudioError(_INVALID)


def _canonical(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _validate(manifest):
    _require(type(manifest) is dict and set(manifest) == {"format", "head", "tree", "items"})
    _require(manifest["format"] == FORMAT)
    _require(_OID.fullmatch(manifest["head"]) and _OID.fullmatch(manifest["tree"])
             and len(manifest["head"]) == len(manifest["tree"])
             and int(manifest["head"], 16) and int(manifest["tree"], 16))
    items = manifest["items"]
    _require(type(items) is list and 1 <= len(items) <= MAX_ITEMS)
    seen, folders, total, last = set(), set(), 0, ""
    for item in items:
        _require(type(item) is dict and set(item) == set(FIELDS))
        name = item["path"]
        _require(not blocked_path(name) and name > last)
        last = name
        key = portable_key(name)
        parts = key.split("/")
        parents = {"/".join(parts[:i]) for i in range(1, len(parts))}
        _require(key not in seen and key not in folders and not parents.intersection(seen))
        seen.add(key)
        folders.update(parents)
        _require(item["kind"] in ("untracked", "ignored") and type(item["executable"]) is bool)
        _require(_HEX.fullmatch(item["sha256"]) and type(item["size"]) is int
                 and 0 <= item["size"] <= MAX_FILE)
        total += item["size"]
        _require(total <= MAX_TOTAL)


def _member(name):
    info = ZipInfo(name)
    info.create_system = 3
    # Record original executable intent only in the manifest. No executable
    # ZIP permissions, even when the sender selected a runnable artifact.
    info.external_attr = (stat.S_IFREG | 0o600) << 16
    return info


def build(stream, source, items):
    manifest = dict(format=FORMAT, head=source["head"], tree=source["tree"],
                    items=[{k: item[k] for k in FIELDS} for item in items])
    _validate(manifest)
    with ZipFile(stream, "w", allowZip64=False) as archive:
        archive.writestr(_member(MANIFEST), _canonical(manifest))
        for item in manifest["items"]:
            with archive.open(_member("payload/" + item["path"]), "w") as output:
                digest, executable, _ = measure(Path(source["root"]), item["path"],
                                                item["size"], output)
                if digest != item["sha256"] or executable != item["executable"]:
                    raise StudioError("Selected bytes or mode changed since review. Preview again.")
    stream.flush()
    stream.seek(0)


def _directory(stream, size):
    # Bound the central directory *before* letting zipfile allocate its index.
    _require(22 < size <= MAX_PACKAGE)
    stream.seek(-22, 2)
    sig, disk, first, local, count, length, offset, comment = struct.unpack(
        "<4s4H2IH", stream.read(22))
    _require(sig == b"PK\x05\x06" and disk == first == comment == 0 and
             2 <= local == count <= MAX_ITEMS + 1 and length <= MAX_CENTRAL
             and offset + length == size - 22)
    stream.seek(offset)
    contents = stream.read(length)
    pos = 0
    for _ in range(count):
        _require(contents[pos:pos+4] == b"PK\x01\x02")
        made, version, flags, codec, clock, date = struct.unpack_from("<6H", contents, pos+4)
        name_len, extra, note, disk_no, attrs = struct.unpack_from("<5H", contents, pos+28)
        _require((made, version, codec, clock, date) == (0x0314, 20, 0, 0, 33)
                 and flags in (0, 0x800) and 0 < name_len <= 1040
                 and extra == note == disk_no == attrs == 0)
        pos += 46 + name_len
    _require(pos == length)
    return count, offset


def _structure(stream, archive, count, offset):
    members = archive.infolist()
    _require(len(members) == count)
    cursor = 0
    for info in members:
        _require(info.header_offset == cursor and info.filename == info.orig_filename
                 and info.compress_type == ZIP_STORED and info.file_size == info.compress_size
                 and info.flag_bits in (0, 2048) and not info.extra and not info.comment
                 and info.external_attr == _member(info.filename).external_attr
                 and info.create_system == 3 and info.file_size <= MAX_FILE)
        stream.seek(cursor)
        header = stream.read(30)
        sig, version, flags, codec, clock, date, crc, packed, raw, n, x = struct.unpack("<4s5H3I2H", header)
        _require(sig == b"PK\x03\x04" and not x and flags == info.flag_bits
                 and flags == (0 if info.filename.isascii() else 0x800)
                 and (version, codec, clock, date) == (20, 0, 0, 33)
                 and crc == info.CRC and packed == raw == info.file_size
                 and stream.read(n) == info.filename.encode("utf-8"))
        cursor += 30 + n + packed
    _require(cursor == offset)
    _require(members[0].filename == MANIFEST and members[0].file_size <= MAX_MANIFEST)
    return members


def read(stream, size, pin=""):
    """Validate the container before any lookup of names in the receiving tree."""
    try:
        if pin and (type(pin) is not str or not _HEX.fullmatch(pin.lower())):
            raise StudioError("Enter a complete 64-character SHA-256.")
        count, offset = _directory(stream, size)
        digest = digest_file(stream)
        if pin and pin.lower() != digest:
            raise StudioError("Package SHA-256 differs from the supplied digest. Stop and check the sender.")
        with ZipFile(stream) as archive:
            members = _structure(stream, archive, count, offset)
            raw = archive.read(members[0])
            manifest = json.loads(raw.decode("utf-8"))
            _validate(manifest)
            _require(_canonical(manifest) == raw and len(manifest["items"]) == count - 1)
            for item, member in zip(manifest["items"], members[1:]):
                _require(member.filename == "payload/" + item["path"]
                         and member.file_size == item["size"])
                hasher, tail = hashlib.sha256(), b""
                receipt = (member.filename.lower().endswith(".json") and member.file_size <= BLOCK)
                data = bytearray()
                with archive.open(member) as payload:
                    for chunk in iter(lambda: payload.read(BLOCK), b""):
                        guard_content(tail + chunk)
                        tail = chunk[-OVERLAP:]
                        hasher.update(chunk)
                        if receipt:
                            data.extend(chunk)
                _require(hasher.hexdigest() == item["sha256"])
                item["evidence"] = summarize(bytes(data)) if receipt else None
        return manifest, digest
    except StudioError:
        raise
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, BadZipFile,
            struct.error, NotImplementedError, RuntimeError, EOFError, OSError) as exc:
        raise StudioError(_INVALID) from exc


def load(path, pin=""):
    path = local_path(path)
    if (path.suffix.lower() != ".zip" or blocked_path(path.name)
            or any(blocked_path(p.name) == "sensitive" for p in path.parents if p.name)):
        raise StudioError("Select a local handoff .zip outside sensitive folders.")
    with regular(path, MAX_PACKAGE) as (stream, info):
        return read(stream, info.st_size, pin)
