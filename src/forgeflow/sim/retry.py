"""Bound reconnects and carry HTTP throttling across MCP sessions."""

import asyncio
import random
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic

import httpx
from mcp import McpError

from .responses import Fault, access_error


def retry_after(value: str | None) -> float:
    """Accept delta-seconds or an HTTP date."""
    if not value:
        return 0.0
    try:
        value = value.strip()
        if len(value) <= 10 and value.isascii() and value.isdigit():
            return float(value)
        date = parsedate_to_datetime(value)
        return max(0.0, (date - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0.0


def backoff(attempt: int, cap: float = 30) -> float:
    base = min(2 ** min(attempt, 5), cap)
    if base == cap:
        return random.uniform(0.9, 1.0) * base
    return min(cap, base * random.uniform(1, 1.2))


class Traffic:
    """One gate per world run, plus an independent gate for the Relay key."""

    def __init__(self, on_stop=None):
        self.until = 0.0
        self.reason = None
        self.on_stop = on_stop

    @property
    def remaining(self):
        return max(0.0, self.until - monotonic())

    def stop(self, reason):
        if not self.reason:
            self.reason = reason
            if self.on_stop:
                self.on_stop(reason)

    def check(self):
        if self.reason:
            raise Fault(self.reason)

    def observe(self, exc):
        if isinstance(exc, BaseExceptionGroup):
            for part in exc.exceptions:
                self.observe(part)
        elif isinstance(exc, httpx.HTTPStatusError):
            if exc.request.method != "DELETE":
                self.record(exc.response)
        elif isinstance(exc, McpError):
            reason = access_error(exc.error.code) or access_error(exc.error.message)
            if reason:
                self.stop(reason)
        elif isinstance(exc, Fault) and str(exc) in {"run_closed", "token_expired"}:
            self.stop(str(exc))

    def record(self, response):
        if response.status_code == 401:
            self.stop("token_expired")
        if response.status_code in (408, 429, 502, 503, 504):
            wait = retry_after(response.headers.get("Retry-After"))
            self.until = max(self.until, monotonic() + wait)

    async def response(self, response):
        if response.request.method != "DELETE":
            self.record(response)

    async def request(self, request):
        # Do not queue a stale write inside the SDK after its caller has timed out.
        self.check()
        if self.remaining:
            raise httpx.TransportError("server_backoff")

    async def ready(self):
        self.check()
        while (delay := self.remaining) > 0:
            await asyncio.sleep(delay)
            self.check()
