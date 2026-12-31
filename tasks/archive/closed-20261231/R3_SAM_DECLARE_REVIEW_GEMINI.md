> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

FAIL

# Review of R3-SAM-DECLARE Attempt 1

## Summary

The change attempts to eliminate hidden source defaults for SAM 3 admission and micro-batching budgets (`max_image_bytes`, `max_image_pixels`, `max_request_body_bytes`, `max_queue_depth`, `max_batch_size`, `max_concurrent_requests`, `batch_window_milliseconds`, `request_deadline_seconds`) by introducing a raw-profile key check in `load_runtime_settings`, updating 10 committed profiles that lacked explicit values, updating 19 profiles for a required `retrieval` block, updating the B3 smoke test assertion, and adding unit tests.

However, the implementation fails several core validation and testing requirements:
1. **P1:** `segmentation: null` on a full single-host profile bypasses both the full-profile presence check and the budget gate, loading a profile with `settings.segmentation is None`.
2. **P2:** Explicit `null` values for individual admission keys (`key: null`) bypass the raw dictionary key difference check, resulting in a generic `ConfigurationError("configuration did not pass validation")` rather than the required key-specific refusal.
3. **P2:** The non-default override test never executes `load_runtime_settings` against YAML; it tests only `RuntimeSettings.model_validate` on an incomplete dictionary that bypasses the new gate and would fail `load_runtime_settings`.
4. **P2:** `SegmentationSettings` retains material deployment source defaults in Python schema fields (`default=16_777_216`, etc.), leaving programmatic validation and non-YAML construction vulnerable to hidden defaults.
5. **P3:** Dead code remains in `tests/unit/test_b3_cluster_smoke.py:3224`.
6. **P3:** The configuration audit in `HANDOFF.md` claims "Former-default comparison passed" as non-default override tests for 21 retrieval settings.

---

## Dimension Coverage Table

| Dimension | Scope / Evaluation | Status | Notes |
|---|---|---|---|
| **Validation: Absent Keys** | Omission of required SAM keys in YAML profiles | **PASS** | `SAM3_ADMISSION_BATCHING_FIELDS.difference` raises `ConfigurationError("segmentation must declare <key> explicitly")` with deterministic sorted key order. |
| **Validation: Null Declarations** | `segmentation: null` on full profile; `key: null` on individual budget fields | **FAIL** | `segmentation: null` passes full-profile check and produces `segmentation=None`. `key: null` bypasses key-omission check and fails with generic error. |
| **Validation: Partial Declarations** | Subsets of the 8 budget keys declared | **PASS** | Correctly identifies missing keys and reports the first alphabetically. |
| **Validation: Wrong Types** | Non-mapping `segmentation`, non-integer/non-float field types | **PASS** | Pydantic strict types enforce constraints, caught as `ConfigurationError`. |
| **Validation: Unknown Keys** | Extra unknown keys in `segmentation` | **PASS** | `FrozenConfigModel` forbids extra fields (`extra="forbid"`). |
| **Validation: External vs Managed** | Budgets on external vs managed segmentation | **PASS** | Admission and batching fields apply cleanly to both managed and external profiles; local execution fields remain forbidden on external. |
| **Profile Edits Consistency** | 10 SAM profile updates, 19 retrieval updates | **PASS** | Explicit values exactly match previous effective source defaults across all 20 updated YAML files. |
| **Configuration Audit** | Audit table in `HANDOFF.md`, classified literals, override tests | **FAIL** | Retrieval audit rows cite default-comparison checks instead of non-default override tests. SAM source defaults remain retained in schema. |
| **Tests vs. Behaviour** | Omission tests, override tests, B3 smoke test | **FAIL** | Override test does not test YAML loading via `load_runtime_settings`. B3 smoke test contains dead conditional code. |
| **Documentation & Sibling Sweep** | Sibling sweep in handoff, code comments | **PASS** | Identifies unmigrated sibling blocks (`VisionSettings`, `ExecutionSettings`, etc.). |

---

## Findings

### Finding 1: Full single-host profile bypasses segmentation requirement when `segmentation: null`
- **Severity:** P1
- **File:Line:** `src/image_correction/config.py:6656-6663`
- **Reasoning:**
  In `load_runtime_settings`:
  ```python
  if raw.get("service_profile") is None and "segmentation" not in raw:
      raise ConfigurationError("a full single-host profile must declare segmentation")
  segmentation_profile = raw.get("segmentation")
  if isinstance(segmentation_profile, dict):
      missing_sam_admission = SAM3_ADMISSION_BATCHING_FIELDS.difference(segmentation_profile)
      if missing_sam_admission:
          missing_key = sorted(missing_sam_admission)[0]
          raise ConfigurationError(f"segmentation must declare {missing_key} explicitly")
  ```
  When a profile specifies `service_profile: null` (full profile) and `segmentation: null`:
  1. `"segmentation" not in raw` evaluates to `False` because `"segmentation"` is present as a key in `raw`.
  2. `isinstance(segmentation_profile, dict)` evaluates to `False` because `segmentation_profile` is `None`.
  3. The admission check is skipped entirely.
  4. `RuntimeSettings.model_validate(raw)` runs. In `RuntimeSettings`, `segmentation: SegmentationSettings | None = None` permits `None`.
  The profile successfully loads with `segmentation = None`, directly violating the requirement that a full single-host profile must declare segmentation.
