"""Run a local shift with synthetic orders and simulated business actions."""

import argparse
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from pydantic import Field, TypeAdapter, ValidationError

from .desk import Desk
from .models import Approval, Change, Open

EVENT = TypeAdapter(Annotated[Open | Approval | Change, Field(discriminator="kind")])


def demo() -> None:
    with TemporaryDirectory() as tmp:
        desk = Desk(Path(tmp) / "demo.sqlite3")
        before = "2026-12-14T10:00:00-07:00"
        after = "2026-12-14T12:00:00-07:00"

        def jacket(name: str, now: str) -> Open:
            return Open(request_id=name, virtual_now=now, ticket={
                "ticket_id": name, "opened_at": now, "order_id": f"order-{name}",
                "delivered_on": "2026-12-01",
                "items": [{"line_id": "jacket", "paid_cents": 18000, "original_unused": True}],
            })

        first = desk.handle(jacket("before", before))
        print("Before change:", first.reply)
        desk.handle(Change(request_id="change", virtual_now=after))
        pending = desk.handle(jacket("after", after))
        print("After change:", pending.ticket_status, pending.note)
        event = Approval(request_id="a1", virtual_now=after, event_id="evt",
                         approval_id=pending.approval_id, approved=True)
        print("On approval:", desk.handle(event).reply)
        desk.handle(event.model_copy(update={"request_id": "a2"}))
        print("Simulated refunds for two orders after duplicate approval:", len(desk.effects()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["demo", "run", "effects", "serve"])
    parser.add_argument("--db", type=Path, default=Path(".runtime/halden.sqlite3"))
    args = parser.parse_args()
    if args.command == "demo":
        demo()
        return
    desk = Desk(args.db)
    if args.command == "serve":
        import uvicorn

        from ..config import Settings
        from ..server import create_app

        settings = Settings(
            secret=os.environ.get("SIMHOURS_REGISTRATION_SECRET", ""),
            workdir=args.db.parent / "local-factory",
            repo_url="https://example.invalid/local-shift", commit="", world_hosts=(),
        )
        uvicorn.run(create_app(settings, local_desk=desk), host="127.0.0.1",
                    port=int(os.getenv("PORT", "8000")), access_log=False)
        return
    if args.command == "effects":
        print(json.dumps(desk.effects(), indent=2))
        return
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            event = EVENT.validate_json(line)
        except ValidationError as error:
            print(json.dumps({"status": "rejected", "invalid_fields": [
                item["loc"] for item in error.errors(include_input=False)
            ]}), flush=True)
            continue
        print(desk.handle(event).model_dump_json(), flush=True)


if __name__ == "__main__":
    main()
