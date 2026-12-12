"""Fresh processes on synthetic local files. Does not flush filesystem caches."""
import argparse
from http.client import HTTPConnection
import hashlib
import json
from pathlib import Path
import statistics
from urllib.parse import urlsplit
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def benchmark(executable, repeat, serve=False):
    app = [sys.executable, "-I", str(executable.resolve())]
    measurements = {}

    def time_command(name, *args, runs=repeat):
        times = []
        for _ in range(runs):
            start = time.perf_counter()
            result = subprocess.run(app + list(args), capture_output=True, check=True, timeout=90)
            times.append(round((time.perf_counter() - start) * 1000, 1))
        if name:
            measurements[name] = {"median_ms": statistics.median(times), "samples_ms": times}
        return result.stdout

    time_command("version", "--version")
    if serve:
        times = []
        for _ in range(repeat):
            start = time.perf_counter()
            with subprocess.Popen(app + ["serve"], stdout=subprocess.PIPE, text=True) as process:
                try:
                    process.stdout.readline()
                    address = urlsplit(process.stdout.readline().strip())
                    assert address.hostname == "127.0.0.1"
                    for path in ("/", "/style.css", "/messages.js", "/app.js"):
                        client = HTTPConnection(address.netloc, timeout=5)
                        try:
                            client.request("GET", path)
                            response = client.getresponse()
                            assert response.status == 200 and response.read()
                        finally:
                            client.close()
                    times.append(round((time.perf_counter() - start) * 1000, 1))
                finally:
                    process.terminate()
        measurements["serve_4_resources"] = {"median_ms": statistics.median(times), "samples_ms": times}
    with tempfile.TemporaryDirectory() as temp:
        trial = Path(temp).resolve() / "synthetic"
        data = json.loads(time_command(None, "demo", "--out", str(trial), runs=1))
        source = Path(data["source"])
        time_command("scan_7", "scan", str(source))
        bulk = source / "dist" / "generated"
        bulk.mkdir()
        for i in range(2000):
            (bulk / f"{i:04d}.txt").write_bytes(b"generated\n")
        with (source / "dist" / "oversize.bin").open("xb") as sparse:
            sparse.truncate(4 * 1024**3)
        scan = json.loads(time_command("scan_2008_with_4GiB_sparse", "scan", str(source)))
        assert len(scan["files"]) == 2008
        assert any(r["blocked"] == "oversize" and r["size"] == 4*1024**3 for r in scan["files"])
        payload = source / "dist" / "sample.bin"
        payload.write_bytes(hashlib.shake_256(b"fixed synthetic build").digest(8*1024**2))
        preview = json.loads(time_command("preview_8MiB", "preview", str(source),
                                          "--pick", "dist/sample.bin", runs=3))
        assert preview["items"][0]["size"] == 8*1024**2
        pack = json.loads(time_command("pack_8MiB", "pack", str(source), "--pick", "dist/sample.bin",
                                       "--out", data["out"], runs=1))
        result = json.loads(time_command("verify_8MiB", "verify", pack["package"], "--receiver", str(source),
                                         "--digest", pack["digest"], runs=3))
        assert result["verdict"] == "MATCH"
    return measurements


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pyz", type=Path)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--serve", action="store_true", help="also measure loopback UI resources")
    args = parser.parse_args()
    print(json.dumps(benchmark(args.pyz, args.repeat, args.serve), indent=2))
