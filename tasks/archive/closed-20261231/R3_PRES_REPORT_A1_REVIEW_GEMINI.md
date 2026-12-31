> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Single-Pass Review: R3-PRES-REPORT (Exterior-Preservation Metric & Report)

Reviewer: Fresh First Reviewer (Independent Model Family)  
Task: R3-PRES-REPORT (Requirements R-059, R-060; Decisions 169b, 184, 198a, 264)  
Target: `notes/delta.diff` against `notes/R3_PRES_REPORT_TASK.md` and `notes/files/`  
Verdict: **RETURN** (Blocking findings: 1 × P1, 2 × P2; Non-blocking: 2 × P3)

---

## 1. Executive Summary

The implementation introduces the `aligned_tiled_residual_v1` exterior-preservation metric, calibration manifest validation with an exact Clopper-Pearson upper confidence bound inversion, a blind label kit with deterministically split evaluation/fit partitions, and technical verifier integration across `off`, `report`, and `gate` modes.

The core mathematical derivation (Clopper-Pearson via binomial CDF bisection), the pre-registration hash verification at gate config load and label kit, the isolation of metric evaluation to the raw candidate rather than the composite final, the containment of all filesystem paths within approved subdirectories, and the scope manifest extensions are sound and well-tested.

However, three blocking findings (P1/P2) must be resolved before acceptance:
1. **P1 (False-Pass Risk / Gate Precondition Dilution):** In `preservation_label_kit.py`, unmeasurable rows (including global edits, empty exterior, canvas mismatches, or invalid masks) default to `metric_decision: review`. When such rows land in the evaluation split and are labelled `bad` by the user, `summarise_rows` treats them as non-miss bad evaluation rows. This artificially inflates the denominator $n$ of the evaluation bad rows without risk of a miss, lowering the Clopper-Pearson upper bound and allowing an under-powered or failing metric to satisfy the 5% gate threshold.
2. **P2 (Integrity / Provenance Check Gap):** In `preservation_label_kit.py`, `write_sheet` writes `sheet_sha256` to `key.json`, but `build_manifest_from_sheet` never verifies this digest and never verifies that the candidate or source hashes in the user-returned CSV match what was originally selected and evaluated. If candidate paths or hashes are edited in the CSV, `build_manifest_from_sheet` re-hashes files on disk against the CSV rather than against the key, binding a previously computed metric decision to an altered candidate.
3. **P2 (Semantic False-Pass on Local Edit Empty Exterior):** In `technical_verifier.py`, a local edit request (`global_edit=False`) with a support mask that covers the full canvas raises `EMPTY_EXTERIOR`, which maps to `PreservationMetricState.NOT_APPLICABLE`. In `gate` mode, `_gate_check` returns `(TechnicalCheckStatus.NOT_APPLICABLE, ..., None)`, which allows `outcome: PASSED` without any exterior preservation check having been performed.

---

## 2. Findings

