> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PRES-REPORT task file (attempt 1, `sonnet-presreport`)

Status: attempt 1 complete after PM turn 2 (Blocker resolved by PM decision; pre-registration hash check added); ready for review. Requirements R-059, R-060 (related R-024..R-028, R-058, R-072). Decisions 169b, 184, 264. High risk (false pass, evidence binding). No `gate` profile exists; the label round is `not_run`.

## Blocker (evidence-hashed manifests): RESOLVED in turn 2 by PM decision 1 (pending user review)

Original finding, kept for provenance; the two file names were added to the manifest tuples listed under "Stale reports per scope" and `test_evidence_hash_scopes.py` gives 82 passed.

- `tests/unit/test_evidence_hash_scopes.py::test_top_scope_equals_full_project_import_closure` (5 params) and `::test_closure_equality_rejects_mutated_manifest` (10 params) fail: the import closure of five top scopes now reaches `preservation_metric.py` and `preservation_calibration.py` (through `config.py`, `technical_verifier.py` and `correction_composition.py`), but the manifests do not list them.
- Manifests that need the two new file names: `gemini_reference_smoke.IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`, `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES`; the bound base/service scopes in `BOUND_SCOPES` (qwen-base, qwen-service, flux-base and the others there) may follow from them.
- Stale reports: every qualification/smoke report that binds the implementation digest of those five scopes. Their digests already change because `config.py`, `technical_verifier.py` and `correction_composition.py` are in the closure and their bytes changed; adding two file names changes them again. The inventory method is in `tasks/R2_STALE_EVIDENCE_INVENTORY.md`; I did not open `runs/` or any report.
- I did not edit any manifest and did not hide the new modules from the closure (that would defeat the test). The PM decides whether to add the two names (and requalify) or to accept a different split.

## Result

- Metric `aligned_tiled_residual_v1` (PM decision 1: N066 rank 1) in `report` mode on the RAW candidate, never the composited final. Every failure path gives an explicit non-pass state; the report fields are named `diagnostic_uncalibrated` / `not_applicable` / `unverifiable` and can never read as a pass while uncalibrated.
- Calibration-manifest schema, validation and gate precondition (exact one-sided Clopper-Pearson bound on the miss rate of bad evaluation rows). `gate` refuses to load without a manifest whose sha256, route id, metric id, implementation version and parameter digest match the config.
- CPU label-round kit plus CLI: selects rows per route from run-evidence indexes, writes a blind sheet and a hidden key, builds a manifest only from a user-filled sheet. No labels are fabricated.
- The hidden `"gate"` default of the request dataclass is removed (`outside_support_mode` is required); the legacy gate (no metric binding) is the unchanged zero-tolerance ratio check, still used by `_verify_composite_final`.
- Draft pre-registration `docs/note/N082-preservation-metric-preregistration.md` (status "draft, pending user approval"; nothing in code treats it as approved).

## Research evidence

| Source and version | Raw/summary | Finding | Class |
|---|---|---|---|
| `docs/note/N066-automatic-preservation-metrics.md` | summary (repo note) | Rank 1 = alignment-normalised tiled residual; CPU, no model download | documented (project note) |
| Decisions 169b / 184 / 198a / 264 in `tasks/DECISIONS_INDEX.md` | raw | perception-oriented, pre-registered metric; `off`/`report`/`gate`; ~30 bad rows per route; 95% one-sided CP bound style | documented |
| Clopper-Pearson exact interval (standard definition) | formula | 30 zero-miss rows give 9.5% upper bound, 59 give about 4.95%; implemented by bisection on the binomial CDF | experiment (`test_preservation_calibration.py` known values) |
| CIE 1976 L*a*b* / delta E76 | formula | sRGB to Lab (D65), Euclidean difference; L* gradient for structure | documented; checked by synthetic tests |
| numpy 2.5.3, Pillow 12.3.0, pydantic 2.13.5, hypothesis 6.168.3 (project `.venv`, Python 3.12.10) | code inspection and run | `Field(exclude_if=...)` omits the optional blocks from dumps (golden digests unchanged); numpy is in `requirements-dev.txt` only | experiment |
| Probes on synthetic rasters (scratch, deleted) | raw output | phase correlation gave a false zero-lag peak, so masked NCC; colour change steered shifts, so colour fit comes first; JPEG q75 on a saturated random field flags many tiles at dE 2.3, so thresholds are a calibration output | experiment |

## Pre-mortem rows

