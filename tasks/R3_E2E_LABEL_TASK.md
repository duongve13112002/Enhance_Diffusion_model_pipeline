# Handoff: R3-E2E Blind Label Page & Un-Blinding Tooling

**Task Type**: Tier 1 Implementation (Offline Tooling & Verification Join)  
**Documentation Release**: 0.23  
**Implementation Date**: 2026-10-08  
**Primary Sources**:
- `input/E2E_LABEL_PAGE_SPEC.md`
- `input/QUALITY_ACCEPTANCE_PROTOCOL.md` (decisions 185, 186)
- `input/E2E_PROMPTS.json`
- `input/README_E2E_PROMPTS.md`

---

## 1. Delivered Files

All files were written strictly under `out/`:

| File Path | Description |
|---|---|
| [`out/scripts/r3_e2e/generate_label_page.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/scripts/r3_e2e/generate_label_page.py) | Offline single-page HTML generator with Pillow EXIF stripping, anonymous asset copying, deterministic seed permutation, and blinding key manifest generation. |
| [`out/scripts/r3_e2e/unblind_e2e_results.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/scripts/r3_e2e/unblind_e2e_results.py) | Verification join script for rater exports (JSON/CSV) and `blinding_key.json`. Implements gates 1-3, candidate unblinding, exact Clopper-Pearson bounds, and audit reporting. |
| [`out/scripts/r3_e2e/README.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/scripts/r3_e2e/README.md) | Comprehensive CLI usage documentation, manifest schema specifications, UI hotkeys, and metric definitions. |
| [`out/tests/unit/test_e2e_label_tooling.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/tests/unit/test_e2e_label_tooling.py) | Pytest test suite covering all 7 spec acceptance criteria plus path containment and invalid enum refusal, using tiny synthetic images in `tmp_path`. |
| [`out/scripts/r3_e2e/__init__.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/scripts/r3_e2e/__init__.py) | Package initialization marker for `r3_e2e` scripts. |
| [`out/tests/__init__.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/tests/__init__.py) | Package initialization marker for `tests`. |
| [`out/tests/unit/__init__.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/tests/unit/__init__.py) | Package initialization marker for `tests.unit`. |
| [`out/HANDOFF.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/HANDOFF.md) | This handoff report. |

---

## 2. Key Design Choices & PM Guidance Incorporations

1. **Dual Scoring (PM Decision 1)**:
   - Raters evaluate requirement fidelity, artefact severity, and usability independently for **both Candidate A and Candidate B**.
   - This ensures the un-blinding script can blindly compute Generation metrics ($M_{\text{req\_sat}}$, $R_{\text{usable\_gen}}$, $R_{\text{clean\_gen}}$), Correction metrics ($R_{\text{repair}}$, $R_{\text{preserve}}$, $R_{\text{usable\_corr}}$), and End-to-End metrics ($R_{\text{usable\_e2e}}$, $R_{\text{noop}}$, $\Delta Y$) without human rater knowledge of model identity.
2. **Asset Sanitization & Pillow Re-Encoding (PM Decision 2)**:
   - Images are copied into a sibling `assets/` directory as `assets/{blind_id}_a.png` and `assets/{blind_id}_b.png` (and `assets/{blind_id}_ref_{i}.png` for reference concepts).
   - Re-encoded using Pillow `Image.convert()` into clean memory buffers and saved without EXIF or PNG text chunks (`tEXt`, `zTXt`, `iTXt`). Original file names, routes, and model identifiers never appear in HTML or asset paths.
3. **Reference Concept Drawer (PM Decision 3)**:
   - Rendered using `<details class="ref-drawer" open>` for reference cases (`e2e-041..050` / `needs_reference: true`).
   - Open by default, displaying reference image thumbnail, license tag (`CC0 1.0` / `CC-BY-4.0`), and attribution text.
4. **Metric Reporting & Statistical Bounds (Decision 186)**:
   - Decision 186 judges R3 quality on the **observed rate** over the 50 benchmark prompts.
   - Alongside observed rates, exact 1-sided 95% Clopper-Pearson lower bounds ($p_{\text{lower}} = \text{Beta}^{-1}(0.05; k, n - k + 1)$) are computed and reported beside each metric.
   - For zero failures ($k=n$), the exact bound $p_{\text{lower}} = 0.05^{1/n}$ (94.2% for $n=50$; N066 line 105) is evaluated.
