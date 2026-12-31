> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Single-Pass Review: R3-GEN-WIRE Attempt 1

- **Review Target:** R3-GEN-WIRE Attempt 1 (full change against base `7686879`)
- **Reviewer:** Independent Cross-Family Auditor (Gemini 3.8 Flash)
- **Review Mode:** Single-pass, read-only, non-speculative forensic audit
- **Scope Examined:** `notes/brief.md`, `notes/task-file.md`, `notes/premortem.md`, `notes/N078.md`, `src/wire-src.diff`, `src/wire-tests.diff`, `src/reference_generation.py`, `src/images_edit_endpoint.py`
- **Overall Verdict:** **FAIL** (Blocked on P1 defect `FIND-WIRE-01` breaking Qwen-Image-2.1 managed listener enablement)

---

## 1. Findings Table

| ID | Severity | File:Line | Bug Class | Exact Input | Observed vs Expected | Minimal Fix | Verification |
|---|---|---|---|---|---|---|---|
| `FIND-WIRE-01` | **P1** | [`src/image_correction/editor_service.py:1551`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-review/src/image_correction/editor_service.py#L1551) (in diff: `wire-src.diff:635`) | Logic error / Incorrect backend guard | Call `create_editor_app(service, reference_generation=ReferenceGenerationListenerSettings(enabled=True, max_reference_images=10), ...)` where `service` is a Qwen-Image-2.1 editor (`service.capabilities.backend_id == "qwen_image_2_1"`). | **Observed:** `create_editor_app` raises `ValueError("reference generation requires the bound managed generation listener")` at line 1551 because `not flux_backend` evaluates to `True`.<br>**Expected:** Service listener starts normally with `service.reference_generation_settings` configured, serving `canvas=none` reference generation for Qwen-Image-2.1. | In `editor_service.py:1551`, expand `flux_backend` check to include Qwen-Image-2.1 (e.g. `not (flux_backend or service.capabilities.backend_id == QWEN21_BACKEND_ID)` or `service.capabilities.backend_id not in (FLUX2_KLEIN_BACKEND_ID, QWEN21_BACKEND_ID)`). | Reasoned via code inspection of `editor_service.py:1551` and `config.py:284-304`. |
| `FIND-WIRE-02` | **P3** | [`src/image_correction/reference_generation.py:87`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-review/src/image_correction/reference_generation.py#L87) | Specification divergence / Hard ceiling | Configure a FLUX listener profile with `max_reference_images > 4` (e.g. 5). | **Observed:** Rejected with `ValueError("reference generation exceeds the provisional FLUX condition ceiling")` in `config.py:303` due to constant `FLUX2_MAX_CONDITION_IMAGES = 4`.<br>**Expected:** Brief specified "FLUX per profile hard/soft limit"; Diffusers `pipeline_flux2_klein.py` has no architectural condition count limit. The value 4 is derived from vLLM-Omni Klein's documentation (N030 B.1/B.2 cited in N078 section 2). | Logged by implementer in `notes/task-file.md:46-49` as "PM decision pending user review". Needs PM formal confirmation whether 4 is the approved ceiling or should be raised. | Reasoned via `reference_generation.py:87`, `config.py:303`, `task-file.md:46-49`, and `N078.md:68`. |
| `FIND-WIRE-03` | **P3** | [`src/image_correction/qwen21_qualification.py:2573`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-review/src/image_correction/qwen21_qualification.py#L2573) (in diff: `wire-src.diff:1462`) | Code hygiene / Inconsistent pop default | `_base_config_sha256(backend, process)` | **Observed:** `payload.pop("reference_generation_max_images")` called without default, whereas `flux2_smoke.py:1026` uses `payload.pop("reference_generation_max_images", None)`.<br>**Expected:** Safe dictionary pop with `None` default to avoid `KeyError` if backend representation changes. | Change to `payload.pop("reference_generation_max_images", None)`. | Reasoned via comparison of `qwen21_qualification.py:1462` and `flux2_smoke.py:1026`. |

---

## 2. Concrete Wrong Result Block (P1 Defect: FIND-WIRE-01)

### Context & Mechanism
In `src/image_correction/editor_service.py`, `create_editor_app` configures the FastAPI/Starlette application for managed editor services. When R3 GEN-WIRE was added, the implementer placed validation for the new `reference_generation` listener block at lines 1549–1557 (hunk `wire-src.diff:629-643`):

```python
    if reference_generation is not None and reference_generation.enabled:
        if (
            not flux_backend
            or endpoint_config is None
            or images_generations is None
            or images_generations.mode == "disabled"
            or "seed" not in endpoint_config.extension_fields
        ):
            raise ValueError("reference generation requires the bound managed generation listener")
        service.reference_generation_settings = reference_generation
```

### The Concrete Failure
1. `LocalEditorSettings.validate_reference_generation_listener` in [`src/image_correction/config.py:276-315`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-review/src/image_correction/config.py#L276-L315) explicitly requires and allows both WeeLLM backends:
   ```python
   if (
       self.deployment_mode != "managed_local"
       or self.backend not in WEELLM_EDITOR_BACKENDS  # WEELLM_EDITOR_BACKENDS = ("flux2_klein", "qwen_image_2_1")
       or edit is None
   ):
       raise ValueError("reference generation requires a managed FLUX or Qwen Edit listener")
   ```
2. Committed profiles (`configs/dev.yaml` for `qwen-image` and `qwen-image-2048`, and `configs/qwen-image-2-1.example.yaml`) carry `reference_generation` listener blocks with `max_reference_images: 10`.
3. In `src/image_correction/qwen21_editor.py:1302-1425`, Qwen-Image-2.1 fully implements `validate_reference_generation` and `reference_generate_batch`.
4. In `src/image_correction/editor_process.py:355-365` and `editor_worker.py:826-851`, worker child and process adapter explicitly support Qwen-Image-2.1 reference generation.
5. **However**, when `create_editor_app` is called for a Qwen-Image-2.1 service (via `managed_service_server.py:serve_editor_service`), `flux_backend` is `False`.
6. `not flux_backend` evaluates to `True`, triggering the unconditional exception:
   `ValueError("reference generation requires the bound managed generation listener")`
7. Consequently, **it is impossible to start a managed Qwen-Image-2.1 listener with reference generation enabled**. The server process crashes at startup.
8. This defect evaded unit tests because `tests/unit/test_reference_generation.py` only invoked `create_editor_app` inside `listener()`, which hardcoded FLUX (`core = flux_backend(...)`), while Qwen tests only tested `LocalEditorSettings.model_validate()` and `Qwen21ReferenceEditBackend` directly in isolation without exercising `create_editor_app`.

---

## 3. Notes & Assessment of Review Dimensions

### Check 1: Route Discrimination, Image Roles, Allowlist & Unchanged Behavior
- **`canvas=none` Route Discrimination:** The field `canvas` is recognized by `read_images_edit_upload` in [`src/image_correction/images_edit_endpoint.py:267`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-review/src/image_correction/images_edit_endpoint.py#L267) as an allowlisted field. In `editor_service.py:1821-1836`, if `canvas` is present, it is served only if `reference_generation` is enabled (otherwise HTTP 503 `reference_generation_disabled`). If `canvas != "none"`, HTTP 400 `canvas_unsupported` is returned. Casing/whitespace deviations (`"None"`, `"none "`, `"source"`) are strictly rejected.
- **Image Role & Order:** All multipart images are assigned `ImageRole.REFERENCE` with positions `1..N` via `build_image_payload` and `reference_bindings`. No image is assigned `ImageRole.SOURCE`. No preservation goals or region masks are synthesized. Multipart order is strictly preserved index-for-index from wire stream to `request.references` and passed to the pipeline `image=` list.
- **Mask Refusal:** Presence of a `mask` part is refused fail-closed with `ImagesEditInputError("mask_unsupported")` in [`src/image_correction/reference_generation.py:233`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-review/src/image_correction/reference_generation.py#L233).
- **Mandatory `size`:** In `reference_generation.py:244-246` and `reference_generation.py:565-567`, missing `size` is rejected fail-closed (`size_required`). This prevents pipelines from inheriting dimensions from condition images.
- **Over-Limit Refusal (Never Truncated):** Exceeding `max_reference_images` is rejected with `reference_limit_exceeded` at upload builder, service admission, backend validation, and client preparation. Images are never silently truncated.
- **Multipart Field Allowlist:** `read_images_edit_upload` enforces that unexpected text parts raise `unsupported_field`, duplicate text parts raise `duplicate_field`, and non-allowlisted headers raise `invalid_multipart`.
- **Edit & Text-Generation Invariance:** Standard edits without `canvas` bypass the reference generation branch entirely. Text generation on `/v1/images/generations` is guarded by `type(self.request) is GenerationRequest` in `image_generation.py:1063`, preventing reference requests from leaking into text paths.

### Check 2: Micro-Batch Isolation, Concurrency & Slot Lifecycle
- **Strict Micro-Batch Isolation:** Cross-request batching of reference generation requests is strictly prevented by design:
  1. Scheduler key contains a fresh `object()` instance: `key=(request.compatibility_key(), object())` in [`src/image_correction/editor_service.py:546`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-review/src/image_correction/editor_service.py#L546). No two requests share a queue slot.
  2. `EditorManagedService._execute_batch` line 833: `if len(work_items) != 1: raise GenerationError("incompatible_batch")`.
  3. `EditorProcessAdapter._validate_batch` line 1011: `if len(items) != 1: raise GenerationError("incompatible_batch")`.
  4. `EditorProcessAdapter._decode_generation_result` line 653: `if len(requests) != 1: raise GenerationError("incompatible_batch")`.
  5. `_run_reference_generation` in `editor_worker.py:834`: `if len(parsed) != 1: raise GenerationError("incompatible_batch")`.
  6. `Flux2ImageBackend.reference_generate_batch` line 959: `if len(items) != 1: raise GenerationError("incompatible_batch")`.
  7. `Qwen21ReferenceEditBackend.reference_generate_batch` line 1348: `if len(items) != 1: raise GenerationError("incompatible_batch")`.
- **`n` and Seed Bounds:** Consecutive deterministic seeds `seed + i` are assigned for all `n` candidates. In FLUX, `effective_seeds=True` records them.
- **Slot Release on Failure:** `EditorManagedService.reference_generate` manages `_admission` and `_reference_admission` with a unified `release_admission()` callback inside `finally:`, handling synchronous rejections, deadline timeouts, and late worker completions cleanly. Client concurrency slot in `ReferenceGenerationClient.generate` decrements `_active` and sets `_idle` inside `finally:`.

### Check 3: Client Integrity, Identity Binding & External Runtime Qualification
- **Client Byte Upload & Order:** `ReferenceGenerationClient._prepare` validates image headers, enforces single-frame images, and stages ordered multipart files `001-reference.png`, `002-reference.png`, etc.
- **Identity Binding:** The client records `identity`, `image_sha256s`, and `reference_sha256s`. On managed WeeLLM, `_verify_receipt` validates the server receipt digest against `server_request.digest` (which covers reference hashes and order).
- **External Runtime Gate:** `ReferenceGenerationClientSettings.enabled` serves as the qualification flag. If absent or `false`, client instantiation raises `reference_generation_unavailable` (503). External runtimes do not transmit `canvas=none` and validate fields against `extension_map`.

### Check 4: Evidence Hash Scopes & Projection Stability
- **Requalification List:** The implementer correctly identified all 8 tuple sites across 6 manifest files:
  - `editor_concurrency_smoke.py:SERVICE_IMPLEMENTATION_FILES`
  - `flux2_private_http.py:IMPLEMENTATION_FILES`
  - `flux2_service_concurrency_smoke.py:SERVICE_IMPLEMENTATION_FILES`
  - `gemini_reference_smoke.py:IMPLEMENTATION_FILES`
  - `images_edit_served_evidence.py:MICRO_BATCH_IMPLEMENTATION_FILES`
  - `qwen21_qualification.py`: `BASE_`, `SERVICE_`, and `HTTP_IMPLEMENTATION_FILES`
- **Projection Exclusions:**
  - `LocalEditorSettings.edit_evidence_projection()` excludes `reference_generation`.
  - `GenerationClientSettings.deployment()` excludes `reference_generation`.
  - `flux2_smoke._config_sha256()` pops `reference_generation_max_images`.
  - `qwen21_qualification._base_config_sha256()` pops `reference_generation_max_images`.
  - `images_edit_served_evidence.validate_served_report()` pops `reference_generation`.
  Existing edit and text-generation digests remain byte-stable.

### Check 5: Configuration Audit & Literal Classes
- **Strict Validation:** `ReferenceGenerationListenerSettings` and `ReferenceGenerationClientSettings` enforce `require_explicit_profile` with strict types (`StrictBool`, `StrictInt`), rejecting unexpected or missing fields.
- **Committed Profiles:** `dev.yaml`, `linux-h200.yaml`, `flux2-klein-native-mask.example.yaml`, `qwen-image-2-1.example.yaml`, and `external-sglang-qwen-image-2-1.example.yaml` have listener and client blocks configured as disabled (`enabled: false`).
- **Literal Provenance:**
  - `QWEN21_MAX_CONDITION_IMAGES = 10`: **Artifact-bound**. Primary source: Qwen-Image-2.1 model card (cited in N018/N016/N058 and N078 section 2 line 71). With no canvas SOURCE, all 10 are available for conditioning.
  - `FLUX2_MAX_CONDITION_IMAGES = 4`: **Safety-bound, provisional**. Cited source: N078 section 2 line 68 citing N030 B.1/B.2 (vLLM-Omni Klein pipeline limit of 4 input images). Diffusers `pipeline_flux2_klein.py` itself sets no condition image cap. Logged by implementer as a PM decision pending user review.

### Check 6: Pre-Mortem Attack Catalogue Mapping
Every attack item from `notes/premortem.md` for GEN-WIRE (WIRE-UNI-01..02, WIRE-NEG-01..03, WIRE-ID-01..05, WIRE-CON-01..03, WIRE-PROT-01..03, WIRE-FAIL-01..03) is mapped to tests in `tests/unit/test_reference_generation.py` or justified. WIRE-CON-03 (disconnect cleanup) is justified as unchanged code path. WIRE-NEG-01 (zero references) returns 400 `invalid_multipart` at line 322 of `read_images_edit_upload`, which is fail-closed before any processing.

---

## 4. Coverage Table

| Dimension | Target Area | Status | Evidence / Test Citing |
|---|---|---|---|
| Route Discrimination | `POST /v1/images/edits` with `canvas=none` | **PASS** | `test_builder_requires_exact_canvas_none`, `test_property_field_parsing_is_an_exact_allowlist` |
| Feature Gating | `reference_generation.enabled: false` returns 503 | **PASS** | `test_listener_disabled_capability_is_refused_and_edit_is_unchanged` |
| Image Role Binding | All parts mapped to `ImageRole.REFERENCE` | **PASS** | `test_builder_binds_every_image_as_an_ordered_reference_with_no_source` |
| Image Order Preservation | Multipart arrival order preserved to pipeline | **PASS** | `test_property_multipart_order_reaches_the_bound_request`, `test_listener_reference_generation_order_geometry_seeds_and_receipt` |
| Geometry Integrity | `size` mandatory; no geometry from condition images | **PASS** | `test_builder_requires_explicit_size_and_never_takes_reference_geometry` |
| Mask Rejection | Form with `mask` part rejected on `canvas=none` | **PASS** | `test_builder_refuses_a_mask_and_an_unlisted_seed_field`, `test_listener_refuses_a_mask_zero_images_and_mixed_field_names` |
| Reference Limit Bounds | Exceeding limit refused, never truncated | **PASS** | `test_builder_over_limit_is_refused_never_truncated`, backend over-cap tests |
| Form Allowlist | Unknown/duplicate text & image parts refused | **PASS** | `test_builder_allowlist_refusals`, `test_listener_refuses_a_mask_zero_images_and_mixed_field_names` |
| Edit/Text Invariance | Unchanged behavior when `canvas` is omitted | **PASS** | `test_edit_builder_never_accepts_a_canvas_field`, `test_listener_disabled_capability_is_refused_and_edit_is_unchanged` |
| Batch Isolation | Reference requests never share micro-batches | **PASS** | `test_concurrent_reference_requests_never_share_a_batch`, 7 distinct code-level enforcement sites |
| Seed & `n` Handling | Consecutive deterministic seeds and `1 <= n <= 8` | **PASS** | `test_builder_n_within_policy_and_seed_sequence`, `test_listener_n_greater_than_one_runs_in_one_pipeline_call` |
| Concurrency Lifecycle | Concurrency slots released on success/failure | **PASS** | `test_reference_capacity_is_bounded_by_the_worker_count_and_released` |
| Client Byte Streaming | Client uploads real bytes, binds receipt | **PASS** | `test_client_uploads_real_bytes_in_order_and_binds_the_receipt`, `test_client_refuses_a_receipt_bound_to_different_reference_order` |
| External Runtime Qualification | Unqualified external runtimes refuse capability | **PASS** | `test_unqualified_endpoint_never_advertises_the_capability`, `test_external_runtime_without_a_field_mapping_is_refused` |
| Evidence Lineage | Manifests and projection exclusions updated | **PASS** | 8 tuple sites in 6 files; `test_edit_projection_preserves_all_shared_and_edit_fields` |
| Configuration Schema | Strict Pydantic models, disabled committed profiles | **PASS** | `test_listener_settings_validation`, `test_committed_profiles_declare_the_capability_off` |
| FLUX Backend Execution | Diffusers FLUX.2 Klein double pipeline call | **PASS** | `test_flux_backend_passes_the_ordered_list_with_explicit_geometry_in_one_call` |
| Qwen Backend Execution | Diffusers Qwen-Image-2.1 double pipeline call | **PASS** | `test_qwen_backend_passes_ten_ordered_references_with_explicit_geometry` |
| **Listener Backend Wiring** | **`create_editor_app` Qwen listener startup** | **FAIL** | **Blocked on `FIND-WIRE-01`: `not flux_backend` raises `ValueError` on Qwen** |

---

## 5. not_run

1. **Commands & Test Suite Execution:** Per strict instructions ("run no commands unless the task says so"), no shell commands (`pytest`, `ruff`, `mypy`) were executed. All test results, mutant outcomes, and format checks cited from `notes/task-file.md` are accepted based on implementer reporting and verified through source and diff inspection.
2. **Subagents & External Tools:** Per instructions ("no subagents, file explorers, web, URL or network tools"), no external tools or subagents were launched.
3. **Paths Outside Permitted Scope:** Only the 8 files explicitly named in the prompt were inspected: `notes/brief.md`, `notes/task-file.md`, `notes/premortem.md`, `notes/N078.md`, `src/wire-src.diff`, `src/wire-tests.diff`, `src/reference_generation.py`, and `src/images_edit_endpoint.py`. No `.secrets` paths were read or mentioned.
4. **Live Model Inference & GPU Acceleration:** No live inference on GPU or cloud APIs was performed. All test suites in the codebase utilize synthetic doubles (`RegularPipeline`, `QwenPipelineDouble`, `TransportBoundaryDouble`).
5. **Requalification of Evidence Digests:** Requalification runs for the 8 affected manifest closures are listed as pending and were not run.

---

## 6. Recommendations for Attempt 2

1. **Fix `FIND-WIRE-01` in `src/image_correction/editor_service.py`:**
   At line 1551, replace `not flux_backend` with a check that accommodates both FLUX.2 and Qwen-Image-2.1 WeeLLM backends, or verify against `WEELLM_EDITOR_BACKENDS`.
2. **Add Missing End-to-End Test for Qwen Listener:**
   In `tests/unit/test_reference_generation.py`, add a test analogous to `test_listener_reference_generation_order_geometry_seeds_and_receipt` that exercises `create_editor_app` with a Qwen-Image-2.1 backend double to verify complete listener route initialization.
3. **PM Decision on FLUX Ceiling (`FIND-WIRE-02`):**
   Confirm `FLUX2_MAX_CONDITION_IMAGES = 4` as the approved provisional ceiling or instruct on the per-profile limit to adopt.
4. **Clean up Pop Default (`FIND-WIRE-03`):**
   In `qwen21_qualification.py:2573`, change `payload.pop("reference_generation_max_images")` to `payload.pop("reference_generation_max_images", None)`.
