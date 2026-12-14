"""Start a loopback-only UI and stop our own process after checking health."""

import http.client
import socket
import subprocess
import sys
import time

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
with subprocess.Popen(
    [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        "app.py",
        "--server.address",
        "127.0.0.1",
        "--server.port",
        str(port),
        "--server.headless",
        "true",
    ]
) as server:
    try:
        for _ in range(80):
            if server.poll() is not None:
                raise RuntimeError("Server exited")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                conn.request("GET", "/_stcore/health")
                response = conn.getresponse()
                body = response.read()
                if response.status == 200 and body == b"ok":
                    print("Local health 200 ok")
                    break
            except OSError:
                pass
            finally:
                conn.close()
            time.sleep(0.25)
        else:
            raise RuntimeError("UI failed to start")
    finally:
        server.terminate()
