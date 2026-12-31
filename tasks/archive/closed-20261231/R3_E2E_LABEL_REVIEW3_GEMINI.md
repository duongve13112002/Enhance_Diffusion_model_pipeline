> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review Report: R3-E2E Label Tooling (Attempt 3)

**Evaluation Context**: Decision 112 Step 5 (Delta Re-Review)  
**Review Target**: R3-E2E offline label page and un-blinding verification tooling (attempt 3)  
**Review Mode**: Static review only  
**Reviewer**: Antigravity (Google DeepMind)  

---

## 1. Files Opened and Examined

In accordance with task instructions, exactly the following files were opened and evaluated:

1. `delta.diff` (Git diff of attempt 3 changes across scripts, tests, and documentation)
2. `R3_E2E_LABEL_REVIEW_SONNET.md` (Round 1 review report containing P2 findings F1–F8 and notes)
3. `generate_label_page.py` (`scripts/r3_e2e/generate_label_page.py`)
4. `unblind_e2e_results.py` (`scripts/r3_e2e/unblind_e2e_results.py`)
5. `README.md` (`scripts/r3_e2e/README.md`)
6. `test_e2e_label_tooling.py` (`tests/unit/test_e2e_label_tooling.py`)
7. `R3_E2E_LABEL_TASK.md` (`tasks/R3_E2E_LABEL_TASK.md`, author handoff)
8. `e2e-label-page-spec-gemini-20261008.md` (`.tmp/pm-input/E2E_LABEL_PAGE_SPEC.md`, page specification)

---

## 2. Verdict

**Verdict**: **PASS**

All 8 blocking P2 findings (F1–F8) from the initial review have been resolved as complete defect classes. The sibling failure modes (duplicates, scope authority, zero denominators, no-op provenance, page version handling, HTML/JS script injection, hotkey modifier leakage, and reference closures) have been comprehensively defended across generator, unblinder, and validation layers. An inspection of the changed lines revealed zero P0–P2 regressions.

---

## 3. Findings Summary (P0–P3)

- **Blocking Findings (P0–P2)**: None.
- **Non-Blocking Findings / Observations (P3)**: See Section 6 (Notes).

---

## 4. Verification and Audit of Findings F1–F8

### F1: Duplicate case rows are accepted and inflate $n$
- **Status**: **Fixed as a class**
- **Citations**:
  - `unblind_e2e_results.py:335-349`: `unique_rows(rows, id_field)` validates that inputs are lists of objects with nonblank ID strings and strictly raises `ValidationError` on any duplicate `cid`.
  - `unblind_e2e_results.py:425-436`: In `verify_evaluation_integrity`, both rater responses and prompt definitions are converted via `unique_rows`. Checks `extras = responses.keys() - prompts.keys()` to fail on unknown case IDs, and checks `responses.keys() != prompts.keys()` to enforce exact bijection.
  - `unblind_e2e_results.py:437-447`: Validates that `ab_assignment` and `no_op` key sets match prompts exactly, and verifies `case_order` contains no duplicates and matches prompt set and length.
  - `unblind_e2e_results.py:493`: `unblind_responses` re-validates `unique_rows(rater_responses, "case_id")`.
  - `unblind_e2e_results.py:537-540`: `compute_protocol_metrics` asserts `unique_rows` on unblinded cases and prompts, failing if case sets differ.
  - `unblind_e2e_results.py:297-308`: In `parse_ratings_file` (CSV), raises `ValidationError` if `req_idx` is already in `requirements_map` for a case, or if case-level ratings (artefacts, usability, preservation, notes) conflict across rows of the same case.
  - `unblind_e2e_results.py:316-320`: `parse_ratings_file` validates that requirement indices for every case form a contiguous sequence starting from 0.
  - `generate_label_page.py:1291-1300`: `generate_label_page` tracks `seen` case IDs and raises `ValueError` on any duplicate `case_id` in `manifest.json`.
