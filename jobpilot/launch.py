"""Open the local dashboard and reuse it on subsequent launches."""

import http.client
import subprocess
import sys
import time
import webbrowser
from pathlib import Path


def ready():
    conn = http.client.HTTPConnection("127.0.0.1", 8501, timeout=1)
    try:
        conn.request("GET", "/_stcore/health")
        return conn.getresponse().read() == b"ok"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def main():
    if not ready():
        process = subprocess.Popen(
            [
                str(Path(sys.executable).with_name("pythonw.exe")),
                "-m",
                "streamlit",
                "run",
                "app.py",
                "--server.port",
                "8501",
                "--server.address",
                "127.0.0.1",
                "--server.headless",
                "true",
            ],
            cwd=Path(__file__).resolve().parent.parent,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for _ in range(60):
            if ready():
                break
            if process.poll() is not None:
                break
            time.sleep(0.25)
        if not ready():
            raise SystemExit(
                "Dashboard unavailable. Check port 8501 and the local installation."
            )
    webbrowser.open("http://127.0.0.1:8501")


if __name__ == "__main__":
    main()
