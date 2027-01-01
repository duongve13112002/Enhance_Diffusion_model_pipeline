> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ADD-EDITOR-PLACED: optional editor-placed ADD mode (no boxes, no mask)

## Task brief

- **Task name:** R3-ADD-EDITOR-PLACED
- **Responsible role:** `opus-editor-placed`, implementer
- **Task difficulty and assigned model:** high risk (architecture, plan contract, first automatic ADD pass); Claude Code, Claude Opus 5.5 (`claude-opus-5-5`)
- **Reasoning effort and reason:** high (set by the brief).
- **Preloaded skills:** none loaded (config-audit, handoff-report available).
- **Objective:** `correction.review.automatic_add.placement_mode` `boxes` (default) | `editor_placed`; `editor_placed {pass_policy unverified|visual, timeout_seconds}`; region kind `editor_placed` on ADD edits only; mask-free routes only; `unverified` ends COMPLETED_UNVERIFIED `editor_placed_preservation_unverifiable`; `visual` passes only on SATISFIED mandatory requirements plus a strict digest-bound exterior `no_change`.
- **Requirements:** R-193, R-194, R-195, R-235, R-050, R-248, R-073, R-218.
- **Decisions:** 289a, 291a, 297a, 148, 282, 185/186/191, 130.
- **Base:** `e7567783` (worktree `.tmp/worktrees/r3-editor-placed`, branch `r3-editor-placed-20261013`).
- **Constraints:** worktree only; no `.git` writes; CPU only; labelled doubles; defaults byte-identical.

## Progress log (attempt 1)

- Session 1 read: CLAUDE.md, EDITOR_VLM_RULES, PLATFORM_GPU_RULES, AGENT_TASK_TEMPLATE, LESSONS digest, pre-mortem, R3_ADD_OPTIONS_TASK (option 2 inventory/design), AUDIT_PLAN contract (0.5/V06), audit-plan prompt, REQUIREMENTS rows.
- Code read (base `e7567783`): `audit_plan.py` whole; `observation_audit.py` 440-850 (`assemble_audit_plan`, `_append_placement_edit`); `audit_service.py` 300-780 (`_audit_observation_first`, `_place_missing_objects`, `_finish`); `automatic_placement.py` 1-340.
- Re-verified at base: `RegionKind` `audit_plan.py:89`; GLOBAL permission check `audit_plan.py:678-691`; placement authority check `audit_plan.py:651-667` (only PLACEMENT regions); `PlacementPlanData` requires ADD groups on PLACEMENT regions (`audit_plan.py:736-762`). Correction to the option-2 inventory: `audit_plan.py:647-650` is the RESHAPE_POSE rule; ADD-needs-PLACEMENT comes from `assemble_audit_plan` (`observation_audit.py:614-642`: an `add_missing_object` without an accepted placement routes to REVIEW) and `PlacementPlanData`.
- The observation-first audit builds every region in application code (`observation_audit.py:643-740`); the VLM never emits a region, so the plan prompt `AUDIT_PLAN_V06` needs no new instruction for the observation-first path (to confirm for the legacy single-call path).

- Session 2 read (base): coordinator 760-960 (G16/G17 order), 1500-1570 (`_is_placement_job`, `_eligible_routes`); `config.py:5218-5331` (`AutomaticAddSettings`, `_OPTIONAL_AUTOMATIC_ADD_KEYS`, `CorrectionReviewSettings`); `editor_contracts.py:663-715` (`editor_support_issues`, called by `EditRequest` validator `:564` and `correction_pipeline._contract_preflight:2021`); operator `register_automatic_plan` `correction_review_operator.py:1341-1600`; `support_assembly.py:994-1081` (`resolve`: an unknown kind falls into the GLOBAL `else`), `:1645-1748` (`RegionBinding` map, mask sent iff transport not NONE); `technical_verifier.py:119-653` (no support mask on a local edit = `OUTSIDE_SUPPORT_CHANGES` UNVERIFIABLE, outcome NEEDS_REVIEW unless mode `off`); `correction_pipeline.py:1270-1565` (visual verifier runs only when technical PASSED; result gate inputs); `result_gate.py` whole; `requirement_runtime.py:300-554` (auditor composition, `placement_limits_from_settings`); `audit_service.py:150-200,370-553`.
- Sites that construct a NONE-transport request: `images_edit_qualification.py:2565` (probe without native mask), `qwen21_qualification.py:2478`, `gemini_reference_smoke.py:1138`, `flux_prompt_preflight.py:174` (a `SimpleNamespace` view, not an `EditRequest`). The 3.1 fix must keep the qualification probe valid: to check whether its capability is ever mask-bound when `probe.native_mask` is false.
- `AuditPlanValidationContext` builders: `audit_service.py:188`, `automatic_placement.py:623,1256`, `auto_reference_synthesis.py:886`, `correction_review_operator.py:2081,2297,2952`, `reviewed_authorizations.py:693,847`, `reviewed_placement.py:396`, `wp8_live.py:640`. Only `reviewed_authorizations.py:2537` dumps it (`audit_context` of an authorization digest): a new field must be excluded at its default.

## Design (attempt 1)

- **Ordinary executable plan, no placement record.** An editor-placed ADD is an AuditPlan whose ADD edit references one `RegionKind.EDITOR_PLACED` region per added kind (no box, no SAM text, no selection, no parent, `target_entity_ids` = the not_observed `entity_added_*`). No `PlacementPlanData`, no AUTOMATIC_PLACEMENT artifact, no boxes; the job follows the non-placement automatic path (`register_automatic_plan` with `placement_job` false).
- **Trusted permission.** `AuditPlanValidationContext.editor_placed_permitted: bool = False` (excluded from dumps at False). `RegionProposal.validate_kind_shape` gets an explicit EDITOR_PLACED branch; `validate_with_context` refuses EDITOR_PLACED unless permitted, on any operation other than ADD, mixed with any other region kind on the same edit, or on a plan that also has a GLOBAL region or edit. Builders on the editor-placed path derive the flag from the resolved config (`editor_placed_mode(resolved)`); every other builder keeps False, so a box path never accepts it.
- **Schema version.** `_PlanData.schema_version: Literal["0.5", "0.6"]`; `editor_placed` requires 0.6 and 0.5 rejects it; the assembler emits 0.6 only for an editor-placed plan (0.5 otherwise, byte-identical). Prompt `AUDIT_PLAN_V06` stays for the legacy single-call path, which never emits the kind (permission False there); contract/prompt docs get the 0.6 row.
- **Planning.** In `editor_placed` mode the observation-first auditor skips `_place_missing_objects` (zero placement calls) and `assemble_audit_plan(..., editor_placed=True)` turns each `add_missing_object` proposal into an editor-placed ADD edit. The Claude auditor (other branch owns it) keeps the default (no editor-placed edits): its ADD stays REVIEW, recorded.
- **Routes.** `_first_eligible_service_id(..., editor_placed=True)` skips a route whose qualified capability has mask transport other than NONE; when no route is eligible `register_automatic_plan` refuses `G34 editor_placed_route_mask_bound`; support assembly refuses an EDITOR_PLACED plan on a mask-bound capability with `editor_placed_route_mask_bound` (second line). `editor_support_issues`: a NONE selection on a mask-bound capability is `MASK_TRANSPORT_UNAVAILABLE` (3.1).
- **Support.** EDITOR_PLACED resolves to the full canvas (its permission envelope: the object may land anywhere), never via the GLOBAL branch and never with a global approval; a protected region therefore conflicts (fail closed). `RegionBinding.support_kind` new `RegionSupportKind.EDITOR_PLACED`.
- **Verification.** `TechnicalVerificationRequest.editor_placed: bool = False`; when true `OUTSIDE_SUPPORT_CHANGES` is UNVERIFIABLE (reason names editor placement) whatever the mode, outcome NEEDS_REVIEW. Pipeline: when the only non-passing technical check is that one and the policy is `visual`, run the visual verifier and then the new exterior verdict (`editor_placed_exterior.py`, strict schema, `loads_bounded`, reply echoes `request_sha256`; source/candidate digests bound). `ResultGateInput.editor_placed` (policy plus optional verdict): `unverified` -> NEEDS_REVIEW `editor_placed_preservation_unverifiable`; `visual` -> PASSED only if every applicable mandatory requirement is SATISFIED, no preservation/new-issue/uncertainty/disagreement, trusted verifier, and the verdict is `no_change` and bound; VIOLATED -> NOT_COMPLETED; `changed` -> NOT_COMPLETED `editor_placed_exterior_changed`; anything else NEEDS_REVIEW with the unverifiable reason. `FinalResultDecision.editor_placed_policy` stamp (excluded at None).
- **Coordinator.** An editor-placed automatic job whose result is reviewable exits through `_automatic_exit(..., "G38", "editor_placed_preservation_unverifiable")` (COMPLETED_UNVERIFIED); a PASSED result follows the normal pass path.
- **Composition (decision 295).** The count check stays inside the visual verifier's requirement checks (same interface); the exterior verdict is a separate injected callable.

