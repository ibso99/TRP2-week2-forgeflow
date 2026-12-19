"""Verify the signature over the original HTTP bytes before parsing JSON."""

import hmac
import re
import time

from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY = 1_048_576
MAX_SKEW = 300
SIGNATURE = re.compile(r"t=(\d{1,12}),\s*v1=([0-9a-fA-F]{64})", re.ASCII)


class SignedRequests:
    def __init__(self, app: ASGIApp, secret: str) -> None:
        self.app = app
        self.key = secret.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] == "/healthz":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        tokens = headers.getlist("authorization")
        signatures = headers.getlist("x-simhours-signature")
        match = SIGNATURE.fullmatch(signatures[0]) if len(signatures) == 1 else None
        if (
            len(tokens) != 1
            or not hmac.compare_digest(tokens[0].encode("latin1"), b"Bearer " + self.key)
            or not match
            or abs(int(time.time()) - int(match[1])) > MAX_SKEW
        ):
            await Response(status_code=401)(scope, receive, send)
            return

        body = bytearray()
        while True:
            part = await receive()
            if part["type"] == "http.disconnect":
                return
            body.extend(part.get("body", b""))
            if len(body) > MAX_BODY:
                await Response(status_code=413)(scope, receive, send)
                return
            if not part.get("more_body"):
                break

        digest = hmac.new(self.key, match[1].encode() + b".", "sha256")
        digest.update(body)
        if not hmac.compare_digest(digest.hexdigest(), match[2].lower()):
            await Response(status_code=401)(scope, receive, send)
            return

        pending = True

        async def replay() -> Message:
            nonlocal pending
            if pending:
                pending = False
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
