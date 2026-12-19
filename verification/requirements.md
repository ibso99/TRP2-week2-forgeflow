# Discovery and checks

This is a retrospective map of the current harness. A citation identifies a specific test of the behavior described. Some checks exercise only part of the topic. A dash indicates no direct check or implementation mapped. Neither a citation nor a passing test proves that a historical request ran this code.

Read the [interviews](../conversations/interviews.csv) together with the [decisions](../conversations/decisions.csv). Halden IDs refer to run 3. R1–R12 come from the [published mold](../src/forgeflow/halden/mold.json). Halden 2 has no retained exchanges. IDs 606 and 612 are recorded even though the replies missed the question.

For Pantry, the source column lists only direct decision references across runs 4, 5 and 6. Join each ID within its run. Q01–Q08 occur in all three, Q09 only in run 6. “none” means no direct source in these decisions. Other answers or policy pages may still inform a default. The text distinguishes these cases. The [defaults](../conversations/README.md) explain the evidence limits. Pantry 1's blank replies provide no authority.

Run `.venv/bin/python scripts/verify_requirements.py` to validate the references and run each distinct cited test once. See [payment checks](phase20.md) and [the four partial checks](phase21.md).


## Halden Trail

| Role | Topic | Source IDs | Current behavior and limits | Code | Test |
|---|---|---|---|---|---|
| halden | R1 | 590 | Count delivery as day zero. Check unused condition and the day 30 boundary. The holiday extension comes from the change order. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_inclusive_windows](../tests/test_halden_policy.py) |
| halden | R2 | 574 598 | Offer credit or exchange for a late unused return. An offer moves no money. | [policy.py](../src/forgeflow/halden/policy.py) | [Examples.test_e3_boots](../tests/test_phase5_examples.py) |
| halden | R3 | 604 | Check the first anniversary and offer replacement first. Normal use still depends on intake evidence. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_defect_overrides_final_sale_and_wear](../tests/test_halden_policy.py) |
| halden | R4 | 608 | Decline ordinary final sales. Covered defects take precedence. | [policy.py](../src/forgeflow/halden/policy.py) | [PublishedCases.test_e5_final_sale](../tests/test_halden_policy.py) |
| halden | R5 | 588 | Waive the label and return shipping for merchant error. Otherwise deduct one label per return. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_merchant_error](../tests/test_halden_policy.py) |
| halden | R6 | 580 | Subtract prior reimbursements per item. The separate issuance check can block a promotional credit above the remaining balance. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_prior_reimbursement_and_no_negative_payments](../tests/test_halden_policy.py) |
| halden | R7 | 610 612 | Deduct 15% on the affected item only. Answer 612 repeated this rule instead of resolving the gift question. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_per_item_deduction_once_per_return_fee](../tests/test_halden_policy.py) |
| halden | R8 | none | Published mold only. Gift recipients receive credit to avoid returning cash to the wrong person. | [policy.py](../src/forgeflow/halden/policy.py) | [PublishedCases.test_e7_gift](../tests/test_halden_policy.py) |
| halden | R9 | none | Published mold only. Request order identification if no email matches. Never guess the order. | [intake.py](../src/forgeflow/sim/intake.py) | [Examples.test_e6_stove](../tests/test_phase5_examples.py) |
| halden | R10 | 572 596 600 | Require approval above $250. The holiday change lowers this to above $150. Equality is exempt. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_strict_approval_thresholds](../tests/test_halden_policy.py) |
| halden | R11 | 578 594 602 | Send safety, legal, dispute and frequent-return cases to a person before deciding money. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_escalations_and_unknowns](../tests/test_halden_policy.py) |
| halden | R12 | none | Use the published list-value share. Round half up to cents so a fractional cent never reaches the payment service. | [policy.py](../src/forgeflow/halden/policy.py) | [Boundaries.test_kit_rounding_midpoint_and_invalid_shares](../tests/test_halden_policy.py) |
| halden | success | 570 586 | The 70% routine closure and zero improper refunds targets remain unverified. Count final states separately from receipts and flag missing IDs. | [verify_submission.py](../scripts/verify_submission.py) | [Evidence.test_halden_final_states](../tests/test_phase21.py) |
| halden | retry | 576 | Retry transient reads with bounded waits. A persistent outage can still exhaust the budget. | [gateway.py](../src/forgeflow/sim/gateway.py) | [Run3Tests.test_outage_longer_than_six_attempts](../tests/test_phase6.py) |
| halden | reply | 582 614 | Include the clause and sign as Halden Trail Support. The sample checks formatting only. | [desk.py](../src/forgeflow/halden/desk.py) | [Controls.test_support_signature_and_clause](../tests/test_phase20.py) |
| halden | test_mode | 584 | Restrict the exercise endpoint and reject explicit non-test flags. The endpoint cannot certify the upstream payment system. | [world_access.py](../src/forgeflow/sim/world_access.py) | [PaymentRoute.test_simulation_only](../tests/test_phase21.py) |
| halden | idempotency | 592 | Require write keys for covered operations so retrying can reuse the same reference. The service must honor it. | [gateway.py](../src/forgeflow/sim/gateway.py) | [Offline.test_all_writes_need_keys](../tests/test_phase7.py) |
| halden | settlement | 606 | The answer supplied no event contract. Use the adapter contract and require settlement before closure. | [shift.py](../src/forgeflow/sim/shift.py) | [Examples.test_retry_after_last_settlement](../tests/test_phase5_examples.py) |