### Session 3 findings (base code)

- Dev FLUX.2 route `flux2-klein-images-edit` (`configs/dev.yaml:235-250`) has `mask_encoding: openai_alpha` (native mask): it does **not** qualify for `editor_placed`. The `none` routes are `qwen-image-images-edit`, `qwen-image-base-images-edit`, `qwen-image-2048-images-edit` (`dev.yaml:290,355,412`), none of them ordered in dev (decision 280). The external vLLM-Omni FLUX.2 Klein examples are `none`.
- `_first_eligible_service_id` (`correction_review_operator.py:1969`) reads capabilities lazily via `_load_route_capabilities(resolved, sid)`; add an `editor_placed` predicate there.
- Exterior judge client: reuse the route's `visual.complete_inline` (`visual_composition.py:578`, the R3-A3 path, `inline_judgement` leases one client and bounds `timeout_seconds` by the deadline, `auto_reference_audit.py:150-191`). The Claude transport refuses inline calls under escalation (`claude_visual_transport.py:153-157`): a refusal is unverifiable (fail closed). Wired in `openai_images_correction_route.py:551-563` and `gemini_correction_route.py` through a new `CorrectionEditorRoute.exterior_judge` field.
- Rounds (282c, `edit_rounds.py`): only results whose reason set is exactly `{mandatory_visual_failure, mandatory_requirement_failed}` re-edit; `round_scope` restricts the next pass to owning edits (the missing-part prompt is the scoped pass). So under `visual` a VIOLATED requirement must keep exactly those reasons (no extra editor-placed reason), and `changed` / unverifiable exterior verdicts must not be retry-shaped.
- Coordinator: `_is_reviewable` (`candidate_coordinator.py:2173`) requires technical PASSED; an editor-placed result has technical NEEDS_REVIEW, so the exit for it must be added before the generic not-retry-safe G23 (`:1059-1085`). `settle_automatic_exit` is `automatic_review.py:673`.
- Config cross-validation lives in `RuntimeSettings.validate_placement_planning` (`config.py:7290-7322`): `automatic ADD placement requires enabled placement planning` is a boxes requirement.

### Design refinements (session 4, supersede the bullets above where they differ)

- The visual verifier runs for an editor-placed result under **both** policies when the technical report is the editor-placed shape (`is_editor_placed_technical`: flag set, outcome NEEDS_REVIEW, `OUTSIDE_SUPPORT_CHANGES` UNVERIFIABLE, every other check PASSED/NOT_APPLICABLE): ranking (`read_ranking`) and decision 289a need the requirement verdicts. The exterior judgement runs only under `visual` and only when the gate would otherwise pass (no wasted call).
- `_is_reviewable` accepts PASSED or the editor-placed shape. G38 `editor_placed_preservation_unverifiable` (`UNVERIFIED_ELSE_TERMINAL`) delivers the best ranked candidate as COMPLETED_UNVERIFIED.
- Gate: VIOLATED keeps exactly the retry reasons (rounds 282c); `changed` -> NOT_COMPLETED `editor_placed_exterior_changed` (not retry-shaped); any other non-`no_change` -> NEEDS_REVIEW `editor_placed_exterior_unverifiable` + `editor_placed_preservation_unverifiable`; `unverified` -> NEEDS_REVIEW `editor_placed_preservation_unverifiable`. `FinalResultDecision.editor_placed_policy` refuses PASSED under `unverified`.
- Exterior judge client: `CorrectionEditorRoute.exterior_judge` = the route's `visual.complete_inline`; absent judge under `visual` = unverifiable.
- `ordinal_requests`, `count_reading`, area/aspect, `max_placement_context_bytes`, review-page keys and `placement_planning` are box-planning settings (`observation_audit.py:3060-3269` placement functions only); in `editor_placed` they stay required (one profile switches modes) and are documented as box-mode-only. PM decision pending user review (recorded in Problems).

## Configuration impact

| Setting | Schema | Default / exclusion | Validation / refusal | Profile / example |
|---|---|---|---|---|
| `correction.review.automatic_add.placement_mode` | `AutomaticAddSettings.placement_mode: Literal["boxes","editor_placed"]` | `boxes`, excluded at default (digests unchanged) | optional key; unknown literal refused | `configs/dev.yaml` stays default; example in `configs/examples/` comment block + `docs/` |
| `...automatic_add.editor_placed.pass_policy` | `EditorPlacedSettings.pass_policy: Literal["unverified","visual"]` | `unverified` (decision 291a), excluded at default | strict literal | example |
| `...automatic_add.editor_placed.timeout_seconds` | `EditorPlacedSettings.timeout_seconds: float` | required, no default (deadline choice) | `> 0`, finite, `<= correction.service.candidate_timeout_seconds` | example |
| `editor_placed` block presence | `AutomaticAddSettings.editor_placed: EditorPlacedSettings | None` | None, excluded at None | required iff mode `editor_placed`; refused under `boxes` | example |
| Refusals (`RuntimeSettings` cross-validation) | `config.py` `validate_placement_planning` | n/a | `editor_placed` refuses: `enabled: false`; `placement_fallback: replan`; `multi_kind_mode: sequential`; a `deterministic_composite` preservation strategy on any route in the candidate chain; an audit protocol other than observation-first; the Claude audit role enabled (its auditor ignores the mode) | refusal tests |
| Route eligibility | qualified capability `mask_transport` | n/a | non-NONE routes skipped; none left -> G34 `editor_placed_route_mask_bound` (runtime, capability is a qualification artifact, not static config) | dev FLUX.2 route is `openai_alpha`: does not qualify (reported) |
| Exterior VLM call | reuses the route's visual verifier client and its validated endpoint/model config | n/a | one call per pass, no repair; bounded by `timeout_seconds` and the job deadline | n/a |

