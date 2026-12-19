# ForgeFlow · Phase 16

## What Run 5 established

The Mac export counted 209 saved cases with incomplete_records. Its 136 queue events count deferrals during intake. They do not tell us how many jobs were left at the end. Sim Hours graded 42 outcomes, recorded 97 deadline misses across 312 availability checks and timed out the change receipt after 10,005 ms. The initial order was accepted in 609 ms. The terminal reported intermittent transport failures. The logs do not establish where the outage occurred.

The first recorded orders_get field set was customer, delivered_at, final_sale, gift_card, total and tz. The earlier order validator needed order_id, billing, week, subscription_id and items as well. It failed before choosing a useful action. The export contains types for the first record. It does not contain 209 complete order payloads.

## How the adapter works

- Check ticket and order ownership. Bind an omitted ID to the keyed read only when the ticket agrees. Reject conflicts.
- Ask for a missing address or required photo without needing a menu or prices. When a missing meal is unidentified and no lines are available, ask which meal.
- For incomplete orders, use orders_search with the verified customer. Accept only a unique match to the requested order ID. Require agreement across sources. A list of IDs cannot supply a subscription link.
- For claims, try payments_get if no line items were found. Use explicit meal prices in cents only, with the existing balance check, approval rules and re-read before payment. Neither a customer quote nor the whole box total establishes an item price. Office handling depends on the current run's reviewed rules.
- A subscription change still needs a verified subscription, an upcoming delivery, schedule data and a permitted action. Never invent a subscription ID or schedule a different order based on a similar number. Swaps still need menu and allergen evidence.
- Keep missing facts as specific review reasons. The diagnostic output includes field names and types, without raw messages. Save the runtime privately.

## Transport

An initial order or change uses a stored acknowledgment before starting World work. The build waits for the Relay reply attempt to finish. A lost response leaves its result unconfirmed. Replayed messages reuse the stored receipt. A tool-list transport failure can now receive up to three reconnects within the existing 100-second build budget. The worker respects the run stop and server retry delay. A disconnected Relay still cannot answer a message it never receives.

Queued ticket intake waits up to 1.5 seconds, reduced to 0.25 seconds under backlog. A deferral is a receipt. The worker still has to finish the job, update the helpdesk or wait for evidence. The export now includes acknowledgment timing and record shapes.

## What the tests establish

The installer runs the offline suite, Relay rehearsals, synthetic policy reviews and a 209-ticket stress test with 209 replays. Those ticket counts match the size of the exported case set. This uses invented cases and six-field records. When the mock services return no additional facts, the expected result is 209 pending cases, with no duplicate writes or unsupported payments. Pending cases are not a measure of successful resolution.

Separate tests verify a matched refund with settlement, a verified pause, duplicate prevention, office approval and changing prices. No live orders_search, payments_get or subscription response was available from Run 5. The additional response shapes are hypotheses. If those tools provide only totals or IDs, some actions will remain blocked.

## Before another graded attempt

Stop any listener. Install with the included apply.sh. If the checkout is dirty, inspect your changes first. This update does not modify the old branch, existing evidence or credentials. It uses the existing virtual environment.

Run the unlimited Factory contract check in practice mode. That check measures connectivity and protocol behavior. It does not establish which fields Pantry returns.

Ask support which service links an order to a subscription and meal prices. A field-only example is enough. The build cannot guarantee the next score or reverse an earlier grade.

After a future run, use the read-only inspector with its new run ID.

~~~bash
.venv/bin/python scripts/inspect_pantry.py --run-id RUN_ID
~~~

Keep old run tokens offline. Never use the Run 5 recovery helper again. For rollback, stop the listener and switch to friday/phase15-intent with a clean checkout. Do not roll back during an active run.
