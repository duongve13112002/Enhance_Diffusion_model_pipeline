> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Attempt 3 (2026-10-08): tier 2 fixes

Implementation complete; **READY for PM delta review**, CPU/offline scope. Branch
`r3-e2e-label-20261008`, unchanged HEAD `230e799b36dd4142a77dddcbfa28455b7be93b8d`.
Historical claims above are superseded by this section. The task template was
copied and its impact/evidence filled before the first runtime edit; this is its
completed compact form.

### Task brief
- Task/role/model: R3-E2E label fixes, implementer; requested Codex GPT-6.1 Sol,
  high effort, tier 2 after Gemini tier-1 attempts 1-2. No delegation or preloaded skills.
- Objective/acceptance: fix F1-F8 and specified notes as classes, add mixed metric
  regressions, pass focused checks and kill 4-8 copied-tree mutants.
- Scope/output: the five commit paths below; PM files and Git index untouched.
- Constraints: no installs, network/provider/model/GPU calls or browser automation;
  canonical venv read-only, owned scratch, no Git writes.
- Plan executed: read review/spec/corrected protocol/prompts/source/callers/tests;
  validate before joins, correct populations/evidence, harden UI/paths, regressions,
  mutants, single-pass self-review and cleanup. No unresolved product question.

### Configuration impact (pre-code gate)
CLI only: generator manifest, seed, output-dir, new required key-dir, page-version,
root-dir; unblinder ratings, blinding-key, prompts, optional output-json/report,
root-dir. Schema: argparse and function validation; examples: tooling README.
No model/provider/device/resource/concurrency/inference/deadline settings: this is
synchronous offline image/label tooling. No operational configuration files changed.

### Research required before code / Research evidence
| Question | Source/version; read | Finding | Evidence class |
|---|---|---|---|
| Populations, scope, thresholds and partial credit? | `.tmp/pm-input/QUALITY_ACCEPTANCE_PROTOCOL.md` §§1-3 plus final PM correction, 2026-10-08; `E2E_PROMPTS.json`; raw | Partly=0.5; observed targets unchanged; registry owns scope. N_edited excludes pixel no-ops; preservation further excludes global scope per §1; usable correction includes global edits. Delta Y has no target. | documented |
| UI/export/reference requirements? | `.tmp/pm-input/E2E_LABEL_PAGE_SPEC.md` §§1-7 and user triage; raw | Dual scoring, separate key, all references, focused row/pane, safe text; triage supersedes fixed page version and Ctrl+S behavior. | documented |
| Image decoding/metadata APIs? | Canonical installed `PIL/Image.py`, `ImageOps.py`, Pillow 12.3.0; raw/signatures | getdata deprecated for Pillow 14. exif_transpose returns oriented copy by default; convert RGBA + frombytes(size,tobytes()) gives owned metadata-free pixels. Buffers close via contexts. | source-verified |
| Path/JSON/hash APIs? | Python 3.12.10 installed pathlib/stat/json/hashlib; raw lstat source/signatures/constants plus tests | lstat does not follow links; reparse bit 1024; resolve normalizes; exclusive opens refuse overwrite; JSON needs explicit script-character escapes; SHA256 binds geometry and RGBA8 bytes. | source-verified / experiment |
| Numeric seed interoperability? | Node v26.5.0 Number.MAX_SAFE_INTEGER and JSON.parse probe | MAX_SAFE_INTEGER=9007199254740991; JSON.parse('9007199254740993') rounds. Refuse larger absolute seeds before generation/join. | experiment |
| CP computation? | Sonnet review note 3 and PM correction; summary/raw | Reused independently verified algorithm; removed target_cp constants; fractional k is a continuous beta extension, not exact binomial evidence. No repeated derivation. | documented |
| Join/containment sibling risks? | Sonnet review F1-F8/notes; raw; MEMORY.md:375 guidance | Sweep duplicate/unknown rows, wrong containers, CSV widths/indices/metadata, exact roles, links/reparse points and outputs. Current behavior verified locally. | source-verified / experiment |
| Property test environment? | Installed Hypothesis 6.168.3; `tests/conftest.py`; raw | Existing derandomized ci profile; 50 examples each for JSON round-trip and uniqueness; storage redirected under task scratch. | source-verified / experiment |

