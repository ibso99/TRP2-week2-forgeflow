# ForgeFlow

A Python Factory v1 harness for the 10 Academy TRP2 Week 2 simulation. One Relay worker accepts build orders and serves two products in separate modes. Halden Trail handles returns. Larkspur Pantry handles meal complaints, changes to subscription boxes and a weekly packing report.

## Review the harness

[Follow a staff answer through the harness](verification/release-review.md) for two approval boundaries, the invoice default, the 13:11 Pantry receipt and a replay across a policy change. [DESIGN.md](DESIGN.md) describes the worker. [CLAIMS.md](CLAIMS.md) separates observed behavior and remaining gaps.

- **Discovery.** Read the [interviews and defaults](conversations/README.md), [Halden mold](src/forgeflow/halden/mold.json) and [rule-to-test map](verification/requirements.md).
- **Build and release.** Compare the [release register](RELEASES.md) with the [historical ledger](ledger/README.md). The [GitHub rehearsal](verification/phase18.md) and [synthetic order walkthrough](verification/phase19.md) are separate exercises.
- **Checks and traffic.** Inspect the [payment checker](verification/phase20.md), [invoice handling](verification/phase21.md), [schedule probes](src/forgeflow/sim/schedule_checks.py) and [restart tests](tests/test_release_binding.py).
- **Results.** [RESULTS.md](RESULTS.md) reports costs, timings and failures from seven exported runs. The later fixes have offline tests. Historical outcomes remain unchanged.

## Run offline

Use Git, Bash and Python 3.12 on macOS or Linux. Run from a fresh checkout.

```bash
git clone https://github.com/ibso99/TRP2-week2-forgeflow.git
cd TRP2-week2-forgeflow
python3.12 -m venv .venv
.venv/bin/python -m pip install -c constraints.txt -e .
bash scripts/check_phase161.sh
.venv/bin/python tests/rehearse.py
.venv/bin/python scripts/mutation_check.py
.venv/bin/python scripts/verify_evidence.py
.venv/bin/python scripts/verify_phase18.py
.venv/bin/python -m unittest discover -s tests -p 'test_phase19.py' -v
.venv/bin/python tests/rehearse_archive.py
.venv/bin/python scripts/verify_requirements.py
.venv/bin/python -m unittest discover -s tests -p 'test_phase20.py' -v
.venv/bin/python -m unittest discover -s tests -p 'test_phase21.py' -v
.venv/bin/python scripts/verify_submission.py
.venv/bin/python scripts/trace_releases.py
.venv/bin/python -m unittest discover -s tests -p 'test_release_binding.py' -v
```

Installation downloads dependencies. The checks use local fixtures, mock providers and loopback servers. The mutation check deliberately changes temporary copies and can take several minutes. For a shorter Pantry demonstration, run these commands in the installed checkout.

```bash
state=$(mktemp -d)
.venv/bin/python -m forgeflow.larkspur.build_demo --state "$state"
.venv/bin/python -m forgeflow.larkspur.examiner --state "$state"
```

## Start a listener

Use only the command for the intended endpoint and an authorized session. The following commands use real network services. A model connection can incur charges. The listener asks privately for credentials when needed. Keep one listener per state directory. Stop with Ctrl+C.

| Command | Purpose |
|---|---|
| `.venv/bin/forgeflow-relay check` | Verify the Relay contract without product actions |
| `.venv/bin/forgeflow-relay practice` | Respond to practice messages |
| `.venv/bin/forgeflow-relay halden --groq` | Handle returns with optional intent classification via Groq |
| `.venv/bin/forgeflow-relay larkspur --openrouter --budget-usd 0.05` | Build and serve the Pantry desk with bounded policy review |

The Relay key can come from `SIMHOURS_RELAY_KEY`. Use `GROQ_API_KEY` or `OPENROUTER_API_KEY` for the selected provider. Run from a clean Git checkout so the worker can identify its revision. Select the matching endpoint and exercise in Sim Hours separately. Keep the runtime directory private. Never commit its database, credentials, generated client data or raw exports.

## Registered components and credit

| Component | Role |
|---|---|
| ForgeFlow, implemented in Python | The only runtime coding harness. Product adapters and fixed templates generate or select policy code. There is no external coding-agent process. |
| Groq, `openai/gpt-oss-120b` | Optional Halden intent extraction. Plain `halden` can use local rules. |
| OpenRouter, `openai/gpt-oss-120b` by default | Pantry reviews proposed permissions. Optional Halden intent route. The configured slots are intent, discovery, build and verify. Registration alone does not show a call occurred. |

The optional Phase 17 GitHub integration requires a separate dedicated account with permission to create private repositories, issues and contents. Configure both `FORGEFLOW_BOT_LOGIN` and `FORGEFLOW_BOT_TOKEN` privately for that account. With both absent, remote product archiving is off. The public repository here contains the harness. The historical runs have no demonstrated bot-owned GitHub issue trail.

The [Phase 18 rehearsal](verification/phase18.md) records a separate GitHub test under `forgeflow-ibsa-bot`. The offline verifier checks both private repository references against the terminal excerpt and regenerates the synthetic sources. Only the original operator needs the optional `--receipt .runtime/phase18/github-rehearsal.json` argument. The preserved rehearsal script targets the earlier baseline. No token or repeat GitHub write is needed for offline review.

Project work by Ibsa Nuru with OpenAI ChatGPT/Codex assistance in implementation, testing, debugging and documentation. The Relay client, journal, adapters, policy logic, templates, routing, tests and evidence scripts are project code. The assignment contract, worked examples, simulation, fictional interviews and client requirements come from 10 Academy. The project reuses Python, Git, SQLite and the libraries listed in [pyproject.toml](pyproject.toml), including the MCP SDK, HTTPX, Pydantic and cryptography. The earlier HTTP entry point remains in the tree for compatibility. The recorded work uses Relay.
