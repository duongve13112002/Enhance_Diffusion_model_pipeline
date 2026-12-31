> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PRES-REPORT attempt 2: delta re-review (Claude Opus 5.5, high)

Attempt 1 `bb0a0215` (the reviews), attempt 2 `486add77`, worktree `r3-presreport`. The review covers the delta only (decision 112). Requirements R-059, R-060, R-072; decisions 184, 264.

**Verdict: RETURN.** One P2 remains: attempt-1 F3 is only partly fixed. With the shipped example parameters, a band beside an off-grid mask is still never scored, and gross damage inside that band passes the gate. Every other listed finding is fixed as a class. The remaining items are P3s or acceptable residuals.

## Per-finding table

| Finding | Status | Evidence |
|---|---|---|
| Opus F1 / Gemini F2: the key is not bound to the settings or the sheet | **fixed (class)** | The key binds the metric id and version, `parameters_sha256`, the pre-registration digest, the protocol, the seed, the blanked-sheet digest and per-row hashes. `preservation_label_kit.py` `_verify_key_bindings` / `_verify_row_binding`. Probe A (lax thresholds 100/100/1.0 after `write_sheet`): refused with `parameters_sha256 differs`. Probe B (a bad row's candidate path and hash swapped for a re-encoded good candidate, relabelled): refused with `differs ... outside the label column`. Siblings: a flipped split and a non-measured `metric_state` are refused. |
| Gemini F1: unmeasurable rows dilute the bound | **fixed (class)** | `_measure_row` returns `ExcludedRow` for a global edit or any non-`diagnostic_uncalibrated` state. `write_sheet` skips these rows along the seeded order and lists them in `excluded_rows`. `CalibrationRow.metric_state` is `Literal["diagnostic_uncalibrated"]`. Excluding them is conservative: at runtime the same rows are `unverifiable`, which leads to `needs_review`, so the calibrated conditional miss rate bounds the runtime rate. |
| Opus F2 / Gemini F3: an empty or margin-swallowed exterior passes | **fixed (class)** | `preservation_metric.py`: full canvas gives `EMPTY_EXTERIOR` and a margin-swallowed exterior gives `EXTERIOR_REMOVED_BY_MARGIN`, both `UNVERIFIABLE`. The schema validator allows `NOT_APPLICABLE` only with `GLOBAL_EDIT`, and the allowlist in `technical_verifier.py:681-686` agrees. Probe 2a now gives `needs_review/unverifiable/exterior_removed_by_margin`. A full-canvas mask on a local edit gives `needs_review/empty_exterior`. |
| Opus F3: partial and shift-excluded tiles are unscored | **partial: see N1** | Fixed: probe 2d (off-grid mask, 6 px ring) is `exceeds/not_completed` with 12 flagged. Probes 2c and 2e (shift plus border strip) are `exceeds`. Border tiles keep the zero shift. Clean shifted controls still pass. Still open: tiles below `min_tile_exterior_fraction` stay unscored, and the coverage floor is global, so it does not catch a band that sits in those tiles (N1). |
| Opus P3-1: Hypothesis `max_examples` pins | partial | Two pins remain at `tests/unit/test_preservation_calibration.py:293` and `:312`. The handoff says they were removed. |
| Opus P3-2: machine paths in the sheet | fixed | `_display_path` writes root-relative POSIX paths, and a test covers it. |
| Opus P3-3: stale N082 text | fixed | Version 2 has a coverage paragraph, and Q3 is resolved. |
| Opus P3-4, P3-5, P3-6 | residuals | See the residuals section below. |
| Gemini P3 F4 (bare import), F5 (`_fill`) | fixed | `tests/support/preservation_calibration_fixtures.py`; no `from test_preservation` import remains; `_fill` no longer parses row ids. |

## New findings

### N1 (P2, false pass; F3 class only partly fixed): a band beside an off-grid mask stays unscored, and the coverage floor cannot localise it

- **Where:**
  - `src/image_correction/preservation_metric.py:485-488`: a tile is eligible only when `usable >= min_tile_exterior_fraction * tile area`. Tiles below that are excluded.
  - `:500-502`: the coverage floor is `pixel_mask.sum() / unsupported_pixels` over the whole canvas.
  - `excluded_tiles` still feeds no decision.
- **Probe:** `.tmp/presreport-rerev/probe_band.py` (deleted).
  - The shipped example parameters, `docs/examples/preservation-metric.example.yaml:21-38`: tile 32, margin 4, tile fraction 0.5, coverage 0.8, thresholds 2.3/6.0, pass ratio 0.02.
  - A 256x256 synthetic field with support 81..175.
  - The straddling tiles (64..96 and 160..192) hold 12 of 32 exterior rows (37.5 %), so they are ineligible.
  - The candidate inverts rows 65..80 (or 71..80) × columns 96..160: an 11-16 px band along one side of the mask, beyond the 4 px margin and the halo.
- **Observed:** `decision=pass eval=52 excl=8 flagged=0 cov=0.911`, for band widths of both 10 and 16 px.
  - A ring that reaches the eligible corner tiles is only `review`.
  - Control: the same bytes with `min_tile_exterior_fraction=0.1` give `review` (2 flagged, 60 evaluated, 0 excluded).
  - Control: coverage 0.95 gives `insufficient_measured_exterior`.
  - Tile-16 variant (`probe_gate.py`, mask 36..92, fraction 0.5): a band 2-4 px wide beside the mask gives `outcome=passed`, `excl=12`.
- **Expected:** fully inverted exterior pixels beside the mask, beyond the configured margin, are measured, or the result is not a pass. This is the attempt-1 F3 expectation, and it matches the handoff's own class invariant: "anything unmeasured ... fails closed, never clean".
- **Impact:**
  - Up to about `fraction × tile_px − 1` px beyond margin plus halo is structurally invisible on every mask side whose straddling tiles fall under the fraction. That is up to about 15 px at the example values.
  - This is the most likely leak location (inpainting bleed).
  - A global floor of 0.8 lets up to 20 % of the exterior go unscored, and that share concentrates exactly at the mask edge.
  - The tracked test `test_leak_ring_beside_an_off_grid_mask_is_flagged` uses a mask whose straddling tiles are 69 % exterior, so it never exercises the sub-fraction case.
- **Minimal fix (implementer's choice):**
  - (a) Score every tile that has at least one usable pixel for flagging: a sub-fraction tile can add a flag but never counts as clean evidence. Or pool its usable pixels into the adjacent eligible tile.
  - (b) Otherwise, map "an ineligible tile holds usable exterior pixels" to review.
  - In both cases, add a test with sub-fraction straddling tiles at the example tile size, plus a one-sided band.
  - Limited evidence that (a) costs little: `probe_fp.py` found no added false flags at fraction 0.1 or 0.02 on clean candidates shifted by up to 3 px and on JPEG q92 (synthetic field only).
- **Evidence:** reproduced.
- **Why it blocks after two rounds:** decision 130 accepts a residual only when it is proven fail-closed. This one passes.

### P3 (nonblocking)

1. **The mask clause in `_verify_row_binding` is untested** (mutant MR3 survived).
   - It is defended in depth by the blanked-sheet digest, so there is no false binding unless the key is forged (residual 1).
   - Fix: add the mask variant of `test_swapped_candidate_with_a_matching_sheet_digest_still_fails_the_row_binding`.
2. **No test uses a canvas that is not a multiple of `tile_px`** (mutant MR2 survived).
   - The real code is correct: `probe_edge.py` on 100x100 and 103x103 canvases inverted the 4 px and 7 px edge strips and got `reject`, with or without a 2 px shift.
   - Fix: add that test.
3. **An invalid `metric_decision` enum in the key raises a bare `ValueError`, not `LabelKitError`.** It still fails closed, but the CLI exit code is not 2.
4. **The `excluded_rows` shape is never validated.** The garbage value `"garbage"` still builds; the audit row claims a shape allowlist. It is reporting only and is not read by the build.
5. **The audit row "Implementation version '2' ... in the parameters digest" is inaccurate.** The version is a separate field, checked in `preservation_calibration.py:295` and in `_verify_key_bindings`. The behaviour is correct.

## Regression checks on the changed lines

| Item | Result |
|---|---|
| `min_measured_exterior_fraction` / `min_tile_exterior_fraction` | Both are required, with no default (`Field(gt=0, le=1)`). They are covered by `test_every_parameter_is_required_explicitly`, refusal parametrisation (0, 1.5, NaN), runtime overrides (`test_measured_floor_override_can_refuse_any_halo`, `test_tile_fraction_override_drops_straddling_tiles`), digest pinning and both example files. Clean. |
| Implementation version 2 | Manifest version check at `preservation_calibration.py:295`; the key binds the version. `CalibrationRow.metric_state` is required, so a v1 manifest is refused. Clean. |
| `excluded_rows` reporting | It is written to the key and printed by the CLI. An exclusion never enters the sheet or the denominator. P3-4 only. |
| Partial-tile NaN or new false negatives | No NaN: an evaluated tile always has `weights >= usable > 0`, because the zero shift qualifies and the chosen shift keeps every usable pixel valid. `probe_fuzz.py` ran 400 random canvases, masks, shifts and params, including flat images and speckle masks: 281 measured, all finite with coverage >= floor; 119 typed refusals; 0 other exceptions. False negatives: N1. |
| `_gate_check` allowlist | It is equivalent to the schema invariant, and no `non_measured_report` caller passes `NOT_APPLICABLE`. Clean. |

## Residuals (implementer's list)

| Residual | Judgement |
|---|---|
| The key file is unauthenticated | **Acceptable.** The probe confirms that a `metric_decision` edit in the key still builds. The key owner is also the label authority and could forge the labels directly. Digest binding covers accidental edits and edits to the sheet, which is the realistic threat. Record it in STATUS. |
| The manifest does not bind model identity | **Acceptable now, as a recorded residual only.** No gate profile or label round exists yet, so nothing is live. The miss rate depends on the editor, so it must be bound, or the route-to-model binding asserted, **before the first gate profile is enabled**. Record that as a precondition, not as an open-ended follow-up. |
| No minimum bad-row count | **Acceptable.** At k=0 the Clopper-Pearson bound already forces n >= 59 for a bound of 0.05 at 0.95. The policy is a pending user question in N082 Q1. |
| No numpy in `requirements.lock` | PM lock-refresh item. Not a defect of this attempt. |

## Checks (once each, via `test_slot.py`, worktree `src`, import origin asserted)

- Focused suite (10 files: composite_pipeline, config_preservation, evidence_hash_scopes, preservation_{calibration,config,label_kit,metric,verifier_integration}, requirement_pins, technical_verifier), `-n 2`: **528 passed** (138.86 s).
- Probes: gate 2a-2f plus a full-canvas mask, a thin band and the example-config band, kit A/B plus 5 key-tamper siblings, a 400-case fuzz, a non-multiple edge canvas, a false-positive check. Results are as above.
- Mutants: three scratch copies (src/tests/prompts/configs/contracts/scripts/tasks). For each run, `PYTHONPATH` and `-o pythonpath` point at the copy's `src`, and the import origin was printed and confirmed to be the copy. Each ran 3 files (metric, label_kit, verifier_integration), `-n 2`.

| Mutant | Change | Result |
|---|---|---|
| MR1 | The coverage denominator `unsupported_pixels` becomes `exterior.sum()` | killed (2: `test_insufficient_measured_exterior_is_unverifiable`, `test_thin_measured_exterior_is_needs_review_in_gate`) |
| MR2 | Eligibility uses `tile*tile` instead of the real edge-tile area | **survived** (test gap, P3-2; the real behaviour was probed correct) |
| MR3 | The support-mask clause is dropped from `_verify_row_binding` | **survived** (test gap, P3-1; defended by the sheet digest) |

## not_run

- ruff, ruff format and mypy: no concrete suspicion (decision 111).
- Full suite and GitHub Actions: these belong to the PM and the canonical CI.
- Attempt-2 mutants M1-M12: the implementer reports them all killed; replaying them is redundant.
- The real label round and any live editor run: out of scope.

Scratch `.tmp/presreport-rerev/` deleted.

## Next agent

- Fix N1 as a class: no exterior pixel beyond the margin may be unscored while the result is a pass. Add the sub-fraction straddling-tile and one-sided-band tests at the example tile size.
- Optionally add the P3-1 and P3-2 tests.
- Re-review only that delta.