No model, device, worker, path or lifecycle setting changes; the exterior call uses the existing visual-verifier lease.

## Fail-closed invariant (stated before code)

An editor-placed ADD executes only when `placement_mode: editor_placed` is configured (trusted context flag), only on an ADD edit whose regions are all `EDITOR_PLACED` (never GLOBAL/PLACEMENT/EXISTING, schema 0.6), only on a route whose qualified capability has `mask_transport` NONE. Its result is PASSED iff policy is `visual` AND every applicable mandatory requirement is SATISFIED by the trusted visual verifier with no preservation/new-issue/uncertainty/disagreement AND a strict exterior reply parses to exactly `no_change` bound to the request, source and candidate digests. Every other outcome is NEEDS_REVIEW/COMPLETED_UNVERIFIED or NOT_COMPLETED; nothing absent, unknown, partial, malformed, injected, refused or timed-out passes.

## Pre-mortem mapping (attempt-1 tests)

| Item | Handling | Test (planned) |
|---|---|---|
| 1.1, 2.2, 5.1, 5.2 | exterior rubric lists identity, lighting, text, unaddressed objects; prompt passed as quoted data; a CPU double cannot prove model behaviour: gate-level test that `changed` never passes; live model resistance `not_run` (GPU/VLM) | gate + prompt-contract tests |
| 1.2, 1.3, 5.3 | count/negative stay mandatory visual requirements: any VIOLATED -> NOT_COMPLETED retry reasons, exterior never consulted | gate tests + Hypothesis pass invariant |
| 1.4 | parser allowlist: exactly `no_change` | Hypothesis + matrix parser test |
| 1.5 | `FinalResultDecision.editor_placed_policy` stamp | decision/coordinator tests |
| 1.6, 7.4 | excluded defaults | config dump + golden tests |
| 2.1, 2.3, 2.4, rank 7 | EDITOR_PLACED needs permission, ADD only, no mix, no GLOBAL | audit_plan tests |
| 3.1, 3.3 | route eligibility + G34 | operator/coordinator tests |
| 3.2 | `editor_support_issues` fix | contract test |
| 3.4 | existing capability identity binding unchanged | existing tests (not re-run beyond focused suites) |
| 4.1 | 0.5 rejects, 0.6 accepts | audit_plan tests |
| 4.2 | support resolves EDITOR_PLACED to full canvas, no mask sent | support test |
| 4.3 | exterior verdict binds request/source/candidate digests | gate test |
| 4.4 | depth inventory row | `test_json_depth.py` |
| 6.1 | technical/exterior always against the original source (rounds keep source) | rounds test |
| 6.2 | deadline gone -> no call, unverifiable | pipeline test |
| 6.3 | one call, no repair | pipeline test |
| 6.4 | existing lease lifecycle (`inline_judgement` finally); resume reuses stored results | `not_run` beyond existing lease tests (recorded) |
| 7.1-7.3 | config refusals | config tests |
| 7.5 | stale evidence listed, never relabeled | task file list |

## Session 4 code progress

- Done: `config.py` (`EditorPlacedSettings`, `AutomaticAddSettings.placement_mode/editor_placed`, `editor_placed_mode` property, `RuntimeSettings._validate_editor_placed`: observation-first audit, no Claude audit role, no `deterministic_composite` chain route, timeout <= candidate timeout; model-level: block required iff mode, `enabled`, no `replan`, no `sequential`). `editor_placed` mode skips the box checks (placement_planning not required).
- Done: `audit_plan.py` `RegionKind.EDITOR_PLACED`, `EDITOR_PLACED_SCHEMA_VERSION`, shape branch + closed `else`, `AuditPlanValidationContext.editor_placed_permitted` (StrictBool, excluded at False), `schema_version: Literal["0.5","0.6"]`.
- Base `AuditPlan.model_json_schema()` sha256 (sorted, compact) = `34fbb4471f77b74313d87fef1932135b748416da5993723e17f1db0b2cc58dad`. It is rendered into the legacy audit prompt and the Claude audit: override `model_json_schema` on `AuditPlan` to drop `editor_placed` and `0.6` (model never emits them), pin the digest in a test.
- Decision (PM decision pending user review): an editor-placed plan holds only editor-placed ADD edits; a request that also needs an existing/global edit routes to REVIEW (open question naming the requirement; no reason code). Grouping by `_target_identity` like `_placement_groups`; NEGATIVE / `_UNPLACEABLE_KINDS` add proposals route to REVIEW.
- Done: plan validation (`_validate_editor_placed`), `AuditPlan.model_json_schema` override (digest test pending), `observation_audit._assemble_editor_placed`, `audit_service` (`editor_placed` ctor flag, permitted context, no placement call), `requirement_runtime._editor_placed_enabled` (placement None, `editor_placed=True`).

### Session 5 findings: invariant I1 (decision 148)

- An ADD "introduces content" (`placement_authority.plan_content`) and executes only under a registry-resolved authority. Sites: `reviewed_authorizations.py` ~1631 (registration + every load) and ~1760 (`_validate_support_evidence`), `support_assembly._preflight` ~740, `candidate_coordinator` ~1455 (`payload_edit_facts`), `reviewed_placement` ~1779.
- Design: new `RegistryResolvedEditorPlacement` (same sentinel/expiry pattern) + `editor_placement_authorizes_plan` (all regions EDITOR_PLACED, all edits ADD, ids and plan digest equal, policy digest equal). `registry.resolve_placement` returns `RegistryResolvedPlacement | RegistryResolvedEditorPlacement | None` so every pass-through caller (routes, rounds, reference passes) carries it; `_resolve_editor_placement` parses the PLAN_REVIEW_BUNDLE itself (never via `_stored_review_binding`, which calls `resolve_placement`: recursion), requires config `editor_placed_mode`, automatic job, live state, deadline, no F4 publication/AUTOMATIC_PLACEMENT. Plan digest = `canonical_plan_sha256` encoding (same as `placement_authorizes_plan`).
- Operator: `_reference_context(..., editor_placed=...)` at the automatic sites (1120, 1434) from config; mypy finds attribute accesses on the widened union.
- PM decision pending user review: editor authority does not require `policy.placement_approval == review_required` (the deployment config is the 289a authority); G28 `automatic_protected_evidence: deployment_attests_no_masks` stays required (no keep boxes exist).

### Session 6 progress (code, not yet checked by ruff/mypy/tests)

