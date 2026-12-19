# Submission evidence

**Ibsa Nuru · TRP2 Week 2 · ForgeFlow**

The strongest live evidence is Halden's version switch and the Pantry release trail. Pantry resolution and availability remain unproven. This repository combines a Phase 17 code snapshot with earlier run evidence. A passing local test describes what the checked code did in that test.

| Claim | Where to verify | Scope and remaining gap |
|---|---|---|
| The harness accepts orders, reads policies and records staff answers. | [Intake](src/forgeflow/sim/factory.py), [interviews](conversations/interviews.csv), [defaults](conversations/README.md), [topic decisions](conversations/decisions.csv) | Halden 3 and Pantry 4–6 have interview records. Some replies did not answer the question. A draft cannot authorize a payment. |
| Pantry creates versioned local Git products. | [Generator](src/forgeflow/larkspur/generate.py), [release register](RELEASES.md), [build tests](tests/test_phase10.py) | The historical local product objects are absent from this public snapshot. Halden used prewritten versions. |
| Phase 17 supports a separate GitHub identity for product issues and commits. | [Archive integration](src/forgeflow/sim/product_repo.py), [mock tests](tests/test_phase17.py) | Only mock HTTP tests ran. No bot-owned remote repositories, issues or commits are claimed for the recorded runs. A configured login check alone cannot establish account ownership. |
| The worker checks candidates and payment conditions before release or payment. | [Gate](src/forgeflow/sim/release_gate.py), [Halden controls](src/forgeflow/sim/verification.py), [Pantry examiner](src/forgeflow/larkspur/examiner.py), [mutation report](verification/phase17-mutations.json) | The offline suite caught 49 deliberately planted faults. Repeated release checks were expanded after the historical runs. Complete live coverage of every discovered rule and process isolation of the verifier are unproven. |
| Halden served two versions and returned the original version and receipt status on replay. | [Releases](ledger/releases.csv), [requests](deliveries/requests.csv), [replay comparison](verification/evidence-check.txt), [local rehearsal](tests/rehearse.py) | Compare TK-101 and again-TK-101 within each Halden run. The replay retained 1.0.0 after 1.1.0 went live. Pantry has no demonstrated live switch. Uninterrupted traffic is unproven. |
| Review usage is priced where observed. Routing changed between the Halden runs. | [Results](RESULTS.md), [events](ledger/stages.csv), [routing change](verification/halden-routing.diff), [totals](ledger/totals.csv) | Nine priced review calls are present. Historical cost and timing coverage is partial. The Phase 17 meter cannot restore missing observations. |
| The offline tests and stress replays passed. | [Selected test output](verification/phase17-checks.txt), [support replay](tests/replay_support.py), [compact replay](tests/replay_compact.py) | 403 tests plus separate rehearsals. Synthetic cases exercise retries and holds. They cannot establish the official score. |

## Evidence limits

The [source note](ledger/README.md) explains the truncated transfer and selected transcription. The seven run labels are those available to the collector. There is no complete account of every attempt or confirmation of the final selection. In particular, Pantry 4 and 5 lack most request rows. Some historical failures and queue receipts have no request ID. Missing stages, prices and durations are left unreported. The release on Pantry 6 was inferred from a matching delivery after cancellation of the announcement. Pantry 5 needed manual recovery. The service failures and deferred work prevent a claim of reliable end-to-end automation.

The optional attachment **ForgeFlow-Phase17-Evidence.zip** mirrors these reports, evidence tables and verification material. Its FINAL-COMMIT.txt identifies the public snapshot. No private runtime, raw prompts from customers, access keys or database are required to read this submission.

## Note to the client

Keep a person responsible for unresolved cases and any payment lacking verified price, ownership or approval. Before unattended use, confirm the source of meal prices and subscription links, resolve the cutoff and skip conflict, and reconcile every refund against settlement records. Then repeat a full shift through an outage and a policy change. Compare the final helpdesk states, missed deadlines, duplicate effects and packing totals with the client's records. Only then assess routine closure and policy compliance.