### Finding 1 [P1 - Blocking]: Unmeasurable and Global Edit Rows Default to REVIEW, Artificially Diluting the Miss-Rate Upper Bound in Calibration Manifests
- **File:Line:** [`src/image_correction/preservation_label_kit.py:423-428`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/src/image_correction/preservation_label_kit.py#L423-L428) and [`src/image_correction/preservation_label_kit.py:260-279`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/src/image_correction/preservation_label_kit.py#L260-L279)
- **Concrete Input:** An evidence index contains global edits (`global_edit: True`), full-canvas edits (`EMPTY_EXTERIOR`), canvas/mode mismatches (`CANVAS_MISMATCH`, `PIXEL_MODE_MISMATCH`), or missing support masks (`SUPPORT_MASK_MISSING`). The user labels these rows `bad` (e.g. noticing obvious defects or full-image alterations).
- **Observed:** In `_measure_row`, `report.measurement` is `None` because the metric cannot measure them. Line 427 sets `decision = GateDecision.REVIEW`. In `build_manifest_from_sheet`, these rows are written into `CalibrationRow` with `metric_decision: review`. In `summarise_rows` (`preservation_calibration.py:194-206`), every such evaluation row labelled `bad` increments `evaluation_bad_rows` ($n$) while `evaluation_misses` ($k$) remains 0 (since `metric_decision != PASS`). As a result, $\text{clopper\_pearson\_upper}(0, n, 0.95) \approx 1 - 0.05^{1/n}$ is driven downwards towards $\le 0.05$.
- **Expected:** Only rows with successful exterior preservation measurements (`report.measurement is not None` and valid `state`) may serve as calibration evidence. Unmeasurable rows and global edits cannot calibrate an exterior preservation metric; they must be refused during sheet generation (`write_sheet`) or rejected during `build_manifest_from_sheet`.
- **Impact:** False-pass risk on gate authorization. A dataset with fewer than the required 59 genuine bad evaluation rows (e.g. 30 real bad rows, which alone give an upper bound of 9.5%) can pass the 5.0% gate precondition by being padded with 29 unmeasurable/global-edit bad rows that default to `REVIEW`.
- **Minimal Fix:** In `_measure_row`, raise `LabelKitError(f"row {record.row_id} cannot be evaluated by the preservation metric: {report.state} ({report.reason_code})")`, or filter out unmeasurable records before selection in `write_sheet`. In `build_manifest_from_sheet`, assert that `item["metric_state"]` is a measured state.
- **Bug Class:** Denominator inflation in statistical safety gating / default-to-detection on unmeasurable calibration inputs. Sibling forms: assigning non-failure status to uncomputable benchmark entries.

---

### Finding 2 [P2 - Blocking]: Blind Sheet Digest Unchecked and Candidate Hashes Not Verified Against Key in Manifest Builder
- **File:Line:** [`src/image_correction/preservation_label_kit.py:215-231`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/src/image_correction/preservation_label_kit.py#L215-L231), [`src/image_correction/preservation_label_kit.py:249-278`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/src/image_correction/preservation_label_kit.py#L249-L278), [`src/image_correction/preservation_label_kit.py:470-481`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/src/image_correction/preservation_label_kit.py#L470-L481)
- **Concrete Input:** A user fills `filled_sheet.csv`, but accidentally or intentionally modifies `candidate_path` or `candidate_sha256` for a row to point to a different file on disk `runs/evidence/c_other.png` (which matches its own hash).
- **Observed:** `write_sheet` computed `sheet_sha256` of the blind sheet and stored it in `key["sheet_sha256"]`. However, `_read_key` and `build_manifest_from_sheet` never inspect `key["sheet_sha256"]`. Furthermore, `key["rows"]` records only `{"row_id", "split", "metric_decision", "metric_state"}` without candidate or source digests. `_recheck_hashes` checks that the file at `line["candidate_path"]` matches `line["candidate_sha256"]` from the CSV, but never checks that this candidate was the one measured during `write_sheet`.
- **Expected:** `build_manifest_from_sheet` must verify the provenance of all non-label columns against the original sheet/key (e.g., verifying that blanking the `label` column reproduces `key["sheet_sha256"]`, or binding `candidate_sha256` and `source_sha256` directly in `key["rows"]` and verifying them against `line`).
- **Impact:** False-binding vulnerability. Modified CSV candidate entries are accepted and bound to metric decisions computed on different image bytes, compromising the evidentiary integrity of the resulting calibration manifest.
- **Minimal Fix:** Include `candidate_sha256` and `source_sha256` in each row of `key["rows"]` in `write_sheet`. In `build_manifest_from_sheet`, assert `line["candidate_sha256"] == item["candidate_sha256"]` and `line["source_sha256"] == item["source_sha256"]`.
- **Bug Class:** Unchecked provenance / dead metadata digest. Sibling forms: computing a manifest/file checksum at creation but omitting verification at consumption.

---

### Finding 3 [P2 - Blocking]: Empty Exterior on Local Edit Maps to NOT_APPLICABLE and Bypasses Gate Verification
- **File:Line:** [`src/image_correction/technical_verifier.py:681-686`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/src/image_correction/technical_verifier.py#L681-L686) and [`src/image_correction/preservation_metric.py:389-393`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/src/image_correction/preservation_metric.py#L389-L393)
- **Concrete Input:** A local edit request (`global_edit=False`) with `outside_support_mode="gate"` where `support_mask_png` covers the entire canvas (all 255).
- **Observed:** `measure_exterior_preservation` raises `EMPTY_EXTERIOR`. `build_preservation_report` sets `state = PreservationMetricState.NOT_APPLICABLE`. In `verify_raw_candidate`, `_gate_check` returns `(TechnicalCheckStatus.NOT_APPLICABLE, ..., None)`. Because `worst` is `None`, `outcome` remains `TechnicalOutcome.PASSED` (from line 461), and `OUTSIDE_SUPPORT_CHANGES` is recorded as `NOT_APPLICABLE`.
- **Expected:** On a local edit route configured with `outside_support_mode="gate"`, an edit without any exterior to preserve must not pass technical verification as `PASSED`. It should return `TechnicalOutcome.NEEDS_REVIEW` (status `UNVERIFIABLE`), because preservation gating cannot be confirmed on an empty exterior.
- **Impact:** False-pass risk. A caller can submit a full-canvas support mask on a local edit route and obtain an unreviewed `PASSED` outcome, bypassing the preservation gate entirely. (Identified by implementer in task open items #4, but constitutes a live false-pass defect).
- **Minimal Fix:** In `_gate_check`, return `(TechnicalCheckStatus.UNVERIFIABLE, f"exterior preservation metric could not be measured: {reason}", TechnicalOutcome.NEEDS_REVIEW)` when `state is PreservationMetricState.NOT_APPLICABLE` and `not report.parameters` / `reason == PreservationReasonCode.EMPTY_EXTERIOR`.
- **Bug Class:** Non-applicable bypass of safety invariant. Sibling forms: zero-denominator checks returning default pass.

---

### Finding 4 [P3 - Non-blocking]: Bare Import of Sibling Test Module in `test_preservation_config.py`
- **File:Line:** [`tests/unit/test_preservation_config.py:3228`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/tests/unit/test_preservation_config.py#L3228)
- **Concrete Input:** Static type check (`mypy`) or running pytest from an alternative working directory where `tests/unit` is not in `sys.path`.
- **Observed:** `from test_preservation_calibration import ...` is imported by bare name. Mypy reports an unresolved import error outside project scope.
- **Expected:** Shared test fixtures/helpers should reside in `conftest.py` or a dedicated test package helper module (e.g. `tests.unit.preservation_helpers`).
- **Impact:** Brittle test execution depending on runner working directory; prevented type check verification of test code.
- **Minimal Fix:** Move shared test helpers (`manifest`, `parameters`, `write`, `bad_rows`, `PRE_REGISTRATION_BYTES`) into a shared fixture module or `conftest.py`.
- **Bug Class:** Non-hermetic test imports.

---

### Finding 5 [P3 - Non-blocking]: Redundant String Parsing in `_fill` Test Helper
- **File:Line:** [`tests/unit/test_preservation_label_kit.py:3867`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/presreport-review/tests/unit/test_preservation_label_kit.py#L3867)
- **Concrete Input:** Row IDs with arbitrary naming schemas not matching `row-<index>`.
- **Observed:** `_fill` parses `index = int(line["row_id"].split("-")[1])`. If row IDs do not contain `-<int>`, it raises `ValueError`.
- **Expected:** Robust label indexing or dictionary lookup.
- **Impact:** Test helper brittleness on non-standard row IDs.
- **Minimal Fix:** Use `line.get("row_id")` directly or fallback gracefully.
- **Bug Class:** Brittle test fixture assumptions.

---

## 3. Audit and Coverage Verification

| Dimension | Scope / Requirement | Status | Verification Evidence |
|---|---|---|---|
| **Mathematical Correctness** | Clopper-Pearson 1-sided 95% upper bound | **PASS** | Exact binomial CDF bisection over 200 iterations; matches known points (30 trials = 9.5%, 59 trials = 4.95%); property tests confirm monotonicity in $k$ and $n$. |
| **Pre-registration Binding** | `pre_registration_sha256` match & containment | **PASS** | `verify_pre_registration` enforces 1 MiB size limit, project directory containment (`docs`, `configs`, `runs`), and exact SHA-256 match at config load and label kit CLI. |
| **Zero-Hash Placeholder** | Placeholder never authorises gate | **PASS** | `0000...0000` is rejected by `verify_pre_registration` against actual file hash; verified by `test_placeholder_pre_registration_digest_is_refused_on_use`. |
| **Metric Evaluation Target** | Metric on RAW candidate, not composited final | **PASS** | `test_preservation_report_measures_the_raw_candidate_never_the_composite_final` proves `raw_technical_report` binds raw SHA-256, and final composite report has `preservation_report is None`. |
| **Label Fabrication & Secrecy** | Blind sheet omits labels; key kept separate | **PASS** | `write_sheet` outputs empty `label` column; decisions stored exclusively in `label_key.json`; `EVIDENCE_DIRECTORIES` strictly restricted to `runs`. |
| **Hidden Defaults** | No hidden material defaults in runtime paths | **PASS** | `outside_support_mode` dataclass default `"gate"` removed (now required); all 16 `PreservationMetricParameters` fields required without defaults. |
| **Hash-Scope Manifests** | Evidence manifest edits strictly limited | **PASS** | Edits in `gemini_reference_smoke.py`, `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` add exactly the 2 new file names to file tuples. |
| **Configuration Audit** | Every literal classified; tests prove claims | **PASS** | All literals classified (`artifact-bound`, `protocol-bound`, `safety-bound`, `configurable`, `test-only`); override and failure tests verify each configuration key. |
| **Report State Pass Risk** | Non-pass report states cannot read as pass | **PASS** | States are `diagnostic_uncalibrated`, `within_calibrated_bounds`, `needs_review_calibrated`, `exceeds_calibrated_bounds`, `unverifiable`, `not_applicable`. No unqualified `pass` state exists. |
| **Label Round Row Eligibility** | Unmeasurable / global edit rows in manifest | **FAIL (P1)** | Unmeasurable and global edit rows assigned `REVIEW` and counted as non-miss bad rows in `summarise_rows`, deflating the miss-rate upper bound. |
| **Blind Sheet Integrity** | Sheet hash check & candidate tamper check | **FAIL (P2)** | `sheet_sha256` recorded in key is never checked on manifest build; candidate digests in CSV are not validated against key. |
| **Local Edit Empty Exterior** | Local edit with full mask bypassing gate | **FAIL (P2)** | Empty exterior returns `NOT_APPLICABLE` and leaves outcome as `PASSED` without gate verification. |

---

## 4. Final Verdict

**RETURN**

The implementation is high quality, mathematically rigorous, and strictly contained. However, Findings 1, 2, and 3 represent material false-pass and integrity vulnerabilities that must be addressed:
1. Prevent unmeasurable or global edit records from contributing non-miss rows to the calibration manifest evaluation split (P1).
2. Validate filled sheet candidate digests against the key / verify blind sheet integrity (P2).
3. Ensure empty exterior on local edits fails closed to `NEEDS_REVIEW` rather than passing via `NOT_APPLICABLE` (P2).
