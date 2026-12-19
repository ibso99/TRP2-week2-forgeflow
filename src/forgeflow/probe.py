"""Run a signed read-only MCP handshake against your own harness."""

import argparse
import asyncio
import hmac
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .models import Description

TOOLS = {"describe", "submit_order", "order_status", "deliver"}


@asynccontextmanager
async def signed_session(url: str, secret: str):
    target = urlsplit(url)
    if not secret or not target.hostname or target.username is not None:
        raise ValueError("Check the endpoint and secret")
    if target.scheme != "https" and not (
        target.scheme == "http" and target.hostname in {"localhost", "127.0.0.1"}
    ):
        raise ValueError("Remote endpoints need HTTPS")

    async def sign(request: httpx.Request) -> None:
        timestamp = str(int(time.time()))
        message = timestamp.encode() + b"." + await request.aread()
        signature = hmac.digest(secret.encode(), message, "sha256").hex()
        request.headers["Authorization"] = f"Bearer {secret}"
        request.headers["X-SimHours-Signature"] = f"t={timestamp},v1={signature}"

    async with (
        httpx.AsyncClient(event_hooks={"request": [sign]}, trust_env=False) as client,
        streamable_http_client(url, http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


async def probe(url: str, secret: str) -> Description:
    async with asyncio.timeout(15), signed_session(url, secret) as session:
        names = {tool.name for tool in (await session.list_tools()).tools}
        if names != TOOLS:
            raise ValueError("Unexpected Factory tools")
        async with asyncio.timeout(5):
            result = await session.call_tool("describe", {})
        return Description.model_validate(result.structuredContent)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", default="http://127.0.0.1:8000/mcp")
    args = parser.parse_args()
    try:
        info = asyncio.run(probe(args.url, os.environ["SIMHOURS_REGISTRATION_SECRET"]))
    except Exception as exc:
        raise SystemExit(
            f"Probe failed ({type(exc).__name__}). Check URL, clock, server and secret."
        ) from None
    print(f"{info.name} {info.version} | Factory {info.contract_version} | four tools available")


if __name__ == "__main__":
    main()
