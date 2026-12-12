"""Opt-in interoperability check with trusted, operator-specified release zipapps."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.evidence import summarize
from studio import example, workflow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run-preflight", "ship-receipt", "action-receipt"):
        parser.add_argument("--" + name, type=Path, required=True, help="trusted local .pyz")
    parser.add_argument("--scratch", type=Path, required=True, help="existing temporary parent directory")
    args = parser.parse_args()
    for path in (args.run_preflight, args.ship_receipt, args.action_receipt):
        if path.suffix != ".pyz" or not path.is_file():
            parser.error("supply three trusted .pyz files")

    with tempfile.TemporaryDirectory(dir=args.scratch.resolve()) as temp:
        root = Path(temp) / "producer"
        root.mkdir()
        # A boundary for RunPreflight's ancestor search. No working Git repository.
        (root / ".git").mkdir()
        env = {"HOME": temp, "USERPROFILE": temp, "TMPDIR": temp, "TMP": temp, "TEMP": temp,
               "PATH": "", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]

        def invoke(path, *arguments, exit_code=0):
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(path.resolve()), *arguments],
                cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
            )
            if result.returncode != exit_code:
                raise SystemExit(f"Expected exit {exit_code}, got {result.returncode}")
            return result.stdout

        def verify(data, expected):
            summary = summarize(data)
            if summary != expected:
                raise SystemExit(f"Expected {expected}, got {summary}")
            print(summary)

        preflight = invoke(args.run_preflight, "--format", "json", "--require", "network", exit_code=1)
        verify(preflight, "RunPreflight · reported 4 verified / 0 blocked / 12 unknown")
        invoke(args.ship_receipt, "demo", "--out", "release")
        shipped = (root / "release/receipt.json").read_bytes()
        verify(shipped, "ShipReceipt · reported PASS / assets PASS")
        changed = root / "changed"
        changed.mkdir()
        for filename in ("evidence.json", "expected.txt"):
            (changed / filename).write_bytes((root / "release" / filename).read_bytes())
        (changed / "downloaded.txt").write_bytes(b"synthetic drift")
        invoke(args.ship_receipt, "check", "--evidence", "changed/evidence.json", "--out", "replay",
               exit_code=1)
        verify((root / "replay/receipt.json").read_bytes(), "ShipReceipt · reported DRIFT / assets DRIFT")

        artifacts = {"preflight.json": preflight, "ship.json": shipped}
        for scenario, code, verdict, recorded, expected in (
            ("lost-retry", 0, "PASS", 1, 1),
            ("cancel-before", 0, "PASS", 0, 0),
            ("double-write", 1, "FAIL", 2, 1),
            ("ambiguous", 3, "UNKNOWN", "unknown", 1),
        ):
            data = invoke(args.action_receipt, "demo", scenario, "--json", exit_code=code)
            verify(data, f"ActionReceipt · reported {verdict} / effects {recorded} / expected {expected}")
            if scenario == "lost-retry":
                artifacts["action.json"] = data

        pair = example.create(Path(temp) / "practice")
        for side in ("source", "receiver"):
            for name, data in artifacts.items():
                (Path(pair[side]) / name).write_bytes(data)
        studio = workflow.Studio()
        scan = studio.scan(pair["source"], pair["receiver"])
        preview = studio.preview(scan["scan_id"], sorted(artifacts))
        package = studio.pack(preview["preview_id"], pair["out"])
        Path(pair["source"]).rename(Path(temp) / "retained")
        accepted = workflow.verify(package["package"], pair["receiver"], package["digest"])
        if (accepted["verdict"] != "MATCH" or accepted["items"] != preview["items"]
                or not all(item["evidence"] for item in accepted["items"])):
            raise SystemExit("Receipt handoff failed.")
        print("Three producer receipts independently compared with the sender offline · MATCH")


if __name__ == "__main__":
    main()
