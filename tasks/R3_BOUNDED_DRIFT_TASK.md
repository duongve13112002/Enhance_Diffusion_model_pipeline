# R3-P: optional pixel-exact preservation with a deterministic bounded-drift check

## Task brief

- **Task name:** R3-P bounded-drift preservation (user decision 153, 2026-10-06).
- **Responsible role:** AI Engineer and Developer.
- **Task difficulty and assigned model:** hard, high-risk (evidence binding, result gate, architecture). Claude-only mode (Codex usage limit until 2026-10-10): Claude Code, Opus 5.5, `.claude/agents/opus-implementer-xhigh.md` (edits evidence-hashed shared code), tier 3 attempt 1. A Gemini 3.8 Flash pre-mortem (agy, restricted account) precedes the code (decision 130).
- **Reasoning effort and reason:** xhigh; a wrong gate rule silently turns a fail-closed system into an overclaiming one.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** make pixel-exact preservation optional, the new default, while a deterministic, CPU-only `bounded_drift` check replaces it. This verifies "the content did not change much" instead of assuming it. Whole-frame editors (Qwen-Image-2.1, `mask_encoding: none`) then run `native_only`, so composite clipping (ghosts, seams) disappears.
- **User intent (decision 153, verbatim meaning):**
  - The corrected images are themselves text-to-image outputs. End users never see the source pixels; they care that the output matches the prompt and the content does not change much.
  - Small pixel changes are acceptable.
  - Implement B (the deterministic check) and then A (flip the default; Qwen `native_only`), as Fable advised.
  - An approved global edit may pass automatically when the visual verifier confirms the target and the structural metrics show no lost or added object. Colour metrics are exempt for it.
  - This overrides Fable's "always NEEDS_REVIEW" for global edits.
- **Current status:** PLANNING. The base is main `4d572c9`.
- **What was already done:**
  - Fable 5.1 advice, two answers; the summary is below.
  - The PM code inspection:
    - `PolicySettings.preservation_mode: pixel_exact|semantic` (`config.py:4037`, default `pixel_exact`).
    - `CorrectionPreservationSettings.strategy: native_only|deterministic_composite` (`config.py:4264-4330`); ordered routes must share one strategy (`:4396`).
    - `result_gate.py:106` (pixel_exact without exact evidence gives UNSUPPORTED).
    - `support_assembly.py:500-509, 1116-1126`.
    - `technical_verifier.py:111-136, 376-536`: per-pixel absolute difference, `pixel_change_threshold` (dev 0), `max_outside_support_change_ratio` (dev 0.02), `max_protected_change_ratio` (dev 0.0); approved global edits skip the outside-support check at `:431`.
    - `correction_pipeline.py:1030-1050` (exact evidence).
  - Evidence that motivates this: `tasks/R2_QWEN_RERUN_TASK.md:550-560`, `tasks/STATUS.md` (the Qwen rejection analysis).

### Design (Fable 5.1 advice, accepted by the user; the implementer may refine with evidence)

1. **Keep one enum.** Add a third `preservation_mode` value named for what is verified, `bounded_drift`, and make it the default only after calibration (step 6). Do not add a boolean that maps onto the enum. `pixel_exact` keeps every current path unchanged, including the UNSUPPORTED refusal. `semantic` (VLM-only) stays and is reported honestly.
2. **The `bounded_drift` technical check** runs on the delivered image (the raw candidate for `native_only`, the composite for composite routes). It covers the non-support area and, with stricter thresholds, each protected region. It is deterministic and CPU-only, with no model.
   - **Gross leak:** changed-pixel ratio with its own tolerant per-pixel threshold, separate from the SOURCE_REUSE threshold so a VAE no-op is still caught as reuse.
   - **Largest changed connected component** outside support (area fraction and bounding box). It catches small-object deletion or insertion, which a mean ratio dilutes.
   - **Structure:** grayscale downsampled to a configurable long side; mask-weighted SSIM of the gradient or edge map, plus Sobel edge-map agreement (Dice).
   - **Colour:** mean and p95 CIEDE2000.
   - **Global shift:** phase correlation at the downsampled scale. It is always reported and tolerated up to a configurable pixel count. It is never used to compensate other metrics beyond that tolerance.
   - **Region report:** per protected region, plus the worst tiles of a configurable tile grid over the non-support area.
3. **Approved global edits.** The current skip at `technical_verifier.py:431` becomes a relaxed-threshold path, not a skip. Structural metrics and the largest-component metric still apply with the global profile's thresholds; colour metrics are exempt. The gate passes a global edit only when the visual verifier confirms the target and the structural metrics pass (decision 153b). Protected regions keep their own thresholds in every mode.
4. **Composite routes:** a deterministic seam metric (edge agreement in the boundary band between the raw and the composite). A seam above threshold gives NEEDS_REVIEW with the raw retained. Never switch strategy per request; the strategy stays a route setting.
5. **Evidence class (an allowlist).** Every final decision, sealed report and delivery shows `preservation_evidence_class`:
   - `pixel_exact_certified`;
   - `bounded_drift_verified`;
   - `semantic_only` (VLM only);
   - `unverified`.

   **Gate rule:** `PASSED_AUTOMATED_CHECKS` requires `pixel_exact_certified` or `bounded_drift_verified`, plus the visual verifier's target verdict. `semantic_only` reaches at most NEEDS_REVIEW. Keep "hits the target" (visual) and "content did not change much" (preservation) as two separate gates and two reported axes. Never print "exact" or "preserved" without the class.

   **Evidence binding:** bind the metric values, the thresholds, the downsample and tile parameters, the route profile hash, the mask hashes and the raw and final hashes into the evidence, so a threshold change invalidates earlier verification.
6. **Calibration in shadow mode.** Record a note under `docs/note/` and update its index.
   - Compute every metric on synthetic pairs built from the WP8 sources:
     - **known-good:** JPEG recompression, mild noise, gamma ±10%, 1 px shift, VAE-like blur;
     - **known-bad:** small-object deletion or inpaint, a pasted foreign patch, a background recolour, a text-patch scramble, a 3 px shift.
   - Set thresholds between the two distributions with a margin.
   - Then evaluate once, as held-out data, on the stored WP8 raw and final candidates (`runs/r2-editor-comparison/wp8-final-e/` and `wp8-final-q/`, read-only). Include the Qwen raws the user accepted by eye.
   - Report the agreement rates. Measure the Qwen noise floor far from the edit region to confirm the metrics sit above the VAE floor.
   - If the good and bad distributions overlap on these metrics, stop and report: a learned metric (LPIPS or DINO as its own service) would then be required. That is a user decision.
7. **Flip the default (A)** after step 6. Changes:
   - `preservation_mode: bounded_drift` in `configs/dev.yaml`, `configs/linux-h200.yaml` and the tracked examples, written explicitly (no hidden source default for a material setting);
   - the Qwen Images Edit route `native_only`;
   - per-route thresholds in the profiles.

   - The FLUX.2 Klein Images Edit route also becomes `native_only` (user decision 154, 2026-10-06: FLUX is a native text-to-image and reference model like Qwen, so its alpha mask is not treated as a hard guarantee).

   SDXL inpainting keeps its current strategy unless the evidence supports a change; record the choice. The ordered-routes-share-one-strategy rule (`config.py:4396`) must still hold, or be revised with a stated reason (SDXL composite and FLUX/Qwen native in one ordered chain is the likely conflict).

### Invariants (safety-bound, unchanged in every mode)

- `reference_asset_paste` and `generated_region_reinsert` stay `Literal[False]`.
- The raw candidate is always retained and hashed. A composite never replaces the raw in evidence, and the composite mask is never derived from the candidate (no adaptive composite: rejected as a silent expansion of edit permissions).
- A global edit still requires `allow_global_edit` and approved global region IDs.
- Protected regions always run. No-op, review, unsupported and failure paths stay.
- Mask dilation and resolution transforms exist only with a composite, or are declared as whole-frame transforms with their own evidence.
- The preservation mode is recorded per request and never downgraded at runtime. A missing threshold never means "pass".
- Identity or face drift is not detectable cheaply. If the planner marks an identity goal and no identity verifier is configured, the result is NEEDS_REVIEW (a named residual), never a silent pass.

