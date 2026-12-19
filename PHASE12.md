# Phase 12 · Pantry Relay and change-order rehearsal

**Scope.** This phase connects the existing Factory and Relay to the Pantry
workflows on local MCP servers. It uses fictional records and a temporary
journal. The graded Larkspur mode is still disabled. No API key is needed.

## Reproduce the rehearsal

Run the following from your checkout with the Relay stopped.

```bash
.venv/bin/python tests/rehearse_pantry.py
```

The exercise intentionally submits an unsupported change and a second change
that the local server refuses. Expect those two failures inside the test.
An unexpected failure stops verification. A passing run ends with
"Pantry Relay passed | 2 versions | 2 refunds | 1 report | 0 duplicate effects".
The two refunds belong to separate fictional orders. Every delivery for an
already processed ticket reuses the first result.

The full check is `bash scripts/check_phase12.sh`. It runs the previous
regression tests, deliberate fault checks, the Halden shift and both the
independent Pantry examiner and the new local Relay rehearsal.

## Trace the calls

1. Worker.poll reads the local inbox. Worker.respond acknowledges the message,
   runs Harness.dispatch and sends the answer. The local servers bind only to
   127.0.0.1 and shut down after the test.
2. Harness.submit acknowledges a new product and queues the build.
   Pantry.prepare checks the operations, discovers the order and generates a
   local Git product. The simulated Factory receives the generated commit.
3. For changes, amend parses each complete statement, preserves unchanged
   values and source references, and rejects partial or conflicting changes.
   Each change gets its own Git reference. The journal identifies the active
   version. A rejected candidate cannot claim the next active version.
4. Harness.activate switches the product and the version together. The
   rehearsal verifies an initial receipt and a change receipt. The existing
   Factory also supports recovery of a lost first receipt from matching
   delivery traffic. That recovery does not apply to change orders.
5. Pantry.handle passes the app session to the desk. Ticket delivery,
   scheduled packing jobs and app callbacks serialize writes. Delivery IDs,
   ticket IDs and report weeks protect against replays. A reused ID carrying
   a different payload is rejected.
6. Pantry.webhook saves a validated event before trying it. If the matching
   refund is still being created, its settlement can wait in SQLite. The
   next delivery or event can drain the queue. Mismatches are quarantined.
   Duplicate payments still depend on service-side idempotency.
7. The run exporter counts Pantry cases, payment receipts and settlements.
   No app or Factory token is required to inspect the resulting summary.

## What the rehearsal proves

| Sequence | Expected evidence |
| --- | --- |
| Skip one box twice | One subscription write |
| Deliver the same packing job twice | One report, one skip |
| Missing item worth €10 before change | One refund pending settlement |
| Unsupported change, then refused change | Version 1.0.0 still active |
| Corrected approval boundary | Version 1.1.0 accepted |
| Repeat the earlier ticket | Original version and no new payment |
| Missing item worth €10 after change | Wait for approval |
| Settlement arrives before approval, then both repeat | Exactly one further refund and a solved ticket |

## What still needs live evidence

The preview identifies local delivery timestamps, per-day kitchen cutoffs,
payment amounts in minor units, subscription operation aliases and callbacks.
It does not expose a complete populated service response or the client's
actual rules. The nested examples in these tests are plausible fixtures.
Wrong or missing fields can prevent a decision. The adapter supports Irish
cutoffs and refuses ambiguous delivery timestamps.

The new adapter accepts local test origins only. Its limited change grammar
cannot yet interpret arbitrary client wording. The remaining 36 interview
topics still need coverage, including the real report contents, office
authority, escalation and exception rules. The local exercise sends events
through a test Relay. It does not independently test the platform's signature
handling, a public repository, or the external shift. A successful rehearsal
does not establish a grade or give approval to start a graded run.

## Next connection

To prepare for a Factory contract check in the separate diagnostic mode,
run this command with no other Relay active.

```bash
caffeinate -i .venv/bin/forgeflow-relay practice
```

Enter the Relay key only at the hidden prompt. This opens a listener.
The intended scenario for that listener is factory-contract-check.
Do not select the graded Pantry assignment in practice mode.
The platform check exercises the Factory connection, not the real Pantry
policy. Stop the listener with Control-C before switching Git branches.

With a clean working tree, git switch friday/phase11 returns to the previous
version. The installer leaves your existing .runtime and prior branches intact.
