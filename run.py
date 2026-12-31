"""Unified launcher: ensures MySQL & React build are ready, then serves the app via Waitress."""

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

FRONTEND_DIR = ROOT_DIR / "frontend"
DIST_INDEX = FRONTEND_DIR / "dist" / "index.html"


def _port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ensure_mysql_running():
    """Start local MySQL automatically on Windows if MySQL mode is active and 3306 is not listening."""
    from dotenv import load_dotenv

    load_dotenv(ROOT_DIR / "backend" / ".env")
    backend = os.getenv("DB_BACKEND", "auto").strip().lower()
    if backend == "sqlite" or (backend == "auto" and not os.getenv("DB_HOST")):
        return

    host = os.getenv("DB_HOST", "127.0.0.1")
    port = int(os.getenv("DB_PORT", "3306"))

    if _port_open(host, port):
        return

    if os.name != "nt" or host not in ("127.0.0.1", "localhost"):
        return

    candidates = [
        (
            Path(r"C:\Users\hp\Pictures\smart-crop-advisor\.mysql-portable\mysql-8.4.3-winx64\bin\mysqld.exe"),
            Path(r"C:\Users\hp\Pictures\smart-crop-advisor\.mysql-portable\mysql-8.4.3-winx64"),
            Path(r"C:\Users\hp\Pictures\Smart-Crop-Recommendation-System\mysql-data"),
        ),
    ]
    mysqld_in_path = shutil.which("mysqld")
    if mysqld_in_path:
        p = Path(mysqld_in_path)
        candidates.append((p, p.parent.parent, p.parent.parent / "data"))

    for exe, basedir, datadir in candidates:
        if exe.exists() and datadir.exists():
            print(f"Starting local MySQL from {exe}...")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                [
                    str(exe),
                    f"--basedir={basedir}",
                    f"--datadir={datadir}",
                    "--bind-address=127.0.0.1",
                    f"--port={port}",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
            for _ in range(20):
                if _port_open(host, port, timeout=0.5):
                    print("Local MySQL is ready.")
                    return
                time.sleep(0.5)
            break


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
    ensure_mysql_running()
    if _needs_build():
        build_frontend()
    from backend.app import start_server

    start_server()


if __name__ == "__main__":
    main()