- **Observed vs. Expected:**
  - *Observed:* `load_runtime_settings` succeeds and returns `settings.segmentation = None` when `segmentation: null` is present in a full profile.
  - *Expected:* `load_runtime_settings` raises `ConfigurationError("a full single-host profile must declare segmentation")`.
- **Concrete Wrong Result:**
  ```python
  # candidate.yaml
  profile: test_full
  service_profile: null
  segmentation: null
  retrieval:
    backend: local_semantic_index
    device: cpu
    knowledge_path: ./data/knowledge.jsonl
    allow_remote_endpoint: false
  # Result: load_runtime_settings("candidate.yaml", root) succeeds without error.
  ```
- **Minimal Fix:**
  In `src/image_correction/config.py:6656`:
  ```python
  if raw.get("service_profile") is None and not isinstance(raw.get("segmentation"), dict):
      raise ConfigurationError("a full single-host profile must declare segmentation")
  ```

---

### Finding 2: Explicit null values for SAM admission/batching fields bypass the explicit declaration gate
- **Severity:** P2
- **File:Line:** `src/image_correction/config.py:6658-6663`
- **Reasoning:**
  `missing_sam_admission = SAM3_ADMISSION_BATCHING_FIELDS.difference(segmentation_profile)` performs set difference over dictionary keys. If YAML contains `max_image_bytes: null`, `"max_image_bytes"` is present as a key in `segmentation_profile`. Thus `missing_sam_admission` is empty, and the check passes without raising `ConfigurationError("segmentation must declare max_image_bytes explicitly")`. The null value is only caught later by Pydantic's `StrictInt` validation, raising generic `ConfigurationError("configuration did not pass validation")`.
- **Observed vs. Expected:**
  - *Observed:* Declaring `max_image_bytes: null` fails with generic `"configuration did not pass validation"`.
  - *Expected:* Declaring `max_image_bytes: null` is refused with key-specific `ConfigurationError("segmentation must declare max_image_bytes explicitly")`.
- **Concrete Wrong Result:**
  ```python
  # candidate.yaml has segmentation.max_image_bytes: null
  # Expected: ConfigurationError: segmentation must declare max_image_bytes explicitly
  # Actual: ConfigurationError: configuration did not pass validation
  ```
- **Minimal Fix:**
  In `src/image_correction/config.py:6660`:
  ```python
  missing_sam_admission = {
      key for key in SAM3_ADMISSION_BATCHING_FIELDS
      if segmentation_profile.get(key) is None
  }
  ```

---

### Finding 3: Non-default override test bypasses `load_runtime_settings` and tests only Pydantic `model_validate` on an invalid dictionary
- **Severity:** P2
- **File:Line:** `tests/unit/test_config.py:969-972`
- **Reasoning:**
  In `test_sam_admission_batching_keys_are_required_and_overridable`:
  ```python
  loaded = RuntimeSettings.model_validate(
      {"profile": "sam3-admission-override", "segmentation": changed}
  )
  assert getattr(loaded.segmentation, key) == replacement
  ```
  The test only validates an in-memory dictionary via `RuntimeSettings.model_validate()`. It does not write candidate YAML or invoke `load_runtime_settings()`. Because the new gate was added in `load_runtime_settings`, and `SegmentationSettings` retains its Pydantic defaults, `RuntimeSettings.model_validate` does not exercise the changed code path. Moreover, the payload passed to `model_validate` omits `service_profile` and `retrieval`; if passed to `load_runtime_settings`, it would immediately fail on missing `service_profile`.
- **Observed vs. Expected:**
  - *Observed:* Zero tests verify that non-default SAM admission/batching overrides load successfully from YAML via `load_runtime_settings`.
  - *Expected:* The override test writes YAML and executes `load_runtime_settings("configs/candidate.yaml", project_tmp)`.
- **Concrete Wrong Result:**
  The loader's end-to-end YAML parsing and override path has no test coverage. If `load_runtime_settings` had an incompatibility with overridden types (e.g. float vs int), this test would not catch it.
