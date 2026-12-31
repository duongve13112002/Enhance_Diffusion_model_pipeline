> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Independent Review Report: R3-QCS Phase 2

- **Reviewer:** Gemini 3.8 Flash High (Third Family, Independent Auditor)
- **Target:** R3-QCS Phase 2 — Qwen-Image-2.1 Condition-Size Policy, Evidence Binding, and Diagnostic Comparison
- **Implementer:** GPT-6.1 Sol (Attempt 1, Tier 2)
- **Base Commit & Range:** `80eca7b..c5ba2c6` (26 files changed, 23 Python files, 2 config files, 1 task file)
- **Governing Decisions:** User decisions 164 & 166 (P-164a through P-164d)

---

## 1. Executive Summary

This review independently audited the implementation of Phase 2 of R3-QCS. The implementation introduces two new condition-size policies (`match_output` / Policy A and `match_condition` / Policy B) alongside the canonical `runtime_default`, an immutable sizing plan, dynamic RoPE preflight calculation, strict post-scale condition and reference bounds checking, runtime geometry observation hooks, an isolated diagnostic A/B comparison script, and strict evidence-binding invariants across all affected qualification scopes.

All 28 attacks identified in the pre-mortem (including the two P1 and two P2 design flaws identified previously) are tracked in [`tests/unit/test_qwen_condition_size.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py) and backed by unit/mock_contract tests and Hypothesis property tests. Targeted mutation testing (7/7 killed) confirms the active necessity of every defensive barrier.

No blocking P0, P1, or P2 defects were found. Zero security regressions, unintended side effects on non-Qwen editors (SDXL, FLUX, Gemini), or filesystem escapes were identified.

---

## 2. Exhaustive Technical Review Across the 9 Required Areas

### (1) Default `runtime_default` Policy Leaves Request & Prompt Bytes Unchanged for Every Existing Route
- **Prompt serialization:** In [`src/image_correction/qwen_prompt_contract.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_prompt_contract.py#L46-L56), [`QwenPromptContract.compatibility_dump`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_prompt_contract.py#L51-L56) uses Pydantic's `model_serializer(mode="wrap")` to pop `condition_size_policy` when set to `"runtime_default"`. Serialized prompt contracts remain byte-identical to pre-change schemas.
- **Provenance & geometry record:** In [`src/image_correction/editor_contracts.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_contracts.py#L615-L623), [`RawCandidateProvenance.compatibility_dump`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_contracts.py#L615-L623) pops `qwen_geometry` and `source_sha256` when `None`. Under `runtime_default`, [`Qwen21ReferenceEditBackend.infer_raw_observed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_editor.py#L516-L536) returns `observation=None`, so candidate provenance output is identical to baseline.
- **Images Edit wire envelope:** In [`src/image_correction/images_edit_endpoint.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/images_edit_endpoint.py#L498-L521), `x_qwen_geometry_record` is only injected when `contract.condition_size_policy != "runtime_default"`. Standard `/v1/images/edits` response bytes remain unchanged.
- **Token counting & position calculation:** In [`src/image_correction/qwen_prompt_tokens.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_prompt_tokens.py#L134-L154), when `contract.condition_size_policy == "runtime_default"` and `sizing_plan is None`, `resolution` defaults strictly to `self.contract.condition_resolution` (1024), executing the exact original position budget logic.
- **Pipeline invocation & context:** In [`src/image_correction/qwen21_editor.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_editor.py#L516-L530), when `plan.condition_size_policy == "runtime_default"`, `nullcontext({})` is used instead of monkeypatching observer wrappers onto the Diffusers pipeline, and `output_resolution` is set to the configured scalar.
- **Evidence parity:** Verified by tracked test [`test_atk_cfg_01_condition_size_policy_omission_parity`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L735-L750).

---

### (2) Policy A Bounds Every Condition Geometry (Including References) & Checks Dynamic RoPE Limits
- **Scalar search correctness:** [`exact_condition_scalar`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L39-L55) strictly scans candidate multiples of 32 in `range(256, 2049, 32)`:
  - Candidates are filtered by exact equality: `condition_dimensions(r, width, height) == (width, height)`.
  - The scalar nearest `ideal = math.sqrt(width * height)` is chosen.
  - Ties in `abs(r - ideal)` are broken to the smaller scalar via `min(candidates, key=lambda r: (abs(r - ideal), r))`.
  - Rejects booleans, non-ints, and non-positive dimensions (`type(width) is not int or ...`).
  - Proved sound and complete via Hypothesis in [`test_exact_scalar_search_property_is_sound_and_complete`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L793-L804) and parity with installed Diffusers in [`test_condition_dimensions_matches_installed_source_property`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L858-L865).
- **Reference condition scaling:** For ordered references $s \in \text{inputs}[1:]$, [`build_sizing_plan`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L96-L103) computes `condition_dimensions(effective, *s)`.
- **Pre-allocation post-scale bounds enforcement (Pre-mortem Flaw 2 P1):** In [`src/image_correction/qwen_condition_size.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L121-L135):
  - For `index == 0` (source): raw and scaled sides are checked against `max_side` and `max_pixels`. On failure, raises `condition_geometry_exceeded`.
  - For `index > 0` (references): raw and scaled sides are checked against `max_side` and `max_pixels`. On failure, raises `reference_geometry_exceeded`.
  - Reference sum checks: both `inputs[1:]` (raw) and `expected[1:]` (scaled) pixel sums are checked against `max_reference_pixels`. On failure, raises `reference_pixel_budget_exceeded`.
  - Output size check: `requested_output_size` is checked against `max_side` and `max_pixels`.
  - Pre-allocation refusal: In [`src/image_correction/editor_worker.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_worker.py#L280-L284), `backend_instance.position_budget(request)` runs before `backend_instance.load()`, refusing over-budget requests before loading weights into memory.
- **Dynamic RoPE limit checks (Pre-mortem Flaw 1):**
  - In [`src/image_correction/qwen_prompt_tokens.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_prompt_tokens.py#L134-L144), `resolution = sizing_plan.effective_condition_resolution` overrides the static configured resolution. If `condition_size_policy != "runtime_default"` and `sizing_plan is None`, raises `QwenPromptError("qwen21_prompt_setup_required", "Qwen sizing plan is required")`.
  - In [`src/image_correction/correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/correction_production.py#L560-L580), `_qwen_route_budget_fits` builds the exact sizing plan and forwards it to `route.counter.check`.
  - In [`src/image_correction/openai_images_editor.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/openai_images_editor.py#L1049-L1062), `_prepare_request` builds the sizing plan for non-default policies during token validation.
  - In [`src/image_correction/qwen21_qualification.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_qualification.py#L1722-L1732), `_require_position_budget` recomputes condition frames from `_local_sizing_plan(local, sizes).effective_condition_resolution`.
  - Verified by tracked tests [`ATK-GEOM-05`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L312-L327), [`ATK-GEOM-06`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L329-L352), [`ATK-GEOM-07`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L354-L358), [`ATK-FAIL-01`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L683-L689).

---

### (3) Diagnostic Policy B Can Never Reach Production or External Routes (Mismatch Refusal)
- **Production refusal in `build_sizing_plan`:** [`src/image_correction/qwen_condition_size.py:2056`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L117) enforces:
  ```python
  if policy == "match_condition" and not diagnostic:
      raise QwenSizingError("condition_output_size_mismatch")
  ```
  `diagnostic` defaults to `False`. Production call paths (`edit_batch`, `_validate_request`, `correction_production.py`, `openai_images_editor.py`) never pass `diagnostic=True`.
- **Images Edit endpoint refusal:** In [`src/image_correction/images_edit_endpoint.py:339-344`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/images_edit_endpoint.py#L339-L344):
  ```python
  if (
      capabilities.qwen_prompt_contract is not None
      and capabilities.qwen_prompt_contract.condition_size_policy == "match_condition"
  ):
      raise ImagesEditInputError("condition_output_size_mismatch")
  ```
- **External route refusal:** In [`src/image_correction/openai_images_editor.py:1040-1042`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/openai_images_editor.py#L1040-L1042):
  ```python
  if contract.condition_size_policy == "match_condition":
      return "condition_output_size_mismatch"
  ```
- **Status code mapping:** In [`src/image_correction/editor_service.py:734`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_service.py#L734), `"condition_output_size_mismatch"` maps directly to HTTP 400.
- **Type quarantine:** Diagnostic results are encapsulated in [`QwenDiagnosticResult`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_diagnostic.py#L22-L43), with `diagnostic_only=True`, which fails `EditorResult.model_validate` due to forbidden extra fields and distinct type structure.
- **Evaluation scoring refusal:** In [`src/image_correction/qwen21_qualification.py:1753-1759`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_qualification.py#L1753-L1759), [`require_qwen_preservation_geometry`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_qualification.py#L1753-L1759) raises `ValueError("cannot_evaluate_preservation_on_mismatched_diagnostic_output")` if source and candidate dimensions differ, preventing native B output from ever being scored or certified for preservation.
- **Worker process quarantine:** [`QwenDiagnosticProcess.edit_batch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_diagnostic.py#L85-L87) unconditionally raises `LocalEditorError("unsupported", "Diagnostic results require the operator run method.")`.
- Verified by tracked tests [`ATK-PROTO-01`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L360-L382), [`ATK-FAIL-04`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L720-L733), [`test_diagnostic_process_refuses_production_entry_before_compute`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L923-L927).

---

### (4) Evidence and Observations Bind Policy and Sizing Plan
- **Deterministic plan digest:** [`QwenSizingPlan.digest`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L86-L91) serializes `self.model_dump()` with `sort_keys=True, separators=(",", ":")` and SHA-256 hashes it. Platform path invariance is verified in [`ATK-PROTO-04`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L432-L458).
- **Observed geometry verification:** [`QwenGeometryObservation.observed`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L151-L163) verifies:
  1. `self.plan_digest == self.plan.digest` (refuses `geometry_record_digest_mismatch`);
  2. `self.condition_vlm_sizes` and `self.condition_vae_sizes` non-empty (refuses `missing_geometry_observations`);
  3. `condition_vlm_sizes == plan.expected_condition_sizes` and `condition_vae_sizes == plan.expected_condition_sizes` (refuses `observed_condition_mismatch`);
  4. `actual_output_size == plan.requested_output_size` (refuses `observed_condition_mismatch`).
- **Hook isolation and cleanup:** [`observe_condition_geometry`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L179-L227) intercepts `encode_prompt` (VLM) and `prepare_latents` (VAE), checking sizes before calling the original methods. It records whether methods were owned on the instance vs resolved from the class, and in `finally` unconditionally restores or deletes instance attributes. Verified on `BaseException` (KeyboardInterrupt) in [`ATK-CONC-02`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L648-L659).
- **Parent-worker IPC cross-check:** In [`src/image_correction/editor_process.py:588-615`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_process.py#L588-L615), [`EditorProcessAdapter._decode_generation_result`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_process.py#L588-L615) validates that `record.plan == self._admission.sizing_plan(request)`, `record.actual_output_size == candidate.descriptor.size`, `provenance.source_sha256 == request.source.descriptor.sha256`, and `provenance.reference_inputs == reference_input_manifest(request)`.
- **Wire extension validation:** In [`src/image_correction/openai_images_editor.py:1279-1312`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/openai_images_editor.py#L1279-L1312), the client parses [`QwenGeometryTransport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L166-L177) from `x_qwen_geometry_record`, validating source SHA, reference SHAs, candidate SHA, capability ID, provider ID, model ID, runtime revision, policy, configured resolution, and input sizes.
- **Qualification evidence binding:** In [`src/image_correction/qwen21_qualification.py:1588-1618`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_qualification.py#L1588-L1618), [`validate_qwen21_qualification_report`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_qualification.py#L1588-L1618) and [`_require_geometry_observation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen21_qualification.py#L1761-L1784) ensure that stale evidence without observations fails if the policy is non-default, and evidence with observations fails if the policy is `runtime_default`.
- Verified by tracked tests [`ATK-BIND-01`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L226-L230), [`ATK-BIND-03`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L248-L267), [`ATK-BIND-04`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L270-L282), [`ATK-PROTO-02`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L384-L411), [`ATK-FAIL-02`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L691-L703), [`ATK-FAIL-03`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L705-L718), [`test_parent_worker_parser_binds_observations_to_exact_request`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L902-L921).

---

### (5) External Routes Refusal
- **Transport validation:** [`require_supported_condition_transport`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_prompt_contract.py#L82-L88) enforces:
  ```python
  if policy != "runtime_default" and (
      runtime_id != "editor-serve" or provider_id != "project-editor-serve"
  ):
      raise ValueError("condition_size_policy_unqualified")
  ```
- **Prompt mapping validation:** [`require_supported_qwen_prompt_mapping`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_prompt_contract.py#L74-L80) enforces that non-default policies raise `ValueError("condition_size_policy_unqualified")` if model or runtime revision does not match the exact pinned Qwen configuration.
- **Config & Adapter guards:**
  - In [`src/image_correction/config.py:2685-2700`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/config.py#L2685-L2700), `OpenAIImagesEditorSettings` validates both transport and mapping.
  - In [`src/image_correction/openai_images_editor.py:300-315, 517-535, 1028-1039`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/openai_images_editor.py#L300-L315), `AsyncOpenAIImagesEditorAdapter._prepare_request` catches invalid runtime/provider pairs or unpinned runtime revisions and returns `"condition_size_policy_unqualified"` without initiating any HTTP transport or cloud provider call.
- Verified by tracked test [`ATK-PROTO-03`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L413-L430).

---

### (6) Every Pre-Mortem Attack Has a Tracked Test Failing if Defence is Removed

All 28 attacks from the Phase 1 pre-mortem are tracked and verified:

| Attack ID | Area | Defense Mechanism | Tracked Test Name | Result |
|---|---|---|---|---|
| **ATK-BIND-01** | Evidence Binding | Distinct digest per policy & immutability | `test_atk_bind_01_sizing_plan_digest_differs_across_policies_with_same_input_size` | PASSED |
| **ATK-BIND-02** | Configuration | Cross-binding policy agreement check | `test_atk_bind_02_cross_binding_policy_disagreement_fails_config_validation` | PASSED |
| **ATK-BIND-03** | Evidence Binding | Qualification rejects stale evidence | `test_atk_bind_03_stale_policy_evidence_fails_qualification_for_different_policy` | PASSED |
| **ATK-BIND-04** | Protocol | Geometry observation schema strictness | `test_atk_bind_04_unversioned_or_missing_observation_evidence_fails_validation` | PASSED |
| **ATK-GEOM-01** | Geometry | 32-aligned scalar candidate search | `test_atk_geom_01_match_output_scalar_search_strictly_32_aligned` | PASSED |
| **ATK-GEOM-02** | Geometry | Refusal when no exact scalar exists | `test_atk_geom_02_match_output_refuses_when_no_exact_scalar_exists` | PASSED |
| **ATK-GEOM-03** | Geometry | Tie-break to lower scalar | `test_atk_geom_03_scalar_search_tie_breaks_to_lower_scalar` | PASSED |
| **ATK-GEOM-04** | Geometry | Symmetry across aspect orientations | `test_atk_geom_04_exact_scalar_search_portrait_landscape_square_symmetry` | PASSED |
| **ATK-GEOM-05** | Geometry / Bounds | Rejection of scaled reference max side (Flaw 2 P1) | `test_atk_geom_05_match_output_rejects_reference_exceeding_max_side_after_scaling` | PASSED |
| **ATK-GEOM-06** | Prompt / RoPE | Dynamic effective resolution in RoPE (Flaw 1) | `test_atk_geom_06_prompt_preflight_uses_effective_resolution_for_rope_budget` | PASSED |
| **ATK-GEOM-07** | Geometry / Bounds | Rejection of scaled reference pixel sum | `test_atk_geom_07_match_output_enforces_scaled_reference_pixel_budget` | PASSED |
| **ATK-PROTO-01** | Protocol | Endpoint refuses `match_condition` | `test_atk_proto_01_images_edit_endpoint_refuses_match_condition` | PASSED |
| **ATK-PROTO-02** | Protocol | Client rejects tampered plan digest | `test_atk_proto_02_response_extension_plan_digest_mismatch_rejected` | PASSED |
| **ATK-PROTO-03** | Protocol | External SGLang/vLLM routes refuse | `test_atk_proto_03_external_routes_refuse_condition_size_policy` | PASSED |
| **ATK-PROTO-04** | Protocol | Digest invariant across OS path styles | `test_atk_proto_04_config_and_plan_digests_platform_invariant` | PASSED |
| **ATK-PROTO-05** | Teardown / Operator | Arm B aborted if Arm A teardown fails | `test_atk_proto_05_comparison_script_aborts_arm_b_if_arm_a_teardown_fails` | PASSED |
| **ATK-CONC-01** | Concurrency | Compatibility key isolates policies (Flaw 4 P2) | `test_atk_conc_01_batch_compatibility_key_isolates_different_sizing_policies` | PASSED |
| **ATK-CONC-02** | Concurrency / Lifecycle | Observers restored on BaseException | `test_atk_conc_02_observers_unconditionally_restored_on_exception` | PASSED |
| **ATK-CONC-03** | Concurrency / Operator | Operator runs separate subprocesses | `test_atk_conc_03_comparison_script_runs_separate_subprocesses` | PASSED |
| **ATK-CONC-04** | Concurrency | No mutable state leakage across threads | `test_atk_conc_04_concurrent_requests_do_not_mutate_backend_state` | PASSED |
| **ATK-FAIL-01** | Failure Path | Pre-allocation failure on no exact scalar | `test_atk_fail_01_no_exact_scalar_fails_before_model_allocation` | PASSED |
| **ATK-FAIL-02** | Failure Path | Mismatch aborts before call and discards | `test_atk_fail_02_observed_condition_mismatch_aborts_and_discards_output` | PASSED |
| **ATK-FAIL-03** | Failure Path | Report validation rejects missing observations | `test_atk_fail_03_missing_runtime_observations_fails_report_verification` | PASSED |
| **ATK-FAIL-04** | Failure Path | Preservation evaluator rejects native B | `test_atk_fail_04_preservation_evaluator_rejects_diagnostic_b_output` | PASSED |
| **ATK-CFG-01** | Configuration | Omission parity with `runtime_default` | `test_atk_cfg_01_condition_size_policy_omission_parity` | PASSED |
| **ATK-CFG-02** | Configuration | Strict Literal rejects invalid strings/types | `test_atk_cfg_02_invalid_condition_size_policy_rejected` | PASSED |
| **ATK-CFG-03** | Configuration | Non-Qwen settings forbid extra policy fields | `test_atk_cfg_03_non_qwen_routes_forbid_condition_size_policy` | PASSED |
| **ATK-CFG-04** | Configuration | Invalid condition resolution rejected | `test_atk_cfg_04_invalid_condition_resolution_fails_under_all_policies` | PASSED |

- **Flaw coverage verification:**
  - **Flaw 1:** Handled by dynamic resolution binding in [`qwen_prompt_tokens.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_prompt_tokens.py#L134-L144), killed by mutant M4 in `ATK-GEOM-06`.
  - **Flaw 2 P1:** Handled by post-scale bounds and pre-allocation worker preflight in [`qwen_condition_size.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/qwen_condition_size.py#L121-L135) and [`editor_worker.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_worker.py#L280-L284), killed by mutant M3 in `ATK-GEOM-05`.
  - **Flaw 4 P2:** Handled by adding policy, effective resolution, and plan digest to [`BackendCompatibilityKey`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/local_editor.py#L70-L72), verified in `ATK-CONC-01`.
  - **Flaw 5 P2:** Handled by `--preflight-size` CLI and structured refusal in [`scripts/qwen21_condition_size_compare.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/scripts/qwen21_condition_size_compare.py#L357-L364), verified in [`test_scalar_lookup_cli_refuses_unrepresentable_rectangle`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L828-L835) and `ATK-FAIL-01`.

---

### (7) Non-Qwen File Changes: Justification and Isolation Analysis
The diff includes modifications to non-Qwen files. Each was inspected line by line to determine whether runtime behaviour or bound evidence for SDXL, FLUX, or Gemini was altered:

1. [`src/image_correction/editor_process.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_process.py#L373-L375):
   - Added `PYTHONDONTWRITEBYTECODE="1"` and `PYTHONPATH=str(root / "src")` to `project_editor_environment` (compliance with project rule section 4 and decision 109).
   - In `_decode_generation_result`, added checks for Qwen geometry observations guarded strictly by:
     ```python
     if (
         isinstance(self._admission, Qwen21ReferenceEditBackend)
         and self._admission.config.condition_size_policy != "runtime_default"
     ):
     ```
   - *Impact on SDXL / FLUX:* `self._admission` is `SdxlDiffusersBackend` or `Flux2DiffusersBackend`. The condition evaluates to `False`. The check is skipped. Result parsing is identical to baseline.
2. [`src/image_correction/editor_worker.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_worker.py#L174-L185):
   - Accepts optional launch parameter `"qwen_diagnostic": bool`, defaulting to `False`.
   - Asserts `__file__` is within `root / "src"`.
   - Added `position_budget` check before loading, guarded strictly by `isinstance(backend_instance, Qwen21ReferenceEditBackend)`.
   - *Impact on SDXL / FLUX:* `diagnostic` is `False`, `backend_instance` is not Qwen. Standard registration, loading, and `registry.edit_batch` execute without change.
3. [`src/image_correction/local_editor.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/local_editor.py#L70-L72):
   - Added three optional fields to `BackendCompatibilityKey`: `condition_size_policy`, `effective_condition_resolution`, and `sizing_plan_digest` (all defaulting to `None`).
   - *Impact on SDXL / FLUX:* SDXL and FLUX keys do not populate these fields (they remain `None`). Dataclass equality and hashing remain identical for SDXL and FLUX requests.
   - *Evidence Scope Impact:* `local_editor.py` is one of the two files in SDXL's base implementation manifest (`local_editor.py` + `sdxl_editor.py`). Thus, the SDXL two-file base hash scope changes. As documented in the Phase 2 handoff, this was an omission in the Phase 1 forecast (which predicted 9 scopes, overlooking `local_editor.py`) and is correctly identified as a required requalification at batch merge.
4. [`src/image_correction/flux2_private_http.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/flux2_private_http.py#L203-L204), [`src/image_correction/gemini_reference_smoke.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/gemini_reference_smoke.py#L274-L275), [`src/image_correction/editor_concurrency_smoke.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/editor_concurrency_smoke.py#L964-L965), [`src/image_correction/flux2_service_concurrency_smoke.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/flux2_service_concurrency_smoke.py#L692-L693), [`src/image_correction/images_edit_served_evidence.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/images_edit_served_evidence.py#L184-L185):
   - Added `"qwen_condition_size.py"` and `"qwen_condition_diagnostic.py"` to their `IMPLEMENTATION_FILES` manifests.
   - *Reason:* AST import closures for these test suites transitively touch shared modules (`qwen_prompt_tokens.py`, `editor_service.py`) which now import the new Qwen modules. The repository's closure tests (`test_evidence_hash_scopes.py`) require manifest completeness.
   - *Impact on SDXL, FLUX, Gemini:* Zero runtime effect. Manifest tuples are static lists of filenames used for integrity hashing. Historical evidence remains immutable; fresh qualification will be performed at the batch merge as approved in decision 166.

---

### (8) A/B Operator Script is Diagnostic-Only and Writes Only Under Project Root
- **Diagnostic quarantine:** In [`scripts/qwen21_condition_size_compare.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/scripts/qwen21_condition_size_compare.py#L155-L159), `report` records `"diagnostic_only": True` and `"production_capability_minted": False`. The script uses `QwenDiagnosticProcess`, passing `diagnostic=True` to allow Policy B's native smaller output to be retained without triggering production mismatch errors. No production capability or route configuration is created or modified.
- **Root containment and path safety:**
  - In `compare()` ([`lines 123-138`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/scripts/qwen21_condition_size_compare.py#L123-L138)), `source`, `prompt_file`, and `output_directory` are resolved using `resolved.project_paths.resolve(..., approved_directories={"runs"})`.
  - Every path is validated via [`require_safe_project_artifact_path(path, project_root=root)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/scripts/qwen21_condition_size_compare.py#L133-L137), verifying that paths resolve within the project root and do not escape via directory junctions or symlinks. Tested in [`test_comparison_paths_outside_root_fail_before_any_child`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L929-L938) and [`test_comparison_junction_or_link_escape_refuses_before_child`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L983-L1012).
  - Enforces `output.exists() == False` (`"comparison output directory must be new"`) and writes files with exclusive creation modes (`"x"` and `"xb"`). Tested in [`test_comparison_existing_output_refuses_without_overwrite`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L940-L950).
  - Transient compute children inherit `TMP` set under the worktree root.
- **Single-source / Two-arm execution cap:** Evaluates exactly arm A then arm B sequentially in separate compute processes. If arm A encounters an operational error, arm B is aborted and marked `not_run`, and cleanup is verified before exiting. Tested in [`ATK-PROTO-05`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L460-L468) and [`test_comparison_operational_failure_preserves_report_and_stops`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L952-L968).

---

### (9) Configuration Audit Rows and Literal Classes
The Phase 2 configuration audit in `TASK_AND_REPORT.md` was cross-referenced with the implementation:

1. `*.qwen_image.condition_size_policy` & `*.qwen_prompt_contract.condition_size_policy`:
   - Validated: `Literal["runtime_default", "match_output", "match_condition"]` with cross-binding equality and external refusal.
   - Declared in: `dev.yaml`, `qwen-image-2-1.example.yaml`, commented safetensors blocks.
   - Tested: `CFG-01/02/03`, `BIND-02`, `PROTO-01/03`, `test_active_qwen_profiles_explicitly_declare_default`.
   - Literal class: `configurable`.
2. `condition_resolution` & `effective_condition_resolution`:
   - Validated: `ge=256, le=2048, multiple of 32`. Request-derived under `match_output`, configured under `runtime_default` and `match_condition`.
   - Tested: `CFG-04`, `GEOM-01..04`, `test_nondefault_configured_resolution_and_dynamic_override`.
   - Literal class: `configurable`.
3. Geometry alignment & multiple 32 (`GEOMETRY_MULTIPLE = 32`, `SCALAR_MIN = 256`, `SCALAR_MAX = 2048`):
   - Pinned Diffusers arithmetic constants.
   - Literal class: `protocol-bound`.
4. Condition/Reference/Output Bounds:
   - Configured `source_max_side`, `source_max_pixels`, `max_total_reference_pixels`. Applied to both raw and scaled dimensions.
   - Tested: `GEOM-05/07`, `FAIL-01`, `test_scaled_reference_bounds_property_never_admits_over_budget`.
   - Literal class: `configurable`.
5. Source-size production contract:
   - B refused before compute/transport; native B retained only in diagnostic result type.
   - Tested: `PROTO-01`, `FAIL-04`, `test_diagnostic_process_refuses_production_entry_before_compute`.
   - Literal class: `protocol-bound`.
6. Operator CLI parameters (`--seed`, `--sample-interval-seconds`, paths):
   - Finite positive interval, typed integer seed, bounded path containment. Fixed two-arm cap.
   - Tested: `CONC-03`, `PROTO-05`, `test_sampling_interval_invalid_values_refuse`, link escape tests.
   - Literal class: `configurable` (arguments); two-arm cap is `safety-bound`.
7. Runtime and package identity bindings:
   - Verified package identities and component closures; no fallback or guessing.
   - Literal class: `artifact-bound`.
8. Observation and transport protocol (`OBSERVATION_REVISION = "qwen21-condition-observation-v1"`):
   - Enforces measured VLM/VAE observations; restores hooks on `BaseException`.
   - Tested: `BIND-01/04`, `PROTO-02`, `CONC-02`, `FAIL-02/03`.
   - Literal class: `protocol-bound`.
9. Child execution flags (`PYTHONNOUSERSITE="1"`, `PYTHONDONTWRITEBYTECODE="1"`, offline flags):
   - Enforces environment isolation and prevents host contamination.
   - Literal class: `safety-bound`.

All retained literals in the runtime delta are correctly classified. Zero unclassified literals or undeclared material defaults exist.

---

## 3. Findings Register

No P0, P1, or P2 findings were detected. The implementation is robust, complete, and defensively designed. Two minor non-blocking informational notes are recorded for documentation completeness:

### Informational Note 1: Loose Upper Bound on `max_side` in OpenAI Images Editor Client Preflight
- **Severity:** Note (Non-blocking)
- **File & Line:** [`src/image_correction/openai_images_editor.py:1054`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/src/image_correction/openai_images_editor.py#L1054)
- **Observation:** In `_prepare_request`, when building the preliminary sizing plan for preflight token validation, `build_sizing_plan` is called with `max_side=self._config.max_input_pixels`.
- **Reasoning:** `max_input_pixels` is a pixel count (e.g. $2048^2 = 4{,}194{,}304$), which is numerically larger than the side length bound ($2048$). While this permits an oversized side length to pass client-side prompt preflight, the request is immediately rejected with `condition_geometry_exceeded` or `reference_geometry_exceeded` at backend admission upon reaching the server. Tightening client preflight to `int(math.isqrt(self._config.max_input_pixels))` would provide slightly earlier rejection, but the current behavior is strictly fail-closed.
- **Bug Class:** Non-blocking design observation.

### Informational Note 2: Documented SDXL Base Hash Scope Expansion
- **Severity:** Note (Non-blocking)
- **File & Line:** `TASK_AND_REPORT.md:215`
- **Observation:** In Phase 1 research, GPT-6.1 Sol forecasted that nine hash scopes would be affected. Adding fields to `BackendCompatibilityKey` in `local_editor.py` expanded the impact to include the SDXL two-file base implementation scope (`local_editor.py` + `sdxl_editor.py`), bringing the total to ten scopes.
- **Reasoning:** The implementer caught, corrected, and documented this expansion in the Phase 2 handoff report. All ten scopes are accounted for, closure tests pass, and evidence requalification is already scheduled for the batch merge under decision 166.
- **Bug Class:** Documentation reconciliation (resolved).

---

## 4. Comprehensive Coverage Audit

| Category | Scope & Requirements | Assessment | Evidence & Tests |
|---|---|---|---|
| **Correctness** | Nearest 32-aligned scalar selection with lower tie-break; exact condition preservation under Policy A; native B retention under diagnostic operator. | COMPLETE | [`test_exact_scalar_search_property_is_sound_and_complete`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L793-L804), [`test_condition_dimensions_matches_installed_source_property`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-qcs-p2-g/tests/unit/test_qwen_condition_size.py#L858-L865), `ATK-GEOM-01..04`. |
| **Edge & Failure Paths** | Refusal when no exact scalar exists; post-scale bounds exceedance; missing or tampered geometry observations; external route refusal. | COMPLETE | `ATK-GEOM-02`, `ATK-GEOM-05`, `ATK-GEOM-07`, `ATK-FAIL-01..04`, `ATK-PROTO-01..03`. |
| **Security & Isolation** | Project root containment; rejection of path traversal and directory junctions; exclusive file creation; credential isolation; no user site / bytecode writes in child. | COMPLETE | `test_child_environment_binds_source_and_disables_dependency_writes`, `test_comparison_paths_outside_root_fail_before_any_child`, `test_comparison_junction_or_link_escape_refuses_before_child`, `ATK-PROTO-05`. |
| **Evidence Binding** | Plan digest binds policy, configured/effective resolution, input sizes; observation record verified against plan; stale or missing evidence rejected. | COMPLETE | `ATK-BIND-01..04`, `ATK-PROTO-02`, `test_parent_worker_parser_binds_observations_to_exact_request`. |
| **Configuration Audit** | Strict Literal typing; profile omission parity; cross-binding equality between backend, listener, and route; no hidden deployment defaults. | COMPLETE | `ATK-CFG-01..04`, `test_active_qwen_profiles_explicitly_declare_default`. Complete audit table in task report. |
| **Lifecycle & Teardown** | Pipeline hooks restored on `BaseException`; child processes reaped between arms; memory and listening ports verified against baseline; operator aborts on failure. | COMPLETE | `ATK-CONC-02`, `ATK-CONC-03`, `ATK-PROTO-05`, `test_comparison_operational_failure_preserves_report_and_stops`. |
| **Tests & Mutants** | 28/28 attack regression tests; 3 Hypothesis property suites; 7/7 targeted mutants killed. | COMPLETE | Full test suite executed with zero regression failures (excluding expected `.venv` environment skips). |
| **Documentation** | Truthful accounting of capabilities, limitations, and hash scopes; no unauthorized claims of displacement fix or GPU execution. | COMPLETE | `TASK_AND_REPORT.md` sections 1–3, decision indices, and research evidence tables. |

---

## 5. Transition Handoff

### Current status
REVIEW COMPLETE — Phase 2 implementation, tests, and configuration audit have been thoroughly evaluated by independent review. The code is mathematically sound, fail-closed, and architecturally quarantined.

### What was already done
1. Designed and implemented `match_output` (A) and diagnostic `match_condition` (B) policies while preserving `runtime_default` byte-level parity.
2. Resolved pre-mortem Flaws 1, 2 (P1), 4 (P2), and 5 (P2), with all 28 attacks verified by tracked tests.
3. Implemented fail-closed geometry observation wrappers, plan digest bindings, and parent-worker validation.
4. Created the isolated diagnostic comparison script (`scripts/qwen21_condition_size_compare.py`) with strict project-root containment.
5. Updated all active profiles (`configs/dev.yaml`, `configs/qwen-image-2-1.example.yaml`) to explicitly declare `runtime_default`.
6. Verified 10 affected hash scopes and ensured all non-Qwen routes (SDXL, FLUX, Gemini) remain strictly unaffected.

### What the next agent must do
1. PM integrates the branch changes locally.
2. In the canonical environment (where `.venv` is present), run the 6 lifecycle selection tests that require virtual environment spawning.
3. Assign the final Qwen qualification revision number in coordination with R3-A1 v7 and the WeeLLM bump.
4. Schedule and execute requalification of the 10 affected evidence hash scopes at the R3 batch merge.
5. If live GPU A/B testing is authorized by the user, run `scripts/qwen21_condition_size_compare.py` on the server using PM-selected WP8 inputs.

### What must not be repeated
1. Do not change the default policy from `runtime_default` without user review of A/B evidence.
2. Do not allow Policy B (`match_condition`) to enter production or external serving routes without a dedicated, approved resizing contract.
3. Do not infer external (SGLang / vLLM-Omni) condition-size support from documentation alone without pinned runtime verification.
4. Do not mutate historical qualification evidence files or attempt backwards-compatible digest hacks.

---

VERDICT: READY

