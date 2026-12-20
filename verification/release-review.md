# From a staff answer to a running release

## What did the staff authorize?

[Halden 3, exchange 572](../conversations/interviews.csv) records the question “Which refunds need your approval?” Tomas answered “Any single refund or credit above $250 waits for approval in #refund-approvals. $250 exactly does not.” This confirmed the published [R10](../src/forgeflow/halden/mold.json). For the original policy, the [decision engine](../src/forgeflow/halden/policy.py) compares the benefit in cents against 25,000. Exactly 25,000 passes this check and 25,001 requires approval. [Boundary tests](../tests/test_halden_policy.py) also exercise the holiday threshold.

[Pantry 6, Q05](../conversations/pantry-6.json) asked accounts which amounts required approval for refunds and credits. The reply was “Refunds of €300.00 or more need my approval in #accounts before money moves.” The [decision row](../conversations/decisions.csv) records the role `accounts`, topic `approval`, status `reported` and source `Q05`. The [parser](../src/forgeflow/larkspur/pantry_policy.py) sets `approval_limit=30000` and `approve_at_limit=True`. A €300 refund needs approval. The answer supplies no separate credit limit. Question IDs restart for each run.

**Where a default matters.** The same interview has no answer for `accounts.invoice`. Its decision is `unknown` with an empty source list and reason “No clear reply.” [compile_mold](../src/forgeflow/larkspur/mold.py) marks `default=true`, `action=hold_for_review` and explains why uncertain requirements cannot authorize money movement. The specific invoice procedure is a local safeguard. [invoice_flag](../src/forgeflow/larkspur/services.py) checks the records, [Desk.plan and Desk.advance](../src/forgeflow/larkspur/desk.py) send recognized cases to accounts and leave the ticket pending. [test_invoice_handoff](../tests/test_phase21.py) checks five sources of invoice evidence twice, with no payment. This describes the Phase 21 application path. The factory handles deployment separately.

## Which build served the 13:11 release?

[Pantry 4](../conversations/pantry-4.json) · 19 December 2026 · run `01a28e6d-048e-75cf-87de-030f1e6437b0` · order `larkspur-order-1`.

| [Ledger sequence](../ledger/stages.csv) | What the record establishes |
|---|---|
| 1515 | The factory validated the order. |
| 1532–1534 | Three verification calls went to `openai/gpt-oss-120b`, using 2,120 tokens and USD 0.000302365. |
| 1535 | Review withheld the missing-item action for an unsupported condition. Six actions remained enabled. The model can withhold a proposed permission. Only the policy and service checks can authorize a write. |
| 1536 | The verification event lists schema, Git and policy checks against local product `e97c92df7c8669ae326eebd4ec5eeac0f68268fc`. |
| 1537–1538 | The factory recorded a successful build announcement and a [release receipt](../ledger/releases.csv) for 1.0.0 at 13:11:13 UTC. |

There is no recorded GitHub issue, creator or archive commit for that historical release. The [bot rehearsal](phase18.md) used another order and a different commit. In the [reproducible archive test](../tests/rehearse_archive.py), a mock GitHub endpoint represents `fixture-bot`. The [archive client](../src/forgeflow/sim/product_repo.py) verifies the account and private repository owner, checks the issue title, author and body, and references its number and run in the product commit. A changed source in a reused issue now blocks publication. The [trace](phase19-synthetic.json) identifies both the checked source and the published archive revision.

## What happens if a change arrives during a ticket?

[Harness.prepare](../src/forgeflow/sim/factory.py) runs checks before publication. For each enabled subscription or address change, [the gate](../src/forgeflow/sim/release_gate.py) now runs [synthetic amendments](../src/forgeflow/sim/schedule_checks.py) twice. It tests the second before cutoff, equality, the second after cutoff, mismatched customer or subscription, and inactive subscriptions. Swap probes include a declared allergen, incomplete dietary evidence and a missing meal. These probes exercise the pure amendment function. They do not validate every interview statement, service response or weekly packing total.

After confirmation, activation commits the route and version together. [Queue intake](../src/forgeflow/larkspur/queue.py) binds each accepted job to a [saved policy and permissions](../src/forgeflow/larkspur/binding.py). The worker verifies that snapshot even after a restart. The selected route stays local to the request. A replay under another request ID reuses the original work identity.

The [restart test](../tests/test_release_binding.py) queues a €37.50 claim under a €300 threshold, stops the worker and changes the threshold to €30. The original claim reaches settlement processing once, including its replay. A new claim waits for approval. A second test corrupts the snapshot and checks that no write occurs. These are offline results. The [historical failures](../deliveries/requests.csv) still lack version evidence.

## Reproduce from the installed checkout

```bash
python scripts/trace_releases.py
python scripts/verify_submission.py
python scripts/verify_requirements.py
python tests/rehearse_archive.py
python -m unittest discover -s tests -p 'test_release_binding.py' -v
```

The trace command recompiles the 132 retained Pantry topic decisions, compares them with the CSVs and checks the three review extracts byte for byte. It only reads the files unless explicitly invoked with `--write`.
