> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-REMOVE: automatic REMOVE-k of a counted surplus (decision 295 F2, 298d)

## Task brief

- **Task name:** R3-COUNT-REMOVE
- **Responsible role:** `opus-count-remove`, implementer
- **Task difficulty and assigned model:** high risk (widens edit authorization: a k-subset plural approval); Claude Code, Claude Opus 5.5 (`claude-opus-5-5`)
- **Reasoning effort and reason:** high (set by the brief).
- **Preloaded skills:** none loaded (config-audit, handoff-report available).
- **Objective:** F2: a typed exact surplus of k on a ledger-bound entity (I1, I3) triggers SAM instances, a VLM pick of exactly k, a bounded automatic plural approval, one union-mask removal edit and an F1 re-verify; edit-flow numeric remove field.
- **Requirements:** R-050, R-073, R-195, R-246, R-218, R-248.
- **Decisions:** 295 (F2), 298d, 282, 278, 148 (G29), 185/186/191, 130.
- **Base:** `65e41963` (worktree `.tmp/worktrees/r3-count-remove`, branch `r3-count-remove-20261013`).
- **Constraints:** worktree only; no `.git` writes; CPU only; labelled doubles; no change to the count-reading logic of `count_observation.py`/`observation_audit.py` (R3-COUNT-READING).

### Research required before code

Project-owned code only (no new external API): the SAM 3 path is unchanged (`Sam3Model` adapter, `max_candidates` retrieval already used by ALL regions); the VLM call reuses `QwenClient.request_validated`. Questions answered from installed project source: Research evidence below.

### Configuration impact

