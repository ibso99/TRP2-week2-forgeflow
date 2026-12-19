# Phase 18 GitHub archive rehearsal

The operator ran [the rehearsal script](../scripts/forgeflow_phase18.py) on a Mac with Python 3.14.0 against the [public harness baseline](https://github.com/ibso99/TRP2-week2-forgeflow/commit/1066e43e98b87b0f47ac8de3e03e36a18d61da89). It called [ProductBot.archive](../src/forgeflow/sim/product_repo.py) twice per product with the same synthetic order and version 1.0.0. Both calls had to return identical receipts. The script then checked repository privacy and ownership, issue and commit authorship, run references and the archived file bytes through GitHub.

## Operator's terminal output

Selected lines from the run with `--apply` follow. The private receipt stays on the operator's Mac.

```text
Offline checks passed for Halden and Pantry. No Sim Hours traffic.
GitHub rehearsal for forgeflow-ibsa-bot
Verified forgeflow-ibsa-bot/forgeflow-halden-trail issue 1 commit 453df5e3f87ab5e6b893fc2a2c1615ca92a7b118
Verified forgeflow-ibsa-bot/forgeflow-larkspur-pantry issue 1 commit bfe17dae25202aebd4731b33966130d67c2a1d56
Receipt saved to .runtime/phase18/github-rehearsal.json
```

| Private product | Issue | Archived module |
|---|---|---|
| Halden Trail | [#1](https://github.com/forgeflow-ibsa-bot/forgeflow-halden-trail/issues/1) | [453df5e](https://github.com/forgeflow-ibsa-bot/forgeflow-halden-trail/commit/453df5e3f87ab5e6b893fc2a2c1615ca92a7b118) |
| Larkspur Pantry | [#1](https://github.com/forgeflow-ibsa-bot/forgeflow-larkspur-pantry/issues/1) | [bfe17da](https://github.com/forgeflow-ibsa-bot/forgeflow-larkspur-pantry/commit/bfe17dae25202aebd4731b33966130d67c2a1d56) |

These links require repository access. The client can create or reuse repositories and issues. The transcript does not distinguish those paths. The rehearsal tested the archive client directly, outside the Relay order lifecycle. It establishes no GitHub activity during the seven exported runs and contributes nothing to their release, traffic or cost totals.

## Offline review

Run `.venv/bin/python scripts/verify_phase18.py` in the installed harness checkout. It checks the published references and regenerates the examples. The following SHA-256 values come from offline regeneration.

| Module | SHA-256 |
|---|---|
| Halden | `70013fc48bf6f7107dfebaf5e5e459a64972b8c0c6b9f7132ce7994897176f10` |
| Pantry | `422c48cceecb96db1bfb86c42f9db98233b3dd065c57498cbc65bf1f95686132` |

On the original Mac, append `--receipt .runtime/phase18/github-rehearsal.json` to compare the private record with these references and the regenerated sources. Neither check contacts GitHub or authenticates the transcript. The original rehearsal script is preserved as run and requires the baseline Git tree.