- `placement_authority.py`: `RegistryResolvedEditorPlacement`, `plan_sha256_of`, `editor_placement_authorizes_plan`, `authority_authorizes_plan` (F4 or editor).
- `reviewed_authorizations.py`: `resolve_placement` widened; `_resolve_editor_placement` (config editor mode + automatic review, one PLAN_REVIEW_BUNDLE whose plan is schema 0.6 else None; job live/owned/automatic; request digest; prompt/policy digests; plan re-validated with `editor_placed_permitted`; hash); bundle parsing extracted to module `_review_bundle_payload` (depth inventory row may need the new function name); I1 registration site uses `authority_authorizes_plan`; `_validate_support_evidence` editor branch (scope, no candidates/global/preview/relation) and region binding counts EDITOR_PLACED as placement ids.
- `support_assembly.py`: `_preflight` G34-style `editor_placed_route_mask_bound` (mask_transport not NONE), placement ids include editor ids, editor authority branch (job/config/region ids); `_resolve_regions` else-branch asserts GLOBAL|EDITOR_PLACED (full canvas); `_edit_request` map entry.
- `editor_contracts.RegionSupportKind.EDITOR_PLACED`; `r1_cli_manifests` map entry.

### Session 7 progress (code, unchecked)

- `support_assembly`: `diagnostic_support_mask_png` None when any region is EDITOR_PLACED (full-canvas stand-in is never support evidence).
- `technical_verifier`: `TechnicalVerificationRequest.editor_placed` (refuses global/support mask); `TechnicalVerificationReport.editor_placed` (excluded at False; validator: OUTSIDE_SUPPORT_CHANGES must be UNVERIFIABLE); `is_editor_placed_shape(report)`; `verify_raw_candidate` wraps `_verify_raw_candidate` and stamps the flag; the editor-placed branch records UNVERIFIABLE whatever the mode.
- `correction_composition.PipelineTechnicalVerifier`: passes `editor_placed` from region support kinds.
- `visual_composition.build_visual_verification_request`: accepts PASSED or the editor-placed shape.
- Depth inventory: row `_stored_review_binding_uncached` (2103-2111) must move to function `_review_bundle_payload` (same call text).

Gate design (decided): `ResultGateInput.editor_placed: EditorPlacedGateInput | None` (policy, exterior record); validator: technical.editor_placed == (editor_placed is not None). `_apply_result_gate` lets the editor-placed shape through the technical NEEDS_REVIEW stop only with that input; post-transform: PASSED -> `unverified` NEEDS_REVIEW `editor_placed_preservation_unverifiable`; `visual` without record -> NEEDS_REVIEW `editor_placed_exterior_missing` (pipeline then calls the judge once and re-gates); bound `no_change` -> PASSED; `changed` -> NOT_COMPLETED `editor_placed_exterior_changed`; else NEEDS_REVIEW `editor_placed_exterior_unverifiable`+preservation reason; NEEDS_REVIEW adds the preservation reason; NOT_COMPLETED unchanged (rounds). `FinalResultDecision.editor_placed_policy` stamp. Pipeline: `CorrectionEditorRoute.editor_placed: EditorPlacedVerification | None` (policy, timeout, judge) -> `CorrectionPipeline(editor_placed=...)`; editor-placed request without it -> FAILED `editor_placed_policy_unavailable`.

### Session 8 progress (code; mypy src clean except fixed union site)

- Done: `editor_placed_exterior.py` (template `editor_placed_exterior_v01`, `EditorPlacedExteriorRecord`, strict `parse_exterior_reply`, `judge_exterior` one call, `EditorPlacedVerification`, `editor_placed_verification(settings, judge)`); `result_gate` (`EditorPlacedGateInput`, `_editor_placed_decision`, policy stamp).
- Done: pipeline `CorrectionPipeline(editor_placed=...)`; `_editor_placed_refusal` (no policy -> FAILED `editor_placed_policy_unavailable`; composite -> UNSUPPORTED `editor_placed_composite_unsupported`; reference pass with pending requirements or prior masks -> UNSUPPORTED `editor_placed_multipass_unsupported`; rounds pass); technical flag must equal request kind (else `technical_provenance_mismatch`); visual runs on the shape; `_gate` runs one exterior judgement through `_use` when the gate reports `editor_placed_exterior_missing`, re-gates; revoked lease at gate -> `_revoked`; same in `verify_multipass_whole`.
- Done: `CorrectionEditorRoute.editor_placed` (replaces the earlier `exterior_judge` plan); composer passes it; openai_images + gemini builders set it only when capability `mask_transport` is NONE (Gemini VISUAL_HINT is mask-bound).
- Done: `reference_pass_execution` refuses an editor-placed plan before multipass planning (`editor_placed_multipass_unsupported`); `reviewed_authorizations.validate_destination_now` editor branch (job live, no proposal/dispatch/route binding).
- Decided: G38 fires only when the gate reasons are exactly `(editor_placed_preservation_unverifiable,)` (all else PASSED); any other NEEDS_REVIEW keeps its own exit. Rounds: an editor-placed round ending with exactly that reason also gets the whole-request verification (`edit_rounds.py:210`), like a PASSED round.
- Risk (record): a VIOLATED count requirement re-runs the owning ADD edit on the previous final (scoped pass = missing-part prompt); the editor may add the full count again; the whole-request check then catches an over-count (VIOLATED), never a pass.

### Session 9 progress (code, unchecked)

- `correction_pipeline.editor_placed_settled` (exact single reason + policy stamp + decision reasons equal + technical flag) shared by `edit_rounds` (whole check) and the coordinator.
- Coordinator: `_is_reviewable` accepts the editor-placed shape; G17 skipped by `_editor_placed_counts` (editor-placed decision stamp + technical flag + not a box placement job; decision 295: the count is a mandatory visual requirement in the gate); G38 exit after the automatic PASSED path, before G22; `AUTOMATIC_GATES` G38 `UNVERIFIED_ELSE_TERMINAL`; `test_automatic_mode` allowlist updated to G01-G38.
- Operator: `_reference_context(..., editor_placed=)` (automatic mint only, deployment mode); `_editor_placed_deployment`; `_first_eligible_service_id(editor_placed=, mask_free=)` skips non-NONE routes; `_require_first_eligible_route(editor_placed=)`; mint refuses G34 `editor_placed_route_mask_bound` when no route qualifies; approved ids include EDITOR_PLACED.

### Session 10 progress

- Done: `editor_support_issues` 3.1 (NONE selected on a mask-bound capability -> `mask_transport_unavailable`; every NONE caller checked: qualification probe binds transport to `mask_encoding`, Qwen-2.1 and Gemini reference smoke build NONE capabilities); test `test_mask_bound_capability_never_runs_mask_free`. Focused suites: 385 passed, 14 skipped (Qwen processor absent).
- Done: depth row `parse_exterior_reply`; `_review_bundle_payload` row moved after `_verify_stored_ledger_lineage` (source order); `editor_placed_exterior.py` added to the five top hash scopes (flux-http, gemini-reference, qwen-http, served, capacity-one). `test_json_depth` + golden + hash scopes: 242 passed.

- Done: `tests/unit/test_editor_placed_gate.py` 26 passed (parser + Hypothesis, judge double, technical flag, gate matrix, Hypothesis pass invariant).

