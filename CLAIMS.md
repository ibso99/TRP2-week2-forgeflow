# Submission evidence

**Ibsa Nuru · TRP2 Week 2 · ForgeFlow**

The strongest live evidence is Halden's version switch and the Pantry release trail. Pantry resolution and availability remain unproven. This repository combines a Phase 18 snapshot with earlier run evidence. A passing local test describes what the checked code did in that test.

| Claim | Where to verify | Scope and remaining gap |
|---|---|---|
| The harness accepts orders, reads policies and records staff answers. | [Intake](src/forgeflow/sim/factory.py), [interviews](conversations/interviews.csv), [defaults](conversations/README.md), [topic decisions](conversations/decisions.csv) | Halden 3 and Pantry 4–6 have recorded answers. Pantry 1 has 44 unconfirmed questions. Some replies did not answer the question. A draft cannot authorize a payment. |
| Pantry creates versioned local Git products. | [Generator](src/forgeflow/larkspur/generate.py), [release register](RELEASES.md), [build tests](tests/test_phase10.py) | The historical local product objects are absent from this public snapshot. Halden used prewritten versions. |
| The Phase 18 operator transcript reports a bot-owned issue and commit for each of two synthetic products. | [Terminal excerpt and private references](verification/phase18.md), [rehearsal](scripts/forgeflow_phase18.py), [archive client](src/forgeflow/sim/product_repo.py), [mock tests](tests/test_phase17.py) | The helper checked attribution, source bytes and replay consistency. Independent inspection requires private access. The seven exported runs predate this test. |
| The worker checks candidates and payment conditions before release or payment. | [Gate](src/forgeflow/sim/release_gate.py), [Halden controls](src/forgeflow/sim/verification.py), [Pantry examiner](src/forgeflow/larkspur/examiner.py), [mutation report](verification/phase17-mutations.json) | The offline suite caught 49 deliberately planted faults. Repeated release checks were expanded after the historical runs. Complete live coverage of every discovered rule and process isolation of the verifier are unproven. |
| Halden served two versions and returned the original version and receipt status on replay. | [Releases](ledger/releases.csv), [requests](deliveries/requests.csv), [replay comparison](verification/evidence-check.txt), [local rehearsal](tests/rehearse.py) | Compare TK-101 and again-TK-101 within each Halden run. The replay retained 1.0.0 after 1.1.0 went live. Pantry has no demonstrated live switch. Uninterrupted traffic is unproven. |
| The seven exported runs account for 499 timed deliveries, 23 replays and 53 failure events. | [Coverage](ledger/coverage.csv), [requests](deliveries/requests.csv), [checks](verification/evidence-check.txt), [outcomes](RESULTS.md) | All 23 replays retained the original version, commit and receipt status. Fifty failures lack a request ID. No Pantry run records final ticket states. |
| Review usage is priced where observed. Routing changed between the Halden runs. | [Results](RESULTS.md), [events](ledger/stages.csv), [routing change](verification/halden-routing.diff), [totals](ledger/totals.csv) | Nine priced review calls are present. Historical cost and timing coverage is partial. The Phase 17 meter cannot restore missing observations. |
| The offline tests and stress replays passed. | [Selected test output](verification/phase17-checks.txt), [support replay](tests/replay_support.py), [compact replay](tests/replay_compact.py) | 403 tests plus separate rehearsals. Synthetic cases exercise retries and holds. They cannot establish the official score. |

## Evidence limits

The [source note](ledger/README.md) describes the seven-run export taken on 19 December at 18:19:04 UTC. All 3,084 exported events are accounted for. The collector selected specific runs, event types and fields. The export cannot establish whether other attempts exist or which runs were submitted. Some historical stages lack prices and durations. Pantry 5 needed manual recovery. Pantry 6 activated on a matching delivery after the release announcement was cancelled. Deferred work and service failures prevent a claim of reliable end-to-end automation.

The optional attachment **ForgeFlow-Phase18-Evidence.zip** mirrors these reports, evidence tables and verification material. Its FINAL-COMMIT.txt identifies the public snapshot. No private runtime, raw prompts from customers, access keys or database are required to read this submission.

## Note to the client

Keep a person responsible for unresolved cases and any payment lacking verified price, ownership or approval. Before unattended use, confirm the source of meal prices and subscription links, resolve the cutoff and skip conflict, and reconcile every refund against settlement records. Then repeat a full shift through an outage and a policy change. Compare the final helpdesk states, missed deadlines, duplicate effects and packing totals with the client's records. Only then assess routine closure and policy compliance.