### Scope and affected files (expected; confirm by reading)

`technical_verifier.py`, `result_gate.py`, `correction_pipeline.py`, `support_assembly.py`, `deterministic_composite.py` (seam metric), `config.py` (settings, validation), `contracts.py`/`editor_contracts.py` if the enum lives there, report and WP8 report code that prints preservation, `configs/*.yaml` and the examples, docs (`docs/editors.md`, `configs/README.md`, `docs/architecture.md`), tests. A new module for the metrics is preferred (for example `bounded_drift.py`). Use only libraries already in the project environment (Pillow, NumPy if present; verify versions). No new dependency without the PM's approval.

### Configuration impact

| Setting | Schema and source | Profiles |
|---|---|---|
| `policy.preservation_mode` gains `bounded_drift` and becomes the explicit default after calibration | `config.py` `PolicySettings`, `contracts.py` | dev, linux-h200, every tracked example that sets the policy |
| Per-route bounded-drift thresholds: local, global and protected sets; per-pixel tolerance; downsample long side; tile grid; shift tolerance; seam threshold | new validated model under `correction.preservation.<route>` or the technical verification profile (the implementer chooses and justifies) | every route profile; every value explicit, nothing hidden in source |
| Qwen route `strategy: native_only` | `CorrectionPreservationSettings` | dev and the Qwen examples |
| The evidence class is a protocol constant, not a setting | report and gate contracts | none |

Every new value needs validation, a profile entry and a non-default override or failure test.

### Acceptance criteria

1. The metrics module is deterministic (identical output for identical bytes on Windows and Linux), bounded in CPU and memory by validated limits, and honours cancellation and deadlines like the existing technical checks.
2. The gate follows the evidence-class rules. Hypothesis properties show that no input yields `PASSED_AUTOMATED_CHECKS` without an allowed class and a visual target pass, and that `semantic_only` never passes automatically.
3. A tracked test table turns the pre-mortem catalogue into tests.
4. The calibration note is recorded, with the synthetic generators as tracked test or tool code. Thresholds sit in the profiles with a citation of the note.
5. `pixel_exact` behaviour is unchanged (existing tests pass untouched, except tests that assert the old default, which change with a stated reason).
6. The configuration audit covers every new value. Every retained literal is classified.
7. Checks: ruff, ruff format, flake8, mypy (CI scope), delta tests at most `-n 2`, 3-10 targeted mutants with `-o pythonpath=<tree>` and an origin assertion.
8. Docs are updated once at acceptance, including the AGENTS.md and CLAUDE.md section 10 "Pixel integrity" wording. The user approved the direction in decision 153; write the exact wording change in the completion report so the PM can confirm it.
9. The hash-scope impact is listed. The PM requalifies at the R3 batch merge.

### Constraints and security cautions

- `.secrets/` is never touched. Use the canonical `.venv` read-only, with `PYTHONDONTWRITEBYTECODE=1`, `PYTHONNOUSERSITE=1`, pytest `-o pythonpath=<worktree>/src` and an origin assertion. TEMP and basetemp go under the worktree `.tmp/`.
- No GPU, network or installs. Read `runs/` read-only; never write there.
- No commits (the PM commits). At most 2 pytest workers (laptop heat; a GPU requalification may be running).

### What must not be repeated

The Fable consultation, the R2 evidence runs, and any WP8 regeneration. The WP8 Qwen rerun with `native_only` is a later, separate PM step after the merge.

## Pre-mortem (Gemini 3.8 Flash via agy)

The full catalogue is in [R3_BOUNDED_DRIFT_PREMORTEM.md](R3_BOUNDED_DRIFT_PREMORTEM.md): job `premortem-bounded-drift-1006b`, restricted account, 0 denied actions. It was written against the brief before decision 154, so its "FLUX keeps composite" wording is outdated. Turn every attack (ATK-*) into a row of a tracked test table. Each row is a test, or a named residual with a documented limit test (see below).

### PM triage of the pre-mortem (binding on attempt 1)

1. **Shift (design flaw 2, ATK-MBS-07).** Replaces the "never compensate" sentence of design item 2.
   - Search integer alignments within the configured shift tolerance (±N px at full resolution, applied consistently to the downsampled grids). Every metric runs on the best-aligned pair.
   - Report the chosen shift. A best shift at or beyond the tolerance fails.
   - Alignment never crosses into the support mask: shift the masks with the image and drop pixels that leave the frame.
2. **Global edits (design flaw 3).** For an approved global edit, the comparison area is the whole frame minus nothing.
   - Run whole-frame structural metrics only, with the global threshold set: aligned edge-map SSIM, edge Dice, and the largest structurally-changed component, meaning edge appearance or disappearance and not colour. Colour metrics are reported but exempt.
   - The intended edit (lighting, weather, style) is expected to change colour more than structure. A structural-change edit fails, which gives NEEDS_REVIEW: an accepted, fail-closed limit.
   - Protected regions keep their own strict thresholds, colour included.
3. **Seam metric (design flaw 4).** Measure continuity across the composite boundary: the gradient discontinuity on the support boundary in the composite, compared with the same band in the raw candidate. Never measure raw-versus-composite agreement inside the feather band. It is `not_applicable` for `native_only` (ATK-GEL-07).
4. **Ordered routes with mixed strategies (design flaw 1, ATK-CFG-01).** `configs/dev.yaml` orders `[flux2-klein-images-edit, sdxl-images-edit]`; decision 154 makes FLUX `native_only` while SDXL keeps the composite. **This is pending a user answer.** Build phases B1-B3 first; the PM sends the answer by message before you change `config.py:4396` or the profiles. Until then, do not touch that validator.
5. **Small objects and local colour (ATK-MBS-01/03/04/05/08).**
   - The largest-component check has an absolute pixel floor as well as a canvas fraction (both configurable). Tiles report p95 over the tile's non-support pixels, plus a maximum local ΔE00 over a small window.
   - Add a boundary band just outside support with its own stricter leak threshold (native halo).
   - Tiles with fewer than a configurable minimum of outside pixels merge into a neighbour.
   - Fine texture swaps and single-glyph text edits (ATK-MBS-02/04) and 1-px structures below the downsample scale (ATK-MBS-06) may stay undetectable. If so, record them as named residuals, with tests that pin the documented limit. Never claim coverage.
6. **Input parity in every mode (ATK-MSB-04/05/06/07).** `native_only` must apply the same candidate format gates the composite path applies: EXIF orientation, alpha extrema (255, 255), colour signature/ICC parity, 8-bit depth, size equality. Reuse the existing validators rather than duplicating them.
7. **Vacuous inputs (ATK-MSB-01/02/03).**
   - A local edit whose support leaves 0 outside pixels is refused, whatever the mode.
   - Support/plan area binding stays as today.
   - A protected region that intersects support is refused at assembly (NEEDS_REVIEW), never clipped. Verify what `support_assembly.py` does today, and keep or tighten it.
8. **Gate (ATK-GEL-01..06).**
   - The evidence class is computed from measured decoded pixels, never from a capability flag. `pixel_exact_certified` requires 0 changed outside pixels measured by the verifier.
   - Today `preservation_mode: semantic` can reach PASSED (`result_gate.py:106`). After this change it reaches at most NEEDS_REVIEW (`semantic_only`). This is an intended, documented behaviour change.
   - The threshold digest and route profile hash are bound into the report and re-checked by the gate.
9. **Numerics (ATK-NPD-01..05, ATK-GEL-03, ATK-CDF-02).**
   - Use NumPy with explicit upcasting (verify NumPy is in the project environment and requirements; if not, stop and report rather than add a dependency).
   - Fold hue differences modularly. Use one shared geometry function for image and mask resampling.
   - Reject non-finite values (fail). Dice of two empty edge sets = 1.0.
   - Round metrics to a fixed precision before comparison, and record the precision as a protocol constant.
   - Bound memory by processing in strips/tiles under a validated budget.
