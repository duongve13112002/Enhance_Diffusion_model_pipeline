> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Cross-Family Review: R3-CONFIG-EFFECT-FOLLOWUP Batch 4

- **Reviewer:** Gemini (Independent Cross-Family Reviewer, single pass)
- **Base Commit:** `388e2acf`
- **Head Commit:** `777dd4ab`
- **Scope:** Batch 4 delta (`notes/delta.diff`, `notes/stat.txt`, `notes/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md`, `src/`, `tests/`, `configs/`, `contracts/`, `docs/`, `tasks/`)
- **Mode:** Static code, contract, and configuration reasoning (no code execution)

---

## 1. Executive Summary

This review audited the changes in `R3-CONFIG-EFFECT-FOLLOWUP Batch 4` across 78 modified files (+603 / -364 lines). The changeset converts former single-value `Literal` pins into active validation gates (pixel integrity flags, OpenAI Images model license acknowledgement, approved Claude models, and host-scope allocation), wires `ClaudeEscalationController.model_id` to its dedicated setting, establishes schema-pinned wire markers backed by fail-closed client-side guards (`VisionSettings.protocol`/`provider`, `OpenAIImages.backend_extension_policy`, `SegmentationSettings.backend`), and removes 5 safety-bound configuration keys across 4 services and 36 profiles, substituting safety-bound source invariants (`LISTENER_SERVER_WORKERS = 1`, `OFFLINE_ARTIFACT_LOADING`, `retry_ambiguous_outcomes=False`, fail-closed restart recovery).

Static verification confirms that:
1. No input form (string `"true"`, integer `1`, YAML variants, `model_copy`, `model_construct`, nested or request-level overrides) can bypass the pixel-integrity validation gates.
2. The converted validation gates strictly refuse all unapproved values, including whitespace variants, case discrepancies, Unicode look-alikes, and `None`.
3. Schema-pinned markers (`VisionSettings.protocol`/`provider`, `OpenAIImages.backend_extension_policy`, `SegmentationSettings.backend`) represent protocol/architecture bounds rather than hidden deployment choices (obeying Decision 315 and CLAUDE.md section 10).
4. All client-side guards reside directly on active runtime factory and call paths.
5. All 5 removed safety keys are refused with `ValidationError: Extra inputs are not permitted` across all touched models, with no dangling readers or paths permitting multi-worker execution, online artifact loading, re-sending ambiguous paid calls, or auto-resuming incomplete jobs.
6. Dev listener digests remain byte-identical across all reference listeners; re-pinned profile hashes in tests are fully accounted for by dead key removals from profile YAMLs.
7. All test cases contain active assertions and failure gates.

No blocking defects (P0–P3) were found.

---

## 2. Hunt Target Audits