- **Sibling forms checked**:
  - Duplicate case IDs in JSON rater exports (`responses` array).
  - Duplicate `(case_id, req_idx)` rows in CSV exports.
  - Inconsistent case-level ratings across multi-row CSV entries for the same prompt.
  - Non-contiguous requirement indices in CSV rows (gaps or negative indices).
  - Unknown / extraneous prompt IDs in exports not in `E2E_PROMPTS.json`.
  - Duplicate case IDs in generator `manifest.json`.
  - Duplicate or omitted IDs in `blinding_key.json` (`case_order`, `ab_assignment`, `no_op`).
  - Duplicate prompt IDs in `prompts_data`.

### F2: Edit-scope is not enforced at join time; preservation denominator is rater-controlled
- **Status**: **Fixed as a class**
- **Citations**:
  - `unblind_e2e_results.py:377-388`: `validate_scope(prompt, preservation, cid)` verifies prompt's `preferred_edit_scope` is `"local"` or `"global"`, verifies preservation enum, and enforces the invariant `(scope == "global") != (preservation == "not_applicable")`.
  - `unblind_e2e_results.py:459`: Called in `verify_evaluation_integrity` for every response row.
  - `unblind_e2e_results.py:553`: Called in `compute_protocol_metrics` for every response row.
  - `unblind_e2e_results.py:572-573, 601-606`: In `compute_protocol_metrics`, `local_edited` strictly filters `edited` using `prompts[c["case_id"]]["preferred_edit_scope"] == "local"`. `R_preserve` denominator and numerator are derived from registered scope, completely ignoring rater-provided scope strings.
  - `generate_label_page.py:1301-1302`: `generate_label_page` requires explicit `"local"` or `"global"` in manifest rows, raising `ValueError` with zero silent defaults.
  - `generate_label_page.py:910-918`: Rating page locks `exterior_preservation` to `not_applicable` and disables all preservation radios for global edits; for local edits, disables the `not_applicable` radio option.
  - `generate_label_page.py:1186-1195`: Hotkey handler guards P/M/C keys with `c.edit_scope !== "global"` and removes the `O` key shortcut.
- **Sibling forms checked**:
  - Rater marking `not_applicable` on local cases in JSON or CSV.
  - Rater marking `preserved`, `mild_drift`, or `corrupted` on global cases in JSON or CSV.
  - Rater export containing modified or spoofed `edit_scope` fields (evaluator binds strictly to ground-truth prompt registry).
  - Manifest rows omitting `edit_scope` or supplying arbitrary strings.
  - UI radio manipulation or hotkey activation bypassing scope invariants.

### F3: Vacuous PASS when a denominator is zero
- **Status**: **Fixed as a class**
- **Citations**:
  - `unblind_e2e_results.py:583-597`: `metric()` helper explicitly checks `if not n`: assigns `rate = None`, `cp_lower_bound_95 = None`, `passed = None`, and `status = "not_evaluable"`.
  - `unblind_e2e_results.py:628-637`: `delta_y` handles `total_cases == 0` with `observed_rate = None`, `passed = None`, `status = "not_evaluable"`, and has no invented target.
  - `unblind_e2e_results.py:693-695, 714-716`: `generate_markdown_report` renders `"n/a (n=0)"` for observed rates, `"n/a (n=0)"` for CP lower bounds, and `"not_evaluable"` for gate status whenever `status == "not_evaluable"`.
  - `unblind_e2e_results.py:727-728`: Markdown attribution policy explicitly declares that every targeted metric must be evaluable to pass and $n=0$ is `not_evaluable` and cannot count as PASS.
- **Sibling forms checked**:
  - `r_repair` with zero defective generation requirements ($N_{\text{defects}} = 0$).
  - `r_preserve` with zero local edited outputs ($N_{\text{local\_edited}} = 0$).
  - `r_noop` with zero clean generation candidates ($N_{\text{clean\_gen}} = 0$).
  - `r_usable_corr` with zero edited outputs ($N_{\text{edited}} = 0$).
  - `delta_y` with zero total cases.
  - Entire dataset empty ($N = 0$).
  - Report rendering ensuring no row shows `100.0%`, `1.0`, or `PASS` when $n = 0$.

