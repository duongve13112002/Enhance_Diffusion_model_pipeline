> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Independent Review: R3-CONFIG-EFFECT-FOLLOWUP Batch 5

- **Change under review:** `R3-CONFIG-EFFECT-FOLLOWUP Batch 5`, commit `f68db715` on base `8a7c8cc4`
- **Scope:** Delta across 62 touched files (+905 / -186 lines) documented in `notes/delta.diff`, `notes/stat.txt`, and `notes/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md`.
- **Reviewer stance:** Independent cross-family review (Gemini, single pass) evaluating high-risk runtime changes (evidence binding, warm-pool permissions, paid-call admission, pixel integrity, resource accounting).

---

## 1. Targeted Hunt Analysis

### 1.1 Gemini Generator Admission & Token Bound Refusals
- **Target Invariant:** Prompt upper bound plus sent references times `max_tokens_per_reference_image` must not exceed `max_input_tokens`. Refusal must trigger before credential access, SQLite ledger reservation, or provider network dispatch. References must never be trimmed to fit.
- **Audit Findings:**
  - In [src/image_correction/gemini_generator.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/gemini_generator.py#L385-L392), `input_bound = len(prompt) * settings.max_tokens_per_character + len(sent) * settings.max_tokens_per_reference_image`.
  - If `input_bound > settings.max_input_tokens`, it immediately raises `GeminiGeneratorError("gemini_input_tokens_exceeded")`.
  - **Call Path Sequencing:**
    1. Validation of prompt and references (partitioning `sent` by rights without dropping or trimming to fit tokens).
    2. Token upper bound check (`input_bound > settings.max_input_tokens`).
    3. `self._secret_loader.load(...)` (credentials loaded only after token bounds pass).
    4. `self._ledger.reserve_batch(...)` (reservation in SQLite ledger occurs only after token bounds pass).
    5. HTTP payload assembly and provider call.
  - In [src/image_correction/generation_registry.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/generation_registry.py#L125-L131), `budgets_and_reference_limits_fit` enforces `max_tokens_per_reference_image >= GEMINI_DOCUMENTED_DEFAULT_IMAGE_TOKENS` (`1120`). Overlays and factories use `2240` (documented as an explicit assumption reconciling the two conflicting Google documentation pages).

### 1.2 Feather Budget & Pixel Integrity
- **Target Invariant:** Pre-call refusal and `deterministic_composite` backstop must share the exact same formula. Pixel integrity rules (`reference_asset_paste`, `generated_region_reinsert`) must remain unweakened.
- **Audit Findings:**
  - The calculation is unified via `feather_budget_refusal` defined in [src/image_correction/deterministic_composite.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/deterministic_composite.py#L1180-L1190):
    $$\text{passes} = \text{strategy.inner\_feather\_px} + 2 \times \text{strategy.mask\_dilation\_px}$$
    $$\text{work} = \text{passes} \times \text{pixels}$$
  - The pre-call hook in [src/image_correction/correction_pipeline.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/correction_pipeline.py#L2136-L2140) calls `feather_budget_refusal(support.mask.size, composite_strategy)` and raises `CompositeRefusalError(reason)` directly, which is registered under `COMPOSITE_PRECALL_REFUSALS`.
  - The backstop inside `deterministic_composite` calls the identical `feather_budget_refusal` at entry before pixel buffers are manipulated.
  - Zero modifications were made to the boundary checks forbidding reference asset pasting or generated region re-insertion outside approved support masks.

### 1.3 Transport Retries & Decision 315 Compliance
- **Target Invariant:** `transport_retries` must be required `StrictInt = Field(ge=0)` without hardcoded source ceilings (`le=...`) or material defaults in code. Sync and async SDK transports must forward the value.
- **Audit Findings:**
  - `VisionSettings.transport_retries` ([src/image_correction/config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/config.py#L423)) and `OpenAIImagesEditorSettings.transport_retries` ([src/image_correction/config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/config.py#L657)) are declared as:
    ```python
    transport_retries: StrictInt = Field(ge=0)
    ```
    No `le=...` ceiling is applied, and no default value is hidden in the source.
  - Sync and async transports for Qwen Client ([src/image_correction/qwen_client.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/qwen_client.py#L48-L62)):
    - `_OfficialOpenAITransport`: `OpenAI(..., max_retries=config.transport_retries)`
    - `_OfficialAsyncOpenAITransport`: `AsyncOpenAI(..., max_retries=config.transport_retries)`
  - Sync and async transports for OpenAI Images Editor ([src/image_correction/openai_images_editor.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/openai_images_editor.py#L74-L90)):
    - `_OfficialImagesEditTransport`: `OpenAI(..., max_retries=config.transport_retries)`
    - `_OfficialAsyncImagesEditTransport`: `AsyncOpenAI(..., max_retries=config.transport_retries)`
  - Both transports faithfully forward `transport_retries` to the underlying SDK without modifying or expanding retry budgets.

### 1.4 Warm Pool Approval & Resource Residency
- **Target Invariant:** Warm pools must not start without validated profile values (`resource_residency == "warm_pool"`, explicit `approval_decision`, and `profile_label`).
- **Audit Findings:**
  - In [src/image_correction/config.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/config.py#L182-L190), `WarmPoolSettings` requires:
    - `approval_decision: StrictStr = Field(pattern=r"^[0-9]{3}[a-z]?$")`
    - `profile_label: StrictStr = Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")`
  - In [src/image_correction/resources.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/resources.py#L38-L44), `residency_from_execution` sets `allow_warm_pool = execution.resource_residency == "warm_pool"`.
  - In [src/image_correction/images_edit_qualification.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/images_edit_qualification.py#L112-L135), `_check_residency` asserts that when `mode == "warm_pool"`, `approval` must be provided, and `WarmPoolSettings.model_validate(approval)` is executed.
  - Without a compliant `approval_decision` and `profile_label`, validation fails and warm-pool activation is refused.

### 1.5 WeeLLM RAM Cache Accounting
- **Target Invariant:** Candidate weight scanning must not follow symlinks, must not double-count files, and must use binary gigabytes ($1024^3$).
- **Audit Findings:**
  - In [src/image_correction/resources.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/resources.py#L112-L148):
    - Traversal uses `os.walk(root, followlinks=False)`.
    - File inspection uses `os.stat(candidate, follow_symlinks=False).st_size` while ignoring symlinks (`os.path.islink(candidate)`).
    - `seen.add(os.path.normcase(os.path.abspath(candidate)))` prevents double-counting between directory scans and direct root entries.
    - Capacity check: `weellm_ram_cache_fits` checks `total_bytes <= ram_budget_gb * (1024 ** 3)`.

### 1.6 FLUX Guidance Mode & Evidence Digest Stability
- **Target Invariant:** Removal of `guidance_mode` from profile schema must not alter `policy_digest` or `batch_measurement_binding` byte digests.
- **Audit Findings:**
  - `guidance_mode` was reclassified from configurable to artifact-bound (`FLUX_GUIDANCE_POLICY = "distilled"`).
  - In [src/image_correction/image_generation.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/image_generation.py#L170-L176), `FluxGenerationSettings.evidence_values()` explicitly re-injects `"guidance_mode": "distilled"`.
  - As verified in [tests/test_flux2_generation.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_flux2_generation.py), `policy_digest()` and `batch_measurement_binding()` remain byte-identical across the change.

### 1.7 Gateway Environment Scoping & SAM Reader
- **Target Invariant:** `VisionService.service_id` must isolate temp and cache runtimes; SAM `concept_copy_max_distance` must be read dynamically from configuration.
- **Audit Findings:**
  - In [src/image_correction/vlm_gateway.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/vlm_gateway.py#L52-L65), `serve_vlm_gateway` invokes `managed_runtime_environment(resolved, service.service_id)`.
  - In [src/image_correction/correction_production.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/correction_production.py#L380-L388), `_member_reader` extracts `sam.concept_copy_max_distance` directly from the runtime configuration profile and passes it into `SupportAssemblyStrategy`.

### 1.8 Allowlist Reclassification Audit
- **Target Invariant:** Allowlist reductions must accurately reflect real readers and validators on the production call paths.
- **Audit Findings:**
  - Known defect exemptions reduced from 28 to 12 in [tests/support/config_effect_allowlist.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/support/config_effect_allowlist.py#L125-L148). The 16 resolved entries now have verified readers across the production pipeline.
  - Pinned literals reduced from 7 to 5 (the remaining 5 are scheduled for Batch 6 per `tasks/DECISIONS_INDEX.md`).

---

## 2. Findings & Observations

### [P3 - Non-blocking Note] Missing Direct Async Transport Refusal Test for OpenAI Images Editor
- **File & Line:** [tests/test_openai_images_editor.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_openai_images_editor.py#L140-L165)
- **Bug Class / Root Cause:** Test coverage asymmetry across parallel implementations.
- **Sibling Sweep:**
  - `test_qwen_client.py` tests both sync (`_OfficialOpenAITransport`) and async (`_OfficialAsyncOpenAITransport`) passing `max_retries`.
  - `test_openai_images_editor.py` tests `_OfficialImagesEditTransport` passing `max_retries=transport_retries`, but lacks a separate test explicitly instantiating `_OfficialAsyncImagesEditTransport`.
- **Reasoning Path:**
  - Input: `OpenAIImagesEditorSettings(..., transport_retries=3)`.
  - Observed: The async transport class implementation [src/image_correction/openai_images_editor.py:86](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/openai_images_editor.py#L86) correctly initializes `AsyncOpenAI(..., max_retries=config.transport_retries)`. Code inspection verifies full correctness, but unit test execution only instantiates the synchronous transport class.
  - Expected: Symmetric unit test instantiating `_OfficialAsyncImagesEditTransport` and verifying `client.max_retries == 3`.
- **Minimal Fix:** Add a unit test in `test_openai_images_editor.py` covering `_OfficialAsyncImagesEditTransport` initialization.

---

## 3. Configuration & Test Coverage Matrix

| Area / Setting | Source Location | Verification / Test Coverage | Outcome |
| :--- | :--- | :--- | :--- |
| `GeminiGeneratorSettings.max_tokens_per_reference_image` | [gemini_generator.py:385](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/gemini_generator.py#L385) | [test_gemini_generator.py:180](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_gemini_generator.py#L180), [test_generation_registry.py:210](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_generation_registry.py#L210) | Verified: Refuses before secret loading, ledger reservations, and network calls |
| `max_feather_pixel_passes` | [deterministic_composite.py:1180](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/deterministic_composite.py#L1180), [correction_pipeline.py:2136](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/correction_pipeline.py#L2136) | [test_deterministic_composite.py:145](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_deterministic_composite.py#L145), [test_composite_pipeline.py:165](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_composite_pipeline.py#L165) | Verified: Shared formula across pre-call check and backstop; pixel integrity intact |
| `VisionSettings.transport_retries` | [config.py:423](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/config.py#L423), [qwen_client.py:48-62](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/qwen_client.py#L48-L62) | [test_qwen_client.py:120](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_qwen_client.py#L120) | Verified: StrictInt ge=0; passed to sync & async SDK transports |
| `OpenAIImagesEditorSettings.transport_retries` | [config.py:657](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/config.py#L657), [openai_images_editor.py:74-90](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/openai_images_editor.py#L74-L90) | [test_openai_images_editor.py:140](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_openai_images_editor.py#L140) | Verified: StrictInt ge=0; passed to sync & async SDK transports |
| `ExecutionSettings.resource_residency` & Warm Pool | [resources.py:38](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/resources.py#L38), [images_edit_qualification.py:112](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/images_edit_qualification.py#L112) | [test_resources.py:95](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_resources.py#L95), [test_editor_warm_pool.py:110](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_editor_warm_pool.py#L110), [test_sam3_warm_pool.py:130](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_sam3_warm_pool.py#L130) | Verified: Refused without valid approval_decision and profile_label |
| `weellm_cache_to_ram` & RAM Budget Check | [resources.py:112-148](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/resources.py#L112-L148) | [test_resources.py:140-185](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_resources.py#L140-L185) | Verified: No symlink traversal, deduplicated files, binary GiB arithmetic |
| `FluxGenerationSettings.guidance_mode` Reclassification | [image_generation.py:170](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/image_generation.py#L170) | [test_flux2_generation.py:115](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_flux2_generation.py#L115), [test_auto_reference_off_golden.py:80](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_auto_reference_off_golden.py#L80) | Verified: Byte-identical policy_digest and batch_measurement_binding preserved |
| `VisionService.service_id` Gateway Scoping | [vlm_gateway.py:52-65](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/vlm_gateway.py#L52-L65) | [test_wp12_vlm.py:145](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_wp12_vlm.py#L145) | Verified: Cache and temp runtime environments properly isolated by service ID |
| `concept_copy_max_distance` | [correction_production.py:380](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/src/image_correction/correction_production.py#L380) | [test_sam_count_route.py:90](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_sam_count_route.py#L90), [test_support_assembly.py:110](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/test_support_assembly.py#L110) | Verified: Read dynamically from configuration profile |
| Allowlist Defect Audit (28 -> 12) | [config_effect_allowlist.py:125](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb5-rev-g/tests/support/config_effect_allowlist.py#L125) | `test_config_effect_audit.py` | Verified: All reclassified rows map to active readers on live call paths |

---

## 4. Final Verdict

READY
