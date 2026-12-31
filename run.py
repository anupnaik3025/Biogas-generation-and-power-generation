"""Unified launcher: ensures the React frontend is built and runs the Flask + UI server."""

import os
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
FRONTEND_DIR = ROOT_DIR / "frontend"
DIST_INDEX = FRONTEND_DIR / "dist" / "index.html"


def _needs_build():
    if "--build" in sys.argv or not DIST_INDEX.exists():
        return True
    dist_mtime = DIST_INDEX.stat().st_mtime
    watch_paths = [
        FRONTEND_DIR / "index.html",
        FRONTEND_DIR / "package.json",
        FRONTEND_DIR / "vite.config.js",
        *(FRONTEND_DIR / "src").rglob("*"),
    ]
    return any(p.is_file() and p.stat().st_mtime > dist_mtime for p in watch_paths)


def build_frontend():
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    if not (FRONTEND_DIR / "node_modules").exists():
        print("Installing frontend dependencies...")
        subprocess.run([npm_cmd, "install"], cwd=FRONTEND_DIR, check=True)
    print("Building unified frontend bundle...")
    subprocess.run([npm_cmd, "run", "build"], cwd=FRONTEND_DIR, check=True)


def main():
    if _needs_build():
        build_frontend()
    from backend.app import start_server

    start_server()


if __name__ == "__main__":
    main()
