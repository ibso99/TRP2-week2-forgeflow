# Reading the evidence

The snapshot was taken on 19 December 2026 at 18:19:04 UTC. These tables are a selected reconstruction. The source pasted into chat was truncated in the middle. Halden 3 also has a separate exported timeline. The public tables transcribe or project selected fields from those records. They are not an original database dump. Full historical logs and product repositories are unavailable here.

- [Runs](runs.csv) maps labels to exercise IDs. Counts refer to rows retained in these tables. Empty cells indicate unavailable or inapplicable values. A zero count can mean no matching event was retained.
- [Stages](stages.csv) contains one row per selected event. Join on label and sequence. A service or model call can occur inside a delivery or build. Do not sum nested rows as elapsed wall time. Model rows include only observed token and cost fields. Release and build failure durations run from the matching order validation, rounded to milliseconds. Pantry 5's recovery lacks a separate validation timestamp.
- [Stage totals](totals.csv) reports how many rows actually have timings and prices. Missing amounts are excluded. For calls made concurrently, the sum is cumulative call time.
- [Releases](releases.csv) gives the full revision at activation. Contextual commits for related rows come from the corresponding release, including the first candidate for pre-release calls. They do not prove the intermediate step generated a new commit. A failed build has no assigned revision. The historical logs combine multiple stages and lack some timings.
- [Requests](../deliveries/requests.csv) records the observed version and delivery status. Real UTC time and simulated time are separate. A redelivery preserves the first decision's version. A failure without an identifier remains unlinked. Deferred means further work was outstanding.

## Coverage by run

| Run | Included records | Missing or limited evidence |
|---|---|---|
| Halden 2 | Two releases, 40 delivery and model pairs, final states, seven repeats, factory calls and selected retries | Most application calls and provider charges |
| Halden 3 | Separate exported timeline, interviews, both releases, 38 timed deliveries and seven repeats | Two ticket IDs have service events without delivery receipts. Some final states lack joined ticket IDs. |
| Pantry 1 and 2 | Order and build failure times | No release or delivery receipts in the selected records |
| Pantry 4 and 5 | Discovery, review cost, release, two delivery examples per run and selected failures or repeats | The middle of the shared export was cut off. Service, queue and delivery coverage is incomplete. |
| Pantry 6 | Review, release, 44 timed receipts, 46 failure events and selected service calls around retries and recovery | Incomplete service and queue history. No reliable mapping of the 46 failure events to specific tickets. |

## Verification and reconstruction

Run `.venv/bin/python scripts/verify_evidence.py` from the project root. It checks the published tables against each other. It cannot recover missing events or prove the original service accepted every request.

For a private, complete local journal, use `scripts/phase17_evidence.py` from the original checkout. Review the exported JSON privately before using `scripts/build_evidence.py INPUT.json NEW_DIRECTORY`. The projector writes new CSVs only. Inspect the output for sensitive values, check the coverage and update the narrative before publishing. The dated exercise IDs are explicit in the collector. The private export is excluded from Git.
