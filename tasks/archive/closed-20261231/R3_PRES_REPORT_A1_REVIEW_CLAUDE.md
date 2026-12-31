> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PRES-REPORT attempt 1: first review (Claude Opus 5.5, high)

Base `6e13e6c4`, head `769eb199`, branch `r3-presreport-20261011`. Single-pass review (decision 112). Requirements R-059, R-060 (related R-024..R-028, R-058, R-072); decisions 169b, 184, 264. The PM decisions in `tasks/R3_PRES_REPORT_TASK.md` are taken as given. Renumbering N081 to N082 is not a finding.

**Verdict: RETURN.** There are one P1 and two P2 findings, all in the same class: the gate passes evidence it never measured, or the evidence is not bound to what it claims to be.

## Findings

### F1 (P1, evidence binding): the label-kit key is not bound to the metric parameters or to the sheet

- **Where:**
  - `src/image_correction/preservation_label_kit.py:249-283`. `build_manifest_from_sheet` takes `metric_decision` and `split` from the key (`:276-277`), but binds `parameters_sha256` from the *current* config (`:283`).
  - The key's `sheet_sha256` (written at `:215-218`) is never checked against the sheet.
  - The key records neither the parameters digest nor the metric implementation version.
  - `_recheck_hashes` (`:264`) only re-checks the sheet's own path and hash columns against each other.
- **Probe:** `.tmp/presreport-rev/probe_kit.py` (deleted), on a synthetic project that uses the test helpers of `tests/unit/test_preservation_label_kit.py`.
  - **(A)** Run `write_sheet` with the strict test metric. Then change `round.json` only to lax thresholds (`tile_delta_e_threshold=100`, `tile_structure_threshold=100`, pass/reject ratio 1.0). Then run `build_manifest_from_sheet` with the same key.
  - **(B)** In the filled sheet, swap a bad row's `candidate_path`/`candidate_sha256` for a re-encoded copy of a good candidate. Keep the key unchanged.
- **Observed:**
  - (A) builds a manifest with `evaluation_misses=0` and the lax `parameters_sha256`. Recomputing with the lax parameters gives `pass` on all 6 bad rows, while the manifest records `review` for every one of them.
  - (B) builds a manifest in which row-5 binds the new candidate digest but carries the key's `review` decision, which was measured on another image.
- **Expected:** both builds are refused (key/parameters mismatch; sheet/key mismatch). Alternatively, the decisions are recomputed from the bound files at build time.
- **Impact:** a threshold edit between `write_sheet` and the build needs no malice; it is a plausible tuning step. Such an edit produces a manifest that `validate_gate_precondition` accepts for the lax parameters. Gate mode then loads and passes exterior damage that the evidence never covered. This false pass sits in the calibration chain itself, and it defeats R-060's "manifest bound to the metric parameters".
- **Minimal fix:**
  - The key records `parameters_sha256`, `metric_implementation_version`, `route_id`, the seed and the blind-sheet row hashes (per-row source, candidate and mask digests).
  - The build refuses any difference from them.
  - Even better, the build recomputes `metric_decision` from the re-hashed files with the current parameters and refuses on disagreement.
  - Add tests for both probes.
- **Evidence:** reproduced.
- **Siblings probed:**
  - Split taken from the key after a source swap: same root cause; the split-disjointness validator still runs on the new digests, so it can only refuse.
  - Route mismatch: refused by `_read_key(key_file, route_id)`.
  - A pre-registration change: refused by `_verify_bound_pre_registration`.

### F2 (P2, false pass): when the margin swallows a real exterior, gate mode passes it as `not_applicable`

- **Where:**
  - `src/image_correction/preservation_metric.py:441-443`: `outside = ~_dilate(support, exterior_margin_px)` gives `EMPTY_EXTERIOR` when nothing is left.
  - `:388-393` maps this to `NOT_APPLICABLE`.
  - `src/image_correction/technical_verifier.py:681-685` (`_gate_check`) returns outcome `None`, so the outcome is unchanged.
- **Probe:** `.tmp/presreport-rev/probe_gate.py` §2a (deleted).
  - Synthetic 128x128 field, support box 24..104.
  - The candidate inverts the whole 24 px exterior frame.
  - Gate binding with `exterior_margin_px=24`, `pass_max_flagged_tile_ratio=0`.