10. **Threshold sanity (ATK-CFG-02..05).**
    - Every threshold is required (no `None`) and validated within its mathematical range.
    - A separate, documented safety range rejects vacuous values (for example Dice minimum 0, or a gross-leak ratio of 1.0). Classify these limits as `safety-bound` and explain them.
    - A route registered for verification without a complete bounded-drift set fails configuration load when its policy is `bounded_drift`.
11. **Failure paths (ATK-CDF-01/03/04).**
    - Every loop polls the stop callback.
    - Interruption propagates as the existing deadline/cancel disposition (NOT_COMPLETED), not FAILED.
    - Unexpected metric errors produce a complete report (all check IDs), ending in NEEDS_REVIEW or FAILED as today.

### Phases for attempt 1

- **B1.** The metrics module with tests: the pre-mortem table and Hypothesis properties.
- **B2.** Settings, the verifier and gate integration, and the evidence class and binding, all with `pixel_exact` unchanged.
- **B3.** Calibration tooling and the note: synthetic pairs, then a held-out WP8 read-only, then thresholds into the profiles.
- **A.** The profile flip and strategy changes, after the PM's message on item 4.

If the calibration shows overlap (design item 6), stop after B3 and report.

## Attempt 1 (Opus 5.5, tier 3, Claude-only mode)

### Research evidence

