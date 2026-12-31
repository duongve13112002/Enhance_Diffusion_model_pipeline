> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R-LEDGER-FOLD-A: independent review 1 of 2 of T-LEDGER-FOLD attempts 1+2 (commit 618c9940, base 312391f9)

Reviewer: Sonnet 5.5 (single pass, decision 112). R-IDs: R-261, R-236, R-259. Read-only on code; no Git writes, no GPU, no paid or network calls, `.secrets/` not opened, no `*.local.yaml` edited, `ANTHROPIC_*` unset (none present).

## Step 0

Unknowns (ranked):
1. Can the fold be switched on for a generation job, or edit permissions widened, through the generic correction-jobs submit route (`edit_job`)?
2. Does the reused wire boolean `requested_edit` on an event item ever reach the ledger's `requested_edit`, `ChangeKindGate` or a digest?
3. Does the repair hold close the repair path on both the planner service and the merged route?
4. Do the 6 reconciliation sites and `assemble_audit_plan` agree on `pending_recheck_ids`; can a real negative/count be wrongly pending, folded or re-spanned?
5. Do V22 prompt bytes, stored request digests and generation ledgers stay unchanged?

Plan: read the src diff; trace 1-4 on source and with scratch probes; run the brief's test sets through `test_slot.py` (`-n 2`, private basetemp) plus Hypothesis `explore`; at most 3 mutants on a scratch copy; judge the 7 PM decisions; write findings and the coverage table here.
Finish line: every pre-mortem class has a verdict, 7 decisions judged, test sets run (or `not_run` with reason), findings with severity/file:line/probe, scratch removed.

## Verdict

**1 P2 finding (F1), 4 P3.** F1 is a requirement-binding loss on an edit job: the event fold can delete the only carrier of a removal/replace order. Everything else in the brief's list is clean or only P3. Attempt 2 is not acceptable as is until F1 is fixed (one clause) and tested; the remaining findings do not block.

## Findings

### F1 (P2, reproduced at ledger level, full path reasoned): the event fold drops the only carrier of an order when the planner flags only the event

- File:line `src/image_correction/requirement_ledger.py:2219-2233` (event branch of `fold_edit_fragments`), applied at `:2263-2296`.
- Probe 1 (`.tmp/review-a/probe1.py`, case A; real ledger builder, `edit_instruction=True`): prompt "Remove the hat from the cat.", rows entity "the hat" (object_remove), entity "the cat", event "Remove" (object_remove, flagged, `depends_on` both entities). Observed: `folded [('edit_verb_event', 0, 6)]`, remaining ledger = two entities, no requirement with `requested_edit`, no event. Case A2 (same rows, event unflagged) keeps the event. (`needs_review` in both is a probe artefact: "from" is uncovered.)
- Probe 2 (`probe2.py`): the saved real Haiku 5.5 edit8 reply (`tests/fixtures/planner_flag/edit8_reply.json`: flag on event `Đổi`, no negative item) on an edit job: observed `folded [('edit_verb_event', 0, 3)]`, ledger `complete trusted`, 0 requirements carrying a removal (`requested_edit`), relation "thành" (object_replace) still in the ledger. The real model's natural flag placement is the event alone, which is the case V22 now accepts.
- Expected: an event is dropped only when its order survives in a retained carrier. In demo 2 (EDIT10/EDIT9) the flagged negative "bát mì" is that carrier.
- Impact (full path, reasoned): with the event gone and no flagged negative, the audit sees "the hat" present (SATISFIED), no violated row, `reconcile_qwen_observations` returns `NO_OP` (`requirement_reconciliation.py:253-262`, `all_mandatory_requirements_satisfied`). The user's "Remove the hat" ends as an unchanged image reported as met. Same for "replace A with B" when only the event is flagged: only B is added (entity violated), A stays, post-edit both entities satisfy. Before the fold the event row was NOT_APPLICABLE and the job went to review (fail closed). The fold turns a review into a possible attested wrong result (R-261: unverifiable results never pass).
- Minimal fix (structural, no word list): in the event branch add "a retained carrier exists": for `object_remove`/`object_replace` events at least one provider-authored negative with `requested_edit` remains after the re-span; for `object_add` events at least one retained non-event requirement with `change_kind` `object_add`. EDIT10/EDIT9 still fold (both have the flagged negative and the pho entity); the edit8 shape and probe A stay in the ledger and end in review.
- Tracked test now: none for an event-only order on an edit job (`test_the_flagged_command_event_is_dropped_on_an_edit_job_only` drops with the negative present; the Hypothesis property checks allowlist and coverage, not carrier survival). Add: probe A and the edit8 shape expect the event kept.

