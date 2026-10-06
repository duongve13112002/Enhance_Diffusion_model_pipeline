# N057 Bounded-drift threshold calibration (R3-P)

Status: measured on synthetic pairs; **the sets did not separate**, so no threshold was adopted and no profile selects `bounded_drift`. The held-out WP8 evaluation and the Qwen noise floor were deliberately not run. Pending a user decision (see the end). Owner: R3-P Attempt 1 (Opus 5.5, Claude-only mode), 2026-10-06.

## Question and purpose

User decision 153 adds a `bounded_drift` preservation mode: a delivered image passes the preservation gate when deterministic CPU metrics show that the content outside the approved edit did not change much. Design item 6 of `tasks/R3_BOUNDED_DRIFT_TASK.md` requires the thresholds to come from a calibration that separates known-good regenerations from known-bad preservation failures, with a margin. If the two sets overlap, the work stops and the user decides whether a learned metric (LPIPS or DINO as its own service) is needed.

Used by: `src/image_correction/bounded_drift.py` (threshold model), `bounded_drift_metrics.py` (metrics), `bounded_drift_calibration.py` and `scripts/bounded_drift_calibration.py` (this calibration), and the per-route `correction.technical_verification.<route>.bounded_drift` profile entries.

## Inputs and evidence

- Evidence type: CPU experiment on the operator laptop (Windows 11, project `.venv`, NumPy 2.5.3, Pillow 12.3.0). No GPU, network or provider call. The formula sources are in the task file's Research evidence table.
- Sources: the five unique source images of `runs/r2-editor-comparison/wp8-final-q` and `wp8-final-e` (read-only, every file verified by SHA-256 against its report), each 1536 px on the long side, with the first support mask paired with it. Names below are the first 12 hex digits of the source digest: 2e7b26579d24, 61188190fad1, a8c4b4274261, c41a72756486 and cd22d5573010. Only source images and support masks were read. No editor raw or final candidate was opened.
- Measurement geometry, from [N057-bounded-drift-calibration-inputs.json](N057-bounded-drift-calibration-inputs.json):
  - per-pixel tolerance 16 levels;
  - downsample long side 384;
  - shift tolerance 2 px;
  - tile 128 px, with at least 4096 outside pixels per tile;
  - boundary band 8 px;
  - local window 15 px;
  - edge threshold 8.0;
  - component opening 2 px;
  - working budget 512 MiB;
  - seam band 3 px.
- Outputs (scratch reports cited by the handoff, archived by the PM):
  - `.tmp/calibration/synthetic-1.json` (sha256 `11ca1434…`, thresholds `3bcaf66d…`);
  - `.tmp/calibration/synthetic-2.json` (sha256 `e627b966…`, thresholds `b0d61724…`, 334 s).

## Method

The generators are tracked code: `iter_synthetic_samples` in `bounded_drift_calibration.py`, tested in `tests/unit/test_bounded_drift_calibration.py`.

- **Stand-in edit.** The channels are rotated inside the support, with no change outside it.
- **Local known-good:** JPEG q90, Gaussian noise σ2, gamma 0.9 and 1.1, a (1, 1) px shift, a VAE-like Lanczos half-and-restore blur with σ1 noise, and their compound (JPEG q92, gamma 0.95, the VAE-like blur and σ1.5 noise).
- **Local known-bad,** each on top of the compound:
  - an object deletion: a 46 px Coons-patch inpaint of the box whose core stands out most from its border;
  - a pasted 46 px foreign patch;
  - a hue rotation of +20° over the far half-frame;
  - an 8 px block scramble of a 88 px textured box;
  - a (3, 0) px shift.
- **Protected:** a 123 px region around a distinct object, outside the edit. The local goods are its known-good set. Its known-bads are a +10° hue rotation of the region and a 23 px deletion inside it.
- **Global (approved global edit):**
  - known-good: a warm relight, a soften-and-desaturate edit, the compound regeneration, and the warm relight followed by the compound;
  - known-bad, on the last of these: a 92 px object deletion, a 92 px foreign patch, a whole-scene replacement and a 3 px shift.
- **Seam (composite route):**
  - known-good: composites of clean raws (compound, JPEG q90, noise σ2);
  - known-bad: composites of raws with a whole-raw +32 brightness step, a 12 px box blur, or a (6, 4) px offset.
- **Visibility rule.** A content defect is decisive only if its mean CIEDE2000 against its own base, inside the defect region, is at least 3.5, a clear difference. A geometric defect (the shift) is decisive by definition. The remaining samples are reported probes:
  - invisible defects;
  - the 2 px native halo;
  - visible deletions of 23 and 12 px (the detection floor);
  - a dusk relight, the envelope probe.
