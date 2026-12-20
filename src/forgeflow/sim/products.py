"""Keep product rules outside the Factory and its transport."""

from dataclasses import dataclass

from ..larkspur.adapter import Pantry
from .discovery import interview
from .gateway import Fault
from .intake import clock
from .journal import trace
from .shift import Shift
from .verification import check_release, supported_change


@dataclass(frozen=True)
class Build:
    client: str
    request: str
    now: str
    version: str
    change: bool
    order_id: str = ""
    local: bool = False


class Diagnostic:
    """Contract-check traffic only. Never use the app token."""

    live = False

    def validate(self, build):
        if not build.change and any(x in build.client.casefold() for x in ("halden", "larkspur")):
            raise Fault("wrong_client_mode")

    async def prepare(self, svc, build):
        if build.change:
            clock(build.now)
        else:
            await interview(svc, False)


class Halden:
    live = True

    def validate(self, build):
        if not build.change and "halden" not in build.client.casefold():
            raise Fault("halden_only")
        if build.change and not supported_change(build.request):
            raise Fault("unrecognized_policy")

    async def prepare(self, svc, build):
        if build.change:
            clock(build.now)
        else:
            await interview(svc, True)
            svc.check_contract()
        check_release("v2" if build.change else "v1")
        svc.journal.log(svc.run, "verification", version=build.version, examples=["E1", "E2", "E3"])

    def identity(self, args):
        if args["kind"] == "ticket.created":
            return args["payload"]["ticket_id"]
        return None

    async def handle(self, svc, args, lock, *, pin=None):
        shift = Shift(svc, pin=pin)
        kind = args["kind"]
        if kind == "ticket.created":
            case = await shift.ticket(args["payload"], args["virtual_now"], write_lock=lock)
        elif kind in {"approval.decided", "refund.settled"}:
            case = await shift.notify(kind, args["payload"])
        else:
            return "rejected", "Unknown kind"
        state = "handled" if case["state"] == "done" else "deferred"
        clauses = case.get("decision", {}).get("clauses", [])
        return state, " ".join([case.get("final", case["state"]), *clauses])

    async def webhook(self, svc, event, data):
        family = "approval" if event == "approval.decided" else "refund"
        ticket = svc.journal.get(svc.run, family, data.get(family + "_id"))
        with trace(ticket=ticket):
            case = await Shift(svc).notify(event, data)
        svc.journal.log(svc.run, "webhook", event=event, state=case["state"], ticket=case.get("id"))

    async def resume(self, db, run, ticket, connect):
        case = db.get(run, "ticket", ticket)
        if (case and case["state"] == "settling" and case["pending"]
                and set(case["pending"]) == set(case["settled"])):
            async with connect() as svc:
                await Shift(svc).advance(case)


PRODUCTS = {"check": Diagnostic, "practice": Diagnostic, "halden": Halden, "larkspur": Pantry}