### F2 (P3, reproduced): the negative re-span loses a number word when the planner emitted no count item

- File:line `requirement_ledger.py:2234-2262`, guard `_QUALIFYING_KINDS` (`:2146-2152` area) tests bound items only.
- Probe 1 case B: "Remove two apples from the table.", flagged negative "two apples" + entity "apples", no count item. Observed `('requested_edit_negative_respan', 7, 17, 11, 17)`: negative becomes "apples" (all apples must go), "two" is covered by `credited`, so no coverage signal. With a count item (case C) the span is kept, as designed.
- Impact: only if the model flags a negative and omits the count item; then the edit target widens from two apples to the kind. Residual of the structural-only design; no fix without a word list. Suggest: record it in the contract as an accepted residual or require the residue outside the entity span to be exactly the span of a retained non-entity item or a lone prefix unit; P3, not blocking.

### F3 (P3, reasoned): any actor can set `edit_job` through the generic submit route

- `correction_jobs_api.py:126` (`request: CorrectionRequest | CorrectionRequestV06` in the envelope) accepts the new field; `Literal["edit-v1"]` is the only validation. Answer to the brief's question: a caller can switch the fold on for its own job only (the request digest binds the marker once non-None; the child fork copies it, `correction_review_operator.py:2995`). It cannot turn it on for the Images Generations / generate-then-correct job (`generation_correction.py` builds its own request, AST-tested) and cannot widen edit permissions: the fold only drops an event or narrows a flagged negative to a contained entity (kind, flag and change kind unchanged), the `ChangeKindGate` ids and the request grants are untouched. The effect is fewer audited rows on the caller's own job, still needing the model's flag plus the allowlist. Hardening option: refuse `edit_job` on the generic route unless the actor is the Images Edit entry. Not blocking.

### F4 (P3): docs contradict the code until acceptance

`PLANNER_PROMPT_REVISION` is V22 but `prompts/README.md:20`, `contracts/REQUIREMENT_PLANNER.md:3`, `contracts/README.md:37`, `prompts/vlm/merged-vlm.md:7` (check) and `contracts/DATA_MODEL.md` (no `edit_job`) still describe V21. The task defers docs to acceptance (rule 113) and gives proposed text (0.14), but rule 113 also says no attempt leaves a document contradicting the code. PM must apply the proposed text at acceptance; nothing pins these files.

### F5 (P3, test gap, not a defect): no tracked Unicode/script tests

Pre-mortem A1-A5 and A7 (NFC/NFD, zero-width, CJK/Thai without spaces, RTL/bidi, combining marks, astral prefix) have no test in `test_ledger_fold*.py` (grep for nfd/zero-width/astral/rtl/arabic/chinese: no hit); the Hypothesis property draws from a fixed Vietnamese/English word list. The code works on code-point offsets from the raw prompt and holds no word list (AST scan test), so I found no bug by reading, but nothing proves it. Add one parametrised test over the edit10 shape in 3 scripts.

### Note N1 (not a finding of this delta, `not_run`): the swapped-out entity stays mandatory

In the replay (`.tmp/ledger-fold/replay_edit10_a2.log`) entity "bát mì" is SATISFIED before the edit, so it stays in `plan.requirements` (mandatory, applicable; `support_assembly.py:572-585`) and in the preserve list, while the edit replaces it. After a faithful swap the post-edit verifier would judge it violated. The same shape exists for every removal (entity + flagged negative, e.g. `test_removal_change_kinds.py:150-165`), so it predates this task, but it decides whether edit-vn-02 can be attested. The task's "attested edit not_run" is honest; the PM demo should look at it first.

## The 7 PM-pending decisions (0.14)

