# Phase 8 · Larkspur discovery

The aim is to turn an interview into an evidence-backed list of requirements.
This update stays outside the live Relay until the desk and its checks exist.
It adds no dependencies and changes no remote accounts.

## Local rehearsal

Run these from the existing repository after applying the update.

```bash
git log -2 --oneline --decorate
.venv/bin/python -m forgeflow.larkspur.demo
```

This uses four fictional contacts with invented answers. It does not read an
API key, connect to Sim Hours, call a model, or send a message to a real person.
On the first run the fixture asks 60 questions across four roles and reads a
single simulated policy page. It intentionally leaves many things unknown.
A repeat should show zero new questions. The demo keeps private copies under
.runtime/phase8-demo/discovery/ and prints the exact path.

- conversations.json holds questions, redacted responses, role names, reference
  IDs and the status of each attempt. Look for the first accounts question.
  The vague answer about large refunds should cause a more precise follow-up.
- mold.json is the draft specification. Each topic points to conversation IDs.
  The policy page is preserved separately. The SHA-256 values help compare
  versions of the draft and its supporting conversation.
- A reported statement records what someone said. It still needs interpretation
  and independent tests before it can become executable policy.
- A missing, uncertain or conflicting answer stays visible. The single explicit
  default is to hold unverified work for review. The release flag stays false.

Do not copy the demo answers into the real client policy. The demo is always
marked synthetic. Do not commit the local database or raw runtime folder.

## Optional model rehearsal

The offline demo is sufficient for this phase. To test the discovery route on
OpenRouter, the following command can send one paid request with short fictional
snippets. It uses the existing OpenRouter key prompt and budget handling. It
does not ask the model to invent rules or write code. Repeated calls reuse the
saved demo order unless you point --state to a new directory.

```bash
.venv/bin/python -m forgeflow.larkspur.demo --openrouter
```

The default model follows Phase 7. FORGEFLOW_MODEL_DISCOVERY overrides it.
The local OpenRouter allocation defaults to USD 0.05 per demo scope. As before,
this is an estimated spending control and the provider's actual charge can differ.
Do not share the key. Only the optional model mode contacts OpenRouter.

## Integration contract

The future Larkspur adapter will call discover(factory_services, order_id,
request_text, version) during its build stage. Supply the authenticated
factory service session from the existing harness. The run and role come from
that session. Never supply app credentials. No CLI command activates Larkspur.

1. Read view and resolve actual persona IDs from roles and names. Use the
   platform's suggested questions when safe. Skip unidentified contacts.
2. Rotate through care, kitchen, accounts and office. Start with one question
   per available team. Read policy_list and policy_read, then continue through
   44 core topics and at most two suggestions per person.
3. Reserve each question in SQLite before sending. Cancelled and timed-out
   questions count. An interrupted order can resume using its saved entries.
   Completed drafts, including partial ones, are reused for an identical order.
4. Prioritize gaps in financial approvals, allergens, packing and office rules.
   A configured OpenRouter client can rank up to four existing topics using
   snippets. Its output cannot add new tools, authorize payments or set rules.
5. Record a draft per run and order. If nobody provides a usable answer,
   discovery fails. A deadline after partial success yields a blocked draft
   with a recorded gap. The default 65-second discovery window is a local
   engineering choice, not a published platform deadline.

The normal run export includes counts and a digest. Use export_draft separately
for the private interview record. Review all conversation exports for sensitive
information before considering them for a repository. Redaction is heuristic.

## Known limitations

The policy pages are evidence for later interpretation. This phase does not
automatically reconcile them against the interviews. Different wording on the
same topic can lead to a review flag. A fluent but incomplete answer can still
be recorded as reported. The next stage must normalize the exact operational
rules, validate them against practice tools, and implement the customer and
packing-report workflows. No actual Larkspur policies have been obtained yet.

## Verification and recovery

Run bash scripts/check_phase8.sh to repeat local checks. The report includes
intentionally broken copies, so the mutation section contains expected failures.
A successful script ends with "Phase 8 verified locally".

With an idle worker and clean Git checkout, git switch friday/phase7 returns to
the previous branch. Use git switch friday/phase8 to resume this phase.
