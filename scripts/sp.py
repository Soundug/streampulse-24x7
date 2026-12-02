#!/usr/bin/env python3
"""StreamPulse helper: setup | lint | test | run | health | rotate | prune | clean | docker-build | docker-up"""
import argparse
import gzip
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"


def sh(*cmd):
    print("+", " ".join(map(str, cmd)))
    return subprocess.call(list(map(str, cmd)), cwd=ROOT)


def health(url, retries=1):
    for i in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                print(json.dumps(json.load(r), indent=2))
                return 0
        except urllib.error.HTTPError as e:
            print(f"UNHEALTHY ({e.code}): {e.read().decode()}")
        except OSError as e:
            print(f"UNREACHABLE: {e}")
        if i + 1 < retries:
            time.sleep(2)
    return 1


def rotate(max_mb, keep):
    """Rotate oversized *.log / *.jsonl in out/: gzip to name.N.gz, keep newest `keep`."""
    for f in list(OUT.glob("*.log")) + list(OUT.glob("*.jsonl")):
        if f.stat().st_size < max_mb * 1_000_000:
            continue
        for n in range(keep, 0, -1):
            src = f.with_name(f"{f.name}.{n}.gz")
            if src.exists():
                if n == keep:
                    src.unlink()
                else:
                    src.rename(f.with_name(f"{f.name}.{n + 1}.gz"))
        with open(f, "rb") as i, gzip.open(f.with_name(f"{f.name}.1.gz"), "wb") as o:
            shutil.copyfileobj(i, o)
        f.write_bytes(b"")  # truncate in place so open handles keep working
        print("rotated", f.name)
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cmd", choices=["setup", "lint", "test", "run", "health", "rotate", "prune", "clean",
                                   "docker-build", "docker-up"])
    p.add_argument("--url", default="http://127.0.0.1:8080/api/health")
    p.add_argument("--retries", type=int, default=1)
    p.add_argument("--max-mb", type=float, default=10)
    p.add_argument("--keep", type=int, default=5)
    p.add_argument("--keep-hours", type=float, default=24)
    a, extra = p.parse_known_args()
    py = sys.executable
    if a.cmd == "setup":
        return sh(py, "-m", "pip", "install", "-r", "requirements.txt", "-r", "requirements-dev.txt")
    if a.cmd == "lint":
        return sh(py, "-m", "ruff", "check", ".")
    if a.cmd == "test":
        return sh(py, "-m", "pytest", "-q", *extra)
    if a.cmd == "run":
        return sh(py, "-m", "streampulse.app", *extra)
    if a.cmd == "health":
        return health(a.url, a.retries)
    if a.cmd == "rotate":
        return rotate(a.max_mb, a.keep)
    if a.cmd == "prune":
        sys.path.insert(0, str(ROOT))
        from streampulse.db import Database
        print("deleted rows:", Database(OUT / "streampulse.db").prune(a.keep_hours))
        return 0
    if a.cmd == "clean":
        for d in [OUT, ROOT / ".pytest_cache", ROOT / ".ruff_cache", *ROOT.rglob("__pycache__")]:
            shutil.rmtree(d, ignore_errors=True)
        print("cleaned")
        return 0
    if a.cmd == "docker-build":
        return sh("docker", "build", "-t", "streampulse:latest", ".")
    if a.cmd == "docker-up":
        return sh("docker", "compose", "up", "-d", "--build")


if __name__ == "__main__":
    sys.exit(main())