### F4: $R_{\text{noop}}$ numerator is inferred from rater labels and undefined hash key names
- **Status**: **Fixed as a class**
- **Citations**:
  - `generate_label_page.py:91-99`: `decode_pixels(path)` decodes images with `ImageOps.exif_transpose`, converts to `RGBA`, and returns metadata-free `Image.frombytes("RGBA", converted.size, converted.tobytes())`.
  - `generate_label_page.py:101-104`: `pixel_hash(image)` binds geometry and RGBA8 bytes: `SHA256("RGBA8:{width}:{height}:" + bytes)`.
  - `generate_label_page.py:1400-1416`: Generator decodes the actual output candidate assets in `assets/`, verifies dimensions and raw byte equality (`gen_pixels.size == corr_pixels.size and gen_pixels.tobytes() == corr_pixels.tobytes()`), and stores `is_noop`, `generation_pixel_sha256`, and `correction_pixel_sha256` in `key["no_op"][cid]`.
  - `unblind_e2e_results.py:390-403`: `validate_noop(evidence, cid)` validates `is_noop` boolean, validates both 64-character lowercase hex sha256 strings, and enforces consistency: `evidence["is_noop"] == (hashes[0] == hashes[1])`.
  - `unblind_e2e_results.py:466, 554`: Enforced in integrity verification, unblinding, and metric computation.
  - `unblind_e2e_results.py:572-579, 625-627`: $R_{\text{noop}}$ evaluates clean generations (artefact `none` and all requirements `satisfied`) strictly against `c["no_op"]["is_noop"]`. All route name checks, manifest hash dictionaries, and rater rating equality heuristics are removed.
- **Sibling forms checked**:
  - Route name guessing (`route_id in ('noop', ...)`).
  - Rater rating equality heuristic (`ratings_gen == ratings_corr and preserved`).
  - Manifest hash dictionary key spellings (`sha256_raw`, `hashes["generation"]`, etc.).
  - EXIF orientation affecting pixel comparison.
  - Geometry-bound pixel hashing preventing buffer collisions across different aspect ratios with identical byte lengths.
  - Alpha transparency changes detected.
  - Legacy keys lacking decoded-pixel evidence rejected at unblinding.
  - Exclusion of pixel no-ops from $N_{\text{edited}}$ in both correction usability and exterior preservation.

### F5: Page version is hardcoded in the unblinder and the key's version is ignored
- **Status**: **Fixed as a class**
- **Citations**:
  - `unblind_e2e_results.py:420-424`: `verify_evaluation_integrity` extracts `version = blinding_key.get("page_version")`, validates nonblank string, and compares `rater_data.get("page_version") != version`.
  - `unblind_e2e_results.py:794`: Parameter `expected_page_version="1.0.0"` removed from `unblind_and_evaluate`.
  - `unblind_e2e_results.py:813, 819`: Key's `page_version` passed to report generator and recorded in unblinded metadata.
  - `generate_label_page.py:705-706`: Generator validates `page_version` is a nonblank string.
  - `generate_label_page.py:708`: Script embeds version via `script_json(page_version)`.
- **Sibling forms checked**:
  - Generator accepting non-default version tags (e.g. `2.3`, `custom-4.2`).
  - Generator rejecting empty or whitespace version strings.
  - Blinding key missing or containing empty page version.
  - Export page version mismatching blinding key version.
  - CLI and API unblinding functioning without hardcoded version strings.

