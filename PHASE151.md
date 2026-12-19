# Phase 15.1 scheduling intent check

This patch targets Phase 15 at 0e913e8. It changes the scheduling classifier and its diagnostics. The seven-action policy review, approval rules and payment logic are unchanged. No new dependencies are required.

The old check printed the safety fallback "review" for several different causes. Its temporary journal has already closed, so the previous result cannot establish which cause occurred. The old USD total covered the three verification calls only.

The scheduling model now receives natural possessive punctuation and a clearer description of single shipments and temporary pauses. The response window is ten seconds with up to 768 output tokens. A disagreement, uncertain classification or error still leaves the request for review. The model cannot change the week, authorize refunds or supply new instructions. The Relay can continue processing a slow ticket after a deferred acknowledgment.

## After installing

In the ForgeFlow checkout run the following to test just the two scheduling messages. The key stays in your terminal. This optional paid check calls the key balance endpoint once, then attempts up to two paid classifications under one USD 0.05 local allocation. No Sim Hours connection is opened.

~~~bash
.venv/bin/python tests/check_phase15_model.py --openrouter --intents-only
~~~

Look for two confirmed classifications, both week checks passing, zero unconfirmed charges and a final pass. If either fails, keep the listener off and share just the two Intent lines and usage line. The probe runs the pause check even after a failed skip check. A failed or unconfirmed call may have been billed. Avoid repeated attempts until the reason is clear.

- model_review means the model explicitly chose review.
- model_disagreement means the model picked a different action.
- intent_timeout means the local ten-second window elapsed.
- model_incomplete means the response did not finish normally.
- model_invalid_output means the structured result did not validate.
- model_http_ followed by a number gives the HTTP status.
- model_budget_exhausted or input_blocked means the request was blocked locally.
- no_usage_record by itself does not prove a remote request occurred.

The default full test without --intents-only still covers the three policy calls and two scheduling calls. Use bash scripts/check_phase15.sh for the full offline regression suite. Do not start a graded run from the installer. Keep .runtime and credentials private.
