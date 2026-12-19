"""Runtime settings for one harness process."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class Settings:
    secret: str = field(repr=False)
    workdir: Path
    repo_url: str
    commit: str
    world_hosts: tuple[str, ...]
    contract_check: bool = False
    local_world: bool = False

    def __post_init__(self) -> None:
        if not self.secret or not self.secret.isascii() or any(c.isspace() for c in self.secret):
            raise ValueError("Set SIMHOURS_REGISTRATION_SECRET to a non-blank token")
        repo = urlsplit(self.repo_url)
        if repo.scheme != "https" or not repo.hostname or repo.username or repo.query:
            raise ValueError("Set FORGEFLOW_REPO_URL to the HTTPS repository URL")
        if self.contract_check:
            if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", self.commit):
                raise ValueError("Set FORGEFLOW_COMMIT to the complete Git commit SHA")
            if not self.world_hosts:
                raise ValueError("Set FORGEFLOW_WORLD_HOSTS to the trusted MCP host")

    def permits(self, url: str) -> bool:
        try:
            target = urlsplit(url)
            if target.username is not None or target.fragment or not target.hostname:
                return False
            if self.local_world:
                return target.scheme == "http" and target.netloc in self.world_hosts and (
                    target.hostname in {"127.0.0.1", "localhost"}
                )
            return (
                target.scheme == "https"
                and target.port in (None, 443)
                and target.hostname in self.world_hosts
            )
        except ValueError:
            return False

    @classmethod
    def from_env(cls) -> "Settings":
        hosts = os.getenv("FORGEFLOW_WORLD_HOSTS", "").lower().split(",")
        return cls(
            secret=os.getenv("SIMHOURS_REGISTRATION_SECRET", ""),
            workdir=Path(os.getenv("SIMHOURS_WORKDIR", ".runtime")),
            repo_url=os.getenv("FORGEFLOW_REPO_URL", ""),
            commit=os.getenv("FORGEFLOW_COMMIT", ""),
            world_hosts=tuple(h.strip() for h in hosts if h.strip()),
            contract_check=os.getenv("FORGEFLOW_CONTRACT_CHECK") == "1",
        )
