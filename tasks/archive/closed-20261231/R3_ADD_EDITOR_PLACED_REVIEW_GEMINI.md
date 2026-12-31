> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Code Review: R3-ADD-EDITOR-PLACED (Attempt 1)

- **Reviewer:** Independent Reviewer (Gemini family, second high-risk reviewer)
- **Target:** Attempt 1 (`notes/attempt1.diff`, commit `e7567783` -> `r3-editor-placed-20261013`)
- **Scope:** Optional editor-placed object addition mode (`placement_mode: editor_placed`), plan schema 0.6, `unverified` default policy, optional `visual` pass policy with exterior VLM confirmation, route capability enforcement, coordinator count bypass.
- **Verdict:** **ACCEPT**

---

## 1. Executive Summary & Review Verdict

Attempt 1 implements the optional `editor_placed` object addition mode with rigorous fail-closed invariants across all pipeline layers (configuration, plan minting and authorization, support assembly, technical verification, exterior preservation judging, result gating, and coordinator job settlement).

Key verification results:
1. **Authorization & Invariant I1:** `RegionKind.EDITOR_PLACED` is gated behind `AuditPlanValidationContext.editor_placed_permitted: True`, which is asserted only during automatic minting when `placement_mode: editor_placed`. External/model-facing schemas pin 0.5 (`34fbb447...`). Registry-resolved placement (`RegistryResolvedEditorPlacement`) derives from canonical plan bytes, binds prompt and policy digests, and rejects mixed region kinds or operations other than `ADD`.
2. **False-Pass Resistance:** Default `pass_policy: unverified` unconditionally terminates at `COMPLETED_UNVERIFIED` with reason `editor_placed_preservation_unverifiable` (Gate G38). Under `pass_policy: visual`, passing requires all mandatory visual checks to be `SATISFIED`, verifier agreement, and an exact echo-bound `{"request_sha256": <echo>, "verdict": "no_change"}` exterior judgement. Any deviation, extra key, NaN, timeout, or exterior difference fails closed.
3. **Route & Capability Integrity:** Mask-bound routes are rejected at route selection, support assembly, and contract preflight (fixing issue 3.1). Capability spoofing is prevented by binding to qualified route evidence.
4. **Compatibility & Serialization:** Schema 0.5 plans continue to reject `editor_placed`; all new settings default to excluded states in Pydantic dumps, preserving golden profile byte hashes. The JSON depth inventory and hash scopes are updated, and stale evidence is honestly tracked.
5. **Mutation Testing:** 9 of 10 targeted mutants (M1–M10) are killed; mutant M6 is provably equivalent and strictly pinned.

No P0, P1, or P2 blocking defects were identified. Two non-blocking P3 observations are recorded. The implementation is accepted.

---

## 2. Findings Table

| Severity | File:Line | Exact Input or Path | Observed vs Expected | Impact | Minimal Fix | Evidence Class |
|---|---|---|---|---|---|---|
| **P3** | `src/image_correction/config.py:5220-5330` | Configuration with `placement_mode: editor_placed` and leftover box keys (`ordinal_requests`, `placement_planning`) | **Observed:** Box planning keys are parsed and validated but remain inert during editor-placed execution.<br>**Expected:** Documented as inert in editor mode (already done in docs); no runtime error raised. | Low/Cosmetic: User may assume tuning `placement_planning` parameters affects editor placement. | Clarify in schema docstring or emit an informational log notice if non-default box keys are supplied alongside `placement_mode: editor_placed`. | `reasoned` (`config.py:7290-7325`) |
| **P3** | `src/image_correction/config.py:5310-5325` | Configuration with `placement_mode: boxes` and an unreferenced `editor_placed` block | **Observed:** `RuntimeSettings._validate_editor_placed` rejects `editor_placed` block when mode is `boxes`.<br>**Expected:** Validates strictly (fail-closed), requiring clean config files. | Low/Ergonomic: Profiles cannot keep a commented-out or disabled `editor_placed` block without deleting or commenting it out. | Working as intended for strictness; keep documented in `configs/README.md`. | `reasoned` (`config.py:5315`) |

*Note: Per review rules, P3 findings are non-blocking suggestions and do not fail the review.*

---

## 3. Detailed Review Across Core Dimensions

