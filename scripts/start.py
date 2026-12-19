"""Start locally without putting the one-time registration secret in shell history."""

import os
import subprocess
from getpass import getpass
from pathlib import Path

from forgeflow.server import main


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parents[1])
    if not os.getenv("FORGEFLOW_REPO_URL"):
        os.environ["FORGEFLOW_REPO_URL"] = input("Your harness HTTPS repository URL: ").strip()
    if os.getenv("FORGEFLOW_CONTRACT_CHECK") == "1":
        if git("status", "--porcelain"):
            raise SystemExit("Commit the current code before reporting its release.")
        os.environ["FORGEFLOW_COMMIT"] = git("rev-parse", "HEAD")
        if not os.getenv("FORGEFLOW_WORLD_HOSTS"):
            os.environ["FORGEFLOW_WORLD_HOSTS"] = input("Trusted Sim Hours world hostname: ").strip()
    if not os.getenv("SIMHOURS_REGISTRATION_SECRET"):
        os.environ["SIMHOURS_REGISTRATION_SECRET"] = getpass("Sim Hours registration secret: ")
    main()
