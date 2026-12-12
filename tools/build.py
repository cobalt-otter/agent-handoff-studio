"""Deterministic local build of the Studio app and companion material."""
import argparse
import ast
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
APP = "agent-handoff-studio.pyz"
START = "Start Agent Handoff Studio.command"
# Package only reviewed project files. Local scratch scripts and data must stay out.
MODULES = ("__init__", "__main__", "capsule", "errors", "evidence", "example", "policy",
           "recovery", "repo", "sandbox", "server", "workflow")
STATIC = ("app.js", "guide.html", "index.html", "messages.js", "style.css")
NOTICES = ("LICENSE", "NOTICE.md")
COMPANIONS = NOTICES + (
    "README.md", "README.zh-CN.md", "docs/receipts.md", "docs/design.md",
    "docs/verification.md", "docs/platforms.md", "examples/path-map.json",
    "studio/static/guide.html", "studio/static/style.css", "tools/" + START,
    "tools/verify_posix.py",
)


def source(relative):
    path = ROOT
    for segment in relative.split("/"):
        path /= segment
        if path.is_symlink():
            raise ValueError("Build inputs must not be links.")
    if not path.is_file():
        raise ValueError("Missing required input " + relative)
    return path.read_bytes()


def version():
    # Read a literal, without executing the package during the build.
    for node in ast.parse(source("studio/__init__.py")).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and getattr(node.targets[0], "id", None) == "__version__"):
            value = ast.literal_eval(node.value)
            if isinstance(value, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
                return value
    raise ValueError("Expected a three-part Studio version.")


def add(archive, name, blob, mode=0o644):
    member = ZipInfo(name)
    member.create_system = 3
    member.compress_type = archive.compression
    member.external_attr = (0o100000 | mode) << 16
    archive.writestr(member, blob)


def application():
    target = BytesIO()
    target.write(b"#!/usr/bin/env python3\n")
    paths = [f"studio/{name}.py" for name in MODULES]
    paths.extend("studio/static/" + name for name in STATIC)
    paths.extend(NOTICES)
    # Stored members make zipimport independent of zlib availability and version.
    with ZipFile(target, "w") as archive:
        add(archive, "__main__.py", b"from studio.__main__ import main\nraise SystemExit(main())\n")
        for relative in sorted(paths):
            add(archive, relative, source(relative))
    return target.getvalue()


def build(out, standalone, *, directory_only=False):
    files = {APP: application()}
    if not standalone:
        for relative in COMPANIONS:
            blob = source(relative)
            if relative.startswith("README"):
                blob = blob.replace(b"studio/static/guide.html", b"guide.html")
            name = relative.removeprefix("studio/static/")
            if name == "tools/" + START:
                name = START
            files[name] = blob
    out.mkdir(mode=0o755)
    for name, blob in files.items():
        item = out / name
        item.parent.mkdir(exist_ok=True)
        with item.open("xb") as stream:
            stream.write(blob)
        item.chmod(0o755 if name in (APP, START) else 0o644)
    if not standalone and not directory_only:
        release = out / ("agent-handoff-studio-" + version() + ".zip")
        with ZipFile(release, "x", compression=ZIP_DEFLATED) as archive:
            for name, blob in sorted(files.items()):
                add(archive, "agent-handoff-studio/" + name, blob,
                    0o755 if name in (APP, START) else 0o644)
        files[release.name] = release.read_bytes()
    with (out / "SHA256SUMS").open("x", encoding="ascii") as manifest:
        for name, blob in sorted(files.items()):
            manifest.write(sha256(blob).hexdigest() + "  " + name + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="a new directory")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--app-only", action="store_true", help="just the portable app and checksum")
    group.add_argument("--directory-only", action="store_true", help="app and documentation without a release ZIP")
    args = parser.parse_args()
    build(args.out, args.app_only, directory_only=args.directory_only)