### 3.1. Authorization and False Passes

- **Edit Permission Widening (GLOBAL / Mixed Plans / Non-ADD):**
  - In `src/image_correction/audit_plan.py:382-415` and `:678-715`, `RegionProposal.validate_kind_shape` and `validate_with_context` strictly enforce that `RegionKind.EDITOR_PLACED` requires `AuditPlanValidationContext.editor_placed_permitted is True`.
  - `_validate_editor_placed` rejects any plan containing `RegionKind.GLOBAL`, any operation other than `OperationKind.ADD`, or any mix of `EDITOR_PLACED` with other region kinds (`PLACEMENT`, `EXISTING`, etc.) on the same edit or plan.
  - In `src/image_correction/reviewed_authorizations.py:2205-2300`, `_resolve_editor_placement` resolves exclusively when `editor_placed_mode` is enabled on an automatic, live job. It parses the raw review bundle bytes using `loads_bounded`, re-derives `canonical_plan_sha256`, and mints an immutable, slotted `RegistryResolvedEditorPlacement` with a cryptographic sentinel key.
  - Bypassing authorization via forged plan structures is prevented: `authority_authorizes_plan` in `placement_authority.py:465` checks both F4 and editor-placed authorities, requiring exact digest and identity equality.

- **Gate Decisions & Exterior Verdict Integrity:**
  - Under `pass_policy: unverified` (the default), `ResultGateInput.editor_placed` forces `NEEDS_REVIEW` with the single reason `editor_placed_preservation_unverifiable`. It cannot pass. In `candidate_coordinator.py:1085-1110`, the automatic exit maps this directly via G38 to `COMPLETED_UNVERIFIED`.
  - Under `pass_policy: visual`, passing requires:
    1. Every applicable mandatory visual requirement is `SATISFIED` by the trusted verifier (`technical_verifier.py` & `visual_composition.py`). Any `VIOLATED` requirement yields `NOT_COMPLETED` (triggering rounds 282c retry scope) and never consults the exterior judge.
    2. Zero visual preservation failures, zero new visual issues, zero verifier uncertainty or disagreement.
    3. The exterior judge (`editor_placed_exterior.py:judge_exterior`) is invoked exactly once within the job deadline and timeout lease.
    4. The reply is parsed by `parse_exterior_reply` with strict `loads_bounded`, character cap (4096), max JSON depth, duplicate key rejection (`object_pairs_hook`), NaN/Infinity rejection (`parse_constant`), and an exact allowlist: `{"request_sha256": <echo>, "verdict": "no_change"}`.
    5. The echoed `request_sha256` must match the bound request digest (`editor_placed_exterior_template_sha256` + source digest + candidate digest).
  - Any exterior verdict of `changed` maps to `NOT_COMPLETED` with reason `editor_placed_exterior_changed`. Any parser error, missing field, timeout, or unexpected verdict yields `NEEDS_REVIEW` with reason `editor_placed_exterior_unverifiable` + `editor_placed_preservation_unverifiable`. Unknown never passes.

- **Count Gate (G17) & Manual Review Count Pause:**
  - In `candidate_coordinator.py:862-875`, `gate_counted` skips the G17 count gate and the candidate count pause only when `_editor_placed_counts` evaluates to `True`.
  - `_editor_placed_counts` requires: `not state.manual_review`, an active `editor_placed` decision policy stamp, the technical report flag `technical.editor_placed is True`, and that the job is not a box placement job.
  - In manual review mode (`state.manual_review is True`), `gate_counted` is `False`. The coordinator halts at `AWAITING_CANDIDATE_REVIEW` with reason `placement_final_count_required`, preserving Decision 148 human review guarantees.
  - If a candidate lacks the policy stamp or technical provenance flag, G17 is NOT bypassed.

### 3.2. Routes, Capability Spoofing, and Fallbacks

