"""Connect to the practice world with the factory token only."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .models import Kind, Release, World


@dataclass(frozen=True, slots=True)
class Discovery:
    overview: str
    ask: str
    person_field: str

    @classmethod
    def resolve(cls, tools: dict[str, dict]) -> "Discovery":
        overview = next((n for n in ("view", "world_brief") if n in tools), None)
        ask = next((n for n in ("ask_person", "world_ask") if n in tools), None)
        if not overview or not ask:
            raise ValueError("Missing discovery tools")
        fields = tools[ask].get("properties", {})
        person = next((k for k in ("persona_id", "person_id") if k in fields), None)
        if not person or "question" not in fields:
            raise ValueError("Unsupported interview schema")
        return cls(overview, ask, person)


async def checked(session: ClientSession, name: str, args: dict[str, Any]) -> None:
    result = await session.call_tool(name, args)
    data = result.structuredContent
    if data is None and result.content and result.content[0].type == "text":
        try:
            data = json.loads(result.content[0].text)
        except ValueError:
            data = None
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    if result.isError or data is False or (isinstance(data, dict) and (
        data.get("ok") is False or data.get("success") is False or data.get("error")
    )):
        raise RuntimeError("World rejected the tool call")


@asynccontextmanager
async def connect(world: World) -> AsyncIterator[ClientSession]:
    headers = {"Authorization": f"Bearer {world.factory_token.get_secret_value()}"}
    async with (
        httpx.AsyncClient(headers=headers, timeout=10, trust_env=False) as client,
        streamable_http_client(world.mcp_url, http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


async def inspect_world(session: ClientSession) -> Discovery:
    tools: dict[str, dict] = {}
    cursor = None
    for _ in range(20):
        page = await session.list_tools(cursor=cursor)
        tools.update({tool.name: tool.inputSchema for tool in page.tools})
        cursor = page.nextCursor
        if not cursor:
            break
    discovery = Discovery.resolve(tools)
    await checked(session, discovery.overview, {})
    return discovery


async def announce(session: ClientSession, kind: Kind, order_id: str, release: Release) -> None:
    if kind == "new_product":
        await checked(session, "mark_build_complete", {
            "order_id": order_id, "release": release.model_dump(),
        })
    else:
        await checked(session, "report_change_live", {
            "order_id": order_id, "version": release.version, "commit_sha": release.commit_sha,
        })
