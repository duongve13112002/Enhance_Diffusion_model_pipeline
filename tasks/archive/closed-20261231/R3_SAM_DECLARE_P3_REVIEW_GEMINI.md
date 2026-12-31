> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# Review of R3-SAM-DECLARE P3 Fix

## Executive Summary

The R3-SAM-DECLARE P3 fix by Codex Luna addresses all residual findings identified in `PRIOR_REVIEW.md` and mandated by `FIX_BRIEF.md`. The change improves error message precision for explicit null declarations across both single-host full profiles and standalone service profiles, adds a true YAML loader override test exercising `load_runtime_settings`, eliminates dead test code in `test_b3_cluster_smoke.py`, and corrects the configuration audit claims in `tasks/R3_SAM_DECLARE_TASK.md`.

All new validation checks remain strictly fail-closed. No previously refused configuration is admitted, and no test assertion has been weakened. The retrieval null check is consistent in structure, error messaging, and fail-closed semantics with the segmentation gate. Schema field defaults in `SegmentationSettings` remain documented as an accepted P3 residual for programmatic construction while raw YAML profile loading strictly enforces explicit declaration.

---

## Per-Item Status Table

| Item | Brief Requirement | Status | File:Line Evidence | Notes |
|---|---|---|---|---|
| **1** | Refuse `segmentation: null` and `<budget key>: null` with precise messages naming the key and explicit-declaration rule; sweep other required explicit keys | **FIXED** | `src/image_correction/config.py:6658-6674`<br>`tests/unit/test_config.py:984-1017` | `segmentation: null` on full profiles raises `"a full single-host profile must declare segmentation explicitly as a mapping"`. Null budget keys raise `"segmentation must declare <key> explicitly"`. Standalone `sam3`/`correction` profiles reject null segmentation with `"service profile must declare segmentation explicitly as a mapping"`. Null retrieval raises `"configuration must declare retrieval explicitly as a mapping"`. All swept cases verified in unit tests. |
| **2** | Add YAML override test through `load_runtime_settings` asserting all non-default values consumed | **FIXED** | `tests/unit/test_config.py:949-968` | Creates temporary profile under `configs/` from `external-sam3.example.yaml`, overrides each of the 8 budget fields with non-default values (`+1`/`+1.0`), loads via `load_runtime_settings`, and asserts `loaded.segmentation` reflects each override. Cleans up file in `finally`. |
| **3** | Remove dead code in `tests/unit/test_b3_cluster_smoke.py` around line 3224 | **FIXED** | `tests/unit/test_b3_cluster_smoke.py:3229` | Dead ternary branch `(120.0 if field == "request_deadline_seconds" else None)` removed following the early return for `request_deadline_seconds`; replaced cleanly with `assert getattr(sam, field) is None`. |
| **4** | Correct configuration audit rows in `tasks/R3_SAM_DECLARE_TASK.md` that cite default-comparison checks | **FIXED** | `tasks/R3_SAM_DECLARE_TASK.md:65-85`<br>`tasks/R3_SAM_DECLARE_TASK.md:123-125` | 21 `retrieval.*` rows corrected to state `Default equality only; no non-default override test claimed`. Explanation added in `Configuration audit corrections`. |

---

## Detailed Evaluation

### 1. Fail-Closed Validation and Message Precision (Item 1 & Retrieval Sweep)

#### Behavior and Fail-Closed Verification
- **Full profile segmentation (`src/image_correction/config.py:6658-6661`):**
  ```python
  if service_profile is None and not isinstance(segmentation_profile, dict):
      raise ConfigurationError(
          "a full single-host profile must declare segmentation explicitly as a mapping"
      )
  ```
  Evaluates `isinstance(segmentation_profile, dict)`. If `segmentation` is omitted (`None`), declared as `null` (`None`), or given as a non-mapping type, it is refused immediately. Previously, `segmentation: null` bypassed the key-presence check and failed later during launcher/runtime binding checks. Now it is refused at profile load time with an exact message naming `segmentation` and the explicit mapping rule.
