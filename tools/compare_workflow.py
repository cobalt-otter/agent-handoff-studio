"""Time trusted local Studio zipapps on one synthetic pair. Filesystem caches stay warm."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
import tempfile
import time

EXTRA = 2400
EXPECTED = {"checks/render.txt": "match", "dist/model.txt": "different", "dist/viewer.html": "missing"}


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def compare(root, apps, repeat):
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(root), "TMPDIR": str(root),
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": ""}
    samples = {label: {key: [] for key in ("preview", "pack", "verify")} for label in apps}

    def cli(label, stage, *args, expected=0):
        command = [sys.executable, "-I", "-B", "-X", "utf8", apps[label], stage, *args]
        start = time.perf_counter()
        result = subprocess.run(command, cwd=root, env=env, capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=90)
        elapsed = (time.perf_counter() - start) * 1000
        check(result.returncode == expected, f"{label} {stage} exited {result.returncode}")
        if stage in samples[label]:
            samples[label][stage].append(round(elapsed, 1))
        return json.loads(result.stdout)

    cli("before", "demo", "--out", "pair")
    source, receiver = "pair/source", "pair/receiver"
    for side in (source, receiver):
        folder = root / side / "dist" / "generated"
        folder.mkdir()
        for index in range(EXTRA):
            (folder / f"{index:04d}.txt").write_bytes(b"generated\n")
    selection = [source, "--receiver", receiver, *[arg for name in EXPECTED for arg in ("--pick", name)]]
    reference = None
    for turn in range(repeat):
        # Alternate order to balance filesystem cache and machine load.
        for label in (reversed(apps) if turn % 2 else apps):
            out = f"send-{turn}-{label}"
            preview = cli(label, "preview", *selection)
            sent = cli(label, "pack", *selection, "--out", out)
            sender = json.loads((root / out / "report.json").read_bytes())
            package = Path(out) / "handoff.zip"
            payload = (root / package).read_bytes()
            digest = sha256(payload).hexdigest()
            received = cli(label, "verify", package, "--receiver", receiver, "--digest", digest, expected=1)
            check(sent["digest"] == sender["digest"] == received["digest"] == digest and received["pinned"],
                  "Unverified package digest")
            rows = {r["path"]: r for r in preview["items"]}
            check(preview["baseline"] == "same" and preview["verdict"] == "DRIFT"
                  and {path: row["status"] for path, row in rows.items()} == EXPECTED
                  and rows["dist/model.txt"]["reason"] == "bytes"
                  and sender["excluded_counts"]["not_selected"] == EXTRA, "Unexpected fixture result")
            check(all(sender[k] == received[k] == value for k, value in preview.items()),
                  "Preview and reports disagree")
            evidence = (payload, sender, {k: v for k, v in received.items() if k not in ("note", "report")})
            if reference is None:
                reference = evidence
            check(reference == evidence, "ZIP bytes or report semantics changed between runs")

    return dict(platform=sys.platform, machine=platform.machine(), python=platform.python_version(),
                extra_ignored_per_side=EXTRA, counts=preview["counts"], handoff_sha256=digest,
                app_sha256={key: sha256(app.read_bytes()).hexdigest() for key, app in apps.items()},
                samples_ms=samples, median_ms={label: {k: median(v) for k, v in stages.items()}
                                               for label, stages in samples.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="trusted baseline .pyz")
    parser.add_argument("after", type=Path, nargs="?", help="trusted candidate .pyz")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    apps = {"before": args.before}
    if args.after:
        apps["after"] = args.after
    check(args.repeat > 0, "Use a positive repeat count")
    for name, path in apps.items():
        check(path.suffix == ".pyz" and path.is_file() and not path.is_symlink(),
              f"Provide a trusted regular .pyz file for {name}")
        apps[name] = path.resolve()
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(compare(Path(temp).resolve(), apps, args.repeat), indent=2))
