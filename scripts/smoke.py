"""Check the installed server and CLI on an unused local port."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx


def main() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])

    binary_dir = Path(sys.executable).parent
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as workdir:
        env = dict(
            os.environ,
            HOST="127.0.0.1",
            PORT=port,
            SIMHOURS_REGISTRATION_SECRET=secrets.token_urlsafe(32),
            SIMHOURS_WORKDIR=workdir,
            FORGEFLOW_REPO_URL="https://example.invalid/local-smoke",
            FORGEFLOW_CONTRACT_CHECK="0",
        )
        with subprocess.Popen([binary_dir / "forgeflow"], env=env) as server:
            try:
                deadline = time.monotonic() + 15
                with httpx.Client(trust_env=False, timeout=1) as client:
                    while time.monotonic() < deadline:
                        if server.poll() is not None:
                            raise SystemExit("Server stopped before the health check")
                        try:
                            response = client.get(base + "/healthz")
                            response.raise_for_status()
                            if response.json()["status"] == "ok":
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(0.1)
                    else:
                        raise SystemExit("Local startup timed out")
                subprocess.run(
                    [binary_dir / "forgeflow-probe", base + "/mcp"],
                    env=env, timeout=25, check=True,
                )
                print("Local smoke test passed. No Sim Hours run started.")
            finally:
                server.terminate()


if __name__ == "__main__":
    main()
