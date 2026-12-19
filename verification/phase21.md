# Phase 21 · What the records can establish

Run these commands from the installed checkout. They use local data and fictional cases. The [selected output](phase21-checks.txt) records the results.

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_phase21.py' -v
.venv/bin/python scripts/verify_requirements.py
.venv/bin/python scripts/verify_submission.py
```

## Four partial checks

The [map](requirements.md) links each topic to a test. The four additions below check what the harness can establish today. They leave the historical evidence and unanswered questions intact.

| Topic | What the test checks | What remains unknown |
|---|---|---|
| Halden success | [Final-state counts](../tests/test_phase21.py) distinguish ticket state from the initial delivery acknowledgment. Of 38 final rows in Halden 3, 19 lack a request ID, including 18 of the 25 solved rows. | Without the routine subset, staff involvement and a payment audit, the records cannot establish 70% unattended closure or zero improper refunds. |
| Payment test mode | [World validation](../src/forgeflow/sim/world_access.py) permits the shared Sim Hours endpoint or an explicitly configured loopback fixture. The [gateway](../src/forgeflow/sim/gateway.py) and [response parser](../src/forgeflow/sim/responses.py) check explicit mode fields. | Absent flags are allowed for compatibility. The shared endpoint provides no independent proof of how the provider routes money. A response can arrive after a write. |
| Pantry success | The [report check](../scripts/verify_submission.py) separates one packing report per active Pantry run from ticket receipts. Pantry 4 has 167 handled ticket receipts. Pantry 5 and 6 have 208 and 43 deferred ticket receipts respectively. | There are no recorded final ticket states and no confirmed success threshold. The number resolved is unknown. |
| Invoice adjustments | The [Pantry adapter](../src/forgeflow/larkspur/services.py) checks invoice references before discarding extra fields. The [desk](../src/forgeflow/larkspur/desk.py) holds recognized invoice cases for review. The [tests](../tests/test_phase21.py) cover repeated delivery and a changed balance record while approval is pending. | This is a conservative local default. Missing invoice indicators, unfamiliar fields and indirect wording can escape detection. The harness cannot adjust invoices or undo a payment already sent. |

## Reading the submission checks

[The CSV verifier](../scripts/verify_evidence.py) reconciles the retained events, stages, versions, delivery records, costs and replays. [The submission check](../scripts/verify_submission.py) then compares every release row's label, version, UTC time rounded to seconds, revision and sequence with the release table. It rejects Pantry releases before the exercise opened. It recomputes all three numerical tables in [RESULTS.md](../RESULTS.md), including the allocation of review costs. It checks that each claim row cites a file and that the links in [CLAIMS.md](../CLAIMS.md) resolve.

The tests deliberately change a release revision, time, sequence and selected results. They also reject duplicate and unmatched identifiers on final rows. A blank identifier stays unlinked. The verifier cannot judge the meaning of a citation, validate every narrative sentence or recover omitted events.

## Evidence for review

| Area | Start here | Limit to explain |
|---|---|---|
| Discovery and molds | [Interviews and defaults](../conversations/README.md) and [rule map](requirements.md) | A reported answer can omit a condition. Q09 repeats a remedy without providing the unit price. |
| Build and traceability | [Release register](../RELEASES.md), [bot rehearsal](phase18.md) and [order walkthrough](phase19.md) | Only the separate synthetic exercises demonstrate the bot and issue path. No historical bot link can be inferred. |
| Checks and gate | [Payment examples](phase20.md) and [planted faults](phase17-mutations.json) | The separate checker trusts inputs collected in the harness. Offline regression tests do not all run at release. |
| Deployment and traffic | [Publication and queue behavior](../DESIGN.md) and [receipts](../deliveries/requests.csv) | A deferred Pantry job can execute under a later route. A build can delay intake. |
| Routing and cost | [Results](../RESULTS.md) and [stage totals](../ledger/totals.csv) | Halden used fewer model tokens. Other changes prevent attributing speed or quality gains solely to routing. |
| Claims | [Evidence and client note](../CLAIMS.md) | Cross-check results against the files. Missing prices, incomplete runs and unavailable final states constrain the conclusions. |
