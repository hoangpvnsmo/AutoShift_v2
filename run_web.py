"""Optional web entry point; existing run_*.py scripts remain unchanged."""

import argparse
import errno
import json
import os
from pathlib import Path
import socket
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent


def running_autoshift(url):
    """Recognize our API without importing it or opening its database."""
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(url + "/api/health", timeout=2) as response:
            health = json.load(response)
        with opener.open(url + "/openapi.json", timeout=2) as response:
            schema = json.load(response)
        return (
            health.get("status") == "ok"
            and schema.get("info", {}).get("title") == "AutoShift Web v1"
        )
    except (OSError, URLError, ValueError, AttributeError):
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description="AutoShift Web v1")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    family = socket.AF_INET6 if ":" in args.host else socket.AF_INET
    browser_host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(args.host, args.host)
    if ":" in browser_host:
        browser_host = f"[{browser_host}]"

    # Reserve the port BEFORE FastAPI lifespan can initialize the DB/jobs.
    # Passing this same socket to Uvicorn also avoids a check-then-bind race.
    with socket.socket(family, socket.SOCK_STREAM) as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((args.host, args.port))
        except OSError as exc:
            if (
                exc.errno != errno.EADDRINUSE
                and getattr(exc, "winerror", None) != 10048
            ):
                raise
            url = f"http://{browser_host}:{args.port}"
            if running_autoshift(url):
                print(f"AutoShift is already running: {url}")
                print(
                    "Open this address in your browser. No second server was started."
                )
                return 0
            print(f"Port {args.port} is in use by another application.")
            print(
                "Stop that application or choose another --port with a separate AUTOSHIFT_WEB_DATABASE."
            )
            return 1

        import uvicorn

        if not (ROOT / "frontend/dist/index.html").is_file():
            print(
                "Frontend is not built. Stop with Ctrl+C, run python setup_web.py, "
                "then start python run_web.py again.",
                flush=True,
            )
        port = listener.getsockname()[1]
        print(f"AutoShift: http://{browser_host}:{port}", flush=True)
        config = uvicorn.Config("autoshift_web.api:app", host=args.host, port=port)
        uvicorn.Server(config).run(sockets=[listener])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
