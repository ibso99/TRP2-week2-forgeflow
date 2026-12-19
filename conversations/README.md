# Interview evidence and defaults

[Interview records](interviews.csv) preserve the fictional contacts' answers. Halden identifiers are journal sequence numbers. Pantry identifiers restart at Q01 in each run. The displayed euro sign has been normalized. Pantry 4 and 5 reuse the same first eight exchanges, listed by run. The ninth question in Pantry 6 sought an exact meal price. [Decision records](decisions.csv) cover the 44 Pantry 6 interview topics. Nine have direct responses, while 35 have no clear answer recorded under that topic. The compiler can also use policy pages and statements from other answers.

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

For Pantry, exact cutoff equality is treated conservatively because the contact described changes after cutoff without authorizing the boundary. Missing customer links, unspecified meal prices, incomplete allergen evidence and unsupported changes prevent automatic execution. These defaults avoid changing another customer's subscription or guessing a payment. An unanswered question is never counted as approval. See [policy compilation](../src/forgeflow/larkspur/pantry_policy.py), [record matching](../src/forgeflow/larkspur/records.py) and [field routing](../src/forgeflow/larkspur/field.py).
