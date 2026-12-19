# Phase 15 · Larkspur Pantry

Base revision 43826de, tag phase14-recovery. Install from a clean working tree with the Relay stopped. Run the installer from the downloaded package. It leaves the earlier branch and .runtime intact. No network package installs are required.

## Why this revision exists

Run 4 read 167 tickets and recorded every saved case as ignored. The helpdesk sends an empty merge reference and a numeric reply count alongside a nested ticket. The older desk expected null and a list. It also held the missing-meal action after model review and rejected a change instruction. The exact change text and the live order, payment and subscription response schemas were unavailable. The extra shapes tested here are explicit assumptions.

## How the desk decides

1. Validate the delivery and persist ticket and order references. Wait up to five seconds for foreground completion. If still busy, return deferred and continue in the worker. Only ticket-created jobs use this queue. The worker reuses an app connection for nearby deliveries and applies the active verified policy when it processes a new case. A previously saved case retains its plan.
2. Treat an empty merge string as no merge, and an integer zero as no replies. Preserve real merges, closed tickets, and existing messages. Recheck ticket identity, text, price, customer, delivery time, photo evidence and balance before payment. With count-only history the desk requires an exact count and a matching local receipt for each expected reply. A count cannot reveal edits which leave the count unchanged.
3. Resolve the order and customer first. Match one named meal, an unambiguous quantity on one line, or an entire box with a matching count. Use EUR cents from order records only. Quoted prices can veto an inconsistent claim. The desk does not estimate a price or trust a customer's statement that photo evidence exists.
4. Resolve next week using the simulated Irish date. A pause of N weeks starts with the matched box week. An unclear address prompts a question. The menu, dietary rules and packing cutoff still apply. OpenRouter reviews the build and can confirm two narrowly constrained scheduling patterns. It receives no order records for that classification and cannot supply amounts, IDs or dates.
5. Match a complete refund approval change. Threshold-only instructions inherit the previous comparison and channel. Inconsistent prior amounts, unrecognized clauses, changed channels, and conflicting amendments fail the build and preserve the previous release. A model veto remains binding. The log reports each held capability. Review text now includes meal quantities, duplicate protection and the two office/finance checks.
6. Keep cash movements idempotent. A settlement requires a matched event or an explicit settled refund record with matching order, reference and amount. An adjusted balance alone never closes a refund. Approval and settlement follow-up is bounded. A held request may need a person, evidence or a later webhook. Three unsuccessful job attempts, or a permanent error, produce a recorded failure. Check the inspector before relying on an acknowledgment.

## Checks before a graded attempt

Run from the project directory. The offline check is also run by apply.sh.

~~~bash
bash scripts/check_phase15.sh
~~~

The following optional paid check uses synthetic data, at most five requests and a shared local USD 0.05 allocation. It opens no Relay session. Expect seven covered actions, successful skip and pause classifications, and a final pass. If it fails, keep the graded listener off. Never share keys.

~~~bash
.venv/bin/python tests/check_phase15_model.py --openrouter
~~~

Then connect one practice listener and run the ungraded Factory contract check from Endpoints. Confirm it finishes before switching modes. The contract check cannot prove Larkspur business rules.

~~~bash
caffeinate -i .venv/bin/forgeflow-relay practice
~~~

After practice, stop it with Ctrl+C. Start a graded listener only when ready. The listener does not start a run.

~~~bash
caffeinate -i .venv/bin/forgeflow-relay larkspur --openrouter --recover
~~~

Follow PHASE142.md for restart and key handling. Never resume a closed run. If needed, in a separate terminal replace RUN_ID with the current run ID and check the local journal.

~~~bash
.venv/bin/python scripts/inspect_pantry.py --run-id RUN_ID
~~~

Watch for orders_get calls after ticket reads, real ticket actions, successful replies and a second release after change. Inspect holds and failures. The inspector outputs aggregate data and field types. Keep the database, raw payloads and full local evidence private.

To return to Phase 14.2, stop the listener, verify a clean Git tree and switch to friday/phase14-recovery. Do not switch versions during an active run. The prior release cannot resume new queue jobs.
