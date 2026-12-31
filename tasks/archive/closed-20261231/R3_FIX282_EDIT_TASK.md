> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282-A: editing pipeline (implementer A)

Agent `opus-fix282-edit` (Claude Opus 5.5, effort high). Worktree `r3-fix282-edit`, branch `r3-fix282-edit-20261012`, base `88ce3fad`. Plan: [R3_FIX282_PLAN](R3_FIX282_PLAN.md) rows marked A. Requirements R-050, R-195, R-030, R-165 (boundary only). Decisions 203a, 236, 273, 276, 278-282.

## User words this task implements (verbatim, from DECISIONS_INDEX 278-282)

- 278: "ko nên có giới hạn nha tại user thích số lượng nhiêu là do user ý chặn thì system thật sự ko ok".
- 280: "tui nhớ là mình kêu bạn chạy máy dev giùm flux.2 thui mà sao bạn chạy cả qwen image nữa vậy".
- 281b: "làm cả 2 cùng lúc chứ từng cái không hợp lý vì nhiều image editing làm dc mà từng cái tốn time"; 281d "Đúng rùi nha" (add 3 = 3 more); 281e "Ok nha" (VLM picks the count, then verifies); 281f "Có support nha".
- 282b: "có 2 config nha mặc định là 1 lần còn lại tuần tự"; retry missing kind alone, keep present ones: "Ok nha".
- 282c: "config là mức tối đa" (edit rounds, default 2); same-editor re-edit; separate editor fallback list, FLUX.2 only on dev.
- 282d: "ko chỉ tiếng việt anh mà đa ngôn ngữ á" (VLM reads original text + image in one call; digit cross-check over all numeral systems; final verification).
- 282e: "a nha" (ordinal: exactly 1 existing adds 1; more than 1 adds nothing; 0 goes to review).
- 282f: unquantified VLM-chosen count has no hard bound; D4-D8 fixed as the audit proposed.

## Progress log (handoff note; updated as work proceeds)

