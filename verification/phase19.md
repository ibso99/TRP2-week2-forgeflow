# Phase 19 · Follow one Pantry order through release

This is a synthetic exercise. It uses the real harness, local Git, a scripted interviewer and reviewer, a loopback MCP server and a mock GitHub API. The [recorded example](phase19-synthetic.json) contains selected events from one execution. None of its rows enter the historical tables.

## Reproduce it

From an installed checkout with Git on the path, run the following commands. No keys, private repos or existing journal are needed.

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_phase19.py' -v
.venv/bin/python tests/rehearse_archive.py
```

[The rehearsal](../tests/rehearse_archive.py) creates two temporary Git repositories, compares the generated and archived modules, checks activation and projects the journal into temporary CSVs. It checks the saved example separately and compares its module hash with the fresh build. Git timestamps and commit IDs can differ. To inspect a fresh report, add `--save` with an unused path outside the checkout. That option writes the new example instead of comparing it with the saved one.

## Read the recorded example

Start with the release commit `64f2b4e`. Search for that prefix in the JSON. The archive receipt connects it to the checked source `d475c9f` and issue 1. Both IDs identify temporary local Git objects. The embedded issue body and commit message let a reviewer check the references after the temporary directories are gone.

| Sequence | What to check | Implementation |
|---|---|---|
| 2 | The harness accepts the new product order in run `phase19-synthetic-pantry`. The prepare stage names order `synthetic-box-desk`. | [Intake and build](../src/forgeflow/sim/factory.py) |
| 20–21 | The generator creates version 1.0.0. Verification and preparation record the local source. Only permission review uses the stub model. Python generates the source so that the reviewer cannot add an unsupported action. | [Review](../src/forgeflow/larkspur/review.py), [generation](../src/forgeflow/larkspur/generate.py) |
| 22–23 | The gate checks verified permissions and runs the applicable payment boundary and prior balance checks twice against the candidate policy. | [Gate](../src/forgeflow/sim/release_gate.py) |
| 24–25 | The archive client requests a private repo under `fixture-bot`, creates issue 1 and writes a versioned module. The issue names the run and source. The commit message names the run, source and issue. | [Archive client](../src/forgeflow/sim/product_repo.py), [mock transport](../tests/rehearse_archive.py) |
| 27–28 | The loopback service acknowledges `mark_build_complete` with the archive commit. The active local route retains the checked source revision. | [Publication](../src/forgeflow/sim/publish.py), [activation](../src/forgeflow/sim/factory.py) |

The [collector](../scripts/phase17_evidence.py) selects order, version, issue, bot and both revisions for new archive events. The [projector](../scripts/build_evidence.py) now preserves archive receipts and retains the gate's own revision. The [verifier](../scripts/verify_evidence.py) checks that the archive follows a matching gate and agrees with the successful archive stage and corresponding release when present. An archive can survive a failed publication. Its presence alone does not establish activation. The [negative tests](../tests/test_phase19.py) exercise broken links in this chain.

## What each source establishes

- The [historical ledger](../ledger/README.md) describes the seven exported Sim Hours runs. It contains no archive receipts. Earlier projection code omitted that event type, but the original selected snapshot also contains none to recover.
- [Phase 18](phase18.md) records the operator's separate GitHub rehearsal under `forgeflow-ibsa-bot` with synthetic products. It called the archive client directly.
- Phase 19 tests the order lifecycle with local services. The [check output](phase19-checks.txt) describes this checkout. Neither rehearsal establishes a bot-created issue for a historical release, continuous traffic or a Pantry policy switch in Sim Hours.
