"""Classify world startup failures without recording remote messages or requests."""

from typing import NamedTuple

import httpx
from mcp import McpError
from mcp.types import CONNECTION_CLOSED, INTERNAL_ERROR

from .publish import transient


class SetupError(NamedTuple):
    label: str
    number: int | None
    retryable: bool


def setup_error(exc: Exception) -> SetupError:
    if isinstance(exc, ExceptionGroup):
        parts = [setup_error(cause) for cause in exc.exceptions]
        return next((p for p in parts if not p.retryable), parts[0])
    if isinstance(exc, McpError):
        number = exc.error.code
        message = exc.error.message.casefold()
        if number in (401, 403) or any(term in message for term in (
            "unauthor", "not authorized", "forbidden", "denied", "invalid token",
            "expired", "authentication", "credential", "invalid api key", "permission",
            "invalid signature", "phase closed", "phase_closed", "run closed",
        )):
            return SetupError("access_or_phase", number, False)
        if number in (408, 429, 502, 503, 504, INTERNAL_ERROR):
            return SetupError("mcp_temporary", number, True)
        if number == CONNECTION_CLOSED and message.strip(" .") == "connection closed":
            return SetupError("mcp_closed", number, True)
        if -32099 <= number <= -32000 and any(marker in message for marker in (
            "temporarily unavailable", "not ready yet", "try again later", "timed out",
            "service unavailable", "connection reset", "server busy",
        )):
            return SetupError("mcp_unavailable", number, True)
        return SetupError("mcp_unclassified", number, False)
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return SetupError("http_status", status, status in (408, 429, 502, 503, 504))
    if transient(exc):
        return SetupError("transport", None, True)
    return SetupError("other", None, False)
