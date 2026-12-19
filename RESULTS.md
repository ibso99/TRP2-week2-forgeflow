# Results and cost accounting

Run `.venv/bin/python scripts/verify_submission.py` to recompute the three tables from the published CSVs. [Scope and limitations](verification/phase21.md) distinguish delivery receipts from final ticket states.

## Halden Trail

The [routing change](verification/halden-routing.diff) allowed an unambiguous unused-item refund request to bypass model classification. The goal was to avoid an external call when local checks already resolved the intent. Across the two observed runs, recorded model calls fell from 40 to 10 and tokens fell from 17,022 to 5,768, a 66.1% reduction. Other code changes, failed requests and network conditions also differed. These runs cannot isolate the effect on latency or accuracy.

| Run | Timed deliveries | Median ms | Mean ms | Replays | Final states recorded |
|---|---:|---:|---:|---:|---|
| Halden 2 | 40 | 3,507 | 5,121 | 7 | 39 with a person, 1 waiting for customer |
| Halden 3 | 38 | 2,441.5 | 2,721 | 7 | 25 solved, 7 with a person, 6 waiting for customer |

Among the 38 ticket IDs with a timed delivery in both runs, 32 returned a receipt sooner in Halden 3. The median of the 38 paired reductions was 1,011 ms. Halden 3 deferred 19 of those requests, while Halden 2 marked every initial delivery handled. Receipt time therefore measures how long the caller waited for a response. It cannot establish faster ticket resolution. The [comparison check](verification/evidence-check.txt) also matches all 14 Halden replays to the original version, commit and status.

In Halden 3, TK-122 encountered six unavailable ticket reads. TK-130 reached a failed replacement call after model classification. Neither has a completed delivery row in the retained timeline. Of the 38 [final rows](ledger/stages.csv), 19 lack a request ID, including 18 solved and one with a person. The [check](tests/test_phase21.py) leaves those rows unlinked. The 25 solved states do not establish the client target because the routine subset is unknown. Both runs replayed earlier tickets under their original versions after the change.

## Larkspur Pantry

| Run | Review calls | Tokens | Recorded USD | Sum of call times, ms | Validated to release, ms |
|---|---:|---:|---:|---:|---:|
| Pantry 4 | 3 | 2,120 | 0.000302365 | 8,142 | 33,964 |
| Pantry 5 | 3 | 2,155 | 0.000261910 | 6,838 | Unknown after recovery |
| Pantry 6 | 3 | 2,291 | 0.000248890 | 6,833 | 57,606 |

The nine recorded verification calls cost **USD 0.000813165** in total. The groups ran concurrently. Model call time can overlap. The records omit historical Groq prices, development costs, infrastructure and some service timings. There is no defensible all-in cost.

### What happened after release

| Run | Timed deliveries | Handled | Deferred | Replays | Failure events | Median ms | Mean ms | Review USD per delivery |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Pantry 4 | 168 | 168 | 0 | 0 | 3 | 2,319.5 | 2,526.76 | 0.000001800 |
| Pantry 5 | 209 | 1 | 208 | 9 | 4 | 1,975 | 2,920.44 | 0.000001253 |
| Pantry 6 | 44 | 1 | 43 | 0 | 46 | 3,601.5 | 5,779.82 | 0.000005657 |

Each row includes one weekly packing report. The kitchen service returned success at sequences 1606, 2241 and 4649. The export omits the report contents. The last column divides each run's recorded review spend by its timed deliveries, excluding repeats and failures. This allocation gives neither the marginal cost of a ticket nor the cost of resolving one.

**Pantry 4.** Review withheld missing-item refunds because a condition lacked support. The worker recorded 167 successful ticket reads and one successful packing report. No application call shows a helpdesk reply or status update. The 168 handled receipts therefore give no count of resolved tickets. Two further requests timed out while connecting (LR-79 and LR-100). LR-111 failed when the run closed. After the rejected change at sequence 1965, 28 more delivery receipts still carried version 1.0.0.

**Pantry 5.** Review enabled all seven proposed actions after the build recovered. The worker recorded 208 successful replies and 208 successful status calls, but the export omits the status values. The 208 ticket receipts were deferred. All nine replays matched their original version, revision and receipt status. Four failures have no request ID. The 209 saved cases are a separate state count.

**Pantry 6.** Review withheld skip because of a conflicting rule. The worker recorded 43 successful replies and 43 successful status calls. All 43 ticket receipts were deferred. Among 46 failure events, 31 reported unavailable, seven reported MCP errors, seven reported broken resources and one reported a connection error. None included a request ID. The snapshot separately counts 44 saved cases and 46 failed ticket records.

LM-7 timed out on the first read and succeeded on the second. Its delivery was deferred after 22,161 ms. LM-9 timed out twice, reached the order service, then logged a cancelled reply at sequence 4697. No delivery receipt appears between 17:50:39 and 18:15:53 UTC. Other events continued during that interval. These observations cannot locate the cause of the failures.

**Offline follow-up.** The incomplete-order problem motivated [record matching](src/forgeflow/larkspur/records.py) and [price checks](src/forgeflow/larkspur/prices.py). The synthetic [support replay](tests/replay_support.py) exercised 80 skips, 60 pauses, 30 settled refunds and 39 holds, followed by 209 repeats with no extra writes. Live outcomes remain unverified.

## Changes and evidence

The two recorded Halden changes took 1,573 ms and 1,354 ms from validation to activation. Their mean was 1,463.5 ms. No separate model charge was reported for either change. Pantry 4 rejected a change after 10,213 ms. No accepted Pantry change appears, so an average per accepted Pantry change is undefined.

[Stage totals](ledger/totals.csv) and [individual events](ledger/stages.csv) document the denominators and available prices. [Requests](deliveries/requests.csv) gives per-delivery elapsed time where available. The [run register](ledger/runs.csv) separates timed deliveries from replays and failures. Replays without a duration are excluded from latency averages. The [verification output](verification/phase17-checks.txt) records the offline tests. The [Phase 18 GitHub rehearsal](verification/phase18.md) used two synthetic products outside Sim Hours. All figures above exclude it.