### Finding dispositions and sibling sweep
| Finding/class | Root cause and disposition | Regression/sibling evidence |
|---|---|---|
| F1 join integrity | Dict overwrite hid duplicate rows; joins consumed raw lists. Reject duplicate/malformed/unknown rows and exact case-set mismatches before joining; validate both candidates before aggregation/zip. | `test_join_refuses_unvalidated_rows`, direct-metrics duplicates, unique-case property; duplicate bad first/last, prompts/order/assignment extras and omissions; CSV duplicate case/requirement, width, index/gap, metadata and case-rating conflicts. |
| F2 scope authority | UI-only scope rule and silent generator local default. Generator requires local/global; evaluator uses registered preferred_edit_scope and refuses incompatible labels. Global is locked to not_applicable; local disables it. | `test_scope_is_registry_owned`, manifest refusals; local N/A and global preserved/mild/corrupted, export scope spoofing; M5. |
| F3 empty evidence | Empty sample defaulted to 1 and PASS. Every n=0 rate/bound/pass flag is null with status not_evaluable; markdown prints n/a (n=0). | Empty clean/no-op, all-defective and empty-data populations; M6. |
| F4 no-op provenance | Route/hash-name/rater-equality guesses. Key alone holds decoded-pixel equality and both geometry-bound pixel hashes from actual sanitized source/correction assets; evaluator requires internally consistent evidence. | Equal RGB/RGBA pixels despite metadata/encoding differences; equal-length reshaped buffers; changed alpha; false noop route; identical ratings with different pixels; missing/bad/inconsistent key hashes; M8. |
| F5 ignored version | Evaluator hardcoded 1.0.0. Nonblank key version must equal export; no evaluator version default. | Nondefault 2.3 successful join; mismatched/blank/missing key versions; CLI custom-4.2. |
| F6 HTML injection | JSON could terminate script and data entered innerHTML. Escape <, >, &, U+2028/2029 for all script JSON, including version; DOM textContent/createElement only. | Script terminator, quotes, backslash, separators, reference attribution and requirement text; property round-trip; M7; node syntax. CSV quotes every field without double-quoting notes. |
| F7 keyboard input | Modifiers changed labels; all input focus disabled keys; requirement zero was hardcoded. Ignore Ctrl/Alt/Meta and typing controls; retain radio/button letter keys, native button activation, and row/pane click/focus context; clear stale rows. | Python source regression; Node CPU handler double: 30 modified shortcuts, 5 typing controls, row 2/Candidate B, radio click/focus, button focus, stale-row clearing, local O refusal. Browser not run. |
| F8 reference closure | Missing refs silently hid drawer. Refuse needs_reference or registered 041-050 with no refs; require usable path, approved license and nonblank credit. | Empty references with true or missing flag, malformed path/license/credit; generated metadata-free assets verified. |

Other requested notes: target_cp removed; R_usable_corr uses all pixel-edited
outputs; preservation uses edited local outputs; no Delta Y target; key/public
directories disjoint and create-only; component checks cover output/assets/key/
input/root junctions; README commands/schema/input locations corrected; getdata
removed and EXIF orientation applied. Invalid A/B roles and hidden-identity maps
fail cleanly; CSV identity is null because the protocol has no rater-ID column.
The source of seed rounding is documented as a protocol bound, not a deployment
choice. Badge color darkened and dynamic requirement groups use fieldsets/legends.

### Configuration audit
README documents every row. Paths have no fallback and are contained, component-
checked and validated before writes. `None` means optional output omitted only.