- **Minimal Fix:**
  In `tests/unit/test_config.py:969-972`:
  ```python
  path.write_text(
      yaml.safe_dump({
          "profile": "sam3-admission-override",
          "service_profile": "sam3",
          "segmentation": changed,
      }),
      encoding="utf-8",
  )
  loaded = load_runtime_settings("configs/candidate.yaml", project_tmp).settings
  assert getattr(loaded.segmentation, key) == replacement
  ```

---

### Finding 4: `SegmentationSettings` retains material deployment source defaults in Python schema
- **Severity:** P2
- **File:Line:** `src/image_correction/config.py:1286-1293`
- **Reasoning:**
  `SegmentationSettings` retains `default=...` on all 8 fields:
  ```python
  max_image_bytes: StrictInt = Field(default=16_777_216, ge=1, le=134_217_728)
  max_image_pixels: StrictInt = Field(default=16_777_216, ge=1, le=67_108_864)
  max_request_body_bytes: StrictInt = Field(default=33_554_432, ge=1, le=268_435_456)
  max_queue_depth: StrictInt = Field(default=32, ge=2, le=4_096)
  max_batch_size: StrictInt = Field(default=2, ge=2, le=32)
  max_concurrent_requests: StrictInt = Field(default=2, ge=2, le=128)
  batch_window_milliseconds: StrictInt = Field(default=10, ge=0, le=1_000)
  request_deadline_seconds: StrictFloat = Field(default=120.0, gt=0, le=3_600)
  ```
  AGENTS.md Section 5 non-negotiable gate states: "Material cost/resource/quality/deployment defaults belong in config, not hidden source defaults." Gating raw YAML dictionaries in `load_runtime_settings` while leaving Pydantic defaults in `SegmentationSettings` leaves a hidden source default in place for any programmatic construction or Pydantic validation.
- **Observed vs. Expected:**
  - *Observed:* `SegmentationSettings.model_validate({})` succeeds and silently applies hidden source defaults.
  - *Expected:* `SegmentationSettings` requires explicit budgets and refuses unconfigured instances.
- **Concrete Wrong Result:**
  Calling `SegmentationSettings.model_validate({"gpu_sharing": None, "tls_ca_bundle_file": None})` returns an instance with default queue depth, batch size, and byte limits rather than raising a missing field error.
- **Minimal Fix:**
  Remove `default=...` from the eight `Field(...)` declarations in `SegmentationSettings`, or add a `@model_validator(mode="before")` on `SegmentationSettings` requiring explicit keys.

---

### Finding 5: Dead code in `test_b3_cluster_smoke.py`
- **Severity:** P3
- **File:Line:** `tests/unit/test_b3_cluster_smoke.py:3224` (lines 907-918 of `DELTA.diff`)
- **Reasoning:**
  `test_b3_omitted_optional_correction_sam_budget_uses_schema_default` adds an early `return` when `field == "request_deadline_seconds"`. Line 3224 retains:
  ```python
  assert getattr(sam, field) == (120.0 if field == "request_deadline_seconds" else None)
  ```
  The condition `field == "request_deadline_seconds"` can never be reached at line 3224.
- **Observed vs. Expected:**
  - *Observed:* Dead ternary branch in assertion.
  - *Expected:* Clean assertion `assert getattr(sam, field) is None`.
- **Minimal Fix:**
  Simplify line 3224 to `assert getattr(sam, field) is None`.

---

### Finding 6: Configuration Audit table cites default comparison for retrieval overrides
- **Severity:** P3
- **File:Line:** `HANDOFF.md:53-73`
- **Reasoning:**
  In `HANDOFF.md`, 21 rows for `retrieval.*` cite `Former-default comparison passed` under "Non-default override or failure test". Verifying that profiles declare former defaults is not a non-default override test.
- **Observed vs. Expected:**
  - *Observed:* Audit table conflates default equality checks with non-default override tests.
  - *Expected:* Real non-default override tests cited, or explicit justification provided.
- **Minimal Fix:**
  Add non-default override tests for retrieval or document the audit classification accordingly.

## PM triage (2026-10-09)
- Gemini F1 (claimed P1) not reproduced: a PM probe loading `configs/dev.yaml` with `segmentation: null` through `load_runtime_settings` is refused (`correction runtime requires a configured segmentation binding`). Fail-closed; reclassified P3 (error names the binding but not the new explicit-declaration rule).
- F2 (`key: null` gives the generic validation error): fail-closed, P3 message precision.
- F3 (override test bypasses `load_runtime_settings`): P3 test gap; the gate is exercised by the omission tests.
- F4 (schema field defaults retained): allowed documented defaults while every profile path enforces explicit keys; P3 residual.
- F5, F6: P3 dead test code and audit wording.
- Verdict: attempt accepted with P3 residuals; one small P3 fix task (F1-F3, F5, F6) queued with one fresh reviewer.