- **Observed:** `outcome=passed check=not_applicable state=not_applicable reason=empty_exterior`. The legacy gate (no metric) gives `not_completed` for the same bytes.
- **Expected:** the exterior was non-empty before the margin and was never measured, so the result is `unverifiable` and the outcome `needs_review`.
- **Calibration mismatch:** the label kit maps the same row to `REVIEW`, which counts as caught (`preservation_label_kit.py:424-428`). So calibration can never observe this runtime pass.
- **Contradicts N082:19:** "an empty exterior ... never passes".
- **Impact:** a total exterior repaint passes the automated gate on any route whose margin can cover the remaining frame. Such a route has a large support plus a configured margin.
- **Minimal fix:**
  - In `measure_exterior_preservation`, raise `EMPTY_EXTERIOR` only when `~support` is empty, which is the PM-decided full-canvas case (task open item 4).
  - When the margin or halo removes a non-empty exterior, raise a distinct code that maps to `UNVERIFIABLE`.
  - Keep the label-kit mapping identical to the runtime mapping, so calibration counts what the gate does.
- **Evidence:** reproduced.
- **Siblings:** `exterior_margin_px=0, min_exterior_tiles=1` on the same bytes gives `exceeds`/`not_completed`. So only the margin-swallowed form passes. Genuine full-canvas support (PM item 4) is not a finding.

### F3 (P2, false pass): exterior pixels outside fully exterior, matched tiles never reach the decision

- **Where:**
  - `src/image_correction/preservation_metric.py:467-468`: only tiles that are 100 % exterior are scored, so tiles that straddle the mask/halo are dropped.
  - `:472-473`: `evaluated = exterior_tiles & matched`. Unmatched tiles (for example, border tiles invalid after the global shift, `_local_alignment` `base_usable` at `:748`) only increment `excluded_tiles`, which no decision reads.
- **Probes** (`probe_gate.py` / `probe3.py`, deleted; synthetic rasters, strict gate binding):
  - **2d:** the mask 44..84 sits off the 16 px grid, with a 6 px leak ring at 38..90. Result: `outcome=passed check=passed state=within_calibrated_bounds evaluated=48 excluded=0 flagged=0`. The whole leak lies in straddling tiles.
  - **2c:** a global 2 px shift plus a repainted right-hand 12 px strip. Result: `within_calibrated_bounds`, `excluded=8` (the whole right tile column), `flagged=0`.
  - **2e:** a 1 px shift plus a 10 px strip. Same result as 2c.
  - **Control 2f:** the same strip with no shift gives `exceeds`/`not_completed`.
  - **Control 2b:** a 10 px ring with the mask on the grid is caught.
- **Expected:** leakage next to the mask, which is the most likely leakage, is measured. Unmeasured exterior tiles count against a pass.
- **Impact:** the gate passes visible exterior damage whenever it is adjacent to an off-grid mask or confined to shift-excluded border tiles. Real masks are almost never tile-aligned, so 2d is the common case. This contradicts N082:19 ("Exterior = pixels outside the approved support mask, eroded by one halo pixel plus margin").
- **Minimal fix:**
  - Score partial tiles over their exterior pixels only, with a minimum-pixel floor.
  - Below the floor, count the tile as unverifiable.
  - Make a pass require `excluded_tiles == 0`, or treat excluded tiles as flagged, or add an `excluded_ratio` bound that maps to review.
  - Add tests 2c and 2d.
- **Evidence:** reproduced.
- **Bug class:** "unmeasured counts as clean". The siblings swept are:
  - margin-swallowed exterior (F2);
  - straddling tiles (2d);
  - shift-excluded tiles (2c/2e);
  - `min_exterior_tiles` floor (refuses correctly: `INSUFFICIENT_EXTERIOR_TILES` gives unverifiable);
  - NaN/decode (unverifiable, clean).

### P3 (nonblocking)

1. The Hypothesis property tests pin `@settings(max_examples=12/40)`, so `--hypothesis-profile=explore` does not widen the search. Fix: drop the per-test `max_examples` or derive it from the profile.
2. The label sheet prints index paths verbatim. `ProjectPaths.resolve` accepts absolute in-project paths, so a machine path can appear in a sheet shared for labelling. Fix: normalise to root-relative POSIX paths.
3. N082 has stale or wrong text:
   - open question 3 (numpy now pinned in `requirements.txt`);
   - the exterior definition at line 19 (see F2 and F3).