| Value/configuration path | Validation | Example/profile | Override/refusal evidence | Literal class |
|---|---|---|---|---|
| generator --manifest / manifest_path | Existing JSON file, nonempty rows, unique ids, required fields; root/link checks | README generator command/schema | CLI custom manifest; manifest/refusal and narrow-root tests | configurable |
| --seed / seed | Exact int, not bool; absolute <= 2**53-1; join equality | README --seed 20261008 | CLI 876, seeds 17/876 change order and assignment; abc/bool/±2**53/mismatch refused | configurable; safe integer limit protocol-bound |
| --output-dir / output_dir | Contained public directory; exclusive output files; no links/junctions | README public directory | CLI custom public; outside-root, output/assets junction and overwrite tests | configurable |
| --key-dir / key_dir | Required, contained and disjoint from public output (neither contains other); exclusive key | README private directory | CLI custom key; separate directory assertion; same/outside/junction/overwrite refused | configurable |
| --page-version / page_version | Nonblank string, safe JSON; export equals key | README 1.0.0 default | API 2.3/CLI custom-4.2; blank/missing/mismatch refused | configurable |
| generator/evaluator --root-dir / root_dir | Existing directory; no component links; containment after resolution | README '.' default | Synthetic/narrow roots; blank/outside/input and root junction refusal | configurable |
| evaluator --ratings / ratings_path | Contained file; JSON/CSV row/schema validation | README ratings.json | Custom export and override-ratings; outside-root path refusal; CSV faults | configurable |
| --blinding-key / blinding_key_path | Contained file; seed/version/roles/ids/pixel evidence validated | README private/blinding_key.json | override-key path; outside-root, malformed key/roles/evidence refusal | configurable |
| --prompts / prompts_path | Contained file; registered unique ids/requirements/scope | README supplied .tmp/pm-input/E2E_PROMPTS.json | override-prompts path; outside-root and duplicate/scope refusal | configurable |
| --output-json / output_json_path | Optional contained, absent and distinct path | README unblinded.json | override-results output verified; outside/existing/same-path refusal | configurable |
| --output-report / output_report_path | Optional contained, absent and distinct path | README report.md | override-report content verified; outside/existing/same-path refusal | configurable |
| Labels, targets, 0.5 credit, alpha .05, RGBA8/hash schema, anonymous names, safe JSON characters, reference ids/licenses, CSV columns/hotkeys | Fixed by protocol/triage and image-byte contract | README metrics/schema/keys | Mixed metrics, enum/scope/ref/key/HTML/hotkey tests; M1-M8 | protocol-bound |
| Create-only/disjoint outputs; containment/link refusal; closed image/stream lifetimes | Safety invariants, never user resource choices | README commands/refusals | Override/path/junction/metadata tests | safety-bound |
| Beta iteration/tolerance/bisection constants (unchanged), SHA256 length, CSS/DOM literals | Numerical algorithm or presentation/wire constants; no operational resource choices | Existing CP research / README | Existing CP boundary/fractional tests; syntax/text/hotkey checks | protocol-bound |
| Tiny images, fixture dates/hashes/seeds, mutation/probe timeouts and Hypothesis examples | Labelled synthetic verification only | Test module | 85 full + 7 focused delta executions | test-only |

No artifact-bound operational literals or remaining defect-class settings in the
changed paths. No untested material deployment defaults added.

### Checks and exact commands
Canonical interpreter `$py = D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`;
`$wt = D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-label`.
Set PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONFAULTHANDLER=1,
PYTHONPATH=$wt/src (forward slashes), TEMP/TMP=$wt/.tmp/labelfix3,
HYPOTHESIS_STORAGE_DIRECTORY=$wt/.tmp/labelfix3/hypothesis. Interpreter/pip verified
(pip 25.0.1); parent and CLI/copied-tree child imports assert image_correction origin.
One worker; no xdist or detached commands.

| Command/check | Result / evidence class |
|---|---|
| `$py -X faulthandler -m pytest tests/unit/test_e2e_label_tooling.py -o pythonpath=$wt/src --basetemp=.tmp/labelfix3/pytest-final -p no:cacheprovider -q` | 85 passed in 40.29s; CPU synthetic unit/property/contract |
| Same file with `-k 'hotkey_guards or hidden_identity_malformed'`, basetemp pytest-delta | 3 passed, 84 deselected in 4.48s; final self-review delta |
| Same file with `-k seed_and_root_overrides`, basetemp pytest-config-delta | 1 passed, 87 deselected in 3.42s; configuration delta |
| Same file with `-k seed_identity_refusal`, basetemp pytest-seed-delta | 3 passed, 88 deselected in 4.85s; interoperability delta |
| `$py -m ruff check scripts/r3_e2e/generate_label_page.py scripts/r3_e2e/unblind_e2e_results.py tests/unit/test_e2e_label_tooling.py` | Exit 0; `All checks passed!` |
| `$py -m ruff format --check scripts/r3_e2e/generate_label_page.py scripts/r3_e2e/unblind_e2e_results.py tests/unit/test_e2e_label_tooling.py` | Exit 0; exact final output: `3 files already formatted` |
| `$py -m flake8` with the same three Python paths | Exit 0; no output |
| `node --check .tmp/labelfix3/page.js`; `node .tmp/labelfix3/js_probe.cjs` | Exit 0; static syntax and labelled CPU JS event-handler double |
| Copied-tree baseline, same pytest runner with copied-src origin assertion and -k risk selection | 25 passed, 60 deselected in 13.24s; `mutant-baseline.log` |
| Targeted copied-tree mutants | 8/8 killed; `mutants.json` below |
| `git diff --check`; diff/status inspection | Clean final whitespace; exactly five intended paths; no Git writes |

