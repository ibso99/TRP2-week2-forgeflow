# Submission evidence

**Ibsa Nuru · TRP2 Week 2 · ForgeFlow**

The strongest live evidence is Halden's version switch and the Pantry release trail. Pantry resolution and availability remain unproven. This repository combines a Phase 19 snapshot with earlier run evidence. A passing local test describes what the checked code did in that test.

| Claim | Where to verify | Scope and remaining gap |
|---|---|---|
| The harness accepts orders, reads policies and records staff answers. | [Intake](src/forgeflow/sim/factory.py), [interviews](conversations/interviews.csv), [defaults](conversations/README.md), [topic decisions](conversations/decisions.csv) | Halden 3 and Pantry 4–6 have recorded answers. Pantry 1 has 44 unconfirmed questions. Some replies did not answer the question. A draft cannot authorize a payment. |
| Pantry creates versioned local Git products. | [Generator](src/forgeflow/larkspur/generate.py), [release register](RELEASES.md), [build tests](tests/test_phase10.py) | The historical local product objects are absent from this public snapshot. Halden used prewritten versions. |
| The Phase 18 operator transcript reports a bot-owned issue and commit for each of two synthetic products. | [Terminal excerpt and private references](verification/phase18.md), [rehearsal](scripts/forgeflow_phase18.py), [archive client](src/forgeflow/sim/product_repo.py), [mock tests](tests/test_phase17.py) | The helper checked attribution, source bytes and replay consistency. Independent inspection requires private access. The seven exported runs predate this test. |
| The current harness can trace a synthetic Pantry order from the checked source through an issue to the release commit. | [Walkthrough](verification/phase19.md), [recorded example](verification/phase19-synthetic.json), [rehearsal](tests/rehearse_archive.py), [negative tests](tests/test_phase19.py) | The exercise uses local Git, mock GitHub, a stub reviewer and loopback MCP. Its records are separate from both Phase 18 and Sim Hours. |
| The worker checks candidates and payment conditions before release or payment. | [Gate](src/forgeflow/sim/release_gate.py), [Halden controls](src/forgeflow/sim/verification.py), [Pantry examiner](src/forgeflow/larkspur/examiner.py), [mutation report](verification/phase17-mutations.json) | The offline suite caught 49 deliberately planted faults. Repeated release checks were expanded after the historical runs. Complete live coverage of every discovered rule and process isolation of the verifier are unproven. |
| Halden served two versions and returned the original version and receipt status on replay. | [Releases](ledger/releases.csv), [requests](deliveries/requests.csv), [replay comparison](verification/evidence-check.txt), [local rehearsal](tests/rehearse.py) | Compare TK-101 and again-TK-101 within each Halden run. The replay retained 1.0.0 after 1.1.0 went live. Pantry has no demonstrated live switch. Uninterrupted traffic is unproven. |
| The seven exported runs account for 499 timed deliveries, 23 replays and 53 failure events. | [Coverage](ledger/coverage.csv), [requests](deliveries/requests.csv), [checks](verification/evidence-check.txt), [outcomes](RESULTS.md) | All 23 replays retained the original version, commit and receipt status. Fifty failures lack a request ID. No Pantry run records final ticket states. |
| Review usage is priced where observed. Routing changed between the Halden runs. | [Results](RESULTS.md), [events](ledger/stages.csv), [routing change](verification/halden-routing.diff), [totals](ledger/totals.csv) | Nine priced review calls are present. Historical cost and timing coverage is partial. The Phase 17 meter cannot restore missing observations. |
| The offline tests and stress replays passed. | [Selected test output](verification/phase17-checks.txt), [support replay](tests/replay_support.py), [compact replay](tests/replay_compact.py) | Phase 17 recorded 403 tests plus separate rehearsals. See [Phase 19 checks](verification/phase19-checks.txt) for the new run. Synthetic cases exercise retries and holds. They cannot establish the official score. |

## Evidence limits

The [source note](ledger/README.md) describes the seven-run export taken on 19 December at 18:19:04 UTC. All 3,084 exported events are accounted for. The collector selected specific runs, event types and fields. The export cannot establish whether other attempts exist or which runs were submitted. Some historical stages lack prices and durations. Pantry 5 needed manual recovery. Pantry 6 activated on a matching delivery after the release announcement was cancelled. Deferred work and service failures prevent a claim of reliable end-to-end automation.

### Discovery and verification

- The [interviews](conversations/interviews.csv) include 23 Halden 3 exchanges and no Halden 2 exchange. Halden started from a [published mold](src/forgeflow/halden/mold.json). Of 132 Pantry [decision rows](conversations/decisions.csv), 25 are reported and 107 unknown. A reported answer can be incomplete. The recorded reasons and [defaults](conversations/README.md) do not connect every rule to an implementation and a check.
- The historical [stages](ledger/stages.csv) contain five `verification` rows at sequences 618, 971, 1536, 2107 and 4467. There are no `gate_passed` or `product_archive` rows. The current gate cannot establish retrospective coverage. The model lacks tools to edit checks, but the generator and verifier share a Python runtime. [Design](DESIGN.md) explains this boundary.

### Traffic and cost

- The [queue](src/forgeflow/larkspur/queue.py) does not pin a version at intake. A deferred acknowledgment and later execution can straddle a change. [Dispatch and publication](src/forgeflow/sim/factory.py) can delay traffic during builds. The [release register](RELEASES.md) shows no live Pantry switch with which to assess this risk.
- In [requests](deliveries/requests.csv), all 23 replays lack elapsed time and all 53 failures lack elapsed time and version. The 224 queue entries in [stage totals](ledger/totals.csv) are separate from deliveries. Halden 3 has no retained delivery for TK-122 or TK-130. [Results](RESULTS.md) details the service errors and Pantry recovery.
- [Run totals](ledger/runs.csv) price only the nine Pantry reviews. Halden prices, full costs per accepted change and delivery, and Pantry 5 validation-to-release time remain unknown. The [paired comparison](verification/evidence-check.txt) measures receipt latency. It cannot isolate the benefit of the routing change.

The repository contains the public evidence for this revision. The earlier Phase 18 attachment describes its own snapshot. No private database or credentials are needed for the public checks.

## Note to the client

Keep a person responsible for unresolved cases and any payment lacking verified price, ownership or approval. Before unattended use, confirm the source of meal prices and subscription links, resolve the cutoff and skip conflict, and reconcile every refund against settlement records. Then repeat a full shift through an outage and a policy change. Compare the final helpdesk states, missed deadlines, duplicate effects and packing totals with the client's records. Only then assess routine closure and policy compliance.