### F6: Markup/script injection from manifest text
- **Status**: **Fixed as a class**
- **Citations**:
  - `generate_label_page.py:107-112`: `script_json(value)` performs JSON serialization and replaces `<`, `>`, `&`, `\u2028`, and `\u2029` with exact unicode escapes (`\u003c`, `\u003e`, `\u0026`, `\u2028`, `\u2029`).
  - `generate_label_page.py:141, 701, 708`: Encodes `evaluation-data` and `PAGE_VERSION` via `script_json`.
  - `generate_label_page.py:812, 816-832`: Reference drawer uses `replaceChildren()`, `createElement`, and `textContent` for `license` and `attribution`.
  - `generate_label_page.py:848, 855-891`: Requirement rows use `replaceChildren()`, `createElement`, and `textContent` for requirements and option captions.
  - `generate_label_page.py:797-798`: Prompt and case ID inserted via `textContent`.
  - `generate_label_page.py:1079, 1103`: CSV client-side export quotes every column and escapes quotes via `replace(/"/g, '""')`, avoiding double-wrapping or unescaped notes.
- **Sibling forms checked**:
  - Early script termination (`</script>`) in prompts, requirements, licenses, or attributions.
  - HTML tag and event-handler injection (`<img src=x onerror=alert(1)>`, `<b>`, etc.) via `innerHTML` (all `innerHTML` assignments removed).
  - ECMAScript line terminator injection (`\u2028`, `\u2029`).
  - Quote or script breakouts in `PAGE_VERSION`.
  - RFC 4180 delimiter escaping in CSV export across all fields.

### F7: Hotkey handler reacts to modifier combinations
- **Status**: **Fixed as a class**
- **Citations**:
  - `generate_label_page.py:1123`: `if (e.ctrlKey || e.altKey || e.metaKey) { return; }` immediately ignores all modifier key combinations.
  - `generate_label_page.py:1124-1128`: Checks `isContentEditable`, ignores `TEXTAREA` and `SELECT`, ignores non-radio `INPUT`, and preserves native button activation for Space and Enter on `BUTTON`.
  - `generate_label_page.py:1157-1166`: Keys 1, 2, 3 only rate when `focusedRequirementIndex !== null`, targeting the focused requirement row for the active candidate.
  - `generate_label_page.py:1186-1195`: Keys P, M, C only apply if `c.edit_scope !== "global"`; key `O` is completely removed from the handler.
  - `generate_label_page.py:1200-1210`: `rememberFocus(event)` updates `focusedRequirementIndex` and `activeToggleCandidate` on `focusin` and `click`.
  - `generate_label_page.py:845`: Resets `focusedRequirementIndex = null` on case navigation.
- **Sibling forms checked**:
  - Modifier combinations: Ctrl+C, Ctrl+A, Ctrl+Y, Ctrl+N, Ctrl+V, Cmd/Meta keys, Alt keys.
  - Radio button clicks retaining hotkey responsiveness (radio inputs excluded from typing input guard).
  - Textarea and text input focus preventing hotkeys while rater types notes or rater ID.
  - Button focus retaining native click activation on Space / Enter.
  - ContentEditable elements guarded.
  - Number keys 1/2/3 no-oping when no requirement row is focused (preventing silent mutation of requirement 0).
  - Candidate pane focus (Candidate A vs Candidate B) properly directing A/S/D and Y/N ratings across toggle and side-by-side views.

### F8: Reference prompt without reference images is generated silently
- **Status**: **Fixed as a class**
- **Citations**:
  - `generate_label_page.py:1313-1322`: Generator asserts `reference_images` is a list, `needs_reference` is boolean, and enforces:
    `if (needs_ref or cid in {f"e2e-{i:03d}" for i in range(41, 51)}) and not refs: raise ValueError(f"Case {cid}: reference images required.")`.
  - `generate_label_page.py:1323-1332`: For every reference image, asserts dict structure, asserts valid path within containment root via `image_path`, enforces `ref["license"] in ("CC0 1.0", "CC-BY-4.0")`, and enforces nonblank string `attribution`.
  - `generate_label_page.py:908`: Passes sanitized reference image metadata into public evaluation payload.
