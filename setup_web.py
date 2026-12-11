"""Install optional web dependencies and build Vue. No changes to core runners."""

from pathlib import Path
import argparse
import os
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description="Prepare AutoShift Web")
    parser.add_argument(
        "--build-only", action="store_true", help="Skip Python dependency installation"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if not args.build_only:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "-r",
                str(root / "requirements-web.txt"),
            ],
            check=True,
        )
    node = shutil.which("node")
    if not node:
        portable = sorted((root / ".tools").glob("node-*-win-x64/node.exe"))
        node = str(portable[-1]) if portable else None
    if not node:
        raise SystemExit(
            "Install Node.js 22.18+ (https://nodejs.org), reopen Terminal and run python setup_web.py again."
        )
    npm_cli = Path(node).resolve().parent / "node_modules/npm/bin/npm-cli.js"
    if not npm_cli.is_file():
        raise SystemExit(
            "Cannot find npm next to Node.js. Install the official Node.js distribution."
        )
    env = {
        **os.environ,
        "PATH": str(Path(node).parent) + os.pathsep + os.environ.get("PATH", ""),
    }
    for arguments in (("ci",), ("run", "build")):
        subprocess.run(
            [node, str(npm_cli), *arguments], cwd=root / "frontend", env=env, check=True
        )
    print("Ready. Run: python run_web.py  |  Open: http://127.0.0.1:8000")


if __name__ == "__main__":
    main()
