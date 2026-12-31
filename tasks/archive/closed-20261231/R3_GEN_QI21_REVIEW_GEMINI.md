> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

FAIL

# Independent Code Review: R3-GEN-QI21 (Attempt 1)

## Executive Summary

- **Review Target:** R3-GEN-QI21 attempt 1 by Codex Sol (branch `r3-gen-qi21-20261008`, base `415b9b79e408b6ade0347358680f928246a0a296`).
- **Scope:** New generation service route (`/v1/images/generations`), client factory and transport boundary (`AsyncImageGenerationClient`), model loading and worker execution (`qwen21_editor.py`, `editor_worker.py`, `editor_process.py`), configuration schema (`image_generation.py`, `image_generation_client.py`, `config.py`), GPU smoke script (`scripts/qwen21_generation_smoke.py`), and handoff alignment with the pre-mortem attack catalogue.
- **Verdict:** **FAIL**
- **Finding Summary:** 6 findings total (0 P0, 2 P1, 2 P2, 2 P3).
- **Key Blockers:**
  1. **P1:** Client SDK error parsing in `image_generation_client.py` looks up error codes at the root of `error.body` instead of nested within `error_body["error"]`, causing every valid server error (e.g., 400 `invalid_prompt`, 429 `overloaded`, 503 `generation_disabled`) to be clobbered into `generation_transport_failed` (HTTP 502).
  2. **P1:** In `qwen21_editor.py`, `generate_batch` asserts `image.mode == "RGB"`, whereas the pinned Qwen21 VAE decodes 4-channel latents to RGBA PIL images (as documented in `flatten_rgba_over_white`), causing live text-to-image generation to crash with `invalid_output` (HTTP 500).
  3. **P2:** Client extension mapping validator unconditionally requires all five `EXTENSION_FIELDS` to be present in `extension_map`, which permanently rejects calls to external runtimes (SGLang Diffusion, vLLM-Omni) whose profiles leave `extension_map: {}` or do not expose server-fixed parameters such as `precision`.
  4. **P2:** Audit gap between pre-mortem attacks and tests: `ATK-RES-01` (8 GB VRAM exhaustion / 2048x2048 rejection) and `ATK-SEC-02` (credential redaction in logger traces) lack named verification tests in `HANDOFF.md`.

---

## Review Dimensions & Coverage Audit

| Review Dimension | Subsystem / Files Reviewed | Assessment | Status |
|---|---|---|---|
| **Core Correctness & Request Normalization** | `image_generation.py`, `image_generation_client.py` | Strict parsing, multiple-32 geometry validation, seed arithmetic, CFG / negative prompt pairing. | **PASS** |
| **Error Handling & Response Boundary** | `image_generation_client.py`, `editor_service.py` | SDK error parsing looks up top-level `"code"` on OpenAI error payload, masking real server errors into 502. | **FAIL** (P1) |
| **Model & VAE Output Handling** | `qwen21_editor.py:597` | Model VAE decodes 4 channels (RGBA), but `generate_batch` rejects non-RGB modes without flattening. | **FAIL** (P1) |
| **Protocol Fidelity: Managed WeeLLM** | `editor_service.py`, `editor_worker.py`, `image_generation_client.py` | JSON route `/v1/images/generations`, `/capabilities`, multipart edit isolation, condition batch isolation, and receipt validation. | **PASS** |
| **Protocol Fidelity: External SGLang & vLLM** | `image_generation_client.py`, `configs/*.yaml` | Mandatory mapping of all 5 extension fields blocks external endpoints with empty/partial extension maps. | **FAIL** (P2) |
| **Identity & Evidence Binding** | `image_generation.py`, `images_edit_served_evidence.py` | AST transitive closure over 8 entry modules, strict SHA checks, deployment digest binding, and 4-label identity equality. | **PASS** |
| **Configuration Audit & Literals** | `config.py`, `image_generation.py`, `configs/dev.yaml` | All user values explicit; defaults validated; geometry, steps, guidance, seed bounds enforced; literals classified. | **PASS** |
| **Concurrency & Lifecycle** | `editor_service.py`, `editor_process.py`, `editor_worker.py` | Shared scheduler micro-batches compatible requests; device leases held during compute; unload on drain/timeout/cancel. | **PASS** |
| **Security & Secrets** | `image_generation_client.py`, `editor_service.py` | Non-loopback HTTPS enforced, direct `.secrets/` path restriction, constant-time bearer validation, header filtering. | **PASS** |
| **GPU Smoke Script** | `scripts/qwen21_generation_smoke.py` | Validates import origin, records client metadata, writes image files and execution results, fails transparently on error. | **PASS** (Minor P3) |
| **Pre-Mortem Attack Coverage** | `HANDOFF.md`, `PREMORTEM.md` | 18 attack rows evaluated; 2 attacks (ATK-RES-01, ATK-SEC-02) have missing or unnamed tests in the handoff. | **FAIL** (P2) |
| **Documentation & Scope Invariants** | `docs/note/N072-*.md`, `HANDOFF.md`, `configs/README.md` | Comprehensive note N072; stale scopes identified; no credentials or model weights committed. | **PASS** |