Recorded before the first metric code change (user rule, 2026-10-06, main `cdecd3c`). Web pages were read through the WebFetch tool, which transcribes or summarizes; "raw" below means the tool was asked for a verbatim reproduction of a source file, and every such transcription is cross-checked by an experiment where the column says so.

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| CIEDE2000 computation steps | Sharma, Wu and Dalal, "The CIEDE2000 Color-Difference Formula: Implementation Notes, Supplementary Test Data, and Mathematical Observations", Color Res. Appl. 30(1):21-30, 2005; reference MATLAB `https://hajim.rochester.edu/ece/sites/gsharma/ciede2000/dataNprograms/deltaE2000.m` | raw (tool transcription of the .m file) | `G = 0.5(1 - sqrt(C̄ab^7/(C̄ab^7 + 25^7)))`, `a' = (1+G)a`; `h' = atan2(b, a')` rolled into [0, 2π), and 0 when `a' = b = 0`; `Δh'` folded into [-π, π] and 0 when `C1'C2' = 0`; `ΔH' = 2 sqrt(C1'C2') sin(Δh'/2)`; mean hue: arithmetic mean, minus π when `abs(h1' - h2') > π`, plus 2π when negative, and the sum when a chroma is 0; `T = 1 - 0.17cos(h̄' - 30°) + 0.24cos(2h̄') + 0.32cos(3h̄' + 6°) - 0.20cos(4h̄' - 63°)`; `S_L = 1 + 0.015(L̄' - 50)^2/sqrt(20 + (L̄' - 50)^2)`, `S_C = 1 + 0.045C̄'`, `S_H = 1 + 0.015C̄'T`; `Δθ = 30° exp(-((h̄' - 275°)/25)^2)`, `R_C = 2 sqrt(C̄'^7/(C̄'^7 + 25^7))`, `R_T = -sin(2Δθ)R_C`; `kL = kC = kH = 1`. The PDF itself could not be rendered here (no `pdftoppm`). | documented; verified by experiment (the implementation reproduces all 34 reference pairs, test `test_ciede2000_matches_sharma_reference_pairs`) |
| CIEDE2000 reference test data | `https://hajim.rochester.edu/ece/sites/gsharma/ciede2000/dataNprograms/ciede2000testdata.txt` | raw (tool transcription, 34 rows) | 34 Lab pairs with ΔE00 to 4 decimals, including the hue-wrap pairs 9-15 (`a ≈ ±2.49`, `b ≈ ∓0.001`), the zero-chroma pairs 7-8 and the large-difference pairs 17-20. Stored verbatim as a test fixture. | documented; experiment (cross-checked as above, so a transcription error would show as a mismatch) |
| Hue wrap at 0°/360° | the same `.m` file, lines `dhp = dhp - 2*pi*(dhp > pi)`, `dhp = dhp + 2*pi*(dhp < -pi)` and the mean-hue branch | raw | The modular branch keeps `abs(Δh') <= 180°`, so hues 1° and 359° differ by 2°, not 358°. | documented; experiment (Hypothesis property and a direct pair test) |
| sRGB decoding, sRGB to XYZ matrix, white point, Lab constants | W3C CSS Color 4 sample code `https://raw.githubusercontent.com/w3c/csswg-drafts/main/css-color-4/conversions.js` (`lin_sRGB`, `lin_sRGB_to_XYZ`, `XYZ_to_Lab`, `D65`); scikit-image 0.24.0 `skimage/color/colorconv.py` (`xyz_from_rgb`, `_illuminants['D65']['2']`, `rgb2xyz`, `xyz2lab`, `rgb2lab` defaults) | raw (tool transcriptions) | Decoding: `v/12.92` for `v <= 0.04045`, else `((v + 0.055)/1.055)^2.4`. Matrix (rational, D65): rows `506752/1228815, 87881/245763, 12673/70218`; `87098/409605, 175762/245763, 12673/175545`; `7918/409605, 87881/737289, 1001167/1053270`. D65 white from chromaticity (0.3127, 0.3290). Lab: `ε = 216/24389`, `κ = 24389/27`, `f = cbrt(t)` above ε, else `(κt + 16)/116`. CSS Lab adapts to D50 with Bradford; scikit-image `rgb2lab` defaults to D65, 2° observer, with the older 0.008856/7.787 approximations. Choice: D65 white (sRGB's own white, no chromatic adaptation, as scikit-image) with the exact CIE ε and κ. | documented |
| SSIM definition | Wang, Bovik, Sheikh and Simoncelli, IEEE TIP 13(4):600-612, 2004; `https://www.cns.nyu.edu/~lcv/ssim/ssim_index.m`; scikit-image 0.24.0 `skimage/metrics/_structural_similarity.py` | summary (tool) | `SSIM = ((2μxμy + C1)(2σxy + C2))/((μx² + μy² + C1)(σx² + σy² + C2))`, `C1 = (0.01L)²`, `C2 = (0.03L)²`; Wang's code uses an 11x11 Gaussian window (σ = 1.5) and population statistics; scikit-image defaults to a uniform 7x7 window and the sample covariance (`NP/(NP - 1)`), with population covariance "to match Wang et al. 2004" as an option. | documented |
| Gradient or edge-map SSIM variant | Chen, Yang and Xie, "Gradient-based structural similarity for image quality assessment", ICIP 2006, doi 10.1109/ICIP.2006.313132 | summary (search result) | GSSIM keeps the luminance term on the intensity images and computes contrast and structure on Sobel gradient maps. This task's variant applies the whole SSIM formula to Sobel magnitude maps (no intensity luminance term), because an approved global edit legitimately changes luminance; it uses a masked uniform 7x7 window with population statistics and `L = 255`. Its fitness is an assumption tested by the calibration. | documented (GSSIM); assumption (variant) |
| Sobel operator | `https://en.wikipedia.org/wiki/Sobel_operator` (Sobel and Feldman, SAIL talk, 1968) | summary | `Gx = [[-1,0,1],[-2,0,2],[-1,0,1]]`, `Gy` its transpose, separable as `[1 2 1]ᵀ[1 0 -1]`; magnitude `sqrt(Gx² + Gy²)`. No normalization is fixed by the source; this task divides each kernel by 8 so a ramp of slope s gives magnitude s. | documented (secondary source) |
| Dice coefficient for edge maps | `https://en.wikipedia.org/wiki/S%C3%B8rensen%E2%80%93Dice_coefficient`; Dice, Ecology 26(3):297-302, 1945; Sørensen 1948 | summary | `DSC = 2|X∩Y|/(|X| + |Y|)`. The source does not define two empty sets (0/0); this task uses 1.0 (PM triage 9), a protocol convention. The edge Dice here counts an edge as matched when the other map keeps at least half the edge threshold there (hysteresis), so a softened edge is not an edge loss. | documented; assumption (empty-set convention and hysteresis) |
| Phase correlation for integer shift | `https://en.wikipedia.org/wiki/Phase_correlation` (Kuglin and Hines, Proc. IEEE Int. Conf. Cybernetics and Society, 1975, pp. 163-165) | summary | Normalized cross-power spectrum and inverse FFT peak; it assumes a circular shift and needs windowing or padding, and it uses the whole frame. A masked comparison that excludes the support region is not part of the method. PM triage 1 replaces it with an exhaustive integer search within ±N px over outside pixels only, which is exact and excludes support. Phase correlation is therefore not used. | documented; design decision (triage 1) |
| Connected-component labelling, 4- vs 8-connectivity | SciPy 1.18.0 `scipy.ndimage.label` docs (default cross, 4-connectivity; `generate_binary_structure(2, 2)` for 8); scikit-image 0.26.0 `skimage.measure.label` docs (default full connectivity, 8 in 2D); Rosenfeld and Pfaltz, JACM 13(4), 1966 (citation only) | summary | Both conventions are standard. Neither library is installed. This task labels 8-connected components with a run-length union-find: diagonal contact merges, so a component is never split into smaller (passing) pieces. | documented; experiment (labelling matches a brute-force flood fill in tests) |
| Installed libraries and dtype behaviour | `.venv` probe `.tmp/research/numpy_probe.py` (scratch, deleted at handoff), NumPy 2.5.3, Pillow 12.3.0, Python 3.12.10; NumPy 2.5 `numpy.sum` notes | experiment (probe output); documented (notes) | `uint8` subtraction wraps (10 - 20 = 246) so all differences upcast to `int16`; `cumsum(uint8)` returns `uint64` and `sum(bool)` returns `int64`, so every reduction passes `dtype=np.int64`; `np.minimum.at` is unbuffered; `np.quantile(..., method="inverted_cdf")` returns an element; `np.asarray(PIL RGB)` is a read-only `(H, W, 3) uint8`; `arctan2(0, 0) = 0`; `np.rint` rounds half to even. Float `sum` uses partial pairwise summation whose precision depends on the axis. `scipy`, `scikit-image`, `opencv-python` and `colour-science` are absent. | experiment; documented |
| Cross-platform float reproducibility | NumPy issue #23523 (AVX-512 results differ from non-AVX-512 for sin, cos, exp) and PR #19478 (SVML, at most 4 ULP) | summary (search) | Transcendental ufuncs can differ by about 1 ulp across CPUs. Therefore ΔE00 is quantized to 0.01 per pixel, ΔE statistics use exact integer sums, structure uses only `+ - * / sqrt` (correctly rounded), and every metric is rounded to `METRIC_DECIMALS = 6` before comparison. A value within a few ulp of a quantization boundary can still flip (named residual). | documented (summary) |
| Grayscale conversion | Pillow 12.3.0 docs `Image.convert` (`L = R*299/1000 + G*587/1000 + B*114/1000`, ITU-R 601-2); Pillow 12.0.0 `src/libImaging/Convert.c` macro `L24` (`19595, 38470, 7471`, `+ 0x8000`, `>> 16`) | summary (docs); raw (macro) | The metrics use the same fixed-point integer luma, so grayscale is exact and matches Pillow (probe: (200, 100, 50) gives 124 both ways). | documented; experiment |
| Perceptual scale of ΔE (safety ranges and the run-2 visibility rule) | Mokrzycki and Tatol, "Colour difference ΔE - a survey", Machine Graphics and Vision 20(4):383-411, 2011 | summary (search) | Below 1 not noticed, 3.5-5 a clear difference, above 5 different colours. Used to bound the safety ranges and, in calibration run 2, as the pre-registered visibility rule (`VISIBLE_DELTA_E = 3.5`: a synthetic defect is decisive only at or above it). The thresholds themselves come from calibration. | documented (summary); assumption |
| Seams of the hard-edge composite | project note `docs/note/N035-deterministic-composite-real-raster-review.md` | raw (repo file) | Dev uses `inner_feather_px: 0`; where an editor changes the silhouette the hard edge leaves a thin ghost outline at the mask boundary. The seam metric therefore measures excess gradient in a band straddling the boundary of the composite relative to the raw. | documented (project live experiment) |
| Reused project validators | `src/image_correction/deterministic_composite.py` (`canonical_rgba8`, `candidate_color_interpretation`, `resize_rgb`, `CompositeInterruptedError`) at base `4d572c9` | raw (repo source) | `canonical_rgba8` refuses EXIF orientation other than 1, non-RGB/RGBA modes, palette transparency, alpha extrema other than (255, 255), PNG bit depth other than 8, multiframe and ambiguous colour metadata; `candidate_color_interpretation` refuses a colour signature mismatch except an untagged candidate for an sRGB-chunk source. | source-verified |
| Property testing | Hypothesis 6.168.3 in `.venv`; `tests/conftest.py` profiles `ci` (derandomized) and `explore` | raw (repo) | Properties run under the derandomized `ci` profile by default. | source-verified |

### Synthetic calibration run 1 and the run-2 pre-registration

Written after run 1 and before run 2. The held-out WP8 candidates were not opened by any run; only the WP8 source images and support masks feed the synthetic pairs.

**Run 1** (`.tmp/calibration/synthetic-1.json`, thresholds `3bcaf66d…`, exit 1): overlap. Five sources (1536 px long side), 100 decisive samples. Local goods passed 28/35 (all 7 cd22 goods fail `tile_delta_e_p95`: worst good 31.36 is above the safety cap 25); local bads detected 25/25; protected bads 8/10 (`protected_deletion` missed on 2e7b and 6118); global goods 20/20, global bads 17/20 (`object_deletion` missed on 6118, a8c4 and cd22); seam 15/15 and 15/15. Most midpoints sit within 0.5% of the worst good (for example `max_leak_ratio` 0.128517 good vs 0.129022 bad).

**Diagnosis** (scratch `.tmp/diag_defects.py`, deleted at handoff; the mean CIEDE2000 of each defect against its own base inside the defect region; 3.5 is a clear difference per the research row on perceptual ΔE):

| Finding | Evidence | Class |
|---|---|---|
| The known-good stand-in edit bleeds a 2 px half-blend outside the support | Mean ΔE00 in that halo 3.5-21.5 (cd22 21.5); cd22 `shift_1px` (0 drift elsewhere) still has tile p95 26.21. The brief's known-good list has no out-of-support change, and the boundary band exists to catch exactly this halo. | generator defect |
| Deletions placed at maximum gradient energy erase fine texture, not objects | Local deletion ΔE00 3.42 and 4.24 on 6118 and 2e7b (outside-change component 0 px); protected deletions 2.19-3.23 on four of five sources, so the region looks unchanged. This is the ATK-MBS-02 residual class (texture swaps), not a known-bad. | generator defect |
| Global defects sit on the dusk relight, which already loses edges by the metric's definition | Dusk alone: structural component up to 784 px, edge Dice down to 0.980. Visible global deletions (ΔE00 16.7 and 17.5 on cd22 and a8c4) hide inside that structural loss. Triage 2 makes a structure-changing global edit fail closed (NEEDS_REVIEW), so dusk is outside the auto-pass envelope, not a known-good. | generator defect (label) |
| Seam ghost and brightness defects end 3 px outside the support | The raw then carries the same step 3 px out, inside the 3 px seam band, so the seam excess partly cancels (c41a step: 12.16 vs good 11.84). | generator defect |
| Thresholds sit at a midpoint with no margin for the good side | Any bad just beyond the worst good pins the limit there. | derivation defect |
| Genuine limits that remain | Texture-only deletions and 1-2 working-pixel structures (ATK-MBS-02/06). | named residuals |

**Run-2 rules (fixed before running; run 2 is the last synthetic run of this attempt, whatever it shows):**

1. Known-good edits change only the support. The 2 px halo becomes a non-decisive probe (`native_halo_2px`) that is reported but sets no threshold.
2. Every content defect records its magnitude: the mean ΔE00 against its own base inside the defect region. A defect is decisive only when the magnitude is at least `VISIBLE_DELTA_E = 3.5`; otherwise it is a reported probe. Geometric defects (the 3 px shift) are decisive by definition. Deletions and the protected region are placed where the content stands out from its border (maximum core-to-ring contrast), so a deletion removes an object.
3. Global known-goods are the warm relight, the soften-desaturate edit, the compound regeneration and the warm relight followed by the compound regeneration. Global defects sit on that last one. The dusk relight is a non-decisive envelope probe, expected to fail (NEEDS_REVIEW).
4. Seam defects are applied to the whole raw (a +32 brightness step, a 12 px box blur and the 6/4 px offset), so the step exists only in the composite. Their magnitude is measured in the inner seam band.
5. A threshold never sits closer to the worst good than the run-1 headroom (`NON_SEPARATING_HEADROOM`, already declared in run 1); it is placed at the midpoint to the nearest decisive bad beyond that bound, else at the bound. This can only add missed bads, never hide one.
6. Overlap means any known-good failing or any decisive bad missed. If run 2 overlaps, B3 stops: no held-out run, no noise floor and no profile thresholds, so the held-out set stays unseen for the user's decision.

### Calibration run 2 and the stop (B3)

Run 2 followed the pre-registered rules above: `.tmp/calibration/synthetic-2.json`, sha256 `e627b966704c9e19713907fa53293226b9107c4a91f89216d9ca98067743b1dc`, thresholds `b0d61724…`, 334 s, exit 1. Run 1 is `.tmp/calibration/synthetic-1.json`, sha256 `11ca143422a5176671f8ce8bed7061ba33acf13659d213d643c73cad48029c37`.

**Result: not separated.**

| Scope | Goods passed | Decisive bads detected |
|---|---|---|
| Local | 35/35 | 23/23 |
| Global | 20/20 | 20/20 |
| Protected | – | 4/4 deletions; the protected recolour is a **coverage gap** (no visible sample: ΔE00 1.2-2.7 for +10° hue) |
| Seam | 15/15 | **13/15** (missed: the c41a brightness step and the 2e7b offset) |

- **Why the seams were missed.** The metric compares luma gradients only. The stand-in edit's own edge on the support boundary also hides a step that lowers that edge.
- **What was not run.** Under rule 6, B3 stopped: no held-out WP8 evaluation, no Qwen noise floor and no profile thresholds. The held-out set stays unseen for the user's decision.
- **Phase A was not started.** That covers the profile flip and the decision 156 dev strategies.
- **Where the details are.** [N057](../docs/note/N057-bounded-drift-calibration.md) holds:
  - the 24-row derivation table;
  - the probes (dusk relight, native halo, detection floor);
  - the findings;
  - three options for the user; option 1, a second calibration attempt, is recommended.

### Completion report

**Work completed.**

New files:
- `src/image_correction/bounded_drift.py`. It holds:
  - the threshold models: `common`, `local`, `global_edit`, `protected` and `seam`, with every field required and safety ranges;
  - the report and evidence models;
  - the threshold and route-profile digests;
  - the protocol and safety constants.
- `src/image_correction/bounded_drift_metrics.py`. The deterministic NumPy metrics cover:
  - an integer alignment search within the shift tolerance, over outside pixels only;
  - changed-pixel leak and a boundary band;
  - 8-connected components after an opening;
  - tiles with sliver merge;
  - local-window CIEDE2000, quantized to 0.01;
  - edge-map SSIM and edge Dice on a downsampled luma grid;
  - the structural component, protected regions and seam excess.

  It also has a working-memory budget, stop polling at every loop and `delta_e00_rgb`.
- `src/image_correction/bounded_drift_calibration.py`. This holds the synthetic generators, the two-pass threshold derivation and the separation summary. The held-out evaluation and the noise floor are built and tested but were not run on WP8.
- `scripts/bounded_drift_calibration.py`. A CLI with `synthetic` and `held-out`. It is create-only, checks the import origin and contains every path in the project. `held-out` refuses a calibration that did not separate.
- The note: `docs/note/N057-bounded-drift-calibration.md`, its inputs file `N057-bounded-drift-calibration-inputs.json`, and the index row in `docs/note/README.md`.
- Tests:
  - `tests/bounded_drift_fixtures.py`;
  - `tests/unit/test_bounded_drift_metrics.py`, `test_bounded_drift_calibration.py` and `test_bounded_drift_premortem.py` (the tracked pre-mortem table);
  - `test_technical_verifier_bounded_drift.py`, `test_result_gate_preservation.py`, `test_correction_pipeline_bounded_drift.py`, `test_composition_bounded_drift.py`, `test_config_bounded_drift.py` and `test_candidate_mixed_strategy.py`.

Modified files:
- `contracts.py`: `PreservationModeName` gains `bounded_drift`.
- `config.py`:
  - the policy mode uses the new type;
  - an optional per-route `technical_verification.<route>.bounded_drift`, dropped from the dump when absent, so existing configuration digests are unchanged;
  - decision 156 removes the one-strategy rule;
  - `bounded_drift` mode requires a threshold set on every verified route.
- `technical_verifier.py`:
  - `PreservationEvidenceClass`, assigned from measured pixels and enforced by the report validator;
  - the bounded-drift check, and the composite seam check on composite finals;
  - candidate-format parity in every mode;
  - refusal of a full-canvas support;
  - the stop control.
- `result_gate.py`:
  - target and preservation are separate gates;
  - automated acceptance needs an allowed class;
  - the threshold and route-profile binding are checked;
  - `semantic_only` and an unverified identity go to review.
- `correction_pipeline.py`, `correction_composition.py`, `candidate_coordinator.py` and `support_assembly.py`:
  - mode and route-profile binding;
  - the bounded pre-call refusal `bounded_drift_thresholds_unavailable`;
  - cancellation reaches the measurement;
  - each attempt records its own strategy and class.
- The hash-scope lists in `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py` and `qwen21_qualification.py`.
- The tracked profiles `configs/linux-h200.yaml`, `configs/external-qwen.example.yaml` and `configs/external-openai-images.example.yaml` now write `preservation_mode: pixel_exact` explicitly.
- Updated existing tests, each with a stated reason in the code:
  - `test_composite_pipeline.py`: a semantic global edit now reaches review (triage 8);
  - `test_technical_verifier.py`: the support leaves outside pixels (triage 7);
  - `test_correction_pipeline.py`: the injected passing report carries measured evidence (triage 8);
  - `test_config_preservation.py`: decision 156.

**Checks.**

Every command used the canonical `.venv` read-only with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. TEMP, TMP, pytest basetemps and the tool caches were all under `<worktree>/.tmp`.

| Check | Command | Result | Label |
|---|---|---|---|
| Ruff | `python -m ruff check src tests scripts` | pass; rerun on the two files edited last | static |
| Ruff format | `python -m ruff format --check src tests scripts` | pass; rerun on the two files edited last | static |
| Flake8 | `python -m flake8 src tests` | pass; rerun on the two files edited last | static |
| Mypy | `python -m mypy` (project scope) | `Success: no issues found in 175 source files` (2026-10-07, after the last edit) | static |
| Delta tests | `python -m pytest -q -o pythonpath=<worktree>/src --no-cov -p no:cacheprovider -n 2 --basetemp <worktree>/.tmp/pytest-delta <modules>` | 4499 passed, 17 skipped (`test_wp12_a2_profiles.py`: profile has no editor section), 68.7 s | unit, contract |
| Tests added after the delta run | the same flags on `test_bounded_drift_premortem.py`, `test_config_bounded_drift.py` and `test_config_preservation.py`, then on the calibration CLI tests | 66 passed; 4 passed, including the new `test_cli_bounds_and_floor_distance_reach_the_measurement` | unit |
| Import origin | scratch probe, parent process and child process | 2 passed: `image_correction` comes from `<worktree>/src` | environment |
| Targeted mutants | scratch `.tmp/mutants/run_mutants.py` (deleted at handoff): one copied-source tree per mutant, an origin assertion in a child process, focused tests only | 8/8 killed (table below) | mutation |
| Synthetic calibration | `scripts/bounded_drift_calibration.py synthetic`, run twice | run 1 overlap; run 2 not separated | CPU experiment |

The delta selection was the new and changed test modules plus every test module that imports a changed runtime module. The log kept the counts but not the module list. Two modules were left out: `test_flux2_private_http.py` and `test_qwen21_capacity_one.py`. In a worktree they fail before reaching the changed code, because they expect `<project_root>/.venv`. That is an environment-only failure; the PM runs them in the main checkout at integration.

| Mutant | Target | Change | Result |
|---|---|---|---|
| M1 | `result_gate.py` | `semantic_only` no longer adds its review reason | killed |
| M2 | `bounded_drift_metrics.py` | an unavailable metric no longer makes the verdict unverifiable | survived at first; killed after the new tracked test `test_an_unavailable_metric_makes_an_unchanged_image_unverifiable` (`mutants-report-replay-2.json`) |
| M3 | `bounded_drift_metrics.py` | a best shift at the tolerance passes | killed |
| M4 | `config.py` | `bounded_drift` needs thresholds on only one verified route (`any` → `all`) | killed |
| M6 | `bounded_drift_calibration.py` | the threshold ignores the good-side bound | killed |
| M7 | `bounded_drift_calibration.py` | an invisible defect is decisive | killed |
| M8 | `bounded_drift_calibration.py` | a coverage gap still counts as separated | killed |
| M9 | `bounded_drift_calibration.py` | probes feed the thresholds | killed |

There is no M5; it is a numbering gap. Reports: `.tmp/mutants/mutants-report.json` (sha256 `cb387d9f…`) and `mutants-report-replay-2.json` (sha256 `2fa00928…`).

**Pre-mortem table.**

`tests/unit/test_bounded_drift_premortem.py` maps all 36 attacks to tests: MBS 8, MSB 7, GEL 7, NPD 5, CFG 5 and CDF 4. The table fails if an attack is added, dropped or renamed, or if a named test disappears.

Five named residuals are each pinned by a limit test:

| Residual | Documented limit |
|---|---|
| R-MBS-02 | Texture swaps within the per-pixel tolerance pass. |
| R-MBS-04 | A stroke edit of about 4 px stays below every limit. |
| R-MBS-06 | 1 px structures below the downsample scale leave no edge cell. |
| R-ICC-1 | Identical non-sRGB profiles are measured as sRGB. |
| R-NUM-1 | A value within a few ulp of a 0.01 quantum may round differently. |

The calibration measured three more limits (N057):
- a small-object detection floor between 23 and 46 px at 1536 px;
- soft native halos up to ΔE00 4.8 pass;
- heavy relights fail closed to review.

ATK-CFG-02 is closed by `test_tracked_profiles_declare_the_preservation_mode`.

**Behaviour changes for the docs at acceptance.** All of these are intended under PM triage 7 and 8:
- **Semantic mode** passes automatically only with measured certified evidence. Otherwise it gives NEEDS_REVIEW with `preservation_semantic_only`.
- **`pixel_exact`** passes only with the measured `pixel_exact_certified` class. A capability flag no longer suffices.
- **Full-canvas support** is refused in every mode: a support that leaves no outside pixel.
- **Bounded-drift pre-call refusals** are advanceable SUPPORT-stage rejections.
- **Composite routes:** the raw candidate of a composite route carries no class. The class belongs to the composite final, and the seam is measured.
- **Interruption** gives CANCELLED or TIMED_OUT, otherwise FAILED with `technical_verification_interrupted`.
- **Identity:** in `bounded_drift` mode, an identity requirement with no identity verifier gives NEEDS_REVIEW with `identity_drift_unverified`.

**Configuration audit.**

Every threshold field lives under `correction.technical_verification.<route>.bounded_drift.<section>.<field>` (`BoundedDriftSettings` in `bounded_drift.py`). Every field:
- is required, with no source default;
- is strict-typed, finite and kept within its safety range.

**Profile status for every threshold field.** No tracked profile declares a threshold set. N057 did not separate the sets, so writing values into a profile would mean adopting uncalibrated thresholds. The test fixture `tests/bounded_drift_fixtures.py` and the N057 inputs file hold values used only for tests and the calibration. Selecting `bounded_drift` without a set fails at configuration load (ATK-CFG-04).

Shared tests:
- **REQ:** `test_every_threshold_is_required`. Removing any field or section fails.
- **DIG:** `test_settings_digest_changes_with_every_threshold`. A non-default value of every field changes the bound threshold digest.
- **RNG:** `test_vacuous_or_out_of_range_thresholds_are_refused`.
- **CFG:** `test_config_bounded_drift::test_non_default_thresholds_reach_only_their_route` (a non-default local and seam value reaches only its route) and `test_invalid_thresholds_fail_configuration_loading`.

| Value | Validation (safety range) | Override or failure tests | Class |
|---|---|---|---|
| `common.per_pixel_tolerance` | int 0..64 | REQ, DIG, RNG (255); `test_residual_texture_swap_below_the_pixel_tolerance_passes` | configurable |
| `common.downsample_long_side` | int 64..4096 | REQ, DIG; `test_residual_thin_line_erasure_below_the_downsample_scale` | configurable |
| `common.shift_tolerance_px` | int 1..4 | REQ, DIG, RNG (0 and 9); `test_one_pixel_shift_is_aligned_and_three_pixel_shift_fails`; mutant M3 | configurable |
| `common.tile_size_px` | int 16..1024 | REQ, DIG; `test_sliver_tile_merges_into_its_neighbour` | configurable |
| `common.min_tile_outside_pixels` | int ≥ 1 and ≤ one tile's area (cross-field) | REQ, DIG, RNG (area + 1); `test_isolated_sliver_tile_is_judged_alone_fail_closed` | configurable |
| `common.boundary_band_px` | int 1..64 | REQ, DIG; `test_boundary_halo_fails_the_band_limit` | configurable |
| `common.local_window_px` | int 3..256 | REQ, DIG; `test_local_colour_flip_fails_local_and_tile_limits` | configurable |
| `common.edge_threshold` | float > 0..64 | REQ, DIG, RNG (0.0) | configurable |
| `common.component_opening_px` | int 0..8 | REQ, DIG | configurable |
| `common.max_working_bytes` | int 16 MiB..8 GiB | REQ, DIG, CFG (1 refused); `test_working_memory_budget_refuses_before_allocation`; `test_working_memory_budget_needs_review_without_evidence` | configurable |
| `local.max_leak_ratio` | float 0..0.5 | REQ, DIG, CFG (0.03 reaches one route; 0.9 refused) | configurable |
| `local.max_band_leak_ratio` | float 0..0.9 | REQ, DIG; `test_boundary_halo_fails_the_band_limit` | configurable |
| `local.max_component_pixels` | int 1..canvas bound | REQ, DIG; `test_small_object_deletion_outside_support_fails` | configurable |
| `local.max_component_fraction` | float > 0..0.5 | REQ, DIG | configurable |
| `local.min_edge_ssim` | float 0.1..1 | REQ, DIG, CFG (0.0 refused) | configurable |
| `local.min_edge_dice` | float 0.1..1 | REQ, DIG | configurable |
| `local.max_structural_component_pixels` | int 1..canvas bound | REQ, DIG | configurable |
| `local.max_structural_component_fraction` | float > 0..0.5 | REQ, DIG | configurable |
| `local.max_delta_e_mean` | float > 0..10 | REQ, DIG | configurable |
| `local.max_delta_e_p95` | float > 0..25 | REQ, DIG, RNG (100) | configurable |
| `local.max_tile_delta_e_p95` | float > 0..25 | REQ, DIG; `test_local_colour_flip_fails_local_and_tile_limits` | configurable |
| `local.max_tile_leak_ratio` | float 0..0.9 | REQ, DIG | configurable |
| `local.max_local_delta_e` | float > 0..40 | REQ, DIG; `test_local_colour_flip_fails_local_and_tile_limits` | configurable |
| `global_edit.min_edge_ssim` | float 0.1..1 | REQ, DIG, RNG (0.0); `test_global_edit_colour_change_passes_structure_and_deletion_fails` | configurable |
| `global_edit.min_edge_dice` | float 0.1..1 | REQ, DIG | configurable |
| `global_edit.max_structural_component_pixels` | int 1..canvas bound | REQ, DIG; `test_global_edit_measures_whole_frame_structure` | configurable |
| `global_edit.max_structural_component_fraction` | float > 0..0.5 | REQ, DIG, RNG (0.9) | configurable |
| `protected.max_leak_ratio` | float 0..0.5 | REQ, DIG, RNG (1.0); `test_protected_region_keeps_strict_limits_in_global_mode` | configurable |
| `protected.max_component_pixels` | int 1..canvas bound | REQ, DIG | configurable |
| `protected.max_delta_e_mean` | float > 0..10 | REQ, DIG | configurable |
| `protected.max_delta_e_p95` | float > 0..25 | REQ, DIG | configurable |
| `protected.max_local_delta_e` | float > 0..40 | REQ, DIG | configurable |
| `seam.seam_band_px` | int 1..32 | REQ, DIG, CFG (3 reaches one route; 0 refused); `test_seam_is_zero_for_a_clean_cut_and_flags_a_ghost_outline` | configurable |
| `seam.max_seam_excess_mean` | float > 0..128 | REQ, DIG, RNG (NaN); `test_composite_final_ghost_seam_needs_review` | configurable |
| `seam.max_seam_excess_p95` | float > 0..128 | REQ, DIG | configurable |

Other configuration values:

| Value | Path, validation and profiles | Override or failure tests | Class |
|---|---|---|---|
| The deployment preservation mode | `policy.preservation_mode` (`PolicySettings`): `Literal["semantic", "pixel_exact", "bounded_drift"]`. Every tracked profile with a top-level policy block writes it (12 files; three were added here). The source default `pixel_exact` remains only for ignored local profiles and is the strictest mode. | `test_tracked_profiles_declare_the_preservation_mode`; `test_bounded_drift_mode_requires_thresholds_on_every_verified_route` (mutant M4) | configurable (documented default) |
| A threshold set's presence | `technical_verification.<route>.bounded_drift`: optional. An absent set is dropped from the dump. Required on every verified route in `bounded_drift` mode. | `test_an_absent_threshold_set_keeps_the_configuration_digest`; `test_route_without_thresholds_is_refused_before_the_editor` | configurable |
| The request preservation mode | `contracts.py` request policy, the same `Literal`, default `pixel_exact` | `test_gate_input_binds_mode_specific_evidence`; `test_bounded_drift_request_rejects_inconsistent_inputs` | protocol-bound (strictest default) |
| Mixed strategies in one ordered chain (decision 156) | `correction.preservation.<route>.strategy` (schema unchanged); the one-strategy validator was removed | `test_a_mixed_strategy_ordered_chain_loads`; `test_a_single_strategy_ordered_chain_still_loads`; `test_composite_fallback_after_a_native_failure_is_reported_per_attempt` | configurable |
| CLI decode bound | `--max-image-pixels`, default `DEFAULT_MAX_IMAGE_PIXELS = 16_777_216` | `test_cli_bounds_and_floor_distance_reach_the_measurement` (16 is refused) | configurable (CLI default) |
| CLI candidate byte bound | `--max-candidate-bytes`, default 64 MiB | the same test (64 bytes: no candidate passes) | configurable (CLI default) |
| CLI noise-floor distance | `--far-px`, default 64 | the same test (6 reaches every floor row); `test_noise_floor_measures_native_raws_far_from_the_support` (−1 refused) | configurable (CLI default) |
| Calibration geometry and held-out labels | `docs/note/N057-bounded-drift-calibration-inputs.json`, validated by `load_inputs` | `test_inputs_file_is_validated` | configurable (tool input) |

**Retained literals in the changed path.** No defects were found.

- **safety-bound.** Every `MIN_*` and `MAX_*` range limit in `bounded_drift.py` (lines 62-85). Each one refuses a vacuous or unbounded threshold: for example, Dice below 0.1, a leak ratio above 0.5 for a full area, or a shift search above 4 px, which costs (2r+1)² passes and would let a real displacement pass as alignment. Also `MAGNITUDE_CHUNK_PIXELS`, which bounds the calibration tool's memory without changing results.
- **protocol-bound:**
  - the digest domains and the schema version strings;
  - the metric constants: `METRIC_DECIMALS`, `METRIC_QUANTUM_SCALE`, `P95_PERCENT`, the SSIM `K1`, `K2`, `L` and window, `SOBEL_NORMALIZER` and `EDGE_HYSTERESIS`, each sourced in the research table;
  - the report size limits and `MAX_CANVAS_PIXELS`, which equals the verifier's canvas bound;
  - the evidence-class and check-ID enums;
  - the reason codes (`bounded_drift_thresholds_unavailable`, `preservation_semantic_only`, `identity_drift_unverified`, `preservation_binding_mismatch`, `technical_verification_interrupted` and the metric codes);
  - the 8-bit range of `pixel_change_threshold`;
  - the pre-registered calibration-method constants in `bounded_drift_calibration.py` (generator magnitudes, `VISIBLE_DELTA_E`, `NATIVE_HALO_PX`, `NON_SEPARATING_HEADROOM`, `REQUIRED_DEFECTS`). They define the calibration method; changing one means a new, separately pre-registered run.
- **test-only.** The fixtures in `tests/bounded_drift_fixtures.py` and the tiny-canvas values in the tests.

**Hash-scope impact.**
- The implementation-hash lists of four modules now include `bounded_drift.py` and `bounded_drift_metrics.py`:
  - `flux2_private_http.py` `IMPLEMENTATION_FILES`;
  - `gemini_reference_smoke.py` `IMPLEMENTATION_FILES`;
  - `images_edit_served_evidence.py` `MICRO_BATCH_IMPLEMENTATION_FILES`;
  - `qwen21_qualification.py` `HTTP_IMPLEMENTATION_FILES`.
- The same four scopes already hash several changed modules: `config.py`, `contracts.py`, `technical_verifier.py`, `result_gate.py`, `correction_pipeline.py`, `correction_composition.py`, `candidate_coordinator.py` and `support_assembly.py`. Their digests change.
- No script or profile lists these files.
- Three tracked profiles gained an explicit `preservation_mode: pixel_exact`, equal to the source default. The parsed settings are unchanged, but the file hashes change.
- The PM requalifies at the R3 batch merge (acceptance criterion 9).

**Proposed AGENTS.md and CLAUDE.md section 10 wording.** Not applied. The PM confirms it and applies it at acceptance, both files byte-identical. It replaces the "Pixel integrity" bullet group:

```markdown
- **Pixel integrity and preservation evidence** (user decision 153).
  - Never paste reference assets, hide generated-region reinsertion, or copy source pixels onto a candidate to hide preservation failures.
  - `policy.preservation_mode` is `pixel_exact`, `bounded_drift` or `semantic`, written explicitly in every tracked profile. It is recorded per request and never downgraded at runtime.
  - Every decision reports a `preservation_evidence_class` computed from measured decoded pixels:
    - `pixel_exact_certified`: zero measured changes outside the support;
    - `bounded_drift_verified`: the deterministic CPU bounded-drift check passed under the route's bound thresholds and route profile digest;
    - `semantic_only`;
    - `unverified`.
  - Automated acceptance requires `pixel_exact_certified` or `bounded_drift_verified`, plus the visual verifier's target verdict. `semantic_only` reaches at most review. Never write "exact" or "preserved" without the class.
  - `bounded_drift` thresholds come from a recorded calibration note and are bound into the evidence. A route without a complete threshold set refuses the mode before the editor call.
  - An approved global edit is judged on whole-frame structure, with colour exempt. Protected regions keep their own strict limits in every mode.
  - The user-selected `deterministic_composite` is a narrow, visible, per-route exception; an ordered chain may mix strategies, and each attempt records its own (decision 156). Keep the raw candidate, composite only inside the approved support mask, bind the source, mask, raw and final hashes, verify zero decoded-pixel mismatch outside the mask, and measure the seam. It certifies the final image, never that the editor preserved those pixels.
  - Gemini mask guides are soft hints, not certified hard masks.
```

**Decision 156** (PM message, recorded here as the brief asked):
- **What it allows.** Mixed strategies in one ordered chain. Each route's strategy is fixed by its own configuration. Every candidate binds its own strategy and `preservation_evidence_class`. The gate evaluates each candidate under its own route's thresholds, and the report shows the strategy per attempt.
- **Implemented in B2.** The one-strategy validator was removed from `config.py`. Per-attempt recording is in `candidate_coordinator.py`.
- **Required tests.** All present and passing:
  - `test_a_mixed_strategy_ordered_chain_loads`;
  - `test_a_single_strategy_ordered_chain_still_loads`;
  - `test_composite_fallback_after_a_native_failure_is_reported_per_attempt`, which covers the SDXL-composite fallback after a FLUX native failure, reported per attempt, each candidate with its own strategy and class.
- **Not done.** The `configs/dev.yaml` flip (FLUX and Qwen `native_only`, SDXL keeps the composite) is phase A and was not done.

**NumPy (PM decision).**
- **What is installed.** NumPy 2.5.3 is in the canonical `.venv`. No new dependency was added (PM message 2).
- **Where it is declared.** At base `4d572c9` it is pinned only in `requirements-dev.txt` and the two Windows CUDA locks (editor, SAM 3). It is not in `requirements.txt` or `requirements.lock`, and no runtime module imported it.
- **Where R3-P uses it.** Only in `bounded_drift_metrics.py` and the calibration tool. `bounded_drift.py` and configuration loading stay NumPy-free, and `technical_verifier._measure` imports NumPy lazily. A `pixel_exact` or `semantic` deployment installed from `requirements.txt` is therefore unaffected.
- **What happens without NumPy.** A `bounded_drift` route on such a deployment would hit `ModuleNotFoundError` inside the measurement. That is caught as an unexpected measurement error and fails closed (ATK-CDF-03); it never passes.
- **Decision needed before phase A.** Should `numpy==2.5.3` move into the correction service's runtime manifest (`requirements.txt` and `requirements.lock`)? Or should `bounded_drift` mode be refused at configuration load when NumPy is missing? This is a dependency change the PM must approve; this attempt made neither.

**Problems, risks and open questions.**
1. **User decision on the N057 options.** Option 1, a second calibration attempt, is recommended. Until then no tracked profile can select `bounded_drift`, and decision 153's goal is not yet met.
2. **Note number.** N055 is reserved for r3-c07, so this note took N057. The PM confirms that N056 or N057 does not collide with another branch.
3. **Tracked files that set `preservation_mode: semantic`** now cap at NEEDS_REVIEW unless exact pixels are measured. This is intended (triage 8), but evaluation expectations change. The files:
   - seven profiles with a top-level policy:
     - `external-sglang-qwen-image-2-1.example.yaml`;
     - `external-vllm-omni-flux2-klein.example.yaml` and `external-vllm-omni-flux2-klein-9b.example.yaml`;
     - four `r1-*.example.yaml`;
   - two case-level policies: `configs/evaluation/sprint4-cases.yaml` and `configs/evaluation/wp8.example.yaml`.

   The PM decides their target mode after calibration.
4. **WP8 harness.** `wp8_evaluation.py:990-995` requires every WP8 route baseline to be a 0 px, 0-feather `deterministic_composite`. The planned WP8 Qwen `native_only` rerun therefore needs a harness change first.
5. **Request mode versus deployment mode.** A request's `policy.preservation_mode` drives the job; this behaviour predates R3-P and was not changed. A request can therefore ask for `bounded_drift` on a `pixel_exact` deployment if the route declares thresholds. Today no route declares them, so the path is not reachable. Should the deployment mode be a floor? That is a PM or user question.
6. **Fallback on missing thresholds.** A route without thresholds refuses `bounded_drift` as an advanceable SUPPORT-stage rejection, so the coordinator moves to the next route. That route also needs its own thresholds, so the outcome is fail-closed. A job-level stop is the alternative.
7. **Untracked PM files.** `tasks/R3_BOUNDED_DRIFT_TASK.md` and `tasks/R3_BOUNDED_DRIFT_PREMORTEM.md` are untracked PM files. The pre-mortem table test reads the pre-mortem file, so the PM must commit it with this branch.
8. **Environment-only test failures.** `test_flux2_private_http.py` and `test_qwen21_capacity_one.py` need `<project_root>/.venv` and cannot run in a worktree.

**not_run:**
- **Held-out WP8 evaluation.** Stopped by rule 6; the held-out set was not opened.
- **Qwen noise floor.** The same stop.
- **Profile thresholds and the phase A flip,** including the decision 156 dev strategies: blocked by non-separation.
- **Linux determinism of the metrics.** It runs in Ubuntu CI. The digest-pin test `test_report_digest_is_pinned_across_platforms` passed on Windows only.
- **Hypothesis `explore` profile.** Only the derandomized `ci` profile ran; `explore` is for reviewers.
- **GPU, live and provider runs.** None authorized or needed.
- **The full suite.** Worktrees never run it.
- **Docs at acceptance.** README, `docs/editors.md`, `configs/README.md`, `docs/architecture.md`, `implementation-notes.md` and AGENTS.md/CLAUDE.md wait for the accepted attempt. The note and its index row were written because the calibration is the B3 deliverable.

**Lessons learned** (proposed for `tasks/LESSONS_LEARNED.md`):

- **Calibration labels came from the generator recipe.**
  - **Symptom:** run 1 overlapped because several known-bad samples were invisible and a known-good bled outside the support.
  - **Root cause:** labels came from the generator recipe, not from a measured magnitude.
  - **Prevention:** before deriving thresholds, measure each synthetic defect's magnitude against its own base. Pre-register a visibility rule and the run count before the first run.
- **The pytest wrapper lost its binding.**
  - **Symptom:** passing `-p no:randomly` through the worktree pytest wrapper broke the argument binding twice.
  - **Prevention:** the wrapper passes only arguments it declares; plugin flags go into the wrapper itself.

### Handoff

- **Current status:** BLOCKED (user decision). B1 and B2 are complete with tests. B3 calibration stopped after run 2: not separated (seam 13/15 and the protected-recolour coverage gap). Phase A was not started. The branch `r3-bounded-drift-20261006` (base `4d572c9`) holds uncommitted changes for the PM.
- **What was already done:**
  - The metrics, verifier, gate, pipeline, configuration and evidence binding, with every tracked profile still `pixel_exact`.
  - The 36-row pre-mortem test table.
  - Decision 156 mixed strategies, in code and tests.
  - Two synthetic calibration runs, recorded in N057 with all derived values.
  - The checks and mutants above.
- **What the next agent must do:**
  1. Wait for the user's choice of an N057 option.
  2. For option 1, implement the generator and seam changes N057 lists, then pre-register run 3 in this task file before running it.
  3. If run 3 separates, run the held-out WP8 evaluation once with frozen thresholds, and measure the Qwen noise floor.
  4. Then do phase A:
     - write the thresholds, citing N057, into every verified route of `configs/dev.yaml`, `configs/linux-h200.yaml` and the tracked examples;
     - set `preservation_mode: bounded_drift` explicitly;
     - make FLUX and Qwen `native_only`, with SDXL keeping the composite (decision 156);
     - update `test_tracked_profiles_declare_the_preservation_mode`, whose second assertion forbids `bounded_drift` until then.
  5. Resolve open questions 3-6.
- **What must not be repeated:**
  - The Fable consultation, the R2 evidence runs and any WP8 regeneration.
  - The research table rows: reuse them.
  - Runs 1 and 2. Their method defects are recorded, and rerunning them adds nothing.
  - Opening the held-out WP8 candidates before thresholds are frozen by a separating run.
  - Adding a learned metric without the user's decision.