| # | Decision | Verdict |
|---|---|---|
| 1 | Reuse wire boolean `requested_edit` on `event` (no new field, wire v7, schema bytes unchanged) | **Accept.** Verified: `_resolve_planner_reply` (`requirement_ledger.py:1367-1372`) turns an event's flag into `BoundRequirement.edit_command` and sets the ledger `requested_edit` False; `_ledger` (`:2400-2440`) never reads `edit_command`; `ChangeKindGate` ids come from `LedgerRequirement.requested_edit` (`audit_service.py:270`), so they are unchanged; digests unchanged (test: flagged and unflagged ledgers serialise identically). Conflict rule extended (`existing.edit_command != edit_command`). Condition: F1 fix, because the reuse is what makes the event-only flag legal. |
| 2 | Prompt V21 -> V22, condensed wording, headroom 10 | **Accept.** Dropping "erase" and the `none` gloss are unmeasured live (`not_run`); byte budget pinned by `test_planner_wf_fix` over 15 profiles (in the broad run). |
| 3 | Typed marker `edit_job: Literal["edit-v1"] | None`, omitted while None | **Accept** with F3 as hardening note. Verified: set only at `edit_e2e_service.py:314`; read from the durably stored request (`_planning_invocation` compares stored vs submitted request, `correction_production.py:1505-1520`); `_planning_request` keeps it through `model_dump`; reviewed child copies it; absent from dumps while None. |
| 4 | Strict required bools on invocation and `MergedStep`, `bind_merged_plan` keyword | **Accept.** No default anywhere; `MergedStep` refuses edit_instruction with `mode != "edit"`; generate-then-correct (mode edit, request without marker) gets False. |
| 5 | Repair hold `repair_raises_edit_command` (planner and merged route) | **Accept.** Both entry points wired (`requirement_planner.py:1368-1376, 1564-1569`; `merged_vlm_repair.py:168-178`); fail closed when the first reply is unreadable (empty set). Mutant MC (hold disabled) killed. |
| 6 | Doc edit outside the task file (`prompts/vlm/requirement-planner.md`) | **Accept**; F4 for the other docs. |
| 7 | Keep the code label `requested_edit_not_negative` | **Accept** (stored capture protocol label); its meaning is now wider, noted in the task file. |

## Requested probes, one by one

- Generic submit route / generation job / permissions: see F3. Clean otherwise.
- `requested_edit` wire flag on events never reaches ledger `requested_edit`, `ChangeKindGate`, digests: clean (decision 1).
- Repair hold: clean (decision 5); one residual shape: a repair can keep a fold of a first-reply-flagged event inside the flagged span (allowed by design).
- Real negative/count wrongly folded or re-spanned: negatives only when flagged `requested_edit`, with exactly one contained entity and no count/attribute/relation/identity item inside; counts are never touched (only EVENT and flagged NEGATIVE are candidates, `:2209-2262`); residual F2; event residual F1.
- "Pending re-check" never attested from the source: clean by structure. A pending row stays SATISFIED in the plan, is left out of preserve only (`observation_audit.py` `exclude_ids`), and `support_assembly.py:572-585` freezes every `plan.requirements` item mandatory, so the post-edit verifier re-judges it; negatives are never pending; transitive/cycle/missing-status cases are tested. Full post-edit path with a real candidate: `not_run` (as the task states). Scope note: Q1A is global (also generation-correction jobs), as decided in 559.
- 6 reconciliation sites: all call `reconcile_audit_plan` -> the single `reconcile_qwen_observations`, which is the only place that emits `observation_dependency_conflict` (grep) and computes `pending_recheck_ids` from the plan's statuses and `plan.edits` ids; `assemble_audit_plan` uses the same helper with violated ids. Parity by construction; Hypothesis agreement test exists. `edit_ids != violated` still wins afterwards (`:236-245`).
- Post-edit verifier: folded fragments are absent from the ledger, so no NOT_APPLICABLE problem; pending count gets satisfied/violated/cannot-tell only (test). N1 above.
- Coverage (`credited`): the credit is the folded item's own span, only when atomic (`:2286-2287`); non-atomic stays uncovered -> review. Unit and Hypothesis tests assert verdict equality. Clean. The Unicode gap is F5.
- Empty / all-folded ledgers: `len(dropped) >= len(requirements)` returns the unfolded ledger (`:2263`); `test_a_fold_never_empties_the_ledger`. Clean. (Also: a re-span-only fold cannot empty the ledger.)
- V21->V22 prompt bytes: 3720 vs 3726, headroom 10 on 15 profiles, test updated (`test_planner_wf_fix`); in the broad run.
- Configuration audit: no new profile key; `edit_instruction` required with no default at every caller (table in 0.14, AST test per caller); `CorrectionRequest.edit_job` omitted while None; generation ledgers byte-identical (digest pins for EDIT10/EDIT9/GENERATION with the fold off, with V22 flags set, and GENERATION with the marker on). Retained literals `_FLAGGABLE_KINDS`, `_EDIT_VERB_CHANGE_KINDS`, `_QUALIFYING_KINDS` are classed protocol-bound; `_EDIT_VERB_CHANGE_KINDS` is closer to a product policy than a wire constant, but it is a closed subset of `ChangeKind`, user-approved without a switch (Q4), so accepted. FLUX source-hash lists name 4 changed modules: PM follow-up already recorded.

## Pre-mortem classes: tracked test or gap (by test name; I did not re-read every body)

