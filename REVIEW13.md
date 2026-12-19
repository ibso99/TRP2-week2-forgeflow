# Phase 13.1 | Checking each Pantry action

The original probe returned only one enabled action after four successful model calls.
It discarded the reasons for holding the others. The exact replies cannot be recovered.
The old prompt did not describe the actual report, consent checks or exact cutoff behavior.
Its free-form list of actions also allowed an unknown name to hold an entire group.

The updated reviewer sends a description of the proposed Python workflow alongside
the supporting interview answers. Approval limits, whether equality counts, complaint
hours, payment types and cutoff rules come from the current candidate.

The response schema requires a verdict on each proposed action. Python decides
which actions qualify for review first. A model cannot add another action, change
an amount or issue a payment. The reviewer holds each action unless its verdict is
covered. Invalid or incomplete output holds the entire affected group. The order
and available actions still depend on discovery. The probe still requires all four
expected actions and four successful model calls when using OpenRouter.

## How to read the probe

| Printed result | What it means |
|---|---|
| Before review | Actions proposed by the Python rules |
| covered | The reviewer found the implemented checks consistent with the evidence |
| conflicting_rule | The reviewer reported contradictory rules |
| unsupported_condition | The reviewer identified an additional requirement |
| unclear_evidence | The reviewer could not establish the rule |
| not_proposed | Python did not send this action to review |
| disputed_evidence | An interview conflict prevented review |
| model_invalid_output | A response failed the required schema |
| input_blocked | The input exceeded the size limit or changed during redaction |
| review_timeout | A review exceeded its time limit |
| Enabled | Actions remaining after all checks |

A verdict is a model assessment. A false positive is possible. Check the reason
before changing any safety rule. The console prints only action names and fixed
status codes. The probe uses a temporary journal and deletes it on exit.

## Recheck

Run the following from the project directory after installation. Running without
the flag uses a stub. The optional paid test sends only fictional data to OpenRouter,
with up to four model requests and a local USD 0.05 allocation per invocation.

```bash
.venv/bin/python tests/check_pantry_model.py --openrouter
```

Success requires missing, report, skip and spoiled, followed by Pantry review passed.
Keep the Relay stopped during the test. No Sim Hours connection is needed.
To roll back with a clean working tree and an idle listener, run
`git switch friday/phase13`.
