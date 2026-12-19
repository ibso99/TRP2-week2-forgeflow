# Phase 13 | Larkspur Pantry discovery and release

Phase 13 adds an opt-in Relay listener. The normal installation runs offline.
A listener does not create a run. A graded attempt starts from the Endpoints page.

## What to check before connecting

1. Install from Phase 12 with the idle practice listener stopped. The installer runs
   the regression tests and a full Pantry rehearsal on local MCP servers. All
   discovery, customer and model data in those tests are fictional.
2. Run the optional model check below. It sends a fictional interview to OpenRouter,
   never reads the Relay key and cannot start a Sim Hours run. There may be up to
   four billable model calls with a local allocation of USD 0.05 per invocation.
   Only enter the OpenRouter key at the hidden terminal prompt.

```bash
.venv/bin/python tests/check_pantry_model.py --openrouter
```

The expected actions are missing, report, skip and spoiled. If any are absent,
inspect the printed review results before a graded attempt. The same script
without the flag uses an offline stub. The comprehensive regression and fault
suite is available with `bash scripts/check_phase13.sh`.

## How it works

- The dedicated listener validates the Relay run, canonical Sim Hours world URL
  and distinct Factory and app credentials. Practice mode rejects Pantry orders.
- The Factory checks the service catalog, reads policy pages and interviews the
  four contacts. Each contact gets questions in order. At most four discovery calls
  are in progress and at most 60 questions are reserved per order. Discovery has
  62 seconds inside the existing 100-second local preparation budget.
- The compiler checks the evidence digest. It extracts complete supported rules,
  records their source IDs, and separates disputed rules from unknown topics.
  Missing monetary values stay unknown. The public ops, accounts and office-orders
  channels are the routing defaults. Larkspur Pantry is the fallback sign-off.
- OpenRouter prioritizes follow-up questions and checks action groups for
  contradictions or additional conditions. Each group has a ten-second review
  budget. The model sees selected sanitized interview snippets, without the world
  credentials or customer tickets. It cannot add actions, authorize money, supply
  amounts or invoke world tools. Failed review holds that group.
- An order with no supported action fails before publication. An order with only
  some supported actions can publish a limited desk. The console lists its enabled
  actions. Unsupported customer requests go to review. Unsupported report formats
  produce an operations alert instead of a fabricated packing report.
- The generated product and its evidence references are verified in local Git.
  The Factory reports the generated commit to Sim Hours and switches the active
  version after confirmation. The app uses that version's stored rules and
  permissions. Changed requests must parse in full. A failed change retains
  the prior version. No GitHub repository is created by this package.

## What still needs evidence

The preview specifies operations and arguments. Populated records, exact policy
wording, rejection payloads and callback fields only become available during a run.
The local model stub cannot demonstrate how the paid model will behave. The earlier
100/100 practice check covered Factory communication only.

The interview plan covers 44 topics. Only a subset changes executable behavior.
The reader recognizes a limited set of English sentences. Unsupported language,
missing teams, an incomplete page list or a model failure can block a build.
Each automatic household change needs specific permission and a verified cutoff.
Compensation requires matching order and item evidence, a recognized proof rule,
the complaint window, price-based remedy and approval rule. Item-specific credits
also require consent. Custom compensation formulas, office authority, automatic
ticket merging, multi-action requests, and report formats beyond weekly confirmed
change totals still require review. An incomplete desk can score poorly.

## Listener for a later authorized attempt

Run from the checkout only after testing. Do not start an assignment in practice mode.

```bash
caffeinate -i .venv/bin/forgeflow-relay larkspur --openrouter
```

The Relay key is requested first, then the OpenRouter key if absent from the
environment. The default local allocation is USD 0.05 per run. Do not paste
either key in chat. Wait for the larkspur listening message before selecting
an assignment. Use My agents → Endpoints. The preview describes a shift of
about 40 real minutes. Allow additional time for discovery and submission.

Keep the session running throughout the shift. Do not switch branches while an
order is open. Private interview drafts are stored under .runtime/relay/discovery.
For a closed or failed run, use `forgeflow-relay export --run-id RUN_ID` from
the virtual environment. Inspect the summary before sharing it.

To return to the previous code, stop the idle listener and use
`git switch friday/phase12` with a clean checkout. Preserve .runtime.
