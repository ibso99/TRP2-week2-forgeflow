# Phase 10 · From interview answers to a working rehearsal product

The rehearsal checks whether a change in a client's answer can change the
desk's behavior without editing the desk. It uses two fictional discovery
snapshots and a €10 missing-item claim in each version. The actual Larkspur
rules are still unknown. Neither version can be released.

## Run it locally

```bash
.venv/bin/python -m forgeflow.larkspur.build_demo
```

The first input repeats the intentionally incomplete Phase 8 exercise.
The compiler refuses to generate a product from it. Next, two new interviews
supply explicit answers for the ten settings the Phase 9 desk accepts.

| Fictional approval instruction | €10 claim | What the desk does |
| --- | --- | --- |
| Above €10 | Processing | Initiates a refund and waits for settlement |
| At or above €10 | Pending | Requests approval and sends zero refunds |

Each ticket is replayed. Repeating the build of the first version must return
its original commit and keep the newer version at the tip of the branch.
The installer uses a temporary database. Running the command yourself writes
a private demonstration under .runtime/phase10-demo.

## Follow a build

1. The demonstration uses the existing discovery module. Interview responses
   and page contents go into the SQLite journal alongside the draft.
2. compiler.validate_draft checks the run and order, reconstructs the draft
   and compares it with the stored snapshot. The digests help catch accidental
   changes. They cannot authenticate a database rewritten by an attacker.
3. compiler.interpret recognizes a limited set of complete statements from
   eight topics. It converts euro amounts to cents and retains the exact
   comparison rule. It links each value to question IDs or policy page lines.
   Missing values, conflicting sources, unknown page text and unsupported
   wording in relevant direct answers can block generation.
4. generate.generate reads the journal. It records a report even for blocked
   builds. For a complete candidate it renders a Python module from a fixed
   template and validated literals. The module builds the existing Desk using
   the generated policy. The generated code depends on this ForgeFlow runtime.
5. generate.save_product creates a local Git repository with no remote. It
   commits the generated files under a local ForgeFlow identity and checks
   them before updating the branch. New orders need increasing versions and
   the expected parent. Replays cannot silently replace an earlier build.
6. build_demo.exercise checks the locally generated Python against the saved
   product and runs it with a fictional kitchen. A new database for each
   version isolates the comparison. This exercise does not test switching
   versions during a live shift or migrating a pending case.

## Inspect the evidence

Run from your ForgeFlow repository after the demo. The path printed by the
demo identifies the local product repository. Git stores it without a working
tree, so use Git to read its files.

```bash
for repo in .runtime/phase10-demo/products/*.git; do
  git --git-dir="$repo" log --oneline -2
  git --git-dir="$repo" diff HEAD^ HEAD -- policy.json
  git --git-dir="$repo" show HEAD:sources.json
  git --git-dir="$repo" show HEAD:pantry.py
done
```

The generated files include the following.

- pantry.py constructs a configured desk.
- policy.json lists the ten fields and a version identifier.
- sources.json records the evidence references, source digests, topics outside
  the compiler and a disabled release flag. Raw conversations stay in SQLite.
- boundaries.json contains generated expectations around the approval amount.
  These expectations share the compiler's assumptions. An independent examiner
  must check the decisions against the original evidence.
- manifest.json records version, order digest, draft digest and content digests.

## Optional language experiment

The default demonstration never requests a model. To test one paid reading
of a fictional approval answer, use the following from your project folder.

```bash
.venv/bin/python -m forgeflow.larkspur.build_demo --openrouter
```

The optional route checks the key, then uses the Phase 7 build model and
budget settings. It caches a successful response. The first generation may
incur a small charge. Keep the key private. A suggestion requires the original
source ID and a matching quote. The returned proposal stays separate from the
compiled policy even if the model confidently changes a number. A failed or
missing proposal leaves the answer for review. Access to this model route is
restricted to fictional discovery in this phase.

## Limits and next checks

The compiler covers approval amount, boundary and channel, cutoff equality,
complaint hours, two remedy types, two more routing channels and the reply
signature. It leaves 36 other interview topics outside automatic interpretation.
A candidate can still contain gaps in identity, food safety, report contents,
office billing and other requirements. The narrow grammar, service response
assumptions, generated expectations and fixed workflows need independent
verification and broader coverage before deployment.

Use bash scripts/check_phase10.sh to repeat the offline tests. These include
mock model responses, deliberate faults and the existing Halden rehearsal.
No GitHub repository is created. No live agent is enabled. To return to the prior
checkout with the worker stopped and the tree clean, use git switch friday/phase9.
