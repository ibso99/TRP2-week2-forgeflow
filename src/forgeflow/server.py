"""Serve the four Factory tools over stateless Streamable HTTP."""

import asyncio
import logging
import os
from typing import Any
from uuid import uuid4

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings as MCPSettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__
from .auth import MAX_BODY, SignedRequests
from .config import Settings
from .halden.adapter import LOCAL_PRODUCT, deliver_local
from .halden.desk import Desk
from .models import Delivery, Description, Identifier, Kind, Receipt, Release, Status, World
from .store import Store
from .world import announce, connect, inspect_world


# The SDK declares its lifespan type before FastMCP is defined.
MCPSettings.model_rebuild()


class Factory:
    def __init__(self, settings: Settings, local_desk: Desk | None = None) -> None:
        if local_desk is not None and settings.contract_check:
            raise ValueError("Use separate local and contract-check processes")
        self.local_desk = local_desk
        self.settings = settings
        self.store = Store(settings.workdir)
        self.jobs: set[asyncio.Task[None]] = set()

    async def prepare(self, order: str, product: str, kind: Kind, world: World) -> None:
        stage = "discovery"
        try:
            await asyncio.to_thread(self.store.progress, order, "discovering", "Reading world")
            async with asyncio.timeout(30), connect(world) as session:
                tools = await inspect_world(session)
                stage = "activation"
                release = Release(
                    product_id=product, version=f"check-{uuid4().hex[:12]}",
                    repo_url=self.settings.repo_url, commit_sha=self.settings.commit,
                )
                await asyncio.to_thread(self.store.activate, order, release)
                stage = "release callback"
                await announce(session, kind, order, release)
                note = f"Diagnostic. {tools.overview}, {tools.ask} ({tools.person_field})"
                await asyncio.to_thread(self.store.progress, order, "live", note)
        except Exception as exc:
            # Never include request data, URLs or tokens in errors.
            note = f"Failed during {stage} ({type(exc).__name__}). Inspect the contract check."
            await asyncio.to_thread(self.store.fail, order, note)

    async def describe(self) -> Description:
        """Report this harness's registration metadata."""
        return Description(version=__version__, repo_url=self.settings.repo_url)

    async def submit_order(
        self, order_id: Identifier, run_id: Identifier, kind: Kind, client_name: str,
        request_text: str, world: World, virtual_now: str, product_id: Identifier | None = None,
        model_gateway: dict[str, Any] | None = None,
    ) -> Receipt:
        """Queue one diagnostic release per order, only in contract-check mode."""
        if not self.settings.contract_check:
            return Receipt(accepted=False, product_id=product_id or "", message="Registration only")
        if not self.settings.permits(world.mcp_url) or not world.factory_token.get_secret_value():
            return Receipt(
                accepted=False, product_id=product_id or "", message="Check world host/token"
            )
        receipt, created = await asyncio.to_thread(
            self.store.accept, order_id, run_id, kind, product_id
        )
        if created:
            task = asyncio.create_task(self.prepare(order_id, receipt.product_id, kind, world))
            self.jobs.add(task)
            task.add_done_callback(self.jobs.discard)
        return receipt

    async def order_status(self, order_id: Identifier) -> Status:
        """Read the current stage and any diagnostic release."""
        return await asyncio.to_thread(self.store.status, order_id)

    async def deliver(
        self, product_id: Identifier, request_id: Identifier, kind: Identifier,
        virtual_now: str, payload: dict[str, Any],
    ) -> Delivery:
        """Route normalized local test cases or acknowledge contract traffic."""
        if self.local_desk is not None and product_id == LOCAL_PRODUCT:
            return await asyncio.to_thread(
                deliver_local, self.local_desk, request_id, kind, virtual_now, payload
            )
        if not self.settings.contract_check:
            return Delivery(request_id=request_id, status="rejected",
                            served_by_version="unavailable", summary="Registration only")
        return await asyncio.to_thread(
            self.store.deliver, product_id, request_id, kind, virtual_now
        )


def create_app(settings: Settings, *, local_desk: Desk | None = None) -> Starlette:
    factory = Factory(settings, local_desk)
    # Signed requests can arrive through an HTTPS tunnel with a changing hostname.
    server = FastMCP("ForgeFlow", host="0.0.0.0", stateless_http=True,
                     json_response=True, max_request_body_size=MAX_BODY)
    for tool in (factory.describe, factory.submit_order, factory.order_status, factory.deliver):
        server.tool()(tool)

    @server.custom_route("/healthz", methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "version": __version__})

    app = server.streamable_http_app()
    app.add_middleware(SignedRequests, secret=settings.secret)
    return app


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("mcp").setLevel(logging.WARNING)
    try:
        settings = Settings.from_env()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    uvicorn.run(create_app(settings), host=os.getenv("HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8000")), access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
