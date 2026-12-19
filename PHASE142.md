# Phase 14.2 • Restart and delayed event handling

## Start with one listener

Stop the old local listener with Ctrl+C before switching branches. An endpoint
listener is separate from the End run button. Leave the missed outage run to
close automatically. The new listener takes an exclusive lock per local state
directory on macOS and Linux. Older releases and other directories cannot see
this lock.

After a successful install run a Factory contract rehearsal with
`caffeinate -i .venv/bin/forgeflow-relay practice`. Use the Factory contract
check assignment on the Relay endpoint. Verify its own debrief, then stop
practice with Ctrl+C. A passing rehearsal only checks that contract.

## Recovery option for future Pantry runs

Start the graded listener when ready with
`caffeinate -i .venv/bin/forgeflow-relay larkspur --openrouter --recover`.
This starts a listener and verifies model access. Starting an assignment is a
separate action in Sim Hours. Enter both secrets only at their hidden prompts.

The optional flag saves the current order and its two world credentials
encrypted in the local SQLite journal. The encryption key is derived from
your Relay credential using HKDF. The Relay and model secrets are never
written to that checkpoint. The checkpoint is usable for up to two hours,
is removed on observed expiry or run closure, and expired rows are cleaned
when recovery is enabled again. Other journal data, including ticket and
interview records, remains private local data. Keep .runtime out of Git and
never send it to support. Without the flag the listener keeps world credentials
in memory only and cannot reload them after process exit.

If the connection drops, allow automatic reconnects. If the process itself
exits during a future open run, restart with the same command, working directory,
revision and Relay key. Matching inbound traffic restores the saved state.
For a confirmed open run where no further messages are coming, append
`--resume-run RUN_ID` once with the exact ID. This explicitly authorizes
recovery after the Relay connects. Check the run is open first. Never use this
for an old, closed or missed order. Avoid starting another assignment.

The initial order receipt, status and encrypted checkpoint commit together.
Interrupted discovery resumes within the remaining original 100-second
preparation budget. Previously reserved questions are skipped. A failed build
stays failed. Recovery cannot recover an order that was never received,
extend the deadline, or obtain a missing answer. A live version is restored
from its saved route. During an uncertain initial publication, matching delivery
is required to activate. An uncertain change stays on the prior route.

## Limits and safeguards

- HTTP world reads and MCP setup calls have 30-second timeouts. Individual
  operations retain shorter limits within delivery and build deadlines.
- The Relay backs off with jitter to 30 seconds. Server Retry-After delays can
  be longer. A successful inbox poll resets the backoff.
- HTTP 401 and explicit token expiry or run closure stop further calls for the
  affected run. The endpoint inbox uses a separate credential. It remains
  available for other assignments until stopped with Ctrl+C. If the platform
  sends no closure notice, stop the listener once the dashboard shows closure.
- The Pantry worker makes up to four background checks per pending reference.
  Approval evidence is matched to the original claim, checked with the team
  service and sent through the existing decision workflow. A saved payment
  receipt can finish an interrupted customer notice without another payment.
  A real settlement event is still required to confirm a refund. Requests for
  photos or human review remain pending. A later webhook can still arrive.
- Export from the project using `.venv/bin/forgeflow-relay export --run-id RUN_ID`.
  Check summary.json and timeline.jsonl locally. Recovery and follow-up events
  exclude credential values. Share only relevant status lines with support.

Rollback with the listener stopped and a clean working tree using
`git switch friday/phase14-mcp`. Do this between assignments. The previous
version does not read encrypted checkpoints.
