# Reading the evidence

The collector took a snapshot on 19 December 2026 at 18:19:04 UTC. [Coverage](coverage.csv) reconciles all 3,084 exported events. The ledger contains 3,061 events. The other 23 are Halden conversations indexed by sequence number in [interviews](../conversations/interviews.csv). The same file contains 69 Pantry questions from saved state. The 132 [topic decisions](../conversations/decisions.csv) also come from saved state. State records are counted separately from events.

The private source file is 838,911 bytes. Its SHA-256 digest is `243138c070ead497459e5e9e1c6b4ee41914fc494f815f33860429ec5b31f3c4`. The collector selects seven run IDs and a subset of fields. Gaps in sequence numbers can reflect omitted event types. No credential, raw database or private download link is needed to inspect the tables.

- [Runs](runs.csv) maps labels to exercise IDs. Counts refer to rows retained in these tables. Empty cells indicate unavailable or inapplicable values. A zero count can mean no matching event was retained.
- [Stages](stages.csv) contains one row per selected event. Join on label and sequence. A service or model call can occur inside a delivery or build. Do not sum nested rows as elapsed wall time. Model rows include only observed token and cost fields. Release and build failure durations run from the matching order validation, rounded to milliseconds. Pantry 5's recovery lacks a separate validation timestamp.
- [Stage totals](totals.csv) reports how many rows actually have timings and prices. Missing amounts are excluded. For calls made concurrently, the sum is cumulative call time.
- [Releases](releases.csv) gives the full revision at activation. Contextual commits for related rows come from the corresponding release, including the first candidate for pre-release calls. They do not prove the intermediate step generated a new commit. A failed build has no assigned revision. The historical logs combine multiple stages and lack some timings.
- [Requests](../deliveries/requests.csv) records the observed version and delivery status. Real UTC time and simulated time are separate. All 23 redeliveries match the original version and receipt status. A failure without an identifier remains unlinked. Deferred means further work was outstanding.

## How to count requests

| Run | Timed receipts | Replays | Failure events | Interpretation |
|---|---:|---:|---:|---|
| Halden 2 | 40 | 7 | 0 | 39 handoffs and one request for information |
| Halden 3 | 38 | 7 | 0 | TK-122 and TK-130 have failed service calls without a delivery or a delivery_failure event |
| Pantry 1 and 2 | 0 | 0 | 0 | Both builds failed before release |
| Pantry 4 | 168 | 0 | 3 | All three failures have request IDs |
| Pantry 5 | 209 | 9 | 4 | All four failures lack request IDs |
| Pantry 6 | 44 | 0 | 46 | All 46 failures lack request IDs |
| Total | 499 | 23 | 53 | 575 event rows, including repeats and unlinked failures |

Each Pantry run that reached release includes one packing report in its timed receipts. The 224 queue entries and 81 retries are separate events. Counting them again as deliveries would inflate the total. No Pantry final status can be inferred from a successful status call alone.

## Reproduce the checks

Run `python3 scripts/verify_evidence.py` from the repository or extracted attachment. The check validates the joins, event counts, timings, costs and replay outcomes. A reviewer who holds the original private JSON can also run `python3 scripts/verify_evidence.py --snapshot /path/to/ForgeFlow-Run-Evidence.json` to regenerate the eight CSVs in a temporary directory and compare their bytes. A later export may have a different timestamp or additional events.

The [collector](../scripts/phase17_evidence.py) reads the original local journal. The [projector](../scripts/build_evidence.py) creates a fresh set of CSVs. Review any new export privately before publication.

## Archive records after these runs

The [Phase 19 example](../verification/phase19.md) uses its own run label and temporary tables. In new exports, `verification` and `gate_passed` preserve the checked revision when present. The `product_archive` row carries the archive commit. Its JSON detail links the source revision, order, issue, version and bot when recorded. A measured stage can carry order and issue context alongside the `instrumented` flag. The run totals exclude these stage summaries from model counts to avoid counting usage twice. Earlier records can lack the bot or gate order. The historical CSV files are unchanged.
