"""Time a unit of local work and join only its own model events."""

import json
from contextlib import contextmanager
from decimal import Decimal
from time import monotonic_ns
from uuid import uuid4

from .journal import trace


@contextmanager
def measured(db, run, product, stage, commit, **identity):
    started = monotonic_ns()
    ref = uuid4().hex
    first = db.db.execute("SELECT coalesce(max(seq),0) FROM evidence").fetchone()[0]
    outcome = "failed"
    receipt = {"commit": commit}
    with trace(stage_ref=ref):
        try:
            yield receipt
            outcome = "ok"
        finally:
            calls = db.db.execute(
                "SELECT kind,value FROM evidence WHERE seq>? AND scope=? AND kind IN ('model_usage','model') "
                "AND json_extract(value,'$.stage_ref')=?", (first, run, ref)
            )
            entries = [(kind, json.loads(raw)) for kind, raw in calls]
            usages = [data for kind, data in entries if kind == "model_usage"]
            if not usages:
                usages = [data for kind, data in entries if kind == "model"]
            models = sorted({u.get("model", "unknown") for u in usages})
            costs = [u.get("cost_usd") for u in usages]
            tokens = [u.get("total_tokens", u.get("tokens")) for u in usages]
            db.log(run, "stage", product=product, stage=stage, harness="forgeflow",
                   model=models or ["python"], outcome=outcome,
                   elapsed_ms=(monotonic_ns() - started) // 1_000_000,
                   total_tokens=None if None in tokens else sum(tokens),
                   cost_usd=None if None in costs else str(sum((Decimal(str(c)) for c in costs), Decimal(0))),
                   **identity, **receipt)