### Session 11 progress

- Done: `tests/unit/test_editor_placed_plan.py` 45 passed (config default/override/refusals incl. timeout cap 1400, composite chain route `sdxl-images-edit`, non-observation-first; Claude-audit check is defence in depth: profile load already refuses the role globally, so it is exercised via `model_copy` + `_validate_editor_placed`; StrictFloat admits int `30` (pydantic strict float accepts int), mapping casts to float; assembly, 0.5/0.6, permission, `PlacementPlanData` refusal, allowlist matrix, schema digest pin, I1 authority + Hypothesis byte-change). `test_automatic_add_config.OPTIONAL_FIELDS` updated (passes).
- Done: `tests/unit/test_editor_placed_support.py` 8 passed (NONE route READY with no mask/guide/diagnostic mask and zero SAM calls; NATIVE/VISUAL refused `editor_placed_route_mask_bound`; no authority / box authority -> `placement_not_permitted`; stale job/config -> `placement_authority_stale`; unapproved -> `placement_evidence_missing`).

### Session 12 progress

- Done: `tests/unit/test_editor_placed_routes.py` 6 passed (mask-free predicate over `[FLUX, QWEN]`, box plan never reads the predicate, routes before the cursor never read, dev FLUX.2 `openai_alpha` does not qualify (config-level; live capability evidence absent in the worktree), default reader raises `CorrectionProductionError` without route evidence (fail closed)). An editor-placed job holds no AUTOMATIC_PLACEMENT artifact, so the mint calls the predicate with `placement=False` (whole chain).
- Done: `tests/unit/test_editor_placed_pipeline.py` 9 passed (support-assembled input, real technical verifier, labelled editor/visual/judge doubles): no policy -> FAILED `editor_placed_policy_unavailable` with zero calls; `unverified` -> settled NEEDS_REVIEW, judge never called; `visual` + bound `no_change` -> PASSED, one call, SOURCE/CANDIDATE; `changed` -> NOT_COMPLETED; invalid reply -> NEEDS_REVIEW; VIOLATED never consults the judge; expired deadline -> TIMED_OUT, zero calls; unflagged technical -> `technical_provenance_mismatch`; judge payload keys and source digest.

### Session 13 progress

- Defect found by the new test and fixed: under automatic review a G17-bypassed editor-placed result fell through to the manual count pause (`AWAITING_CANDIDATE_REVIEW`, forbidden for automatic jobs: `CorrectionJobConflictError`). `candidate_coordinator.py` now computes `gate_counted` once (automatic only) and skips both count exits; manual review keeps the hand count (PM decision pending user review).
- Done: `tests/unit/test_editor_placed_coordinator.py` 5 passed (`unverified` -> G38 COMPLETED_UNVERIFIED delivered, not passed; `visual` PASSED -> COMPLETED `candidate_accepted_automatically` without G17; manual mode both policies -> `AWAITING_CANDIDATE_REVIEW placement_final_count_required`; unstamped passed result with the same ADD authorization -> G17). Coordinator + automatic suites: 295 passed.

- Done: commented example block `configs/services/correction.example.yaml`; docs once: `contracts/AUDIT_PLAN.md` (0.6, kind row), `prompts/README.md` (exterior template), `docs/note/N075` (G38 row, G01-G38), `docs/note/R3-auto-add.md` (section + status), `docs/note/README.md` index, `configs/README.md` (keys/refusals). `implementation-notes.md` left to the PM at integration (its entries are "accepted" records).
- Lint (after `ruff format` on changed files only, f-strings for UP031, raw regex for RUF043, ignore comments moved for E501): `flake8 src tests` exit 0; `ruff check src tests scripts` "All checks passed!"; `ruff format --check src tests scripts` "804 files already formatted"; `mypy --platform win32` and `--platform linux`: "Success: no issues found in 270 source files" (config `files = src/image_correction`).
- Focused rerun after formatting: editor-placed six files + editor_contracts + automatic_add_config + json_depth + golden + hash scopes: 426 passed.

## Research evidence