Accepted and tracked as tests (file in brackets): MS-01 report never alters the outcome [integration]; MS-02, CL-02, CL-03 gate refused without a matching manifest [calibration, config]; MS-03, FP-04 fail closed on error and non-finite values [metric, integration]; MS-04 missing mode refused [integration, config]; MS-05 `off` computes nothing [integration]; FP-01 raw candidate measured, final carries no metric [composite_pipeline]; FP-03 8x8 patch flagged [metric]; FP-05, FP-06 empty mask and empty exterior non-pass [metric]; FF-01 shifts [metric]; FF-02 JPEG [metric]; FF-03 mode mismatch [metric, integration]; FF-04 global edit `not_applicable` [metric, label kit]; CL-01 splits share no source [calibration, label kit]; CL-04 synthetic or unlabelled rows refused [calibration, label kit]; CF-01..03 override and refusal rows [config, metric, label kit]; ER-01 labelled uncalibrated [metric]; ER-03 hash binding [metric, label kit]; LP-02 thread safety [metric]; LP-01, LP-03 CPU numpy only, no OS-specific code (no test needed beyond the platform-neutral suite).

Rejected with evidence: FP-02 (a dilated or downscaled route measured against the exact mask it sent). Decisions 30/35 define the raw candidate check against the sent mask; mitigated by `exterior_margin_px` and recording the mask sha256.

ER-02 (`NEEDS_REVIEW` to `completed_unverified`): owned by R3-AUTO-MODE; existing coverage `tests/unit/test_semantic_default_a2.py::test_a2_coordinator_table_both_modes` (technical review gives `needs_review`/non-pass). The gate maps unverifiable to `NEEDS_REVIEW`, so it inherits that mapping.

## Design

- `preservation_metric.py`: exterior halo erosion, masked NCC registration plus trimmed second pass, edge-clamped translate, colour gain/offset fit, local tile shift search, Lab delta E76 plus L* gradient residual per tile, flagged-tile ratio to PASS/REVIEW/REJECT by the configured band. Lazy numpy import.
- States: `diagnostic_uncalibrated` (report), `not_applicable`, `unverifiable`, `within_calibrated_bounds`, `needs_review_calibrated`, `exceeds_calibrated_bounds` (gate only). A model validator rejects contradictory report fields.
- `technical_verifier.py`: `outside_support_mode` required; report mode records the metric without touching the outcome; gate with a binding maps within to PASSED, review and unverifiable to UNVERIFIABLE plus `NEEDS_REVIEW`, exceeds to FAILED plus `NOT_COMPLETED`, not_applicable to NOT_APPLICABLE. The check id set is unchanged.
- `config.py`: optional `preservation_metric` block per route (omitted from dumps while absent, so `runtime_config_sha256` and the nine golden digests are unchanged). Gate requires the block plus `calibration` and is verified in `resolve_runtime_settings` (numpy present, manifest path inside `configs`/`runs`, `load_manifest`, `validate_gate_precondition`).
- Consumer sweep (R3 bug-class discipline): `result_gate.py`, `candidate_coordinator.py` (1817 check-id set), `correction_pipeline.py` read only `checks`/`outcome`; `automatic_review.py` and `visual_composition.py` do not read the technical report (the `preservation` wording in `automatic_review.py` is the VLM preservation goal, unrelated). None reads `preservation_report`, so the new optional field cannot be read as a pass. Callers of the verifier request: `correction_composition.py` (raw request carries the binding; composite final stays legacy), two test helpers (now pass the mode explicitly).

## Configuration impact

| Setting family | Where | Default | Validation | Example/profile | Test |
|---|---|---|---|---|---|
| Metric id | `technical_verification.<route>.preservation_metric.metric_id` | none (required) | only `aligned_tiled_residual_v1`; others refused as unsupported | `docs/examples/preservation-metric.example.yaml` | metric, config |
| Tile, margin, registration, local shift, colour fit, thresholds, decision band (15 keys) | same block | none (all required) | bounded fields, band order | same example | override and refusal tests for each key |
| `outside_support_mode` | existing per-route key | none (dataclass default `"gate"` removed) | `off`/`report`/`gate` | tracked profiles unchanged | missing-mode, binding-rule tests |
| Calibration manifest path, sha256, max miss-rate bound, confidence | block `calibration` (gate only) | none | project-contained, digest/route/metric/parameter match, bound check | commented gate block in the example | gate precondition and config refusal tests |
| Fragment example location | `docs/examples/preservation-metric.example.yaml` (outside `configs/`, whose YAML files are all loaded as full profiles by existing tests) | n/a | validated by the config test | itself | `test_preservation_config.py` |
| Label round: index paths, rows, evaluation fraction, seed, confidence, protocol id, image bounds, output dir | `configs/preservation-label-round.example.json` | none | pydantic, project containment, runs-only evidence | that example | label-kit tests |
| numpy | runtime dependency | none | `find_spec` at load when the block is configured | n/a | missing-numpy test |

