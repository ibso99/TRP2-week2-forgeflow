# Phase 2 local shift guide

This guide covers the local fixtures. See RELAY.md for the Phase 3 adapter.

## Inputs and decisions

The Week 2 worked example and two policy versions are recorded in
`src/forgeflow/halden/mold.json`. The settings drive the numerical rules.
The remaining branches are implemented in `policy.py`. The source is the
course brief. Live stakeholder discovery has not taken place.

Each example has a trusted, resolved ticket and one or more order lines.
Use the order's actual ID after matching an email. A missing order number and
unmatched email trigger a question. If there is a match but no resolved order
record, the desk hands the ticket to a person. A message string never supplies
authority to pay. Populate safety, legal threats, disputes, return history,
condition, defect and customer choice from verified facts. This release
does not infer them from raw text. An absent risk flag defaults to false in
these fixtures. Do not feed it unreviewed raw tickets.

| Rule | Local decision |
| --- | --- |
| R1 and R2 | Count days from delivery to the original ticket opening. Standard days 0–30 allow eligible refunds. Days 31–60 offer credit or exchange. |
| R3 and R4 | Covered defects override final sale and wear. Offer replacement first. If declined or unavailable, calculate a refund. |
| R5–R7 and R12 | Prorate the kit part, apply any missing-part deduction, cap at remaining paid value, sum lines and deduct one label fee. A merchant fault waives the fee and restores eligible original shipping on a monetary return. |
| R8 and R9 | Gift recipients get credit only. Missing identification prevents settlement. |
| R10 | Require approval for a single refund or credit strictly above the active threshold. An offer alone cannot transfer value. |
| R11 | Escalate safety incidents, legal threats, payment disputes or more than three returns in the prior 90 days. |

An action and a ticket state are different. A refund decision marked
`pending_approval` records a proposed amount. Only rows in `effects` represent
completed simulated benefits. All terminal customer replies cite the applicable
clauses and use the Halden Trail Support signature.

## Try a shift

Use one database per simulated shift. Run `.venv/bin/forgeflow-halden run`
and paste one JSON object per line. Ctrl+D exits. The CLI retains state across
restarts. The following event activates the worked holiday policy.

```json
{"kind":"change","request_id":"holiday","virtual_now":"2026-12-14T12:00:00-07:00"}
```

A new eligible $180 jacket now requires approval for $172.

```json
{"kind":"ticket.created","request_id":"d1","virtual_now":"2026-12-14T12:01:00-07:00","ticket":{"ticket_id":"J","order_id":"order-J","opened_at":"2026-12-14T12:01:00-07:00","delivered_on":"2026-12-01","items":[{"line_id":"1","paid_cents":18000,"original_unused":true}]}}
```

Copy the returned approval ID into this synthetic event. Use false for a denial.

```json
{"kind":"approval.decided","request_id":"d2","event_id":"a1","approval_id":"REPLACE_ME","virtual_now":"2026-12-14T12:02:00-07:00","approved":true}
```

For an outstanding question use `ticket.updated` with a fresh request ID and
the same ticket ID and original opening time. For an offer, repeat all verified
facts unchanged and set choice to credit or exchange. For an unidentified
return, supply the resolved order and item information.

## Routing and replay

The CLI's `serve` command starts a loopback-only signed MCP server. Set
SIMHOURS_REGISTRATION_SECRET to a temporary local token. Use the product ID
`halden-local` with `deliver`. Its payload is the ticket object for ticket
events or the event ID, approval ID and approved flag for approvals. To switch
the policy, send the change through the CLI's `run` command using the same
database. The server can keep running. The ordinary contract-check mode cannot
access this local desk. The integration test in tests/test_contract.py exercises
the local path over HTTP.

SQLite serializes the first request result, ticket decision, line reservations,
approval and simulated effect in one transaction. Repeated request IDs replay
the original response. New IDs for the same ticket or approval do not pay
twice. Overlapping claims on the same order line go to a person. A pending
approval keeps its original version. New tickets use their virtual opening
timestamp for policy selection. This local switch changes settings without
restarting the process. It is not a full blue-green product deployment.

## Decisions still needing confirmation

- Holiday credit E3 requires $167.20 on a $160 item. The base is $152 after
  the label fee. The $15.20 promotion is separate from the R6 cap. Confirm
  this treatment with finance before enabling external payments.
- A denied approval goes to a person. Mixed eligibility, zero balances and
  conflicting gift and replacement requests also go to a person.
- The local desk can model a replacement outcome supplied at intake. It does
  not poll inventory, create real labels, read raw messages or call live services.
- The tests and mutation checks are visible development evidence. They
  cannot substitute for a separately isolated examiner. No holdout performance
  or live closure rate is claimed. Production integration still needs the
  actual service schemas, per-action idempotency keys, retry and reconciliation
  logic, product generation, protected release checks and the run controls.

## Evidence

The regression output is in verification/phase2-check.txt. Initial published
decisions are in verification/halden-cases.txt. The mutation log lists each
planted error and the tests that failed in verification/halden-mutations.json.
The original verification/local-check.txt belongs to Phase 1. The user also
reported a successful Phase 1 Docker test on Apple Silicon targeting linux/amd64.
The updated image still needs a rebuild.