## Pantry · Care

| Role | Topic | Source IDs | Current behavior and limits | Code | Test |
|---|---|---|---|---|---|
| care | identity | none | Hold a mismatched customer or order to avoid disclosing or changing someone else's purchase. | [records.py](../src/forgeflow/larkspur/records.py) | [CompactOrders.test_wrong_owner_or_currency_or_id](../tests/test_phase16.py) |
| care | duplicates | Q07 | Merge matching repeat claims into the first ticket. Similar wording alone cannot establish a duplicate. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Recovery.test_duplicate_claim_and_threshold](../tests/test_phase14.py) |
| care | claims | none | Accounts Q01 supplies the photo requirement. Use the attachment flag because claiming a photo in text is insufficient. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Tickets.test_spoiled_photo_proof](../tests/test_phase15.py) |
| care | status | none | Keep a refund pending until matching settlement to avoid claiming completion early. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Tickets.test_missing_webhook_requires_explicit_settlement](../tests/test_phase15.py) |
| care | reply | Q04 | Append the approved Pantry signature. The test checks one reply, with tone left to human review. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_office_channel_and_reply](../tests/test_phase20.py) |
| care | escalation | none | Route a held office case to office and accounts for review. Other escalation paths lack a complete staff specification. | [desk.py](../src/forgeflow/larkspur/desk.py) | [PantryTests.test_office](../tests/test_phase9.py) |
| care | missing_info | none | Ask for missing address details. A guessed address could reroute a delivery. | [field.py](../src/forgeflow/larkspur/field.py) | [Tickets.test_no_invented_address](../tests/test_phase15.py) |
| care | multiple | none | Hold ambiguous date or action combinations to avoid silently executing just one request. | [schedule.py](../src/forgeflow/larkspur/schedule.py) | [Documented.test_no_ambiguous_requests](../tests/test_phase161.py) |
| care | complaint_time | none | The compiler reads a day count from the policy page. Reject claims outside the configured window. The page text is absent from the public export. | [rules.py](../src/forgeflow/larkspur/rules.py) | [PantryTests.test_window](../tests/test_phase9.py) |
| care | security | none | Reject contradictory or manipulative requests. Customer text cannot set a price. | [language.py](../src/forgeflow/larkspur/language.py) | [Tickets.test_mismatches_and_ambiguous_text](../tests/test_phase15.py) |
| care | success | none | No target was retained. Count reports and tickets separately. Without final states, neither handled nor deferred receipts establish resolution. | [verify_submission.py](../scripts/verify_submission.py) | [Evidence.test_pantry_receipts_are_not_resolutions](../tests/test_phase21.py) |

## Pantry · Kitchen