| Question | Source (version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Can a setting be omitted from dumps at its default? | pydantic 2.13.5 installed source, `Field(exclude_if=...)`; `test_defaults_are_left_out_of_the_profile_dump` | raw | `exclude_if` drops `pass_policy` at `unverified`; `placement_mode`/`editor_placed` follow the existing optional-key pattern; golden test unchanged | source-verified + experiment |
| Does `StrictFloat` accept an int? | pydantic 2.13.5; `test_editor_placed_plan` | experiment | strict float accepts `30` (int); the mapping casts to float before `EditorPlacedVerification` (which requires `float`) | experiment |
| Can the reply parser refuse duplicate keys and NaN/Infinity? | CPython 3.12.10 `json.loads(object_pairs_hook=, parse_constant=)`; project `loads_bounded` | raw | both hooks pass through `loads_bounded`; duplicate keys and `NaN` refused (`test_parser_reads_exactly_the_allowlisted_reply`) | source-verified + experiment |
| Hypothesis profiles | hypothesis 6.168.3; `tests/conftest.py` `ci` profile (derandomized) | raw | property tests use the shared profile; reviewers can run `--hypothesis-profile=explore` | source-verified |
| Which routes send no mask? | `configs/dev.yaml:235-250,290,355,412`; `openai_images_editor.py:394` (`mask_encoding == "none"` iff transport NONE) | raw | dev FLUX.2 is `openai_alpha` (does not qualify); the Qwen-Image routes are `none` but not ordered in dev | source-verified |
| Inline VLM judgement path for the exterior reading | `visual_composition.py:578` `complete_inline`; `auto_reference_audit.py:150-191`; `claude_visual_transport.py:153-157` | raw | one leased call bounded by min(timeout, job deadline); the Claude transport refuses inline calls under escalation, which is unverifiable (fail closed) | source-verified |
| Instruction-capable editors honour "add only" without a mask | none (no live run) | n/a | model behaviour unproven; the gate never passes without a bound `no_change` and `unverified` is the default | assumption (live `not_run`) |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| ADD placement mode | `correction.review.automatic_add.placement_mode` | `Literal["boxes","editor_placed"]`, default `boxes` excluded from dumps | commented in `configs/services/correction.example.yaml`; profiles keep the default | `test_editor_placed_override_reaches_the_verification`, `test_block_and_mode_are_required_together`, `test_defaults_are_left_out_of_the_profile_dump` | configurable |
| Pass policy | `...automatic_add.editor_placed.pass_policy` | `Literal["unverified","visual"]`, default `unverified` (291a) excluded | example | override test (both policies), gate/pipeline/coordinator tests | configurable |
| Exterior reading timeout | `...automatic_add.editor_placed.timeout_seconds` | required StrictFloat > 0, finite, <= `correction.service.candidate_timeout_seconds` | example (60.0) | `test_editor_placed_block_is_validated`, `test_timeout_may_equal_the_candidate_timeout`, `test_verification_settings_are_validated` | configurable |
| Timeout schema ceiling 7200 s | `EditorPlacedSettings.timeout_seconds le=7_200.0` | parse bound; the binding cap is the candidate timeout | n/a | `test_editor_placed_block_is_validated` | protocol-bound |
| Incompatible settings | `RuntimeSettings._validate_editor_placed`, model validator | refuses `enabled: false`, `replan`, `sequential`, composite chain route, non-observation-first audit, Claude audit role | configs/README.md | `test_editor_placed_refuses_incompatible_add_settings`, `test_a_deterministic_composite_chain_route_is_refused`, `test_editor_placed_requires_the_observation_first_audit`, `test_the_claude_audit_role_is_refused` | safety-bound |
| Route eligibility | qualified capability `mask_transport` (route artifact, not static config) | non-NONE skipped; none -> G34 `editor_placed_route_mask_bound`; default reader raises without evidence | n/a | `test_editor_placed_routes.py` (6), `test_a_mask_bound_route_is_refused` | artifact-bound |
| Exterior VLM endpoint/model | the route's existing visual-verifier config (unchanged) | existing validation | existing profiles | `test_judge_*` (labelled double) | configurable (existing) |
| Exterior template `editor_placed_exterior_v01` and its SHA-256 | code-owned, recorded in evidence | digest re-checked by the gate | prompts/README.md | `test_misbound_reading_never_passes` | artifact-bound |
| Reply size bound 4096 chars, `MAX_REQUEST_JSON_DEPTH` | `editor_placed_exterior.py` | larger or deeper reply is invalid | n/a | parser matrix (`" " * 4_096`, `"[" * 5_000`), depth inventory row | safety-bound |
| Reply keys `{request_sha256, verdict}`, verdict literals | `editor_placed_exterior.py` | exact allowlist | prompts/README.md | parser matrix + two Hypothesis properties | protocol-bound |
| Schema version `0.6`, region kind `editor_placed`, ids `region_editor_placed_<n>`/`entity_added_<n>` | `audit_plan.py`, `observation_audit.py` | 0.5 refuses the kind, 0.6 requires it | contracts/AUDIT_PLAN.md | `test_schema_0_5_*`, `test_schema_0_6_*`, allowlist matrix | protocol-bound |
| Reason codes and gate id G38 | `result_gate.py`, `correction_pipeline.py`, `automatic_review.py` | n/a | N075 | gate/pipeline/coordinator tests | protocol-bound |
| Test sizes, digests, timeouts in tests | tests only | n/a | n/a | n/a | test-only |

No device, worker, path, model or lifecycle value changes. No retained literal is classified `defect`.

## Stale evidence (never relabeled; requalify in the next GPU round)

Implementation hash scopes now list `editor_placed_exterior.py` (`flux2_private_http.py:279`, `gemini_reference_smoke.py:215`, `images_edit_served_evidence.py:279` incl. the derived capacity-one qualification report, `qwen21_qualification.py:392`) and already hashed changed modules (`config.py`, `correction_pipeline.py`, `result_gate.py`, `technical_verifier.py`, `editor_contracts.py`, `support_assembly.py`, `candidate_coordinator.py` and others). Every stored report of these families is stale, as are families whose scope names a changed module: editor smoke, editor concurrency smoke, FLUX.2 service concurrency smoke, FLUX.2 smoke, embedding live smoke, Gemini smoke, WP9 Gemini diagnostic (`scripts/wp9_gemini_diagnostic.py:61-79`: `config.py`, `observation_audit.py`, `audit_plan.py`) and WP10 VLM live requalification (`scripts/wp10_vlm_live_requalification.py:54-60`: `config.py`, `requirement_runtime.py`, `audit_service.py`, `visual_composition.py`). Attempt 2 (merged tree `ff700cd0`) changes `deterministic_composite.py`, `candidate_coordinator.py`, `support_assembly.py`, `correction_review_operator.py` and `correction_production.py`, all already in the four implementation scopes above; no other scope names them (grep of quoted, path-form and dotted names under `src`, `scripts`, `tools`). The HAIKU-ESCALATION families stay owned by its task's stale list.

## not_run

- Live editor, live VLM exterior reading, GPU, route qualification of a mask-free route (no hardware/credentials authorized; doubles only).
- Live FLUX.2 capability evidence (not loadable in the worktree; config-level check only).
- Full suite and Windows/Ubuntu CI (worktree rule; the PM's push CI is canonical).
- 6.4 lease lifecycle beyond existing lease tests; resume of an editor-placed job mid-pass (existing resume path, no new test).

## Targeted mutants (decision 110)

Scratch copy `.tmp/r3-editor-placed/mut` (src, tests, prompts, configs, contracts, scripts, tasks, pyproject; import origin asserted = scratch `src`); baseline over the five focused files 99 passed; each mutant via `test_slot.py -- python -m pytest -q -x -p no:cacheprovider ... -n 2` on its focused file, original bytes restored after each. Exit 2 = xdist interrupt after the first failure (killed).

| Id | Site | Mutation | Focused test | Result |
|---|---|---|---|---|
| M1 | `result_gate._editor_placed_decision` | non-`no_change` branch disabled | `test_editor_placed_gate.py` | killed (1 failed) |
| M2 | same | candidate digest binding dropped | gate | killed |
| M3 | `editor_placed_exterior.parse_exterior_reply` | verdict `strip().lower()` | gate | killed |
| M4 | same, duplicate-key hook | duplicates allowed | gate | killed |
| M5 | `candidate_coordinator` `gate_counted` | automatic-only guard dropped | `test_editor_placed_coordinator.py` | killed |
| M6 | `_editor_placed_counts` | `technical.editor_placed` -> `True` | coordinator | survived: equivalent. A stamped result with an unflagged report is refused by the pipeline (`technical_provenance_mismatch`) and, if forged past it, excluded by `_is_reviewable` (`technical_failure_or_not_reviewable`) before any count exit; pinned by `test_a_policy_stamp_without_the_technical_flag_never_passes` (6 passed, ruff clean) |
| M7 | pipeline flag provenance check | removed | `test_editor_placed_pipeline.py` | killed |
| M8 | operator mask-free skip | `not read_mask_free` -> `is None` | `test_editor_placed_routes.py` | killed (2 failed) |
| M9 | `support_assembly` mask-bound refusal | disabled | `test_editor_placed_support.py` | killed (2 failed) |
| M10 | `audit_plan` permission check | disabled | `test_editor_placed_plan.py` | killed |

## Handoff

- **Current status:** attempt 1 implemented and self-reviewed; ready for the fresh reviewers (two, high risk) and PM integration. Not committed (PM commits).
- **What was already done:** config (mode, block, refusals), plan schema 0.6 + `editor_placed` kind + I1 editor authority, mask-free route selection with G34, support (full canvas, no mask), technical flag, exterior parser/judge, gate (`unverified` default -> G38 COMPLETED_UNVERIFIED; `visual` PASS only on SATISFIED + bound `no_change`), policy stamp, rounds, coordinator (G17 bypass automatic only); 3.1 fix; docs once; tests in six new `test_editor_placed_*` files plus updated allowlists; lint/mypy clean; 9/10 mutants killed, M6 equivalent.
- **What the next agent must do:** review the delta (coverage table, `explore` Hypothesis profile on the parser and pass invariant); PM: integrate, add the `implementation-notes.md` entry, put the PM decisions pending user review (mixed plans -> REVIEW; no `placement_approval` coupling; box keys inert in editor mode; G28 stays; no editor seed binding; shadows count as the addition; manual mode keeps the hand count) to the user; requalify the stale families in the GPU round; a live mask-free route (Qwen-Image `none`) must be qualified before any live editor-placed run.
- **Cleanup:** the mutant job ended (exit 0); no process left running; `.tmp/r3-editor-placed`, `.tmp/tests`, `.tmp/hypothesis` and `.ruff_cache` were removed after a no-link check (mutant results are copied above).
- **What must not be repeated:** the lint/mypy runs and the focused suites above on the same bytes; the mutants (only replay on changed targets); do not relabel stale evidence; do not treat dev FLUX.2 (`openai_alpha`) as editor-placed eligible.

## Attempt 2 (`opus-edplaced-a2`, base `308a4647` incl. merged HAIKU-ESCALATION `ff700cd0`)

### Progress log (attempt 2)

- F1 design: one predicate `deterministic_composite.route_ineligibility(..., editor_placed, mask_free)` (both required keywords) plus `RouteFacts(strategy, supports_pixel_exact, mask_free)`; `EDITOR_PLACED_ROUTE_MASK_BOUND` moves there (re-exported by `support_assembly`) and joins `ROUTE_ELIGIBILITY_REFUSALS`. Callers to switch: operator `_first_eligible_service_id` (drop its private `continue`), coordinator run loop skip (`:505`) and `first_eligible_route_index` (`:1379`, used by `require_current_route_authorization`), support `_preflight` (`:713-726`, fold the separate check). `CandidateRoute`/`CandidateRouteCallbacks.mask_free: bool = False` (fail closed), set from `capabilities.mask_transport is NONE` in `correction_production.py:370`. Coordinator reads the stored editor-placed fact next to `_stored_scope_facts`; `_may_advance` backstop per code; all-skip G34 reason = `editor_placed_route_mask_bound` for an editor-placed job (mirrors operator `:1465`).
- Next: edits above, then tests (coordinator 2/3-route chains, all-mask-bound G34, Hypothesis operator==coordinator), P3s, merge checks.
- Done (session 2): F1 src edits all in (no re-export: importers use `deterministic_composite`; production passes `mask_free`); tests updated (`test_native_only_routes` keyword calls, imports, `route(..., mask_free=)` helper). New tests pass: `test_editor_placed_coordinator` 9 chain cases + box contrast + placement-job G17 guard; `test_editor_placed_support` backstop; `test_editor_placed_routes` Hypothesis property (SDXL made native via `resolved(native=)`, config refuses composite for editor_placed).
- Next: P3 tests (settled exact reason `correction_pipeline.py:2387`, rounds 6.1), docs (box-only keys inert; block rejected under `boxes`), stale-evidence list (WP9/WP10 + merge), merge checks, ruff/mypy, mutants, full write-up.
- Done (session 3): rounds 6.1 test `test_a_second_round_verifies_against_the_original_source` (pipeline); settled `==` test; docs `configs/README.md` (block refused under `boxes`; box keys inert); stale list updated (WP9/WP10, attempt-2 modules); `_stored_scope_facts` wrapper removed (tests + `tests/fixtures/r3_depth_inventory.json` renamed to `_stored_plan_facts`); `test_correction_production` double gained `mask_transport`; attempt-1 regression fixed: OpenAI/Gemini route visual doubles lacked `complete_inline` (eager bind at `openai_images_correction_route.py:566`, `gemini_correction_route.py:452`), 51 tests failed before. Merge checks + route suites green; ruff/format clean, mypy src clean. Mutants running (`.tmp/r3-editor-placed-a2/mut_runner.py`, 11 mutants).
- Next: record mutant results, write the Attempt 2 report section, clean `.tmp/r3-editor-placed-a2`.

### Attempt 2 report

**Invariant (F1, bug class "route eligibility decided in two places").** `deterministic_composite.route_ineligibility(*, strategy, supports_pixel_exact, preservation_mode, global_edit, editor_placed, mask_free)` is the only route-eligibility predicate. `first_eligible_route_index` over `RouteFacts` is its only cursor walk. Four sites call it: the operator mint, the coordinator run-loop skip, the coordinator authorization check and support preflight. Both new keywords are required (no default). An absent mask fact is mask-bound (`CandidateRoute.mask_free = False`). An unreadable stored plan never skips a route; it fails closed later at G09.

| Finding | Fix | Test |
|---|---|---|
| F1 (P2): the coordinator ran a mask-bound route | `CandidateRoute` and `CandidateRouteCallbacks` take `mask_free` from the qualified capability (`correction_production.py:375-377`). `_stored_plan_facts` reads the plan's editor-placed fact. The run-loop skip, `first_eligible_route_index` and support `_preflight` call the shared predicate. An all-skip chain ends G34 `editor_placed_route_mask_bound` (`_automatic_unsupported_reason`). The `_may_advance` backstop advances an editor refusal only off a mask-bound route. `_stored_scope_facts` is folded into `_stored_plan_facts`. | `test_editor_placed_coordinator.py`: 9 chains (bound route first, middle and last in 2- and 3-route chains; all-bound with 1, 2 and 3 routes -> G34 FAILED, no candidate) plus a box contrast. `test_editor_placed_support.py`: backstop. Hypothesis `test_property_operator_and_coordinator_pick_the_same_editor_placed_route` (1-3 routes, any mask facts, cursor, manual or automatic): same route or both refuse, and no mask-bound call. `test_correction_production.py::test_each_route_carries_its_qualified_mask_transport` (production wiring). |
| F2 (P3): stale list missed WP9/WP10 | List updated (section above) | n/a (docs) |
| P3: settled `==` mutant | None needed | `test_unverified_policy_ends_settled_without_an_exterior_call`: an extra reason, in either order, is not settled |
| P3: G17 placement-job guard | None needed | `test_a_placement_job_keeps_g17_for_a_stamped_editor_placed_result` |
| P3: rounds 6.1 | None needed: `correction_pipeline.py:1192-1197` keeps the original source for verification, and `edit_rounds.py:200-206` passes no pending ids and no masks for an editor-placed round | `test_a_second_round_verifies_against_the_original_source`: the editor gets the round-1 candidate; the technical `source_sha256` and the exterior `images[0]` are the original source |
| Gemini P3 x2 | `configs/README.md` now states that an `editor_placed` block is refused under `boxes` (pinned by `test_block_and_mode_are_required_together`), and that the box keys and `placement_planning` are validated but inert in `editor_placed` mode | Existing |
| Merge: hash scopes | None needed: `editor_placed_exterior.py` is already in the four implementation scopes; `test_evidence_hash_scopes.py` passes on the merged tree | Existing |
| Found in sweep: attempt-1 regression | The OpenAI Images and Gemini route executors bind `visual.complete_inline` eagerly on a mask-free route (`openai_images_correction_route.py:566`, `gemini_correction_route.py:452`). Five local Gemini `Visual` doubles, the shared OpenAI `Visual` and `VisualDouble` lacked it, so 51 route tests failed with `AttributeError`. Evidence is reasoned: the attempt-2 diff does not touch those routes. A labelled raising `complete_inline` was added to every double patched for `visual_pipeline_verifier_from_settings`. | The 51 tests pass |

**Sweep (every place that selects or authorizes a route for an editor-placed job).**

| Site | Status |
|---|---|
| Operator mint `_first_eligible_service_id` (`correction_review_operator.py:1986`; G34 at `:1466`) | Shared predicate |
| `register_human_reviewed_plan` and `fork_reviewed_child` -> `_require_first_eligible_route` (`:1208`, `:1846`, `:2043`) | Shared predicate via the mint helper |
| Coordinator run loop, fallback and resume (`candidate_coordinator.py:516-540`; resume re-enters `_run_admitted` from `job.candidate_index`) | Shared predicate; zero-call skip records |
| `first_eligible_route_index` and `require_current_route_authorization` (`:1285-1301`, `:1398`; `correction_runtime.py:1380`) | Shared predicate |
| Backstop `_may_advance` and `_is_eligibility_refusal` (`:2242`, `:2395`) | Per-route mask fact |
| Support `_preflight` (`support_assembly.py:715`) | Shared predicate |
| Replan | Refused at config for `editor_placed` (`config.py:5331`) |
| Rounds (`edit_rounds.py:200`) | Route-owned: same route, no new selection |
| Reference multipass | Refused (`reference_pass_execution.py:124`, `correction_pipeline.py:1739`) |
| Placement jobs, `_eligible_routes` (`:1630`) | Route 0 only; an editor-placed job holds no placement artifact |
| `wp8_live.RouteFacts` | Unrelated class |

**Configuration audit delta.**
- `mask_free` is an artifact-bound route fact read from the qualified capability (`mask_transport is NONE`), not configuration.
- Its `False` default is safety-bound (fail closed).
- `EDITOR_PLACED_ROUTE_MASK_BOUND` and `ROUTE_ELIGIBILITY_REFUSALS` are protocol-bound.
- Test literals are test-only.
- No device, worker, path, model or lifecycle value changes; no literal is a `defect`.

**Checks.** All ran in the worktree on the merged base, with `-n 2`, through `test_slot.py`.
- **Merge set, first run:** 724 passed, 1 failed. Suites: `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_json_depth`, `test_r3_depth_attempt2/3`, `test_r3_gen_8gb_profile`, `test_r3_gpu_runbook_profiles`, plus the editor-placed, native-only, candidate-coordinator and native-resolution suites. The failure was `test_closed_capability_inventory` (renamed `_stored_plan_facts`); fixed in the fixture.
- **Merge set, rerun:** `test_json_depth` and `test_automatic_native_resolution`, 164 passed.
- **Route users, first run:** 615 passed, 34 failed (the `Visual` double). Suites: `test_a3_synthesized_placement`, `automatic_dispatch`, `config_preservation`, `correction_jobs_api`, `correction_runtime`, `openai_images_*`, `private_flux_evaluation`, `reviewed_placement`, `automatic_coordinator`, `automatic_mint`, `correction_production`, `correction_review_operator`, `deterministic_composite`, `fix282_edit_rounds`, `support_assembly`, `support_preview_operator`.
- **Route users after the fix:** `openai_images_*`, `gemini_correction_route`, `support_preview_attempt2`, `support_deadline_routes` and `claude_fix_round`, 138 passed.
- **Editor-placed pipeline and support:** 20 passed.
- **`ruff check`** on the 16 changed Python files: `All checks passed!`.
- **`ruff format --check`:** `16 files already formatted`, after formatting `candidate_coordinator.py` and `test_editor_placed_coordinator.py`.
- **`mypy`** (strict; project scope `src`) on the 5 changed modules: `Success: no issues found in 5 source files`.

**Mutants (decision 110).** Each ran on a scratch copy of `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks` and `pyproject.toml`, with the import origin asserted. The run used focused files, `-x`, through `test_slot.py`, and restored the original bytes after each mutant. Unmutated baseline (`E`, `R`, `S`, `P` and `test_correction_production`): exit 0.

| ID | Site and mutation | Tests | Result |
|---|---|---|---|
| M1 | `route_ineligibility`: `editor_placed and not mask_free` -> `and mask_free` | R, S, E | killed |
| M2 | `first_eligible_route_index` passes `mask_free=False` | E, R | killed |
| M3 | Run-loop skip passes `mask_free=True` | E, R | killed |
| M4 | `_stored_plan_facts` editor-placed fact inverted | E, R | killed |
| M6 | G34 reason -> `candidate_routes_exhausted` | E, R | killed |
| M7 | `_may_advance` backstop ignores `route.mask_free` | S, E | killed |
| M8 | Route binder drops the callback `mask_free` | R | killed |
| M9 | `correction_production.py:377` forces `mask_free=False` | `test_correction_production` | survived, then killed by the new `test_each_route_carries_its_qualified_mask_transport` |
| M10 | Operator reads every route as mask-free | R | killed |
| M11 | Settled reason `==` -> `in` | P | killed |
| M12 | G17 bypass drops `not self._is_placement_job(job_id)` | E | killed |

E, R, S and P are `test_editor_placed_{coordinator,routes,support,pipeline}.py`. The M9 test was added after the first `ruff` run. On that file alone: `ruff check` `All checks passed!`, `ruff format --check` `1 file already formatted`, and the suite gave 80 passed.

**not_run.**
- Full suite and CI: worktree rule; the PM's push CI is canonical.
- mypy on tests: outside the project mypy scope (`pyproject.toml` `files = ["src/image_correction"]`). A run over the changed tests reports pre-existing test typing errors.
- Live editor, VLM, GPU and mask-free route qualification: not authorized.
- Hypothesis `explore` profile: reviewer task.
- Mutants M5 (coordinator `first_eligible_route_index` editor flag) and the support `_preflight` `mask_free` mutant: not run. They are covered by the Hypothesis property and the support backstop tests (M2 and M7 hit the same predicate inputs).
- FLUX.2 mask-free route: waits for the user (brief).

**Handoff.**
- **Current status:** attempt 2 complete, self-reviewed and uncommitted (the PM commits). Ready for delta re-review.
- **What was already done:**
  - F1 fixed with one shared predicate, plus its sweep.
  - All Opus and Gemini P3s addressed.
  - Merge checks green on `ff700cd0`.
  - The attempt-1 `complete_inline` test-double regression fixed.
  - Docs touched: `configs/README.md` and this task file.
- **What the next agent must do:**
  - Reviewer: re-review the delta only. Check each finding and that the changed lines show no regression; run the `explore` Hypothesis profile on the new property.
  - PM: integrate, add the `implementation-notes.md` entry, and requalify the stale families in the GPU round.
- **What must not be repeated:**
  - The focused suites, ruff/mypy and mutants above on the same bytes.
  - Adding a FLUX.2 mask-free route without the user.
  - Reintroducing a route check outside `route_ineligibility`.
