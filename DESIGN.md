# Design and operating boundaries

## Intake

[relay.py](src/forgeflow/sim/relay.py) receives Factory messages. [factory.py](src/forgeflow/sim/factory.py) validates the client, run, world address and product identity. A stored order receipt allows a repeated submission to reuse the original decision. The worker acknowledges intake before remote discovery. A receipt means the order entered the factory. Only a release record establishes activation. Factory and application calls use distinct credentials supplied for that run.

## From interviews to policy

A mold records the proposed rules, their sources and remaining questions. Halden uses the published [rule set](src/forgeflow/halden/mold.json) and a recognized holiday amendment. [Interviews](src/forgeflow/sim/discovery.py) check the assumptions against staff replies. The engine does not learn arbitrary new policies from text.

For Pantry, [discovery](src/forgeflow/larkspur/discovery.py) consults policy pages and role-specific contacts within a time budget. [Compilation](src/forgeflow/larkspur/pantry_policy.py) accepts constrained statements, records sources and checks for conflicting instructions. A response can leave a question unanswered. For example, the meal price basis does not establish a numeric price. [Review](src/forgeflow/larkspur/review.py) groups related permissions into concurrent structured model requests. A reviewer can withhold a permission. It cannot add an unsupported one. [Defaults and unresolved decisions](conversations/README.md) explain what the worker does when the evidence is insufficient.

The [discovery map](verification/requirements.md) distinguishes direct interview evidence, indirect answers, published rules and defaults. [The offline check](scripts/verify_requirements.py) joins the saved decisions to the original questions, replays each Pantry interview set and runs the linked tests. The map describes this revision. It does not reconstruct historical builds.

## Generation and checking

Deterministic Python handles arithmetic, policy selection, scheduling and service writes. A model can help interpret ambiguous wording. The harness verifies authority, amounts, evidence and state before taking an action. [Generation](src/forgeflow/larkspur/generate.py) inserts validated values into a fixed Python product and stores its source, manifest, policy and boundary cases in local Git. The application uses the verified configuration and shared runtime.

The model gets a constrained input and response schema. It has no shell, repository write tool or access to the check suite. The generator and initial verifier share a Python runtime. A separate process checks the payment examples before the archive step. [Halden checks](src/forgeflow/sim/verification.py) use independent expected values. Pantry compares the staged data, source and Git revision. The [Phase 17 gate](src/forgeflow/sim/release_gate.py) repeats Halden examples and checks applicable Pantry payment boundaries and prior reimbursement. The [offline examiner](src/forgeflow/larkspur/examiner.py) and [fault injection](scripts/mutation_check.py) provide additional tests outside deployment. These checks do not certify every possible staff instruction.

The [additional gate](src/forgeflow/sim/payment_checks.py) runs synthetic cases twice through the installed policy functions. A separate [standard-library checker](src/forgeflow/sim/payment_oracle.py) compares the results against expected outcomes before publication. It receives no customer text or credentials. Both programs remain under the same operating system account. [Phase 20](verification/phase20.md) explains the assumptions. During payment, the [Pantry desk](src/forgeflow/larkspur/desk.py) also verifies required approval requests and receipts against the saved case.

[Phase 21](verification/phase21.md) adds two safeguards to the Relay workflow. The worker rejects explicit non-test payment settings and restricts rehearsal origins to loopback. The Pantry adapter checks for invoice markers before normalizing records. Recognized invoice cases go to manual review because the client supplied no adjustment procedure. The [submission verifier](scripts/verify_submission.py) runs offline and has no authority to activate a release.

## Deployment and traffic

When explicitly configured, [the archive client](src/forgeflow/sim/product_repo.py) checks the account and repository owner, opens or reuses an issue and saves a product module under a run and order digest. The journal pairs local and remote revisions. Without this integration, Pantry uses its local Git commit and Halden uses the harness revision.

The [Phase 18 rehearsal](verification/phase18.md) exercised the archive client directly with synthetic orders. The [offline verifier](scripts/verify_phase18.py) checks the references and regenerated modules separately from the historical ledger. The original operator can also compare the private receipt locally.

The [Phase 19 walkthrough](verification/phase19.md) exercises the entire order path with a mock GitHub API. The gate records the local revision and order. The archive receipt links that revision to a bot, issue and archive commit. The publish stage sends the archive commit while the active Pantry route retains the locally checked candidate. All checks live in this harness repository.

[Publication](src/forgeflow/sim/publish.py) validates the receipt. A matching first delivery can reconcile an uncertain initial release. The worker does not blindly repeat an ambiguous change. Activation writes the route and version together. A failed change leaves the previous route active. Halden applies the rule version at ticket opening and retains pending decisions. Pantry queues tickets durably and can defer a response while processing continues. Nonqueued requests can wait for build jobs. Publication holds the intake lock. [Release binding](src/forgeflow/larkspur/binding.py) saves a digest of the verified route and stores the corresponding policy and permissions once per distinct snapshot in the run journal. The queue transaction saves the release version, published revision and snapshot reference alongside the job. The request key identifies retries and the work key identifies repeat tickets with a new request ID. A worker can wait for a build and still execute the original policy. A missing or altered snapshot blocks execution. Drain old queues before upgrading because legacy jobs lack a pin. Keep snapshots as long as retries are possible. Publication can still delay service.

Direct Pantry deliveries use the same binding. Halden saves the original policy effective time for retries and evaluates eligibility at ticket opening. A case can retain an earlier business rule than the release handling its callback. [The tests](tests/test_phase7.py) cover a failed read followed by a change and a replay. Invalid input rejected before admission has no serving route.

[Schedule checks](src/forgeflow/sim/schedule_checks.py) extend the release gate to enabled changes. [The walkthrough](verification/release-review.md) gives the exact probes, failure behavior and limits. The archive client checks the source reference against the issue body even on reuse.

[Queue processing](src/forgeflow/larkspur/queue.py) reopens interrupted sessions with bounded retries. Saved results and operation keys protect replays. The desk matches approvals and settlements to expected references before advancing. A deferred receipt may still mean missing information, human review or an outstanding payment. [Measurement](src/forgeflow/sim/stages.py) tags model calls with the enclosing stage and records elapsed time even on exceptions. Earlier versions exposed fewer fields.
