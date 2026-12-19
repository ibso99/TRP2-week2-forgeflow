# Phase 11 · Check the two Pantry builds

This is an offline acceptance test for the two fictional Phase 10 products.
Use your existing repository. Keep the Relay stopped.

```bash
.venv/bin/python -m forgeflow.larkspur.examiner
cat .runtime/phase11/inspection.json
```

The examiner opens the original Phase 10 journal in read-only mode and reads its
local product commits. It creates a temporary database for simulated tickets
and saves the latest result separately. If the Phase 10 exercise has never
run in this checkout, use the following offline command first.

```bash
.venv/bin/python -m forgeflow.larkspur.build_demo
```

The installer runs both demonstrations in a temporary directory. Its model
history will normally be empty. Run the examiner from the repository to see
the history from your own Phase 10 exercise.

## Understanding the optional OpenRouter message

"No supported proposal" means the stored suggestion list was empty. Phase 10
can reach this result after an empty model reply, when no eligible answer
was sent, or when the demo reuses a cached empty list. A successful key check
alone cannot distinguish them. Authentication or network failures use separate
error messages. The key is never needed to inspect existing evidence.

The report gives the number of build calls and successful responses recorded
under the fictional demo run. The Phase 10 history cannot identify which
particular terminal invocation reused the cache or explain why a model chose
an empty list. Phase 11 checks for cached results before requesting a key and
labels reuse. A suggestion can never authorize a payment or approve a build.

## A failure we reproduced

During an approval wait the ticket might close, merge or change, or an order
might move to another customer. In the previous rehearsal all four changes
still led to payment. The desk checked the payment balance and approval record
but missed the changed claim.

The updated desk compares ticket identity, status, message, replies, ownership
and the order against saved fingerprints before acting. It still checks
the balance. If the claim changed, it alerts accounts once, leaves the ticket
alone and holds the case for reconciliation. It also checks for changes
before a denial or settlement message. A settlement already recorded by the
payment service cannot be undone by holding the ticket.

## What passes

- Two saved Git versions match the expected source references, generated
  Python structure, values, metadata, order and history. The examiner checks
  the module structure against a separate trusted template and executes the
  equivalent trusted template. It never executes code retrieved from Git.
- Six hand-written approval cases cover €9.99, €10.00 and €10.01 under each
  version. The examiner checks the effects in the fake services and verifies
  that repeating deliveries cannot issue a second refund.
- Twelve approval cases cover merged tickets, closed tickets, changed buyers,
  edited requests, added replies and repriced items for both refunds and credits.
- Two versions share a simulated shift. A pre-change refund settles after the
  switch. A new €10 claim awaits approval. Rejection makes no second payment.
- Six kitchen and support cases check a rejected allergen swap, a skip, a late
  change, an office order and two credit decisions. The weekly job is repeated.

The handwritten checks never derive expected outcomes from the compiler's
predictions. The simulation still uses our own service fixtures and runtime.
The two policies and exact source sentences are fictional. A new actual policy
will need its own acceptance criteria. The report preserves the 36 topics
outside the compiler and keeps live release disabled.

## Remaining limits

The ticket recheck assumes the mock service's list of plain reply strings.
The real client might require a different decoder. A record can still change
between a read and a write. Safe recovery of an uncertain payment continues
to rely on service-side idempotency. The test checks replay with the fake
service. It cannot establish the live service's guarantees.

Run bash scripts/check_phase11.sh to repeat all checks. Deliberately broken
copies generate expected failures in the mutation section. No model requests,
GitHub writes or live attempts are needed. To return to Phase 10 with an idle
worker and a clean checkout, use git switch friday/phase10.
