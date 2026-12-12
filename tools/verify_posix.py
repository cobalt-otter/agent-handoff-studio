"""Offline macOS/Linux smoke test for a trusted Studio zipapp. Emits path-free JSON."""
import argparse
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import platform
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile


class CheckFailed(Exception):
    """Only static diagnostics and exit codes may be included in evidence."""


def check(condition, message):
    if not condition:
        raise CheckFailed(message)


def loopback(app, options):
    assets = ["index.html", "guide.html", "style.css", "messages.js", "app.js"]
    with subprocess.Popen([*app, "serve"], **options) as server:
        try:
            # Read both flushed lines under one deadline. Never log the session URL.
            deadline = time.monotonic() + 10
            banner = b""
            while banner.count(b"\n") < 2:
                ready, _, _ = select.select([server.stdout], [], [], max(0, deadline - time.monotonic()))
                check(ready, "Local server startup timed out")
                chunk = os.read(server.stdout.fileno(), 2048)
                check(chunk and len(banner) < 4096, "Check permission to listen on loopback")
                banner += chunk
            address = re.fullmatch(rb"http://127\.0\.0\.1:(\d{1,5})/#[\w-]+", banner.splitlines()[1])
            check(address, "Expected a local session URL")
            with ZipFile(app[-1]) as archive:
                for asset in assets:
                    client = HTTPConnection("127.0.0.1", int(address[1]), timeout=5)
                    try:
                        client.request("GET", "/" if asset == "index.html" else "/" + asset)
                        response = client.getresponse()
                        expected = archive.read("studio/static/" + asset)
                        check(response.status == 200 and expected and response.read() == expected,
                              "Unexpected local resource: " + asset)
                    finally:
                        client.close()
        finally:
            server.send_signal(signal.SIGINT)
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                raise
        check(server.returncode == 0, "Server failed to stop cleanly")
    return assets


