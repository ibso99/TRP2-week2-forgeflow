# Phase 9 · Larkspur Pantry workflow rehearsal

Use this phase to inspect what ForgeFlow would do after receiving a ticket.
Run the following from your existing checkout.

```bash
.venv/bin/python -m forgeflow.larkspur.workflow_demo
```

The five tickets run in a fresh, temporary database. Every business record,
policy value and service response in this demo is fictional. It never reads a key.
Run `bash scripts/check_phase9.sh` for the full suite.

## What to watch

| Ticket | Evidence supplied by this exercise | Expected result |
| --- | --- | --- |
| 1 | The requested week matches the active subscription and packing has not started. | Skip one box and count the change once. |
| 2 | The customer avoids milk. The requested meal contains milk. | Hold the swap for review. |
| 3 | The purchase belongs to an office account. | Refer to office orders and accounts. No card refund. |
| 4 | A spoiled item is valued at €6 and the customer explicitly accepts credit. | Alert operations and issue a single credit. |
| 5 | A missing item is valued at €12, above the invented €10 approval limit. | Wait for approval, recheck the balance, initiate one refund and wait for settlement. |

The demo repeats the last approval, settlement and scheduled job. You should
see one refund, one credit and one filed report. The report counts confirmed
changes recorded by this desk for that week. It cannot tell the kitchen how
many boxes to pack without a complete order source and an agreed format.

## Follow ticket 5 in the code

1. `workflow_demo.rehearse` calls `Desk.handle` with a ticket ID, order ID and
   simulated time. The same ticket has the same work identity across retries.
2. `Desk.plan` reads the ticket and order via `Services.call`. It checks the
   customer before planning any changes. `rules.parse` reads a narrow set of
   English requests. The amount comes from the order. Customer text cannot
   supply payment amounts, authorizations or service names.
3. `rules.compensation` checks the delivery time, prior returns of money and
   remaining balance. A claim on the same order and item is reserved in SQLite.
   Other tickets for that item go to review.
4. `Desk.advance` requests approval and saves the reference. `Desk.event`
   matches the incoming decision to the amount and subject, then reads the
   approval back from the team chat service. Unmatched events are deferred.
5. `Desk.pay` reads the balance again before the initial payment. A changed
   balance triggers review. `Desk.write` records each intended operation before
   sending it and saves its receipt. A repeat after a lost acknowledgement uses
   the same idempotency key. This relies on remote deduplication by key.
6. The refund stays pending until a settlement with the same refund ID,
   order ID and amount arrives. Only then does the desk send its final reply
   and mark the ticket solved. Credits use a separate service operation.

## Why the live switch stays off

Phase 8 records who said what. Phase 9 shows how specific decisions can work
once the rules are known. A draft cannot be loaded as a Policy. The exercise
constructs its own Policy in workflow_demo.py. Desk refuses both live app and
factory roles. No Relay command starts Larkspur.

Before a real deployment we still need to do the following.

- Interpret the actual interviews and policy pages, keep source references,
  resolve disagreements and independently test each rule and change order.
- Map real service responses to these strict internal records. Check the
  exact request and receipt shapes against the authorized practice services.
  This rehearsal assumes explicit success receipts and canonical meal tags.
- Confirm compensation basis, prior-refund attribution, timing, approval
  authority, credit consent, office procedures, escalation routes and messages.
  Missing information goes to review. Invoice adjustments, automatic duplicate
  merges and partial compensation remain unsupported here.
- Broaden customer language handling. This rehearsal accepts only short phrases
  and uses no language model. It does not interpret free-form food incidents.
- Connect the Relay, release process and scheduler. Arrange durable redelivery
  for early events, reconcile ambiguous writes and confirm the complete weekly
  report. This rehearsal takes the scheduled trigger as given. It does not
  create a timer. It assumes one serialized worker per run.

## Recovery and local data

With a clean checkout and idle Relay, use `git switch friday/phase8` to return
to discovery or `git switch friday/phase9` to resume. The example database is
temporary. Real service records, addresses, evidence and keys must stay private.
The existing local .runtime directory is left in place. No dependency changes.