### 2.1 Pixel-Integrity Gate & Input Bypass Hunt
- **Target:** `PolicySettings` ([`src/image_correction/config.py#L5434-L5451`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L5434-L5451)) and `CorrectionPolicy` ([`src/image_correction/contracts.py#L113-L130`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/contracts.py#L113-L130)).
- **Audit:**
  - **Type constraints:** `reference_asset_paste: StrictBool = False` and `generated_region_reinsert: StrictBool = False`. In Pydantic v2, `StrictBool` strictly forbids coercions: strings (`"true"`, `"True"`, `"yes"`, `"1"`), integers (`1`, `0`), floats, and `None` immediately raise `ValidationError`.
  - **Validation gate:** Model validator `refuse_pixel_integrity_bypass(self)` runs in `mode="after"` and evaluates `if self.reference_asset_paste or self.generated_region_reinsert: raise ValueError(...)`. An explicit `True` raises `ValueError("reference pasting and generated-region reinsertion are never allowed")`.
  - **YAML inputs:** Standard YAML booleans (`true`, `yes`, `on`) parse to Python `True` and are blocked by `refuse_pixel_integrity_bypass`. Quoted strings (`"true"`) and numerical values (`1`) are blocked by `StrictBool`.
  - **Request-level & nested overrides:** `_CorrectionRequestBase.policy` ([`contracts.py#L225`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/contracts.py#L225)) parses incoming untrusted payloads directly through `CorrectionPolicy`. Any request setting either field `True` fails validation at request ingress. Furthermore, [`correction_runtime.py#L1982-L1993`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/correction_runtime.py#L1982-L1993) (`permission_pairs`) omits these flags from permissible user-expandable options.
  - **Model instantiation:** Both models declare `frozen=True`. No runtime code invokes `model_construct` or `model_copy(update={...})` on policy objects.
  - **Verdict:** Clean. No bypass possible.

### 2.2 Gate Equivalence vs. Old Literal Pins (Whitespace, Case, Look-Alikes, None)
- **`OpenAIImagesEditorSettings.model_license_acknowledgement`** ([`config.py#L3266-L3268`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L3266-L3268), [`L3532-L3536`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L3532-L3536)):
  - Declared as `Annotated[StrictStr, StringConstraints(strip_whitespace=False)] | None`. While `FrozenConfigModel` sets `str_strip_whitespace=True`, the explicit field constraint preserves leading/trailing whitespace.
  - Evaluated against `required_license = OPENAI_IMAGES_RESTRICTED_LICENSES.get(self.model_variant)`:
    - For `flux2-klein-9b`, `required_license == "flux-non-commercial-license"`. Input `" flux-non-commercial-license"`, `"FLUX-..."`, or Unicode look-alikes evaluate unequal and raise `ValueError`. Input `None` evaluates unequal and raises `ValueError`.
    - For unrestricted variants (e.g., `flux2-klein-4b`), `required_license is None`. Any non-`None` string evaluates unequal and raises `ValueError`.
  - Verified by [`test_the_openai_images_binding_gates_the_model_license`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_config_effect_gates.py#L249-L274).
- **`ClaudeSettings.approved_model_ids`** ([`claude_settings.py#L387`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/claude_settings.py#L387), [`L415-L422`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/claude_settings.py#L415-L422), [`L479-L484`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/claude_settings.py#L479-L484)):
  - Validated by `CLAUDE_MODEL_ID = re.compile(r"^claude-[a-z0-9.-]{3,64}$")` and set deduplication. Coherent profile enforces `self.model_id in self.approved_model_ids` and `escalation.model_id in self.approved_model_ids`.
- **`ClaudeEscalationBudget.max_calls_per_key_per_day`** ([`claude_settings.py#L309`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/claude_settings.py#L309), [`L316-L323`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/claude_settings.py#L316-L323)):
  - Validated as `StrictInt = Field(ge=1)` and gated via `job_fits_day` requiring `max_calls_per_day <= max_calls_per_key_per_day`.
- **`GenerationPipelineSettings.host_class` & `GeneratorSettings.host_scope`** ([`generation_registry.py#L504-L514`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/generation_registry.py#L504-L514)):
  - Validated in `registry_is_consistent`: an enabled slot with `host_scope == "vast"` raises `ValueError` if `host_class != "vast"`.
- **Verdict:** Clean. Gates enforce exact equality and prevent malformed, casing, look-alike, or whitespace bypasses.

### 2.3 Schema Pins vs. Deployment Choices (Decision 315)
- **`VisionSettings.protocol` & `VisionSettings.provider`** ([`config.py#L1059-L1060`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L1059-L1060)):
  - Protocol marker `openai_chat_completions` and provider family `openai_compatible` define the wire protocol and API dialect implemented by `QwenClient`. Model selection, provider routing, base URLs, and runtime variants remain fully configurable via `vision.runtime`, `vision.base_url`, and the VLM provider registry.
- **`OpenAIImagesEditorSettings.backend_extension_policy`** ([`config.py#L3321`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L3321)):
  - Protocol-bound marker reflecting that the client implementation transmits no vendor-proprietary fields outside declared `extension_fields`.
- **`SegmentationSettings.backend`** ([`config.py#L1555`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L1555)):
  - Anchored to the non-negotiable architectural invariant in CLAUDE.md section 10: "SAM 3 runs through Hugging Face Transformers `Sam3Model` and `Sam3Processor`, not the original repository API disguised as a Transformers backend."
- **Verdict:** Clean. All three comply with PM condition Q1 and Decision 315.

### 2.4 Client-Side Guards on Active Runtime Paths
- **`qwen_client_config_from_settings`** ([`src/image_correction/qwen_client.py#L1899-L1903`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/qwen_client.py#L1899-L1903)):
  - Checks `(vision.provider, vision.protocol) == VISION_WIRE`. Located in the primary factory invoked whenever a VLM client is instantiated for prompt enhancement, verification, or audit stages. Tested in `test_the_vision_transport_refuses_another_wire`.
- **`openai_images_config_from_settings`** ([`src/image_correction/external_openai_services.py#L292-L297`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/external_openai_services.py#L292-L297)):
  - Checks `settings.backend_extension_policy == OPENAI_IMAGES_EXTENSION_POLICY`. Located in the config adapter for external Images Edit service clients. Tested in `test_openai_images_refuses_another_backend_extension_policy`.
- **`sam3_adapter_config_from_settings`** ([`src/image_correction/sam3_adapter.py#L592-L594`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/sam3_adapter.py#L592-L594)):
  - Checks `settings.backend == SAM3_BACKEND`. Located in the device adapter factory for local SAM 3 workers. Tested in `test_the_sam3_adapter_refuses_another_backend`.
- **Verdict:** Clean. All guards reside on the real call path.

### 2.5 Removed Safety Keys & Replacement Invariants
- **`server_workers`**:
  - Removed from `ManagedServiceApiSettings`, `VisionServiceSettings`, `DinoApiSettings`, and `CorrectionServiceSettings`.
  - Replaced by `LISTENER_SERVER_WORKERS = 1` in [`owned_service_events.py#L37`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/owned_service_events.py#L37).
  - Wired into `serve_correction_jobs` ([`correction_production.py#L1324`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/correction_production.py#L1324)), `serve` ([`dino_server.py#L414`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/dino_server.py#L414)), `_run_composition` ([`managed_service_server.py#L474`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/managed_service_server.py#L474)), and `serve_vlm_gateway` ([`vlm_gateway.py#L609`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/vlm_gateway.py#L609)).
  - Local/committed profiles carrying `server_workers` are refused by name with `Extra inputs` ([`test_config_effect_gates.py#L2745-L2773`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_config_effect_gates.py#L2745-L2773)).
- **`local_files_only` & `offline_only_startup`**:
  - Removed from `SegmentationSettings` and `LocalEditorSettings`.
  - Replaced by source invariant `OFFLINE_ARTIFACT_LOADING` in [`config.py#L1498`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L1498) and hardcoded `local_files_only=True` in [`sam3_adapter.py#L155`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/sam3_adapter.py#L155).
  - CLI bootstrap reads `OFFLINE_ARTIFACT_LOADING["offline_only_startup"]` ([`cli.py#L1482`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/cli.py#L1482)).
- **`retry_ambiguous_outcomes`**:
  - Removed from `CorrectionCloudBudgetSettings`.
  - Hardcoded to `retry_ambiguous_outcomes=False` in [`candidate_coordinator.py#L3063`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/candidate_coordinator.py#L3063). Ambiguous paid calls cannot be re-sent.
- **`recovery_policy`**:
  - Removed from `CorrectionStoreSettings`.
  - Redundant check removed from `correction_runtime.py`. Interrupted jobs settle fail-closed via `CorrectionJobStore.recover_interrupted` ([`correction_jobs.py#L3101-L3106`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/correction_jobs.py#L3101-L3106)).
- **Verdict:** Clean. No path re-enables multiple workers, online loading, paid duplicate attempts, or auto-resume.

### 2.6 Digest Invariance & Evidence Stability
- **`generation_listener_digest`** ([`managed_service_server.py#L653-L668`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/managed_service_server.py#L653-L668)):
  - Explicitly re-emits `OFFLINE_ARTIFACT_LOADING` (`"local_files_only": True`, `"offline_only_startup": True`) and `{"server_workers": LISTENER_SERVER_WORKERS}`.
  - Generates byte-identical digests across reference listeners, verified by golden test `test_removed_config_keys_leave_listener_digest_bytes_unchanged`.
- **`runtime_config_sha256`** ([`tests/unit/test_auto_reference_off_golden.py#L125-L256`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_auto_reference_off_golden.py#L125-L256)):
  - 9 hashes were re-pinned. Recomputation is required and expected because dead keys were stripped from the committed `.yaml` profile files. The changes are fully documented in the test header and the task document.
- **Verdict:** Clean. Digest byte preservation and intentional changes are verified.

### 2.7 Test Quality & Assertion Verification
- All 18 modified test files were audited.
- Assertions in newly added tests ([`test_config_effect_gates.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_config_effect_gates.py), [`test_claude_escalation.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_claude_escalation.py), [`test_contracts.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_contracts.py), [`test_external_openai_services.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_external_openai_services.py), [`test_generation_registry.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_generation_registry.py)) actively match expected values or assert specific `ValidationError` / `ValueError` exception strings using `pytest.raises(..., match=...)`.
- No empty tests, no tautologies (`assert True`), and no missing assertions were found.
- **Verdict:** Clean.

---

## 3. Non-Blocking Notes

1. **Deferred Knowledge Service Scope (Batch 6 Boundary)**:
   [`KnowledgeApiSettings.server_workers`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py#L5100), `ManagedEmbeddingApiSettings.server_workers`, and `RetrievalSettings.backend_extension_policy` remain declared in `src/image_correction/config.py`. As recorded in `notes/R3_CONFIG_EFFECT_FOLLOWUP_TASK.md`, these touch the retrieval/knowledge block and are intentionally deferred to Batch 6 (post-`r3-kb-import` merge).
2. **Controller Model ID Test Double Pattern**:
   In [`test_claude_escalation.py#L1120-L1134`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_claude_escalation.py#L1120-L1134), `test_the_controller_names_the_escalation_model_id` modifies `transport.settings = diverged` post-construction. This is explicitly commented as `# Test-only`, allowing the test to verify that `controller.model_id` consumes `self._settings.model_id` without failing the client-level `model_id == escalation.model_id` check.

---

## 4. Coverage Table

| Component / File | Keys / Invariants Audited | Verification Method | Status |
| :--- | :--- | :--- | :--- |
| [`src/image_correction/config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/config.py) | `PolicySettings` pixel gates, `OpenAIImages` license, removed safety keys | AST & schema validation logic inspection | Verified Clean |
| [`src/image_correction/contracts.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/contracts.py) | `CorrectionPolicy` pixel gates (`StrictBool`, `mode="after"`) | Type constraint & validator audit | Verified Clean |
| [`src/image_correction/candidate_coordinator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/candidate_coordinator.py) | `retry_ambiguous_outcomes=False` hardcoding | Source analysis & execution context trace | Verified Clean |
| [`src/image_correction/claude_escalation.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/claude_escalation.py) | `ClaudeEscalationController.model_id` reads `self._settings.model_id` | Property source & reference audit | Verified Clean |
| [`src/image_correction/cli.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/cli.py) | `OFFLINE_ARTIFACT_LOADING` reference in `_sam3_bootstrap` | Bootstrap dictionary structure review | Verified Clean |
| [`src/image_correction/correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/correction_production.py) | `workers=LISTENER_SERVER_WORKERS` | Service runner argument check | Verified Clean |
| [`src/image_correction/correction_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/correction_runtime.py) | Removal of `recovery_policy` check; store limits | Store construction audit | Verified Clean |
| [`src/image_correction/dino_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/dino_server.py) | `workers=LISTENER_SERVER_WORKERS` | Server runner argument check | Verified Clean |
| [`src/image_correction/external_openai_services.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/external_openai_services.py) | `backend_extension_policy` client guard | Configuration factory check & exception raising | Verified Clean |
| [`src/image_correction/managed_service_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/managed_service_server.py) | `generation_listener_digest` re-emits offline/worker keys | Dictionary update & digest payload inspection | Verified Clean |
| [`src/image_correction/owned_service_events.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/owned_service_events.py) | `LISTENER_SERVER_WORKERS = 1` | Module constant definition | Verified Clean |
| [`src/image_correction/qwen_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/qwen_client.py) | `VISION_WIRE` protocol/provider guard | Client config factory inspection | Verified Clean |
| [`src/image_correction/sam3_adapter.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/sam3_adapter.py) | `SAM3_BACKEND` guard & `local_files_only=True` in loader | Adapter factory & model loader inspection | Verified Clean |
| [`src/image_correction/sam3_artifacts.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/sam3_artifacts.py) | Removed offline check in `verify_sam3_snapshot` | Snapshot verification review | Verified Clean |
| [`src/image_correction/sam3_parity.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/sam3_parity.py) | Removed offline check in `run_sam3_parity` | Parity tool check review | Verified Clean |
| [`src/image_correction/vlm_gateway.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/src/image_correction/vlm_gateway.py) | `workers=LISTENER_SERVER_WORKERS` | Gateway runner argument check | Verified Clean |
| [`tests/support/config_effect_allowlist.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/support/config_effect_allowlist.py) | Ratchet update (Exemptions 45 -> 28, Pins 14 -> 7) | Schema-pinned, validation-gate, and defect diff audit | Verified Clean |
| [`tests/unit/test_config_effect_gates.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_config_effect_gates.py) | Refusal tests for license, pixel bypass, removed keys, wire guards | Assertion & match string review | Verified Clean |
| [`tests/unit/test_auto_reference_off_golden.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/cfgb4-rev-g/tests/unit/test_auto_reference_off_golden.py) | 9 recomputed golden SHA256 hashes | Profile hash check & rationale verification | Verified Clean |
| 36 Committed YAML Profiles | Removal of 5 dead safety keys | YAML structural diff check | Verified Clean |

---

READY
