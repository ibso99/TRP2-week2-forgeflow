"""Authenticated MCP sessions and request validation for the simulated services."""

import asyncio
import json
import re
from contextlib import asynccontextmanager
from time import monotonic

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .journal import Journal
from .responses import Fault, access_error, check_payment_mode, error_code, world_result
from .retry import Traffic, backoff

WORLD_URL = "https://simhours.10academy.org/api/mcp"
RELAY_URL = WORLD_URL + "/relay"
ALTERNATIVES = {
    **{f"subscription_{key}": (f"subscription_{key}", f"orders_subscription_{key}")
       for key in ("skip", "pause", "cancel", "swap")},
    "payments_refund": ("payments_refund", "payments_refund_line"),
    "payments_credit": ("payments_credit", "payments_credit_line"),
    "helpdesk_set_status": ("helpdesk_set_status", "helpdesk_set_ticket_status"),
}

# Names we supply, independent of client-specific ID formats.
SERVICE_FIELDS = {
    "helpdesk_get_ticket": "ticket_id",
    "helpdesk_reply": "ticket_id text idempotency_key",
    "helpdesk_note": "ticket_id text idempotency_key",
    "helpdesk_customer_returns": "customer days",
    "helpdesk_set_status": "ticket_id status idempotency_key",
    "payments_get_order": "order_id",
    "payments_find_orders": "query",
    "payments_refund": "order_id line_id amount reason idempotency_key",
    "payments_credit": "order_id line_id amount reason customer idempotency_key",
    "payments_exchange": "order_id line_id sku idempotency_key",
    "payments_replacement": "order_id line_id idempotency_key",
    "payments_label": "order_id line_id free idempotency_key",
    "teamchat_request_approval": "channel subject amount reason idempotency_key",
}


def unpack(result):
    data = result.structuredContent
    if data is None:
        text = "\n".join(c.text for c in result.content if c.type == "text")
        try:
            data = json.loads(text)
        except ValueError:
            data = text
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    if isinstance(data, dict) and (reason := access_error(data.get("code"))):
        raise Fault(reason)
    if result.isError or data is False or (
        isinstance(data, dict) and (
            data.get("ok") is False or data.get("success") is False or data.get("error")
            or data.get("status") in {"error", "failed", "refused", "out_of_stock"}
        )
    ):
        raise Fault(error_code(data))
    return data