The first full run during implementation had 66 passing tests. The later 85-case
run covers the completed main fixes; seven final delta executions cover the changed
keyboard/key-container logic and added configuration cases (91 cases currently
collected). No failures/crashes/hangs were ignored. A JS probe initially failed due
to its closest() double matching every selector; corrected double passed. A final
docstring edit restored Windows CRLF, causing `3 files would be reformatted`; ruff
format restored LF and the final exact check above passed. No code behavior changed
in that formatting correction.

### Mutants (copied tree only)
Scratch source: `<worktree>/.tmp/labelfix3/src-copy`, minimal copied package init for
origin checks, copied scripts/tests/conftest and config. Canonical Python; child
PYTHONPATH and pytest pythonpath both set to the copied src; faulthandler enabled.
Each mutation replaced one changed target and ran only its named -k selection with
its own project-local basetemp; originals restored in finally. No tracked mutation.

| Id / changed target | Focused selection | Outcome |
|---|---|---|
| M1 partial 0.5 -> 1.0 (Sonnet survivor) | mixed_protocol_metrics | killed |
| M2 repair != satisfied -> == (Sonnet survivor) | mixed_protocol_metrics | killed |
| M3 preservation denominator local -> preserved only (Sonnet survivor class) | mixed_protocol_metrics | killed |
| M4 bypass duplicate rejection | join_refuses_unvalidated_rows and duplicate | killed (4 failures) |
| M5 bypass registry scope check | scope_is_registry_owned | killed (4 failures) |
| M6 empty observed rate -> 1.0 | empty_denominators | killed (3 failures) |
| M7 remove script-character escaping | html_data_is_safe_literal_text | killed |
| M8 force pixel no-op true | noop_uses_decoded_pixels_and_geometry | killed |

Small retained reports: `.tmp/labelfix3/mutants.json`, `mutant-baseline.log`,
`checks.txt` (includes the handler probe source); all source copies,
pytest trees, generated assets, executables' inputs and other scratch removed.
Space reclaimed is recorded in checks.txt. Unowned caches and PM inputs retained.

### Self-review / not_run
Self-review covered: all eight findings and note acceptance criteria; configuration
and literal inventory; both A/B directions and every metric on asymmetric labels;
empty samples; path/output and metadata closure; escaping/CSV/shortcuts; image and
file lifetimes; docs and exact Git scope. No blocking defect found in this pass.
The authoritative scope is offline CPU tooling, not model quality or performance.

not_run: browser automation/manual rendering and visual WCAG audit (brief forbids
browser automation); Linux execution, GPU/model/provider/quality/performance tests
(outside scope/unavailable); full repository suite and CI (PM-owned); mypy (configured
scope is src/image_correction, unchanged); independent review (PM next); additional
mutants and repetitions of the 8 unchanged mutation targets after documentation,
keyboard/key-map and seed delta (no changed mutant logic); repeated full file after
final narrow delta (single-pass/delta policy; all changed behavior checked above).

### One commit: exact paths
1. `scripts/r3_e2e/generate_label_page.py`
2. `scripts/r3_e2e/unblind_e2e_results.py`
3. `scripts/r3_e2e/README.md`
4. `tests/unit/test_e2e_label_tooling.py`
5. `tasks/R3_E2E_LABEL_TASK.md`

### Handoff
- **Current status:** REVIEWING; implementation complete, ready for PM delta review;
  five unstaged paths, no commit/push, branch/HEAD unchanged.
- **What was already done:** F1-F8 and specified notes fixed as classes; research,
  configuration audit, all focused verification, eight killed mutants and self-review.
- **What the next agent must do:** inspect only this delta and cited evidence; PM
  stages/commits these five paths after acceptance. Regenerate old pixel-less keys.
- **What must not be repeated:** independent CP derivation, old model/quality runs,
  full repo suite in worktree, unchanged mutation targets, or any prior Git work.