---

## Pre-Mortem Attack Catalogue Audit (18 Tracked Attacks)

| Attack ID | Catalogue Invariant & Proposed Test | Handoff Claimed Invariant & Test Name | Audit Status | Finding / Discrepancy |
|---|---|---|---|---|
| **ATK-MOD-01** | Unified bundle manifest check; `test_t2i_rejects_edit_checkpoint_manifest` | `test_editor_package_identity.py::test_a_gguf_identity_is_only_the_approved_bundle`, `test_qwen21_artifacts.py::test_runtime_bundle_rejects_unapproved_manifest_identity` | Covered | Validated against shared registered bundle. |
| **ATK-MOD-02** | Exact component closure; `test_closure_rejects_mismatched_vae_tensors` | `test_qwen21_component_mapping.py::test_vae_closure_requires_exact_official_headers`, `test_qwen21_editor.py::test_runtime_component_verification_fails_closed` | Covered | Structural closure checked before compute. |
| **ATK-MOD-03** | Verified quantization only; `test_reject_unqualified_quantization` | `test_qwen21_component_mapping.py::test_unimplemented_quant_markers_fail` | Covered | Unqualified quantizations fail validation. |
| **ATK-PRO-01** | JSON only, reject multipart; `test_generations_rejects_multipart_payload` | `test_endpoint_contract_and_shared_generation_edit_admission`, `test_request_refusals` | Covered | Strict content-type 415 and allowlisted field validation. |
| **ATK-PRO-02** | Divisibility by 32 & geometry bounds; `test_generations_rejects_non_multiple_32` | `test_request_refusals`, `test_size_grammar_property` | Covered | Enforced in `parse_size` and `normalize_generation`. |
| **ATK-PRO-03** | Runtime protocol divergence; `test_route_preflight_rejects_unqualified_runtime` | `test_external_unverified_field_mapping_refused`, `test_evidence_identity_policy_source_deployment_and_class` | Covered | Explicit runtime binding; unmapped runtimes refused. |
| **ATK-PRO-04** | Deterministic seeding & bounded n; `test_generations_enforces_seed_and_n1` | `test_seed_property`, `test_request_refusals`, `test_backend_generation_calls_real_adapter_text_only` | Covered | Bounded `n` and consecutive seeds enforced per Decision 188a. |
| **ATK-CFG-01** | Explicit inference parameters; `test_config_fails_on_missing_generation_fields` | `test_every_setting_is_required`, `test_client_requires_every_field` | Partial | Scheduler is inherited from pipeline, not configurable in schema. |
| **ATK-CFG-02** | Explicit validated dtype; `test_precision_configuration_override` | `test_precision_guard_uses_configured_device`, `test_configuration_overrides` | Covered | `bfloat16`/`float32` validated against device CC. |
| **ATK-RES-01** | 8 GB resolution cap & budget; `test_8gb_admission_rejects_2048_resolution` | "request oversized refusal, active listener envelope" | **MISSING TEST** | No specific test named in handoff table for 8 GB profile rejecting 2048 resolution before admission. |
| **ATK-RES-02** | GPU lease conflict; `test_generation_fails_on_gpu_lease_conflict` | `test_generation_gpu_lease_conflict_releases_slot` | Covered | Slot release verified on lease timeout/conflict. |
| **ATK-RES-03** | Process termination on timeout/cancel; `test_generation_worker_reaped_on_timeout` | `test_generation_timeout_keeps_admission_until_cleanup`, `test_generation_http_cancellation_drains_owned_runtime` | Covered | Service-level admission and worker cleanup tested; subprocess reap in worktree noted `not_run`. |
| **ATK-EVI-01** | Bound output metadata receipt; `test_generation_provenance_binding` | `test_worker_envelope_binding_and_output_geometry`, client enhanced round-trip | Covered | Hash binding verified for prompt, parameters, output bytes. |
| **ATK-EVI-02** | Stale qualification evidence rejection; `test_evidence_loader_rejects_stale_hash` | `test_evidence_identity_policy_source_deployment_and_class` | Covered | Transitive AST closure re-hashed on route composition. |
| **ATK-SEC-01** | Remote TLS & Bearer auth; `test_generation_service_refuses_remote_bind_without_tls` | `test_client_configuration_refusals`, endpoint authentication checks | Covered | Non-loopback HTTPS and secret path validation enforced. |
| **ATK-SEC-02** | Redact auth headers in logs; `test_logger_redacts_auth_header` | "SDK response-boundary, fixed-error and pool DEBUG refusal tests" | **MISSING TEST** | No unit test named verifying logger filter redacts tokens in logs/traces. |
| **ATK-QLT-01** | Delivery != prompt adherence; `test_quality_gate_rejects_blank_image_despite_http_200` | `test_client_enhanced_round_trip_and_quality_separation` | Covered | `quality_acceptance` explicitly bound to `"not_evaluated"`. |
| **ATK-QLT-02** | Pinned tokenizer token overflow; `test_prompt_guard_refuses_overflow_tokens` | `test_backend_reserved_tokens_before_load`, `test_backend_token_overflow_before_load` | Covered | Counts prompt and chat template tokens against 8192 RoPE limit. |