| Class | Status |
|---|---|
| A1-A5, A7 Unicode / scripts / bidi / astral | **gap** (F5); A6 word list: `test_the_fold_module_holds_no_word_list` |
| B1 B2 B3 negatives, re-span guards | tests: `test_a_negative_holding_a_qualifier_keeps_its_span` (+2), `test_a_flagged_negative_holding_two_entities_keeps_its_span`, `test_the_folded_negative_stays_audited_and_is_never_exempted`; residual F2 |
| B4 counts never folded | property + qualifier tests |
| B5 B7 B8 pending scope | `test_a_satisfied_dependent_of_a_slated_violated_entity_is_pending_not_conflicting`, `test_the_rule_needs_the_violated_dependency_to_be_slated_for_edit`, `test_a_negative_is_never_pending` |
| B6 B9 pending never attested | partial: `test_a_pending_count_is_re_judged_after_the_edit_and_never_not_applicable` (answer set); full path `not_run` |
| B10 B11 depicted action | re-pinned closed by the flag (`test_a_depicted_action_between_two_entities_is_kept_on_an_edit_job`); residual F1 (flagged event whose order is not carried elsewhere) has **no test** |
| C1-C4 C8 C9 C10 binding / spans | `test_a_negative_that_does_not_match_the_shape_keeps_its_span`, `test_an_event_that_does_not_match_the_shape_stays`, `..._sharing_its_span...`, `..._another_item_depends_on_stays`, property |
| C5 C6 job-kind spoof / callers | digest-pin tests, `test_every_caller_passes_the_job_kind_through_or_a_literal_false`, strict-bool tests |
| C7 reviewed replay | moot by design (`reviewed_ledger.py` passes False); note: a reviewed child of an edit-job parent keeps `edit_job` but its reviewed ledger is unfolded, so it can meet the same fragments again |
| D1 D2 six sites / assembly | by construction + `test_reconciliation_and_assembly_agree_on_which_rows_are_pending`, `test_violated_with_no_edit_is_review_on_both_sides` |
| D3 stored-plan re-reconcile | `not_run` (declared) |
| D5 D6 D7 | `test_cycles_and_self_dependencies_...`, `test_pending_is_transitive_...`, `test_a_missing_status_is_unresolved_never_a_key_error` |
| D9 D11 | no test (N1) |
| D10 digest binding | digest-pin tests |
| E1-E4 coverage | property (verdict equality) + credit tests |
| F1-F7 degenerate | `test_a_fold_never_empties_the_ledger`, `test_a_folded_fragment_must_match_its_reason`, `test_no_profile_value_reaches_the_fold` |

## Checks run (this review, on 618c9940 bytes)

| Check | Result |
|---|---|
| `test_ledger_fold.py` + `_classes` + `_marker`, default Hypothesis profile, `-n 2` | 89 passed |
| Same three + `test_planner_binding_invariants.py`, `--hypothesis-profile=explore` (2000 examples) | 170 passed in 14.09 s |
| Probes `probe1.py`, `probe2.py` (CPU, no model) | F1, F2 reproduced (above) |
| Mutants (scratch copy, 3 fold test files, `-x`): MA qualifier guard off; MB unclear dependency seeds pending; MC repair event hold off | all 3 KILLED |
| Broad list: 520 files (configs sweep + digest-pin suites + planner/ledger/audit/reconciliation/observation/clarification/merged suites + every test importing a changed module), default profile, `-n 2` | see "Broad run" below |

Broad run (520 files, `-n 2`, 4182 s): **39067 passed, 102 skipped (Windows symlink/process-group/missing-tokenizer skips), 1 failed**. The failure is `tests/unit/test_claude_usd_budget.py::test_the_status_script_prints_amounts_only` (`month_to_date_usd` 0.000000 vs 1.000000). Neither the test, `scripts/claude_usd_status.py` nor the budget module is in the delta (`git diff 312391f9 618c9940` touches none of them); the test seeds a 2026-10 budget and the host date is 2026-11-05, so I classify it as a date-dependent pre-existing test (reasoned, not re-run on the base; not a finding against this task, PM may confirm on Ubuntu CI). `test_planner_wf_fix` (V22 byte budget) and the digest-pin suites passed in this run.

`not_run`: live V22 planner behaviour (Qwen/Haiku); post-edit verifier on a real candidate; D3 stored-plan re-reconcile; Ruff/mypy (the author ran them once; the reviewer reruns only on suspicion, none).

## Scratch

`.tmp/review-a/` (scripts, logs, `mut/` copy, basetemps) removed at handoff except this report.

---

## Delta re-review of fix round 1 (RETEST, commit e6c8b4cb on 618c9940; section 0.16 only)