- **Sibling forms checked**:
  - Manifest cases with `needs_reference: true` and empty or missing `reference_images`.
  - Registered concept cases `e2e-041`..`e2e-050` with empty or missing `reference_images`, even if `needs_reference` flag is false or omitted.
  - Reference items with unapproved licenses (anything outside `"CC0 1.0"` or `"CC-BY-4.0"`).
  - Reference items with empty or whitespace-only attribution.
  - Reference items with nonexistent or escaped image file paths.
  - Malformed non-list or non-dict structures in `reference_images`.

---

## 5. Regression Analysis on Changed Lines

A comprehensive static analysis of the modified lines across `generate_label_page.py`, `unblind_e2e_results.py`, `README.md`, and `test_e2e_label_tooling.py` was conducted:

1. **Path Containment and Reparse Points**:
   `validate_path_containment` in both scripts inspects every component in `candidate.parents` and `candidate` via `lstat()`, verifying `stat.S_ISLNK` and Windows `FILE_ATTRIBUTE_REPARSE_POINT` (bit 1024). Output directory and key directory must be disjoint (`output.is_relative_to(keys)` and vice versa). All output writes use exclusive creation modes (`"x"` and `"xb"`).
2. **Deterministic Blinding and Decoded-Pixel Provenance**:
   `rng = random.Random(seed)` deterministically permutes cases and coin-flips candidate assignment. Candidate assets are sanitized and written first, then decoded to verify pixel equality and generate geometry-bound SHA-256 hashes (`RGBA8:{width}:{height}:` prefix).
3. **Statistical Computation**:
   Clopper-Pearson 1-sided 95% lower bounds use standard library `math.lgamma`, continued fractions (modified Lentz method), and 65-iteration bisection. Fractional $k$ uses the continuous beta extension. Denominators of 0 return `None` rates and bounds, reporting `not_evaluable`.
4. **Interface and Contract Closure**:
   `generate_label_page` requires keyword-only `--key-dir` to prevent co-locating the private key with the public evaluation page. `unblind_and_evaluate` removes the hardcoded `1.0.0` version parameter and checks the key's recorded version against rater exports.

**Result**: Zero regressions detected.

---

## 6. Non-Blocking Notes (P3 / Observations)

1. **CSV Export Evaluator Identity**: In `unblind_e2e_results.py:330`, CSV exports parse with `"rater_id": None` because the protocol CSV specification has no rater ID column. In `generate_markdown_report`, this renders as `- **Evaluator**: None`. While fully compliant with the specification, formatting as `- **Evaluator**: (unspecified in CSV)` could improve report readability.
2. **Seed Boundary Invariant**: `MAX_SAFE_SEED = (1 << 53) - 1` ($9,007,199,254,740,991$) is checked via `abs(seed) > MAX_SAFE_SEED`. In JavaScript, `Number.MIN_SAFE_INTEGER` is $-(2^{53} - 1)$, ensuring integer representation in browser JSON exports.
3. **Target CP Omission**: The removal of the hardcoded draft `target_cp` constants from the metric dictionaries and documentation is correct, as the pre-registered protocol judges acceptance on observed rates over the benchmark sample.

---

## 7. What Could Not Be Checked

In strict accordance with the rules for this static review session:
1. **Dynamic Browser Execution**: Rendering, layout, visual WCAG AA color contrast, and live browser event dispatch of `index.html` were not executed under real web browser engines (Chrome, Firefox, Edge).
2. **Model Inference / Live Generation**: No live model weights or image generation/inpainting backends (Qwen-Image-2.1, FLUX.2) were invoked, as the tooling is strictly for offline evaluation and un-blinding.
3. **Linux Host Reparse Semantics**: Commands were not executed on a native Linux filesystem; platform neutrality was verified by inspecting Python `stat.S_ISLNK`, `Pathlib`, and POSIX/Windows path handling.
4. **Runtime Command Execution**: In accordance with the prompt's instruction ("run no commands unless the task says so"), no test commands or shell subprocesses were executed during this static review session.
