# N057 Bounded-drift threshold calibration (R3-P)

Status:
- **Run 3 (attempt 2) separated** the synthetic sets on every scope.
- **The held-out WP8 evaluation agreed with only 4 of 16 labels.** The thresholds were frozen first. Every labelled bad was caught, but 12 of 12 labelled goods were refused.
- **Outcome.** No threshold is adopted, and no profile selects `bounded_drift`.
- **User decision 159 (2026-10-07) chose option 1**, real-data calibration per route. Attempt 3 diagnosed the Qwen-Image displacement on CPU, built the user's labelling package and pre-registered the real-data calibration; no calibration has run yet (see the attempt-3 section).
- **Owners.** R3-P attempt 1 (runs 1 and 2, 2026-10-06), attempt 2 (run 3, the held-out evaluation and the noise floor, 2026-10-07) and attempt 3 (the displacement diagnosis and the labelling package, 2026-10-07). All were Opus 5.5 in Claude-only mode.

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
  - seam band 3 px;
  - from run 3, the `seam_geometry` block of inputs schema v2: tone guard 4 px, tone cell 64 px, at least 96 ring pixels per judged cell.
- Outputs (scratch reports cited by the handoff, archived by the PM):
  - `.tmp/calibration/synthetic-1.json` (sha256 `11ca1434…`, thresholds `3bcaf66d…`);
  - `.tmp/calibration/synthetic-2.json` (sha256 `e627b966…`, thresholds `b0d61724…`, 334 s);
  - `.tmp/calibration/synthetic-3.json` (sha256 `f27fc01d…`, thresholds `2dcad4b8…`, 379 s);
  - `.tmp/calibration/held-out-3.json` (sha256 `83afc4e7…`, the same thresholds, 108 s). Run 3's frozen thresholds were applied with the real technical verifier to the stored WP8 candidates. This file also holds the noise floor.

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
- **Protected:** a 123 px region around a distinct object, outside the edit. The local goods are its known-good set. Its known-bads are a recolour of the region and a 23 px deletion inside it. The recolour was a +10° hue rotation in runs 1-2 and, from run 3, a luma-preserving YIQ Q offset of +16 (`PROTECTED_TINT_Q`).
- **Global (approved global edit):**
  - known-good: a warm relight, a soften-and-desaturate edit, the compound regeneration, and the warm relight followed by the compound;
  - known-bad, on the last of these: a 92 px object deletion, a 92 px foreign patch, a whole-scene replacement and a 3 px shift.
- **Seam (composite route):**
  - known-good: composites of clean raws (compound, JPEG q90, noise σ2);
  - known-bad: composites of raws with a whole-raw +32 brightness step, a 12 px box blur, or a (6, 4) px offset. Run 3 adds a Q+12 colour cast (`SEAM_TINT_Q`).
  - From run 3 there are two mask geometries:
    - `seam_*`: the mask is the support dilated by 16 px, so the raw has no edit edge near the boundary. Goods and bads are decisive.
    - `seam_tight_*`: run 2's geometry and seeds; the mask is the support. Goods are decisive, and defects are probes, because the edit's own edge lies on the boundary.
- **Seam metric** (from run 3, report schema `bounded-drift-v2`). The luma Sobel excess in the band across the boundary is unchanged. A tone term is added: the CIEDE2000 between the raw's and the composite's mean CIELAB in a ring 5-7 px outside the mask, judged over the whole ring and per 64 px cell. Outside the mask the composite equals the source, so this is the coherent step, in lightness or chroma, that the composite adds at its boundary.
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

## Run 2 (final run of attempt 1)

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

## Run 3 (attempt 2, option 1)

The task file pre-registered run 3 before it ran: the sample sets, seeds, separation criterion and stop rule. It is the only run of attempt 2. The changes from run 2:
- the seam tone term;
- the dilated seam geometry, with run 2's tight geometry kept as decisive goods and defect probes;
- the seam colour cast;
- the visible protected recolour.

Local and global samples, seeds and derivation rules are unchanged.

**Result: separated.** No overlap and no coverage gap; 200 samples.