- New `correction.review.automatic_count_removal` (`AutomaticCountRemovalSettings`, `config.py`): `enabled` (StrictBool), `request_timeout_seconds` (selection-call cap, strict number in (0, 600], profiles 120.0, further capped by the job deadline), `max_schema_repairs` (0..1, profiles 1: `request_validated` spends at most one repair). Automatic review mode only; enabled also needs `observation_first_v1` and no Claude audit role; absent = F2 off (today's G29 for every plural region). Every key explicit when present; a missing key is refused, never defaulted.
- Constraint: a count region refuses when `strategy.mask_dilation_px != 0` (`count_removal_dilation_forbidden`, safety-bound); every shipped profile uses 0.
- Profiles: declared enabled in every shipped automatic profile (`configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`, `configs/evaluation/r3-gen-8gb*.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/r1-white-mug-e2e.example.yaml`); documented in `configs/README.md`. Their config digests change (stale list).
- Reused, unchanged: `correction.support_preview.max_plural_candidates` (SAM instance bound), SAM provenance/timeouts, editor route chain, `execution.max_extra_vlm_calls`/request policy, job deadline.
- No model, device, path, worker or lifecycle setting changes: the selection call runs on the configured auditor VLM client inside its existing service/client context.

## Fail-closed allowlist invariant (F2)

An automatic plural approval of a `count` region is minted only if ALL hold, else the job refuses (G29 `automatic_count_removal_*`) before any editor call:
1. F2 enabled; the region is the plan's only `count` region, EXISTING, one target entity, owned by exactly one REMOVE edit that has no other region; plan schema `0.7`.
2. k = `selection_count` (1..COUNT_VALUE_MAX) is backed by the application: T1 (COUNT requirement: app-read exact total N via the decision-278 grammar on a bound ledger entity, SAM query is that noun, `observe_count(text, EXACT, N, M)` typed SURPLUS with delta k) or T2 (other non-NEGATIVE requirement: `application_count(text) == k < M`). Never from a reply's number alone; never at_least/at_most/relative/unquantified/negative.
3. SAM gives M <= `max_plural_candidates` detected candidates; the VLM selection reports `visible_count == M`, exactly k unique labels, all in the SAM set.
4. The approval binds the region, all M ids + SAM response digest (unchanged rule), the selected k ids, their mask digests, the union digest, the request digest, the requirement id and the selection-evidence digest; support assembly re-derives every one, unions only the k masks, refuses any overlap with a kept instance and any route without `native_mask` transport.
Everything else (ALL regions, other plural cases) keeps G29.

## Pre-mortem mapping (F2 items -> attempt-1 tracked tests)

| Pre-mortem item | Handling | Tracked test (file::name) |
|---|---|---|
| 2.1 / risk 2 bound instance deleted | keep requirements passed to the selection call; selection must avoid them; app cannot judge attributes: VLM unknown/ambiguous -> refuse | `test_count_removal.py::test_selection_prompt_lists_keep_requirements`, `::test_selection_unknown_refuses` |
| 2.2 / risk 3 set changed after approval | approval binds ids + per-mask + union digests; assembly re-checks | `test_count_removal_support.py::test_a_tampered_selection_never_edits`, `::test_a_selection_naming_no_frozen_instance_is_refused_at_construction`, `test_count_removal.py::test_binding_refuses_a_changed_set_selection_or_mask` |
| 2.3 stale count | k re-derived at mint from this job's SAM preview of its own source; observed = SAM M confirmed by fresh VLM `visible_count` | `test_count_removal.py::test_visible_count_mismatch_refuses` |
| 2.4 / risk 7 merged SAM mask | visible == M required; union must not overlap kept masks | `::test_visible_count_mismatch_refuses`, `::test_overlap_with_kept_instance_refuses`, `test_count_removal_support.py::test_operator_refuses_overlap_untyped_trigger_and_a_missing_result` |
| 2.5 replay across job/entity | approval inside the job/plan/config-bound authorization; request digest + requirement id bound | `test_count_removal_support.py::test_a_selection_bound_to_another_plan_never_edits` |
| 2.6 / risk 6 enhanced prompt | trigger reads only the trusted ledger (original prompt) texts | `test_count_removal.py::test_trigger_reads_ledger_text_only` |
| 2.7 unquantified / negative / total-as-count | T1 exact grammar only; T2 closed `<verb> <numeral> [of [the]] <target>` grammar, excludes NEGATIVE/COUNT; no numeral -> no remove_count offered | `test_count_removal.py::test_trigger_refuses_unquantified_negative_lenient`, `::test_t2_refuses_every_other_wording`, `::test_t2_grammar_is_a_closed_allowlist_property`, `::test_remove_count_is_offered_only_for_a_readable_non_negative_number` |
| 4.1 / risk 9 ADD + REMOVE | counted removal skips the placement call; a count plan in a placement job is G29 (operator l.1575-1583, code reading); 0.6 editor_placed plans cannot carry a count region | `test_count_removal.py::test_service_audit_offers_remove_count_and_assembles_a_count_plan`, `test_audit_plan_count.py::test_a_count_selection_requires_schema_07` |
| 4.2 edit rounds | rounds reuse the same approved union mask; no new instance enters | documented (no new code path) |
| 4.4 deterministic_composite | unchanged composite rules on the union mask; F2 adds no reinsertion; dilation refused | `test_count_removal_support.py::test_a_dilated_composite_mask_refuses` |
| 4.5 fallback | mask-free/hint routes refuse by name in preflight | `test_count_removal_support.py::test_a_route_without_a_native_mask_refuses_by_name` |
| 5.2 budget | selection call capped by config timeout, deadline, at most one repair | `test_count_removal.py::test_selection_deadline_refuses`, `::test_service_selection_spends_one_bounded_call_and_keeps_the_reply`, `::test_selection_broken_reply_without_repair_budget_refuses` |
| 5.3/5.4 cancel/resume | existing mint gates (cancel, deadline, idempotent auth reuse) run before/after selection | existing operator tests; no new test (`not_run`) |
| risk 10 malformed replies | strict parser, bounded depth via client | `test_count_removal.py::test_parse_rejects_malformed`, `::test_parse_never_accepts_anything_but_k_labels_property` |
| Hypothesis (brief) | approval set == selected k; nothing outside edited | `test_count_removal.py::test_approval_is_exactly_k_and_edits_nothing_outside_property`, `test_count_removal_support.py::test_assembly_edits_only_the_approved_k_property` |
| G29 elsewhere | ALL and every other plural case unchanged; off switch / no selector -> G29 | `test_count_removal_support.py::test_the_mint_refuses_a_count_region_unless_switched_on_with_a_selector`, `::test_operator_refuses_every_unbound_selection_at_g29` |

## Progress log

- Session 1 read: CLAUDE.md, brief, F2 plan (R3_COUNT_FIX_TASK Handoff a1 and a2-a4 invariants), pre-mortem (whole), N087, EDITOR_VLM_RULES, AGENT_TASK_TEMPLATE, LESSONS digest, `count_observation.py` (whole).
- Code read: `correction_review_operator.register_automatic_plan` (l.1349-1650: G29 at l.1484 refuses every `selection: all` region that is not an ADD host; plural approval = every SAM preview candidate); `support_assembly._resolve_regions` (l.806-1018: plural approval set must equal every SAM candidate, `select_candidate_masks(selection="all")` unions them); `observation_audit` edit schema/parse/assemble (l.107-759: `existing_object` + `remove` builds an `existing` region with `selection: "all"`, no count field; plan schema 0.5).
- Session 2 read: `audit_plan` (RegionProposal/EditOperation validators, schema 0.5/0.6 rules, model-facing schema drops 0.6 items), `audit_service._audit_observation_first`/`replan_placement`/`_place_missing_objects` (call mechanics: `client.request_validated`, repairs, budgets), `correction_production` wiring (`automatic_authorizer` -> `register_automatic_plan`; auditor = `runtime.requirement_runtime.auditor`), `support_preview.create_support_preview` (limit flag only for ALL), `SamCandidate` (id, box, area, mask sha), `SupportAssemblyEvidence` + `_EvidenceWire`, `candidate_coordinator._count_attested` (F4; REMOVE does not introduce content), `observation_verify` F1 count item shape (conditional revision bump pattern).
- **Draft design (session 2, not yet coded):**
  - D1 plan: schema `0.7` (app-assembled only) adds `RegionSelection.COUNT` + `RegionProposal.selection_count` (None-excluded, old bytes unchanged); a count region is EXISTING, owned by exactly one REMOVE edit with that single region; model-facing schema drops both (audit prompts byte-identical).
  - D2 edit wire: conditional `remove_count` (int or `none`) only for violated requirements whose text has an app count (`application_count`) and only when F2 is enabled; then the edit call uses `OBSERVATION_AUDIT_V02` (verdict call stays V01). Integer only with `existing_object` + `remove`.
  - D3 assembly: count proposal -> count region; T2 (no exact grammar total) needs `application_count(text) == k`, else needs_human.
  - D4 authorization: G29 unchanged for ALL; COUNT regions only with F2 on. After SAM: M candidates; T1 (COUNT, `exact_count_total` N, `observe_count(text, EXACT, N, M)` typed SURPLUS with delta == k) or T2 (`application_count == k < M`); VLM selection call (injected selector, uses auditor client) returns visible count + k ids; app requires visible == M, |ids| == k, ids ⊂ SAM ids. Approval binds ids, selected mask digests, union digest, request digest, requirement id, selection-evidence digest.
  - D5 assembly checks the subset binding and unions only the approved masks; mask-free routes refuse by name.
  - D6 config: `correction.review.automatic_count_removal` {enabled, request_timeout_seconds, max_schema_repairs}, set explicitly in shipped profiles (decision 295 default on).
- Session 3 checks: `LAYOUT_CHANGING_OPERATIONS` = {interaction, reshape_pose, relation} (no REMOVE: envelope rules never apply); `payload_edit_facts` reads kinds only (selection-neutral); `masks_overlap`/`combine_masks` exist in `masking.py`; `build_edit_support` keeps the visible union undilated; `route_ineligibility` (deterministic_composite.py) is shared by coordinator/operator/preflight, threading a new flag through the coordinator's stored job facts is out of proportion, so the count route refusal lives in `support_assembly._preflight` (runs at mint for every route and at edit) - limitation: a mask-hint primary route refuses (G34) instead of being skipped.
- **Final design (session 3, supersedes the draft where they differ):**
  - Plan `0.7`: `RegionSelection.COUNT` + `RegionProposal.selection_count` (int 1..COUNT_VALUE_MAX, required iff COUNT, excluded when None). COUNT region: EXISTING, no selector box, exactly one target entity, owned by exactly one REMOVE edit whose only region it is; at most one COUNT region per plan; a COUNT region requires `0.7`, `0.7` requires a COUNT region; model-facing schema drops `count`, `selection_count`, `0.7`. `audit_plan.PLURAL_SELECTIONS = {ALL, COUNT}` drives SAM retrieval/limits/frozen-preview rules; G29 stays on ALL only.
  - Edit wire (only when F2 enabled and at least one violated non-NEGATIVE requirement has `application_count(text)`): that item gets `remove_count` (int 1..999 or `"none"`) and the edit call revision becomes `OBSERVATION_AUDIT_EDIT_V02` (verdict call unchanged). An integer is valid only with `existing_object` + `remove`. Assembly: proposal with remove_count k -> its own entity/region `region_count_{index}` (selection count, selection_count k), never merged into the shared target slot.
  - Trigger (authorization, after SAM with M candidates; all must hold, else G29 refusal code `automatic_count_removal_*`):
    - T1 COUNT requirement: N = `exact_count_total(text, bound ENTITY texts via depends_on, entity names)` (I1, I3) and `trusted_count(text, region.sam_text) == N` (SAM query is the counted noun); `observe_count(text, EXACT, N, M)` typed, SURPLUS, delta == k.
    - T2 non-COUNT, non-NEGATIVE requirement (edit flow "remove one of the cups"): `application_count(text) == k` and 1 <= k < M (k == M is all-instance removal: G29 stays).
    - VLM selection call `COUNT_REMOVAL_SELECT_V01` (auditor client, budgeted by `max_extra_vlm_calls`, raw replies persisted under `vlm/`): input SOURCE + candidate list (id label, 0..1000 int box) + k + keep requirements (ATTRIBUTE/RELATION/IDENTITY/EVENT texts of the ledger); output `visible_count` (int or "unknown") and `remove` (list of labels). App requires visible == M (merged/missed SAM instance, 2.4), |remove| == k, unique, subset of labels.
  - Approval: `PluralCandidateApproval` + optional (excluded when None) `count_selection`: requirement_id, selection_count k, selected_candidate_ids (sorted), selected_mask_sha256s, union_mask_sha256, request_sha256, selection_evidence_sha256. Support assembly: full SAM set still equals candidate_ids; selected subset, per-mask digests, union digest re-checked; only selected masks unioned; union must not overlap any kept candidate mask (`count_removal_kept_instance_overlap`); route must have `native_mask` transport (`count_removal_mask_unsupported`).
  - Config: `correction.review.automatic_count_removal` {enabled, request_timeout_seconds, max_schema_repairs}; automatic mode only; shipped automatic profiles declare it enabled (decision 295).
- **Next:** write Configuration impact, invariant, pre-mortem mapping below; then code D1 (audit_plan), D2 (observation_audit), selection module `count_removal.py`, auditor method, operator wiring, approval + support assembly, config, tests.
- Session 4 (done, untested):
  - Config impact, invariant, pre-mortem mapping written above.
  - D1 `audit_plan.py`: `COUNT_SELECTION_SCHEMA_VERSION` "0.7", `RegionSelection.COUNT`, `PLURAL_SELECTIONS`, `RegionProposal.selection_count` (strict int 1..999, excluded when None, required iff COUNT; COUNT = one target, no selector box), `_validate_count_regions` (0.7 iff count region; AuditPlan only; one per plan; sole region of its own REMOVE edit, same targets, no references; one non-NEGATIVE requirement). Model schema drops COUNT + selection_count: verified byte-identical to base (probe, `not_run` again).
  - Decision: no context permission flag (unlike `editor_placed_permitted`): 19 context constructions; permission is enforced at automatic authorization (F2 on) and support assembly (count approval required); reviewed path refuses. PM decision pending user review.
  - D2 `observation_audit.py`: `COUNT_REMOVAL_EDIT_REVISION`, `NO_REMOVE_COUNT`, `_REMOVE_COUNT_TEXT` (appended only when offered), `EditProposal.remove_count`, `remove_count_offered` (lazy import of `application_count`, cycle), `edit_schema`/`render_edit_prompt`/`parse_edit_proposals` `count_removal` kwarg, `_remove_count` strict parser, assembly `_append_count_removal` (`entity_count_{i}`, `region_count_{i}`, schema 0.7); >1 counted removal or counted + accepted placement -> review.
  - `audit_service.py`: `count_removal: CountRemovalLimits | None` ctor arg (observation-first only; class still to define in `count_removal.py` and import), flag threaded into edit call; placement call skipped when a counted removal exists (no placement evidence carrying a proposal without `remove_count`).
  - T2 extra guard: refuse when `trusted_count(text, sam_text, entity_names)` is not None (the numeral is a total of the target, not a removal count, e.g. "5 apples").
  - Open: resume consistency (existing auth record of route 0 vs fresh selection for a later route) - check stored evidence reuse.
- **Next:** `count_removal.py` (limits, trigger T1/T2, selection prompt/schema/parse, digests), `QwenAuditService.select_count_removal`, operator wiring after preview, approval `count_selection`, support assembly, preview/reviewed paths, config, wiring, tests.
- Session 5 design notes (pre-code):
  - Resume: the preview and selection re-run on each `register_automatic_plan` call (as the preview already does); each route record binds its own preview + selection, so routes may remove different k-subsets, each re-verified by F1. Documented limitation, no extra code.
  - Selector seam: `register_automatic_plan(..., count_selector=None)`; production passes `auditor.select_count_removal` (auditor from `runtime.requirement_runtime`, `correction_production._automatic_authorization` l.621); source attachment built as in `correction_production` l.792-806 (AuditInvocation pattern).
  - Assembly: `_preflight` count region needs `MaskTransport.NATIVE_MASK` (`count_removal_mask_unsupported`, UNSUPPORTED -> G34); plural/preview rules use `PLURAL_SELECTIONS`; `_resolve_regions` unions only approved masks.
- Session 6 (code):
  - Done: `count_removal.py` (`CountRemovalLimits` timeout 0<t<=600, repairs 0..1 = client's single repair, mirrors PlacementLimits; `removal_task(plan, region_id, candidates, width, height)` T1/T2 + VIOLATED status + labels c1..cM + 0..1000 boxes + keep list + `request_sha256` over payload+label/id/mask digest; `selection_schema`/`render_selection_prompt` (stage audit_plan, `COUNT_REMOVAL_SELECT_V01`); `parse_selection` strict wire (structural -> repairable ValidationError; semantic -> `CountSelectionOutcome.refusal`); `bind_selection` (mask digests re-validated, union, kept-overlap refusal)).
  - Decided: config key `max_schema_repairs` bound 0..1 (not 0..3: `request_validated` spends at most one repair). Count region + `strategy.mask_dilation_px != 0` refuses (`count_removal_dilation_forbidden`, safety-bound: a band could reach a kept instance; every shipped profile uses 0). T2 negation residual: relies on the ledger NEGATIVE kind + a VIOLATED verdict (a "don't remove one cup" item is satisfied in SOURCE, so no proposal).
  - Approval model: `CountSelectionApproval` PreviewModel defined in `support_preview` (count_removal must not import it); operator builds it from `CountSelectionBinding`; assembly re-runs `removal_task` + `bind_selection` on the frozen response and compares.
  - Next: `QwenAuditService.select_count_removal` (+ `count-removal` raw namespace), approval field, operator, assembly, preview l.523, reviewed refusal, `_sam_work_item`, config, wiring, tests.
- Session 7 (code done; ruff check + mypy clean on 9 changed modules, no tests run yet):
  - `audit_service.select_count_removal` (namespace `count-removal-<uuid hex>`, raw replies persisted, refusals `count_removal_deadline_exceeded|reply_invalid|selection_failed`).
  - `support_preview.CountSelectionApproval` + `PluralCandidateApproval.count_selection` (excluded when None; proper subset; no envelope); limit check uses `PLURAL_SELECTIONS`.
  - `support_assembly`: `_preflight` count -> native mask + no dilation; `_sam_work_item` plural via `PLURAL_SELECTIONS`; `_resolve_regions` requires `count_selection` iff COUNT (`count_selection_approval_mismatch`), `_count_selection_problem` re-derives task/binding on the frozen response (`count_selection_request|requirement|mask|union_mismatch`, CountRemovalError codes), unions only selected masks.
  - Operator: `CountSelector = Callable[[task, ledger, deadline_s], (outcome, evidence_sha)]`; `register_automatic_plan(count_selector=None)`; COUNT without enabled settings/selector or in a placement job -> G29 `automatic_plural_approval_unavailable`; selection refusals -> G29 `automatic_<code>`; human review (`register_human_reviewed_plan` non-automatic) refuses COUNT/count_selection; `reviewed_authorizations._validate_support_evidence` requires preview for PLURAL_SELECTIONS and AUTOMATIC_REVIEWER_ID for count.
  - Config: `AutomaticCountRemovalSettings` {enabled, request_timeout_seconds (0,600], max_schema_repairs 0..1}; `CorrectionReviewSettings.automatic_count_removal` (automatic mode only); `RuntimeSettings.validate_count_removal`: enabled needs `observation_first_v1` and no Claude audit role.
  - Wiring: `requirement_runtime._count_removal_limits` -> `QwenAuditService(count_removal=...)`; `correction_production._automatic_authorization(..., requirement_runtime)` + `_count_selector` closure (SOURCE artifact, `_planning_request`, bundle ledger).
  - Left qwen_client `_KNOWN_SCHEMA_LOCATION_PARTS` unchanged (unknown parts redact to `<field>`; repair hint only).
  - Next: profiles (7 automatic: dev, linux-h200, services/correction, evaluation r3-gen-8gb(+correction), r1-gemini-planner-e2e, r1-white-mug-e2e) + configs/README; tests; mutants; docs; write-up; scratch cleanup.
- Session 9:
  - **Finding (reproduced, P1 wrong authorization, fixed):** T2 accepted any text whose single numeral equalled k ("Keep 1 cup only", M=3 -> remove 1, 2 left). Bug class: a numeral stating a total read as a removal count. Fix: `count_removal._removal_phrase` closed grammar `<verb> <numeral> [of [the]] <target>` (verbs remove/delete/erase/take away/take out/get rid of; NFKC+casefold). Sweep: "make it 1 cups", "leave one of", "all but one of", wider noun phrase, trailing words, foreign numeral, all refuse (tests + Hypothesis closed-allowlist property). T1 already uses the decision-278 attested total.
  - **PM decision pending user review:** T2 is English-only with a closed verb list; other wording or languages refuse (fail closed); "make it 5 apples" removes only via T1 (planner extracts COUNT "5 apples" + ENTITY "apples").
  - `test_count_removal.py`: 73 passed.
  - Profile fallout fixed in tests: human-mode helpers pop `automatic_count_removal` (6 files); protocol overrides disable it (test_config, test_config_r1_edges, test_requirement_runtime); `count_removal.py` added to the 4 hash-scope lists; 5 profile digests re-pinned in `test_auto_reference_off_golden.py`.
  - Affected-suite run (50 files, -n 2): after fixes all pass except 9 pre-existing failures that also fail on base 65e41963 (git archive copy): test_automatic_add_receipt x7 + test_plural_decision_codec deep-nesting (`get_job` missing on doubles), test_reviewed_authorization_bindings inventory (`editor_placed_permitted`; same diff on base and branch).
  - Next: `test_count_removal_support.py`, `test_audit_plan_count.py`, ruff/mypy, mutants, docs, write-up, cleanup.
- Session 10:
  - `test_count_removal_support.py` 43 passed (assembly happy/tamper/another-plan/missing/ALL-with-selection, mask transport, dilation, proper subset, Hypothesis k-subset property, operator binding + G29 table, authorization automatic-only, config default/override/invalid/missing/mode/protocol/Claude role, mint G29 gating x3). The "untyped plan reaches the selector" mint test was dropped: a mutated bundle fails the replay plan-hash check before preview; covered by the `_count_selection_approval` unit tests.
  - `test_audit_plan_count.py` 16 passed (0.7 rules, strict bounded count, selector box, own REMOVE edit, at most one, AuditPlan only, model schema, pre-0.7 bytes). Negative-requirement rule: no tracked test (needs a NEGATIVE ledger item with a REMOVE proposal); residual.
  - Required + new suites (-n 2): 374 passed. ruff format --check: "27 files already formatted"; ruff check: "All checks passed!"; mypy (CI scope `src/image_correction`): "Success: no issues found in 274 source files".
  - Mutants (`.tmp/r3-count-remove/mutants.py`, scratch copy): M0 baseline 133 passed; M1-M10 killed (M1/M2 survived first: defense in depth in `_requested_k`; fixed with pinned Hypothesis examples + "remove one of the red cups" refusal, replayed killed).
  - Next: docs (contracts/AUDIT_PLAN.md 0.7, prompts/README V02 edit + COUNT_REMOVAL_SELECT_V01, N075 G29 row, N087 F2 status, implementation-notes), final write-up sections, cleanup.
- Session 8: profiles + configs/README done (all 7 load); ruff check/format + mypy clean on src. Wrote `tests/unit/test_count_removal.py` (trigger T1/T2, parse, bind, limits, service selection, 2 Hypothesis properties; fixtures via `make_ledger` + `assemble_audit_plan`, 8x8 column masks). Next: run it, then `test_count_removal_support.py` (assembly/operator/authorization/config), required suites, mutants, docs, write-up, cleanup.
- Session 11: docs (AUDIT_PLAN 0.7, prompts/README rows, N075 G29 exception, N087 F2 section + summary pointer, note index); write-up below; scratch removed.

## Attempt 2 (fix list: Gemini F-01/F-03, Opus F1/F2/F4-F7; F3/F-02 planned)

- Progress (session A2-1): reviews read; recall searched (no 301d entry indexed).
- **F-01 design: (a) refuse a mixed plan.** Reason: the only pass machinery (`reference_multipass.py`, `reference_pass_execution.py`) partitions reference-bound ADD objects and retargets the pass source; reusing it for a removal pass is not bounded by existing code. A count plan is a pass-shaped unit (exactly one REMOVE edit, one `count` region, nothing else) that 301d can schedule later. Before F2 the same mixed plan already failed (the plain remove edit is an ALL region: G29), so (a) is no regression.
  - Planned changes: `observation_audit` (counted + any other violated item -> review), `audit_plan._validate_count_regions` (count plan has exactly one edit and one region), `support_assembly._preflight` defense (`count_removal_mixed_edit`).
- F1 plan: keep list adds ENTITY and other COUNT items, excluding the counted item, its bound ENTITY items and ENTITY items equal to the SAM target.

### A2 fixes and class sweeps

| Finding | Fix | Bug class and sibling sweep | Tracked tests |
|---|---|---|---|
| Gemini F-01 (P1) mixed plan shares the native mask | design (a), three layers: `observation_audit` (counted + any other violated item -> review), `audit_plan._validate_count_regions` (count plan = exactly one edit + one region), `support_assembly._preflight` (`count_removal_mixed_edit`, before references and every union) | class: a count region's mask unioned with another region. Swept: native-mask union and the two other region unions in `support_assembly` (all after `_preflight`, so they reduce to the one count region); `reference_pass` (selects ADD edits with references; the count edit has none); relation envelopes (a relation item is another violated item -> review); placement (counted + accepted ADD has >= 2 violated items -> review; placement job -> G29) | `test_count_removal.py::test_a_counted_removal_beside_another_edit_goes_to_review` (x3), `test_audit_plan_count.py::test_a_count_removal_runs_alone`, `test_count_removal_support.py::test_a_mixed_count_plan_never_reaches_the_editor` (x2), property `test_assembly_edits_only_the_approved_k_property` now draws mixed plans (never READY) and checks every pixel outside the union is unedited |
| Opus F1 (P2) keep list misses ENTITY/COUNT | `KEEP_REQUIREMENT_KINDS` adds ENTITY, COUNT; `removal_task` drops only the counted item and ENTITY items naming the target (`depends_on` of the counted item, or NFKC-casefold equal to the SAM text) | class: an instance another mandatory item needs is not kept. All 8 `RequirementKind` values reviewed: 6 instance kinds kept; GLOBAL (scene-wide) and NEGATIVE (absence) name no instance | `test_count_removal.py::test_every_other_mandatory_requirement_is_kept` (x6), `::test_target_entities_are_not_kept_but_a_casefold_twin_is_the_target` |
| Opus F2 (P2) T2 has no final re-check | `reviewed_placement.stored_plan_has_uncounted_removal` (counted region whose edit names no COUNT item); `authorization_requires_final_count` -> True and `candidate_coordinator._count_attested` -> False for it: a T2 candidate ends `completed_unverified` at G17 and never passes. A typed M - k F1 check comes with multilingual T2 (planned, below) | class: a removal passing without its count verified. Swept: both final-count predicates (authorization bytes, coordinator attestation incl. an unrelated matched COUNT item); unreadable plans fail closed (`AttributeError` added to both except tuples); plans without a count region skip the requirement read (stand-in plans of the coordinator tests carry none) | `test_count_attestation.py::test_a_t2_counted_removal_never_passes_automatically` (x2), `::test_a_t1_counted_removal_keeps_its_ordinary_pass`, `::test_an_unreadable_removal_plan_needs_the_final_count` (x3) |
| Opus F4 (P3) resume re-spends SAM/VLM | route grant ids are computed before SAM; if every route's stored grant has this exact id the mint reuses them (no SAM preview, global approval or selection); a grant vanishing after that check -> G36 | sibling: G29 gates (switch, selector, placement job) still run before the short-circuit | `test_count_removal_support.py::test_a_resume_holding_every_route_grant_spends_no_sam_or_selection` (x2) |
| Opus F5 (P3) selection call budget | documented, not debited: no per-job primary-call budget exists; `max_extra_vlm_calls` counts repairs only (per call). The selection is one primary call like each placement call, repairs capped by `max_schema_repairs`, time by the configured timeout and the job deadline | n/a | docstring of `QwenAuditService.select_count_removal`; N087 |
| Opus F6 (P3) selector I/O escapes | `_count_selector.select` maps `AuditExecutionError`, `CorrectionJobStoreError`, `CorrectionRuntimeError`, `OSError` to `count_removal_selection_failed` | sibling: store listing, SOURCE path, request assets, auditor call all inside the mapped body | `test_count_removal_support.py::test_an_unreadable_store_or_source_is_a_named_selection_failure` (x4) |
| Opus F7 (P3) evidence artifact not checked | `select_count_removal` resolves the persisted raw reply and returns the digest only if record sha and re-hashed bytes equal it; else `count_removal_selection_failed`. Checked at the mint because support assembly is pure (no run-directory access) | sibling: missing record, missing file, changed bytes, wrong record sha | `test_count_removal.py::test_selection_evidence_must_resolve_to_the_hashed_reply` (x4) |
| Gemini F-03 (P3) untested gates | tests only | n/a | `test_audit_plan_count.py::test_a_count_removal_addresses_one_non_negative_requirement`, `test_count_removal_support.py::test_a_placement_job_never_carries_a_counted_removal` |
| Opus F3 / Gemini F-02 English-only T2 | **planned, not residual**: multilingual T2 through the R3-COUNT-READING readers after both merge; PM schedules it with COUNT-READING attempt 3, before the GPU round | n/a | n/a |

### A2 checks

- Focused (`-n 2`, test_slot, worktree root): 14 files incl. `test_evidence_hash_scopes.py`, `test_auto_reference_off_golden.py`, `test_json_depth.py`, all count suites, `test_automatic_mint.py`, `test_correction_production.py`, `test_support_assembly.py`, `test_reviewed_authorizations.py`, `test_observation_audit.py`, `test_r3_content_predicate.py`: 955 passed. `test_candidate_coordinator.py` + `test_reviewed_authorization_bindings.py` + `test_count_attestation.py`: 390 passed, 1 failed (the inventory test, `editor_placed_permitted`; also fails on HEAD `3ff95171` and base `65e41963`, re-checked on `git archive` copies).
- First run from `tests/unit` cwd gave 98 failures: 96 were the coordinator stand-in plans (no `requirements`) hitting the new helper -> fixed (skip the read without a count region); the rest were cwd artefacts, gone from the root.
- Properties once with `--hypothesis-profile=explore` (4 properties of `test_count_removal*.py`): 15 passed.
- `ruff format --check` (13 changed .py): "13 files already formatted" (after `ruff format` reformatted the 2 test files); `ruff check`: one I001 in `correction_production.py`, fixed, then "All checks passed!"; flake8: rc 0; mypy `src/image_correction`: "Success: no issues found in 274 source files".
- Mutants (scratch copy, focused tests): A0 baseline 236 passed; killed all 11: A1 helper never sees T2, A2 unrelated COUNT attests T2, A3 authorization predicate ignores T2, A4 audit lets one more edit ride, A5 validator admits mixed, A6 preflight admits mixed, A7 ENTITY/COUNT not kept, A8 bound target entity kept, A9 resume spends SAM, A10 F6 except narrowed, A11 F7 bytes not re-hashed. M0-M10 not replayed (their target lines unchanged).
- not_run: live SAM/VLM/editor/GPU and paid calls (out of brief; all doubles labelled); full suite (Ubuntu CI is canonical); the pre-existing inventory failure (out of scope).

### A2 stale evidence (adds to the list below)

Plan validation (mixed count plans now refused); G17 behaviour for T2 candidates; selection request payload (keep list adds ENTITY/COUNT texts) so `request_sha256` changes for plans with such items; contract AUDIT_PLAN count paragraph; N087 F2 section.

### A2 handoff

- **Current status:** attempt 2 done, uncommitted in the worktree (PM commits); awaiting delta re-review.
- **What was already done:** every listed finding fixed with its class sweep and tracked tests (table above); docs that would contradict code updated (N087 F2 section, AUDIT_PLAN count paragraph); checks above.
- **What the next agent must do:** reviewers: delta only (13 .py, N087, AUDIT_PLAN, this file). PM: implementation-notes entry, schedule multilingual T2 + typed M - k check with COUNT-READING a3, refreeze stale evidence.
- **What must not be repeated:** mutants A0-A11 and the explore run on these bytes; the base-failure check of the inventory test; F-01 design choice (a) is settled (pass machinery is reference-specific).

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does `StrictFloat` accept an int timeout? | installed pydantic 2.13.5 (`.venv`), probe | raw | yes (int passes, `"30"` and bool refused) | experiment |
| How many repairs can one `request_validated` call spend? | `src/image_correction/qwen_client.py` (base `65e41963`) | raw | at most one structural repair; hence `max_schema_repairs` 0..1 | source-verified |
| Where does the reviewed path load the frozen preview? | `reviewed_authorizations.py` l.1864 `load_stored_preview` | raw | re-validates support evidence; count needs `AUTOMATIC_REVIEWER_ID` | source-verified |
| Which plural rules use `selection: all`? | `support_assembly._resolve_regions`, `support_preview.create_support_preview`, operator G29 l.1484 | raw | replaced by `PLURAL_SELECTIONS`; G29 stays on ALL | source-verified |
| Is the model-facing audit schema unchanged? | probe vs base `audit_plan.py` | raw | byte-identical (count/0.7 dropped) | experiment |
| CI mypy scope | `pyproject.toml` `[tool.mypy] files` | raw | `src/image_correction` only | source-verified |
| SAM 3 / VLM APIs | unchanged project adapters (`Sam3Model`, `QwenClient`) | n/a | no new external call | source-verified |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| F2 on/off | `correction.review.automatic_count_removal.enabled` | StrictBool; automatic mode; observation-first; no Claude audit | 7 automatic profiles (on), `configs/README.md` | `test_count_removal_support.py::test_a_non_default_override_reaches_the_settings`, `::test_the_mint_refuses_a_count_region_unless_switched_on_with_a_selector`, `::test_the_switch_needs_automatic_mode_and_the_observation_first_qwen_audit`, `::test_the_switch_refuses_a_claude_audit_role` | configurable |
| Selection-call timeout | `...automatic_count_removal.request_timeout_seconds` | strict number (0, 600], capped by job deadline | profiles 120.0 | `::test_invalid_values_are_refused`, `::test_missing_values_are_refused_never_defaulted`, `test_count_removal.py::test_selection_deadline_refuses` | configurable (600 ceiling `MAX_REQUEST_TIMEOUT_SECONDS`: protocol-bound) |
| Selection repairs | `...automatic_count_removal.max_schema_repairs` | int 0..1 | profiles 1 | `::test_invalid_values_are_refused`, `test_count_removal.py::test_selection_broken_reply_without_repair_budget_refuses` | configurable (ceiling `MAX_SCHEMA_REPAIRS` = client's one repair: protocol-bound) |
| SAM instance bound | `correction.support_preview.max_plural_candidates` (reused) | existing | existing | existing tests | configurable (unchanged) |
| Count value range 1..999 | `COUNT_VALUE_MAX` (F1, reused) | strict int | n/a | `test_audit_plan_count.py::test_the_count_value_is_a_strict_bounded_integer` | protocol-bound |
| Plan schema `0.7`, `COUNT_REMOVAL_SELECT_V01`, `OBSERVATION_AUDIT_EDIT_V02`, labels `c1..cM`, 0..1000 boxes | code constants | wire | n/a | `test_audit_plan_count.py`, `test_count_removal.py::test_service_audit_without_f2_keeps_the_v01_edit_call` | protocol-bound |
| T2 grammar `_REMOVAL_VERBS`, `_PARTITIVES` | code constants | closed allowlist | n/a | `test_count_removal.py::test_t2_*` | safety-bound (fail-closed removal authorization; English-only now, multilingual planned with COUNT-READING a3) |
| `KEEP_REQUIREMENT_KINDS` (entity/attribute/relation/identity/event/count sent as keep list, minus the counted item and target entities; A2 F1) | code constant | closed set | n/a | `::test_selection_prompt_lists_keep_requirements`, `::test_every_other_mandatory_requirement_is_kept`, `::test_target_entities_are_not_kept_but_a_casefold_twin_is_the_target` | safety-bound |
| Count plan = one edit + one region (A2 F-01) | code refusals | audit review, plan `ValueError`, preflight `count_removal_mixed_edit` | n/a | `test_audit_plan_count.py::test_a_count_removal_runs_alone`, `test_count_removal_support.py::test_a_mixed_count_plan_never_reaches_the_editor` | safety-bound |
| Native mask required; dilation forbidden | code refusals | `count_removal_mask_unsupported`, `count_removal_dilation_forbidden` | n/a | `test_count_removal_support.py::test_a_route_without_a_native_mask_refuses_by_name`, `::test_a_dilated_composite_mask_refuses` | safety-bound |
| Model, device, workers, paths, lifecycle | unchanged (auditor VLM client, existing services) | n/a | n/a | n/a | n/a (no new value) |

No `defect` literal found in the changed path.

## Tests and mutants

- New: `test_count_removal.py` (73 passed), `test_count_removal_support.py` (43 passed), `test_audit_plan_count.py` (16 passed). Required + new suites incl. `test_evidence_hash_scopes.py`, `test_auto_reference_off_golden.py`, `test_json_depth.py` (`-n 2`, via test_slot): 374 passed, 1 warning.
- Affected suites (50 files, `-n 2`): pass except the 9 base failures (not_run below).
- Lint: `ruff format --check`: "27 files already formatted"; `ruff check`: "All checks passed!"; mypy (CI scope): "Success: no issues found in 274 source files".
- Mutants (scratch copy, focused tests): M0 baseline 133 passed; killed: M1 T2 wider phrase, M2 T2 non-numeral, M3 hint route admitted, M4 request digest unchecked, M5 union digest unchecked, M6 selection == whole set, M7 off switch ignored at mint, M8 count region in a non-AuditPlan, M9 human reviewer authorizes a count, M10 kept overlap ignored. M1/M2 first survived (defense in depth in `_requested_k`); pinned Hypothesis examples + narrower-phrase case killed them on replay.

## Stale evidence

Edit prompt family (`OBSERVATION_AUDIT_EDIT_V02` when F2 on and a numeral item exists); plan schema 0.7 artifacts; the 4 support hash-scope lists (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification` now include `count_removal.py`); G29 gate tables; the 5 pinned profile digests (`test_auto_reference_off_golden.py`); config digests of the 7 automatic profiles. Requalify in the GPU round.

## not_run

- 9 failures that also fail on base `65e41963`: `test_automatic_add_receipt` x7 and the `test_plural_decision_codec` deep-nesting test (`get_job` missing on doubles), `test_reviewed_authorization_bindings` inventory (`editor_placed_permitted`).
- Live SAM/VLM/editor/GPU runs: out of brief (CPU only); every result above uses labelled doubles.
- Full suite: worktrees never run it; Ubuntu CI of the push is canonical.
- Dropped mint test for an untyped plan reaching the selector (mutated bundle fails the replay plan hash first; covered by unit tests).
- (A1 only) Negative-requirement plan rule and the placement-job G29 gate: tracked in A2 (F-03).

## Implementation-notes draft (for the PM at integration)

R3-COUNT-REMOVE (a1): F2 REMOVE-k (295, 298d; R-050, R-073, R-195, R-218, R-246, R-248). Plan schema 0.7 `count` region; `OBSERVATION_AUDIT_EDIT_V02` `remove_count`; `COUNT_REMOVAL_SELECT_V01` VLM pick of k; minted `count_selection` approval bound to ids, mask/union/request/requirement digests; native-mask union edit; F1 re-verify. Default on in automatic profiles. Pending user review: T2 English-only closed grammar; no context permission flag (permission enforced at authorization and assembly). Residuals: a mint missing a route grant re-selects (a full resume reuses the grants, A2 F4); a mask-hint primary route refuses at G34 instead of being skipped; dilation refused for count regions. A2: a count plan runs alone (mixed plan -> review); T2 ends `completed_unverified` at G17 until the planned multilingual T2 with a typed M - k check; selection call is one primary VLM call outside `max_extra_vlm_calls`.

## Handoff

- **Current status:** a1 implementation, CPU tests, lint, mutants and docs done; awaiting review (high risk: two reviewers). Uncommitted in the worktree (PM commits).
- **What was already done:** see the sections above; 41 files changed (5 new), docs updated (AUDIT_PLAN, prompts/README, N075, N087, note index, configs/README).
- **What the next agent must do:** review the authorization chain (operator `_count_selection_approval`, `support_assembly._count_selection_problem`, `reviewed_authorizations`), the T2 grammar, and the config gate; PM: add the implementation-notes entry, refreeze stale evidence, decide the two pending items.
- **What must not be repeated:** the 9 base failures (pre-existing); the required-suite run and mutants M0-M10 on these bytes; the model-schema byte-identity probe.
