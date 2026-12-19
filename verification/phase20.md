# Phase 20 · Discovery and payment verification

## Reproduce the review

Use the installed environment from the [README](../README.md) in a checkout of this revision. These checks use no credentials. They leave the historical ledger alone.

```bash
.venv/bin/python scripts/verify_requirements.py
.venv/bin/python -m unittest discover -s tests -p 'test_phase20.py' -v
.venv/bin/python tests/rehearse_archive.py
.venv/bin/python scripts/verify_evidence.py
```

The [captured output](phase20-checks.txt) includes a separate full test run. The targeted sets overlap with that suite. The archive command retains the Phase 19 banner because it also checks the saved example from that revision. A fresh execution runs today's gate. The fixture reuses the Phase 19 run label in a fresh temporary journal. The [new synthetic trace](phase20-synthetic.json) shows the extra check at sequence 22, before the mock archive at 24 and local activation at 28.

## How to read the map

The [requirements map](requirements.md) indexes 12 published Halden rules, six operational topics from the Halden interviews and 44 Pantry topics. The [verifier](../scripts/verify_requirements.py) checks file references, accounts for each Halden 3 exchange once, joins Pantry decisions to answers within their own run and executes each cited test once. The mapping of a test to a requirement is a human judgment. An individual test can check only one boundary or fallback.

The verifier also feeds the retained Pantry answers through the [current parser](../src/forgeflow/larkspur/pantry_policy.py) separately for each run. Each yields eight distinct facts. Run 6 has nine answers because Q09 repeats Q01's remedy without giving a numeric price. The €300 inclusive limit is a reference for these three interviews only. The harness derives the limit from the current order's evidence. Replaying the answers alone cannot reconstruct omitted policy pages or the model's historical decisions.

At Phase 20, 58 of 62 entries cited at least one test. [Phase 21](phase21.md) added partial checks for the four remaining entries. They concern Halden's client targets, upstream payment test mode, Pantry's success measure and office invoice adjustments. Ask the client to define the denominators, confirm test mode independently and retain manual invoice review. No score, closure rate or policy compliance percentage follows from the map.

## What can block release

The [factory](../src/forgeflow/sim/factory.py) runs the existing [release checks](../src/forgeflow/sim/release_gate.py), then collects two independent executions of the same fictional cases from the installed decision functions. [The collector](../src/forgeflow/sim/payment_checks.py) sends only synthetic outcomes, mode and selected policy settings to a [separate checker](../src/forgeflow/sim/payment_oracle.py). It runs under Python with `-I -S`, an empty environment and a temporary working directory, and imports only the standard library. The checker compares both rounds to its own expected values. A mismatch, malformed response, launch error or timeout prevents the gate receipt, archive and publication.

- Halden checks the active policy version with 16 examples per pass, including exact thresholds, the cent above each threshold, delivery windows, prior refunds, gifts, kit shares, fees, disputes and missing identification.
- For each enabled Pantry claim type, 13 examples per pass cover approval boundaries, photo evidence, quantities, ownership of the balance, office holds, prior refunds and credits, inconsistent balances and invalid dates. The focused path requires the missing-item refund and spoiled-item credit mapping for enabled claims, with the photo control enabled. A build with no payment actions skips this extra payment check.

The model has no tool for reading or editing the examiner. The checker has its own interpreter, but the harness supplies the observations and the checker shares its repository, operating system user and filesystem. A developer with write access could alter both. This checks consistency. It offers no protection against a malicious local developer. It cannot independently certify every input policy, staff answer or live payment.

## What can block payment

The [Pantry desk](../src/forgeflow/larkspur/desk.py) checks the saved policy before payment and compares required approvals against the original request, receipt and decision. [Office approval](../src/forgeflow/larkspur/field.py) must precede accounts approval when both apply. An explicit wrong channel in a fresh approval event or lookup defers the decision. When the external response omits the channel, the desk relies on the channel recorded in its own request. The focused policy treats the refund threshold as refund-specific. Confirm any separate limit on photo-backed credit before unattended use.

The [regression cases](../tests/test_phase20.py) deliberately change second-pass decisions, a saved approval amount, approval channels and workflow state. They also simulate a checker timeout and empty response. These are local tests. The earlier [mutation results](phase17-mutations.json) describe a different exercise and are counted separately.
