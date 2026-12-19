# Halden Trail operations and interview notes

## Follow one delivery

1. Sim Hours queues a Factory call. The worker acknowledges its message ID and
   dispatches deliver. A cached response handles a repeated message or request.
   For ticket.created the ticket ID also identifies replays with new request IDs.
2. The harness checks the live run and product and opens the service connection
   using the app token. It reads the help desk's top-level text, identifies the
   order, and checks the order line, customer, disputes and return history.
3. Local language rules or an optional model extract intent. An ambiguous
   identity triggers a request for information. Embedded commands trigger review.
   The model never receives payment tools. The policy evaluates integer cents,
   clauses and eligibility from verified records and the original opening date.
4. A refund above the current threshold requires approval. The handler stores
   the expected ID, ticket and amount. It returns deferred and waits for
   approval.decided. Before a payment it rechecks the order and dispute status.
   A changed order or denied request goes to a person.
5. Each remote write has a deterministic key. A transient failure reuses the
   same key. The remote service must honor the key after a lost receipt.
   Refunds wait for all matching refund.settled events, including any eligible
   shipping refund, before the final reply and solved status.
6. Compare the request ID, ticket ID and timestamps in timeline.jsonl with the
   official run record. Look for the decision, service calls, approval, writes,
   settlement and final state. A delivery may be deferred even though the same
   ticket later closes. summary.json separates proposed amounts from settled
   refunds. Local counts do not establish the official score.

## Trace the change

The factory token is used for view, ask_person, policy pages, schema checks
and release reports. The initial release is 1.0.0. A recognized holiday order
switches to 1.1.0 and calls report_change_live. The local route is restored on
a failed report. Deliveries arriving while the new route is being prepared wait
for that job. The effective boundary is the change order's virtual timestamp.
Existing approvals keep their original decision. Matching uses the published
45-day, 10% and $150 terms. It cannot interpret arbitrary policy updates.

| Decision | Initial policy | Recognized holiday change |
| --- | --- | --- |
| Refund window | Up to day 30 | Up to day 45 for Nov 15 through Dec 31 deliveries |
| Late credit | Up to day 60 | Add 10% after the label deduction |
| Approval | Strictly over $250 | Strictly over $150 |

R6 limits paid value. The worked example offers $167.20 on a $160 order.
The adapter retains that offer and routes a requested credit above remaining
value for review. Confirm the treatment of promotional value with Finance.
The policy reads stakeholder answers for evidence. It does not convert those
answers into new executable policies automatically.

## Evidence and limitations

The rehearsal uses 20 hand-written cases on both sides of the change. It
includes two temporary errors, including a lost refund response, plus repeated
approvals, out-of-order shipping settlements, duplicate notifications, an
embedded instruction and replays with fresh IDs. These are local scenarios.
The actual run controls the world schema, delays, customer wording and grading.
A single worker serializes actions. Long outages can exceed deadlines. The
adapter resolves one unambiguous merchandise line plus shipping. Ambiguous
multi-item returns and missing exchange SKUs require review. Unknown customer
phrasing can produce conservative referrals or incorrect classifications.

Keep the database private. The export selects structured events and excludes
raw customer text, interview answers, policy bodies and credentials. Identifiers
can still be sensitive. Review everything before sharing. Use the local STOP
file in the state directory to block startup or stop later polling. Stopping
mid-run risks missed messages.

## References

- [Factory contract and scenario guide](https://simhours.10academy.org/practice/help/factory-contract)
- [Halden Trail world](https://simhours.10academy.org/practice/worlds/halden-trail)
- [Groq structured outputs](https://console.groq.com/docs/structured-outputs)
- TRP2 Week 2 Interim, The Halden Trail Run, and the worked policy in the Week 2 brief

## Order validation after the first live attempt

Relay accepting the reply and the harness accepting the order are separate
events. Look for `submit_order accepted by ForgeFlow` followed by a confirmed
release. If the order is declined, keep the error code and the run ID private
to the appropriate support thread. Never send raw order bodies or tokens.

Sim Hours support confirmed that every real order uses
`https://simhours.10academy.org/api/mcp` on port 443. The harness accepts
the same URL with explicit `:443`. Each world token identifies its run.
Factory discovery and release calls use the factory token. Live service
calls use the app token. Both travel in the Authorization header as Bearer
credentials. The worker keeps the run ID for matching orders, deliveries,
and local records. The Relay connection still uses `/api/mcp/relay`.

The worker rejects a conflicting run, other origins, unexpected paths, URL
credentials, queries, fragments, and absent tokens. A redacted world_shape
event and the rejection code are available via export --run-id even before
release. Restart the worker after updating. An acknowledged order cannot
be recovered by restarting. Use practice mode for factory-contract-check
and halden mode for Halden Trail. Select the scenario explicitly before
starting. A live run is required to verify acceptance of real credentials.

## Reading service responses after Run 2

The exported Run 2 timeline recorded 39 successful order lookups followed by
manual review with unknown_flag, and no customer-history lookups. The first
flag in that interval is gift. Discovery called view and policy_list, but
no interviews or policy page reads followed. Run 2 had 40 model calls. The
export does not contain the original MCP frames or model decisions.

A local replay of the archived service record format reproduced this pattern.
The previous decoder extracted result only when that was the only field.
The world adapter now checks errors on each layer and unwraps common response
objects, stopping at recognized business fields. The Relay decoder stays
separate. No missing flag is converted to false. Ticket IDs, order IDs and
line keys are checked for conflicts. Model calls require actual ticket text.

The factory uses the roster and suggested questions from view, falling back
to the four contacts in the published Halden brief when the roster is absent.
It reads identified policy pages and records counts of questions and answers.
The scripted policy still governs payments. Neither model output nor an
interview response can create new payment rules. The discovery counts show
activity only. Sim Hours measures actual requirement disclosure separately.

The updated rehearsal wraps the mock service responses and tests both policy
versions. It uses synthetic orders and no model keys. The exported summary now
includes review reasons and discovery counts. Service rows include wrapper
names on success. Raw service bodies and conversation text remain excluded.
