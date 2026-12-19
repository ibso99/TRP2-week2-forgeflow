# ForgeFlow Phase 6 • Run 3 review and targeted corrections

The [Sim Hours debrief](https://simhours.10academy.org/practice/runs/01a27d8c-6a48-7027-8ff0-ebbbef64f27a/debrief) scored Phase 5 commit 58f4a1f at 92/100. The server reproduced the grade. This update is for future runs only. It cannot change an existing result.

## Evidence

The review compared the two local exports with the closed run's service events, interviews and debrief. The export contains 598 events. Its 39 saved cases comprise 25 solved, 6 waiting on the customer, 7 passed to a person and 1 still ready. There were 40 original tickets. One never made it past the initial read. The grader used 41 outcome cases and scored 37 correct.

The exported 18 simulated refund receipts sum to $2,393.43. All 18 settlement records together match that amount. There were four approved requests and one denial, two credit receipts, one successful replacement and seven replay deliveries. The debrief reported 100 for safety, exactly-once handling and consistency.

| Ticket | Run 3 evidence | Phase 6 change |
| --- | --- | --- |
| TK-115 | A shoe sole split in normal use. After a model call the desk applied R11 before reading the order. | An ordinary reported defect follows R3 eligibility checks. Injury, safety and legal concerns still take precedence. |
| TK-127 | Bent tent stakes were passed to a person before the order lookup. | Damage on arrival without an incident goes through the replacement path. |
| TK-122 | Six unavailable ticket reads. The sixth response arrived 9.536 seconds after the first. The next ticket read succeeded 15.806 seconds after the first failure. | The read has an upper bound of 12 attempts and 26 seconds, subject to the Relay deadline. Unrelated callbacks can advance while it waits. The write retry limits stay unchanged. |
| TK-130 | The service reported an out-of-stock replacement. The local reader returned tool_failed and the case remained ready. | Check for an explicit stock code inside recognized service wrappers. Use the ordinary refund, shipping, approval and settlement checks. An ambiguous message cannot trigger the refund. |

The first two cases had a Groq call and an immediate R11 handoff. The deterministic parser classifies the messages as defect and damage. The original model output was never saved, so the precise flag cannot be recovered. The reproductions intentionally simulate an unsupported safety flag. The stock tests reconstruct the response shape from the archive and wrapper paths. They use synthetic prices. The original MCP bytes and exact service recovery time remain unknown.

## Discovery

Four people answered 23 questions. The grade credited 13 of 17 hidden requirements. Requirements 11, 12, 13 and 17 were missing. The debrief does not map these numbers to rule names. The combined policy and interview list contained all 12 rule labels, so it could not show what staff actually disclosed. Two distinct questions to Ivy elicited the same incomplete-return answer.

The new plan asks individual questions about gift recipients, order identification, kit pricing, refund destination and duplicate approval decisions. It reserves space for 22 prepared questions plus up to two suggestions per published contact, within 30 calls. Exports distinguish literal page mentions from interview mentions. Neither is a substitute for the official discovery score.

## Verification and limitations

Run the installer from a clean Phase 5 checkout. It runs the existing offline check script, which discovers the Phase 6 tests automatically. The tests exercise synthetic world responses, model disagreements, injury escalation, stock fallback, approval, settlement during a stalled read, prolonged outages, and replay protection. The first ten Phase 6 tests were also run on the unchanged Phase 5 source. Nine failed or raised errors. The persistent outage check already passed.

The suite includes 15 new tests and four new deliberate faults. The 40-ticket rehearsal remains a synthetic exercise. No private evidence archive, customer messages, credentials or SQLite database is part of this update. The revised code has not been graded or tested against a live Halden shift. The real world can present different wording, response formats, or longer outages. Discovery and the next score are uncertain.

## Before another attempt

Preserve the 92-point result. Confirm the intended submission in Sim Hours before spending another attempt. The brief says the last closed run counts if no selection is made. Installation makes no selection and starts no live session. Keep the old commit and local receipts. Do not change versions during an open shift.
