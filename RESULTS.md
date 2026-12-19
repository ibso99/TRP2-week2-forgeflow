# Results and cost accounting

## Halden Trail

The [routing change](verification/halden-routing.diff) allowed an unambiguous unused-item refund request to bypass model classification. The goal was to avoid an external call when local checks already resolved the intent. Across the two observed runs, recorded model calls fell from 40 to 10 and tokens fell from 17,022 to 5,768, a 66.1% reduction. Other code changes, failed requests and network conditions also differed. These runs cannot isolate the effect on latency or accuracy.

| Run | Timed deliveries | Median ms | Mean ms | Replays | Final states recorded |
|---|---:|---:|---:|---:|---|
| Halden 2 | 40 | 3,507 | 5,121 | 7 | 39 with a person, 1 waiting for customer |
| Halden 3 | 38 | 2,441.5 | 2,721 | 7 | 25 solved, 7 with a person, 6 waiting for customer |

Among the 38 ticket IDs with a timed delivery in both runs, 32 returned a receipt sooner in Halden 3. The median of the 38 paired reductions was 1,011 ms. Halden 3 deferred 19 of those requests, while Halden 2 marked every initial delivery handled. Receipt time therefore measures how long the caller waited for a response. It cannot establish faster ticket resolution. The [comparison check](verification/evidence-check.txt) also matches all 14 Halden replays to the original version, commit and status.

In Halden 3, TK-122 encountered six unavailable ticket reads. TK-130 reached a failed replacement call after model classification. Neither has a completed delivery row in the retained timeline. The 25 solved states do not establish the client target because the routine subset is unknown. Both runs replayed earlier tickets under their original versions after the change.

## Larkspur Pantry

| Run | Review calls | Tokens | Recorded USD | Sum of call times, ms | Validated to release, ms |
|---|---:|---:|---:|---:|---:|
| Pantry 4 | 3 | 2,120 | 0.000302365 | 8,142 | 33,964 |
| Pantry 5 | 3 | 2,155 | 0.000261910 | 6,838 | Unknown after recovery |
| Pantry 6 | 3 | 2,291 | 0.000248890 | 6,833 | 57,606 |

The nine recorded verification calls cost **USD 0.000813165** in total. The groups ran concurrently. Model call time can overlap. The records omit historical Groq prices, development costs, infrastructure and some service timings. There is no defensible all-in cost.

Pantry 6 enabled six actions and withheld skip because the reviewer flagged a conflicting rule. All 43 visible ticket deliveries were deferred. The weekly packing report was handled, and the report service returned success at sequence 4649. Across those 44 timed delivery records, the median was 3,601.5 ms and the mean was 5,780 ms. Dividing recorded review spend by 44 gives USD 0.000005657 per observed delivery. This allocates build cost across visible receipts. It does not measure marginal ticket cost or cost per resolution.

A further 46 failure events lacked request IDs. Of these, 31 were unavailable, seven were MCP errors, seven were broken-resource errors and one was a connection error. These codes cannot identify which system failed. The snapshot independently counts 44 saved cases and 46 failed ticket records. Neither counter is a count of solved cases.

The service events show how delays affected the Pantry queue. LM-7 timed out on the first read and succeeded on the second. Its delivery was still deferred after 22,161 ms. LM-9 timed out twice, reached the order service, then logged a cancelled reply at sequence 4697. The last visible delivery before the failure cluster was at 17:50:39 UTC. The next visible delivery was LR-102 at 18:15:53 UTC. This gap in recorded deliveries does not identify the cause or duration of a service outage.

Pantry 4 and 5 have only two timed examples each in this reconstruction, including one report per run. Their full delivery averages cannot be recovered. Pantry 5 recorded 209 cases and four failed ticket records. The incomplete-order problem motivated [record matching](src/forgeflow/larkspur/records.py) and [price checks](src/forgeflow/larkspur/prices.py). The synthetic [support replay](tests/replay_support.py) exercised 80 skips, 60 pauses, 30 settled refunds and 39 holds, followed by 209 repeats with no extra writes. This does not establish live success.

## Changes and evidence

The two recorded Halden changes took 1,573 ms and 1,354 ms from validation to activation. Their mean was 1,463.5 ms. No separate model charge was reported for either change. Pantry 4 rejected a change after 10,213 ms. No accepted Pantry change appears, so an average per accepted Pantry change is undefined.

[Stage totals](ledger/totals.csv) and [individual events](ledger/stages.csv) document the denominators and available prices. [Requests](deliveries/requests.csv) gives per-delivery elapsed time where available. The [run register](ledger/runs.csv) separates timed deliveries from replays and failures. Replays without a duration are excluded from latency averages. The [verification output](verification/phase17-checks.txt) records the offline tests.
