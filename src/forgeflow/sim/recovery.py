"""Optional, encrypted restart records. Require fresh proof of the run before use."""

import base64
import json
import time
from dataclasses import asdict

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .journal import key
from .products import Build
from .publish import Release
from .responses import Fault
from .world_access import world_access

TTL = 7200
BUILD_SECONDS = 100


class Checkpoints:
    """One latest order per run, encrypted with the operator's Relay credential."""

    def __init__(self, db, relay_key):
        secret = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                      info=b"forgeflow/pantry/restart/v1").derive(relay_key.encode())
        self.box = Fernet(base64.urlsafe_b64encode(secret))
        self.db = db
        self.db.db.execute("""CREATE TABLE IF NOT EXISTS pantry_restart (
            run TEXT PRIMARY KEY, expires INTEGER, sealed BLOB)""")
        self.db.db.execute("DELETE FROM pantry_restart WHERE expires <= ?", (time.time(),))

    def save(self, run, pid, world, build, revision):
        now = int(time.time())
        body = dict(run=run, product=pid, world=world, build=asdict(build),
                    revision=revision, deadline=now + BUILD_SECONDS)
        sealed = self.box.encrypt(json.dumps(body).encode())
        self.db.db.execute("INSERT OR REPLACE INTO pantry_restart VALUES (?,?,?)",
                           (run, now + TTL, sealed))

    def forget(self, run):
        self.db.db.execute("DELETE FROM pantry_restart WHERE run=?", (run,))

    def load(self, run, revision):
        row = self.db.db.execute("SELECT sealed FROM pantry_restart WHERE run=? AND expires>?",
                                 (run, time.time())).fetchone()
        if not row:
            return None
        try:
            data = json.loads(self.box.decrypt(row[0], ttl=TTL))
        except (InvalidToken, ValueError):
            raise Fault("checkpoint_unreadable") from None
        if data["run"] != run or data["revision"] != revision:
            raise Fault("checkpoint_mismatch")
        return data


def restore(harness, run):
    """Restore locally before dispatching a fresh same-run message. Never resend a change."""
    if not harness.checkpoints or not run or harness.jobs or harness.pending_release:
        return False
    if not isinstance(run, str) or harness.run or harness.db.get(run, "lifecycle", "stop"):
        return False
    saved = harness.checkpoints.load(run, harness.commit)
    if not saved:
        return False
    world, _ = world_access(saved["world"], run, local_origin=harness.local_origin)
    build = Build(**saved["build"])
    harness.adapter.validate(build)
    pid, oid = saved["product"], build.order_id
    db, scope = harness.db, harness.scope
    ident = key(run, oid)
    receipt = db.get(scope, "receipt", ident)
    status = db.get(scope, "orders", ident, {})
    if not receipt or receipt.get("product_id") != pid or not receipt.get("accepted"):
        raise Fault("checkpoint_receipt_mismatch")
    state = status.get("state")
    if build.change or state == "live":
        active = db.get(run, "pantry_route", "active", {})
        version = db.get(run, "version", "current")
        if (db.get(scope, "run", run) != pid or not version
                or active.get("candidate", {}).get("version") != version):
            raise Fault("checkpoint_route_mismatch")
        harness.run, harness.product, harness.world, harness.version = run, pid, world, version
    if state in {"queued", "discovering"}:
        remaining = min(BUILD_SECONDS, saved["deadline"] - time.time())
        if remaining <= 0:
            harness.status(run, oid, "failed", "build_window_elapsed")
            db.log(run, "build_failed", order=oid, code="build_window_elapsed")
            return bool(harness.run)
        harness.schedule(oid, run, pid, world, build, remaining)
    elif state == "deploying":
        if build.change:
            harness.status(run, oid, "failed", "Unconfirmed change. Previous route retained.")
        else:
            staged = db.get(run, "pantry_stage", oid)
            if not staged:
                raise Fault("missing_staged_release")
            remote = db.get(run, "product_archive", oid)
            if remote and remote["source_commit"] != staged["commit"]:
                raise Fault("archive_revision_mismatch")
            revision = remote["commit"] if remote else staged["commit"]
            release = Release(run, oid, pid, build.version, revision, False,
                              remote["repository"] if remote else "")
            harness.pending_release = (release, world, build.now)
    elif not harness.run:
        return False
    db.log(run, "recovered", order=oid, stage=state)
    print(f"Recovered Pantry state | {state}", flush=True)
    return True