5. **Exact Standard-Library Incomplete Beta & Clopper-Pearson**:
   - Implemented in `unblind_e2e_results.py` using pure Python 3.11 (`math.lgamma` + modified Lentz's method for continued fraction + bisection).
   - Requires zero external dependencies (no SciPy/NumPy), ensuring offline execution on CPU within default environments.
6. **Air-Tight Path Containment**:
   - All input paths (manifest, raw images, ratings, prompts, keys) and output paths are validated using `validate_path_containment(path, root_dir)`.
   - Any path attempting to escape `--root-dir` immediately raises `PathContainmentError`.
7. **Zero-Hardcoding**:
   - Manifest path, seed, output directory, root directory, and page version are configurable via CLI arguments across both scripts.
8. **Offline Resilience & LocalStorage Safety**:
   - `localStorage` reads and writes are wrapped in `try/catch`. If blocked by browser `file://` security policy, in-memory state functions seamlessly without exceptions.
   - Evaluation exports support both JSON and CSV schemas.

---

## 3. Acceptance Criteria Coverage

All acceptance tests required by `input/E2E_LABEL_PAGE_SPEC.md` Section 7 and the user prompt are implemented in [`out/tests/unit/test_e2e_label_tooling.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/e2e-label-impl/out/tests/unit/test_e2e_label_tooling.py):

| Acceptance Test | Spec Ref | Assertion & Coverage |
|---|---|---|
| `test_generator_blinding_integrity` | Section 7 line 102 | Verifies generated HTML contains zero occurrences of model names ("qwen", "flux"), route IDs, source paths, or hashes. |
| `test_generator_deterministic_seed` | Section 7 line 103 | Verifies identical seed produces identical HTML markup, case ordering, and A/B coin-flips. |
| `test_generator_offline_assets` | Section 7 line 104 | Regex verifies HTML contains no `http://`, `https://`, Google Fonts, or remote `<script>` tags. |
| `test_generator_reference_cases` | Section 7 line 105 | Verifies exactly cases `e2e-041..050` contain reference drawers with license and attribution. |
| `test_unblind_seed_mismatch_fails` | Section 7 line 106 | Verifies `ValidationError` is raised when rater export seed does not match `blinding_key.json`. |
| `test_unblind_missing_case_fails` | Section 7 line 107 | Verifies `IncompleteEvaluationError` is raised when rater export contains < 50 completed cases. |
| `test_unblind_metric_calculation` | Section 7 line 108 | Verifies mathematical Clopper-Pearson bounds against Protocol Section 3 targets: $k=40, n=50 \implies 68.8\%$; $k=35, n=50 \implies 57.6\%$; $k=50, n=50 \implies 94.2\%$; $k=136, n=160 \implies 79.8\%$; $k=17.5, n=25 \implies 50.8\%$; $k=21.25, n=25 \implies 68.3\%$; $k=22.5, n=25 \implies 75.8\%$. |
| `test_path_containment_violation_fails` | User instruction | Verifies `PathContainmentError` is raised when a path escapes the configured root boundary. |
| `test_unblind_invalid_enum_fails` | User instruction | Verifies `InvalidEnumError` is raised when an unrecognized enum literal is provided in ratings. |
| `test_unblind_csv_export_format` | Supplementary | Verifies parsing and unblinding from CSV rater exports. |
| `test_generator_strips_png_metadata` | Supplementary | Verifies Pillow PNG re-encoding strips custom metadata text chunks and EXIF. |
| `test_unblind_requirement_count_mismatch_fails` | Spec Section 5 Verif 2 | Verifies IncompleteEvaluationError when checkable requirement count mismatches prompt spec. |
| `test_clopper_pearson_validation` | Protocol Section 3 | Verifies ValueError when n <= 0 or k outside [0, n], and verifies boundaries and fractional k. |

---

## 4. Unimplemented Items & Deliberate Scope Boundaries

1. **Head-to-head Live Benchmarking & Model Inference**:
   - Out of scope per `QUALITY_ACCEPTANCE_PROTOCOL.md` Section 6 and AGENTS.md rule 10. The tooling is purely offline evaluation and unblinding join.
2. **Live Test Execution**:
   - Per explicit user constraint ("Do not run anything. ... run no commands unless the task says so"), no commands or test runners were executed during this session.
   - The test suite is fully self-contained using synthetic fixtures in `tmp_path` and ready to be run via `pytest out/tests/unit/test_e2e_label_tooling.py`.

---

## 5. Primary Source Citations & Assumptions Table

| Item | Primary Source / Citation | Status | Notes |
|---|---|---|---|
| Dual Scoring | PM Answer 1; `E2E_LABEL_PAGE_SPEC.md` §8 Q1 | Verified | Rater scores both Candidate A and Candidate B across requirements, artefacts, and usability. |
| Asset Sanitization | PM Answer 2; `E2E_LABEL_PAGE_SPEC.md` §8 Q2; Protocol §5 | Verified | Sibling `assets/` PNGs with Pillow EXIF and metadata stripped, anonymous `{blind_id}_a.png` names. |
| Reference Drawer | PM Answer 3; `E2E_LABEL_PAGE_SPEC.md` §8 Q3; `README_E2E_PROMPTS.md` | Verified | Rendered for `e2e-041..050` with `<details open>` by default. |
| Observed Rate Criteria | Decision 186; Protocol §2 & §3 | Verified | Evaluated on observed rate over N=50 prompts with 95% Clopper-Pearson lower bounds reported. |
| Exact Clopper-Pearson formula | Protocol §3 line 46-47; N066 line 105 | Verified | $p_{\text{lower}} = \text{Beta}^{-1}(0.05; k, n - k + 1)$ with $k=n \implies 0.05^{1/n}$. |
| Zero Failure Bound | Protocol §3 line 47; N066 line 105 | Verified | For $n=50$, $p_{\text{lower}} = 0.05^{1/50} = 94.2\%$. |
| Global edit scope preservation | Protocol §1 line 24; Spec §3 line 40 | Verified | Locked to `not_applicable` when `edit_scope == "global"`. |
| No-Op Identification | Protocol §2 line 41; Spec §1 line 19 | Verified / Handled | Evaluates `route_id in ('noop', 'no_op', 'no-op')` or matching generation/correction hashes in `hidden_arm_identity`. |
| Background Task & Network Invariant | User request | Verified | No subagents, network tools, or shell commands were executed; nothing left running. |

---

## 6. Attempt 2 Fixes & Lint Resolution

Per PM lint and test report (`input/PM_LINT_REPORT.md`) and user instructions, all remaining findings and architectural gaps were addressed:

1. **Line Length Normalization (E501 <= 100 chars)**:
   - In `out/scripts/r3_e2e/generate_label_page.py`: Split long CSS declarations (`font-family`), multiline HTML fieldsets/legends/labels, long JavaScript string concatenations, and CSV header literals to strictly stay within 100 characters.
   - In `out/scripts/r3_e2e/unblind_e2e_results.py`: Wrapped long markdown table headers, pre-registered protocol standard citations, and attribution failure policy strings to <= 100 characters.
   - In `out/tests/unit/test_e2e_label_tooling.py`: Split `pytest.raises` assertion call to <= 100 characters.

2. **Exception Chaining (B904)**:
   - Added explicit `from err` chaining to all `except ValueError` and `except json.JSONDecodeError` blocks in `generate_label_page.py` (line 49) and `unblind_e2e_results.py` (lines 78, 200, 236).

3. **Zip Strictness (B905)**:
   - Added `strict=True` to `zip(gen_reqs, corr_reqs)` in `unblind_e2e_results.py` line 537.

4. **Unused Loop and Unpacked Variables (B007, RUF059, W293)**:
   - Removed unused loop key `cid` in `parse_ratings_file` (`cases_dict.values()`).
   - Removed unused loop key `m_key` in `compute_protocol_metrics` (`metrics.values()`).
   - Replaced unused unpacked variable `unblinded_payload` with `_` in `main()` of `unblind_e2e_results.py`.
   - Removed whitespace from blank line in `generate_label_page.py` (W293).

5. **Dynamic Script Loading in Tests (E402)**:
   - Replaced `sys.path.insert(0, ...)` and late imports in `out/tests/unit/test_e2e_label_tooling.py` with `importlib.util.spec_from_file_location` and `importlib.util.module_from_spec` loading by path, placing all standard library and third-party imports at the module top.

6. **Gap (a) - Spec Section 5 Verification 2 via `prompt_map`**:
   - In `unblind_e2e_results.py`, utilized `prompt_map = {p["id"]: p for p in prompts_data}` in both `verify_evaluation_integrity` and `compute_protocol_metrics` to verify that every prompt from `E2E_PROMPTS.json` is present and that each case's checkable requirement count exactly matches the ground-truth specification.
   - Raises precise `IncompleteEvaluationError` on mismatch with expected and received counts.
   - Added test `test_unblind_requirement_count_mismatch_fails` verifying failure in both `unblind_and_evaluate` and direct `compute_protocol_metrics` calls.

7. **Gap (b) - `clopper_pearson_lower_bound` Validation**:
   - Updated `clopper_pearson_lower_bound` in `unblind_e2e_results.py` to raise `ValueError` when sample size $n \le 0$ or when successes $k$ fall outside $[0, n]$. Fractional $k$ within $[0, n]$ remains fully supported.
   - Added dedicated test `test_clopper_pearson_validation` covering $n \le 0$, $k < 0$, $k > n$, boundaries $k = 0$ and $k = n$, and fractional values.
   - Preserved all mpmath-verified expected bounds in `test_unblind_metric_calculation`.
