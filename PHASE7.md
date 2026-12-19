# Phase 7 · Friday foundations

Start from the Phase 6 checkout at f09d9ed. Keep its existing editable installation.
This update adds no Python dependencies. It changes the outbound Relay path only.
The installed package version remains 0.4.0. Use the Git commit to identify the build.

## Verify locally

Run the following in your ForgeFlow repository.

```bash
git status --short --branch
git log -2 --oneline --decorate
bash scripts/check_phase7.sh
```

The checks use temporary databases, synthetic messages, HTTP mocks and local servers.
The deliberate fault report lists failures from broken copies. Each mutation should
show detected as true. The final rehearsal uses Halden tickets. None of this runs a
graded assignment, sends prompts to OpenRouter or requires a credential.

## OpenRouter

Keep your personal key on your machine. Use a private terminal. Never paste a key
into chat, a command argument, a repository or screenshots. The hidden prompt
accepts the key each time unless OPENROUTER_API_KEY is already supplied.

```bash
.venv/bin/forgeflow-relay openrouter-check
```

This reads the key's limit from https://openrouter.ai/api/v1/key and exits. It
does not invoke a model or start a Relay. The returned allowance is specific to
the key. A successful lookup alone cannot establish model access.

The following optional command adds one billable synthetic meal-box request.

```bash
.venv/bin/forgeflow-relay openrouter-check --probe
```

The expected classification is skip. A successful probe prints token count and
reported cost. A 401 means the key was rejected. For 402 check the key allocation.
For 429 wait before retrying. For 404 check whether the model and its required
structured output and pricing options are available. No automatic paid retry occurs.

### Model routing and spending

The default is openai/gpt-oss-120b, configurable with FORGEFLOW_MODEL. Overrides
FORGEFLOW_MODEL_INTENT, FORGEFLOW_MODEL_DISCOVERY, FORGEFLOW_MODEL_BUILD and
FORGEFLOW_MODEL_VERIFY select models by stage. Only intent is connected to an
existing application in this phase. The optional halden --openrouter flag selects
it in place of Groq. The older halden --groq path remains available. Neither command
is a Larkspur worker.

The default local allocation is USD 0.05 per run. Standalone probes share a separate
allocation per UTC date in the local journal. Set FORGEFLOW_BUDGET_USD or --budget-usd
to adjust it. Zero blocks model calls. Use a provider-side key cap as the final
spending control. The client reserves estimated cost before sending and reconciles
reported usage. The estimate includes the request size and an allowance for formatting.
It cannot guarantee the final bill. Unknown charges keep their reservation even
after restarting. Provider filters allow up to USD 1 per million input tokens,
USD 2 per million output tokens and no flat request fee. All are local choices.

Review model_usage in an exported timeline for stage, model, elapsed time,
reported cost, tokens and reservations. The log excludes prompts, replies and keys.
Treat the entire .runtime directory as private. The existing journal contains local
operational state. Do not commit it.

## What changed

- sim/products.py separates client validation, discovery, verification, ticket processing
  and callbacks from the Relay. Simulated smoke tests remain separate from live workflows.
- sim/publish.py sends a verified release using a fresh factory session. The initial
  idempotent announcement gets at most three attempts. Identity conflicts fail closed.
  A confirmed receipt survives a session cleanup error.
- If all initial replies are lost after sending, the candidate stays in memory.
  Only a matching Relay delivery for that exact run and product can activate it.
  Check for proof matching_delivery or receipt in the export. A restart discards
  unconfirmed credentials. No secrets are written to recover them.
- An unclear change acknowledgement retains the previous route and marks the
  change failed. There is no automatic replay of a potentially accepted change.
  Inspect the debrief for disagreement. A future changeover needs reconciliation.
- larkspur/contract.py supplies 23 provisional service signatures, local clock
  conversion and identity checks for tickets and weekly packing reports.
  Validate these against tools/list in the actual build. Offline fixtures exercise
  both subscription naming conventions. They do not establish the live schema.

## Before any Larkspur run

There is no live Larkspur worker yet. Do not start this assignment in check,
practice or halden mode. Discovery must still produce a versioned specification,
and the desk must implement the customer's policies, packing report, approvals
and change handling. Independent verification, generated product commits and
deployment under continuing traffic are still pending. The endpoint connection
and OpenRouter model must be tested separately. The training update removed
the sandbox evaluation.

To return to the preserved version with a clean working tree and an idle Relay,
run git switch main if main still points at phase6. Otherwise use
git switch --detach phase6. To return to Phase 7 run git switch friday/phase7.
Do not switch while a worker is running.
