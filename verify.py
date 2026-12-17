"""Verification entry point. No live credentials or paid calls are needed."""
import argparse
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError

from run import API, ROOT


def run(*arguments, cwd=ROOT):
    print(">", *arguments, flush=True)
    subprocess.run([sys.executable, *arguments], cwd=cwd, check=True)


def http_check():
    """Use disposable data and require the normal demo ports to be free."""
    import socket
    from run import FRONTS, HOST
    from smoke import call, main

    for port in (*FRONTS, 8000):
        with socket.socket() as check:
            if check.connect_ex((HOST, port)) == 0:
                raise SystemExit(f"Port {port} is in use. Stop the demo before running --http.")
    with TemporaryDirectory() as folder:
        process = subprocess.Popen([sys.executable, __file__, "--test-server", folder], cwd=ROOT,
                                   stdout=subprocess.DEVNULL)
        try:
            for _ in range(150):
                if process.poll() is not None:
                    raise RuntimeError("Test server exited during startup")
                try:
                    if call("/health/ready")["database"] == "ready":
                        break
                except (URLError, ConnectionError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("Test server did not become ready")
            main()
        finally:
            (Path(folder) / "stop.request").touch()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--http", action="store_true", help="Also start a disposable loopback demo")
    parser.add_argument("--test-server", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.environ.update(DEEPSEEK_API_KEY="dummy-offline", PYTHONUTF8="1")
    if args.test_server:
        import run as demo
        demo.LOCAL = args.test_server
        demo.STOP = demo.LOCAL / "stop.request"
        demo.serve(False)
    else:
        run("-m", "unittest", "discover", "-s", "tests", cwd=API)
        run("evaluate.py", "--check")
        run("check_agent.py")
        run("check_deepseek.py")
        if args.http:
            http_check()
        print("Verification passed.")