- **Thresholds.** Pass 1 measures every sample with permissive limits. Each threshold is then placed at the good-side bound, which is the worst known-good value × 1.5 plus one field step (`min` metrics mirror this). If a decisive bad lies beyond that bound, the threshold sits halfway between the worst good and the nearest such bad instead. Pass 2 re-measures every sample with these limits.
- **Separation criterion.** The calibration separates only when all of the following hold:
  - every decisive known-good passes;
  - every decisive known-bad violates a limit of its own scope;
  - each required defect type has at least one decisive sample.

## Run 1 (method defects found)

**Result: overlap.**

| Scope | Goods passed | Bads detected |
|---|---|---|
| Local | 28/35 | 25/25 |
| Global | 20/20 | 17/20 |
| Protected | – | 8/10 |
| Seam | 15/15 | 15/15 |

Most thresholds sat within 0.5% of the worst good. A diagnosis, made before run 2 and recorded in the task file, found five method defects:

| Defect | Evidence | Fix in run 2 |
|---|---|---|
| The known-good stand-in edit bled a 2 px half-blend outside the support | Mean ΔE00 in that halo reached 21.5 (cd22). That pushed every cd22 good's tile ΔE p95 to 26-31. | The edit stays inside the support; the halo became a probe |
| Deletions at maximum gradient energy erased fine texture, not objects | ΔE00 2.2-4.2 for most local and protected deletions, so the damage was not visible | Contrast placement plus the visibility rule |
| Global defects sat on a dusk relight that already loses edges by the metric's own definition | Visible deletions (ΔE00 17) hid inside the relight's 784 px structural loss | Defects sit on a warm relight plus regeneration; dusk is a probe |
| Seam defects ended 3 px outside the support, inside the seam band | The raw carried the same step, so the excess cancelled | Defects apply to the whole raw |
| Midpoint placement had no good-side margin | Thresholds were pinned next to the worst good | The good-side bound |

## Run 2 (final run of this attempt)

**Result: not separated.**

| Scope | Goods passed | Decisive bads detected |
|---|---|---|
| Local | 35/35 | 23/23 |
| Global | 20/20 | 20/20 |
| Protected | – | 4/4 deletions |
| Seam | 15/15 | **13/15** |

There is also one **coverage gap**: no protected recolour reached visibility (ΔE00 1.2-2.7 for a +10° hue rotation).

Missed decisive bads (a scratch script, deleted at handoff, measured the luma step across the support boundary):

| Sample | Magnitude (ΔE00) | Why the seam metric missed it |
|---|---|---|
| `seam_brightness_step` on c41a | 10.6 | The stand-in edit already leaves a 78-level luma edge on the support boundary in both the raw and the composite. The +32 step lowers that edge to 46, so the composite's boundary gradient is below the raw's and the excess is 0. |
| `seam_offset` on 2e7b | 10.7 | The offset leaves no luma discontinuity at the boundary (composite step 3.4 vs raw 2.8). The visible change is a misplaced edit and a chroma shift. The seam metric compares luma gradients only. |

Thresholds derived in run 2 (not adopted):

