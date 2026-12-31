> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3-PRES-REPORT (Attempt 2)

**Reviewer:** Fresh Delta Re-Reviewer (Independent Review)  
**Task:** R3-PRES-REPORT (Requirements R-059, R-060, R-072; Decisions 169b, 184, 198a, 264)  
**Target:** `notes/delta.diff` (Attempt 2), `notes/R3_PRES_REPORT_TASK.md`, and `notes/files/`  
**Verdict:** **ACCEPT**

---

## 1. Executive Summary

In Attempt 2, the implementer resolved all previous findings from Attempt 1 (F1 [P1], F2 [P2], F3 [P2], F4 [P3], F5 [P3]) across the codebase, adopting systemic class invariants rather than local patches. Specifically:

1. **Unmeasurable / Global-Edit Evidence Exclusion (F1):** Unmeasurable rows and global edits are systematically identified via `ExcludedRow` upstream during sheet selection and stored in `key.excluded_rows`. They are entirely excluded from the blind sheet CSV and from calibration evidence, preventing any inflation of the evaluation denominator or false depression of the Clopper-Pearson miss-rate upper bound.
2. **End-to-End Provenance & Digest Binding (F2):** Key format version 2 binds the metric ID, version, parameter digest, pre-registration digest, label protocol ID, selection seed, full blanked-sheet digest, and per-row source/candidate/mask digests. `build_manifest_from_sheet` verifies the blanked-sheet hash, validates per-row digests against the key, and re-checks disk file digests against project-contained paths.
3. **Fail-Closed Gate Verification on Local Edits (F3):** Full-canvas masks or margin-swallowed exteriors on local edits produce `PreservationMetricState.UNVERIFIABLE` (with reasons `empty_exterior`, `exterior_removed_by_margin`, or `insufficient_measured_exterior`). Model validation strictly prohibits `NOT_APPLICABLE` for anything other than a declared global edit, and `_gate_check` fails closed to `TechnicalOutcome.NEEDS_REVIEW`.
4. **Hermetic Test Fixtures & Robust Parsing (F4, F5):** Sibling test imports were factored into `tests/support/preservation_calibration_fixtures.py`, and fragile row ID parsing in `_fill` was replaced by direct image diff comparison and explicit label dictionary lookups.

Furthermore, a detailed scan of the Attempt 2 delta (including the introduction of partial-tile scoring, `min_tile_exterior_fraction`, `min_measured_exterior_fraction`, and coverage floor validation) identified **no new P0–P2 defects**. Numerical operations guard against division by zero and propagate non-finite values to fail-closed `UNVERIFIABLE` reports. The implementer residuals are judged acceptable.

---

## 2. Evaluation of Previous Findings

