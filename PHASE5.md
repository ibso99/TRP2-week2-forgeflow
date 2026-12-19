# ForgeFlow Phase 5 • Halden Trail

## Readiness

Complete the offline checks on the same Mac that will host Relay. Then use the separate Factory contract check. Keep the last Halden attempt in reserve until you review the practice result. Installing this update does not choose a submission or contact Sim Hours.

The previous graded run scored 51/100, with 7 correct outcomes in 41 scored cases, 0/17 requirements revealed and 7/100 for change. The local export has 40 distinct tickets. Of these, 39 stopped at the gift flag before any history lookup. No payment was recorded locally. The run archive shows wrapped results, Boolean flags, ticket text outside the ticket object and kit parts inside an order line. The raw MCP response bytes were unavailable. The Run 2 repair addresses this failure pattern and is included in this update.

## What changed

The first 18 Phase 5 checks against commit 4f3744a reproduced seven failures. The kit and gift scenarios reflect the brief and archived wording. The other cases are preventive tests. There is no evidence that each one cost points in Run 2.

| Reproduced failure | Current behavior |
| --- | --- |
| E7 asks the recipient an extra question | A verified gift, within the standard refund window, with a direct request and no reported wear, gets recipient credit. A $90 fleece yields $82. |
| E9 mentions both pot and pan | The desk excludes the retained component. The unused pan yields $43.43. |
| Only the retained part is identified | The desk requests human review before any payment. |
| Gift flags disagree | The desk stops the payment and requests review. |
| Return history crosses the limit during approval | The desk rechecks the purchase and 90-day history. Four returns trigger R11. |
| A credit is declined by the service | The desk rejects the receipt and never claims success. |
| Setting the final ticket status fails after settlement | Replaying the ticket resumes the help desk update using existing receipts. |

The factory now reads available policy pages even if another page fails. It uses the four published contacts to fill gaps in the roster. Its local export lists explicit rule and limit mentions separately from counts of answers. Only Sim Hours can determine which requirements were revealed. The interim decision rules come from the published Halden brief. Interview text cannot authorize a transfer.

Before a release, the harness checks E1, E2 and E3 for the proposed version. It refuses unsupported holiday changes. A separate check before payments compares the requested benefit with the balance, gift status and approval amount. A stored approval belongs to one ticket. Settlement references and ticket state are saved together. Clear routine refunds skip the model. Model-assisted interpretation remains available for other requests.

## Independent checks and scope

Run `bash scripts/check_phase5.sh` from the checkout. This uses temporary databases, synthetic examples and local HTTP MCP servers. No API key is needed. An expected FAIL or ERROR inside the mutation JSON identifies a test that caught a deliberately broken copy. The check exits unsuccessfully if a fault survives.

* The example ledger in `tests/test_phase5_examples.py` uses literal expected effects for E1–E10, plus the declined replacement path. The reference calculation uses Decimal dollars and 1,568 combinations. It does not import production thresholds or rounding functions.
* `tests/test_phase5_factory.py` covers a partial roster, failed page, unsupported change, failed release check, reference rollback, run isolation, practice sequencing and duplicate approvals across delivery and webhook.
* `scripts/mutation_check.py` changes temporary copies of the code. All 16 seeded faults were detected locally.
* `tests/rehearse.py` handles 20 synthetic scenarios before the change and repeats them after the change. The expected totals are 24 solved, 12 with a person and 4 waiting on the customer. Four new-ID replays, duplicate events, a lost receipt and two 503 results leave 16 refund lines and $2,156.76 settled. These counts describe the test data only.

The checks are independent calculations and service expectations written for this project. They do not constitute a separate protected Friday examiner or a live Halden grade. No private ticket bodies, authentication keys, raw run database or customer identifiers are required for these tests.

## Remaining uncertainty

* A Factory contract check exercises the Relay, submission, status, replay and version switch. Practice intentionally uses diagnostic replies and makes no customer or payment writes. It cannot verify real Halden payment receipts, approval callbacks, the number of requirements revealed or the final score.
* The E7 interpretation follows the published worked example. Explicit wear still prevents a routine credit. Unknown condition for ordinary eligible returns prompts a question. Ambiguous line selection, multiple units, unknown exchange SKUs and inconsistent balances require review.
* E3 after the change offers $167.20 on a $160 purchase. The service must support the extra credit before the desk can issue more than the verified remaining balance. Such a request currently goes to a person.
* Do not restart Relay during a run. Event receipts persist, but live world tokens are only in memory. A new process cannot recover an open world unless Sim Hours supplies the order credentials again. Keep the Mac awake and connected.
* The local tests simulate Groq responses and outages. The optional live Groq probe happens separately when starting Halden with --groq. Python 3.12 was used for local verification. No Docker build is required for this Mac workflow.

## After a practice check

Look for an accepted submit_order and confirmation of releases 1.0.0 and 1.1.0. Review the practice debrief for duplicate handling, timed responses and the scheduled job. An accepted Relay reply alone does not prove the underlying order succeeded. From the project directory, use `.venv/bin/forgeflow-relay export --run-id RUN_ID` with the actual practice run ID. Check summary.json and timeline.jsonl in the printed folder. Do not share tokens, the SQLite file, unredacted payloads or environment files.

For Wednesday, the marked Halden run is the submission. If no run is marked, the latest closed Halden run counts according to the interim brief. Verify the selection separately.