def probe(root, args, evidence):
    python = [sys.executable, "-I", "-B", "-X", "utf8"]
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(root), "TMPDIR": str(root),
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": ""}
    options = dict(cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                   stderr=subprocess.DEVNULL)

    def run(stage, command, expected=0):
        evidence["stage"] = stage
        result = subprocess.run(command, timeout=45, **options)
        check(result.returncode == expected, f"Expected exit {expected}, got {result.returncode}")
        return result.stdout

    def cli(command, *arguments, expected=0, stage=None):
        data = run(stage or command, [*app, command, *arguments], expected)
        return json.loads(data) if expected != 2 else None

    def version(name, command):
        value = run(name, [*command, "--version"]).decode().strip()
        check(re.fullmatch(r"[A-Za-z0-9_.+() -]{1,100}", value), "Unexpected version format")
        return value

    if args.pyz:
        evidence["stage"] = "supplied zipapp"
        check(args.pyz.suffix == ".pyz" and args.pyz.is_file() and not args.pyz.is_symlink(),
              "Provide a trusted regular .pyz file")
        artifact = args.pyz.resolve()
    else:
        evidence["stage"] = "build"
        build = Path(__file__).resolve().with_name("build.py")
        check(build.is_file() and not build.is_symlink(),
              "Source builder unavailable. Pass --pyz agent-handoff-studio.pyz for a trusted release.")
        run("build", [*python, build, "--app-only", "--out", "portable 应用"])
        artifact, = (root / "portable 应用").glob("*.pyz")
    app = [*python, artifact]
    evidence["pyz_sha256"] = sha256(artifact.read_bytes()).hexdigest()
    evidence["stage"] = "git"
    git = shutil.which("git", path=env["PATH"])
    check(git and Path(git).is_absolute(), "Install Git 2.39+ and add its absolute directory to PATH.")
    evidence["git"] = version("git", [git])
    evidence["version"] = version("version", app)
    cli("demo", "--out", "pair 示例")
    source, receiver = "pair 示例/source", "pair 示例/receiver"
    dist = root / source / "dist"
    (dist / "link.txt").symlink_to("model.txt")
    # Measure the actual temporary volume, including case-folding Linux mounts.
    (dist / "Case").mkdir()
    sensitive = not (dist / "case").exists()
    evidence["case_sensitive_directories"] = sensitive
    if sensitive:
        (dist / "case").mkdir()
        for name in ("Case", "case"):
            (dist / name / "same.txt").write_bytes(b"synthetic")

    scan = cli("scan", source, "--receiver", receiver)
    head = run("baseline", [git, "-C", source, "rev-parse", "HEAD"]).decode().strip()
    check(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", head)
          and scan["source"]["head"] == scan["receiver"]["head"] == head, "Unexpected demo baseline")
    evidence["head"] = head
    evidence["stage"] = "boundaries"
    rows = {row["path"]: row for row in scan["files"]}
    check(rows["README.md"]["kind"] == "tracked" and rows["dist/model.txt"]["kind"] == "ignored"
          and rows["checks/render.txt"]["kind"] == "untracked", "Unexpected Git boundaries")
    check(rows[".env.practice"]["blocked"] == "sensitive" and rows["dist/link.txt"]["blocked"] == "link",
          "Expected sensitive name and symbolic link exclusions")
    if sensitive:
        check(all(rows[f"dist/{name}/same.txt"]["blocked"] == "ambiguous" for name in ("Case", "case")),
              "Case-variant paths must be excluded")
    evidence["case_collision"] = "blocked" if sensitive else "not applicable"
    cli("preview", source, "--pick", "dist/link.txt", expected=2, stage="symlink")
    cli("preview", source, "--pick", ".env.practice", expected=2, stage="sensitive name")

    picks = ["--pick", "checks/render.txt", "--pick", "dist/model.txt", "--pick", "dist/viewer.html"]
    sent = cli("pack", source, *picks, "--out", "send")
    package = "send/handoff.zip"
    digest = sha256((root / package).read_bytes()).hexdigest()
    check(sent["digest"] == digest, "ZIP hash mismatch")
    verify = [package, "--receiver", receiver, "--digest"]
    report = cli("verify", *verify, digest, "--out", "receive", expected=1)
    items = {row["path"]: row for row in report["items"]}
    check(report["pinned"] and report["baseline"] == "same" and report["verdict"] == "DRIFT"
          and report["counts"] == {"match": 1, "different": 1, "missing": 1}
          and items["checks/render.txt"]["status"] == "match"
          and items["dist/model.txt"]["status"] == "different" and items["dist/model.txt"]["reason"] == "bytes"
          and items["dist/viewer.html"]["status"] == "missing", "Unexpected receiver verdict")
    evidence["verdict"] = report["verdict"]
    evidence["receiver"] = report["counts"]
    cli("verify", *verify, "0" * 64, expected=2, stage="wrong digest")
    cli("verify", *verify, digest, "--out", "send", expected=2, stage="existing output")
    check(sha256((root / package).read_bytes()).hexdigest() == digest, "Sender ZIP changed")
    for folder in ("send", "receive"):
        check(cli("audit", folder)["state"] == "COMPLETE", "Unexpected audit result")
    evidence["controls"] = ["sensitive name", "symlink", "wrong digest", "existing output"]
    evidence["audits"] = "both complete"
    if args.serve:
        evidence["stage"] = "loopback"
        evidence["served"] = loopback(app, options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pyz", type=Path, help="execute this trusted .pyz instead of building from source")
    parser.add_argument("--serve", action="store_true", help="also check five resources on 127.0.0.1")
    args = parser.parse_args()
    evidence = dict(platform=sys.platform, machine=platform.machine(), python=platform.python_version(),
                    mode="supplied" if args.pyz else "built", served=None, stage="setup", ok=False)
    try:
        check(sys.platform in ("darwin", "linux"), "Use macOS or Linux")
        with tempfile.TemporaryDirectory(prefix="Studio 临时 ") as temp:
            probe(Path(temp).resolve(), args, evidence)
        evidence.update(ok=True, stage="complete")
    except Exception as exc:
        # Raw exceptions and subprocess output may contain paths or the session fragment.
        evidence["error"] = str(exc) if isinstance(exc, CheckFailed) else type(exc).__name__
    print(json.dumps(evidence, indent=2))
    return 0 if evidence["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