4. The manifest binds rows to `editor_identity` but not to the route's configured model identity. A manifest recorded on one editor can authorise a route that serves another, if the route id is reused.
5. There is no minimum bad-row count beyond the configurable `max_miss_rate_upper_bound` (lt 1.0). This follows the user decision in N082. Noted only.
6. `requirements.lock` has no numpy entry. This is a known PM lock-refresh item.

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| Report mode never decides | clean | verifier `:563-570` records `NOT_APPLICABLE`; `PreservationMetricReport` validator forbids gate states/manifest in report; mutant R3 killed |
| A state or field that reads as a pass | clean except F2/F3 | the state names are qualified (`within_calibrated_bounds`, `diagnostic_uncalibrated`) |
| Global edit / empty exterior | global clean; empty exterior is F2 | probe 2a |
| NaN / decode error | clean | `(ArithmeticError, ValueError, ImportError, MemoryError)` gives `UNVERIFIABLE`; tests pass; mutant R1 (unverifiable gives outcome None) killed |
| Raw candidate, not composite | clean | `correction_composition.py` passes the metric on the raw request only; `_verify_composite_final` uses the legacy gate without a binding |
| Manifest binding (sha256, route, metric, version, params, confidence) | clean at load | `preservation_calibration.py:242-306`; mutant R2 (params check disabled) killed |
| Clopper-Pearson bound | clean | vs mpmath inverse regularised beta over n ∈ {1..500}, 4 confidences: max abs diff 2.05e-15; n=30, k=0 gives 0.0950338528553041 = 1-0.05^(1/30) |
| `pre_registration_sha256` file check | clean | containment, 1 MiB bound and mismatch are covered by tests; probes agree |
| Zero-hash placeholder / stale manifest | clean | the placeholder cannot match `verify_pre_registration`; stale implementation version, params, route and confidence are refused |
| Label kit: fabricated labels | clean | an empty or unknown label is refused; `label_origin` is a `user_label` literal |
| Label kit: blind sheet leaks the key | clean | the sheet has no decision or split column; the key is a separate file |
| Label kit: hash binding | **F1** | probe_kit A/B |
| Label kit: private paths | P3-2 | |
| Hidden defaults | clean | the `outside_support_mode` default was removed; gate requires metric plus calibration in `validate_geometry` and `load_runtime_settings` |
| numpy pin consistency | clean | `requirements.txt` 2.5.3; `-dev` uses `-r requirements.txt`; dino/embedding pin 2.5.3; pin test present |
| Hash-scope manifest edits | clean | 4 files, each adds only the two filenames plus a comment |
| Configuration audit rows | clean | the rows in the task file match the code |
| Lifecycle / secrets | clean | no process, network or secret path was added |
| Docs | P3-3 | N082 contradicts the code (F2/F3) |

## Checks run (once, via `test_slot.py`, `-n 2`, worktree `src`, import origin asserted)

- Focused suite, 9 files: **334 passed** (21.43 s).
- Hypothesis `--hypothesis-profile=explore -k property` on the metric and calibration files: **4 passed**. The search is not widened (P3-1).
- Clopper-Pearson against mpmath: clean (see the table).
- Probes 2a-2f and probe_kit A/B: reproduced, as above.
- Mutants (scratch copy of src/tests/prompts/configs/contracts/scripts/tasks; 7 preservation/verifier/config test files; `-n 2`), 3 run, 3 killed:
  - **R1:** `_gate_check` unverifiable gives outcome `None`. Killed by `test_gate_fails_closed_when_the_metric_cannot_measure` and `..._on_an_unexpected_metric_exception`.
  - **R2:** the precondition params-digest check was disabled. Killed by `test_precondition_refuses_other_parameters`, `..._every_parameter_change` and `test_gate_is_refused_when_parameters_changed_after_calibration`.
  - **R3:** report mode with a binding falls into the gate branch. Killed by `test_report_mode_never_alters_the_outcome[clean|leaking]`.
  - In each run, `test_example_fragment_validates_as_report_and_as_gate` also failed. This is an artifact of the scratch copy (no `docs/`); it is not a kill.

## not_run

- `ruff format --check`, ruff and mypy: the reviewer reruns these only on suspicion (decision 111), and there was none.
- Full suite and GitHub Actions: these belong to the PM and the canonical Ubuntu CI.
- The real label round and any live editor or GPU run: out of scope; they need user labels.

## Next agent

- Fix F1-F3 as one class: "unmeasured or unbound counts as clean". Add tests for probes 2a, 2c and 2d and for probe_kit A/B. Then align N082.
- Re-review only the delta.