### Finding 1 [Earlier: P1] — Unmeasurable and Global Edit Rows Default to REVIEW, Artificially Diluting the Miss-Rate Upper Bound in Calibration Manifests
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - [`src/image_correction/preservation_label_kit.py:181-201`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L181-L201) (`write_sheet`)
  - [`src/image_correction/preservation_label_kit.py:442-444, 477-483`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L442-L444) (`_measure_row`)
  - [`src/image_correction/preservation_label_kit.py:613-614`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L613-L614) (`_verify_row_binding`)
  - [`src/image_correction/preservation_calibration.py:84`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_calibration.py#L84) (`CalibrationRow.metric_state`)
- **Concrete Input:** An evidence index containing records with `global_edit: True`, empty exteriors (all-255 support mask), margin-swallowed exteriors, or canvas mismatches.
- **Observed Behaviour & Verification:**
  In `_measure_row`, any record with `global_edit=True` immediately returns `ExcludedRow(record.row_id, "not_applicable", "global_edit")`. If metric execution produces `measurement is None` or a state other than `DIAGNOSTIC_UNCALIBRATED`, `_measure_row` returns `ExcludedRow(record.row_id, report.state.value, reason)`. In `write_sheet`, instances of `ExcludedRow` are logged in `key["excluded_rows"]` and skipped; they are never written to `sheet_path` or `key["rows"]`. Additionally, `_verify_row_binding` rejects any row where `item["metric_state"] != "diagnostic_uncalibrated"`, and `CalibrationRow.metric_state` enforces `Literal["diagnostic_uncalibrated"]`. Thus, unmeasurable rows cannot enter calibration evidence or dilute the denominator in `summarise_rows`.

---

### Finding 2 [Earlier: P2] — Blind Sheet Digest Unchecked and Candidate Hashes Not Verified Against Key in Manifest Builder
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - [`src/image_correction/preservation_label_kit.py:244-273`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L244-L273) (`write_sheet`)
  - [`src/image_correction/preservation_label_kit.py:246, 260-262, 270`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L246) (`build_manifest_from_sheet`)
  - [`src/image_correction/preservation_label_kit.py:419-435`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L419-L435) (`_verify_key_bindings`)
  - [`src/image_correction/preservation_label_kit.py:601-622`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L601-L622) (`_verify_row_binding`)
  - [`src/image_correction/preservation_label_kit.py:624-639`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_label_kit.py#L624-L639) (`_recheck_hashes`)
- **Concrete Input:** A filled CSV where `candidate_path`, `candidate_sha256`, or any non-label column is modified; or candidate image bytes on disk are modified after sheet generation; or configuration parameters are swapped.
- **Observed Behaviour & Verification:**
  `build_manifest_from_sheet` verifies `_verify_key_bindings` (`key_version="2"`, `metric_id`, `metric_implementation_version="2"`, `parameters_sha256`, `pre_registration_sha256`, `label_protocol_id`, `selection_seed`). It re-renders the filled sheet with the `label` column blanked and asserts `hashlib.sha256(_sheet_bytes(blanked)).hexdigest() == key["sheet_sha256"]`. It calls `_verify_row_binding` to confirm `source_sha256`, `candidate_sha256`, `support_mask_sha256`, and `split` match `key["rows"]`. Finally, `_recheck_hashes` recalculates the SHA-256 of candidate and source image files on disk to confirm byte integrity. Any mismatch triggers `LabelKitError`.

---

### Finding 3 [Earlier: P2] — Empty Exterior on Local Edit Maps to NOT_APPLICABLE and Bypasses Gate Verification
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - [`src/image_correction/preservation_metric.py:261-264`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_metric.py#L261-L264) (`PreservationMetricReport.validate_state_contract`)
  - [`src/image_correction/preservation_metric.py:401-404`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_metric.py#L401-L404) (`build_preservation_report`)
  - [`src/image_correction/preservation_metric.py:453-454, 467-469, 501-502`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/preservation_metric.py#L453-L454) (`measure_exterior_preservation`)
  - [`src/image_correction/technical_verifier.py:683-696`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/src/image_correction/technical_verifier.py#L683-L696) (`_gate_check`)
- **Concrete Input:** A local edit (`global_edit=False`) with a full-canvas support mask (all 255), an exterior margin that eliminates the exterior (`exterior_margin_px=60`), or insufficient measured exterior fraction in `outside_support_mode="gate"`.
- **Observed Behaviour & Verification:**
  `measure_exterior_preservation` raises typed exceptions: `EMPTY_EXTERIOR`, `EXTERIOR_REMOVED_BY_MARGIN`, or `INSUFFICIENT_MEASURED_EXTERIOR`. In `build_preservation_report`, `PreservationMetricError` maps strictly to `PreservationMetricState.UNVERIFIABLE`. A model validator on `PreservationMetricReport` enforces `(self.state is NOT_APPLICABLE) == (self.reason_code is GLOBAL_EDIT)`. In `_gate_check`, only a declared `GLOBAL_EDIT` with `NOT_APPLICABLE` is exempt; all other non-measured states (including `EMPTY_EXTERIOR`) return `(TechnicalCheckStatus.UNVERIFIABLE, ..., TechnicalOutcome.NEEDS_REVIEW)`. The outcome fails closed to `NEEDS_REVIEW`.

---

### Finding 4 [Earlier: P3] — Bare Import of Sibling Test Module in `test_preservation_config.py`
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - [`tests/support/preservation_calibration_fixtures.py:1-128`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/tests/support/preservation_calibration_fixtures.py#L1-L128)
  - [`tests/unit/test_preservation_config.py:26-32`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/tests/unit/test_preservation_config.py#L26-L32)
  - [`tests/unit/test_preservation_calibration.py:1056-1066`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/tests/unit/test_preservation_calibration.py#L1056-L1066)
- **Concrete Input:** Running `pytest` or `mypy` across test files.
- **Observed Behaviour & Verification:**
  Shared test helpers (`manifest`, `parameters`, `bad_rows`, `check`, `write`, `PRE_REGISTRATION_BYTES`) were moved into `tests/support/preservation_calibration_fixtures.py`. Test modules import fixtures through package paths rather than bare module names.

---

### Finding 5 [Earlier: P3] — Redundant String Parsing in `_fill` Test Helper
- **Status:** **Fixed as a class**
- **File:Line Evidence:**
  - [`tests/unit/test_preservation_label_kit.py:1164-1177`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-rereview/tests/unit/test_preservation_label_kit.py#L1164-L1177)
- **Concrete Input:** Non-standard row IDs (e.g. arbitrary hash or UUID strings not conforming to `row-<index>`).
- **Observed Behaviour & Verification:**
  `_fill` inspects actual image differences between source and candidate on disk or looks up `labels[line["row_id"]]` directly, removing brittle `row_id.split("-")` parsing.

---

## 3. Delta Inspection on Changed Lines (P0–P2 Checks)

The delta changes were reviewed line-by-line across `preservation_metric.py`, `preservation_label_kit.py`, `preservation_calibration.py`, and `technical_verifier.py`.

### 3.1 Partial-Tile Scoring and NaN / Division-by-Zero Paths
- **Analysis:**
  - `usable = exterior & valid` isolates exterior pixels that remain valid under the estimated global translation.
  - `eligible = (usable_tiles > 0) & (usable_tiles >= parameters.min_tile_exterior_fraction * canvas_tiles)` ensures only tiles with sufficient exterior coverage are evaluated.
  - In `_local_alignment`, a local shift is permitted only if `unusable == 0` (every usable pixel remains inside `padded_valid`). Thus, all eligible tiles retain at least one valid exterior pixel after local shifting.
  - In `measure_exterior_preservation`:
    - `measured_fraction = _unit_ratio(float(pixel_mask.sum()) / unsupported_pixels)`. Because `unsupported_pixels == 0` triggers `EMPTY_EXTERIOR` earlier at line 454, the denominator is strictly positive.
    - `weights = _tile_sum(pixel_mask.astype(np.float32), tile)`.
    - Division by `weights` is wrapped in `np.errstate(invalid="ignore", divide="ignore")`.
    - `delta_e_values = tile_delta_e[evaluated]` and `structure_values = tile_structure[evaluated]`.
    - Strict finite assertions:
      ```python
      if not (
          np.isfinite(delta_e_values).all()
          and np.isfinite(structure_values).all()
          and np.isfinite(gain).all()
          and np.isfinite(offset).all()
      ):
          raise PreservationMetricError(PreservationReasonCode.NON_FINITE_MEASUREMENT)
      ```
      If any evaluated tile produces `NaN` or `Inf`, the metric raises `NON_FINITE_MEASUREMENT`, which is caught and mapped to `UNVERIFIABLE`. No NaN values can leak into decision thresholds or pass the gate.
- **Finding:** No defect.

### 3.2 Coverage Floor and Hidden Defaults
- **Analysis:**
  - `min_tile_exterior_fraction` and `min_measured_exterior_fraction` are defined in `PreservationMetricParameters` as required `FiniteFloat` fields with bounds `gt=0.0, le=1.0`. They have **no default values** in source code.
  - Both parameters are present in `configs/preservation-label-round.example.json` and `docs/examples/preservation-metric.example.yaml`.
  - Override and refusal tests in `test_preservation_config.py` assert that omitting either parameter or supplying out-of-range/NaN values raises validation errors.
- **Finding:** No defect.

### 3.3 Leak-Ring and Boundary Damage Detection
- **Analysis:**
  - Partial exterior tiles straddling the support mask edge or canvas boundaries are now scored on their valid exterior pixels rather than being discarded.
  - A 1-pixel safety halo around the support mask (`~_dilate(~outside, 1)`) prevents edge gradient taps from sampling altered support pixels.
  - Unit tests (`test_leak_ring_beside_an_off_grid_mask_is_flagged`, `test_damaged_border_strip_after_a_shift_is_flagged`, `test_border_tiles_stay_scored_after_a_global_shift`) verify that leakage immediately adjacent to an off-grid mask is detected and flagged.
- **Finding:** No defect.

### 3.4 Root-Relative POSIX Paths
- **Analysis:**
  - `_display_path` converts file paths to root-relative POSIX format (`resolved.relative_to(paths.root).as_posix()`).
  - This prevents local Windows drive letters or absolute machine paths from being baked into shared CSV sheets, maintaining platform neutrality.
- **Finding:** No defect.

---

## 4. Judgment of Implementer Residuals

| Residual | Implementer Characterization | Re-Review Judgment | Rationale |
|---|---|---|---|
| **1. Unauthenticated key file** | Local unauthenticated JSON file. Detects edits and corruption, not a malicious local file owner. | **Acceptable Residual** | The threat model for the label kit is accidental user editing, CSV corruption, or spreadsheet reformatting, not an adversary with arbitrary local write access. Because the user is running the scripts locally, cryptographic signing would add operational overhead without altering local OS trust boundaries. Comprehensive digest verification (`sheet_sha256`, `parameters_sha256`, `pre_registration_sha256`, per-row hashes) satisfies all provenance requirements. |
| **2. No model identity in manifest** | `RouteRound` does not record model identity; manifest binds `route_id` only. | **Acceptable Residual** | `CalibrationRow` records `editor_identity` for every row, and `route_id` is explicitly bound and verified against configuration at load time (`validate_gate_precondition`). Model identity is governed by the route profile in configuration. Adding a redundant model identity field to `RouteRound` is non-blocking (P3). |
| **3. No minimum bad-row count beyond upper bound** | Precondition checks `evaluation_bad_rows > 0` and CP upper bound $\le$ threshold, without an explicit hardcoded integer minimum. | **Acceptable Residual** | The mathematical property of the exact Clopper-Pearson 1-sided 95% upper bound strictly enforces sample size: for zero misses, an upper bound of $\le 0.05$ mathematically requires at least $n \ge 59$ bad rows ($1 - 0.05^{1/59} \approx 0.0495$). Thus, the statistical threshold inherently enforces the minimum row count without requiring redundant hardcoded integers. |

---

## 5. Summary Audit Matrix

| Check / Dimension | Status | Notes |
|---|---|---|
| F1 (P1): Unmeasurable / global edit rows in manifest | **FIXED** | Excluded upstream via `ExcludedRow`; prevented at manifest builder and schema |
| F2 (P2): Key digest / candidate hash verification | **FIXED** | Key v2 binds full parameter/sheet/pre-registration hashes and per-row file hashes |
| F3 (P2): Empty exterior local edit gate bypass | **FIXED** | Schema restricts `NOT_APPLICABLE` to `GLOBAL_EDIT`; `_gate_check` fails closed to `NEEDS_REVIEW` |
| F4 (P3): Test sibling import | **FIXED** | Shared fixtures in `tests/support/preservation_calibration_fixtures.py` |
| F5 (P3): Brittle `row_id` parsing in test helper | **FIXED** | Replaced with direct image diff check and dictionary lookup |
| New P0–P2 defects in Attempt 2 delta | **NONE** | Rigorous finite checks, no hidden defaults, fail-closed coverage floor |
| Implementer residuals | **ACCEPTED** | Threat model aligned, mathematically sound |

---

## 6. Final Verdict

**ACCEPT**