| Role | Topic | Source IDs | Current behavior and limits | Code | Test |
|---|---|---|---|---|---|
| kitchen | cutoff | Q02 | Compare the Irish schedule with kitchen records. Hold exact equality because the answer addresses only changes after cutoff. | [field.py](../src/forgeflow/larkspur/field.py) | [Recovery.test_exact_cutoff_held_until_clarified](../tests/test_phase14.py) |
| kitchen | allergens | Q08 | Block a declared allergen. Missing hazard data cannot prove that a swap is safe. | [rules.py](../src/forgeflow/larkspur/rules.py) | [Recovery.test_allergen_refusal](../tests/test_phase14.py) |
| kitchen | report | none | Q06 supplies timing and totals indirectly. File confirmed actions by delivery day for the previous week. | [field.py](../src/forgeflow/larkspur/field.py) | [Recovery.test_irish_cutoffs_and_report](../tests/test_phase14.py) |
| kitchen | skip | none | Require a verified subscription and week. A model veto can still hold the action. | [field.py](../src/forgeflow/larkspur/field.py) | [Documented.test_skip_and_replay_named_ticket](../tests/test_phase161.py) |
| kitchen | pause | none | Compute an end week for an explicit duration. Packed-box exceptions still need clarification. | [language.py](../src/forgeflow/larkspur/language.py) | [CompactOrders.test_pause_from_verified_subscription](../tests/test_phase16.py) |
| kitchen | cancel | none | The focused compiler leaves cancellation disabled. The effect on packed boxes and future charges is unclear. | [pantry_policy.py](../src/forgeflow/larkspur/pantry_policy.py) | [Workflow.test_cancellation_without_authority](../tests/test_phase20.py) |
| kitchen | address | none | Restrict edits to an eligible undelivered order to avoid changing completed deliveries. | [rules.py](../src/forgeflow/larkspur/rules.py) | [CompactOrders.test_past_order_cannot_amend_address](../tests/test_phase16.py) |
| kitchen | swap | none | Require an available safe menu entry. Q08 constrains allergens without defining every swap permission. | [rules.py](../src/forgeflow/larkspur/rules.py) | [Tickets.test_swap_and_unsafe_swap](../tests/test_phase15.py) |
| kitchen | food_safety | none | Notify operations of spoilage. This rehearsal checks notification only. Illness response remains unspecified. | [desk.py](../src/forgeflow/larkspur/desk.py) | [PantryTests.test_credit_with_consent_only](../tests/test_phase9.py) |
| kitchen | report_scope | none | Count confirmed desk actions across week boundaries. External and office adjustments are unverified. | [field.py](../src/forgeflow/larkspur/field.py) | [Recovery.test_report_crosses_iso_year](../tests/test_phase14.py) |
| kitchen | report_destination | Q06 | Use the kitchen report tool on the Monday trigger. A service acknowledgment cannot establish live content accuracy. | [field.py](../src/forgeflow/larkspur/field.py) | [Recovery.test_irish_cutoffs_and_report](../tests/test_phase14.py) |
| kitchen | late_change | none | Q02 supports the following week. Only skip has an explicit target week. Hold other late changes to avoid changing the wrong box. | [field.py](../src/forgeflow/larkspur/field.py) | [Recovery.test_irish_cutoffs_and_report](../tests/test_phase14.py) |
| kitchen | notifications | none | Send confirmed amendments to operations. Channel format and all required recipients remain unconfirmed. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_confirmed_skip_notifies_once_without_payment](../tests/test_phase20.py) |

## Pantry · Accounts