---

## Detailed Findings

### [Finding 1] Client SDK Error Decoding Masks Real Server Errors into Generic HTTP 502
- **Severity:** P1
- **File:line:** [src/image_generation_client.py:2215-2228](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-qi21-review/src/image_generation_client.py#L2215-L2228)
- **Bug Class:** Protocol Decoding Defect / Error Handling Regression
- **Reasoning Path:**
  1. On HTTP 4xx/5xx responses, `_bounded_async_transport` formats errors according to the standard OpenAI specification:
     `{"error": {"code": code, "message": "Image generation refused", "param": param}}`.
  2. The installed `openai` Python SDK raises an `APIStatusError`, storing this parsed JSON dict on `error.body`.
  3. In `AsyncImageGenerationClient.generate()`, lines 2215-2218 attempt to unpack the error code and parameter:
     ```python
     error_body = getattr(error, "body", None)
     status = getattr(error, "status_code", None)
     code = error_body.get("code") if isinstance(error_body, dict) else None
     param = error_body.get("param") if isinstance(error_body, dict) else None
     ```
  4. Because `"code"` and `"param"` are nested under `error_body["error"]`, `error_body.get("code")` evaluates to `None`.
  5. Line 2220 `isinstance(code, str)` is `False`, bypassing the check for `SERVER_ERROR_CODES`.
  6. The client defaults to `failure = "generation_transport_failed"` and `failure_status = 502`.
- **Observed vs Expected:**
  - *Observed:* Every legitimate server error (e.g., 400 `invalid_prompt`, 400 `size_geometry_unsupported`, 429 `overloaded`, 503 `generation_disabled`) is transformed into `GenerationError("generation_transport_failed", 502)`.
  - *Expected:* The client unpacks `error_body.get("error", {}).get("code")`, returning the true server error code and HTTP status code.
- **Concrete Wrong Result:**
  A client request rejected by the server with HTTP 400 and `{"error": {"code": "invalid_prompt", ...}}` raises `GenerationError("generation_transport_failed", 502)` instead of `GenerationError("invalid_prompt", 400)`.
- **Minimal Fix:**
  ```python
  payload = (
      error_body.get("error")
      if isinstance(error_body, dict) and isinstance(error_body.get("error"), dict)
      else error_body
  )
  code = payload.get("code") if isinstance(payload, dict) else None
  param = payload.get("param") if isinstance(payload, dict) else None
  ```

---

### [Finding 2] Live Qwen21 VAE Output Rejected by Non-RGB Assertion in `generate_batch`
- **Severity:** P1
- **File:line:** [src/qwen21_editor.py:593-599](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-qi21-review/src/qwen21_editor.py#L593-L599)
- **Bug Class:** Runtime Contract Mismatch / Artifact Decoding Defect
- **Reasoning Path:**
  1. In `qwen21_editor.py:1018-1030`, the codebase explicitly documents that the pinned Qwen-Image-2.1 VAE decodes 4 channels into RGBA (`"the pinned VAE decodes four channels (RGBA)"`), which the reference edit path flattens over white via `flatten_rgba_over_white()` (line 693).
  2. In the new `generate_batch()` method, lines 593-599 iterate over the images returned by `pipeline(...)`:
     ```python
     for image in images[offset : offset + request.n]:
         if (
             not isinstance(image, Image.Image)
             or image.size != request.dimensions
             or image.mode != "RGB"
         ):
             raise GenerationError("invalid_output", 500)
     ```
  3. The author intentionally enforced `image.mode != "RGB"` without channel conversion (HANDOFF.md line 32, "refuse non-RGB instead of adding a background. Real Pillow synthetic-image tests").
  4. When Diffusers `QwenImage21Pipeline` runs on real weights, its VAE produces RGBA PIL images (`image.mode == "RGBA"`).
  5. Line 597 triggers on `image.mode != "RGB"`, causing every real text-to-image inference invocation to crash with HTTP 500 `invalid_output`.
- **Observed vs Expected:**
  - *Observed:* Pipeline outputs in mode `"RGBA"` fail the `mode == "RGB"` check and raise `GenerationError("invalid_output", 500)`.
  - *Expected:* The backend safely handles RGBA outputs produced by the pinned VAE using `flatten_rgba_over_white()` before format encoding, or confirms RGB normalization during postprocessing.
- **Concrete Wrong Result:**
  Running text-to-image generation through the WeeLLM / Diffusers Qwen-Image-2.1 pipeline decodes 4-channel latents to RGBA. `generate_batch` rejects the image mode and raises `GenerationError("invalid_output", 500)`.
- **Minimal Fix:**
  ```python
  for image in images[offset : offset + request.n]:
      if not isinstance(image, Image.Image) or image.size != request.dimensions:
          raise GenerationError("invalid_output", 500)
      rgb_image = flatten_rgba_over_white(image) if image.mode == "RGBA" else image
      if rgb_image.mode != "RGB":
          raise GenerationError("invalid_output", 500)
      buffer = io.BytesIO()
      rgb_image.save(
          buffer,
          format={"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}[request.output_format],
          **settings.encoding.parameters(request.output_format),
      )
  ```

---

### [Finding 3] Extension Map Validator Blocks External Endpoints Lacking All 5 Extension Fields
- **Severity:** P2
- **File:line:** [src/image_generation_client.py:2102-2114](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-qi21-review/src/image_generation_client.py#L2102-L2114)
- **Bug Class:** Configuration Validation / Protocol Divergence Handling
- **Reasoning Path:**
  1. In `AsyncImageGenerationClient.generate()`, lines 2102-2104 compute `missing`:
     ```python
     missing = (set(EXTENSION_FIELDS) - set(self.settings.extension_map)) | (
         set(EXTENSION_FIELDS) - supported
     )
     ```
  2. This requires `set(EXTENSION_FIELDS).issubset(set(self.settings.extension_map))` unconditionally.
  3. `EXTENSION_FIELDS` consists of: `{"num_inference_steps", "true_cfg_scale", "negative_prompt", "seed", "precision"}`.
  4. In `configs/linux-h200.yaml` and `configs/external-sglang-qwen-image-2-1.example.yaml`, `extension_map: {}` is set.
  5. As a result, `missing` is non-empty on every invocation, raising `GenerationError("runtime_field_unsupported", param="negative_prompt")` even when the client request sends only standard OpenAI parameters (`prompt`, `size`, `n`, `model`).
  6. External engines like SGLang and vLLM-Omni configure `precision` once at daemon startup and do not accept `precision` in request bodies. Forcing `precision` in `extension_map` requires either passing an unsupported field or facing outright client refusal.
- **Observed vs Expected:**
  - *Observed:* External profiles with `extension_map: {}` or omitting daemon-fixed parameters cannot execute any generation request.
  - *Expected:* Only extension fields that are actively populated or non-default in the generation request should be required in `extension_map`.
- **Concrete Wrong Result:**
  Calling `client.generate("A cup of tea")` using the external SGLang or Linux H200 profile unconditionally raises `GenerationError("runtime_field_unsupported", param="negative_prompt")` before any network packet is transmitted.
- **Minimal Fix:**
  ```python
  active_extensions = {
      key
      for key in EXTENSION_FIELDS
      if key in ("seed", "num_inference_steps")
      or getattr(request, key, None) is not None
  }
  missing = (active_extensions - set(self.settings.extension_map)) | (active_extensions - supported)
  ```

---

### [Finding 4] Pre-Mortem Attack Invariants ATK-RES-01 and ATK-SEC-02 Lack Named Tests in Handoff
- **Severity:** P2
- **File:line:** [HANDOFF.md:120,126](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-qi21-review/HANDOFF.md#L120), [PREMORTEM.md:41-43,63-65](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-qi21-review/PREMORTEM.md#L41-L43)
- **Bug Class:** Test Coverage Omission / Gate Compliance Failure
- **Reasoning Path:**
  1. `BRIEF.md` instructs the reviewer to audit: "tests named in the handoff vs every pre-mortem attack (list any attack without a test)".
  2. For `ATK-RES-01 (8 GB GPU VRAM exhaustion)`: PREMORTEM specifies `test_8gb_admission_rejects_2048_resolution` verifying that oversized requests fail before admission. HANDOFF.md line 120 lists descriptive phrases ("request oversized refusal, active listener envelope") without naming a dedicated unit test.
  3. For `ATK-SEC-02 (Credential exposure in logs)`: PREMORTEM specifies `test_logger_redacts_auth_header` verifying that log handlers redact Authorization tokens. HANDOFF.md line 126 cites response-boundary and pool DEBUG refusal tests, but names no test verifying logger sanitization.
  4. For `ATK-CFG-01 (Hidden inference defaults)`: PREMORTEM requires `scheduler` to be explicit in validated config. The handoff notes that the pipeline scheduler remains inherited rather than user-configurable.
- **Observed vs Expected:**
  - *Observed:* ATK-RES-01 and ATK-SEC-02 lack specific named regression tests in `HANDOFF.md`.
  - *Expected:* Every attack in the pre-mortem catalogue must cite a named CPU regression test verifying the invariant.
- **Concrete Wrong Result:**
  Without `test_logger_redacts_auth_header`, changes to logger configuration could inadvertently leak Bearer tokens into debug logs during request dispatch. Without an admission test for 8 GB profile resolution limits, 2048x2048 requests on memory-constrained devices could escape pre-admission rejection.
- **Minimal Fix:**
  Add and record `test_8gb_admission_rejects_2048_resolution` and `test_logger_redacts_auth_header` in `tests/unit/test_image_generation.py`.

---

### [Finding 5] Smoke Script Package Version Lookup Fragility for `httpx`
- **Severity:** P3
- **File:line:** [src/qwen21_generation_smoke.py:41-45](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-qi21-review/src/qwen21_generation_smoke.py#L41-L45)
- **Bug Class:** Dependency Inspection Mismatch
- **Reasoning Path:**
  In `qwen21_generation_smoke.py`, line 43 collects client package versions via:
  `for name in ("openai", "pydantic", "httpx", "Pillow")`.
  Meanwhile, `image_generation_client.py` line 2021 specifically imports `httpx2`.
  If an environment installs `httpx2` under its own distribution package name without an `httpx` metadata entry, `importlib.metadata.version("httpx")` raises `PackageNotFoundError` before smoke execution begins.
- **Observed vs Expected:**
  - *Observed:* The script looks up `"httpx"` metadata while runtime imports `"httpx2"`.
  - *Expected:* The script checks package metadata safely with fallback or checks both names.
- **Minimal Fix:**
  ```python
  def _safe_version(pkg: str) -> str:
      try:
          return importlib.metadata.version(pkg)
      except importlib.metadata.PackageNotFoundError:
          return "unrecorded"
  ```

---

### [Finding 6] Runtime Settings Validator Permits Managed WeeLLM Client Without Listener
- **Severity:** P3
- **File:line:** [src/config.py:5439-5452](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-qi21-review/src/config.py#L5439-L5452)
- **Bug Class:** Configuration Schema Validation Gap
- **Reasoning Path:**
  In `RuntimeSettings.validate_managed_generation_binding()`:
  `listeners` filters `editor.local` and `local_services` for managed Qwen listeners with generation configured.
  If a full profile defines `editor.local` with `backend: sdxl_inpaint` or `flux2_klein_native_mask` and simultaneously enables `generation: {runtime: managed_weellm}`, `listeners` evaluates to `[]`.
  The block `if listeners:` is skipped, silently passing validation even though a managed WeeLLM client cannot bind to an SDXL or FLUX listener.
- **Observed vs Expected:**
  - *Observed:* Managed WeeLLM client passes validation in profiles lacking a managed Qwen listener.
  - *Expected:* If `editor.local` is defined, `validate_managed_generation_binding()` should require at least one compatible managed Qwen listener.
- **Minimal Fix:**
  ```python
  if self.editor.local is not None and not listeners:
      raise ValueError("managed generation requires a managed Qwen editor listener")
  ```

---

## Conclusion & Handoff Recommendations

The implementation establishes clean architecture, robust typing, thorough AST import closure hashing, and clean scheduler integration. However, due to blocking issues in client SDK error translation (Finding 1), VAE RGBA channel rejection (Finding 2), external runtime mapping restrictions (Finding 3), and missing pre-mortem tests (Finding 4), the review verdict is **FAIL**.

Before phase-2 live qualification and deployment:
1. Fix the error unwrapping in `image_generation_client.py` so standard OpenAI status codes are preserved.
2. Support RGBA-to-RGB flattening in `qwen21_editor.py::generate_batch` before image encoding.
3. Relax the extension map validator to check only actively requested/sent parameters on external endpoints.
4. Implement and record the missing unit tests for `ATK-RES-01` and `ATK-SEC-02`.