Process slip: `preservation_metric.py` was first drafted before this table was written. No other runtime file was edited at that time.

## Configuration audit (literal classes)

| Literal | Class |
|---|---|
| `aligned_tiled_residual_v1`, implementation version "1" | artifact-bound |
| Legacy gate zero-tolerance ratio check without a binding | safety-bound |
| Sheet column order, `SHEET_COLUMNS` | protocol-bound |
| `MAX_MANIFEST_BYTES`, `MAX_INDEX_BYTES`, `MAX_SHEET_BYTES`, `MAX_INDEX_RECORDS` | protocol-bound (parser limits) |
| Approved directories `configs`/`runs`/`.tmp`, evidence `runs` only | safety-bound |
| Clopper-Pearson bisection steps, ulp tolerance on the recomputed bound | protocol-bound (numerics) |
| Label values `good`/`bad`, `user_label`, `real_editor_output` | protocol-bound |
| sRGB to XYZ matrix, D65 white point, CIELAB constants | artifact-bound (CIE/sRGB standards) |
| Test starting values for thresholds and band | test-only (the example thresholds are starting values, not fitted) |
| Defect literals | none found |

## Tests (all green, `test_slot.py`, `-n 2`)

- New: `test_preservation_metric.py` 60, `test_preservation_calibration.py` 40, `test_preservation_verifier_integration.py` 18, `test_preservation_config.py` 89, `test_preservation_label_kit.py` 53 (Hypothesis properties: translation tolerated and inverted exterior tile flagged in the metric file; bound monotone in misses and trials, and the manifest validator, in the calibration file).
- Edited: `test_composite_pipeline.py` (27, `profile=` parameter plus FP-01 test), `test_technical_verifier.py`, `test_result_gate.py` (explicit mode).
- Regression of existing tests touching the changed modules (58 files, run in two parts): 5909 passed, 15 failed, all in `tests/unit/test_evidence_hash_scopes.py` (turn 1; the 15 are fixed by the turn-2 manifest edit, rerun: 82 passed). A third failure group (`test_missing_object_placement.py`, 2 tests: the `configs/**/*.yaml` glob treats every YAML as a full profile) was caused by my fragment example and is fixed: it now lives at `docs/examples/preservation-metric.example.yaml` (120 passed on rerun of both files' relevant tests). One earlier 10-minute background run was stopped by its time limit at 89% and was replaced by the two runs above.
- Checks run once on changed files: `ruff check` "All checks passed!"; `ruff format --check` "15 files already formatted"; `flake8` no output; `mypy` (project scope `src/image_correction`) "Success: no issues found in 256 source files". The test files are outside the project mypy scope and were not type-checked clean (`test_preservation_config.py` imports a sibling test module by bare name, which mypy cannot resolve; two `no-any-return` notes there; the pre-existing `Visual` arg-type notes in `test_composite_pipeline.py`).

## Mutants (scratch copy, focused tests only, `-n 2`): 11 run, 11 killed

M1 `gate_decision` pass boundary `<`; M2 Clopper-Pearson bisection direction; M3 precondition bound exclusive; M4 split-disjointness disabled; M5 manifest digest check disabled; M6 verifier ignores gate outcome; M7 exceeds state maps to PASSED; M8 empty exterior no longer `not_applicable`; M9 config gate precondition skipped; M10 label-kit hash recheck disabled; M11 unmeasurable label-kit row becomes PASS. Survivors: none.

## not_run

- The label round itself (needs the user's labels and real editor outputs), calibration fit, any `gate` profile, and any live editor run.
- Full suite and GitHub Actions (PM, canonical Ubuntu CI).
- Windows-specific run (no OS-specific code was added; platform-neutral by construction, not tested on Linux here).

## Open items for the PM

1. numpy is now in `requirements.txt` (turn 2, PM decision 2). `requirements.lock` has no numpy entry and was not hand-edited: lock-refresh item (regenerate from `requirements-dev.txt`).
2. No profile switched to `gate`; example thresholds are starting values.
3. `pre_registration_sha256` is now verified against `pre_registration_path` at config load (gate) and in the label kit (turn 2, PM decision 3). N082 is still a draft, so the example label-round config keeps the placeholder zero hash, which is refused on use.
4. A full-canvas local support gives `not_applicable` and leaves the technical outcome unchanged (same as the legacy ratio-0 behaviour).
5. N082 has three open questions for the user; docs other than N082 and its index row are not updated (docs once at acceptance: README, `docs/`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`).
6. Evidence-hashed source files changed in turn 2 (scope manifests only); stale reports are listed below. Golden profile digests (`runtime_config_sha256`, nine tracked profiles) are unchanged.

## Handoff

- **Current status:** attempt 1 complete after turn 2: manifests extended, numpy declared, pre-registration hash verified at gate load and in the label kit; tests, lint, types and mutants done; ready for review (two reviewers, high risk). Not committed (the PM commits).
- **What was already done:** all five scope items; changed files: `src/image_correction/{preservation_metric,preservation_calibration,preservation_label_kit,technical_verifier,correction_composition,config}.py`, `scripts/preservation_label_round.py`, `docs/examples/preservation-metric.example.yaml`, `configs/preservation-label-round.example.json`, `docs/note/N082-...md` plus its index row, five new test files, three edited test files.
- **What the next agent must do:** review the delta (high risk: two reviewers); PM refreshes `requirements.lock` from `requirements-dev.txt`, regenerates the stale reports below once in the GPU requalification window, resolves the open items above, and decides when the user label round runs; R3-AUTO-MODE owns the `completed_unverified` mapping.
- **What must not be repeated:** do not re-probe the raster recipe; do not edit the tracked profile YAMLs (nine digest pins), report digests or `runs/` files; do not treat the draft pre-registration as approved; do not add synthetic rows to a calibration manifest; do not rerun the 82-test scope check unless a closure changes.

## Turn 2 results

Stale reports per scope (from `tasks/R2_STALE_EVIDENCE_INVENTORY.md` report kinds; `runs/` was not opened and no digest was edited or re-pinned). Each scope's implementation digest changes because its manifest gained two file names and `config.py`, `technical_verifier.py`, `correction_composition.py` bytes changed:

| Scope (manifest tuple) | Stale report kinds |
|---|---|
| gemini-reference (`gemini_reference_smoke.IMPLEMENTATION_FILES`) | Gemini reference smoke reports; tracked configs bind none (`gemini_reference_evidence_path: null`), so no profile load is affected |
| flux-http (`flux2_private_http.IMPLEMENTATION_FILES`) | `flux2-http-qualification.json` (FLUX private HTTP) |
| qwen-http (`qwen21_qualification.HTTP_IMPLEMENTATION_FILES`) | `qwen21-http-qualification.json` (Qwen private HTTP) |
| served micro-batch (`images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`) | Images Edit served/capability reports `images-edit-capability.json` for the SDXL, FLUX and Qwen 1536x1024 routes |
| served capacity-one (`CAPACITY_ONE_IMPLEMENTATION_FILES`, inherits the tuple above) | Images Edit capability report of the Qwen 2048 route |

They were already stale before this change (R2 inventory: 71 composition failures); regeneration is one pass in the GPU requalification window with the planner, knowledge and AUTO-ADD changes. The base/service tuples (`BASE_`/`SERVICE_IMPLEMENTATION_FILES`, FLUX base/service) were not touched.

- Ordering slip (PM decision 4, pending user review): `preservation_metric.py` was drafted before the Configuration impact table, and the `pre_registration_path` design was first described before its code. The turn-2 impact table above was written before the edit; audit rows are complete below.
- PM decisions pending user review: (1) manifests, (2) numpy runtime pin `numpy==2.5.3` in `requirements.txt` (moved out of `requirements-dev.txt`, which includes it), (3) fail-closed pre-registration check, (4) ordering slip.
- Added: `verify_pre_registration` and `MAX_PRE_REGISTRATION_BYTES` (`preservation_calibration.py`); required `pre_registration_path` in the gate `calibration` block (`config.py`, checked in `_verify_preservation_metrics` after the manifest loads, approved directories `docs`/`configs`/`runs`, must exist) and in `LabelRoundConfig` (checked in `write_sheet` and `build_manifest_from_sheet`). Report mode needs no file.
- Tests (turn 2, one run on the same bytes): `test_preservation_{calibration,config,label_kit,metric,verifier_integration}`, `test_requirement_pins`, `test_vast_kit`, `test_wp12c_docker_compose`, `test_evidence_hash_scopes`: 448 passed; `test_missing_object_placement.py -k "placeholder or config"`: 39 passed. New failure-path tests: missing key, missing file, changed file, outside-root and unapproved-directory paths, oversize, override with a different file, directory instead of file, report mode without file, label kit (changed after sheet, missing, placeholder hash, outside path, required key).
- Checks once: `ruff check` "All checks passed!"; `ruff format --check` "11 files already formatted"; `flake8` no output; `mypy` "Success: no issues found in 256 source files".
- Mutants (scratch copy, focused tests, all killed): MP1 hash comparison disabled (`test_pre_registration_check_refuses_a_changed_file`); MP2 config skips the check (`test_gate_is_refused_when_the_pre_registration_file_changed`); MP3 containment widened (`...must_stay_in_the_approved_project_directories[models/pre.md]`).

Turn 2 Configuration audit rows:

| Item | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Gate pre-registration file | `...preservation_metric.calibration.pre_registration_path` | required, 1-512 chars, contained, exists, sha256 equals manifest binding | commented gate block in the example | all failure paths plus override test | configurable |
| Label-round pre-registration file | `LabelRoundConfig.pre_registration_path` | same check in both entry points | `configs/preservation-label-round.example.json` | label-kit tests | configurable |
| `MAX_PRE_REGISTRATION_BYTES` (1 MiB) | source constant | size check before read | n/a | oversize tests | protocol-bound (parser limit) |
| Pre-registration directories `docs`/`configs`/`runs` | source constants | `ProjectPaths.resolve` containment | n/a | unapproved and outside-root tests | safety-bound |
| numpy pin | `requirements.txt` | `test_requirement_pins.py` | n/a | pin test | artifact-bound |

not_run (turn 2): full suite and GitHub Actions (PM), `requirements.lock` regeneration (PM), stale-report regeneration (GPU window), Windows/Linux split run.

## Turn 2 progress note (PM decisions: manifests, numpy, pre-registration hash, ordering slip)

- PM decisions pending user review (recorded per the PM answer): (1) add `preservation_metric.py` and `preservation_calibration.py` to the five scope manifests, no report/`runs/` edits, bound reports regenerate once in the GPU requalification window; (2) numpy declared as a runtime dependency with the existing `numpy==2.5.3` pin; the lock is not hand-edited; (3) `gate` verifies `pre_registration_sha256` against a project-contained pre-registration file at config load, fail closed; (4) ordering slip stays noted, audit rows complete.
- Manifests live in `gemini_reference_smoke.py:179`, `flux2_private_http.py:155`, `qwen21_qualification.py:272` (HTTP) and `images_edit_served_evidence.py:156/377`. numpy is in `requirements-dev.txt` only.
- Next: Configuration impact for the new hash check, implement, tests, mutants (2-3), re-run `test_evidence_hash_scopes.py`, lint/types once, final report.

### Turn 2 Configuration impact (written before the runtime edit)

| Setting | Where | Default | Validation | Example | Test |
|---|---|---|---|---|---|
| Pre-registration file for `gate` | `preservation_metric.calibration.pre_registration_path` (new required key) | none | project-relative, contained under `docs`/`configs`/`runs`, must exist, size-bounded, sha256 must equal the manifest's `pre_registration_sha256`; failure is a load error | commented gate block of `docs/examples/preservation-metric.example.yaml` | missing key, missing file, outside-root path, mismatch, oversize, override with a different file |
| Pre-registration file for the label round | `LabelRoundConfig.pre_registration_path` (new required key) | none | same check in `write_sheet` and `build_manifest_from_sheet` (sibling form of the same false-binding risk) | `configs/preservation-label-round.example.json` | missing file, mismatch, placeholder hash refused |
| numpy | `requirements.txt` (`numpy==2.5.3`, moved out of `requirements-dev.txt`) | n/a | `test_requirement_pins.py` | n/a | pin test |
| Scope manifests | four tuples in `gemini_reference_smoke.py`, `flux2_private_http.py`, `qwen21_qualification.py`, `images_edit_served_evidence.py` (capacity-one inherits the micro-batch tuple) | n/a | `test_evidence_hash_scopes.py` closure equality | n/a | 82 passed |

## Attempt 2 (`sonnet-presreport2`): progress note (in progress)

Decisions: label key binds metric id/version, parameters digest, pre-registration digest, blanked-sheet digest, per-row source/candidate/mask hashes + decision; build refuses any difference (no recompute: float output can differ across platforms, so digest equality is the exact check). Unmeasurable rows are skipped at sheet selection (listed in the key as `excluded_rows`) and refused at build. `EMPTY_EXTERIOR` now `unverifiable` (only `global_edit` is `not_applicable`); new codes `exterior_removed_by_margin`, `insufficient_measured_exterior`. Partial tiles are scored on their usable exterior pixels (`min_tile_exterior_fraction`) and `min_measured_exterior_fraction` (denominator: all pixels outside the support) is a floor; implementation version "1" -> "2".
Done so far: parameter/reason-code/measurement fields in `preservation_metric.py`. Next: measure function rewrite, verifier `_gate_check` allowlist, label kit + calibration row `metric_state`, tests, example/config, N082, lint/mypy, mutants, final section.

### Attempt 2 progress (update)

Done: metric v2 (partial tiles scored, coverage floor, `EXTERIOR_REMOVED_BY_MARGIN`, `INSUFFICIENT_MEASURED_EXTERIOR`), `_gate_check` allowlist, label kit (bound key v2, blanked-sheet digest, excluded rows, relative paths, split recheck), `CalibrationRow.metric_state`, CLI prints exclusions, test params/examples updated, shared fixtures moved to `tests/support/preservation_calibration_fixtures.py`, metric/integration/label-kit exclusion tests. Next: label-kit binding tests (settings swap, candidate swap, Hypothesis), N082, lint/mypy, mutants, final section.

## Attempt 2 (`sonnet-presreport2`): final result

Requirements R-059, R-060, R-072; decisions 184, 264. Metric `aligned_tiled_residual_v1`, implementation version "2". State: ready for delta re-review. No gate profile or real label round was run.

### Findings fixed as bug classes

Class invariant: a count or label enters calibration evidence only if it is bound to measured, hash-verified bytes; anything unmeasured, unbound or unknown fails closed (`unverifiable`/refusal), never `clean`.

| Finding | Bug class | Fix | Siblings probed | Tests |
|---|---|---|---|---|
| Opus F1 + Gemini F2: key did not bind metric/settings/pre-registration/sheet | evidence not bound to what produced it | Key v2 binds metric id/version, parameters digest, pre-registration digest, blanked-sheet digest (label column emptied through the same csv writer, so spreadsheet re-saves normalise), per-row source/candidate/mask hashes, metric decision and split. Build refuses any difference; no recompute (float output differs across platforms and numpy builds). Wrong column count and wrong key fields refused. | key version, top and row field allowlists, split recheck, route, selection seed, candidate swap, duplicate candidate digest, settings swap, re-saved sheet | `test_preservation_label_kit.py` (97 tests incl. Hypothesis binding property) |
| Gemini F1: unmeasurable rows became unmissable bad rows | unmeasured counted as evidence | `_measure_row` returns `ExcludedRow`; excluded rows are listed in `key.excluded_rows`, never in the sheet, evidence or denominator. A key row that is not `measured` is refused at build. `CalibrationRow.metric_state` is `diagnostic_uncalibrated` only. | missing mask, full-canvas mask, margin-swallowed, global edit, different canvas, padding with 40 unmeasurable rows | `test_unmeasurable_row_is_excluded_never_calibration_evidence`, `test_each_unmeasurable_kind_is_excluded`, `test_padding_with_unmeasurable_rows_cannot_lower_the_bound`, `test_a_key_row_the_metric_did_not_measure_is_refused` |
| Gemini F3 + Opus F2: empty exterior was `not_applicable` and passed the gate | missing measurement treated as exempt | `NOT_APPLICABLE` iff `reason_code is GLOBAL_EDIT` (schema validator); `_gate_check` exempts only that pair, everything else is `unverifiable`/`needs_review`; `PreservationMetricError` is always `unverifiable`. | empty exterior, margin swallows exterior, missing/wrong-size flags, mode/size mismatch, alpha, flat exterior | `test_preservation_metric.py`, `test_preservation_verifier_integration.py`, `test_composite_pipeline.py` |
| Opus F3: partial tiles were unscored, so damage there was invisible | unscored area treated as clean | Tiles are scored on `usable = exterior & valid`; eligibility `usable_tiles > 0` and `>= min_tile_exterior_fraction * tile area`; a local shift is allowed only if every usable pixel stays valid. Coverage floor `min_measured_exterior_fraction` over all pixels outside the support (margin, halo and unscored tiles count as unmeasured) -> `INSUFFICIENT_MEASURED_EXTERIOR`. | mask-edge ring, shifted border strip (5 shifts), shifted clean candidate still passes, margin override, floor override, Hypothesis property on unmeasured exterior | `test_leak_ring_beside_an_off_grid_mask_is_flagged`, `test_damaged_border_strip_after_a_shift_is_flagged`, `test_border_tiles_stay_scored_after_a_global_shift`, `test_insufficient_measured_exterior_is_unverifiable`, `test_tile_fraction_override_drops_straddling_tiles`, `test_property_unmeasured_exterior_is_never_a_measurement_within_bounds` |
| P3 items | misc | Hypothesis `max_examples` pins removed (profiles own it); bare sibling import replaced by `tests/support/preservation_calibration_fixtures.py`; stale N082 text corrected; sheet paths are root-relative POSIX (`_display_path`); `_fill` no longer parses `row-<n>` | n/a | label-kit tests |

### Residuals (accepted, not defects of this attempt)

- The key file is a local, unauthenticated working file: a user with write access can forge a consistent key and sheet. Digest binding detects accidents and edits, not a malicious owner.
- Manifest does not bind the route's configured model identity (Opus P3-4): `RouteRound` has no model-identity field.
- No minimum bad-row count beyond `max_miss_rate_upper_bound` (Opus P3-5): user decision in N082.
- `requirements.lock` has no numpy entry (Opus P3-6): PM lock-refresh item (`requirements.txt` pins `numpy==2.5.3`).

### Configuration impact and audit (attempt 2 delta)

| Item | Config path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `min_tile_exterior_fraction` | `metric.min_tile_exterior_fraction` (required, no default) | `FiniteFloat`, 0 < x <= 1 | `docs/examples/preservation-metric.example.yaml` (0.5), `configs/preservation-label-round.example.json` | `test_tile_fraction_override_drops_straddling_tiles`, parameter refusal parametrisation, digest pin test | configurable |
| `min_measured_exterior_fraction` | `metric.min_measured_exterior_fraction` (required, no default) | `FiniteFloat`, 0 < x <= 1 | same files (0.8) | `test_measured_floor_override_can_refuse_any_halo`, `test_insufficient_measured_exterior_is_unverifiable`, digest pin test | configurable |
| Implementation version "2" | n/a | separate field: manifest check `preservation_calibration.py:295` and key binding `_verify_key_bindings` (not in the parameters digest; corrected by the PM in attempt 3) | n/a | manifest-version and key-binding tests | artifact-bound |
| Key layout: `KEY_VERSION="2"`, `KEY_TOP_FIELDS`, `KEY_ROW_FIELDS`, `excluded_rows` shape | n/a | allowlist, unknown/missing field refused | n/a | label-kit refusal tests | protocol-bound |
| Reason codes `exterior_removed_by_margin`, `insufficient_measured_exterior` | n/a | enum | n/a | metric tests | protocol-bound |
| Pixel halo of 1 around the mask and 1 around the invalid border | n/a | n/a | n/a | leak-ring and border-strip tests | safety-bound (gradient taps must not read edited or out-of-canvas pixels) |
| Defect literals | none found | | | | |

### Mutants (scratch copy `.tmp/presreport2/mut`, focused tests only, `-n 2`): 12 run, 12 killed

Harness note: the first pass was invalid (pytest `pythonpath = ["src"]` shadowed the copy, so all 12 "survived"); rerun with `-o pythonpath=<copy>/src`.

| Mutant | Result |
|---|---|
| M1 coverage floor disabled | killed |
| M2 tile eligibility needs a whole tile | killed |
| M3 `usable` ignores alignment validity | survived first; added `test_border_tiles_stay_scored_after_a_global_shift`; killed |
| M4 margin-swallowed exterior not refused | killed |
| M5 schema allows non-global `not_applicable` | killed |
| M6 gate check exempts other `not_applicable` reasons | killed |
| M7 blanked-sheet digest check disabled | killed |
| M8 parameters digest not bound | killed |
| M9 split recheck disabled | killed |
| M10 unmeasured row kept as evidence | killed |
| M11 absolute path in the sheet | killed |
| M12 per-row hash binding disabled | killed |

### Checks

Focused regression and explore-profile property run (7 passed) green; ruff, ruff format, flake8, mypy clean on changed files; `.tmp/presreport2/` removed.

### not_run

Label round with real labels; any gate profile or calibrated threshold; live editors; full suite and GitHub Actions (Ubuntu CI is canonical); Windows-versus-Linux numeric comparison of the metric; replay of attempt-1 mutants (target changed, superseded by the 12 above).

### Handoff labels

- **Current status:** all blocking findings fixed as classes, tests tracked, mutants killed, docs (N082, examples) updated; uncommitted in worktree `r3-presreport`.
- **What was already done:** metric v2, verifier allowlist, label-kit key v2 with excluded rows and blanked-sheet digest, calibration row state, example configs, 12 mutants, N082.
- **What the next agent must do:** review the delta only (each listed finding fixed, no regression in changed lines); PM integrates, refreshes `requirements.lock` for numpy, updates README/docs index/`implementation-notes.md`/`tasks/LESSONS_LEARNED.md` once at acceptance, then the user runs the real label round.
- **What must not be repeated:** do not recompute metric output at manifest build; do not count unmeasurable rows as evidence; do not map empty exterior to `not_applicable`; do not run mutants without confirming the import origin (`pythonpath` override); do not rerun attempt-1 mutants.

## Attempt 3 (PM direct fix after two review rounds, decision 130)

Reviews: Gemini a2 delta re-review ACCEPT; Opus a2 delta re-review RETURN on N1 (P2 false pass) plus P3s. Both files are committed with this attempt.

### N1 fixed as a class

- **Invariant:** every tile holding a usable exterior pixel is scored for flags. Only tiles at or above `min_tile_exterior_fraction` count as clean evidence and coverage. A sub-fraction tile that flags is counted as evaluated and flagged, so it raises the ratio and never dilutes it.
- **Code:** `preservation_metric.py`, `measure_exterior_preservation`. The local search covers every tile with usable pixels. `partial` tiles are scored. The coverage floor still uses clean-evidence tiles only, and `evaluated = evaluated | flagged`.
- **Siblings probed:**
  - one-sided bands on all four sides at the example tile size;
  - a stricter fraction override (it now removes clean evidence, never damage);
  - border strips after a shift (existing tests);
  - narrow edge tiles of a canvas that is not a multiple of the tile size.
- **Tests:**
  - `test_one_sided_band_in_sub_fraction_tiles_is_never_a_pass` (top/bottom/left/right, example parameters, support 81..175 on 256 px);
  - `test_clean_candidate_passes_with_sub_fraction_tiles_scored` (shifts 0, (1,2), (-2,1));
  - `test_tile_fraction_override_never_hides_a_damaged_straddling_tile`;
  - `test_tile_fraction_override_drops_clean_straddling_tiles_from_the_evidence` (replaces `test_tile_fraction_override_drops_straddling_tiles`).
- **Implementation version:** stays "2". Version 2 never merged, and no manifest or label round exists.

### P3 items

- **P3-1:** the swapped support-mask variant of the row-binding test, kills MR3.
- **P3-2:** a canvas that is not a multiple of the tile size, kills MR2:
  - `test_partial_edge_tiles_of_a_non_multiple_canvas_count_as_evidence`, which also pins coverage pixels;
  - `test_damaged_edge_strip_of_a_non_multiple_canvas_is_rejected` (4/7 px strips, with and without a shift).
- **Opus P3-1:** the two remaining Hypothesis `max_examples` pins in `test_preservation_calibration.py` were removed.
- **P3-3:** an unknown key `metric_decision` is now a `LabelKitError` (`_read_key` allowlist).
- **P3-4:** the `excluded_rows` shape is validated (`KEY_EXCLUDED_ROW_FIELDS`, string values).
- **P3-5:** the audit row for the implementation version is corrected above.

### Configuration impact

None new. There are no new settings; `min_tile_exterior_fraction` changed meaning from "scored" to "clean evidence". The existing override tests cover it, plus the two new override tests above. New literal: `KEY_EXCLUDED_ROW_FIELDS`, protocol-bound (key layout).

### Checks (PM, once)

- **Focused 10-file suite** via `test_slot.py`, `-n 2`: 551 passed. Two edge-test assertions were tightened afterwards; those tests were rerun and passed.
- **Lint:** ruff, ruff format, flake8 and mypy are clean on the changed files.

### Mutants (in place, restored, focused metric and label-kit tests)

| Mutant | Result |
|---|---|
| M1: flag only clean-evidence tiles | killed |
| M2: local search over eligible tiles only | killed |
| M3: coverage counts partial tiles | survived; the coverage-pixel assertion was added, then killed |
| M4: no `metric_decision` allowlist | killed |

### not_run

- a third review round (decision 130 allows two; this PM fix is verified by the tests and mutants above);
- the full suite and GitHub Actions (batch CI is canonical);
- a real label round.