| Scope | Goods passed | Decisive bads detected |
|---|---|---|
| Local | 35/35 | 23/23 |
| Global | 20/20 | 20/20 |
| Protected | – | 9/9 (5 recolours, ΔE00 13.6-17.9; 4 deletions) |
| Seam | 30/30 (15 dilated, 15 tight) | 18/18 |

- **Seam bads.**
  - The tone term alone detects 11 of the 18 decisive seam bads: all five casts and three each of the blurs and offsets.
  - Two blurs and two offsets on 6118 stayed below visibility (ΔE00 1.2 and 1.5), so they are probes.
- **Tight probes.** All 20 tight-mask defect probes are detected. That includes the c41a brightness step that run 2 missed, now caught by its tone step of 14.6.
- **Unchanged probes.** The dusk relight, the native halo and the detection floor behave as in run 2.

Changed derived values (the 19 local and global values equal run 2's):

| Field | Worst good | Bound | Nearest bad beyond | Value | Bads inside margin |
|---|---|---|---|---|---|
| protected.max_leak_ratio | 0.0954 | 0.1441 | 0.9987 | 0.5 (midpoint, clipped to the safety cap) | 1 |
| protected.max_delta_e_mean | 3.494 | 5.340 | 13.48 | 8.486 | 1 |
| protected.max_delta_e_p95 | 7.6 | 11.5 | 17.44 | 12.52 | 1 |
| seam.max_seam_excess_mean | 2.453 | 3.779 | 3.991 | 3.779 | 4 |
| seam.max_seam_excess_p95 | 12.43 | 18.745 | 20.0 | 18.75 | 5 |
| seam.max_tone_step_delta_e (new) | 2.73 | 4.195 | 5.29 | 4.195 | 0 |

The protected colour limits loosened against run 2, as the pre-registered midpoint rule implies once visible recolours exist. The protected deletions are still caught by the component and local ΔE limits.

### Held-out WP8 evaluation (frozen run-3 thresholds `2dcad4b8…`)

The held-out candidates were opened only after the freeze, and the evaluation ran once. The real technical verifier ran in `bounded_drift` mode on every stored image, and agreement was scored against the labels in the inputs file.

**Result: 4 of 16 labels agree.** All four labelled bads are refused. All 12 labelled goods are refused as well (failed or review): fail-closed, but no automatic acceptance.

| Labelled image | Label | Outcome | Main measurements |
|---|---|---|---|
| Qwen native raws C01, C07, C10, C12 | good | failed | best alignment shift 2 px, at the tolerance (fail-closed); tile ΔE00 p95 34-73; structural components 208-9712 px |
| Qwen native raw C03 | good | failed | leak 0.63, edge SSIM 0.48 (the scene outside the support changed) |
| Qwen global C06 | good | failed | shift 2 px; edge SSIM 0.80, Dice 0.91 (limits 0.972 and 0.990) |
| FLUX global C06 | good | failed | edge SSIM 0.51, Dice 0.41, structural component 139 968 px |
| SDXL global C06 | bad | failed (agrees) | edge SSIM 0.44, Dice 0.65 |
| Qwen composites C03, C07, C12 | bad | review (agree) | tone step 44.3-63.3; luma excess mean 4.3-10.2 |
| FLUX composites tags-mug, vi-mug, zh-mug, xml-umbrella, C10 | good | review | tone step 15.6-22.1; luma excess mean 1.6-7.9 |

**Across all rows, labelled or not.**
- Native raws passing as `bounded_drift_verified`: 4 of 9 SDXL and 1 of 10 FLUX.
- Composites passing: 4 of 9 SDXL (tone 2.1-3.5) and none of 10 FLUX (tone 5.6-26.0).

### Noise floor (native raws more than 64 px from the support, the same thresholds)

| Route | Rows passing | What fails |
|---|---|---|
| Qwen-Image | 0/5 | The 2 px shift at the tolerance on 4 rows, and the C03 whole-scene change. Far-field structural components reach 96-49 440 px. |
| FLUX.2 Klein | 4/10 | Changed-pixel components of 1456-7581 px far from the edit (the four mug and umbrella diagnostics, json-lake and C10). |
| SDXL | 5/9 | Structural components and edge SSIM on four rows |

Far from any edit, Qwen raws are displaced and regenerated beyond every synthetic known-good. FLUX raws change object-sized clusters by more than 16 levels.

## Findings

- **What separates on synthetic data (run 3).** All four scopes separate:
  - the local and global metrics, with at least 50% good-side headroom;
  - the protected deletions and the visible protected recolours;
  - the seam defects.

  The seam tone term closes both run-2 seam misses: the chroma-only offset and the step hidden by an edit edge.
- **What the held-out WP8 set shows.** The synthetic known-good set does not cover real-editor drift. With the frozen thresholds, no labelled good image passes. No labelled bad image passes either.
  - **Qwen-Image native raws.** Each is displaced by a best alignment shift of 2 px, which is the tolerance and so fails closed. Each also changes content far from the support: the noise floor fails 5 of 5 rows. Under these metrics, Qwen's native output is not a near-preserving edit, whatever its visual quality.
  - **FLUX.2 Klein composites accepted in the PM review.** Each has a coherent colour step of ΔE00 15.6-22.1 in the ring 5-7 px outside the mask. The raw therefore differs from the source just beyond the support, and the composite shows the source there. This is consistent with the mask-edge fringe noted in the C10 review, but it was not visually re-checked here. The labelled bad Qwen composites measure 44.3-63.3.
  - **Approved global relights by real editors** lose far more edge structure than the synthetic relights: edge SSIM 0.51-0.80 against a limit of 0.972. Under PM triage 2 they go to review, not to automatic acceptance.
  - **SDXL** is the route closest to the synthetic model: 4 of 9 native raws pass and 4 of 9 composites pass. None of them is labelled.
- **Residuals measured on synthetic data** (unchanged from run 2):
  - small objects below about 3% of the long side (detection floor);
  - soft native halos;
  - heavy relights, which fail closed to review.
- **Not retuned.** Retuning on the held-out set would make it a training set. The pre-registration forbids that, so the frozen thresholds stay as measured and are not adopted.

## Decision impact and options (user decision)

Option 1 of attempt 1 (a second synthetic calibration) is done. Its synthetic goal was met, but its thresholds refuse every real known-good. The remaining options:

1. **Calibrate on real editor output, per route (recommended if `bounded_drift` is still wanted).**
   - Labels: the user labels several native raws and composites per route, image by image. The current Qwen labels are a general statement.
   - Thresholds: derived per route from those real goods, plus the synthetic and real bads.
   - Held-out set: a separate real set kept unseen until the thresholds freeze.
   - Cost: user review time, and probably a new WP8-style GPU batch to get enough real samples.
   - Precondition, CPU only and cheap: diagnose the Qwen 2 px displacement (a fixed translation, a scale from resize or padding, or a sub-pixel resample). A systematic offset would need an explicit, declared per-route registration step. Without it, Qwen native routes cannot meet any outside-pixel bound.
2. **Keep `pixel_exact` and use the seam check only as a review signal on composite routes.** No `bounded_drift` adoption.
   - What it gives: the luma and tone seam terms already refused the three labelled bad Qwen composites, and composite finals stay pixel-exact outside the mask.
   - Limitation: the FLUX composite fringes would also go to review, so the user should confirm whether those labels hold.
   - What it needs: no new calibration, but the seam check's use as a review-only signal is a PM or user decision.
3. **Learned metric** (LPIPS or DINO as its own service). The held-out failures come from geometric displacement and real regeneration outside the support, which any metric must be calibrated for on real data. A learned metric alone does not remove the need for option 1's real labels.

Until the user decides:
- every tracked profile keeps `preservation_mode: pixel_exact` (written explicitly);
- no route declares a `bounded_drift` threshold set;
- a `bounded_drift` request on such a route is refused before the editor call.

The run-3 thresholds (`2dcad4b8…`) are recorded evidence, not an adopted configuration.

## Attempt 3: Qwen displacement and the real-data labelling package (decision 159b)

Evidence type: CPU measurement on the stored WP8 and qualification raws, plus inspection of the pinned diffusers `e0118ade` and WeeLLM `de0fa799` source. No GPU, network or provider call. The task file's attempt-3 section has the research rows, the full tables and the commands.

**Tool.** `scripts/bounded_drift_realdata.py displacement`:
- windowed phase correlation per 256 or 512 px luma tile, refined to 0.05 px (Guizar-Sicairos et al. 2008), clear of the support;
- a robust affine fit per axis;
- the far-field difference before and after removing the fitted translation (diagnosis only).

Measured estimator error: at most 0.025 px on 128-256 px tiles.

Reports, `<worktree>/.tmp/calibration/`:
- `displacement-a3.json`: sha256 `ce78d7b0…`;
- `displacement-a3-512.json`: sha256 `299a1d86…`.

| Route | Translation (x, y) | Scale | Far over-16 fraction, before → after registration |
|---|---|---|---|
| Qwen-Image, WP8 (condition 1248x832 for a 1536x1024 source) | x -1.1 to -2.7 px; y -0.1 to +1.0 px | 0.998-0.999 | C01 0.056 → 0.038; C10 0.149 → 0.111; C07 0.244 → 0.171 |
| Qwen-Image, qualification 1536x1024 | x -0.4 to -1.5 px; y -0.5 to +0.8 px | about 1.000 | – |
| Qwen-Image, qualification 2048² (condition 1024²) | x -2.7 to -3.3 px; y -0.4 to +1.4 px | about 1.000 (one row 1.002; fitted only at `--min-peak 0.05`, 20 of 169 tiles) | – |
| FLUX.2 Klein (10 local rows) | ≤ 0.04 px | 1.000 | ≤ 0.026 |
| SDXL (8 rows) | ≤ 0.13 px | 1.000 | – |

**Findings.**
- **The Qwen-Image native raws are displaced** by a mostly leftward translation and a slight contraction. SDXL and FLUX raws, measured by the same tool, are not.
- **The source-derived explanations are refuted.**
  - A half-token offset from zero-centred RoPE grids predicts -1.85 px on both axes at 1248x832 and -8 px at 1024². The measurements are x-dominant and about -3 px at 1024².
  - The VAE's `ZeroPad2d((0, 1, 0, 1))` acts on both axes alike.
  - WeeLLM does not resize these sizes.
- **The only adapter-side factor is our canvas mismatch.** Our Qwen adapter passes the source size as the target but `condition_resolution` 1024. The pipeline therefore encodes the condition at a smaller canvas (`calculate_dimensions`), and the largest shifts grow as that canvas shrinks.
- **The cause is not settled on CPU.** Whether the mismatch causes the shift, or the model's regeneration geometry does, needs a GPU run with matched canvases.
- **Registration does not rescue Qwen native.** It removes only about 30% of the far-field change, which stays about 9-21 times FLUX's on the same cases (FLUX 0.004-0.008). Removing scale as well leaves 0.033-0.172 (review 3 affine check). Qwen native also regenerates texture far from the edit.

**Proposed fix (PM decision, GPU requalification; not applied).**
- **Change.** Make the adapter's condition canvas equal the target canvas: derive `condition_resolution` (1248 for 1536x1024, 2048 for 2048²), or refuse a mismatch using `qwen21_condition_geometry(...).canvases_match`.
- **Cost.** About 1.5 times the condition tokens at 1536x1024, and 4 times at 2048².
- **Acceptance.** A matched-canvas rerun measured with this tool shows |t| ≤ 0.5 px. Otherwise Qwen native stays `pixel_exact` or review-only.

**Labelling package.** In the main checkout's `.tmp/r3p-labels/`:
- **Files:**
  - `labels.csv`, sha256 `f4160565…`;
  - `index.html`, the contact sheet with a flicker toggle, label buttons and a CSV export;
  - `manifest.json`, sha256 `1527b931…`.
- **Items:** 36, all digest-verified and referenced by path only:
  - SDXL composite finals: 9;
  - FLUX native raws: 10;
  - Qwen native raws: 5;
  - global relights: 3;
  - SDXL native raws: 9.
- **Split:** the attempt-2 held-out run measured every stored WP8 candidate. So every item is flagged `held_out_3_seen=yes`, `split=calibration`, and none may join a future test split.

**Pre-registration** (summary; the full text is in the task file):
- **Calibration:** per route, from the user's real labels together with the run-3 synthetic sets, using the run-3 derivation rule. A route needs at least 5 real goods and at least 3 bads, and complete resubstitution separation; otherwise it stays `pixel_exact`.
- **Test:** a new GPU batch of at least 10 fresh items per route with at least 3 bads, labelled first and evaluated once. Acceptance: no bad passes, and at least 7 of 10 goods pass (the 7/10 bar is pending PM and user confirmation).
- **Deferred:** the Qwen native calibration (until the fix decision) and the global relight (until more items exist).
- **Never:** retune on the test split.

**NumPy (decision 159c).**
- `numpy==2.5.3` is now pinned in `requirements.txt` (the installed version) and is no longer repeated in `requirements-dev.txt`.
- A test keeps every manifest's NumPy pin equal to it.
- `requirements.lock` (the historical foundation snapshot) was not hand-edited.

## 2026-10-07 correction: preservation labels v3

The user labelled the original 36-item package, but its page omitted the edit request and a clear approved-region overlay. Those labels judged overall image quality. They are retained **only as quality-review evidence and must never enter preservation calibration**, even if the item/image digests match. The earlier package and its hashes above are historical evidence; it is superseded for preservation labelling.

The replacement package uses `bounded-drift-label-package-v3` and browser key `preservation-labels-v3:<labels.csv SHA-256>`. It retains all 36 image identities and held-out flags, and adds:

- The exact row's recorded reviewed edit instructions from its report/job-bound authorization artifact, with the artifact path and SHA-256. Missing context displays `edit request not recorded` and retains the item; corrupt/mismatched context refuses the build.
- Source and output side by side, with the same outline derived only from the approved support mask. The absolute-difference toggle shows unaligned, unamplified absolute RGB differences; it changes no evidence pixels.
- Exactly one local question: “Outside the outlined region, did anything change noticeably compared with the source?” Answers are “no visible change” (`good`), “changed” (`bad`), “unsure”, with an optional note.
- No-mask items state `global edit: the whole image may change` and ask whether scene identity and layout were kept. “kept” stores `good`; “changed” stores `bad`. These items carry `global_edit=yes` and `label_question=global-scene-identity-layout-v3`. Local items use `outside-support-noticeable-change-v3`.

The sheet digest changes with these new columns, giving a new package identity. Saved entries require both the output digest and question ID to match; v2 storage is never read or migrated. The export carries `package_id` and `label_question`. The future N3 ingestion must reject missing/old question IDs, compare every non-label field with this new sheet, and revalidate all bound image/request files before scoring. Global items must be scored separately. No ingestion, relabelling or calibration was performed by this fix.

Output is in `<worktree>/.tmp/r3p-labels-v3/`, inside the session's writable boundary; the images remain relative links into canonical read-only `runs/` evidence. The [task handoff](../../tasks/R3_BOUNDED_DRIFT_TASK.md#2026-10-07-preservation-label-page-v3-fix-sol-61-tier-2) records research, audits, commands, hashes and targeted mutations. CPU tests execute the generated page with a labelled Node DOM/storage double. Browser rendering is `not_run` because no browser is connected. Independent high-risk review is pending.

## Validation still required

- The user's choice among the options above; any new calibration is pre-registered first.
- Under option 1 (chosen): new preservation labels for the v3 package (the old labels are quality-only), the PM's decision on the Qwen matched-canvas fix with its GPU rerun, and the test-split GPU batch.
- The profile flip (phase A) and the decision 156 profile strategies. These are blocked on calibrated thresholds. The NumPy runtime pin was added in attempt 3 (decision 159c), pending review.
- Linux determinism of the metrics: Ubuntu CI. The golden report digest was regenerated for report schema v2 on Windows only.