- 2026-10-12: read plan, the three audits, decisions 273-282, template, EDITOR_VLM_RULES, LESSONS digest. Read `automatic_placement.py` fully and `observation_audit.py` placement part (C2 grouping `_placement_groups` l.2997, `_bind_group` l.2731, schema/prompt/reply l.3131-3412, `validate_placement` l.3529, `finalize_placements` l.3682). Pre-mortem file not present yet (checked once).
- Research gate result: no local model card for Qwen3.5-2B or Qwen3.5-27B (`models/qwen35-2b` holds GGUF only; its metadata names base repo `Qwen/Qwen3.5-2B`, Apache-2.0, no language field; no Qwen3.5 card under `.cache`). Language coverage is undocumented locally; download/network forbidden, so it is an open question (PM fetch). N029 is local experiment evidence of 2B multilingual weakness.
- 12:07 pre-mortem arrived (`.tmp/agy-work/fix282-premortem-g/out/premortem.md`, 6 attack classes, riskiest 5). Gate 2 satisfied.
- Runtime path read: `audit_service._place_missing_objects` (one VLM call per group, evidence only for 1 group); `candidate_coordinator` loop (route = one candidate; `_eligible_routes` -> `route_window(ordered, execution.max_edit_rounds)`; placement jobs run `_routes[:1]`; automatic NOT_COMPLETED advances to next route l.1016-1024; G17 final count -> completed_unverified); `config.py:7389` couples rounds to route count; `contracts.py:87` request `max_edit_rounds` default 1 only checked at `correction_runtime.py:1846`; `reference_pass_execution.run_reference_passes` = existing route-owned sequential object passes (source chain, prior masks, pending requirements, whole verification) called from `openai_images_correction_route.py:579` and `gemini_correction_route.py:465` -> reuse for rounds and sequential mode.
- Design direction (to be written below): rounds = route-owned loop inside one route attempt (same editor), re-editing only edits whose requirements the visual report marks failed, source = previous final candidate, prior masks protected; new key `candidate_policy.fallback_service_ids`; chain = ordered + fallback; rounds decoupled from route count.
- Read: `VerificationPayload.checks` (`RequirementCheck(requirement_id, status, evidence)`, full frozen coverage), placement binder/validator (`observation_audit.py:2731-3703`), `audit_service._place_missing_objects` (l.433-562, one group -> evidence), `automatic_placement.derive_selection` (l.422-544: one group, `to_add = required_total - visible_count`, `_total_established`), `reference_pass_execution`/`reference_multipass` (pass scope = edit_ids, previous source, prior masks, pending ids, `_chain`).
- D5 finding: SAM wire already caps at 128 (`SamQuery.max_candidates le=128`, `support_assembly.py:1405` cap+1 clamped); only profile values (8) are the product cap -> set 128.
- D7 finding: `contracts.py:88` default 8; readers `auto_references.py:406`, `reference_pass_execution.py:89`, `contracts.py:213`; route refusal stays `correction_production.py:806`.
- `allow_partial_result`: full removal would change `policy_sha256` of stored records and fixture pins (`tests/fixtures/reviewed-authorization-v2-*.json`); plan: `Literal[False]` (true refused), recorded as PM decision pending.
- Research + Design written; N083 note + index row added.
- Phase 1 src done (uncommitted): `config.py` (execution rounds default 2 le=100; `fallback_service_ids` required + `route_chain`; coupling removed; candidate budget = support + rounds x max editor + cleanup; `route_window` deleted; generation correction rounds ge=1), `candidate_coordinator.py` (chain, `max_edit_rounds` field removed, `_eligible_routes` = all), `correction_review_operator.py` (`automatic_route_bound` deleted, chain), `correction_production.py` loops l.287/308/387 + `wp8_evaluation.py:789` -> chain, `contracts.py` (request rounds None ge=1, `allow_partial_result` Literal[False] exact, `max_reference_images` None + `CorrectionPolicy.reference_budget`), readers `auto_references.py:406`, `reference_pass_execution.py:89`, `support_assembly.py:1496`, `evaluation_cases.py:223`, `correction_runtime.py:1846` None-aware.
- Dev budget check: FLUX route timeout 480 -> 300 + 2x480 + 20 = 1280 <= 1400 candidate; job 240 + 1x1400 <= 4500.
- Profiles done: dev FLUX-only + `fallback_service_ids: []`; h200 fallback [] (PM pending) + sdxl `deterministic_composite`; all candidate-policy examples carry `fallback_service_ids: []`; r1-c06 rounds 1; `r1-private-flux` and `services/correction.example.yaml` candidate timeout 900 -> 1400 (rounds-2 budget 1280). All tracked runtime profiles validate (probe).
- Changed design detail: `fallback_service_ids` now `default=()` (still `exclude_if` empty). Reason: `model_dump` drops the empty list, so a required field broke every dump->validate round trip (28 tests). Absent = no fallback = fail closed; tracked profiles state it explicitly. Literal class: safety-bound.
- Qwen route budget is 1080 s, so 2 Qwen rounds need candidate >= 2480 s; dev keeps 1400 (FLUX-only, 1280 needed). Tests that put Qwen in the chain pin rounds 1 (`_three_route_payload`, native-only `_payload`).
- Tests updated (passing): editor_route_profiles, config_r1_edges (rounds/fallback/budget rewrites + new fallback cases), candidate_coordinator, correction_runtime (coordinator kwarg), correction_production/qwen_prompt_preflight/wp12 (SimpleNamespace `route_chain`), automatic_mint (route bound tests -> chain test), quantity_caps (Hypothesis chain property), native_only_routes, qwen21_routes (+ new 2479/2480 two-round floor).
- Remaining failing (batch2.log): test_config.py dev order test; test_config_preservation (h200 sdxl now composite, 5); wp8_evaluation (12, qwen admission - inspect); private_flux_evaluation (2); correction_runtime factories test (1); reviewed_authorizations pin bytes (1).
- Next after those: generation_correction_adapter/config, r1_local_routes, config_factories; D5 128; D8 comments; docs/editors.md:294; configs/README; allow_partial_result docs/eval configs; new tests (request rounds/partial/reference_budget); then phase 2 rounds.
- Batch2 failures fixed: correction_runtime factories (non-default fallback sdxl, rounds 1, `runtime.max_edit_rounds`), private_flux (dev FLUX-only), reviewed_authorizations pin (probe states the recorded policy 1/8 and rebinds evidence `policy_sha256`). Docs: editors.md:294, configs/README (dev chain, fallback, budget formula, Qwen fallback example), DATA_MODEL policy rows, N067/N068/N075 rows, `auto_references` docstring. Eval configs already `allow_partial_result: false`. Batch3 = all 176 test files naming the touched keys/profiles.
- Edit scripts must write bytes/LF (Windows `write_text` produced CRLF in 4 files; converted back).
- Phase-2 code reading (for the rounds loop): a pass is `ReferencePass(object_id, edit_ids, reference_ids, omitted)`; `support_assembly` filters plan edits/regions to `edit_ids` and refs to `reference_ids` (l.1476-1496, 1618-1687), SAM support is assembled on the original source; `correction_pipeline._run_planned` (l.989-1019) retargets the edit to `previous_source` and makes the technical support mask the union of `prior_support_masks` + this pass's mask; technical verification stays against the original source; per-pass visual verification excludes `pending_requirement_ids` (l.1348-1440), whole verification uses `whole_regions` (l.1529-1573); result validator `terminal_evidence_is_consistent` (l.391-495) binds the multipass source chain. Round k>=2 = one pass with scope = failed edits (refs = their effective refs), pending = {}, prior masks = all earlier masks, previous = round k-1 final; then `whole_verifier` over union regions. Rounds are recorded in a new flat `edit_rounds` field (not `multipass`, whose validator demands identity/whole-verification lists).
- Phase 2 written (untested at this point): `src/image_correction/edit_rounds.py` (`effective_edit_rounds`, `round_scope` allowlist = NOT_COMPLETED + reasons exactly {mandatory_visual_failure, mandatory_requirement_failed} + candidate/technical present + no resize/multipass + every violated mandatory requirement owned by a plan edit; `run_edit_rounds` loop, cancel -> `edit_rounds_cancelled`, deadline -> `edit_rounds_deadline_unavailable`, exhausted -> `edit_rounds_exhausted`, auto references -> `edit_round_scope_unsupported`; PASSED round -> `whole_verifier` over union regions + round-1 references); `CorrectionPipelineResult.edit_rounds` (max 100) + validator `edit_rounds_are_chained`; hooks after `finalize_auto_reference_result` in openai + gemini routes; coordinator persists `edit_rounds` artifacts and summary key `edit_rounds`. Tests: `tests/unit/test_fix282_edit_rounds.py` (incl. Hypothesis allowlist property). Rounds reuse `_persist_pass` (`multipass-pass-v1` schema, phase `edit_round`/`edit_round_whole`).
- Next: run the new tests + route tests (openai/gemini route tests may now take a round when a fixture yields the retryable outcome); then D5/D8 config edits after batch3; then phases 3-4.
- Phase 2 green: `test_fix282_edit_rounds.py` 15 passed; route/pipeline/coordinator/multipass files 371 passed. Batch3 **invalid** (a second pytest run reused its `--basetemp` and deleted it; stopped by PID). Rule: distinct `BT` per run.
- D5 done (11 profiles 8 -> 128 with decision-278 comment; R2-plural note, N067 row). D8 done (provisional comment in the 4 `automatic_add` profiles; R3-auto-add note). Config/support-preview batch (12 files): 572 passed; `test_r3_gen_8gb_profile::test_example_differs_from_dev_only_in_the_documented_fields` fails **pre-existing** (same 31 evidence-path diffs at base `88ce3fad`); `test_support_preview_attempt2` identity-runner double now passes `run_edit_rounds` through (42 passed).
- New tests: `test_fix282_policy.py` (request rounds/refs bounds, partial-result invariant, `reference_budget` Hypothesis property) and WP8 supplement partial-result refusal: passed. Fallback overrides already covered (`test_config_r1_edges.py:583-644`, `test_correction_runtime.py:1027`).
- Phase 3 reading (automatic ADD today): `audit_service._place_missing_objects` (l.433-562) groups with `placement_proposal_groups` -> `_placement_groups` (`observation_audit.py:2997`, I1 one group, keep/forbidden count caps l.3070) -> `_bind_group` (l.2731, English closed grammar decides total/ordinal/relation/owner) -> one placement call per group (`render_placement_prompt` l.3246 sends `original_prompt` + image; schema `required_total` const) -> `PlacementProposalEvidence` (single group only, l.528) -> `PendingPlacementEvidence.from_execution` (exactly one reply) -> `automatic_placement.derive_selection` (l.422: re-runs C2, one group, `_total_established`, O1 ordinal requires visible == n-1 else `automatic_add_ordinal_count_mismatch`; expected = total - visible) -> `AutomaticPlacementRecord` v1 (one host region, boxes <= 64) -> `reviewed_authorizations.verify_stored_record` -> `RegistryResolvedPlacement` (edit_ids/region_ids sets).
- Phase 3 design (pure core first, `src/image_correction/add_counts.py`): `CountForm` delta/total/ordinal/unquantified; `numeral_values(span)` = maximal runs of Nd digits (`unicodedata.decimal`, one script per run, else inconsistent) plus structural CJK numerals; `cross_check(form, value, span, original_prompt)` = span is a verbatim substring of the original prompt, every numeral in the span equals `value`, no second value, digit-free span accepted (word numerals in any language; final verification decides); `objects_to_add(form, value, visible)` = delta value; total max(value - visible, 0); ordinal M: visible == M-1 -> 1, visible >= M -> 0 (adds nothing), visible < M-1 -> review; unquantified -> VLM-chosen K >= 1 recorded. Then wire into the placement reply (one call reads original text + image) and `derive_selection`; multi-kind/D4/D6 after.
- Phase 3 core done: `src/image_correction/add_counts.py` (`CountForm`, `numeral_values` Nd any script + structural Han allowlist, other numeric chars unreadable, huge runs never converted; `reading_supported` span NFC/casefold/whitespace substring of the original prompt + all numerals == value, unquantified cites none; `objects_to_add` delta/unquantified add N, total top-up else review, ordinal M add 1 / nothing / review). `tests/unit/test_fix282_numerals.py` 51 passed (BT=bt-num).
- Phase 3 wiring plan (next): `AutomaticAddSettings.count_reading: closed_grammar|vlm_reading` (profiles `vlm_reading`; explicit-profile rule => test constructions add it) -> `PlacementLimits.count_reading` flag (automatic planner only) -> reading binder (no English count/owner grammar; lexical negation refusal + VLM `forbidden_conflict` kept; relation only when the English relation parses, else no anchor) -> reply schema drops `required_total` const, adds `count_form`/`count_value`/`count_span` -> `validate_placement` reading branch (`reading_supported` else COUNT_UNESTABLISHED; `objects_to_add` review -> COUNT_INCONSISTENT, nothing -> new `PlacementCode.NOTHING_TO_ADD`) -> `derive_selection` skips `_total_established`/ordinal pre-check in reading mode, expected = validated to_add. Reading stays recorded in the hash-bound stored reply (record schema unchanged). Then multi-kind, D4, D6.
- Phase 3 wiring written (untested at this point): `observation_audit.py` `_bind_reading_group` + `_bind` dispatch (planner and `validate_placement` rebind), reading schema/reply/parse/prompt (`PLACEMENT_READ_V01`, `_PLACE_READING_SYSTEM_TEXT`, `_count_forms`), `validate_placement(..., original_prompt=)` reading branch, `PlacementCode.NOTHING_TO_ADD`; callers `audit_service`, `auto_reference_synthesis` pass `original_prompt`; `automatic_placement` (`placement_limits(count_reading=)`, `REASON_NOTHING_TO_ADD`, reading skips `_total_established`/`_text_reason`, reading ordinal COUNT_INCONSISTENT -> ordinal reason, expected = len(new_boxes)); `requirement_runtime._count_reading_enabled` + `placement_limits_from_settings(count_reading=)`; `config.AutomaticAddSettings.count_reading` Literal (4 profiles `vlm_reading`); `wp8_grounding.PLACEMENT_WIRE_CODES` + `placement_nothing_to_add`.
- Next: update test constructions of `AutomaticAddSettings` (`test_automatic_add_selection.py` LIMITS, `test_automatic_add_config.py` key list, `reviewed_placement_fixtures.py`), write `tests/unit/test_fix282_count_reading.py` (binder, schema, validate, derive, config override), run focused files; then multi-kind/D4/D6.
- Residual: `automatic_reason_for_codes` (called from `correction_runtime.py:1258` without settings) still maps COUNT_UNESTABLISHED on a non-English ledger to `automatic_add_text_unsupported` in reading mode (wording only; job fails either way). Fix needs the runtime to carry the flag (shared file) -> open question.
- Residual: `AutomaticPlacementRecord.limits` embeds `AutomaticAddSettings`; a record stored before `count_reading` existed no longer decodes (fail-closed refusal of in-flight jobs on upgrade).
- Phase 3 tests green: `tests/unit/test_fix282_count_reading.py` 39 passed (BT=bt-cr3; vi/zh/ar/de readings, unsupported readings, ordinal add/nothing/review, mode mismatch both ways, smuggled reading on a closed group, schema/prompt `PLACEMENT_READ_V01`, binder refusals, Hypothesis count property, `derive_selection` A3/ORD reading reasons, `_count_reading_enabled`/limits override). Fixture fallout fixed: `reviewed_placement_fixtures.py` excludes `count_reading` from `PlacementPlanningSettings`; `test_automatic_add_record.py`/`test_automatic_add_mint.py` pin `closed_grammar` (their stored replies are closed-format; reading mode fails them closed with `automatic_add_proposal_invalid`, as designed); `test_missing_object_placement` dev-limits assertion adds `count_reading=True`; `test_automatic_config` non-production route test now parametrized ordered/fallback (dev chain is FLUX-only, so SDXL no longer triggered it). Focused batch BT=bt-cr6/cr7 green.
- Next: multi-kind (`multi_kind_mode`), D4 chunking, D6 context limits; then Ruff/mypy, mutants, audit, docs.
- Phase 4 reading (single-kind assumptions to lift, reading/automatic mode only): `observation_audit._placement_groups` (I1 l.3150, `(indices,) = by_target.values()` l.3172), `finalize_placements` (>1 decision -> TARGET_AMBIGUOUS), `audit_service` evidence gate `len(plan.groups) == 1` (l.537), `reviewed_placement.PendingPlacementEvidence.from_execution` (exactly one reply, l.173), `automatic_placement.derive_selection` (one group l.473, one edit/host l.539) + record v1 (`boxes`, `host_region_id`, `reply_sha256` single), `audit_plan.PlacementPlanData.require_one_placement_group` (l.739), `placement_authority.placement_authorizes_plan` (`len(plan.edits) != 1` l.261), `correction_review_operator` single `host_region_id` (l.1434), `automatic_add_review_page.py:248` (`record.boxes`), `config.PlacementPlanningSettings.max_placements_per_audit le=1` (l.6176) + worst-case planning budget (l.7121). Sequential: `reference_pass_execution.run_reference_passes` returns None unless refs exceed cap; `objects_from_plan` already makes one pass per ADD entity -> trigger it for `multi_kind_mode: sequential` (requires `references.multipass.enabled`, checked at load).
- Phase 4 decisions: (1) one placement call per kind (existing per-group loop), not one call for all kinds; cross-kind checks in `finalize_placements` (reading mode): new boxes of different kinds pairwise disjoint, identical `count_span` across kinds refused `placement_target_ambiguous`. (2) Evidence/record extend by optional, empty-excluded fields so single-kind bytes stay identical (stored fixtures/hashes unchanged). (3) Human F4 path keeps I1 (closed limits) and refuses extra replies explicitly. (4) D6: no VLM context-size setting exists for the vision service (only `max_request_bytes`, `image_max_tokens`); new `placement_planning.max_context_bytes` bounds the UTF-8 size of the rendered keep/forbidden lists, replacing the 16-item counts.
- Phase 4 decision revisions: (4') D6 key moves to `automatic_add.max_placement_context_bytes` (not `placement_planning`): `PlacementPlanningSettings` is embedded in stored human F4 proposals with an explicit-profile validator, so a new required key there would make every stored F4 proposal undecodable. The automatic planner bounds keep/forbidden context (payload lists + schema keep/forbidden sections, compact UTF-8 JSON) by bytes; human F4 keeps the 16-item caps as protocol bounds of the frozen `PLACEMENT_REFINE_V08` revalidation. `PlacementLimits.max_context_bytes` is None for F4, required when `count_reading`. Value 4096 provisional (about 16 short items); no load-time token cross-check (bytes/token ratio unknown; the VLM rejects an over-context request, fail closed) -> open question. (5) Multi-kind needs `count_reading: vlm_reading`; closed grammar keeps I1. Binding refusal of one kind returns no groups (others `placement_not_attempted`). New `PlacementCode.BOXES_OVERLAP` (-> `automatic_add_boxes_overlap`) for cross-kind overlap of new boxes with another kind's new or protected boxes; `add_counts.spans_overlap` (containment after normalization) -> `placement_target_ambiguous`. Later kinds' prompts carry `reserved_boxes` (earlier accepted new boxes), only when non-empty, so single-kind bytes stay identical. Record: `boxes` = all kinds in plan order (max 64*8), group 0 keeps `reply_sha256`/`host_region_id`, new empty-excluded `additional_kinds` (reply_sha256, host_region_id, box_count). Done so far: `add_counts.spans_overlap`.
- Phase 4 applied (untested yet): `observation_audit` (`PlacementLimits.max_context_bytes`, `PlacementDecision.reading`, `BOXES_OVERLAP`, multi-group `_placement_groups`, `_context_size`, `reserved_boxes`, `_cross_kind_refusal`, `finalize_placements`); `audit_service` (reserved boxes, stop after first refused kind, evidence gate for count_reading); `reviewed_placement` (`additional_reply_payloads` empty-excluded + `reply_payloads`, `from_execution` 1..8 replies, F4 `revalidate_proposal` refuses extras); `audit_plan.PlacementPlanData.require_add_placement_groups` (all ADD, each edit owns >=1 placement region, regions partitioned); `placement_authority` (all ADD); `automatic_placement` (`_derive_group`, multi-group `derive_selection`, `DerivedSelection.reply_sha256s/host_region_ids/box_counts`, record `additional_kinds` + boxes max 64*8, `placement_limits(max_context_bytes=)`, BOXES_OVERLAP mapping); `correction_review_operator` host-id set. Remaining: config keys (`AutomaticAddSettings.multi_kind_mode`, `max_placement_context_bytes`; `max_placements_per_audit le=8` + load refusal >1 unless automatic vlm_reading; sequential needs `references.multipass.enabled`), profiles/examples, `requirement_runtime` wiring, sequential trigger in `run_reference_passes` (cap 0 ok when no refs), `wp8_grounding.PLACEMENT_WIRE_CODES`, review page boxes, tests, Ruff/mypy, mutants, docs.
- Phase 5 (progress 2026-10-12): `wp8_grounding.PLACEMENT_WIRE_CODES` += `placement_boxes_overlap`; `reference_pass_execution._sequential_add` triggers one pass per kind for `multi_kind_mode: sequential` multi-ADD plans (cap raised to 1 only when no reference exists); config refuses `sequential` with `multipass.max_passes < max_placements_per_audit`; `derive_selection` refuses an empty placement-region set before the per-edit host loop (F3). Review page needs no change (`record.boxes` is the union). `edit_rounds.round_scope` already re-edits only the violated kind's edits; residual: a sequential (`result.multipass`) result gets no rounds. Test fixtures updated: selection/count_reading/config/record/mint/operator/wp8/missing_object_placement/reviewed_placement_fixtures; next: scope the `max_placements_per_audit > 1` load check to enabled placement planning, set `max_placements_per_audit = 1` where tests drop automatic ADD from dev (test_automatic_config 134/147, test_config 1648, test_wp12_a2_profiles 252, test_wp8_evaluation 203, test_auto_reference_config 340), mint fixture context bytes None, then new multi-kind tests, Ruff/mypy, mutants, docs, audit.
- Phase 6 (progress 2026-10-12): load-check scoping and single-kind overrides done; the affected files pass (BT bt-mk8: 4016 passed). `test_reference_pass_execution` double carries `review.automatic_add`; new tests there: fitting references keep one edit unless sequential, sequential runs one pass per kind plus whole verification, `_sequential_add` unit. New `tests/unit/test_fix282_multi_kind.py` (grouping/I1, unbound kind places none, cross-kind overlap and shared span, hand-built limit, Hypothesis disjointness property, D6 byte refusal, `reserved_boxes`, pending evidence bytes, F4 refusal, PlacementPlanData ADD-only, multi derive, record kind). Next: run it, Ruff/mypy, mutants, docs at acceptance, audit, open questions, cleanup.
- Known residual (record in handoff): the span cross-check cannot prove the span counts this kind ("add 3 mugs and 2 plates" with the plates span for mugs); final verification decides. Han "一些" (some) reads as 1, so a Chinese unquantified request citing it refuses (fail-closed).
- Phase 7 (progress 2026-10-12): Ruff check/format clean (59 files), mypy `src/image_correction` scope clean (fixed `_count_forms` tuple annotation; the ASCII escape for U+3007 in `add_counts.py` was finally written with `chr()` in Python: sed dropped the backslash and the Edit tool and a heredoc literal both produced the raw character). Docs updated: prompts/README, architecture, configs/README row (h200 4), R3-auto-add, N068 S9/P10, N083 + index. D5 profile tests added (`test_fix282_policy.py`). Changed-tests run BT=bt-mk13: 5284 passed, 11 failed in `test_native_only_routes`/`test_qwen21_routes`: three-route dev variants exceed the job budget because dev planning is now 720 s (3 kinds) -> fix: those helpers pin single-kind planning (1 kind, 240 s), the Q-budget open question. Next: fix, rerun the two files, mutants (`.tmp/fix282/mut.py`, scratch copy ready), tests/mutants/hash sections, open questions, cleanup.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Qwen3.5-2B language coverage | `models/qwen35-2b/` (GGUF metadata only; base repo `Qwen/Qwen3.5-2B`, Apache-2.0) | raw (GGUF header keys) | No model card or language list locally; network/download forbidden. Coverage is **not documented locally** -> open question Q1 | assumption (not_run) |
| Qwen3.5-27B language coverage | no local artifact or card under `models/` or `.cache/` | searched | Unavailable locally -> Q1 | not_run |
| 2B multilingual reliability | [N029](../docs/note/README.md) local experiments | summary | 2B is weak outside English/Chinese; supports "VLM reads, deterministic digit cross-check, final verification decides" rather than VLM authority alone | experiment |
| Unicode digits across scripts | CPython `unicodedata` (3.12 stdlib, `decimal()`/`digit()`/`numeric()`) | source-verified | `decimal(ch)` is defined exactly for Nd characters (all decimal-digit scripts incl. fullwidth); `numeric()` covers CJK/Roman/fractions with non-positional values, so it is only used by a structural CJK parser | documented |
| SAM candidate wire bound | `sam3_contracts.py:72` `SamQuery.max_candidates le=128`; `support_assembly.py:1405` | source-verified | 128 is the protocol bound; profiles set 8 (product cap) | source-verified |
| Existing route-owned passes | `reference_pass_execution.py`, `reference_multipass.py`, `correction_pipeline.py:989-1038,1488-1599` | source-verified | Pass scope (edit_ids), previous source, cumulative prior support masks, pending ids, whole verifier already exist and are reused for rounds and sequential ADD | source-verified |
| Result gate reasons | `result_gate.py:217-245` | source-verified | Requirement-only visual failure yields exactly `mandatory_visual_failure`+`mandatory_requirement_failed` | source-verified |

Note: [docs/note/N084-r3-fix282-editing-rounds-multikind.md](../docs/note/N084-r3-fix282-editing-rounds-multikind.md) (renumbered from N083 in attempt 2).

## Design (written before code)

### Invariants (fail-closed allowlists)

- **R1 rounds:** a round k>1 runs only if round k-1 is exactly: status NOT_COMPLETED, technical PASSED, `final_candidate` and `visual_report` present, reason codes exactly {`mandatory_visual_failure`, `mandatory_requirement_failed`}, no multipass, and every VIOLATED mandatory requirement is owned by >=1 plan edit. Anything else stops the loop with the round result unchanged. Round k re-edits only the edits owning a VIOLATED requirement (same route, same editor); source = round k-1 final candidate; earlier support masks stay in the cumulative support; pending = none (all requirements verified each round); then one whole verification over the union of regions. Exhausted rounds keep NOT_COMPLETED (never completed).
- **R2 effective rounds** = request `max_edit_rounds` (None -> deployment) <= `execution.max_edit_rounds`; above refuses (existing `correction_runtime.py:1846`).
- **F1 fallback:** chain = `ordered_service_ids` + `fallback_service_ids`; disjoint, unique, same identity regex; `single` mode requires empty fallback; every chain member passes the existing route validation (known, enabled, technical settings, not capacity-one). Placement jobs stay on `ordered_service_ids[0]` (record binds it).
- **C1 counts (automatic ADD):** count form from the VLM reading of the original prompt: `delta` (add N -> N more), `total` (make it N -> N - visible, <1 adds nothing), `ordinal` (M-th: visible == M-1 adds 1; visible >= M adds nothing; visible < M-1 -> review), `unquantified` (VLM-chosen K >= 1, recorded with source `vlm_chosen`, no hard bound).
- **C2 digit cross-check:** the reading cites a verbatim span of the original prompt; every numeral in the span (Nd digits of any script via `unicodedata.decimal`, structural CJK numerals) must form exactly one value equal to the reading; mixed-script runs, two values, a value in a unit/range span (`count_text` with digits + no match) refuse `count_unestablished`; a digit-free span is accepted (word numerals in any language) and left to final verification.
- **M1 multi-kind:** one placement call returns one entry per kind (const target, distinct); new boxes of different kinds are pairwise disjoint and outside every protected/keep box; I1 lifted only for automatic mode. `one_pass`: one edit carries all kinds. `sequential`: one route-owned pass per kind (existing pass machinery).
- **D4 chunking:** a kind needing > 64 new boxes is placed by successive calls; each call receives earlier accepted boxes as existing/protected; the sum must equal the requested count or the job refuses `placement_reply_bounds` (never truncated).
- **D6 context:** keep/forbidden lists bounded by the serialized UTF-8 size of the placement payload vs configured `placement_context_max_bytes`, not item counts.

### Config keys

| Key | Default/profile | Validation |
|---|---|---|
| `execution.max_edit_rounds` | 2 (dev 2, h200 2) | int 1..100 |
| request `policy.max_edit_rounds` | None (= deployment) | None or int 1..100; > deployment refused |
| `correction.candidate_policy.fallback_service_ids` | required; dev `[]`, h200 own list | unique, regex, disjoint from ordered, empty in `single` |
| `correction.automatic_add.multi_kind_mode` | `one_pass` | `one_pass`/`sequential` |
| `correction.automatic_add.placement_context_max_bytes` | profile value | int > 0 |
| `support_preview.max_plural_candidates` | 128 in every profile | 1..128 (SAM protocol bound) |
| request `policy.max_reference_images` | None (= route capability) | None or 0..1000 |
| request `policy.allow_partial_result` | False | exact False (wire field kept for stored hashes; True refused) |
| `correction.preservation.sdxl-images-edit.strategy` (h200) | `deterministic_composite` | existing |

Removed coupling: `execution.max_edit_rounds >= len(ordered)` and `route_window` slicing (rounds no longer count routes).

### Refusal/reason codes

`edit_rounds_exhausted` (added to the last NOT_COMPLETED round), existing `mandatory_*`; placement: existing `PlacementCode` values (`count_unestablished`, `count_inconsistent`, `reply_bounds`, `target_ambiguous`, `context_limit_exceeded`); `allow_partial_result` True -> request validation error.

### Data flow (rounds)

route attempt -> `run_reference_passes` (None) -> single pass result r1 -> `run_edit_rounds(r1)` -> while eligible and k <= rounds: scope failed edits -> `prepare_auto_reference_support(reference_pass=scope)` -> `composer.compose(reference_pass=ReferencePassExecution(scope, k, prev, ∅, masks))` -> runner -> persist -> whole verify (union regions) -> result with `edit_rounds` evidence (flat, job-bound, source chain, terminal = last).

### Pre-mortem mapping (A items -> attempt-1 tests)

| Pre-mortem item | Test |
|---|---|
| I-NUM-1/2, CJK, Arabic-Indic, NFKC traps, ranges | `test_fix282_numerals.py` (+Hypothesis property, `ci` derandomized) |
| I-NEG-1 negation conflict | multi-kind binding test: forbidden conflict refuses |
| I-NEG-2 bound ~10 | **rejected** (contradicts 282f, no hard bound) |
| I-NEG-3 / 282e ordinal | ordinal property test (visible 0/1/>=2) |
| I-BIND-1 multi-kind disjoint | multi-kind validation test + property |
| I-BIND-2 retry keeps present kinds | rounds test: round 2 scope = failed edits only; prior masks kept |
| I-BIND-3 chunk sum | chunking test: sum == requested else refuse |
| D5 128 | profile + refusal-name test |
| I-PLAT-1 dev FLUX only | profile test: dev chain == (flux2-klein,) |
| 5.2 rounds 0/-1 | config + request validation tests |
| I-VERIF-3 exhaustion | rounds test: exhausted stays NOT_COMPLETED |
| 6.5 empty fallback | coordinator test: chain exhausted -> structured NOT_COMPLETED |

### As built (deviations from the design above)

- M1: one placement call **per kind**, not one call for all kinds (Phase 4 decision 1): the single-kind reply schema stays, later calls get `reserved_boxes`, `_cross_kind_refusal` accepts kinds only together.
- D4 chunking (> 64 new boxes per kind by successive calls) is **not implemented**; such a count refuses `automatic_add_reply_bounds` naming the number and the bound (fail closed, no truncation) -> Q3.
- D6 key is `automatic_add.max_placement_context_bytes` (256..262144; null exactly for `closed_grammar`), not `placement_planning.*` (stored F4 proposals embed `PlacementPlanningSettings`).
- `fallback_service_ids` defaults to `()` and is excluded when empty (dump/validate round trip); absent = no fallback.

## Change table

| Area | Files | Change |
|---|---|---|
| Rounds + fallback | `config.py`, `candidate_coordinator.py`, `correction_review_operator.py`, `correction_production.py`, `wp8_evaluation.py`, `correction_runtime.py`, `contracts.py` | rounds default 2 (1..100) decoupled from routes; `fallback_service_ids` + `route_chain`; request rounds None-aware; `allow_partial_result` `Literal[False]`; `reference_budget` (D7) |
| Round loop | new `edit_rounds.py`; `correction_pipeline.py`, `openai_images_correction_route.py`, `gemini_correction_route.py` | same-editor re-edit of violated edits only, allowlisted eligibility, `edit_rounds` result evidence |
| Count reading | new `add_counts.py`; `observation_audit.py`, `automatic_placement.py`, `requirement_runtime.py`, `audit_service.py`, `auto_reference_synthesis.py` | `PLACEMENT_READ_V01`, delta/total/ordinal/unquantified, numeral cross-check, `NOTHING_TO_ADD` |
| Multi-kind | `observation_audit.py`, `audit_service.py`, `reviewed_placement.py`, `audit_plan.py`, `placement_authority.py`, `automatic_placement.py`, `reference_pass_execution.py`, `wp8_grounding.py` | per-kind calls, `reserved_boxes`, `_cross_kind_refusal`, `BOXES_OVERLAP`, record `additional_kinds`, `_sequential_add` |
| Refs / D5 / D7 | `auto_references.py`, `support_assembly.py`, `evaluation_cases.py`, `reference_pass_execution.py` | reference default = route capability; 128 plural candidates |
| Profiles | `configs/dev.yaml`, `linux-h200.yaml`, 11 examples | new keys, FLUX-only dev chain, h200 SDXL `deterministic_composite`, D5 128, D8 provisional comments |
| Docs | `docs/editors.md`, `configs/README.md`, `prompts/README.md`, `docs/architecture.md`, `contracts/DATA_MODEL.md`, N067/N068/N075/N083, R2-plural, R3-auto-add, note index | current behaviour only |
| Tests | new `test_fix282_{numerals,count_reading,multi_kind,edit_rounds,policy}.py`; 28 updated files | see Tests |

## Configuration audit

| Key | Config path / validation | Profile / example | Override or failure test | Literal class |
|---|---|---|---|---|
| `execution.max_edit_rounds` | `ExecutionSettings`, int 1..100; candidate budget = support + rounds x slowest chained route + cleanup | dev 2, h200 2, r1-c06 1, all examples | `test_config_r1_edges.py:465-470`, `test_qwen21_routes` 2479/2480, `test_correction_runtime` factories rounds 1 | configurable (100 = schema bound, protocol-bound) |
| request `policy.max_edit_rounds` | `CorrectionPolicy`, None or 1..100; > deployment refused (`correction_runtime.py:1846`) | request field | `test_fix282_policy.py` | configurable |
| `candidate_policy.fallback_service_ids` | unique, regex, disjoint from ordered, empty in `single`, every member route-validated | dev `[]`, h200 `[]` (PM pending), all examples | `test_config_r1_edges.py:583-644`, `test_correction_runtime.py:1027`, `test_automatic_config` ordered/fallback | configurable; empty default safety-bound (no silent fallback) |
| `automatic_add.count_reading` | Literal `closed_grammar`/`vlm_reading`, explicit-profile | 4 automatic_add profiles `vlm_reading` | `test_fix282_count_reading.py` (override, mode mismatch), record/mint pin `closed_grammar` | configurable |
| `automatic_add.multi_kind_mode` | Literal `one_pass`/`sequential`; sequential needs `vlm_reading`, enabled multipass, `max_passes >= max_placements_per_audit` | profiles `one_pass` | `test_automatic_add_config.py:238-273`, `test_reference_pass_execution.py` sequential | configurable |
| `automatic_add.max_placement_context_bytes` | int 256..262144, required iff `vlm_reading` | profiles 4096 (provisional, Q2) | `test_automatic_add_config.py:212-235`, `test_fix282_multi_kind.py` D6 refusal | configurable; bounds protocol-bound |
| `placement_planning.max_placements_per_audit` | int 1..8 (`MAX_PLACEMENT_GROUPS`); > 1 only with enabled automatic ADD `vlm_reading` | dev 3, h200 4, others 1 | `test_missing_object_placement.py:3038`, `test_automatic_add_config.py:273`, `test_fix282_multi_kind.py` | configurable; 8 protocol-bound |
| `support_preview.max_plural_candidates` | int 1..128 (= `SamQuery.max_candidates`) | 11 profiles 128 | `test_fix282_policy.py` (wire equality, every profile) | configurable; 128 protocol-bound |
| request `policy.max_reference_images` | None (= route capability) or 0..1000 | request field | `test_fix282_policy.py` (bounds + Hypothesis budget) | configurable |
| request `policy.allow_partial_result` | `Literal[False]` exact | request field | `test_fix282_policy.py`, WP8 supplement refusal | safety-bound (R-165, no partial result) |
| h200 `preservation.sdxl-images-edit.strategy` | existing validator | `deterministic_composite` | `test_config_preservation` | configurable |

Retained literals in the changed path: `MAX_PLACEMENT_GROUPS = 8`, `COUNT_VALUE_MAX = 999`, `MAX_COUNT_SPAN_CHARACTERS = 256`, reply box bound 64, record boxes `64 x 8`, `edit_rounds` max 100: protocol-bound. `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1` (F4/closed grammar), empty fallback default, `allow_partial_result` False: safety-bound. `_HAN_DIGITS`/`_HAN_UNITS`/`_HAN_MYRIAD`: protocol-bound (closed numeral allowlist). Profile values 4096 bytes, dev 3 / h200 4 kinds, rounds 2, dev 720 s planning: configurable (D8: provisional). No `defect`.

## Tests

All runs are focused, CPU-only, through `BT=<distinct> sh .tmp/fix282/pt.sh <files>` (canonical `.venv`, `PYTHONNOUSERSITE=1`, `-n 2`, basetemp under `.tmp/fix282`). Every VLM, SAM and editor reply is a labelled double; none of this is live evidence.

| Run | Scope | Result |
|---|---|---|
| bt-num | `test_fix282_numerals.py` | 51 passed |
| bt-cr3, cr6, cr7 | `test_fix282_count_reading.py` plus the fixture-fallout files | 39 passed; batch green |
| bt-mk8 | files touched by phases 4-6 | 4016 passed |
| bt-mk13 | every changed test file (`changed_tests.txt`) | 5284 passed, 11 failed (three-route dev variants over the 4500 s job budget, Q4) |
| bt-mk14 | `test_qwen21_routes.py`, `test_native_only_routes.py` after the single-kind planning pin | 119 passed |
| bt-d5 | `test_fix282_policy.py` (D5 profile tests) | 32 passed |
| bt-mk18 | `test_fix282_multi_kind.py`, `test_fix282_edit_rounds.py` (M8/M9 kill tests) | 37 passed |
| bt-mk19 | `test_fix282_multi_kind.py` after Ruff import sort | 18 passed |

The pre-existing failure `test_r3_gen_8gb_profile::test_example_differs_from_dev_only_in_the_documented_fields` also fails at base `88ce3fad` (31 evidence-path diffs). It is not caused by this task.

Static checks (final, once each):
- `python -m ruff check src tests scripts`: `All checks passed!`
- `python -m ruff format --check src tests scripts`: `775 files already formatted`
- `python -m mypy` (configured scope `src/image_correction`): `Success: no issues found in 266 source files`

## Mutants

Harness: `.tmp/fix282/mut.py` on the scratch copy `.tmp/fix282/mut/` (src, tests, prompts, configs, contracts, scripts, tasks only). It uses its own `pytest.ini`, asserts the `image_correction` import origin is inside the scratch tree, uses basetemp `mut/.tmp/bt-<name>`, runs `-x -q`, and restores each file afterwards. Each mutant ran focused files only, at 2 workers.

| ID | Mutation | Result | Killing test |
|---|---|---|---|
| M0 | no-op baseline | 183 passed | n/a |
| M1 | cross-kind overlap ignores the other kind's protected boxes | KILLED | `test_kinds_are_accepted_only_with_disjoint_footprints_property` |
| M2 | `spans_overlap` check removed | KILLED | `test_cross_kind_refusal_refuses_every_kind` |
| M3 | `_sequential_add` all -> any ADD | KILLED | `test_sequential_add_refuses_a_plan_with_a_non_add_edit` |
| M4 | payload count `!=` -> `>` | KILLED | `test_automatic_selection_derives_every_kind_and_records_them_in_order` |
| M5 | F4 multi-reply refusal removed | KILLED | `test_human_f4_revalidation_refuses_multi_kind_evidence` |
| M6 | sequential `max_passes` load check disabled | KILLED | `test_sequential_mode_requires_one_pass_per_object_kind` |
| M7 | `NOT_ATTEMPTED` fill removed | KILLED | `test_one_unbound_kind_places_no_kind` |
| M8 | `audit_service` early stop after a refused kind disabled | survived (3674 passed), then a test was added; KILLED | `test_a_refused_kind_ends_the_placement_calls` (new) |
| M9 | `or result.multipass` removed from `round_scope` | survived (15 passed), then a test was added; KILLED | `test_a_retryable_outcome_without_an_exact_single_pass_scope_is_not_re_edited[update0]` (new) |
| M10 | mixed-script digit run `!= 1` -> `> 2` | KILLED | `test_a_digit_run_never_mixes_numeral_systems` |

## Open questions (each has a recommended answer; work continued on it)

| ID | Question | Recommendation (as built) |
|---|---|---|
| Q1 | What language coverage do the Qwen3.5-2B and 27B cards document? There is no local card and no network access. | The PM fetches the cards. Keep `vlm_reading` provisional (D8) until then; N029 records the 2B's multilingual weakness. |
| Q2 | Should D6 be bounded in bytes or in tokens? `max_placement_context_bytes` is 4096 and the bytes-per-token ratio is unknown. | Keep bytes, which are deterministic and fail closed; add a token cross-check once the VLM service exposes its context size. |
| Q3 | D4 chunking (more than 64 boxes per kind, by successive calls) is not implemented. | Keep the named refusal `automatic_add_reply_bounds` for now; implement chunking as a separate task once a real >64 case exists. |
| Q4 | Dev now plans 3 kinds in 720 s. That plus three 1400 s candidate stages exceeds the 4500 s job budget. | Keep 3 kinds with the FLUX-only dev chain. Three-route dev variants pin 1 kind / 240 s (test helpers), or raise the job budget. |
| Q5 | A sequential (`multipass`) result gets no edit rounds. | Accept as a residual (fail closed, M9 test). A per-pass round scope is a follow-up. |
| Q6 | A limit refusal during re-derivation reports `automatic_add_proposal_invalid`, not the limit reason. | Accept (the job still fails closed); refine the wording if reviewers want it. |
| Q7 | `automatic_reason_for_codes` maps COUNT_UNESTABLISHED on a non-English ledger to `automatic_add_text_unsupported` in reading mode (wording only). | Pass `count_reading` through `correction_runtime.py:1258` (a shared file) in a follow-up. |
| Q8 | h200 `fallback_service_ids` is `[]`. | Pending the PM/user's choice of the H200 fallback editor. |
| Q9 | `allow_partial_result` is now `Literal[False]` instead of being removed. | Keep it: removal changes `policy_sha256` of stored records and fixture pins. |
| C1 | The brief says to commit; the footer forbids git writes. | No commit was made. The PM commits from the hash-scoped list below. |

## Residuals

- The span cross-check cannot prove that the span counts this kind ("add 3 mugs and 2 plates", citing the plates span for mugs); final verification decides.
- Han "一些" reads as 1, so a Chinese unquantified request that cites it refuses (fail closed).
- `spans_overlap` uses containment, so a short span inside a longer one can refuse falsely (fail closed).
- Keep lists include other kinds' to-add requirements (not visible yet; harmless, costs context bytes).
- An `AutomaticPlacementRecord` stored before `count_reading` existed no longer decodes; in-flight jobs refuse on upgrade.
- I1 (`MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1`) still names the F4/closed path only; multi-kind is gated by `count_reading`.

## not_run

- Live VLM, SAM, editor, GPU and network: forbidden by the brief.
- Full suite, Windows CI and Ubuntu CI: these are the PM's job (worktrees never run the full suite).
- mypy on test files: outside the configured scope (`files = ["src/image_correction"]`).
- The probes promoted to tests: superseded.

## Proposed LESSONS entry (PM adds at acceptance)

- The Bash tool, a heredoc and the Edit tool turn `\uXXXX` text into the raw character, and sed drops the backslash. Write an ASCII escape from Python with `chr(92)`.
- A pytest `-c <ini>` outside a scratch root makes `pythonpath` import the original `src`, so every mutant "survives", and a basetemp outside the root breaks containment checks. Give the scratch copy its own ini, assert the import origin, and keep basetemp inside the scratch root.

## Hash-scoped files (worktree, uncommitted, base `88ce3fad`)

sha256 at handoff. Excludes this task file and the PM's `tasks/R3_FIX282_PLAN.md`.

| File | sha256 |
|---|---|
| `configs/README.md` | `836d67bd76906f8695e247e65fcba6576f47298cba27fdc5dc2d0e264c5095b7` |
| `configs/dev.yaml` | `4f73f91e38e60e704af23bde5d8aa26c16fa615562c47303cfd285c4bd3319b7` |
| `configs/evaluation/r3-gen-8gb.example.yaml` | `43c0683ba9412afed231ad36074bf07ab917e7aed7819968c7b4972d48130692` |
| `configs/external-qwen.example.yaml` | `6a0bd9fecc6d6dd52bf75bb0a096a4a066be1cc82bcb693de6a8653019c8e6f1` |
| `configs/external-sglang-qwen-image-2-1.example.yaml` | `dcc75d888662050064eccc459f66e0d3e9e835e0e529e889038afd9a0b01d794` |
| `configs/external-vllm-omni-flux2-klein-9b.example.yaml` | `b5e023f21a7c0dfda9a0d2eb984f80c12c1daa5fa84b0949e7d0f618469c9237` |
| `configs/external-vllm-omni-flux2-klein.example.yaml` | `727e49a6a08847345574364bf8c2c318ecad1ce97abe0f5f27630122086f7ada` |
| `configs/linux-h200.yaml` | `d3a9ca4cfb5446efc2b1720ca795a25a4d3900c9c7eb0da595830083563d76e2` |
| `configs/r1-c06-three-route-evaluation.example.yaml` | `3486a7846bba47568db5058a71e62e11553b1be3d8b3f8d895a2bbc04e1ae487` |
| `configs/r1-gemini-planner-e2e.example.yaml` | `34eff23cdbad920ffb4fb806de03c2b427a09d77dd108922961592abdbfcd36f` |
| `configs/r1-private-flux-evaluation.example.yaml` | `a5f2399f35d5660cd6f113251213e0bde6e7abcfa2173bac0b8cb29d7beeb74e` |
| `configs/r1-white-mug-e2e.example.yaml` | `ee922c3a59759018652abc25e349e0c21b9c6837fe59276ff07242dcc7493cd6` |
| `configs/services/correction.example.yaml` | `d62799c249c1d08e3f5293251c93411e102452c12a0365336a4ec445c9a6bd1d` |
| `contracts/DATA_MODEL.md` | `9547bccb3c80bbbc64195d6306924f9040339f31075d2aa34b2c5d76994f8987` |
| `docs/architecture.md` | `1e2e6b657dc4491c84921fc61eea44954ed91a1bffeae7e5274b0024dc4be06e` |
| `docs/editors.md` | `72ee0a9aee7f64aee85c937fd59942e4265c716517ee23287cbd4e3dadf5cadd` |
| `docs/note/N067-feature-configuration-matrix.md` | `bedc6e23ab3701b107e4f8dc3c9ca3f3e1909e62e02c04774be897948a744a2b` |
| `docs/note/N068-blocking-gates-inventory.md` | `daee8fae198c1b0ba3756bd4153d9048ed74692962ffd0d663e4aa91d4b9c7ba` |
| `docs/note/N075-automatic-mode-gate-map.md` | `8dc9757b14e7d82568f8c6f445ac4eead8206f7c3c7b8bfd1413b7957541dcde` |
| `docs/note/N083-r3-fix282-editing-rounds-multikind.md` (historical attempt-1 path; renamed to N084 in attempt 2, this hash no longer applies) | `6d491f5419f7c5289e4400c1662cb53aecdff897b2c32d1529a3f1505939ad85` |
| `docs/note/R2-plural-support-preview.md` | `62575dd2c29b767688f5cdce06f1622ebc367637338b8d834011bb47cd13957c` |
| `docs/note/R3-auto-add.md` | `85020d3240d02117a9732fbfac3116c51309b9152cda15ef99305f95f33528ab` |
| `docs/note/README.md` | `f7f4954a7b3bd0a453893b464b37b2496ac1b2a71a3ce7c898577af61dc6f4ad` |
| `prompts/README.md` | `9720b39d9e434c80c095485a0766c3eeadddc5cc816c42e81dc409a43ec70c94` |
| `src/image_correction/add_counts.py` | `aaac18e43a110c4d26d1b8f53da14f1584abb949e41f3c9973228bfd906ec1f9` |
| `src/image_correction/audit_plan.py` | `8b59efc122bbf186de03651801a2ff61577f542de02e8fdb6f4011abb551fdcb` |
| `src/image_correction/audit_service.py` | `5e9ed7e586f221483ebd43459078ee0e98b65948da97bc5742659baded2fc4fe` |
| `src/image_correction/auto_reference_synthesis.py` | `199cf5286f1d44b5667568f8c2e8b683e9cf95239ce5c2f1028f183ed7d41009` |
| `src/image_correction/auto_references.py` | `51dcfff9baa46ea79e312bcbb039d0dcbb16ac9d5f745b3e2c982e35cfed43f7` |
| `src/image_correction/automatic_placement.py` | `e5eedb07e7994a49532eef168266ec968694d7a9ac5cebdf82bda7b3b8d5e550` |
| `src/image_correction/candidate_coordinator.py` | `6c00aa1d6a5d92eadb01498402052d19ee34ccb8e94421a974905107646eb2ae` |
| `src/image_correction/config.py` | `594baa46f3e9a0fa278acedc0b9169c05d27519c66282465888f461f51e7eada` |
| `src/image_correction/contracts.py` | `e500e7773b113d275aa511ee54189bc46689deddcd17f0d14351ffb7fce5a7ab` |
| `src/image_correction/correction_pipeline.py` | `c5921e3be2eae53e4cfe9e79ecc615509bc70d0ddd181224d0114657799b6a2b` |
| `src/image_correction/correction_production.py` | `59825364d45e31fad1b0f488e54f09965a148870cdffcf2169b4f2b510362e3a` |
| `src/image_correction/correction_review_operator.py` | `dce88530804d638dcd2b32d33258e7a3463c37c37692df7fa215fc56e7e86ac2` |
| `src/image_correction/correction_runtime.py` | `23b7294cd51de9f90953c84bf779b8a29816b988e05df2bbcdb862e96f0a1fe9` |
| `src/image_correction/edit_rounds.py` | `f64a0b1de3b113cecf3c2b5ac5c207d57c3e52f96c86e82e3441e41a13c83ad0` |
| `src/image_correction/evaluation_cases.py` | `99a920649442f8145812c33ac4227425ad58de591d5bbe0287566e42275f51bd` |
| `src/image_correction/gemini_correction_route.py` | `e54315243ca203506bd7db17b077c2807beb660c6910051626c9d2fa34450d08` |
| `src/image_correction/observation_audit.py` | `3c99d703f811b9936b991988c9d52f8fec74d9623fab6597cf303713f8922be4` |
| `src/image_correction/openai_images_correction_route.py` | `88900b54e7c2e1f4588bf819bd9e0238c8aebded92e86858525ff5a1020d6a76` |
| `src/image_correction/placement_authority.py` | `83d82ac274a80e500687540bea0736dfeabdcef65129d917c49b728e36495bbf` |
| `src/image_correction/reference_pass_execution.py` | `17c98ad1774d3e146702b212273761ee25f472e37184dabc1db0cbe5b2c5763e` |
| `src/image_correction/requirement_runtime.py` | `c73e8644d3841d7f74d79a8ab8ef9e12cfda50eceaa4351ae2b20848fc649345` |
| `src/image_correction/reviewed_placement.py` | `a0fe7755590c76b1ac8f0d6230b46669a65889dcdce65faa13b6abfa12f6ef29` |
| `src/image_correction/support_assembly.py` | `1a9939ca83fd462a164c3ca19fe1db22258968c44860b740d163c8fde1c3311b` |
| `src/image_correction/wp8_evaluation.py` | `a05adf826760dca44ca13b1c37d6cfef10ffca0cab2f164f6af794e342d850be` |
| `src/image_correction/wp8_grounding.py` | `dbd2432e405f1714fe149d94b3fc981564d77862612c61a1da710f6914d10a00` |
| `tests/unit/reviewed_placement_fixtures.py` | `42ed82157e0165093deb9a35a401516e78725fd491cf9bee0d3b36dfef8eec7e` |
| `tests/unit/test_automatic_add_config.py` | `69268340465b3d3052629974d5c29db2b137f92908ecf6e74e862abac8e55515` |
| `tests/unit/test_automatic_add_mint.py` | `7fc3f708fe8116e96cc5e6f8527944f746d57ae24baa0aa542ded7e357710ec9` |
| `tests/unit/test_automatic_add_record.py` | `fe2b35b529aca230d7c345403f2ac30e31fad11565255eac9cbaf42186ec6c72` |
| `tests/unit/test_automatic_add_selection.py` | `925ea7ac5e922ddc695a5036dfff568f53333635b2cd82bd18ec0b952f0e2d8c` |
| `tests/unit/test_automatic_config.py` | `2b40a3471c2b5f491993daa9c9796ab2f53e7a532563f61a63d79ce3d25cc4be` |
| `tests/unit/test_automatic_mint.py` | `9e8ef9ae2c930c45328c61530ffd219198960e83edc2697c631352c7ea160f56` |
| `tests/unit/test_candidate_coordinator.py` | `d9c17a38921a2043764efbaba26ee0dd03092170e29c9003cb208db39f16ceae` |
| `tests/unit/test_config.py` | `a3bd8bf01847f71eb4a0384160fb31527b0685f8c5e50e71495a2f181914621d` |
| `tests/unit/test_config_preservation.py` | `b2897a1c073d1ec54610ecedad41a4cb58844b0696b178466fd0ff1284a7e479` |
| `tests/unit/test_config_r1_edges.py` | `53f975bf3e1c20314c032211e271cb58e3b011fdd89415495c41b86c578a66ab` |
| `tests/unit/test_correction_production.py` | `2f203520b0fa08334c1fff4560ae3a1f0d657c34e531c97578c640a5d6e9979a` |
| `tests/unit/test_correction_review_operator.py` | `f7617d09193e66016bd577a9ce562953ef9c3068373af790b086ff40aced6923` |
| `tests/unit/test_correction_runtime.py` | `fc1e01c551afb9cc66c3642d7fe3fb988be19022489eae1bb9e7b9d6a0ed7829` |
| `tests/unit/test_editor_route_profiles.py` | `789cb3930fa1b55180d47e8e439536858d8870d3b5b2955146cc1a1972b98339` |
| `tests/unit/test_fix282_count_reading.py` | `00a39d4090c1fc65833115ba106e8eda27d747a19bc4af67634220973625fa7b` |
| `tests/unit/test_fix282_edit_rounds.py` | `abfdfaa085037d04b2fc977a434f7be76996033e8cd16c956ebcd0fa84f762fc` |
| `tests/unit/test_fix282_multi_kind.py` | `bc88ca860b522ff0776318b0f084ddfacb58976c20f6ae9f24644ffdc29b3e6e` |
| `tests/unit/test_fix282_numerals.py` | `87356ae040ecc4379b0099deac9ded4b345f1ba4117cbab7b6f08e4ecd25efd3` |
| `tests/unit/test_fix282_policy.py` | `d67be71530dbb9656d984dcbc6bc580339912d2d322bfd5d77356bc6edd8c009` |
| `tests/unit/test_missing_object_placement.py` | `04be45fdbbe952f918cee2ef300ef8209555988d25aebdf89b078820e2fe4c76` |
| `tests/unit/test_native_only_routes.py` | `6f882e8b2f48d55fd4b4a91c3cdc7258c4d24133ac528b25e0c242f88b051d4b` |
| `tests/unit/test_openai_images_correction_route.py` | `dd20bf4fe3c03ac1867c41060f757006a421cea588c6be640227d23c1b1b7b26` |
| `tests/unit/test_private_flux_evaluation.py` | `ffa8aeeca70a7d314a13119b4c35a25535336c1754de480e63fa0a48eb1e7ae8` |
| `tests/unit/test_quantity_caps_messages.py` | `9a0fe9dc3ceb3a297e6d0386a48af2222f8b9d3e7b957d4a277589731b4b9ffe` |
| `tests/unit/test_qwen21_routes.py` | `cbd8ce26c037a37e9f3a176de29bc90530aeadb2f6ce0a6286a58f1c26a300fe` |
| `tests/unit/test_qwen_prompt_preflight.py` | `201a205c9648296670a6f009d20ccd36780aebd186e45d695deefa393412a57b` |
| `tests/unit/test_reference_pass_execution.py` | `1263b5344ef1681629baf66d48b9b2dbf00153521a6c03fc90419d1568e02da3` |
| `tests/unit/test_reviewed_authorizations.py` | `80251ce2bfe716006937bde4c0f0b76d248a38cedc5e39ea4a87c78ee8d060e4` |
| `tests/unit/test_reviewed_placement_authority.py` | `986c22ca124f3217c5a789fac596070847acef064cdebd3582d5b09d604fc392` |
| `tests/unit/test_support_preview_attempt2.py` | `d59c5c1805aec00bdb9ffba80d6333474e196741481864687344d03b1490cec7` |
| `tests/unit/test_wp12_service_boundary.py` | `bd7043a4ec8e84b3dc06166c7630c6756608631ce01664139775319a542dadbd` |
| `tests/unit/test_wp8_evaluation.py` | `11008da593fa6c79ea745cb3d85f137c20f90847b4dab0db5704308195a3bb3f` |
| `tests/unit/test_wp8_grounding.py` | `96d4bd13639b21950184fce3b271884cd40f758afecb0eccb79496eb61398e2b` |

## Handoff

**Current status:** Attempt 1 is implemented and CPU-tested, and is ready for review. Nothing is committed (C1). All 11 mutants are killed. Ruff, format and mypy are clean. Scratch is removed and no process is running.

**What was already done:**
- Same-editor rounds (default 2, request override), with `fallback_service_ids` (dev FLUX-only).
- Count reading by VLM (`PLACEMENT_READ_V01`) in four forms (delta/total/ordinal/unquantified), with a numeral cross-check over every Unicode digit system plus structural Han numerals.
- Multi-kind ADD with per-kind calls, `one_pass` or `sequential`.
- D5 128, D6 byte bound, D7 route-capability reference default, D8 provisional comments.
- H200 SDXL `deterministic_composite`; `allow_partial_result` set to `Literal[False]`.
- Docs updated (see the change table); N083 written.

**What the next agent must do:**
- Review the delta against R-050, R-195, R-030, R-165 and decisions 278-282.
- Answer Q1-Q9.
- PM: commit from the hash table, run CI, and add the LESSONS entry and implementation notes at acceptance.

**What must not be repeated:**
- Re-running the focused files or mutants on unchanged bytes.
- Researching Qwen3.5 language coverage locally (no card exists; Q1).
- Running mutants with an ini outside the scratch root.

## Attempt 2 (opus-fix282-edit2, Claude Opus 5.5, effort high)

Brief: fix Opus F1-F7, Gemini F-01..F-05, items 8-14 (PM decisions; 283a). Head `18146cae`.

### Progress log

- Read: task file, both reviews, PM Q1 research, decisions 278/282-285, `add_counts.py`, `observation_audit.py` reading path (l.2973-4019). No number-word library is installed (`icu`, `num2words`, `babel` absent; `regex` present), so word numerals cannot be proven deterministically.
- F1/F2 design: (a) whole-token anchoring: a span may not start or end inside a prompt numeral token (digits of any script, Han numerals, other numeric characters, joined by one group separator between two numeral characters); (b) DELTA/TOTAL need >=1 numeral in the span, all equal to the value; (c) a digit-free span supports only UNQUANTIFIED (VLM-chosen, recorded) or ORDINAL (282e: adds at most 1); (d) coverage: a digit-free reading is refused when the prompt holds a numeral token outside every numeral-bearing span of the plan's other kinds (checked in `finalize_placements`, all kinds known).
- Next: audit_service chunking (F3), F5 kinds cap, F4 multipass rounds, F6 scopes, F7 regressions.
- Done (F1/F2 code): `add_counts.py` now has `numeral_tokens` (joiners: P*, Zs, Sm between numerals), token-level `numeral_values` (joined/mixed tokens unreadable), anchored `reading_supported`, `count_above_bound` (P3-1 named refusal), `prompt_numerals_covered` (coverage). Still to wire: `count_above_bound` -> `REPLY_BOUNDS` in `validate_placement`; `finalize_placements(..., original_prompt=)` coverage -> `COUNT_UNESTABLISHED`; reading system text; tests.
- F5/F3 design (in progress): count-reading calls = batches of kinds (greedy in slot order while summed `_context_size` <= `max_placement_context_bytes`; one kind over budget -> `CONTEXT_LIMIT_EXCEEDED`); a batch of one kind keeps today's single reply shape, a batch of several uses `{"kind_<slot>": <group reply>}`. Then per kind, in slot order, chunk calls while `to_add > boxes so far` (each non-final chunk exactly 64, reading and visible_count identical, reserved = all earlier new boxes); deadline check before each call -> named refusal. Evidence `reply_payloads` = one per call in call order; `derive_selection` replays the same deterministic schedule. Kind cap (`max_placements_per_audit`, `MAX_PLACEMENT_GROUPS`) removed; kinds are bounded by the ledger (64 requirements). Closed grammar keeps one kind (I1) and the 64-box reply bound (frozen V08 protocol; residual).
- F5/F3 design (decided, in progress): a shared deterministic `PlacementSession` in `observation_audit.py` drives both live calls (`audit_service._place_missing_objects`) and replay (`automatic_placement.derive_selection`). Count-reading calls are batches of kinds: greedy in slot order while the summed `_context_size` <= `max_placement_context_bytes`; one kind over the budget -> `CONTEXT_LIMIT_EXCEEDED`. A batch of one kind keeps today's single reply shape; a batch of several uses `{"kind_<slot>": <group reply>}`. Then, per kind in slot order, chunk calls while `to_add > boxes so far` (every non-final chunk exactly 64 boxes; the reading and visible_count are identical; reserved = all earlier new boxes; `already_placed` in the payload). A deadline check before each call after the first refuses `DEADLINE_EXCEEDED`. Evidence `reply_payloads` holds one payload per call, in call order. The kind cap is removed from the vlm_reading planner (`max_placements_per_audit` goes back to base `le=1`, with the I1 doc; the I1 validator at `config.py:7150` and the kind-scaled budget are removed). The sequential `max_passes >= kinds` load check becomes a named runtime refusal. Record bounds are derived from protocol maxima (kinds <= 64 plan edits, <= 999 boxes each). The closed grammar keeps one kind and 64 boxes.
- Next after F5/F3: F4 sequential rounds (`edit_rounds.py`), P3-6, F6 scopes, F7 regressions, Q8, P3-3/4, Q1 note, N084, M2 test, tests, mutants.
- Done (observation_audit, scripts `.tmp/fix282-edit2/edit_oa1.py`, `edit_oa2.py`): `MAX_PLAN_KINDS`/`MAX_CHUNKS_PER_KIND`/`MAX_PLACEMENT_CALLS`; `PlacementCode.DEADLINE_EXCEEDED`; `PlacementLimits.planning_budget_seconds`; grouping without a kind cap for count_reading (only `MAX_PLAN_KINDS`); `PlacementCall`, `PlacementSession` (next_call/parse/record/refuse/first_reply/first_call_index/outcome), `render_placement_call`, `placement_call_schema`, `parse_placement_call_reply`; `_validate_placement` modes single/first_chunk/merged; `count_above_bound` -> `REPLY_BOUNDS`; `finalize_placements(original_prompt=)` coverage -> `COUNT_UNESTABLISHED`; `_cross_kind_refusal` has no kind count; reading system text rewritten. Chunking only for count_reading (closed grammar keeps REPLY_BOUNDS).
- Next: audit_service loop on the session + deadline (`started` from the audit start), constructor check; automatic_placement replay + record bounds + max bytes + encode refusal + check_selection area-sum precheck; reviewed_placement bound; requirement_runtime budget; config revert (`le=1`, drop I1 validator and kind budget, sequential load check -> runtime refusal, AutomaticAddSettings doc); profiles back to `max_placements_per_audit: 1`.
- Done (`edit_as.py`, `edit_ap.py`, inline): audit_service session loop + Q4 deadline (`started` at audit start; refuse `DEADLINE_EXCEEDED` when elapsed + (1+repairs) x call timeout > budget; constructor refuses count_reading without a budget); automatic_placement replays stored payloads through `PlacementSession` (missing/extra/unparsable -> PROPOSAL_INVALID; `_raise_refusal` keeps the ordinal mapping; NOT_ATTEMPTED -> PROPOSAL_INVALID; reply digest = payload of the kind's first call), record bounds `MAX_PLAN_KINDS`/`COUNT_VALUE_MAX`, `AUTOMATIC_PLACEMENT_MAX_BYTES` 2 MiB (derived), `encode_record` -> `automatic_add_record_bounds`, `automatic_add_deadline_exceeded`, overlap check by painting the compressed edge grid (exact; no O(n^2)); P3-6 comment (placement jobs run one route, no fallback); reviewed_placement evidence bound `MAX_PLACEMENT_CALLS`; requirement_runtime passes `planning_timeout_seconds` as the budget.
- Next: config revert (`le=1`, drop I1 validator + kind-scaled budget, sequential load check -> runtime refusal, AutomaticAddSettings doc, `execution.max_edit_rounds` hidden default), profiles `max_placements_per_audit: 1`; then F4, F6, F7, Q8, P3-3/4, Q1, N084, M2, tests, mutants.
- Done (`edit_cfg.py`, `edit_profiles.py`): config `max_placements_per_audit le=1`, I1 validator and kind-scaled budget dropped, sequential pass-count load check replaced by the runtime refusal `multipass_pass_limit_exceeded`, `execution.max_edit_rounds` default 1 + correction runtimes must state it; dev/h200/r3-gen-8gb back to `max_placements_per_audit: 1` with deadline comments; external-qwen/services comments restored to the I1 wording.
- Done (F4, `edit_rpe.py`): `run_reference_passes` re-edits a sequential pass whose only violated mandatory requirements are owned by that pass's edits (`_pass_retryable` via `round_scope`), same editor, from the failed candidate, up to `effective_edit_rounds`; `edit_rounds_exhausted`/`edit_round_scope_unsupported` named; each entry has its own ordinal/call tags; deadline windows count retries; validator `_re_edited` admits a NOT_COMPLETED entry only when followed by the same object scope. Route double in `test_openai_images_production_and_geometry` patches `run_edit_rounds` (probe returns a non-result). Fixtures exclude `planning_budget_seconds`. Tests appended to `test_fix282_edit_rounds.py` (sequential rounds, max, present-kind loss, validator, M2).
- Next: fix remaining test failures, then F6, F7, Q8, P3-3/4, Q1, N084, tests, mutants.
- Done (tests, `edit_numerals.py`, `edit_count_reading.py`, rewrite): `test_fix282_numerals.py` (joined tokens unreadable, word numerals unquantified, Hypothesis: whole-token anchoring, digit never read out of a longer number, digit-free span never establishes delta/total, coverage), `test_fix282_count_reading.py` (F1/F2 rows), `test_fix282_multi_kind.py` rewritten for `PlacementSession` (batched call, split by context, deadline refusal Q4, no kind cap F5 + `MAX_PLAN_KINDS` refusal, coverage refusal, multi-call evidence). Backup `.tmp/fix282-edit2/multi_kind_before.py`.
- Next: D4 chunk tests (>64 boxes) + record bounds + config tests; then F6, F7, Q8, P3-3/4, Q1, N084, Ruff/mypy, mutants, audit.
- Done: `test_fix282_chunking.py` (D4), `test_fix282_bounds.py` (grid-painter property, record bounds G02, `max_placements_per_audit` pinned, explicit `execution.max_edit_rounds`). F6 scopes: `add_counts.py`/`edit_rounds.py` added to the four lists (scope test 82 passed). Dev and r3-gen-8gb `generation_pipeline.correction.max_edit_rounds` 1 -> 2 (282c). F7: WP9/VLM/Claude/FLUX groups already pass; fixed `test_wp8_live_process` (window covers one round: `max_edit_rounds: 1` in that test) and `test_support_preview_operator[9]` (dev cap is now the SAM ceiling 128, so the test lowers the cap to 8 before the parent job is bound). Base `88ce3fad` run of the same nine files: only the two known dev-digest failures.
- Q8 finding: H200 is `review.mode: automatic`; config refuses non-production routes in the chain, and FLUX.2-Klein/Qwen are `production_eligible: false` (unqualified, decision 271). Probing the 283a chain.
- Next: Q8 decision, re-pin digests (profile pins + gate `BASE_EDIT_BUNDLE/OUTCOME/NO_OP`: only `policy_sha256` differs, CorrectionPolicy defaults `None`), P3-3/4 README labels, Q1 note, N084, docs, Ruff/mypy, mutants, audit.
- Done: Q8 kept `fallback_service_ids: []` on H200 (blocked: automatic review refuses non-production routes; 283a chain refusal test in `test_fix282_bounds.py`). Re-pinned `test_auto_reference_off_golden.py` (9 profile digests + gate bundle/outcome, one-line reason each); F7 set + bounds: 514 passed (bt16). Docs: configs/README (rounds-off labels, dev 720 s planning arithmetic, Qwen-fallback example budgets, max_placements_per_audit row, dev job timeout), docs/editors.md (stale QPREF rounds text), architecture, prompts/README, R3-auto-add (anchoring, chunking, batching, new reasons, P3-2 residual), N083 -> N084 (Q1 card data) + index + links. Ruff fixed (I001 x2, B905 strict zip, C400, E501 x2 via format; 6 files reformatted), then clean; mypy clean (266 files). Q6/Q7 not cheap (runtime acceptor lacks settings): residual.
- Next: focused run bt17 (47 files, `focus.txt`), mutants M1-M8 in `.tmp/fix282-edit2/mut`, Attempt 2 summary section (audit, scopes, stale routes, base/head lists, re-pins, residuals, not_run), delete scratch.
- Done: bt17 15 failures, all stale attempt-1 kind-cap tests (restored the base I1 forms in `test_missing_object_placement.py`, replaced two `test_automatic_add_config.py` tests, expected limits gain `planning_budget_seconds`) plus the wire-code copy (`wp8_grounding.PLACEMENT_WIRE_CODES` gains `placement_deadline_exceeded`). An API-user sweep found 8 modules outside `focus.txt`; `test_r3_semantic_attestation.py` called `_place_missing_objects` without the new `started` keyword (3 tests; fixed). Mutants M1-M8 run.

### Attempt 2 result

| Item | Fix | Tests |
|---|---|---|
| F1 | A digit-free span supports only `unquantified`/`ordinal`; `delta`/`total` need >=1 numeral, all equal to the value; coverage refusal when a prompt numeral lies outside every numeral-bearing span (`add_counts.reading_supported`, `prompt_numerals_covered`, `finalize_placements(original_prompt=)`) | `test_fix282_numerals.py`, `test_fix282_count_reading.py` |
| F2 | Whole-token anchoring (`_anchored_starts`; joined numerals form one unreadable token) | same + Hypothesis: anchoring, no digit read out of a longer number, digit-free never establishes delta/total |
| F3 | Reading path chunks a kind above 64 boxes (calls of exactly 64, last the rest, same reading and visible count, earlier boxes reserved, merged validation); >999 -> `REPLY_BOUNDS` by name; closed grammar keeps 64 | `test_fix282_chunking.py` |
| F4 | `run_reference_passes` re-edits a pass whose only violated mandatory requirements are its own edits, same editor, from the failed candidate, up to `effective_edit_rounds`; `edit_rounds_exhausted`/`edit_round_scope_unsupported` | `test_fix282_edit_rounds.py` |
| F5 | No kind cap: `PlacementSession` batches kinds by `max_placement_context_bytes` (`kind_<slot>` replies), drives live calls and `derive_selection` replay; `max_placements_per_audit` back to `le=1` (I1); sequential pass count is the runtime refusal `multipass_pass_limit_exceeded` | `test_fix282_multi_kind.py`, `test_fix282_bounds.py` |
| F6 | `add_counts.py`, `edit_rounds.py` added to the four hash-scope lists | `test_evidence_hash_scopes.py` (bt18 green) |
| F7 | See base/head lists below | bt16, bt18, bt22 |
| Q4 | Deadline before each further call: elapsed + (1 + repairs) x call timeout > `planning_timeout_seconds` -> `placement_deadline_exceeded` / `automatic_add_deadline_exceeded`; constructor refuses count reading without a budget | `test_fix282_multi_kind.py` |
| Q8 | Blocked: H200 keeps `fallback_service_ids: []`; automatic review refuses non-production routes and the chain needs three candidate stages in the job budget | `test_the_h200_283a_chain_is_refused_while_its_routes_are_unqualified` |
| P3-6 | Verified: automatic record binds `ordered_service_ids[0]`; store refuses re-dispatch (`correction_jobs.py:1297`) | `test_dispatch_race_and_fallback_never_rearms` (existing) |
| P3-3/4 | `configs/README.md` per-profile rounds (2 or "rounds off"); dev and r3-gen-8gb generation correction rounds 2 (282c) | golden re-pins |
| Q1, N084 | PM card data in N084 (renamed from N083; index and links fixed); dev `vlm_reading` provisional (D8) | docs |
| P3-2 | Residual documented (ordinal span read as `delta` 2 adds 2) | - |
| Q6/Q7 | Not cheap (runtime acceptor lacks the `count_reading` settings): wording residual, fails closed | - |
| Record | `AUTOMATIC_PLACEMENT_MAX_BYTES` 2 MiB derived; oversize -> `automatic_add_record_bounds`; exact grid-paint overlap check | `test_fix282_bounds.py` (Hypothesis) |

Checks (worktree `src`, import origin asserted):
- Ruff: first run 7 errors, "6 files would be reformatted, 63 files already formatted"; after fixes "All checks passed!", "69 files already formatted". Re-check of the 4 files edited afterwards: "All checks passed!", "3 files already formatted", "1 file already formatted".
- mypy: "Success: no issues found in 266 source files" (rerun once after the `wp8_grounding.py` edit, same result).
- bt17 (47 focus files): 15 failed, 5980 passed, 14 skipped; bt18 (3 fixed files + hash scopes + multipass + `test_fix282_*`): 4029 passed; bt22 (8 API-user modules outside the focus list): 608 passed.

F7 base vs head (the nine F7 files): base `88ce3fad` 2 failed (`test_auto_reference_a9[configs/dev.yaml]`, `test_auto_reference_off_golden[configs/dev.yaml]`, stale base dev pin), 504 passed; head before fixes 21 failed (9 a9 retry digests, 9 off-golden profile digests, gate bytes, wp8 candidate window, `support_preview[9]`); head after fixes 0 failed, 514 passed.

Re-pins (`test_auto_reference_off_golden.py`, one-line reason each in the file): 9 profile digests and gate `BASE_EDIT_BUNDLE`/`BASE_EDIT_OUTCOME`, only `policy_sha256` changes because `CorrectionPolicy.max_edit_rounds`/`max_reference_images` default to `None` (282c, D7); the no-op outcome keeps its pin.

Mutants (scratch copy, focused tests, `-x -n 2`; exit 2 = xdist stop after a failure): M1 digit-free span establishes delta/total, killed (1 failed); M2 span cuts a numeral token, killed (2); M3 chunk not capped at 64, killed (1); M4 chunk drops reserved boxes, killed (1); M5 batching ignores the context budget, killed (1); M6 no planning deadline check, killed (1); M7 one extra edit round, killed (2); M8 correction runtime may omit `max_edit_rounds`, killed (2).

Configuration audit (attempt-2 literals and settings):

| Item | Config path / location | Validation | Example | Override or failure test | Class |
|---|---|---|---|---|---|
| `COUNT_VALUE_MAX` 999 | `add_counts.py` | parser bound, named refusal | - | `test_fix282_chunking.py` | protocol-bound |
| `MAX_COUNT_SPAN_CHARACTERS` 256 | `add_counts.py` | reply schema | - | numerals tests | protocol-bound |
| `MAX_ADDED_INSTANCES`/`MAX_REPLY_BOXES` 64 | `observation_audit.py` | frozen V08 reply | - | chunking tests | protocol-bound |
| `MAX_PLAN_KINDS` 64, `MAX_CHUNKS_PER_KIND`, `MAX_PLACEMENT_CALLS` | `observation_audit.py` | ledger bound, derived | - | multi_kind `MAX_PLAN_KINDS` refusal | protocol-bound |
| `AUTOMATIC_PLACEMENT_MAX_BYTES` 2 MiB | `automatic_placement.py` | derived from the bounds | - | `test_fix282_bounds.py` | protocol-bound |
| `MAX_AUTONOMOUS_PLACEMENT_GROUPS` 1 / `max_placements_per_audit le=1` | `placement_planning.max_placements_per_audit` | `le=1` | all profiles 1 | `test_placements_per_audit_stays_one`, H2 tests | safety-bound (I1) |
| `execution.max_edit_rounds` | `execution.max_edit_rounds` | `ge=1 le=100`; correction runtimes must state it; window must cover every round | dev/h200/correction.example/r1-private 2, others 1 | `test_a_correction_runtime_must_state_its_edit_rounds` | configurable |
| `planning_timeout_seconds` (placement budget) | `correction.service.planning_timeout_seconds` | existing bounds | dev 720 | `test_runtime_passes_the_configured_limits_to_the_auditor`, deadline test | configurable |
| `max_placement_context_bytes` | `correction.review.automatic_add.max_placement_context_bytes` | existing; provisional 4096 | dev 4096 | batching split test, 8192 override test | configurable |
| `max_plural_candidates` | SAM settings | wire ceiling 128 | dev 128 | `support_preview[9]` | configurable (128 ceiling protocol-bound) |
| candidate window 1400 | `candidate_policy` windows | covers every round | dev | `test_wp8_live_process`, bounds test | configurable |
| `fallback_service_ids` | `candidate_policy.fallback_service_ids` | production-route check | dev `[]`, h200 `[]` | 283a refusal test | configurable |

Stale routes (re-qualification owed): FLUX.2: requalify on dev in the GPU round. Qwen-Image-2.1: stale, requalify off the dev machine (decision 280). Gemini: requalify in the GPU round within the paid budget.

Residuals: Q5 no same-editor rounds after a sequential multi-kind plan beyond the pass's own edits; Q6/Q7 reason wording; P3-2 ordinal read as `delta` 2; closed grammar keeps the 64-box reply bound; D6 has no load-time token cross-check; earlier-round pixels may drift inside later cumulative support (whole verification checks the final image).

not_run: live VLM count reading per language, FLUX.2 rounds on the 8 GB GPU, H200 fallback chain (blocked, Q8), Gemini paid calls; full suite (Ubuntu CI is canonical); Windows/Ubuntu manual CI. Mutant replays of attempt 1 not_run (targets changed; new mutants cover them).

## Attempt 3 (opus-fix282-edit3, Claude Opus 5.5, effort high)

Brief: RR1, RR2 (P2) and RR3-RR6 (P3) from the delta re-reviews. Head `cf427eb7`.

### Progress log

- Read: Attempt 2 section, both re-reviews, `candidate_coordinator` route loop and exhaustion exits, `automatic_review.settle_automatic_exit`, `correction_jobs.transition` (timeline = append-only `correction_events`), `automatic_placement` record and verify path, `reference_pass_execution`, `edit_rounds`.
- RR1 design (option b): a placement job (automatic ADD or F4 child) runs only route 0, so every other configured route (ordered extras and `fallback_service_ids`) is skipped. The coordinator now names the skip: the `CANDIDATE_RUNNING` timeline event carries `fallback_not_applicable_to_placement`, and every automatic exit of such a job lists it in the disposition reason codes. The record is unchanged (hash-scoped bytes and golden digests stay).
- RR2 design: drop the `sequential` gate in `run_reference_passes` (`_pass_retryable` is mode-agnostic), so a reference-overflow multipass gets same-editor rounds; `round_scope` returns a named reason for `sent_resize` instead of a silent `None`. Next: check `correction_pipeline._re_edited` (l.637) is mode-agnostic, then implement and sweep the bypass paths.
- Done (code + tests green): RR1 `PLACEMENT_FALLBACK_NOT_APPLICABLE` in `candidate_coordinator.py` (`_placement_route_note`; both CANDIDATE_RUNNING transitions; `_automatic_exit` extra reasons); tests in `test_automatic_add_runtime.py` (15 passed). RR2: `edit_rounds.round_skip_reason(..., within=)`, `_retry_shaped`, constants `ROUND_SCOPE_UNSUPPORTED`/`ROUNDS_NOT_APPLICABLE_RESIZED`; named at first exit, in-loop exit, after-loop exit; `reference_pass_execution` drops both `sequential` gates and names the non-retryable pass exit; tests in `test_fix282_edit_rounds.py` (77 passed with `test_reference_pass_execution.py`).
- Next: name a retry-shaped whole-request failure (single-pass `_verify_whole`, multipass l.401) as `edit_round_scope_unsupported`; docs (`config.py` docstring, `configs/README.md`, editing docs, N084 RR4 residual); RR3/RR5 fix-or-residual; RR6 row; focused run; Ruff/mypy; mutants; cleanup. (All done; see the result below.)

### Attempt 3 result

| Item | Fix | Tests |
|---|---|---|
| RR1 | `candidate_coordinator.PLACEMENT_FALLBACK_NOT_APPLICABLE` (`fallback_not_applicable_to_placement`): when more than one route is configured, a placement job's `CANDIDATE_RUNNING` timeline event and every automatic exit disposition name the skip; record bytes unchanged | `test_automatic_add_runtime.py`: fallback skipped by name (technical failure, unverified completion, unsupported route), no note without a fallback or a placement |
| RR2 | Reference-overflow multipass now runs rounds (both `sequential` gates removed; `_pass_retryable`, `_re_edited` are mode-agnostic); `round_scope` returns `None` for `sent_resize`, and `round_skip_reason` names every skip | `test_fix282_edit_rounds.py`, parametrized over sequential and overflow modes |
| RR3 | Residual (not local): the placement budget counts from the audit start, not the planning stage start; threading the stage deadline crosses runtime, planner and audit invocation. It fails closed: an overrun refuses as `placement_deadline_exceeded`, and the stage timeout still bounds the job | - |
| RR4 | Residual documented in N084 (plan-wide numeral cross-check; a span may cite another noun's numeral) | - |
| RR5 | `_admit_chunk` refuses a chunk's own `forbidden_conflict` (`CONFLICTS_WITH_NEGATION`) and a changed host (`anchor_keep_index` or anchor presence) as `COUNT_INCONSISTENT`; scene and existing-box jitter stays a residual (N084) | `test_fix282_chunking.py`: negation-conflict chunk, host-change chunk |
| RR6 | Row 270 marked historical (attempt-1 N083 path, hash no longer applies) | - |

RR2 sweep (every path where a retry-shaped result can stop without a further round):

1. Single-pass first exit: `edit_rounds_not_applicable_resized` or `edit_round_scope_unsupported`.
2. Single-pass in-loop exit when the next scope is `None`: named by `round_skip_reason`.
3. After the loop: `edit_rounds_exhausted`, else the named skip.
4. `max_rounds == 1`: rounds are off by configuration, so nothing is skipped and no code is added (tested).
5. Automatic references: `edit_round_scope_unsupported`, in single-pass (`run_edit_rounds`) and in multipass (the retryable pass exit, now using the constant instead of a repeated string).
6. A non-sequential (reference-overflow) multipass: runs rounds now.
7. A multipass pass that is not retryable (lost earlier kind, inexact scope, resized): named through `round_skip_reason(..., within=scope.edit_ids)`.
8. A whole-request failure (single-pass `_verify_whole`, multipass whole): `edit_round_scope_unsupported` when rounds are above 1.
9. Cancel and deadline: already named (`edit_rounds_cancelled`, `edit_rounds_deadline_unavailable`, `multipass_cancelled`, `multipass_deadline_budget_unavailable`).
10. A result that is not retry-shaped keeps its own reasons; it is not a round skip.
11. Production callers: only the Gemini route (`gemini_correction_route.py:466/536`) and the OpenAI Images route (`openai_images_correction_route.py:580/632`), both through `run_reference_passes` then `run_edit_rounds`.

Docs: `config.py` `CorrectionCandidatePolicySettings` docstring, `configs/README.md` (fallback paragraph), `docs/editors.md` (named round skips, placement note), N084 (RR1, RR2, RR4, RR5).

Configuration audit: Configuration impact is none (no new or changed setting). The new literals are wire reason codes:

| Literal | Location | Class | Test |
|---|---|---|---|
| `fallback_not_applicable_to_placement` | `candidate_coordinator.py` | protocol-bound | RR1 tests |
| `edit_rounds_not_applicable_resized` | `edit_rounds.py` | protocol-bound | `round_skip_reason`, resized first result |
| `edit_round_scope_unsupported` (now also used for skips) | `edit_rounds.py` | protocol-bound | sweep tests |

`execution.max_edit_rounds` and `fallback_service_ids` are unchanged; see the attempt-2 audit rows.

Mutants (scratch copy of `src tests prompts configs contracts scripts tasks`, focused test file, `-x -n 2`; exit 2 = stop after a failure):

| Mutant | Result |
|---|---|
| M1: placement fallback note dropped | killed (1 failed) |
| M2: resized skip returns `None` | killed (2) |
| M3: overflow multipass gets no rounds | killed (2) |
| M4: `within` pass-scope check dropped | killed (2) |
| M5: chunk negation conflict ignored | killed (1) |
| M6: chunk host change ignored | killed (1) |

Checks:
- Ruff on the 9 changed Python files: the first run found 1 import-order error, and `format --check` reported "1 file would be reformatted, 8 files already formatted". After the fix: "All checks passed!", "9 files already formatted".
- mypy: "Success: no issues found in 266 source files".
- Focused run, with the import origin asserted as the worktree `src`. It covered the 67 `test_*.py` files that import `edit_rounds`, `reference_pass_execution`, `candidate_coordinator`, `correction_pipeline` or `observation_audit` (this includes `test_json_depth.py`), plus `test_evidence_hash_scopes.py`; `tests/fixtures/*probe.py` was excluded.
  - Result: "7221 passed, 2 warnings in 1565.03s".
  - A first run was stopped at 91% by the tool time limit, with no failures up to that point. The rerun above also covers a later one-line change in `reference_pass_execution.py`, where a reason string was replaced by its equal constant. Ruff passes on that file.

not_run: live VLM, editors and GPU (unchanged from attempt 2); the full suite (Ubuntu CI is canonical); Windows and Ubuntu manual CI; replays of attempt-2 mutants (their targets changed only where the new mutants cover them).

### Attempt 3 handoff

- **Current status:** RR1, RR2, RR5 and RR6 are fixed and tested. RR3 and RR4 are recorded as residuals. Nothing is committed; the PM commits.
- **What was already done:** the code, tests, docs and N084 described above; the focused run, Ruff, mypy and 6 mutants; scratch deleted.
- **What the next agent must do:** a delta review of the attempt-3 lines. At acceptance, the PM records the reason codes in `implementation-notes.md`.
- **What must not be repeated:** the focused run (7221 passed on these bytes), Ruff, mypy and the mutants above.