Reviewer: Sonnet 5.5 (read-only on code, decision 112 step 4). R-IDs: R-261, R-236.

### Step 0

Unknowns: (1) does each A and B finding hold as a class; (2) does the carrier rule match decision 562; (3) can `replaced_entity_ids` exempt an entity that is still present and unrelated; (4) can `edit_entry` be bypassed; (5) regressions in the changed lines.
Plan: read `git diff 618c9940..e6c8b4cb` (src), probe the two predicates on real ledgers, run the delta tests through `test_slot.py` (`-n 2`), `explore` on the property tests, 3 mutants on a scratch copy.
Finish line: each finding has a verdict, both probes answered, PASS or FAIL.

### Verdict: **FAIL** (2 P2, 1 P3 note)

The two P2 are the same bug classes as the first round, one sibling each: the carrier is "any flagged negative of the segment", and the replaced-entity rule is "same text". Both are reproduced at ledger level and need a structural clause, not a word list.

### Findings

**D1 (P2, reproduced; downstream reasoned): `replaced_entity_ids` exempts every same-text entity, so a still-present unrelated entity becomes inapplicable and unpreserved.**
- File:line `src/image_correction/requirement_reconciliation.py:118-145` (`replaced_entity_ids`); read by `observation_audit.py` (`preservation_goals`), `support_assembly.frozen_requirements`, `auto_reference_synthesis._preserve_list`, `correction_pipeline.py` (validator), `visual_composition.py`, `reviewed_authorizations.py`.
- Probe `.tmp/review-a2/probe1.py` (real ledger builder, `edit_instruction=True`), prompt "Replace the cup with a vase.\nKeep the cup on the right.": entity "cup" (line 1), entity "a vase", flagged negative "cup" (depends on the line-1 cup), flagged event "Replace"; entity "cup" (line 2). Answers: negative and vase violated, rest satisfied. Observed: `replaced_entity_ids` = BOTH cup entities; `preservation_goals` = the default line only ("all image content that the change instruction does not name"), so "the cup on the right" is not preserved and `frozen_requirements` would freeze it `applicable=False` (the verifier must answer `not_applicable`). Expected: only the cup the negative depends on is exempt; the kept cup stays preserved and checked.
- Second shape (generation job, fold off, ordinary unflagged negative): "A dog on a sofa.\nNo dog on the floor." entity "dog" (satisfied) + negative "dog" (violated): observed `replaced_entity_ids` = the required "dog" entity. The rule is global (no job-kind or `requested_edit` gate, and plan rows carry neither), so a generation-correction job loses the presence check of a prompt entity whenever a same-text negative is violated.
- Impact (reasoned from the code above): after an edit that also removes the kept object, the post-edit gate cannot see it: it is not in the preserve list and its row is frozen inapplicable. A passed edit with a deleted object the user said to keep; for the generation job a required entity can vanish unnoticed. This is the check the brief named (a still-present unrelated entity made inapplicable).
- Minimal fix (structural): exempt an entity only if it is listed in the violated negative's `depends_on` AND that negative's id is in an edit's `requirement_ids` (the same `edit_ids` gate Q1A uses); the plan `Requirement` already carries `depends_on` and `plan.edits[*].requirement_ids`. EDIT10/EDIT9 keep working (the respanned negative depends on the bowl entity, P1b output shows the same link for the cup).
- Tracked test: none (`test_replaced_entity_ids_names_only_a_satisfied_entity_of_a_violated_negative` has one entity per text and no unflagged or unslated negative). Add: two same-text entities, one linked.

