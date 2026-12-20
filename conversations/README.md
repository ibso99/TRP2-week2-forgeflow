# Interview evidence and defaults

The [interview table](interviews.csv) contains 23 recorded Halden exchanges, 25 answered Pantry questions and 44 unconfirmed Pantry 1 questions with blank answers. Halden IDs are event sequence numbers. Pantry IDs restart at Q01 for each run. Join on both run label and ID.

The [decision table](decisions.csv) covers 44 topics per Pantry mold. Runs 4 and 5 each have eight reported topics and 36 unknowns. Run 6 has nine reported topics and 35 unknowns. A reported topic means a contact replied. The compiler still checks whether the answer supports the proposed rule and considers other replies and policy pages.

## Review a specific decision

[Pantry 4](pantry-4.json), [Pantry 5](pantry-5.json) and [Pantry 6](pantry-6.json) place the retained questions, answers, parsed values, 44 topic decisions and default next to each release. These files reconstruct the interview portion of each mold with the current compiler. They omit unavailable page text, staff identities and original draft fingerprints. The [verification script](../scripts/trace_releases.py) checks the decisions against their exported sources. See the [approval and invoice examples](../verification/release-review.md).

## What the interviews established

| Source | Reported rule | Limit on interpretation |
|---|---|---|
| Halden 3, 570 and 578 | At least 70% of routine tickets should close without a person. Escalate injuries, legal threats, payment disputes and high return frequency. | The export does not identify the routine-ticket denominator. |
| Halden 3, 572 and 590 | The original limit is strictly above $250. Delivery is day zero. | The holiday change has separate terms. |
| Halden 3, 606 and 612 | The first reply redirected the question. The second discussed missing parts. | Neither answered the intended question. Settlement matching and gift rules require other evidence. |
| Pantry 6, Q01 and Q09 | Refund a missing meal to the card at its price. A spoiled meal needs a photo for credit. | Neither reply gives a unit price. Require a trusted price and check the balance. |
| Pantry 6, Q02 and Q08 | The delivery-day schedule supersedes the 48-hour page. Respect declared allergens. | The reply leaves exact cutoff equality ambiguous. Skip was withheld in this run. |
| Pantry 6, Q03 and Q05 | Office refunds and changes require office authorization. Refunds of €300 or more need accounts approval. | The accounts reply does not state the same threshold for credits. |
| Pantry 6, Q04, Q06 and Q07 | Use the team's sign-off, file the previous week's Monday report and merge repeat complaints. | A report receipt alone cannot verify its contents. |

## Defaults and reasons

The [published Halden mold](../src/forgeflow/halden/mold.json) separates rule values from implementation assumptions on rounding, prior reimbursements, gift conflicts and holiday bonuses. Where the worked credit example exceeds the remaining paid balance, the issuance check can still block payment. Finance should reconcile that conflict.

For Pantry, no contact confirmed a procedure for invoice adjustments. The current [invoice checks](../verification/phase21.md) send recognized cases to accounts because the card remedy alone cannot settle an invoice. This is a local default.

For Pantry, exact cutoff equality is treated conservatively because the contact described changes after cutoff without authorizing the boundary. Missing customer links, unspecified meal prices, incomplete allergen evidence and unsupported changes prevent automatic execution. These defaults avoid changing another customer's subscription or guessing a payment. An unanswered question is never counted as approval. See [policy compilation](../src/forgeflow/larkspur/pantry_policy.py), [record matching](../src/forgeflow/larkspur/records.py) and [field routing](../src/forgeflow/larkspur/field.py).