- **Standalone service profile segmentation (`src/image_correction/config.py:6662-6665`):**
  ```python
  if service_profile in {"sam3", "correction"} and not isinstance(segmentation_profile, dict):
      raise ConfigurationError(
          "service profile must declare segmentation explicitly as a mapping"
      )
  ```
  Standalone profiles requiring segmentation (`sam3` and `correction`) fail closed if `segmentation` is missing, `null`, or non-dict.
- **SAM admission & batching keys (`src/image_correction/config.py:6666-6672`):**
  ```python
  if isinstance(segmentation_profile, dict):
      missing_sam_admission = {
          key for key in SAM3_ADMISSION_BATCHING_FIELDS if segmentation_profile.get(key) is None
      }
      if missing_sam_admission:
          missing_key = sorted(missing_sam_admission)[0]
          raise ConfigurationError(f"segmentation must declare {missing_key} explicitly")
  ```
  Using `segmentation_profile.get(key) is None` catches both omitted keys and keys explicitly assigned `null` (`None`). Legitimate values (including `0` for `batch_window_milliseconds`) are preserved because `0 is None` is `False`. The reported error deterministically names the alphabetically first missing key and the explicit declaration rule.
- **Full profile retrieval sweep (`src/image_correction/config.py:6673-6674`):**
  ```python
  if service_profile is None and not isinstance(raw.get("retrieval"), dict):
      raise ConfigurationError("configuration must declare retrieval explicitly as a mapping")
  ```
  The delta adds null refusal for `retrieval` on full single-host profiles. Omitted `retrieval`, `retrieval: null`, or non-dict retrieval mappings fail closed with an explicit message naming `retrieval` and the mapping rule. This is completely consistent with the `segmentation` validation pattern.

### 2. YAML Override Test Coverage (Item 2)

- Located at `tests/unit/test_config.py:949-968`.
- Loads `configs/external-sam3.example.yaml` as baseline dictionary.
- Writes a real YAML file under `project_root / "configs"` named `sam-declare-p3-<uuid>.yaml`.
- Iterates through all 8 admission/batching fields in `SAM3_ADMISSION_BATCHING_FIELDS`, bumping integers by `+1` and floats by `+1.0`.
- Correctly maintains the relational invariant `max_batch_size <= max_concurrent_requests` when overriding `max_batch_size`.
- Executes `load_runtime_settings(relative_path, project_root)` for each overridden key and asserts `getattr(loaded.segmentation, key) == replacement`.
- Cleans up the generated YAML file in a `finally` block with `unlink(missing_ok=True)`.
- The omission loop (`tests/unit/test_config.py:937-947`) is retained with its original omission assertions intact.

### 3. Elimination of Dead Test Code (Item 3)

- Located at `tests/unit/test_b3_cluster_smoke.py:3229`.
- The preceding lines (3225-3226) return early when `field == "request_deadline_seconds"`.
- The subsequent assertion `assert getattr(sam, field) == (120.0 if field == "request_deadline_seconds" else None)` contained an unreachable branch.
- Replaced with `assert getattr(sam, field) is None`.
- Assertion semantics are preserved without weakening test coverage.

### 4. Configuration Audit Corrections (Item 4)

- Located at `tasks/R3_SAM_DECLARE_TASK.md:65-85` and lines `123-125`.
- Replaced ambiguous claims of "Former-default comparison passed" across all 21 `retrieval.*` rows with explicit, accurate disclosure: `Default equality only; no non-default override test claimed`.
- Added section `Configuration audit corrections` clarifying the distinction.

### 5. Retained Residuals

- `SegmentationSettings` schema defaults: Documented in `tasks/R3_SAM_DECLARE_TASK.md` as accepted P3 residuals for programmatic construction, while all YAML profile paths strictly enforce explicit declarations via `load_runtime_settings`.

---

## Findings

No new findings (0 P0, 0 P1, 0 P2, 0 P3).
All changes meet requirements and conform to project rules.