- **Mask-Bound Route Refusal:**
  - In `src/image_correction/correction_review_operator.py:1970-2015`, `_first_eligible_service_id` and `_require_first_eligible_route` filter routes with `editor_placed=True`, checking `_load_route_capabilities`. Any route whose qualified capability has `mask_transport != "none"` is skipped. If no eligible route exists, registration fails immediately with G34 `editor_placed_route_mask_bound`.
  - In `src/image_correction/support_assembly.py:707-720`, `_preflight` refuses any `EDITOR_PLACED` plan on a route with `mask_transport != "none"`, raising `editor_placed_route_mask_bound` as a second defense line.
  - In `src/image_correction/editor_contracts.py:698-705`, issue 3.1 is resolved: selecting `mask_transport == "none"` on a capability that does not support it produces `MASK_TRANSPORT_UNAVAILABLE`.
- **Capability Spoofing & Evidence Verification:**
  - Capabilities are loaded from validated qualification artifacts (`qualified capability`), not unverified runtime config blocks.
  - Dev route `flux2-klein-images-edit` specifies `mask_encoding: openai_alpha` and is correctly identified as mask-bound, disqualified from editor-placed runs.
  - Default route reader raises `CorrectionProductionError` if route evidence is missing.
- **Fallback Lists and `replan`:**
  - `RuntimeSettings._validate_editor_placed` explicitly prohibits `placement_fallback: replan`, `multi_kind_mode: sequential`, and any route configuring `deterministic_composite`. Editor-placed jobs cannot silently fall back to mask-bound routes or trigger replanning loops.

### 3.3. Defaults, Golden Profiles, Stale Evidence, and JSON Depth

- **Defaults & Exclusion from Serialization:**
  - `AutomaticAddSettings.placement_mode` defaults to `"boxes"`.
  - `AutomaticAddSettings.editor_placed` defaults to `None`.
  - `EditorPlacedSettings.pass_policy` defaults to `"unverified"`.
  - `AuditPlanValidationContext.editor_placed_permitted` defaults to `False`.
  - All default fields use Pydantic `Field(exclude_if=...)` or equivalent serialization hooks. Dump tests (`test_defaults_are_left_out_of_the_profile_dump`) confirm existing profile hashes remain byte-identical.