| Field | Worst good | Bound | Nearest bad beyond | Value | Bads inside margin |
|---|---|---|---|---|---|
| local.max_leak_ratio | 0.1241 | 0.1872 | 0.5188 | 0.3215 | 4 |
| local.max_band_leak_ratio | 0.3640 | 0.5470 | – | 0.547 | 1 |
| local.max_component_pixels | 461 | 707.5 | 709 | 707 | 4 |
| local.max_component_fraction | 0.000293 | 0.00045 | 0.000451 | 0.0004495 | 4 |
| local.min_edge_ssim | 0.9977 | 0.9877 | 0.9758 | 0.9867 | 15 |
| local.min_edge_dice | 1.0 | 0.99 | 0.9839 | 0.99 | 18 |
| local.max_structural_component_pixels | 0 | 16 | 64 | 32 | 1 |
| local.max_structural_component_fraction | 0 | 1e-05 | 4.1e-05 | 2.05e-05 | 1 |
| local.max_delta_e_mean | 3.194 | 4.891 | 9.115 | 6.155 | 7 |
| local.max_delta_e_p95 | 8.71 | 13.17 | 15.42 | 13.17 | 6 |
| local.max_tile_delta_e_p95 | 16.41 | 24.72 | 30.66 | 24.72 | 6 |
| local.max_tile_leak_ratio | 0.4473 | 0.6720 | 0.9056 | 0.6765 | 3 |
| local.max_local_delta_e | 12.30 | 18.55 | 23.99 | 18.55 | 8 |
| global_edit.min_edge_ssim | 0.9821 | 0.9721 | 0.9721 | 0.97214 | 9 |
| global_edit.min_edge_dice | 0.99983 | 0.98983 | 0.98976 | 0.9898 | 13 |
| global_edit.max_structural_component_pixels | 16 | 40 | 80 | 48 | 0 |
| global_edit.max_structural_component_fraction | 1e-05 | 2.5e-05 | 5.1e-05 | 3.05e-05 | 0 |
| protected.max_leak_ratio | 0.0954 | 0.1441 | – | 0.1441 | 1 |
| protected.max_component_pixels | 30 | 61 | 72 | 61 | 0 |
| protected.max_delta_e_mean | 3.494 | 5.340 | – | 5.34 | 1 |
| protected.max_delta_e_p95 | 7.6 | 11.5 | – | 11.5 | 1 |
| protected.max_local_delta_e | 6.494 | 9.842 | 9.914 | 9.842 | 1 |
| seam.max_seam_excess_mean | 2.199 | 3.399 | 4.544 | 3.399 | 2 |
| seam.max_seam_excess_p95 | 12.07 | 18.21 | 19.1 | 18.21 | 2 |

Probes (reported, never decisive):

- **Dusk relight:** it fails on 4 of 5 sources (edge SSIM or structural component). Heavy relights that push dark edges below the edge threshold therefore go to review, the fail-closed limit of PM triage 2.
- **Native 2 px halo:** halos of ΔE00 1.7-4.8 pass on four sources. Only the 13.8 halo on cd22 is detected (band leak, local ΔE and tile ΔE).
- **Detection floor:** visible deletions of 23 px and 12 px (1.5% and 0.75% of the long side, ΔE00 4.0-13.3) are detected 1 time in 10. Visible 46 px deletions (3%) are detected 5/5, so the small-object floor lies between 23 and 46 px at 1536 px.
- **Invisible recolours:** two background recolours below visibility (ΔE00 2.8 and 3.2) were still detected.

## Findings

- **What separates.** On these synthetic sets, the local and global metrics separate visible defects from benign regeneration with at least 50% good-side headroom. The protected deletion metrics separate the four visible protected deletions.
- **What does not separate.**
  - The seam metric misses two visible seam defects. The causes are its luma-only gradient comparison against the raw, and the stand-in edit's hard edge on the support boundary.
  - The protected colour limits are unproven, because the +10° protected recolour never became visible.
- **Residuals the calibration measured:**
  - small objects below about 3% of the long side (detection floor);
  - soft native halos;
  - heavy relights, which fail closed to review.
- **Still unknown** (the held-out set was kept unseen):
  - real-editor behaviour: the WP8 raws and composites, and the Qwen VAE floor;
  - whether the synthetic good set covers real regeneration drift.

## Decision impact and options (user decision)

1. **Second calibration attempt (recommended).** The current misses trace to the seam metric and to generator strength, not to the core local and global metrics. Changes:
   - an object-shaped stand-in edit inside a dilated support, so the raw has no edge on the support boundary;
   - a seam magnitude measured across the boundary;
   - a chroma (ΔE) term in the seam metric;
   - a visible protected recolour (larger hue or chroma change).

   Then one run 3, the held-out WP8 evaluation once, and the noise floor.
2. **Adopt with a partial seam check.** Use the run-2 local, global and protected-deletion limits for native routes. Keep the seam check on composite routes as a named partial residual: it misses seams hidden by an edit edge on the boundary, and chroma-only seams. Composite finals stay pixel-exact outside the mask, and before R3-P they had no seam check at all. This still needs the held-out run, and leaves protected colour limits uncalibrated.
3. **Learned metric** (LPIPS or DINO as its own service), the brief's default on overlap. The evidence does not show that a learned metric is needed for the local and global scopes.

Until the user decides, every tracked profile keeps `preservation_mode: pixel_exact` (now written explicitly) and no route declares a `bounded_drift` threshold set. A `bounded_drift` request on such a route is refused before the editor call.

## Validation still required

- Run 3, under whichever option is chosen.
- The held-out WP8 evaluation, run once with frozen thresholds; the labels are in the inputs file.
- The Qwen noise floor.
- The profile flip (phase A) and the decision 156 profile strategies.
- Linux determinism of the metrics: Ubuntu CI.
