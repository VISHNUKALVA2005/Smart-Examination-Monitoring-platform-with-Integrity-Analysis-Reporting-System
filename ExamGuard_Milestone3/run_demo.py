"""Launch ExamGuard locally with conflict-safe ports and a verified frontend URL."""
from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"


def free_port(start: int, stop: int) -> int:
    for port in range(start, stop + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"No free local port found in range {start}-{stop}.")


def wait_for(url: str, process: subprocess.Popen, label: str, timeout: float = 35) -> None:
    deadline = time.time() + timeout
    last_error = None
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{label} stopped during startup (exit code {process.returncode}).")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except Exception as exc:
            last_error = exc
        time.sleep(0.4)
    raise RuntimeError(f"{label} did not become ready at {url}. Last error: {last_error}")


def stop_process(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def main() -> int:
    if sys.version_info < (3, 11):
        print("ExamGuard requires Python 3.11 or newer.")
        return 1
    if not (BACKEND / "main.py").is_file() or not (FRONTEND / "register.html").is_file():
        print("Project files are incomplete. Expected backend/main.py and frontend/register.html.")
        return 1

    env_file = BACKEND / ".env"
    if not env_file.exists():
        env_file.write_text(
            "EXAMGUARD_SECRET_KEY=" + secrets.token_urlsafe(48) + "\n",
            encoding="utf-8",
        )

    api_port = free_port(8000, 8010)
    web_port = free_port(5500, 5510)

    config = FRONTEND / "js" / "config.js"
    config.write_text(
        "// Generated automatically by run_demo.py.\n"
        f'window.EXAMGUARD_API_BASE = "http://127.0.0.1:{api_port}";\n',
        encoding="utf-8",
    )

    backend_proc = None
    frontend_proc = None
    try:
        print("Starting ExamGuard backend...")
        backend_proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(api_port)],
            cwd=str(BACKEND),
        )
        wait_for(f"http://127.0.0.1:{api_port}/health", backend_proc, "Backend")

        print("Starting ExamGuard frontend...")
        frontend_proc = subprocess.Popen(
            [sys.executable, "-m", "http.server", str(web_port), "--bind", "127.0.0.1"],
            cwd=str(FRONTEND),
        )
        register_url = f"http://127.0.0.1:{web_port}/register.html"
        wait_for(register_url, frontend_proc, "Frontend")

        print()
        print("ExamGuard is ready.")
        print(f"Registration page: {register_url}")
        print(f"Backend API:       http://127.0.0.1:{api_port}")
        print(f"API documentation: http://127.0.0.1:{api_port}/docs")
        print()
        print("Keep this window open while using ExamGuard.")
        print("Press Ctrl+C here to stop both servers.")
        webbrowser.open(register_url)

        while backend_proc.poll() is None and frontend_proc.poll() is None:
            time.sleep(1)
        if backend_proc.poll() is not None:
            print(f"Backend stopped (exit code {backend_proc.returncode}).")
        if frontend_proc.poll() is not None:
            print(f"Frontend stopped (exit code {frontend_proc.returncode}).")
        return 1
    except KeyboardInterrupt:
        print("\\nStopping ExamGuard...")
        return 0
    except Exception as exc:
        print(f"\\nCould not start ExamGuard: {exc}")
        print("Review the backend/frontend error shown above.")
        return 1
    finally:
        stop_process(frontend_proc)
        stop_process(backend_proc)


if __name__ == "__main__":
    raise SystemExit(main())
