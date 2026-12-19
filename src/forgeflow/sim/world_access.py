"""Validate the shared Sim Hours MCP endpoint and separate run credentials."""

import re
from urllib.parse import urlsplit

from .gateway import WORLD_URL, Fault
from .responses import check_payment_mode

PUBLIC_HOST = urlsplit(WORLD_URL).hostname
PUBLIC_PATH = urlsplit(WORLD_URL).path
PATH_WORDS = frozenset({"api", "mcp", "runs", "run", "world", "worlds", "v1", "v2", ""})


def world_shape(raw: object, run: str, relay_run: str | None) -> dict:
    """Describe the incoming order using only fixed labels, flags and a port."""
    world = raw if isinstance(raw, dict) else {}
    url = world.get("mcp_url")
    info = {
        "world_object": isinstance(raw, dict),
        "factory_token_present": bool(world.get("factory_token")),
        "app_token_present": bool(world.get("app_token")),
        "relay_run_matches": relay_run == run if relay_run is not None else None,
    }
    if not url or not isinstance(url, str):
        return dict(info, url="missing" if not url else "invalid_type")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return dict(info, url="malformed")
    host = "other" if parts.netloc else "absent"
    if parts.hostname == PUBLIC_HOST:
        host = PUBLIC_HOST
    scheme = parts.scheme or "relative"
    if scheme not in {"http", "https", "relative"}:
        scheme = "other"
    segments = parts.path.split("/", 12)
    for index, word in enumerate(segments):
        if word and word == run:
            segments[index] = "<run_id>"
        elif word not in PATH_WORDS:
            segments[index] = "<redacted>"
    path = "/".join(segments)
    return dict(info, scheme=scheme, host=host, port=port, path=path,
                query=bool(parts.query), fragment=bool(parts.fragment),
                userinfo=parts.username is not None)


def validate_world_url(url: object) -> None:
    """Accept only the shared HTTPS endpoint confirmed by Sim Hours support."""
    if not isinstance(url, str) or not url or not re.fullmatch(r"[!-~]+", url):
        raise Fault("invalid_world_url")
    try:
        parts = urlsplit(url)
    except ValueError:
        raise Fault("invalid_world_url") from None
    if parts.username is not None or "?" in url or "#" in url:
        raise Fault("unsafe_world_url")
    if parts.scheme != "https":
        raise Fault("invalid_world_scheme")
    if parts.netloc.lower() not in {PUBLIC_HOST, f"{PUBLIC_HOST}:443"}:
        raise Fault("unverified_world_origin")
    if parts.path != PUBLIC_PATH:
        raise Fault("world_path_mismatch")


def world_access(raw: dict, run: str, *, local_origin=None, relay_run=None) -> tuple[dict, str]:
    """Return only the required credentials in memory. Never use a caller-selected host."""
    if not isinstance(raw, dict) or not raw:
        raise Fault("missing_world")
    if not isinstance(run, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", run):
        raise Fault("invalid_run_id")
    if relay_run is not None and relay_run != run:
        raise Fault("order_run_mismatch")
    world = {}
    for name in ("factory_token", "app_token"):
        value = raw.get(name)
        if not isinstance(value, str) or not value.strip():
            raise Fault("missing_" + name)
        if not re.fullmatch(r"[!-~]+", value):
            raise Fault("invalid_" + name)
        world[name] = value
    if world["app_token"] == world["factory_token"]:
        raise Fault("identical_world_tokens")
    check_payment_mode(raw)
    given = raw.get("mcp_url")
    if local_origin:
        if not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", local_origin):
            raise Fault("unexpected_test_origin")
        if given != local_origin + "/mcp":
            raise Fault("unexpected_test_origin")
        return {**world, "mcp_url": given}, "loopback"
    validate_world_url(given)
    # The bearer token identifies the run. Keep the run ID out of the URL.
    return {**world, "mcp_url": WORLD_URL}, "canonical"