**D2 (P2, reproduced at ledger level; downstream reasoned): `_order_has_carrier` accepts a flagged negative that carries ANOTHER order of the same segment (sibling of A-F1).**
- File:line `requirement_ledger.py:2155-2176` (`_order_has_carrier`), fold gate at `:2280`. The remove/replace branch is `any(provider_authored negative with requested_edit in the same segment)`, not a negative tied to this event.
- Probe `.tmp/review-a2/probe2.py`, edit job: "Replace the cup with a vase and remove the hat." Rows: entities the cup / a vase / the hat, flagged negative "the cup", flagged event "Replace" (deps cup, vase), flagged event "remove" (object_remove, deps hat), NO negative for the hat. Observed: `folded [('edit_verb_event', 0, 7), ('edit_verb_event', 32, 38)]`; remaining ledger has entity "the hat" and no removal carrier (the unfolded control keeps the event). Control C0 (a flagged negative "the hat" present) folds the same two events, as intended. Expected: the "remove" event stays (its own order has no carrier), job to review.
- Impact: the hat entity audits SATISFIED, nothing orders its removal, so a two-order prompt can end as an attested edit that did one of two orders (reasoned from `requirement_reconciliation.py` NO_OP and `support_assembly` paths, the same chain as first-round F1). Multi-clause edits are normal prompts, and the real Haiku edit8 shape flags the event only.
- Decision 562 reads "a flagged negative FOR remove/replace" for the event; "of its segment" is the PM's narrowing, not enough.
- Minimal fix: the carrier negative's span must contain or equal one of the event's declared dependency entity spans (or the negative's own dependency key must be one of them); for `object_add` keep "non-event `object_add` requirement whose span is one of the event's dependency entities". EDIT10/EDIT9 still fold (event "Đổi" depends on the bowl entity, the negative covers it).
- Tracked test: none (`test_a_carrier_in_another_segment_is_not_a_carrier` covers segments, not two orders in one segment). Add the C1 shape.

**D3 (P3, note, not a code defect): decision 562 second sentence.** The decision text (archive `DECISIONS_INDEX-applied-20261031b.md:19`) says to FIX, not merely accept, (a) the wrongly flagged depicted action and (b) the unmeasured V22 wording, "by experiment". Section 0.16 lists both as accepted residuals (B-F2, B-F9) and the brief for this review treats them as listed residuals, so I do not fail on them; the PM should confirm that the user's instruction is satisfied by that listing, or order the experiment.

### First-round findings, verdict by class

| Finding | Verdict |
|---|---|
| A-F1 / B-F1 event-only flag drops the order | Fixed for the single-order case (`test_a_flagged_event_that_is_the_only_carrier_of_a_removal_stays`, edit8 test; mutant M1 killed). Sibling not fixed: D2. |
| A-F2 / B-F1 number word, exception, new object lost in the re-span | Fixed: every letter or digit outside the target must lie in a flagged same-segment command event (`_only_command_words_remain`). Probed by reading plus tests (en, vi, zh); mutant M2 (check off) killed. Residual by design: a planner that flags the exception word itself as a command event. |
| A-F3 / B-F7 `edit_job` on the generic route | Fixed: `submit(..., *, edit_entry)` requires `(edit_job is not None) == edit_entry`; HTTP route calls it positionally without the keyword (keyword-only, so cannot be passed), `submit_in_process` refuses a marked request, `edit_job` sits on `_CorrectionRequestBase` (V06 included). Other callers: only `edit_e2e_service.py:240` (AST test). A reviewed child is built inside the runtime from an admitted parent, not through `submit`. Mutant M3 (check off) killed. Not bypassable by the routes I traced. |
| A-F4 / B-F4 docs | Fixed: V22 in `prompts/README.md`, `contracts/*`, `merged-vlm.md`; remaining "V21" mentions are history. |
| A-F5 / B-F3 scripts and Unicode | Fixed as tests (table in `test_ledger_fold_carrier.py`: zh, ja, ar, he, th, NFD vi, ZWSP, ZWJ, bidi, astral, full-width, cross-segment, empty, one-word, 512 cap). |
| N1 / B-F8 swapped-out entity stays mandatory | Fixed for the single-entity shape (replay: faithful edit passes, unchanged bowl does not), but the rule over-reaches: D1. |
| B-F5 `_preserve_list` parity | Fixed (shares `pending_ids_from_rows` and `replaced_entity_ids`; test pins equality with the plan). Inherits D1. |
| B-F6 folded record on a blocked binder | Fixed (`folded_fragments=()` under the same `binding_` predicate that empties the requirements; no non-blocking `binding_` code exists, lines 178-199). |
| B-F10 / RB1 repair hold containment | Fixed (parametrised test on overlap vs containment). |
| RB2 atomic limit | No code change, test pins that a span above the limit is never credited. Accepted. |
| B-F2, B-F9 | Listed residuals (D3 note). |

### Regression check of the changed lines

No regression found in: `pending_ids_from_rows` (same logic as before over rows; Q1A tests pass), `plan_inapplicable_requirement_ids` (one rule at the three binding sites, agreement test passes), `frozen_requirements` (unchanged outcome when no violated negative has a same-text entity: `test_a_plan_without_a_violated_negative_freezes_every_row_applicable`), `edit_e2e_service` (the only caller of `edit_entry=True`). The regression exposure is the global reach of D1.

### Checks run (e6c8b4cb bytes, all through `test_slot.py`, `-n 2`, private basetemp under `.tmp/review-a2/`)

| Check | Result |
|---|---|
| Slice 1: `test_ledger_fold`, `_carrier`, `_classes`, `_marker`, `test_planner_flag_replay`, `test_planner_binding` (+`_invariants`, `_live_fix`), `test_edit_e2e_service`, `test_requirement_ledger`, `test_requirement_reconciliation`, `test_observation_audit`, `_not_applicable`, `_verify`, `test_support_assembly`, `test_visual_composition` | 565 passed (98 s) |
| Slice 2: `test_requirement_planner`, `_pins`, `_runtime`, `test_auto_reference_synthesis`, `_off_golden`, `test_correction_jobs_api`, `test_correction_pipeline` (+`_validation`), `test_reviewed_authorizations` (+`_bindings`), `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_audit_plan` (+`_count`), `test_planner_wf_fix`, `test_r3_e2e_edit_driver`, `test_generation_correction_adapter` | 1707 passed (1106 s, 1 warning) |
| Hypothesis `--hypothesis-profile=explore` on `test_ledger_fold_classes`, `_carrier`, `test_planner_binding_invariants` | 156 passed |
| Probes `probe1.py`, `probe2.py` (CPU, no model) | D1, D2 reproduced |
| Mutants (scratch copy, three fold files, `-x`): M1 `_order_has_carrier` always True; M2 residue check off; M3 `edit_entry` check off | all 3 KILLED |

Not rerun by design: the configs sweep and full regression (the PM's sweep is PARTIAL by its own record, covered by the batch merge test and CI). Of the 301 test files that import a changed module I ran the 36 above; the other importers are `not_run` here. Ruff/mypy: `not_run` (the author ran them once, no concrete suspicion). Live V22 behaviour, a real post-edit verifier on a real candidate, and the Images Edit HTTP route against a live service: `not_run`.

### Configuration audit rows (0.16)

Accepted as protocol-bound: `_order_has_carrier`, `_only_command_words_remain` (no profile value, no word list), `edit_entry` (keyword default False), `edit-v1` literal, `isalnum` test. `replaced_entity_ids` is classed protocol-bound but is a behaviour with a global scope and a text-equality identity: classify it `defect` until D1 is fixed.

### Scratch (delta review)

`.tmp/review-a2/` removed at handoff.

---

## Delta re-review 2 (fix round 2, HEAD 37ed1d7e on ecfc821a; section 0.17 only)

**Verdict: FAIL** (one new P2, E1). D1, D2, D3 are fixed as classes; E1 is a sibling of D1 that the round-2 rewrite introduced.

Step 0: unknowns (1) D1/D2/D3 fixed as classes? (2) worker point 1 (generation job, flagged negative) reachable without a model error? (3) worker point 2 (EDIT9 incoming-only replace rule): two removals / cross-segment? (4) regressions. Plan: read `git diff ecfc821a..HEAD -- src`; ledger/plan probes on a scratch copy; delta test slices through `test_slot.py`; explore; at most 3 mutants. Finish line: PASS/FAIL with probes.

### Finding E1 (P2, blocks): a flagged negative that spans two entities exempts the host entity too

- Where: `src/image_correction/requirement_reconciliation.py:118-155` (`replaced_entity_ids`, the `taken` set at line 138, and `plan_replaced_entity_ids`). Root cause: `taken` collects ALL `depends_on` ids of a VIOLATED edit negative, and any SATISFIED entity in `taken` is exempted. Round 1's text equality exempted at most same-text entities; round 2's dependency rule has no limit on how many entities one negative can depend on.
- Probe (edit job, ledger plus plan level, reproduced): prompt "Remove the hat on the cat." Rows: entity "the hat" (object_remove), entity "the cat" (layout), flagged negative "the hat on the cat", flagged event "Remove" (depends on the hat), relation "on" (depends on hat and cat). Observed: the negative depends on [hat, cat]; `plan_replaced_entity_ids` = {the cat, the hat}; `preservation_goals` = ('on',); the frozen requirements mark the cat `applicable=False` and the hat `applicable=False`. Expected: only the removed object ("the hat") is exempt; the host "the cat" stays preserved and mandatory.
- Impact (downstream path reasoned, not run on a real candidate): an edit that also deletes or replaces the cat can still satisfy the negative "the hat on the cat" and be attested, because the cat is neither preserved nor checked after the edit. No planner error is needed: the planner is told to flag this negative and to declare its dependencies.
- Minimal fix: exempt only an entity that is the negative's single entity dependency, or the one whose span equals or is contained in the negative's span and is the event's object (the event's own `object_remove`/`object_replace` target). When the negative depends on more than one entity and none is singled out, exempt none (fail closed; a faithful removal goes to review). Add a tracked test for a negative spanning two entities, asserting the host stays in the preserve list and in `frozen_requirements`.
- Bug class: over-broad exemption from preservation (sibling forms: D1 same-text entity, G2 mis-flag below). Sweep needed over every reader of the shared rule (`observation_audit.preservation_goals`, `auto_reference_synthesis._preserve_list`, `support_assembly.frozen_requirements`, the `correction_pipeline` input validator, `visual_composition` binding, `reviewed_authorizations`); they all call the one function, so fixing it fixes the class.

### Other findings (nonblocking)

- P3: when the replaced entity is mis-tagged `layout` (T3) or has no change kind (T5), the EDIT9 incoming-only rule does not apply and the replace event is dropped with the cup replacement order lost. Needs a tagging error or an omitted optional tag; joins the planner-error class (T-FOLD-RISKS). The test `test_a_wrongly_flagged_depicted_action_is_dropped_current_behaviour_not_acceptance` pins the open state honestly.
- P3: mutant ME survived (see below). No test pins that a replace event linked to a non-add entity must not use the incoming-only rule.

### The worker's two open points

1. Generation job with a flagged negative (reachable without a model error?). No. G1 (unflagged negative, as "A dog on a sofa. No dog on the floor." gives): the change-kind gate refuses an edit bound to an unflagged negative, so nothing is exempted. G2 (negative flagged by mistake): the entity is exempted, which needs a planner mis-flag, so it joins B-F2 / T-FOLD-RISKS and is not a standalone P2. Note E1 shows the same over-exemption with a correct flag on an edit job, so the fix belongs in `replaced_entity_ids`, not in a job-kind marker.
2. EDIT9 incoming-only rule. Sound for the asked shapes. Two removals plus one replace with only one removal negative (T1): the replace event stays (fail closed). With a negative for each removal (T2): both fold, correct. Cross-segment (T4): the segment-1 replace folds with its own negative; the segment-2 "Remove" event (hat, no negative) stays. The only holes are T3/T5 (P3 above).

### Class verdicts for D1, D2, D3

- D1 (text-equality exemption): fixed for same-text entities (P1b-style two-cups and the generation same-text cases no longer exempt by text). The sibling E1 remains, so the class is not closed.
- D2 (event dropped without its own carrier): fixed. The "remove" event without its own negative now stays (C1 re-probe).
- D3: wording changed to "open, handled by T-FOLD-RISKS"; the pin test is renamed. Accepted as a documented open item.
- Regression in the changed lines: none found. The equal-span link is edit-job only (`edit_job=edit_instruction`); other jobs keep their bytes and the fold-off digest pin `test_auto_reference_off_golden.py` passes.

### Checks run (HEAD 37ed1d7e bytes)

| Slice | Result |
|---|---|
| A: fold (4 files), planner flag/binding, edit_e2e, requirement_ledger/reconciliation, observation_*, support_assembly, visual_composition, auto_reference_off_golden, auto_reference_synthesis | 671 passed (154 s) |
| Hypothesis `--hypothesis-profile=explore`: fold (4 files), planner_binding_invariants, requirement_reconciliation | 237 passed (104 s) |
| B1: correction_jobs_api, audit_plan (+count), planner_wf_fix, result_gate, json_depth, object_fit_config, call_limit_null, r3_e2e_edit_driver, generation_correction_adapter | 1132 passed (328 s) |
| B2: requirement_planner, config_key_effect, evidence_hash_scopes, requirement_pins | 177 passed (740 s) |
| C: correction_pipeline (+validation), reviewed_authorizations (+bindings), requirement_runtime | 314 passed (40 s) |

Deviation: B2 ran 740 s and was moved to the background by the harness (the test slot queue was long because other agents held slots); all other slices ran in the foreground under 9 minutes.

Mutants (scratch copy, carrier and fold files, `-x`): MB outgoing coverage `all` to `any`: KILLED. MD a satisfied negative also exempts: KILLED. ME incoming-only guard `if not entities or any(change_kind is not OBJECT_ADD)` reduced to `if not entities:`: SURVIVED (92 passed), the P3 test gap above.

`not_run`: the configs sweep and the rest of the importers of the changed modules; Ruff and mypy (the author ran them once, no concrete suspicion); live V22 planner behaviour; a real post-edit verifier on a real candidate; the Images Edit HTTP route against a live service; re-reconciling stored old plans.

### Configuration audit rows (0.17)

`_order_has_carrier`, `_only_command_words_remain`, `edit_entry`, `edit-v1`, the `edit_job` link flag: protocol-bound. `replaced_entity_ids` / `plan_replaced_entity_ids`: `defect` until E1 is fixed.

### Scratch

`.tmp/review-a3/` removed at handoff; no process of mine is running.