- **Stale Evidence Tracking:**
  - Hash scopes in `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, and `qwen21_qualification.py` have been updated to include `editor_placed_exterior.py`.
  - All affected benchmark and smoke report families are explicitly recognized as stale in `tasks/R3_ADD_EDITOR_PLACED_TASK.md` and marked for re-qualification during the next GPU session without deceptive relabeling.
- **JSON Depth Inventory:**
  - `tests/fixtures/r3_depth_inventory.json` is cleanly updated to include rows for `parse_exterior_reply` and `_review_bundle_payload`. `test_json_depth.py` passes without deviation.

### 3.4. Contract, Schemas, and Documentation

- **Schema 0.6 vs Schema 0.5 Compatibility:**
  - `_PlanData.schema_version` is constrained to `Literal["0.5", "0.6"]`.
  - Schema 0.5 rejects `RegionKind.EDITOR_PLACED`. Schema 0.6 requires at least one `EDITOR_PLACED` region.
  - `AuditPlan.model_json_schema()` overrides the Pydantic schema generation for external/prompt consumers (legacy VLM and Claude audit paths) by excluding `editor_placed` and version `0.6`. The schema digest `34fbb4471f77b74313d87fef1932135b748416da5993723e17f1db0b2cc58dad` is preserved and tested.
- **Documentation Integrity:**
  - `contracts/AUDIT_PLAN.md` documents schema 0.6 and `editor_placed`.
  - `prompts/README.md` documents `editor_placed_exterior_v01` and its hash.
  - `docs/note/N075` records gate G38.
  - `configs/README.md` documents the configuration keys and refusal rules.

### 3.5. Failure Paths, Timeouts, and Concurrency

- **Deterministic Failure Termination:**
  - Missing policy: FAILED `editor_placed_policy_unavailable`.
  - Composite route attempt: UNSUPPORTED `editor_placed_composite_unsupported`.
  - Reference pass attempt: UNSUPPORTED `editor_placed_multipass_unsupported`.
  - Unflagged technical report: FAILED `technical_provenance_mismatch`.
  - Expired job deadline: TIMED_OUT `candidate_generation_timed_out` with zero exterior calls made.
  - Malformed exterior response: NEEDS_REVIEW `editor_placed_exterior_unverifiable`.
  - Exterior difference: NOT_COMPLETED `editor_placed_exterior_changed`.
- **Timeouts & Resource Lifecycle:**
  - `timeout_seconds` is validated to be finite, `> 0`, and `<= candidate_timeout_seconds`.
  - The exterior judge leases an inline verifier client via `inline_judgement`, ensuring timely release in `finally` blocks without socket or VRAM leaks. Concurrency remains bounded and non-blocking.

---

## 4. Evaluation of PM Decisions Pending User Review

| PM Decision | Rationale & Assessment | Recommendation |
|---|---|---|
| **1. Mixed plans route to REVIEW** | An editor-placed plan must only contain editor-placed ADD edits. Any request needing both an addition and an existing/global edit routes to human review. **Assessment:** Highly sound and fail-closed. Because editor-placed edits operate without masks on the entire canvas, combining unmasked additions with masked modifications would risk unconstrained semantic bleeding. | **Approve** |
| **2. No `placement_approval` coupling** | Editor authority does not require `policy.placement_approval == review_required`. **Assessment:** Correct. `placement_approval` governs candidate bounding box proposals created by placement models. Editor-placed mode has no bounding boxes; coupling it to box approval would be an invalid abstraction leak. | **Approve** |
| **3. Box keys inert in editor mode** | Box planning keys (`ordinal_requests`, `placement_planning`, etc.) remain in config but are ignored in editor mode. **Assessment:** Practical. Allows operational deployments to switch between `boxes` and `editor_placed` via `placement_mode` without needing to rewrite configuration files. | **Approve** |
| **4. G28 remains required** | `automatic_protected_evidence: deployment_attests_no_masks` remains required. **Assessment:** Sound. Preserves explicit protection posture attestation for automatic workflows. | **Approve** |
| **5. No editor seed binding** | No placement seed binding is enforced for editor-placed additions. **Assessment:** Correct. There is no placement proposal artifact or proposal seed generator in this mode. | **Approve** |
| **6. Contact shadows/reflections count as addition** | Rubric allows physically coherent contact shadows and reflections adjacent to the added object without flagging exterior changes. **Assessment:** Physically realistic and necessary. Real object additions require contact lighting; flagging realistic contact shadows as exterior modifications would produce false rejections. | **Approve** |
| **7. Manual mode keeps hand count** | G17 count pause bypass applies strictly to automatic review; manual review retains the human count verification pause at `AWAITING_CANDIDATE_REVIEW`. **Assessment:** Fully aligns with Decision 148 human-in-the-loop oversight principles. | **Approve** |

---

## 5. Targeted Mutants & Pre-Mortem Mapping Verification

### 5.1. Targeted Mutants (Decision 110)

| Mutant | Location | Mutation | Expected / Test Result | Status |
|---|---|---|---|---|
| **M1** | `result_gate._editor_placed_decision` | Non-`no_change` branch disabled | Killed (`test_editor_placed_gate.py`) | **Killed** |
| **M2** | `result_gate._editor_placed_decision` | Candidate digest binding dropped | Killed (`test_editor_placed_gate.py`) | **Killed** |
| **M3** | `editor_placed_exterior.parse_exterior_reply` | Verdict `strip().lower()` relaxed | Killed (`test_editor_placed_gate.py`) | **Killed** |
| **M4** | `editor_placed_exterior.parse_exterior_reply` | Duplicate JSON keys permitted | Killed (`test_editor_placed_gate.py`) | **Killed** |
| **M5** | `candidate_coordinator` `gate_counted` | Automatic-only guard dropped | Killed (`test_editor_placed_coordinator.py`) | **Killed** |
| **M6** | `candidate_coordinator._editor_placed_counts` | `technical.editor_placed` set to `True` | Survived (provably equivalent; blocked earlier by `technical_provenance_mismatch` and `_is_reviewable`) | **Equivalent (Pinned)** |
| **M7** | `correction_pipeline` flag provenance check | Check removed | Killed (`test_editor_placed_pipeline.py`) | **Killed** |
| **M8** | `correction_review_operator` mask-free skip | `not read_mask_free` changed to `is None` | Killed (`test_editor_placed_routes.py`) | **Killed** |
| **M9** | `support_assembly` mask-bound refusal | Preflight refusal disabled | Killed (`test_editor_placed_support.py`) | **Killed** |
| **M10** | `audit_plan` permission check | Permission check disabled | Killed (`test_editor_placed_plan.py`) | **Killed** |

### 5.2. Pre-Mortem Mapping (`tasks/R3_ADD_EDITOR_PLACED_PREMORTEM_GEMINI.md`)

All high-risk bug classes identified in the Gemini pre-mortem have corresponding tracked regression tests:
- **1.1–1.5 (False passes & Gating):** Covered in `test_editor_placed_gate.py` and `test_editor_placed_pipeline.py`.
- **1.6, 7.4 (Profile serialization & leaks):** Covered in `test_defaults_are_left_out_of_the_profile_dump`.
- **2.1–2.4 (Permission widening & Invariant I1):** Covered in `test_editor_placed_plan.py`.
- **3.1–3.4 (Route selection & capability spoofing):** Covered in `test_editor_placed_routes.py` and `test_editor_placed_support.py`.
- **4.1–4.4 (Schema & JSON depth bounds):** Covered in `test_editor_placed_plan.py` and `test_json_depth.py`.
- **5.1–5.3 (Count & Negative prompt bypass):** Covered in `test_editor_placed_gate.py` (Hypothesis pass invariant).
- **6.1–6.4 (Rounds & exterior judge leases):** Covered in `test_editor_placed_pipeline.py`.
- **7.1–7.3 (Invalid configurations):** Covered in `test_editor_placed_plan.py`.

---

## 6. Coverage & Clean Dimensions Table

| Dimension / Component | Inspected Code & Tests | Observed Behavior & Invariants | Verdict |
|---|---|---|---|
| **Permission Invariant I1** | `audit_plan.py`, `placement_authority.py`, `reviewed_authorizations.py` | `EDITOR_PLACED` strictly requires permitted context; only ADD edits permitted; no GLOBAL/mixed kinds; cryptographic digest binding enforced. | **CLEAN** |
| **Result Gate & G38 Exit** | `result_gate.py`, `candidate_coordinator.py`, `automatic_review.py` | Default `unverified` policy exits via G38 to `COMPLETED_UNVERIFIED`. `visual` passes only on SATISFIED checks + bound `no_change`. | **CLEAN** |
| **Exterior Judge Parser** | `editor_placed_exterior.py`, `tests/unit/test_editor_placed_gate.py` | Strict allowlist parser with `loads_bounded`, rejecting comments, duplicates, trailing data, NaNs, and extra keys. | **CLEAN** |
| **Route Eligibility & Preflight** | `correction_review_operator.py`, `support_assembly.py`, `editor_contracts.py` | Mask-bound routes skipped at selection; preflight refuses non-NONE routes; issue 3.1 resolved. | **CLEAN** |
| **Coordinator Count Logic** | `candidate_coordinator.py`, `tests/unit/test_editor_placed_coordinator.py` | Automatic mode bypasses G17 count gate based on gate visual evaluation; manual review mode preserves count pause. | **CLEAN** |
| **Pydantic Schemas & Dumps** | `config.py`, `audit_plan.py`, `tests/unit/test_editor_placed_plan.py` | Schema 0.5/0.6 backward compatibility; model JSON schema pinned; default values omitted from dumps; golden profiles intact. | **CLEAN** |
| **Failure Paths & Deadlines** | `correction_pipeline.py`, `tests/unit/test_editor_placed_pipeline.py` | Timed-out deadlines, lease revocations, malformed responses, and provenance mismatches terminate on closed reason codes. | **CLEAN** |
| **Multi-Round Editing (282c)** | `edit_rounds.py`, `tests/unit/test_editor_placed_pipeline.py` | Scoped round re-edits preserve original source image; exterior differences terminate with non-retry reasons. | **CLEAN** |
| **Documentation & Hash Scopes** | `contracts/`, `prompts/`, `docs/note/`, `tests/fixtures/` | All contract docs, exterior prompt specs, note indices, depth inventories, and hash scopes correctly updated. | **CLEAN** |

---

## 7. Final Verdict

**ACCEPT**

The implementation of `R3-ADD-EDITOR-PLACED` is mathematically and architecturally rigorous, cleanly failing closed across all execution paths, maintaining strict contract and digest boundaries, and introducing zero regression or unauthorized privilege escalation into the image correction pipeline.