@asynccontextmanager
async def connection(url: str, token: str, *, traffic=None):
    if not token:
        raise Fault("missing_token")
    traffic = traffic or Traffic()
    await traffic.ready()
    async with (
        httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"},
                          timeout=httpx.Timeout(40 if url == RELAY_URL else 30, connect=8),
                          event_hooks={"request": [traffic.request], "response": [traffic.response]},
                          trust_env=False) as client,
        streamable_http_client(url, http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        async with asyncio.timeout(30):
            await session.initialize()
        yield session


class Services:
    def __init__(self, session: ClientSession, journal: Journal, run: str, role: str, *, traffic=None):
        self.session, self.journal, self.run, self.role = session, journal, run, role
        self.traffic = traffic or Traffic()
        self.schemas = {}
        self.router = None

    async def discover(self):
        cursor = None
        for _ in range(20):
            self.traffic.check()
            async with asyncio.timeout(30):
                page = await self.session.list_tools(cursor=cursor)
            self.schemas.update({tool.name: tool.inputSchema for tool in page.tools})
            cursor = page.nextCursor
            if not cursor:
                break
        else:
            raise Fault("tool_catalog_incomplete")
        names = sorted(self.schemas)
        if self.journal.get(self.run, "catalog", self.role) != names:
            self.journal.put(self.run, "catalog", self.role, names)
            self.journal.log(self.run, "catalog", role=self.role, tools={
                name: sorted(self.schemas[name].get("properties", {})) for name in names
            })
        return self

    def resolve(self, operation: str) -> str:
        for name in ALTERNATIVES.get(operation, (operation,)):
            if name in self.schemas:
                return name
        raise Fault("missing_" + operation)

    def check_contract(self, fields_by_tool=None) -> dict[str, str]:
        """Check all required argument names without invoking write operations."""
        resolved, conflicts = {}, {}
        for operation, fields in (fields_by_tool or SERVICE_FIELDS).items():
            name = self.resolve(operation)
            resolved[operation] = name
            schema = self.schemas[name]
            supplied = set(fields.split())
            missing = set(schema.get("required", [])) - supplied
            if schema.get("additionalProperties") is False:
                missing |= supplied - set(schema.get("properties", {}))
            if missing:
                conflicts[name] = sorted(missing)
        self.journal.log(self.run, "compatibility", tools=resolved, conflicts=conflicts)
        if conflicts:
            raise Fault("schema_" + next(iter(conflicts)))
        return resolved

    def validate(self, operation: str, **args) -> str:
        if operation.startswith("payments_"):
            check_payment_mode(args)
        name = self.resolve(operation)
        schema = self.schemas[name]
        if not Draft202012Validator(schema).is_valid(args):
            raise Fault("schema_" + name)
        if operation.startswith(("payments_", "teamchat_", "helpdesk_",
                                 "orders_", "subscription_", "kitchen_")) and operation not in {
            "payments_get_order", "payments_find_orders", "teamchat_get_approval",
            "helpdesk_search", "orders_get", "orders_search", "orders_get_subscription",
            "kitchen_get_cutoffs", "payments_get",
            "helpdesk_get_ticket", "helpdesk_customer_returns",
        } and not args.get("idempotency_key"):
            raise Fault("missing_write_key")
        return name

    async def call(self, operation: str, **args):
        self.traffic.check()
        name = self.validate(operation, **args)
        once = {"ask_person", "mark_build_complete", "report_change_live"}
        attempts = 1 if operation in once else 3
        # A short help desk outage can outlast six fast attempts. Bound the read
        # separately from the Relay deadline. Never extend the write retry policy.
        ticket_read = operation == "helpdesk_get_ticket"
        pantry = self.role == "app" and "kitchen_file_packing_report" in self.schemas
        if ticket_read:
            attempts = 4 if pantry else 12
        read_end = monotonic() + 26
        for attempt in range(attempts):
            start = monotonic()
            timeout = min(8.0, read_end - start) if ticket_read else 12.0
            if pantry and not ticket_read:
                timeout = 30.0
            if operation == "ask_person" and getattr(self, "pantry_build", False):
                timeout = 18.0
            if timeout <= 0:
                raise Fault("timeout")
            path = []
            code = "cancelled"
            try:
                async with asyncio.timeout(timeout):
                    await self.traffic.ready()
                    result = await self.session.call_tool(name, args)
                value, path = world_result(result, operation)
                code = "ok"
                return value
            except Fault as exc:
                code = str(exc)
                self.traffic.observe(exc)
            except (TimeoutError, httpx.TransportError):
                code = "timeout"
            except Exception as exc:
                self.traffic.observe(exc)
                code = self.traffic.reason or error_code(exc)
            finally:
                self.journal.log(self.run, "service", role=self.role, tool=name,
                                 attempt=attempt + 1, code=code, wrappers=path,
                                 elapsed_ms=round(1000 * (monotonic() - start)))
            self.traffic.check()
            if code not in {"timeout", "503", "502", "504", "429", "unavailable"}:
                raise Fault(code)
            if attempt + 1 < attempts:
                wait = backoff(attempt + 1, cap=8) if pantry else backoff(attempt, cap=3)
                delay = max(self.traffic.remaining, wait)
                if ticket_read and monotonic() + delay >= read_end:
                    break
                await asyncio.sleep(delay)
        raise Fault(code)


def safe_text(value) -> str:
    text = str(value)
    text = re.sub(r"(?i)(?:bearer\s+|whsec_|swrelay\.|eyJ|sk-|gsk_)\S+", "[redacted]", text)
    text = re.sub(r"\S+@\S+", "[email]", text)
    text = re.sub(r"(?i)\b(?:order|ticket|customer)\s*(?:id|number|#)?\s*[:#-]?\s*\w*[\d-]\S*", "[id]", text)
    return re.sub(r"\b\d(?:[ ()-]?\d){8,}\b", "[number]", text)[:4000]
