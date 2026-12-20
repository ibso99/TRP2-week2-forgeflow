"""Keep an accepted Pantry request on its verified release across worker restarts."""

from ..sim.gateway import Fault
from .compiler import Candidate
from .mold import fingerprint


def checked(route, version):
    if not route or route.get("candidate", {}).get("version") != version:
        raise Fault("missing_pantry_snapshot")
    if (fingerprint(route["candidate"]) != route["candidate_hash"]
            or fingerprint(route["policy"]) != route["policy_hash"]
            or Candidate(**route["candidate"]).policy().model_dump() != route["policy"]):
        raise Fault("invalid_pantry_snapshot")
    return route


def snapshot(db, run, pin):
    route = db.get(run, "pantry_snapshot", pin["snapshot"])
    if not route or fingerprint(route) != pin["snapshot"]:
        raise Fault("invalid_pantry_snapshot")
    return checked(route, pin["version"])


def bind(db, run, rid, work, version):
    """Caller owns the transaction. A second request for the same work inherits its pin."""
    pin = db.get(run, "delivery_pin", rid)
    prior = db.get(run, "work_pin", work) if work else None
    if pin and prior and prior != pin:
        raise Fault("conflicting_pantry_pin")
    pin = pin or prior
    if pin:
        snapshot(db, run, pin)
    else:
        route = checked(db.get(run, "pantry_route", "active"), version)
        digest = fingerprint(route)
        commit = db.get(run, "release_commit", version, route.get("commit", ""))
        pin = dict(version=version, commit=commit, snapshot=digest)
        existing = db.get(run, "pantry_snapshot", digest)
        if existing is not None and existing != route:
            raise Fault("invalid_pantry_snapshot")
        if existing is None:
            db.put(run, "pantry_snapshot", digest, route)
    db.put(run, "delivery_pin", rid, pin)
    if work:
        db.put(run, "work_pin", work, pin)
    return pin