| Role | Topic | Source IDs | Current behavior and limits | Code | Test |
|---|---|---|---|---|---|
| accounts | approval | Q05 | Parse the inclusive €300 refund threshold in these interviews. Do not infer a separate credit threshold from that answer. | [pantry_policy.py](../src/forgeflow/larkspur/pantry_policy.py) | [Recovery.test_duplicate_claim_and_threshold](../tests/test_phase14.py) |
| accounts | missing_amount | Q01 | Use a matched meal price for card refunds. Hold a missing price because the full box value may be too high. | [records.py](../src/forgeflow/larkspur/records.py) | [CompactOrders.test_amount_from_matched_line_and_settlement](../tests/test_phase16.py) |
| accounts | spoiled_amount | none | Q01 supports meal credit only with a photo. Ask for evidence before moving money. | [rules.py](../src/forgeflow/larkspur/rules.py) | [Recovery.test_photo_required_even_if_credit_requested](../tests/test_phase14.py) |
| accounts | balance | none | Recheck the balance before the first payment. Prior reimbursements lacking line attribution could duplicate a remedy. | [desk.py](../src/forgeflow/larkspur/desk.py) | [PantryTests.test_balance_changed_during_wait](../tests/test_phase9.py) |
| accounts | credit | none | Use Q01 for spoilage. Consent and approval rules for other credits remain unconfirmed. | [rules.py](../src/forgeflow/larkspur/rules.py) | [Documented.test_credit_with_and_without_photo](../tests/test_phase161.py) |
| accounts | settlement | none | A missing webhook requires matching explicit settlement evidence. A payment request alone is insufficient. | [followup.py](../src/forgeflow/larkspur/followup.py) | [Tickets.test_missing_webhook_requires_explicit_settlement](../tests/test_phase15.py) |
| accounts | declined | none | Do not pay after rejection. Reject a contradictory replay to prevent approval reversal. | [desk.py](../src/forgeflow/larkspur/desk.py) | [PantryTests.test_denied_is_terminal](../tests/test_phase9.py) |
| accounts | invoice | none | A local safeguard holds recognized invoice claims for manual accounts review. No invoice adjustment policy was confirmed. | [services.py](../src/forgeflow/larkspur/services.py) | [Invoices.test_invoice_handoff](../tests/test_phase21.py) |
| accounts | subscription_money | none | A confirmed skip issues no reimbursement in this test. Ask accounts to resolve the amount and authority. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_confirmed_skip_notifies_once_without_payment](../tests/test_phase20.py) |
| accounts | amount_basis | Q09 | Only run 6 has Q09. It repeats the remedy without giving a price. Hold unpriced claims instead of dividing the box total. | [records.py](../src/forgeflow/larkspur/records.py) | [Documented.test_unknown_price_handed_off_no_payment](../tests/test_phase161.py) |
| accounts | approval_request | none | Bind amount, subject and approval ID. Refuse an explicit conflict with the requested channel to prevent misdirected approval. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_accounts_channel_mismatch](../tests/test_phase20.py) |

## Pantry · Office

| Role | Topic | Source IDs | Current behavior and limits | Code | Test |
|---|---|---|---|---|---|
| office | authority | Q03 | Require office review for an eligible office refund, then accounts review if required. The office reviewer name is an adapter assumption. | [field.py](../src/forgeflow/larkspur/field.py) | [Recovery.test_office_requires_both_reviews](../tests/test_phase14.py) |
| office | office_billing | none | The generic desk holds office billing. The focused path can request approval for missing items. Invoice handling remains open. | [desk.py](../src/forgeflow/larkspur/desk.py) | [PantryTests.test_office](../tests/test_phase9.py) |
| office | office_cutoff | none | Office skips stay with a person on either side of cutoff. Household deadlines do not establish an office exception. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_held_office_skips_excluded_from_report](../tests/test_phase20.py) |
| office | office_notify | none | Q03 names the office channel. A contradictory channel must not authorize payment. | [field.py](../src/forgeflow/larkspur/field.py) | [Workflow.test_office_channel_and_reply](../tests/test_phase20.py) |
| office | office_subscription | none | Hold an office skip. Automatic approval for subscription changes is outside this workflow. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_office_changes_require_review](../tests/test_phase20.py) |
| office | office_swap | none | Hold office swaps because a household menu check cannot grant office authority. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_office_changes_require_review](../tests/test_phase20.py) |
| office | office_address | none | Do not automatically redirect an office delivery. Require human review of the requester. | [desk.py](../src/forgeflow/larkspur/desk.py) | [Workflow.test_office_changes_require_review](../tests/test_phase20.py) |
| office | office_report | none | Held office skips do not contribute to confirmed totals. There is no office-specific breakdown. Confirm scope before relying on desk totals. | [field.py](../src/forgeflow/larkspur/field.py) | [Workflow.test_held_office_skips_excluded_from_report](../tests/test_phase20.py) |
| office | office_reply | none | Tell the customer that the office team has been asked. The overall takeover process remains unconfirmed. | [field.py](../src/forgeflow/larkspur/field.py) | [Workflow.test_office_channel_and_reply](../tests/test_phase20.py) |
