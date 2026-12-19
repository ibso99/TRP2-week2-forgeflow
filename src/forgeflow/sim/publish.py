"""Announce an already verified release without replaying a build or payment."""

import asyncio
from dataclasses import dataclass

import httpx

from .responses import Fault
from .retry import backoff


@dataclass(frozen=True)
class Release:
    run: str
    order: str
    product: str
    version: str
    commit: str
    change: bool
    repo: str = ""

    @property
    def operation(self):
        return "report_change_live" if self.change else "mark_build_complete"

    def arguments(self):
        info = {"version": self.version, "commit_sha": self.commit}
        if self.change:
            return {"order_id": self.order, **info}
        info["product_id"] = self.product
        if self.repo:
            info["repo_url"] = self.repo
        return {"order_id": self.order, "release": info}

    def verify(self, receipt):
        if not isinstance(receipt, dict) or receipt.get("version") != self.version:
            raise Fault("invalid_release_receipt")
        if (receipt.get("order_id", self.order) != self.order
                or receipt.get("product_id", self.product) != self.product):
            raise Fault("release_identity_mismatch")


def single_cause(exc):
    while isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
        exc = exc.exceptions[0]
    return exc


def transient(exc):
    if isinstance(exc, BaseExceptionGroup):
        return all(transient(part) for part in exc.exceptions)
    if isinstance(exc, Fault):
        return str(exc) in {"timeout", "502", "503", "504", "429", "unavailable"}
    return isinstance(exc, (TimeoutError, httpx.TransportError, EOFError, ConnectionError))


async def publish(release, connect, journal):
    """Reconnect on transient errors. Only the first release is documented idempotent."""
    uncertain = False
    for attempt in range(1, 4):
        sent = confirmed = False
        try:
            async with asyncio.timeout(9), connect() as svc:
                sent = True
                receipt = await svc.call(release.operation, **release.arguments())
                release.verify(receipt)
                confirmed = True
            return
        except Exception as exc:
            if confirmed:
                # A transport error during session cleanup cannot undo a receipt.
                journal.log(release.run, "release_cleanup", version=release.version,
                            error=type(exc).__name__)
                return
            exc = single_cause(exc)
            if not transient(exc):
                if uncertain and isinstance(exc, Fault) and str(exc) == "phase_closed":
                    break
                raise
            uncertain |= sent
            journal.log(release.run, "release_retry", operation=release.operation,
                        attempt=attempt, sent=sent, error=type(exc).__name__)
            if sent and release.change:
                break
            if attempt < 3:
                await asyncio.sleep(backoff(attempt - 1))
    raise Fault("release_unconfirmed" if uncertain else "release_unreachable")
