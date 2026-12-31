> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-WIRE Attempt 2: Delta Re-Review (Decision 112 Step 4)

- **Review Target:** R3-GEN-WIRE Attempt 2 delta (`notes/a2.diff` against commit `731ce07`)
- **Reviewer:** Independent Second Reviewer (Gemini 3.8 Flash, Delta Review)
- **Scope Inspected:**
  - [`notes/a2-brief.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2-brief.md)
  - [`notes/R3_GEN_WIRE_A1_REVIEW_GEMINI.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/R3_GEN_WIRE_A1_REVIEW_GEMINI.md)
  - [`notes/R3_GEN_WIRE_A1_REVIEW_CLAUDE.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/R3_GEN_WIRE_A1_REVIEW_CLAUDE.md)
  - [`notes/R3_GEN_WIRE_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/R3_GEN_WIRE_TASK.md) (Attempt 2 section)
  - [`notes/a2.diff`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff)
  - [`src/reference_generation.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py)
  - [`src/editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_service.py)
  - [`src/images_edit_qualification.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py)
  - [`src/editor_process.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_process.py)
  - [`src/editor_worker.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_worker.py)
  - [`src/flux2_image_backend.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/flux2_image_backend.py)
  - [`src/qwen21_editor.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/qwen21_editor.py)
  - [`src/qwen21_qualification.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/qwen21_qualification.py)
  - [`tests/test_reference_generation.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py)
- **Overall Verdict:** **PASS**

---

## 1. Audit of Attempt 1 Findings

### `FIND-WIRE-01`: Qwen listener startup guard (`editor_service.py`)
- **Status:** **Fixed** (and clarified; original Attempt 1 finding was a **false finding**).
- **Claim Verification against Diff Context:**
  - The implementer's claim that `FIND-WIRE-01` was not reproducible as an active defect on `731ce07` is **correct**.
  - In Attempt 1, `src/editor_service.py` defined:
    ```python
    _WEELLM_SERVICE_BACKENDS = frozenset({FLUX2_BACKEND_ID, QWEN21_BACKEND_ID})
    ```
    and at line 1511 (see [`notes/a2.diff:372-373`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L372-L373)):
    ```python
    flux_backend = service.capabilities.backend_id in _WEELLM_SERVICE_BACKENDS
    ```
    Because `_WEELLM_SERVICE_BACKENDS` already included `QWEN21_BACKEND_ID`, `flux_backend` evaluated to `True` for Qwen-Image-2.1 services. Consequently, line 1551 (`if not flux_backend ...`) did not raise for Qwen-Image-2.1.
  - The Gemini Attempt 1 review was misled by the identifier name `flux_backend` and concluded without dynamic reproduction that Qwen was excluded. That original finding was factually mistaken.
- **Attempt 2 Hardening & Evidence:**
  - In Attempt 2, the implementer eliminated the misleading variable name and parallel sets by deriving backends from the single source of truth [`WEELLM_EDITOR_BACKENDS`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_service.py#L312-L313):
    - [`src/editor_service.py:312-313`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_service.py#L312-L313): `_WEELLM_SETTINGS_BACKENDS = WEELLM_EDITOR_BACKENDS` and `_WEELLM_SERVICE_BACKENDS = frozenset(_SETTINGS_BACKENDS[name] for name in WEELLM_EDITOR_BACKENDS)`.
    - [`src/editor_service.py:1524, 1564, 1672`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_service.py#L1524): Variable renamed to `weellm_backend`.
  - Added unit test [`test_weellm_listener_backend_sets_are_one_shared_definition`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1258-L1270).
  - Added end-to-end ASGI test [`test_qwen_listener_starts_and_serves_canvas_none`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1295-L1317) exercising real `create_editor_app` on Qwen, serving `canvas=none` and verifying service-info.

### `FIND-WIRE-02`: FLUX reference limit configurable (decision 229, R-235)
- **Status:** **Fixed**.
- **Evidence:**
  - Constant `FLUX2_MAX_CONDITION_IMAGES = 4` was removed from [`src/reference_generation.py:777`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L777), `config.py`, and `flux2_editor.py`.
  - Wire/schema bound is now [`REFERENCE_WIRE_MAX_IMAGES = QWEN21_MAX_CONDITION_IMAGES = 10`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L94).
  - [`ReferenceGenerationListenerSettings.max_reference_images`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L176) now validates `Field(ge=1, le=REFERENCE_WIRE_MAX_IMAGES)`.
  - Removed source ceiling check in [`LocalEditorSettings.validate_reference_generation_listener`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L191-L197).
  - FLUX backend stores configured limits in [`Flux2ImageBackend.reference_generation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/flux2_image_backend.py#L93-L95) and enforces them dynamically via [`limits.require(request.references)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/flux2_image_backend.py#L151).
  - Committed profiles in [`configs/dev.yaml:8`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L8) retain 4 (as documented by BFL Klein guide N018/N072), but values above 4 (up to 10) are admitted by configuration.
  - Tested via [`test_flux_limit_is_configured_not_a_source_constant`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1656-L1676) (6 references run in one call when configured; limit 4 rejects 6) and [`test_flux_listener_override_and_refusals`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1966-L1983).

### `FIND-WIRE-03`: Inconsistent dictionary pop default in digests
- **Status:** **Fixed**.
- **Evidence:**
  - `Flux2BackendConfig` and `Qwen21BackendConfig` dataclasses no longer carry `reference_generation_max_images` (reverted to base), eliminating both backend config pop sites ([`notes/a2.diff:480, 683, 548, 738`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L480)).
  - In [`src/qwen21_qualification.py:2585`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/qwen21_qualification.py#L2585), `process_payload.pop("reference_generation")` is called strictly without default on `process_payload`, preventing renamed fields from silently re-entering the digest.
  - Verified via [`test_edit_base_digests_ignore_the_reference_generation_limits`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1742-L1756).

### `Claude F1`: Closed service-info allowlist rejecting `reference_generation` & `global_edit`
- **Status:** **Fixed**.
- **Evidence:**
  - Added `"reference_generation"` and sibling `"global_edit"` to [`_INFO_OPTIONAL_KEYS`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L1254-L1262) in [`src/images_edit_qualification.py:1287-1288`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L1287-L1288).
  - Added typed projections [`_project_reference_generation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L1913-L1936) and [`_project_global_edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L1939-L1950).
  - Integrated into [`project_service_info`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L2064-L2070).
  - Verified via [`test_service_info_projection_types_both_listeners_keys`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1344-L1376) and [`test_service_info_projection_refuses_malformed_reference_generation_and_global_edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1378-L1424).

### `Claude F2`: Incomplete evidence scopes & requalification cascade
- **Status:** **Fixed**.
- **Evidence:**
  - [`src/flux2_editor.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/flux2_editor.py) and `flux2_smoke.py` were reverted to base (`git diff 7686879` empty), preserving FLUX native-mask base report digests ([`notes/a2.diff:465-495, 540-552`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L465-L495)).
  - Limits moved to backend instances via `Flux2ImageBackend(reference_generation=...)` ([`src/editor_process.py:450-453`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_process.py#L450-L453)) and `Qwen21ReferenceEditBackend(reference_generation=...)` ([`src/editor_process.py:456-459`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_process.py#L456-L459)).
  - Exhaustive before/after digest table and complete requalification list documented in [`notes/R3_GEN_WIRE_TASK.md:166-188`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/R3_GEN_WIRE_TASK.md#L166-L188).

### `Claude F3`: Untested qualification gate (mutant M2 survival)
- **Status:** **Fixed**.
- **Evidence:**
  - Added [`test_qualified_listener_refuses_a_field_its_evidence_does_not_cover`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1426-L1481) parametrized across `["seed", "size", "prompt"]`.
  - Verifies that omitting any field raises 400 `runtime_field_unsupported` with `param == omitted` before any backend work, while positive control with all fields returns 200.

### `Claude F4`: Total reference-pixel budget (pre-mortem WIRE-CON-02)
- **Status:** **Fixed**.
- **Evidence:**
  - Added required `max_total_pixels` to listener settings ([`src/config.py:1840`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L177)) and client settings ([`src/reference_generation.py:532`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L532)).
  - Enforced across all four layers:
    1. Builder: [`src/reference_generation.py:321-326`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L321-L326)
    2. Backend limits: [`src/reference_generation.py:184-186`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L184-L186) (`ReferenceGenerationLimits.require`)
    3. Service admission: [`src/editor_service.py:542-544`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_service.py#L542-L544)
    4. Client preparation: [`src/reference_generation.py:621-622`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L621-L622)
  - Tested via [`test_builder_enforces_the_total_pixel_budget_and_counts_every_reference`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1694-L1700), [`test_total_pixel_budget_is_enforced_by_both_backends_before_any_work`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1678-L1692), [`test_service_refuses_mismatched_bytes_disabled_and_over_limit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1506-L1510), and [`test_client_total_pixel_budget_is_configured_and_enforced_before_upload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1721-L1740).

### `Claude F5`: Unclassified literal `32_768` and duplicate constants
- **Status:** **Fixed**.
- **Evidence:**
  - Defined protocol constant [`REFERENCE_MAX_SIDE = 32_768`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L97) and used in [`ReferenceBinding`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L144-L145).
  - Used named constants [`IMAGES_EDIT_PATH`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L911) and [`CANVAS_NONE`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/editor_service.py#L1840).
  - Classified in task file configuration audit ([`notes/R3_GEN_WIRE_TASK.md:209-211`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/R3_GEN_WIRE_TASK.md#L209-L211)).
  - Tested via [`test_reference_literals_are_classified_named_constants`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1722-L1740).

---

## 2. Regression & Invariant Analysis on Changed Lines

### Check 1: FLUX reference limit configuration & evidence binding
- **Configuration:** [`ReferenceGenerationListenerSettings.max_reference_images`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/a2.diff#L176) is validated strictly as `1 <= n <= 10` for all backends. Committed profiles configure 4 for FLUX.2 Klein, matching BFL's documented guidance (N018, N072). Operator overrides up to 10 are accepted.
- **Evidence Binding:**
  - Advertisement in `/v1/service-info` reports configured limits: [`"max_reference_images": settings.max_reference_images`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L913).
  - Projection [`_project_reference_generation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L1930) types and bounds the field.
  - Client result dictionary binds configured limits: [`"configured_max_reference_images": self._block.max_reference_images`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L772) and [`"configured_max_total_pixels": self._block.max_total_pixels`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L773).
  - Runs with non-standard limits are recorded with their configured numbers and cannot masquerade as qualified at default values.

### Check 2: Consistent enforcement of `max_total_pixels` without off-by-one
- Evaluated across all enforcement points:
  - [`ReferenceGenerationLimits.require`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L185): `if sum(item.width * item.height for item in bindings) > self.max_total_pixels: raise GenerationError("reference_pixel_budget_exceeded")`
  - [`build_reference_generation_request`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L324): `if sum(item.descriptor.size.width * item.descriptor.size.height for item in payloads) > max_total_pixels: raise ImagesEditInputError("reference_pixel_budget_exceeded")`
  - [`ReferenceGenerationClient._prepare`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L621): `if sum(item.width * item.height for item in bindings) > self._block.max_total_pixels: raise GenerationError("reference_pixel_budget_exceeded")`
- **Boundary Verification:** Strict inequality `> budget` is used everywhere. Exactly budget is admitted; `budget + 1` is refused. Tested explicitly with two 16x16 images (512 px) against total 512 (passes) and total 511 (refused fail-closed). No off-by-one exists.

### Check 3: Rejection of malformed blocks in service-info projections
- [`_project_reference_generation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L1913-L1936) enforces:
  - Exact key set match via `_info_exact` with `_INFO_REFERENCE_GENERATION_SPEC` plus extra keys `{"declared_extension", "generation_mode"}`. Missing or surplus keys raise `ServiceInfoRefusedError`.
  - Type checking on `enabled` (`_INFO_BOOL`), `path` (exact `IMAGES_EDIT_PATH`), `capability` (exact `REFERENCE_GENERATION_CAPABILITY`), `max_reference_images` (`_INFO_INT`), `max_total_pixels` (`_INFO_INT`).
  - Strict range checks: `1 <= max_reference_images <= 10` and `1 <= max_total_pixels <= REFERENCE_TOTAL_PIXELS_LIMIT`.
  - Exact dictionary match on `declared_extension == {"canvas": "none"}`.
  - Allowed set on `generation_mode` (`None` or in `{"disabled", "qualification", "qualified"}`).
- [`_project_global_edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/images_edit_qualification.py#L1939-L1950) enforces:
  - Accepts `None` for listeners without global edit policy.
  - Validates through `EditorCapabilities.model_validate(value)`. Any non-dict, schema mismatch, or extra field raises `ValueError`/`ValidationError`, caught and converted to `_refuse("global_edit")`.
- Tested against 17 malformed `reference_generation` blocks and 4 malformed `global_edit` inputs in [`test_service_info_projection_refuses_malformed_reference_generation_and_global_edit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1378-L1424).

### Check 4: Removal of Qwen ceiling guards opens no gap
- Inline checks in `qwen21_editor.validate_reference_generation` and `LocalEditorSettings.validate_reference_generation_listener` that duplicated `count > 10` were removed.
- **Closure Analysis:**
  - Schema constant [`REFERENCE_WIRE_MAX_IMAGES = QWEN21_MAX_CONDITION_IMAGES = 10`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/reference_generation.py#L94).
  - Enforced by `ReferenceGenerationListenerSettings`: `max_reference_images <= 10`.
  - Enforced by `ReferenceGenerationLimits.__post_init__`: `max_images <= 10`.
  - Enforced by `ReferenceGenerationRequest`: `references` max length 10.
  - Enforced by `ReferenceBinding.position`: `position <= 10`.
  - Enforced by backend: `limits.require(request.references)` where `limits.max_images <= 10`.
  - RoPE frame positions for all input images are verified by `_check_prompt` in `Qwen21ReferenceEditBackend.validate_reference_generation` ([`src/qwen21_editor.py:640-646`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/src/qwen21_editor.py#L640-L646)).
  - Pinned by [`test_wire_bound_is_the_qwen_artifact_ceiling`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/tests/test_reference_generation.py#L1702-L1720). No gap is opened.

---

## 3. Findings Table

| ID | Severity | File:Line | Bug Class | Concrete Input | Observed vs Expected | Minimal Fix |
|---|---|---|---|---|---|---|
| — | — | — | — | — | None (No P0–P2 blocking defects or regressions identified in Attempt 2 delta) | — |

*Note: All Attempt 1 findings (FIND-WIRE-01, FIND-WIRE-02, FIND-WIRE-03, Claude F1–F5) are completely resolved or demonstrated non-defects. The Attempt 2 delta introduces no regressions.*

---

## 4. Residuals & Non-Blocking Notes

1. **`editor_process.py:1101` Local Backend Set:**
   `editor_process.py` defines `{QWEN21_BACKEND_ID, FLUX2_BACKEND_ID}` locally because importing `editor_service` from `editor_process` would create a circular import. This is clean and matches `WEELLM_EDITOR_BACKENDS`.
2. **Mutant M12 Equivalence:**
   Route mutant M12 (`upload.fields[CANVAS_FIELD] != CANVAS_NONE`) survived in author testing because `build_reference_generation_request` applies the identical check defense-in-depth and raises the identical 400 error. This is documented and harmless.

---

## 5. Assumptions and Verification Limits (not_run)

1. **Test Execution Evidence:** Per reviewer instructions ("run no commands unless the task says so"), no shell commands (`pytest`, `ruff`, `mypy`) were run directly. The passing status of tests reported in [`notes/R3_GEN_WIRE_TASK.md:218-224`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/R3_GEN_WIRE_TASK.md#L218-L224) (921 passed, 1 pre-existing unrelated inventory failure) is accepted as reported and verified via forensic code inspection.
2. **Hardware Acceleration & Live Inference:** No GPU hardware or live cloud endpoints were accessed. All test coverage utilizes synthetic test doubles (`RegularPipeline`, `QwenPipelineDouble`, `TransportBoundaryDouble`).
3. **Evidence Digest Requalification:** Requalification of the invalidated evidence scopes documented in [`notes/R3_GEN_WIRE_TASK.md:170-184`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-wire-a2-review-g/notes/R3_GEN_WIRE_TASK.md#L170-L184) remains pending for the PM at integration.
4. **Secret Access:** No paths under `.secrets/` were inspected or referenced.
