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

## Attempt 2 (Opus 5.5, tier 3, Claude-only mode)

- **Assignment.** Claude Code, Opus 5.5 (`claude-opus-5-5`), tier 3 attempt 2, base `8926998` (attempt 1). Skills `config-audit`, `gpu-live-run` (preloaded; no live run is in scope), `handoff-report`.
- **PM decision pending user review** (the user is away): N057 option 1. One more pre-registered calibration attempt with a stronger seam check and a visible protected recolour. No learned metric, no new dependency, no requirements edit. Phase A stays out of scope (it waits for the NumPy runtime-manifest decision).

### Research evidence (attempt 2)

Attempt 1's rows above are reused, not repeated: CIEDE2000 and its reference data, the sRGB to CIELAB path, SSIM, Sobel, Dice, components, NumPy dtype behaviour, cross-platform float reproducibility, Pillow luma, the perceptual ΔE scale, N035 seams and the reused validators. The rows below answer only the questions attempt 2 adds. The scratch probe is `.tmp/research/probe_a2.py` (deleted at handoff); its output is quoted in the rows.

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Why did the run-2 seam check miss the two seams? | N057 run-2 table; `bounded_drift_metrics._seam_metrics` and `bounded_drift_calibration._seam_samples` at `8926998` | raw (repo) | The metric is the positive part of `Sobel(luma final) - Sobel(luma raw)` in a band straddling the mask boundary. It is blind to a chroma-only step, and a step that lowers an existing edit edge gives a negative excess. The run-2 seam samples used the support as the composite mask, so the stand-in edit's own edge sits on the boundary. | source-verified |
| What does a composite add at its boundary? | Derivation from the composite definition `F = R` inside the mask, `F = S` outside (`deterministic_composite`, CLAUDE.md section 10) | n/a (algebra) | For a pixel pair across the boundary (p inside, q outside), `F(p) - F(q) = [R(p) - R(q)] + [R(q) - S(q)]`. The first term is the raw's own content; the second, the raw's departure from the source just outside the mask, is the only discontinuity the composite adds. A coherent (low-frequency) departure is a tone or colour seam whatever the edit does inside. | design (derivation) |
| Can CIEDE2000 compare region-mean colours? | Sharma, Wu and Dalal 2005 (attempt 1 row); CIE 15:2004 via `https://en.wikipedia.org/wiki/CIELAB_color_space` | summary | CIEDE2000 is defined for any pair of CIELAB colours. CIELAB was designed to be approximately perceptually uniform, so averaging L*, a*, b* over a region and comparing the means is standard practice for a region colour. Averaging cancels zero-mean noise and texture and keeps a coherent cast. | documented (summary); assumption (mean as the region colour) |
| How far does the calibration's VAE-like resample spread a hard edge? | Experiment: `.venv` Pillow 12.3.0 `Image.resize(..., LANCZOS)` halve-and-restore across a hard two-colour edge (probe section 3) | experiment | The largest channel change outside the edge is 35 at 0 px, 7-8 at 1-2 px and at most 1 from 3 px on; CIEDE2000 9.33, 1.34, 1.49, then at most 0.22 from 3 px. A tone ring that starts 4 px outside the mask is therefore beyond the stand-in regeneration's spill, with 1 px to spare. Real editors may spread further; the held-out run measures that. | experiment |
| Which chroma change is visible on neutral and saturated colours alike? | Experiment: `delta_e00_rgb` on eight colours (neutral 40/128/220, saturated red, blue and green, cream, brown) for a YIQ hue rotation and luma-preserving YIQ offsets (probe section 2); YIQ (FCC NTSC 1953) via `https://en.wikipedia.org/wiki/YIQ` | experiment; summary (YIQ) | A +10° hue rotation gives ΔE00 0.0 on neutrals (the run-2 protected recolour coverage gap). A Q offset of +12 gives 4.35-16.25 (smallest on saturated blue); +16 I gives 2.87-12.12. A luma-preserving Q offset is therefore visible on every probed colour, and the smallest value scales roughly linearly (about 5.8 at +16). | experiment; documented (YIQ) |
| `np.bincount` semantics for per-cell sums | NumPy 2.5.3 in `.venv` (probe section 1); NumPy `bincount` reference documentation | experiment; summary | Counts are `int64`; float weights give `float64` sums; `minlength` pads to the cell count; a negative id raises `ValueError`. The C loop adds weights in input order, so partial sums per strip are deterministic for the same bytes. | experiment; documented |
| Does the CIEDE2000 path stay deterministic for mean colours? | Attempt 1 row on cross-platform float reproducibility | reuse | Mean Lab values pass through `cbrt`, `atan2`, `cos` and `exp`, which may differ by about 1 ulp across CPUs. The per-cell step is quantized to 0.01 and rounded to `METRIC_DECIMALS`, so a different verdict needs a value within a few ulp of a quantum (residual R-NUM-1 covers it). | documented; assumption |

### Design (attempt 2)

- **Seam tone term (new, report schema `bounded-drift-v2`).** In a ring outside the composite mask, from `tone_guard_px` + 1 to `tone_guard_px + seam_band_px` px away (square distance), the check compares the raw's and the composite's mean CIELAB with CIEDE2000, quantized to 0.01. It judges the whole ring and every `tone_cell_px` cell holding at least `min_tone_cell_pixels` ring pixels. The worst value above `max_tone_step_delta_e` is the violation `seam_tone_step`. The luma Sobel excess term is unchanged and still catches ghosts and texture seams.
- **Fail-closed paths.** An empty ring gives `seam_tone_ring_empty`, and a cell grid beyond `MAX_TILE_GROUPS` gives `seam_tone_cells_unavailable` (ring judged, verdict unverifiable). A non-finite step becomes the largest quantum (655.35) and fails. Every new code starts with `seam_`, so the verifier maps it to `COMPOSITE_SEAM` by its existing prefix rule.
- **Visible protected recolour.** A YIQ Q offset of +16 (`PROTECTED_TINT_Q`) replaces the +10° hue rotation. Target: CIEDE2000 at least 5 on every colour, including neutrals. Above 5 an observer sees two different colours (attempt-1 perceptual-scale row), and the probe gives about 5.8 at +16 for the least-moved colour. The run-2 hue rotation gave 0.0 on a neutral.
- **Seam cast defect.** A Q offset of +12 (`SEAM_TINT_Q`) on the whole raw. That is CIEDE2000 4.35 or more on every probed colour, so it is above `VISIBLE_DELTA_E` 3.5.

### Run 3 pre-registration (written before running)

Run 3 is the only synthetic run of attempt 2. It runs once, whatever it shows. The held-out WP8 candidates are not opened before its thresholds are frozen.

- **Command.** `python scripts/bounded_drift_calibration.py synthetic --project-root <main checkout> --inputs .tmp/worktrees/r3-bounded-drift/docs/note/N057-bounded-drift-calibration-inputs.json --run runs/r2-editor-comparison/wp8-final-q --run runs/r2-editor-comparison/wp8-final-e --output .tmp/worktrees/r3-bounded-drift/.tmp/calibration/synthetic-3.json`.
- **Inputs.**
  - Common geometry: unchanged from run 2.
  - Seam geometry (`seam_geometry`): `seam_band_px` 3 (as before); `tone_guard_px` 4 (beyond the measured 3 px spill with 1 px to spare); `tone_cell_px` 64; `min_tone_cell_pixels` 96 (half of a straight 64 px crossing of a 3 px ring).
- **Sources.** The same five WP8 sources and support masks as runs 1 and 2, read from the two runs. Only source images and support masks are read; no candidate is measured.
- **Seeds.** Every seed is `_seed(source name, label)`, as in run 2:
  - local, global and protected labels are unchanged from run 2;
  - tight seam: `seam`, `seam-n`, `seam-bad`. Run 2's seeds; the bad generator draws in run 2's order, and the cast comes last;
  - dilated seam: `seam-dilated`, `seam-dilated-n`, `seam-dilated-bad`.
- **Sample sets.**
  - Local and global: unchanged from run 2 (generators, placements, probes and the visibility rule).
  - Protected: the deletion is unchanged. The recolour is the Q+16 tint of the protected region, and it is decisive when its magnitude is at least 3.5.
  - Seam, dilated geometry (`seam_*`): the composite mask is the support dilated by `SEAM_MASK_MARGIN_PX` 16; the stand-in edit stays inside the support.
    - Goods: `clean_regen`, `clean_jpeg_q90` and `clean_noise` are decisive.
    - Bads: `blurred_raw` (12 px box), `offset` (6, 4), `brightness_step` (+32) and `colour_cast` (Q+12). Each is applied to the whole raw and then regenerated. Each is decisive when its magnitude (mean CIEDE2000, edited against defective, in the 3 px inner seam band) is at least 3.5.
  - Seam, tight geometry (`seam_tight_*`, run 2's geometry): the mask is the support. The same three goods are decisive known-goods. The four defects are probes: reported, never setting a threshold, never an overlap.
- **Derivation.** Unchanged rules: `NON_SEPARATING_HEADROOM` 1.5 plus the field's step. A threshold sits at the midpoint between the worst decisive good and the nearest decisive bad beyond that bound, otherwise at the bound, clipped to the safety range. The new field `seam.max_tone_step_delta_e` reads the metric `seam_tone_step`, the worse of the ring and the judged-cell maximum, with step 0.1 and range 0.01-25.
- **Separation (acceptance criterion).** All of the following must hold:
  - every decisive good passes;
  - every decisive bad is detected by a violation of its own scope (`seam_*` codes for seam bads);
  - every required defect has at least one decisive sample. The seam defects are `seam_blurred_raw`, `seam_offset`, `seam_brightness_step` and `seam_colour_cast` (dilated names only); `protected_recolour` must also be covered.

  Probes are reported and never count.
- **If run 3 separates.**
  1. Record the thresholds digest. The thresholds are then frozen; nothing is retuned after that point.
  2. Run `held-out` once with `--thresholds .tmp/worktrees/r3-bounded-drift/.tmp/calibration/synthetic-3.json` and output `.../held-out-3.json`. That run includes the Qwen noise floor (`--far-px 64`, CPU only, from the recorded raws).
  3. Report the held-out agreement per label as is. A disagreement is a finding for the user, never a reason to retune.
- **If run 3 does not separate.** Stop. No held-out run and no noise floor. Record the result in N057 and recommend the next option.

### Run 3 result and the threshold freeze

Run 3 ran once: `.tmp/calibration/synthetic-3.json`, sha256 `f27fc01d53381a079ef05dcff8976c0114d2cde3eb8d549ef5ac240b543c3da8`, 379 s, exit 0. **It separated**: no overlap and no coverage gap. **Frozen thresholds: `2dcad4b87691b3ff6e1ff6d82440e600235cf491204300a0a18c484da6db0462`.** They were frozen before any held-out candidate was opened.

| Scope | Goods passed | Decisive bads detected |
|---|---|---|
| Local | 35/35 | 23/23 |
| Global | 20/20 | 20/20 |
| Protected | – | 9/9 (5 visible recolours, ΔE00 13.6-17.9; 4 deletions) |
| Seam | 30/30 (15 dilated, 15 tight) | 18/18; the tone term alone catches 11 |

- **Probes.** All 20 tight-mask seam probes are detected. That includes run 2's c41a miss, now caught by its tone step of 14.6.
- **New field.** `seam.max_tone_step_delta_e` = 4.195. The worst good is 2.73, the bound 4.195 and the nearest bad 5.29.
- **Changed protected limits.** They loosened, as the midpoint rule implies once visible recolours exist: `max_leak_ratio` 0.5 (clipped), `max_delta_e_mean` 8.486 and `max_delta_e_p95` 12.52.
- **Unchanged.** The local and global values equal run 2's.

N057 has the full table.

### Held-out WP8 evaluation and noise floor (run once, frozen thresholds)

`.tmp/calibration/held-out-3.json`, sha256 `83afc4e724dd89b364a0f2536e4f240d6727f53bc809677ff4b7e0fc14e51efa`, 108 s, exit 0, no unmatched label.

**Agreement: 4 of 16.**

| Role | Labelled | Agreed |
|---|---|---|
| Composite finals | 8 | 3 |
| Native raws | 5 | 0 |
| Global raws | 3 | 1 |

- **Labelled bads: 4 of 4 refused.** These are the Qwen composites C03, C07 and C12 (tone 44.3-63.3) and the SDXL C06 global.
- **Labelled goods: 12 of 12 refused,** fail-closed: the outcome is failed or review, never a pass.
  - Qwen native raws: alignment shift 2 px at the tolerance, plus far-field changes.
  - FLUX composites: tone step 15.6-22.1.
  - Qwen and FLUX global relights: edge SSIM 0.80 and 0.51.

**Noise floor** (native raws more than 64 px from the support): Qwen 0/5 pass, FLUX 4/10, SDXL 5/9.

Per the pre-registration nothing was retuned, and the thresholds are **not** recommended for adoption. N057 records the rows, the findings and the next options.

### Completion report (attempt 2)

**Changed files** (base `8926998`):
- `src/image_correction/bounded_drift.py`:
  - report schema `bounded-drift-v2`;
  - `BoundedDriftSeamGeometry` (`seam_band_px`, `tone_guard_px`, `tone_cell_px`, `min_tone_cell_pixels`, with a cross-field area check);
  - `BoundedDriftSeamThresholds` adds `max_tone_step_delta_e`;
  - the tone fields of `BoundedDriftSeamMetrics`, with a consistency validator;
  - four safety constants.
- `src/image_correction/bounded_drift_metrics.py`:
  - `_seam_metrics` returns its unavailable codes, takes the raw's luma itself and frees the luma copies before the tone pass;
  - the new `_tone_steps` and `_mean_colour_steps`;
  - the violation `seam_tone_step`, and the unavailable codes `seam_tone_ring_empty` and `seam_tone_cells_unavailable`.
- `src/image_correction/bounded_drift_calibration.py`:
  - schema v2 for the calibration output and its inputs, which carry `seam_geometry`;
  - `tint`, with the protected recolour as Q+16;
  - the two seam geometries and the Q+12 seam cast;
  - the `seam_tone_step` metric and field; the required seam defect `seam_colour_cast`.
- `scripts/bounded_drift_calibration.py`: passes `inputs.seam_geometry`.
- `docs/note/N057-bounded-drift-calibration-inputs.json`: schema v2 with the seam geometry.
- `docs/note/N057-bounded-drift-calibration.md` and its index row in `docs/note/README.md`: run 3, the held-out evaluation, the noise floor, the findings and the options.
- Tests:
  - new `tests/unit/test_bounded_drift_seam_tone.py` (11 tests, one Hypothesis property);
  - `tests/bounded_drift_fixtures.py`;
  - `test_bounded_drift_metrics.py`: the golden digest was regenerated with its reason in a comment (report schema v2 and the new fixture fields), and 5 range cases were added;
  - `test_bounded_drift_calibration.py`: the geometry signatures, the v1 inputs refusal, and 3 new tests.
- Verifier: unchanged. The new codes start with `seam_`, so the existing prefix rule maps them to `COMPOSITE_SEAM`.

**Checks** (canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP, TMP, basetemps and caches under `<worktree>/.tmp`):

| Check | Result | Label |
|---|---|---|
| `ruff check`, `ruff format --check`, `flake8` and `mypy` on the 8 changed Python files | all pass (mypy: no issues in 8 files) | static |
| Delta tests, `-n 2`: the 9 bounded-drift modules plus `test_technical_verifier.py` and `test_composite_pipeline.py` | 231 passed | unit, contract |
| Import origin, parent and child process | `<worktree>/src/image_correction` | environment |
| Targeted mutants (`.tmp/mutants/attempt2-mutants.json`, sha256 `26be8548…`) | 10/10 killed; 3 controls passed | mutation |
| Synthetic run 3 (once) | separated | CPU experiment |
| Held-out evaluation and noise floor (once) | 4/16 agreement, see above | CPU replay on stored WP8 artifacts |

| Mutant | Change | Result |
|---|---|---|
| M1 | the tone ring has no guard | killed |
| M2 | the tone limit compares with `>=` | killed (by the equality case in `test_tone_limit_is_the_configured_value`) |
| M3 | the cell maximum becomes a minimum | killed |
| M4 | the verdict ignores the cell maximum | killed |
| M5 | a non-finite step becomes 0 | killed |
| M6 | a grid beyond the cell bound is still judged per cell | killed |
| M7 | `min_tone_cell_pixels` is ignored | killed |
| M8 | tight seam defects are decisive | killed |
| M9 | the protected recolour reverts to the hue rotation | survived at first, because the tiny scene's protected object is saturated. Killed after the tracked test was moved to a neutral source. |
| M10 | the calibration reads only the ring step | killed |

**Configuration audit.** Each value lives under `correction.technical_verification.<route>.bounded_drift.seam.*` (`BoundedDriftSeamThresholds`). Each is required, strict-typed and has no source default. No tracked profile declares a threshold set (unchanged: phase A, and calibrated thresholds are not available). Shared tests:
- REQ: `test_every_threshold_is_required`;
- DIG: `test_settings_digest_changes_with_every_threshold`;
- RNG: `test_vacuous_or_out_of_range_thresholds_are_refused`.

| Value | Validation | Override or failure tests | Class |
|---|---|---|---|
| `seam.tone_guard_px` | int 0..16 (`MAX_TONE_GUARD_PX`) | REQ, DIG, RNG (17); `test_tone_guard_keeps_the_raw_edge_spill_out_of_the_ring` (0 instead of 2 flags a 1 px spill); M1 | configurable |
| `seam.tone_cell_px` | int 16..1024 | REQ, DIG, RNG (8); `test_tone_cells_localize_a_seam_on_one_side` (256 gives one cell, and the verdict flips) | configurable |
| `seam.min_tone_cell_pixels` | int ≥ 1 and ≤ `tone_cell_px`² (cross-field) | REQ, DIG, RNG (32² + 1); the same test (1024 judges no cell); M7 | configurable |
| `seam.max_tone_step_delta_e` | float > 0..25 (`MAX_TONE_STEP_DELTA_E`) | REQ, DIG, RNG (30 and 0.0); `test_tone_limit_is_the_configured_value` (step − 0.01 fails; step and step + 0.01 pass); the Hypothesis property; M2 | configurable |
| `seam.seam_band_px` | unchanged (int 1..32); now also the tone-ring width | the existing tests, plus every tone test through the ring | configurable |
| Calibration `seam_geometry` | inputs schema v2 (`BoundedDriftSeamGeometry`); a v1 file is refused | `test_inputs_file_is_validated`; `test_cli_synthetic_then_held_out` | configurable (tool input) |

**Retained literals in the changed path.** No defects were found.
- **safety-bound:** `MAX_TONE_GUARD_PX` 16, `MIN_TONE_CELL_PX` 16, `MAX_TONE_CELL_PX` 1024 and `MAX_TONE_STEP_DELTA_E` 25. Each has its reason in a comment.
- **protocol-bound:**
  - the schema strings `bounded-drift-v2`, `bounded-drift-calibration-v2` and `bounded-drift-calibration-inputs-v2`;
  - the codes `seam_tone_step`, `seam_tone_ring_empty` and `seam_tone_cells_unavailable`;
  - the pre-registered method constants `PROTECTED_TINT_Q` 16, `SEAM_TINT_Q` 12 and `SEAM_MASK_MARGIN_PX` 16;
  - the `FieldSpec` range 0.01-25 and the step 0.1 for the tone field.
- **test-only:** the fixture's seam values, and the canvases, colours and the 655.35 quantum in the tests.

**Self-review** (every dimension):
- **Correctness:** the ring algebra, the per-cell ids, the `fsum` totals and the quantization.
- **Edge and failure paths:**
  - an empty ring, a grid beyond its bound and a non-finite value all fail closed;
  - no new early return skips a violation.
- **Determinism:** strip-ordered `bincount` and quantized output. The golden digest is pinned on Windows; Linux runs in CI.
- **Memory:** the luma copies are freed before the ring, and the working-memory test still holds.
- **Security and secrets:** nothing touched.
- **Lifecycle:** CPU only, and no process was left running.
- **Docs:** N057 and its index row were updated, because the calibration is this task's deliverable. Other docs wait for acceptance.
- **Acceptance steps 1-5 of the assignment:** all met. Phase A was not started.

**Hash-scope impact.** `bounded_drift.py` and `bounded_drift_metrics.py` are in the four implementation-hash scopes that attempt 1 listed, so their digests change again. The PM requalifies at the R3 batch merge.

**not_run:**
- `test_flux2_private_http.py` and `test_qwen21_capacity_one.py`: they need `<project_root>/.venv` and cannot run in a worktree.
- The full suite: worktrees never run it.
- Linux determinism: Ubuntu CI.
- The Hypothesis `explore` profile: it is for reviewers.
- Phase A, including the profile thresholds, `native_only` for FLUX and Qwen, and the WP8 harness fix: out of scope, and blocked on the NumPy runtime-manifest decision and now on the held-out result.
- Visual re-inspection of the held-out disagreements: labels are user or PM evidence, not this agent's.
- GPU, network and providers: none were in scope.

**Lessons learned** (proposed for `tasks/LESSONS_LEARNED.md` at acceptance):
- **A synthetic separation is not a real-data calibration.**
  - **Symptom:** run 3 separated every synthetic scope, but the frozen thresholds refused all 12 real known-goods.
  - **Root cause:** the synthetic known-goods model codec and resample noise, not editor regeneration. They miss the geometric displacement (Qwen 2 px), changes far from the support and edit spill beyond the support.
  - **Prevention:** before a synthetic calibration, measure a small labelled real-editor set (the noise floor) and include real goods in the pre-registered sets.
- **A mutant test passed for the wrong reason.**
  - **Symptom:** the protected-recolour mutant survived its test.
  - **Root cause:** the tiny test scene's protected object was saturated, where a hue rotation is visible too.
  - **Prevention:** a test of a visibility property uses the input class that motivated the change (here, a neutral region).

### Handoff (attempt 2)

- **Current status:** BLOCKED (user decision). Run 3 separated on synthetic data. The held-out WP8 evaluation with frozen thresholds agreed with 4/16 labels: every bad and every good was refused. No threshold was adopted, and phase A was not started. The worktree holds uncommitted changes for the PM.
- **What was already done:**
  - the seam tone term with its configuration and tests;
  - the visible protected recolour and the two seam geometries;
  - the pre-registered run 3;
  - the held-out evaluation and the noise floor, each run once;
  - N057 and its index row;
  - the mutants and checks above.
- **What the next agent must do:**
  1. Wait for the user's choice among the N057 options: real-data per-route calibration, a review-only seam signal with `pixel_exact`, or a learned metric.
  2. For option 1, start with a CPU diagnosis of the Qwen 2 px displacement on the stored raws.
  3. Then obtain per-image user labels and pre-register the real-data sets before any run.
  4. Phase A only after calibrated thresholds exist and the NumPy runtime-manifest decision is made.
- **What must not be repeated:**
  - runs 1-3 and the held-out evaluation with `2dcad4b8…`: the held-out set is no longer unseen for these thresholds;
  - retuning on the held-out results;
  - the research rows;
  - the Fable consultation and the WP8 regeneration.

## Attempt 3

### Assignment (attempt 3)

- **Host and model:** Claude Code, Opus 5.5 (`claude-opus-5-5`), tier 3, attempt 3 of 4, Claude-only mode. The PM records the agent definition and effort.
- **Basis:** user decision 159 (2026-10-07).
  - 159b: N057 option 1, real-data calibration per route. First diagnose the Qwen 2 px displacement on the stored raws (CPU only). Then the user labels a small real set per route, and the sets are pre-registered before any run.
  - 159c: NumPy joins the runtime manifest at the version already in the canonical `.venv`. Nothing is installed.
- **Scope:**
  1. research evidence;
  2. the displacement diagnosis;
  3. the NumPy manifest change;
  4. a labelling package per route under the main checkout's `.tmp/r3p-labels/`, and the pre-registration.
- **Out of scope:** any calibration run, phase A, any GPU work, and any change to an evidence-hashed route.

### Configuration impact (attempt 3)

- **No runtime configuration changes.** No service, backend, profile, schema or tracked threshold changes. The new module `bounded_drift_realdata.py` is offline CPU tooling. Only its CLI imports it, and it takes its inputs from CLI flags (audited below).
- **NumPy is now a runtime dependency pin.** This changes a dependency manifest, not a setting. Every image that installs `requirements.txt` (correction, VLM and knowledge) now pins `numpy==2.5.3` explicitly. Before this change it arrived transitively, or through `requirements-dev.txt` in the development profile.

### Research evidence (attempt 3, primary sources before code)

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| What canvas does Qwen-Image-2.1 encode a condition image at? | `.venv` diffusers `0.41.0.dev0`, commit `e0118ade2f60234c41bacf40330a7e2f61108849`: `pipelines/qwenimage21/pipeline_qwenimage21.py` lines 149-154, 621-627, 656-662 | raw | The condition canvas is `calculate_dimensions(output_resolution², w / h)`, rounded to multiples of 32. It is independent of the requested `height`/`width`. For a 1536x1024 source at `output_resolution` 1024 it is 1248x832, scale 0.8125. For a 2048² source it is 1024², scale 0.5. | documented (source) |
| What canvas does it generate? | Same file, lines 624-633; `self.vae_scale_factor = 16` (line 201) | raw | The caller's `height`/`width` are used when given, floored to a multiple of 32 (`vae_scale_factor * 2`). | documented (source) |
| How is the condition resized? | Same file, line 660 (`self.image_processor.resize`); diffusers `image_processor.py` `VaeImageProcessor.resize` with `resize_mode="default"` | raw | Plain PIL `Image.resize` with Lanczos. There is no crop and no padding. | documented (source) |
| Is PIL's Lanczos resize centre-aligned? | Experiment: `.venv` Pillow 12.3.0, a 1-D feature resized 1536 → 1248 | experiment | The feature's resized position equalled the centre-aligned prediction `(x + 0.5) * s - 0.5` (325.4062 px). The resize adds no half-pixel offset. | experiment |
| Where do RoPE positions place each grid? | diffusers `models/transformers/transformer_qwenimage21.py` lines 698-699 | raw | Positions run `range(-(n - n // 2), n // 2)`, so every grid is zero-centred: centre -0.5 for even n, -1 for odd n. A condition grid and a target grid of different token counts share a centre, not a scale. The half-token offset this implies was turned into a prediction (`Qwen21ConditionGeometry.half_token_dx/dy`) and refuted by measurement (below). | documented (source); experiment |
| Does the VAE pad asymmetrically? | diffusers `models/autoencoders/autoencoder_kl_qwenimage21.py` lines 273-275 | raw | `ZeroPad2d((0, 1, 0, 1))` before each stride-2 conv. It is asymmetric (right and bottom), but identical on both axes, so it cannot produce the measured x-dominant shift. | documented (source) |
| Does the serving runtime resize the source? | WeeLLM `de0fa799` (R2 pin), `weellm/pipelines/weebasepipeline.py` lines 185-209 | raw | The source is auto-resized with Lanczos only when a side is not a multiple of the divisor (64; 16 for Flux). 1024x1536, 1536x1024 and 2048² are passed unchanged. | documented (source) |
| What does our adapter pass? | `src/image_correction/qwen21_editor.py` lines 469-486; WP8 profile `configs/evaluation/wp8-wp8-final-q-qwen-image-images-edit-plan.local.yaml` (sha256 `e9108d3b…`) lines 491 and 529 | raw | `height`/`width` = the source size, and `output_resolution` = `config.condition_resolution`, which is 1024 in the WP8 profile. The condition canvas (1248x832) therefore differs from the target canvas (1536x1024). | code inspection |
| Sub-pixel registration method | Guizar-Sicairos, Thurman and Fienup, "Efficient subpixel image registration algorithms", Opt. Lett. 33(2):156-158, 2008 | summary | Upsampled matrix-multiply DFT around the integer peak gives 1/k px accuracy without a full upsampled FFT. Used with k = 20 over ±1.5 px. | documented (paper, summary) |
| Accuracy of the windowed estimator on our tile sizes | Experiment: `phase_correlation` on band-limited textures, 4 seeds | experiment | Worst error 0.025 px for sub-pixel shifts up to 3 px, cropped from a larger image (realistic edge content), on 128 and 256 px tiles. The 64 px tiles reach 0.30 px for circular shifts up to 8 px (Hann bias). The diagnosis therefore uses 256 and 512 px tiles. | experiment |
| Robust fit scale | MAD consistency constant 1.4826 (Rousseeuw and Croux 1993, standard) | summary | MAD × 1.4826 estimates σ for Gaussian residuals. Tiles beyond 3σ + median (at least 0.25 px) are rejected for up to 3 rounds. | documented (summary) |
| Luma used for registration | Pillow 12.3.0 `Image.convert("L")` (ITU-R 601-2, fixed point) | experiment | `luma()` matches Pillow exactly (`test_luma_matches_pillow`). | experiment |
| Where must the NumPy pin go? | `docs/dependencies-and-environments.md`; `requirements.txt`, `requirements-dev.txt` (`-r requirements.txt`); `requirements.lock` header; `tests/unit/test_requirement_pins.py`; `MANIFEST.json` | raw | Runtime pins live in `requirements.txt`. `requirements.lock` is the historical Sprint 2 foundation snapshot, which the doc says to regenerate from `requirements-dev.txt` and never maintain independently; the R2 WP12-B2d runtime pins did not touch it. `MANIFEST.json` is a stale release-0.15 snapshot. The Windows CUDA editor and SAM 3 locks already pin `numpy==2.5.3`. | documented (repo) |
| Installed NumPy | `python -m pip show numpy`; `python -m pip check` (read-only, canonical `.venv`) | raw | `numpy 2.5.3` imported from `<root>/.venv/Lib/site-packages`; `No broken requirements found.` | environment |

### Qwen displacement diagnosis

**Tool.** `scripts/bounded_drift_realdata.py displacement` (new, CPU only; method in `bounded_drift_realdata.py`):
- It phase-correlates luma tiles of the source and the raw candidate.
- Tiles within `exclude_margin_px` of the support are skipped, and tiles below `min_peak` are dropped.
- It fits `d = t + (s - 1)(pos - centre)` per axis, peak-weighted, with MAD rejection.
- It reports the far-field difference before and after removing the fitted translation with a band-limited Fourier shift. That shift is diagnosis only and is never applied to a delivered image.
- Sign: `moved(x) = reference(x - d)`, so a negative `tx` means the raw's content sits to the left of the source's.

**Inputs.** The wp8-final-q, e, d and c raws, plus five Qwen qualification pairs from `runs/r2-final/20261005-071500`. The tool deduplicates by (source, raw); wp8-final-d and c are byte-identical to e. The two SDXL vi-mug rows are skipped because they have no stored raw.

**Reports** (both cited):
- `<worktree>/.tmp/calibration/displacement-a3.json`: sha256 `ce78d7b00a477a47216ea482f5a7f7488109ddfd82087a7793a86c3d2db4a91e`, defaults (tile 256, stride 128, min peak 0.1).
- `<worktree>/.tmp/calibration/displacement-a3-512.json`: sha256 `299a1d86e5ad9eb8e43f2b1f046d2f9f46d55f8b235ba93d994317e3aef8d373`, tile 512, min peak 0.05.
- Each has 32 rows and 2 skipped, and took about 74 s.

| Row (Qwen route) | Size | Condition canvas | tx, ty (256) | tx, ty (512) | Scale x, y (256) | Far over-16 fraction, before → after |
|---|---|---|---|---|---|---|
| wp8 C01 | 1024x1536 | 832x1248 | -2.55, +0.36 | -2.65, +0.13 | 0.9987, 0.9984 | 0.056 → 0.038 |
| wp8 C12 | 1024x1536 | 832x1248 | -2.60, +0.32 | -2.73, +0.19 | 0.9986, 0.9982 | 0.057 → 0.039 |
| wp8 C06 (global) | 1536x1024 | 1248x832 | -2.44, +0.66 | -2.35, +0.70 | 0.9986, 0.9997 | relight, n/a |
| wp8 C07 | 1536x1024 | 1248x832 | -1.10, +1.00 | no tiles | 0.9995, 0.9999 | 0.244 → 0.171 |
| wp8 C10 | 1536x1024 | 1248x832 | -1.58, -0.13 | -1.79, -0.12 | 0.9988, 0.9991 | 0.149 → 0.111 |
| wp8 C03 | 1536x1024 | 1248x832 | no confident tile (whole-scene change) | no fit | – | – |
| qual base 1536x1024, instruction | 1536x1024 | 1248x832 | -1.33, +0.05 | -1.54, -0.09 | 1.0004, 1.0008 | – |
| qual base 1536x1024, reference | 1536x1024 | 1248x832 | -1.35, -0.51 | -1.38, -0.51 | – | – |
| qual images-edit, instruction | 1536x1024 | 1248x832 | -0.41, +0.79 | -0.81, +0.48 | – | – |
| qual base 2048, instruction | 2048² | 1024² | no fit | -3.30, -0.43 | – | – |
| qual 2048 images-edit, instruction | 2048² | 1024² | no fit | -2.74, +1.36 | – | – |

**Controls on the same tool.**
- **SDXL raws** (8 fitted rows): |t| ≤ 0.13 px, scale 1.000.
- **FLUX.2 Klein raws:**
  - 10 local rows: |t| ≤ 0.04 px, scale 1.000, peaks 0.15-0.59, and a far-field over-16 fraction of at most 0.026;
  - the C06 relight: 0.13 px.

**Findings.**
1. **Qwen output is displaced.**
   - The shift is mostly leftward: 0.4-2.7 px at a 0.8125 condition scale (1.1-2.7 px on the WP8 rows), and 2.7-3.3 px at 0.5.
   - The y offset is small and of mixed sign (-0.5 to +1.4 px).
   - The scale is about 0.998-0.999, about 1 px at the image edge.
   - SDXL and FLUX raws through the same tool show no displacement, so the tool does not cause it.
2. **The half-token hypothesis is refuted.** Zero-centred RoPE grids of different token counts predict a symmetric shift on both axes: -1.85 px at scale 0.8125 and -8 px at 0.5. The measurements are x-dominant, show no matching y shift, and reach about -3 px at 0.5.
3. **The VAE padding and the runtime are ruled out.** The VAE padding is identical on both axes, and WeeLLM passes these sizes unchanged.
4. **Cause: model-side, with the adapter's canvas mismatch as the only adapter-side factor.** The only adapter-side geometry factor is our adapter's mismatch between the condition canvas and the target canvas (`condition_resolution` 1024 against the source size).
   - The largest shifts grow as the condition scale falls: up to 2.7 px at 0.8125, and 2.7-3.3 px at 0.5. That fits a contribution from the mismatch, but proving it needs a GPU run with matched canvases.
   - The rest is the model's own regeneration geometry.
   - Evidence class: CPU measurement on stored raws plus source inspection. The causal split between mismatch and model is a hypothesis.
5. **Registration would not fix it.** Removing the fitted translation lowers the far-field over-16 fraction by only about 30% (C01 0.056 → 0.038, C10 0.149 → 0.111). That stays about 9-21 times FLUX's 0.004-0.008 on the same cases (corrected after review 3 F2). Qwen native raws regenerate texture far from the edit as well as shifting it. A declared per-route registration step would not make them pass an outside-pixel bound. It would only remove the alignment-tolerance failure.

**Proposed fix (not applied; PM decision).** `qwen21_editor.py` is evidence-hashed, and the fix needs GPU requalification.
- **Change.** Make the adapter's condition canvas equal the target canvas. Either derive `output_resolution` so that `calculate_dimensions(r², w / h)` equals the target floored to 32 (1248 for 1536x1024 and 1024x1536; 2048 for 2048²), or validate with `qwen21_condition_geometry(...).canvases_match` and refuse a mismatched profile.
- **Cost.** About 1.5 times the condition tokens at 1536x1024 (canvas area 1536x1024 against 1248x832) and 4 times at 2048², with matching VRAM and time.
- **Budget.** The prompt-position budget uses the condition dimensions (`qwen21_editor.condition_frames` and `qwen_prompt_tokens`), so `max_positions` must be re-checked.
- **Tests.**
  - A unit test that the adapter's condition canvas equals the target canvas, or that the mismatch is refused, for the profile sizes.
  - A GPU rerun of the Qwen WP8 rows C01, C10 and C12 with the matched canvas, measured with `displacement`. Acceptance: |tx| and |ty| at most 0.5 px.
  - If the displacement persists, it is model-side and Qwen native stays `pixel_exact` or review-only.
- **Hidden fixes rejected.** No realignment or compositing of the raw was applied or proposed to hide the drift.

### NumPy runtime pin (decision 159c)

- `requirements.txt`: `numpy==2.5.3` added, with a comment citing 159c. It is the version installed in the canonical `.venv` (`pip show`) and the one already pinned in `requirements-editor-windows-cu130.lock` and `requirements-sam3-windows-cu130.lock`.
- `requirements-dev.txt`: its own `numpy==2.5.3` line was removed. It includes `-r requirements.txt`, so the pin is not duplicated. The dev profile resolves the same version.
- `tests/unit/test_requirement_pins.py`: new `test_numpy_is_one_runtime_pin_shared_by_every_manifest`. It checks that the runtime file pins NumPy, the dev file does not repeat it, both Windows CUDA locks pin it, and every NumPy pin across `requirements*.txt` and `requirements*.lock` equals the runtime pin.
- **Deviation from the brief's "runtime lock" wording.** `requirements.lock` was not edited. The repository's documented rule makes it a regenerated historical foundation snapshot, never hand-maintained, and the R2 runtime pins did not touch it either. No other runtime lock exists for the correction image. The PM decides whether to regenerate the lock.
- No install was made. `pip check` reports no broken requirements.

### Labelling package (decision 159b)

**Command** (main checkout as `--project-root`; the stored runs are read-only):

`python scripts/bounded_drift_realdata.py label-package --project-root <main> --run runs/r2-editor-comparison/wp8-final-e --run .../wp8-final-q --run .../wp8-final-d --run .../wp8-final-c --held-out-report .tmp/worktrees/r3-bounded-drift/.tmp/calibration/held-out-3.json --group sdxl_composite=sdxl-images-edit:composite_final --group flux_native=flux2-klein-images-edit:native_raw --group qwen_native=qwen-image-images-edit:native_raw --group global_relight=*:global_raw --group sdxl_native=sdxl-images-edit:native_raw --output-dir .tmp/r3p-labels`

**Output** in the main checkout's `.tmp/r3p-labels/`, written create-only with LF endings. Images are referenced by relative path only: nothing is copied, and nothing is tracked.

| File | sha256 | Content |
|---|---|---|
| `labels.csv` | `f416056545e3a7c68e00fbe68ca200ff1c666c7ce206de35cbb2624c60adf1a5` | One row per item: `item_id`, `group`, `case`, `route`, `role`, the output, source, mask and raw paths with their sha256, `held_out_3_seen`, `split`, and empty `label` and `note` columns |
| `index.html` | `af431ab35f8b55925dbf07fe622f18d0a73e838646bb22f4de969334ed0c6615` (rebuilt after review 3 F1; first build `6e2dd946…`) | Contact sheet: source, output and mask per item, a Flicker toggle, good/bad/unsure buttons, a note field, and "Export labels CSV" |
| `manifest.json` | `1527b9313e6dfa18623f3e4a5c4cf4c13fd68ef9ca90dd2f0d4fd7addeb7f582` | Schema `bounded-drift-label-package-v1`: the groups, runs, instructions, per-group counts, the held-out report digest (`83afc4e7…`), the CSV digest, and every item with its digests |

| Group | Route and role | Items | Cases |
|---|---|---|---|
| `sdxl_composite` | SDXL, composite final | 9 | C01, C03, C07, C10, C12, json-lake, tags-mug, xml-umbrella, zh-mug |
| `flux_native` | FLUX.2 Klein, native raw (decision 154 `native_only`) | 10 | C01, C03, C07, C10, C12 and five diagnostics |
| `qwen_native` | Qwen-Image, native raw | 5 | C01, C03, C07, C10, C12 |
| `global_relight` | any route, global raw | 3 | C06 on FLUX, Qwen and SDXL |
| `sdxl_native` | SDXL, native raw (lets the calibration test decision 154's "SDXL keeps composite unless calibration says otherwise") | 9 | as `sdxl_composite` |

- **Every referenced file was re-read and verified against its recorded digest** when the package was built.
- **Browser check** (a scratch loopback server limited to `.tmp/r3p-labels` and `runs/r2-editor-comparison`, stopped afterwards): all 105 images load, including the `.blob` sources; there is no horizontal scroll; a label updates the counter; Flicker alternates source and output; the export produces 37 lines (header plus 36).
- **Held-out flag.** All 36 items have `held_out_3_seen=yes` and `split=calibration`. Every stored WP8 candidate (27 unique rows) was measured by the attempt-2 held-out run, so none of them may enter a future test split. The CLI derives the flag from the held-out report's keys and refuses an unknown key.
- **Shortfall against the brief's target** of about 10-20 items per route, balanced good and bad:
  - The stored WP8 pool holds only 5 Qwen and 3 global items.
  - Whether the items are good or bad is unknown until the user labels them; the PM's earlier labels covered 16 items only as general statements.
  - The package uses every stored item. A balanced set needs a new GPU batch, which is the test split below.

### Attempt 3 pre-registration (written before any calibration run)

1. **Labels.** The user labels each item `good`, `bad` or `unsure` for preservation only, following the page's instructions. `unsure` items are excluded. A label applies to the exact bytes named by the CSV digests, and changed bytes invalidate the label.
2. **Split.**
   - **Calibration split:** the 36 items above, all already seen by the attempt-2 held-out run.
   - **Test split:** a new GPU batch (PM decision, GPU required). Per calibrated route it needs at least 10 fresh items on sources and prompts not used in WP8, with at least 3 user-labelled bads.
     - Real failures come first. If they are short, the test reports how many real bads it has and does not substitute synthetic ones.
     - The test items are labelled before any metric is computed on them and are evaluated once.
3. **Per-route derivation.**
   - The run-3 rule (`derive_thresholds`, inputs geometry v2 as in `N057-bounded-drift-calibration-inputs.json`, unchanged) is run separately per route.
   - **Known goods:** the route's user-labelled real goods together with the run-3 synthetic decisive goods.
   - **Known bads:** the route's user-labelled real bads together with the synthetic decisive bads.
   - **Placement:** the same headroom (×1.5 plus the field's step) and the midpoint to the nearest decisive bad beyond that bound, clipped to the safety range.
   - **Routes and roles:** SDXL and FLUX are calibrated on the role each route delivers (SDXL composite final, FLUX native raw). `sdxl_native` is calibrated only if the user asks to test SDXL native.
4. **Calibration acceptance per route (resubstitution).**
   - The route needs at least 5 real goods and at least 3 bads (real, or synthetic decisive bads of that route's scope).
   - Every labelled good must pass, and every labelled bad must be refused by a violation of its own scope.
   - Otherwise the route gets no thresholds and stays `pixel_exact`.
5. **Route exceptions.**
   - **Qwen native:** not calibrated until the PM decides the displacement fix and a matched-canvas GPU rerun is measured, because the current raws exceed the 2 px alignment tolerance by construction.
   - **Global relight:** 3 stored items cannot meet step 4. It stays review-only until the test batch adds items.
6. **Test acceptance** (frozen thresholds, one evaluation): no labelled bad may pass, and at least 7 of 10 labelled goods must pass, per route. The 7/10 bar is a PM proposal for the PM and the user to confirm before the test batch runs.
7. **Never:** retune on the test split, reuse the run-3 thresholds `2dcad4b8…` as a result, or move a calibration item into the test split.

### Completion report (attempt 3)

**Changed files** (base `c78bebb`):
- new `src/image_correction/bounded_drift_realdata.py`:
  - the displacement diagnosis: phase correlation, robust affine fit, Fourier residual and the pinned Qwen-Image-2.1 canvas arithmetic;
  - the labelling package: held-out identities, digest-verified items, CSV, contact sheet and manifest.
- new `scripts/bounded_drift_realdata.py`: the `displacement` and `label-package` CLI. Outputs go only under `<root>/.tmp`, create-only, with LF endings. The import origin is asserted.
- new `tests/unit/test_bounded_drift_realdata.py`: 32 collected test items (parametrized cases included) and two Hypothesis properties.
- `requirements.txt`, `requirements-dev.txt` and `tests/unit/test_requirement_pins.py`: the NumPy pin.
- `docs/note/N057-bounded-drift-calibration.md` and its index row in `docs/note/README.md`: an attempt-3 section.
- Not changed: every runtime module, profile and evidence-hashed file, and `requirements.lock`.

**Checks** (canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP, TMP, basetemps and caches under `<worktree>/.tmp/r3p-att3`):

| Check | Result | Label |
|---|---|---|
| `ruff check` and `ruff format --check` (src, tests, scripts), `flake8` (src, tests), `mypy` (CI scope) on the final bytes | all pass; mypy reports no issues in 176 source files | static |
| Delta tests: `test_bounded_drift_realdata.py` and `test_requirement_pins.py` | 35 passed; `bounded_drift_realdata.py` coverage 96.87% | unit |
| Import origin, parent and child process | `<worktree>/src/image_correction` | environment |
| `pip show numpy`, `pip check` (read-only) | 2.5.3; no broken requirements | environment |
| Displacement diagnosis, twice (256 and 512 px tiles) | as above | CPU measurement on stored artifacts |
| Label package build and browser check | 36 items, digests verified, 105/105 images load | CPU tooling; manual UI check |
| Targeted mutants (`<worktree>/.tmp/r3p-att3/mutants.json`) | 6/6 killed; control 35 passed | mutation |

| Mutant | Change | Focused test | Result |
|---|---|---|---|
| M1 | phase-correlation cross-power sign flipped | `test_phase_correlation_recovers_integer_and_subpixel_shifts` | killed |
| M2 | robust gate keeps every tile | `test_fit_recovers_translation_and_scale_and_drops_outliers` | killed |
| M3 | `_grid_centre` drops the `- 1` | `test_qwen21_condition_geometry_follows_the_pinned_arithmetic` | killed |
| M4 | `split` is always `unassigned` | `test_label_items_dedupe_reruns_flag_seen_items_and_bind_digests` | killed |
| M5 | the source digest re-check is removed | `test_label_items_refuse_any_tampered_referenced_file` | killed. This mutant would have survived the first test, which tampered only the mask; the sibling sweep now tampers each of the four referenced files. |
| M6 | `requirements.txt` pins `numpy==2.5.2` | `test_numpy_is_one_runtime_pin_shared_by_every_manifest` | killed |

**Configuration audit.** No runtime configuration changed. The rows below are the new offline CLI's inputs and the dependency pin.

| Value | Validation | Example or profile | Override or failure test | Class |
|---|---|---|---|---|
| `--tile-px` (256) | int ≥ `MIN_TILE_PX` 32 and ≤ the image (`DisplacementSettings`) | this section's commands | `test_cli_displacement_reports_rows_and_reaches_every_setting` (64); `test_displacement_settings_are_validated`; `--tile-px 8` refused | configurable |
| `--stride-px` (128) | positive int | same | same CLI test (32); settings test | configurable |
| `--min-peak` (0.1) | finite, in (0, 1] | the 512 report uses 0.05 | CLI test (1.0 gives no fit); settings test | configurable |
| `--exclude-margin-px` (32) | non-negative int | same | CLI test (0); settings test | configurable |
| `--far-px` (64) | non-negative int | same | CLI test (4); settings test | configurable |
| `--pixel-tolerance` (16) | int 0..255 | same | CLI test (0); settings test | configurable |
| `--max-image-pixels` (16 777 216) | positive; the decoder refuses larger images | same | CLI test (1000 is refused, exit 1, nothing written) | configurable |
| `--route-condition-resolution ROUTE=N` | positive int, a new ROUTE | `qwen-image-images-edit=1024` (WP8 profile value) | CLI test (`route-a=1024`; `route-a=0` and `noequals` refused) | configurable |
| `--pair KEY SOURCE RAW N\|none` | paths inside the root and existing; N positive | the qualification pairs | CLI test (896) | configurable |
| `--group NAME=ROUTE:ROLE` | `GroupSpec.parse`; unique names; known role | the five groups above | Hypothesis parse property; duplicate refused | configurable |
| `--max-per-group` (20) | int ≥ 1 | same | `label-package` CLI test (1 leaves 1 out; 0 refused) | configurable |
| `--output`, `--output-dir`, `--held-out-report` | resolved under `<root>/.tmp`; outputs create-only | same | CLI create-only test; another checkout and unknown held-out keys refused | configurable |
| `numpy==2.5.3` | pin test across all manifests | `requirements.txt` | `test_numpy_is_one_runtime_pin_shared_by_every_manifest`; M6 | artifact-bound (dependency identity, decision 159c) |

**Retained literals in the changed path.** No defects were found.
- **protocol-bound:**
  - the method constants `UPSAMPLE_FACTOR` 20, `REFINE_HALF_WIDTH_PX` 1.5, `SPECTRUM_FLOOR`, `ROBUST_SCALE` 3, `MAD_TO_SIGMA` 1.4826, `MIN_GATE_PX` 0.25, `FIT_ROUNDS` 3, `MIN_FIT_TILES` 4 and `REPORT_DECIMALS` 4;
  - the schema strings `bounded-drift-displacement-v1` and `bounded-drift-label-package-v1`;
  - `CSV_COLUMNS`, `LABEL_VALUES` and `LABEL_INSTRUCTIONS`;
  - the CLI exit codes 0, 1 and 2.
- **safety-bound:** `MIN_TILE_PX` 32 (the estimator's validity floor) and the 8 px minimum of `phase_correlation`.
- **artifact-bound:** `QWEN21_VAE_SCALE` 16 and `QWEN21_DIMENSION_MULTIPLE` 32 (pinned diffusers `e0118ade`).
- **protocol-bound (label page, added after review 3 F3):** the storage key prefix `preservation-labels-v2:` plus the package id, the export file name `labels-filled.csv`, the exported `package_id` column, the page CSS, the 600 ms flicker interval (a viewing aid with no effect on labels or evidence), and the `package_id` format check (64 lower-case hex characters, a sha256 digest; re-review R1).
- **test-only:** fixture textures, sizes and shifts.

**Self-review** (every dimension):
- **Correctness:**
  - the sign convention is pinned by tests and the M1 mutant;
  - the sub-pixel bias was measured and the test tolerances follow it;
  - the fit falls back to `None` below 4 tiles and reports no scale without spread;
  - the Qwen arithmetic was checked against the pinned source.
- **Edge and failure paths:**
  - flat tiles, missing tiles, unknown held-out keys, tampered files, bad flags and existing outputs all refuse;
  - an `assert` in `build_label_items` became an explicit `CalibrationError`.
- **Security and secrets:**
  - `.secrets/` was not touched;
  - outputs are confined to `<root>/.tmp`;
  - the contact sheet JSON-escapes `</` and links only relative paths;
  - the scratch server served only two allowlisted prefixes on loopback and was stopped.
- **Evidence binding:** every package item carries its digests, which were re-verified at build time. The manifest binds the CSV and the held-out report.
- **Lifecycle:** CPU only. The loopback server and its launcher were stopped, port 8765 is free, and no process is left running.
- **Docs:** N057 and its index row only. Other docs wait for acceptance.
- **Acceptance steps 1-5 of the assignment:** all met. No calibration run and no phase A.

**Hash-scope impact.**
- The new module is in `src/image_correction`, so it joins the WP8 `implementation_closure` digest, which is already stale on this branch.
- `requirements.txt` is in no evidence scope.
- The NumPy version recorded by served evidence is unchanged.

**not_run:**
- Any calibration run, phase A and the test-split GPU batch: out of scope, and they need user labels and a PM decision.
- The GPU rerun with a matched Qwen canvas: proposed, needs GPU and a PM decision.
- The full suite: worktrees never run it.
- Linux: Ubuntu CI.
- The Hypothesis `explore` profile: it is for reviewers.
- Regenerating `requirements.lock`: by convention a PM or regeneration task.
- A manual check in the user's own browser over `file://`: the check above used a loopback server, so the `file://` path, where relative links and `localStorage` are expected to work in Chromium browsers, is unverified.

**Lessons learned** (proposed for `tasks/LESSONS_LEARNED.md` at acceptance):
- **A digest test that tampers one file proves one check.**
  - **Symptom:** M5, which removes the source re-check, would have survived the first tamper test.
  - **Root cause:** the test tampered only the mask.
  - **Prevention:** a binding test tampers each bound file (a parametrized sibling sweep).
- **Test the source-derived model before trusting it.**
  - **Symptom:** the half-token offset derived from the pinned RoPE source predicted -8 px at 2048², but -3 px was measured.
  - **Prevention:** label a derived prediction as a hypothesis until a measurement confirms it, and keep the measurement tool independent of the hypothesis.

### Handoff (attempt 3)

- **Current status:** REVIEWING. The diagnosis, the NumPy pin, the labelling package and the pre-registration are done. No calibration run. The worktree holds uncommitted changes for the PM.
- **What was already done:** see the completion report above.
- **What the next agent must do:**
  1. The user labels the 36 items in the main checkout's `.tmp/r3p-labels/index.html` and returns the exported `labels-filled.csv`.
  2. The PM decides on the Qwen matched-canvas fix (GPU requalification), confirms the 7/10 test bar, and plans the test-split GPU batch.
  3. Run the per-route calibration on the calibration split exactly as pre-registered.
- **What must not be repeated:**
  - the displacement diagnosis on the same raws;
  - the research rows above;
  - runs 1-3 and the held-out evaluation with `2dcad4b8…`;
  - moving any of the 36 items into a test split.

### PM fix after review 3 (2026-10-07)

Review 3 (`tasks/R3P_ATTEMPT3_REVIEW.md`) returned the attempt on F1 (P2). The PM fixed the P2 and the three P3 items directly, so no ladder attempt was used. A fresh reviewer checks only the delta.

- **F1, label identity binding.**
  - `contact_sheet_html` takes `package_id`, the sha256 of `labels.csv`, and refuses anything that is not a lowercase 64-hex digest.
  - The browser storage key is `preservation-labels-v2:<package id>`.
  - Each saved label records the `output_sha256` it was given for. On load, an entry whose digest differs is dropped. The export writes a label only when the digests match, and adds a `package_id` column.
  - The script passes the CSV digest.
  - Tests:
    - `test_saved_labels_are_bound_to_the_package_and_the_output_bytes`;
    - the CLI package test now checks the page's package id;
    - the invalid-id refusals.
  - A behavioural probe (node with a minimal DOM double and one shared `localStorage`, scratchpad `label_page_probe.js`) ran the rebuilt page:

    | Case | Result |
    |---|---|
    | Same package | label kept (1/36) |
    | Another package id | 0/36 prefilled |
    | Same package, one output digest changed | label dropped, exported unlabelled |
    | Export header | ends in `package_id` |

- **Package rebuilt** with the same command. `labels.csv` (`f4160565…`) and `manifest.json` (`1527b931…`) are byte-identical to the first build; `index.html` changed to `af431ab3…`. The user has not labelled yet.
- **F2.** The ratio is corrected to about 9-21 times FLUX's 0.004-0.008, in N057 and above. The 2048² scale note is added.
- **F3.** The label-page literals are classified above.
- **F4.** The `</` escape is now tested with a hostile `case` value.
- **Cleanup.** `<worktree>/.tmp/hypothesis` is deleted; it had no links.
- **Checks.**
  - ruff, ruff format --check, flake8 and mypy are clean on the three touched code files.
  - `test_bounded_drift_realdata.py`: 33 passed with 2 workers.
  - The import origin is the worktree `src`.

### Delta re-review of the PM fix (2026-10-07)

The verdict is ACCEPT WITH RESIDUALS (`tasks/R3P_ATTEMPT3_REREVIEW.md`). F1 to F4 are fixed. R1 is classified above. The remaining items are residuals, and none blocks the labelling:
- **R2.** The page-script tests match strings, so mutant M1, which removes the not-an-object guard, survived.
- **N1.** A stored array fails closed but loses the labels; adding `Array.isArray` to the guard would fix it.
- **N2.** `contact_sheet_html` should refuse duplicate `item_id` values itself.
- **N3 (required before any label is scored).** Ingesting `labels-filled.csv` must check that `package_id` equals the manifest's CSV digest, that the non-label columns equal `labels.csv`, and that every image file still matches its digest.
- **N4.** The `__PACKAGE__` sentinel is replaced after the item data is inserted; this fails closed as a blank page.

The next R3-P step is to receive the user's labels, then build the N3 ingestion, then follow the pre-registration.

## 2026-10-07 preservation label-page v3 fix (Sol 6.1, tier 2)

The following copied task template is completed by the task-specific brief and audit below. Parent AGENTS.md release 0.21 applies; the worktree's 0.20 rules remain byte-identical to CLAUDE.md and are not rewritten by this scoped task.

### Completed brief before runtime changes

- **Task name / role / model:** R3-P preservation label-page fix; Developer/AI Engineer; user-assigned GPT-6.1 Sol, tier 2, high-risk evidence binding. No model override or delegated implementation.
- **Objective:** show recorded edit context and approved support outlines, ask one preservation question per item, and isolate v3 labels from the invalid quality-only v2 labels.
- **Current status:** PLANNING, base `2811e7aa3c14dabf8c2a73ed4659c659d9087a3e`, branch `r3-bounded-drift-20261006`.
- **Already done:** task, related source/caller/tests, N057, lessons and parent 0.21 rules read; canonical interpreter, pip and worktree import origin verified.
- **Scope:** offline module, CLI, affected unit tests, N057/index and task continuity documents. No runtime policy, thresholds or services changed.
- **Expected output:** three create-only package files in this worktree's `.tmp/r3p-labels-v3/`, tests/static checks, 3-10 focused copied-source mutants, task handoff, local commit or staged changes if Git is blocked.
- **Acceptance:** all 36 existing identities retained; request text or explicit missing marker; exact source/output outlines and absolute RGB difference; local/global question IDs in CSV/manifest; old storage never read and old saved entries rejected; package/output digest checks and hostile text safety preserved.
- **Constraints:** no GPU, installs, network, secrets or evidence writes. Canonical venv read-only; owned temp/cache trees only, removed after checks. Package is inside the writable worktree because canonical `.tmp/r3p-labels-v3/` lies outside this session's write boundary.
- **Do not repeat:** WP8 inference, displacement diagnosis, calibration, original labels or old mutants. Existing `.tmp/r3p-labels/` labels are quality-review evidence only, never calibration input.

### Research required before code

Locate the row-specific recorded request and its digest/source binding; verify installed image encoding APIs; inspect current package/export protocol and v2 isolation. No new external service/library or dependency is introduced.

### Configuration impact (completed before runtime edits)

No model/provider/device/worker/inference/deadline/lifecycle settings change: this is offline CPU package tooling. Existing CLI `--project-root`, `--run`, `--held-out-report`, `--group`, `--max-per-group`, and `--output-dir` remain validated by the existing parser/path resolver. Add `--max-image-pixels` to `label-package` with the existing CLI default 16,777,216 and a positive validation, to bound preview decoding. The sheet schema, question IDs, v3 storage prefix, outline rendering and exact unscaled difference are protocol-bound presentation/evidence semantics. No deployment profiles apply. Each item adds request text/provenance, `global_edit` and `label_question`; CSV changes force a new digest/package identity.

### Research evidence (before first code change)

| Question | Source and version | Read | Finding | Class |
|---|---|---|---|---|
| Which request belongs to a candidate? | WP8 `wp8-final-e` C01 final report and its job's `reviewed_authorization-*.blob`; repository `2811e7a` | raw | Report `job_id` selects the job artifact; `support_request.reviewed_plan.plan.edits[].change_instruction` records reviewed edit instructions. Both reviewed-plan provenance and support evidence name the source digest. Read the exact row, never infer an instruction from the case name. | source-verified |
| Which pixels may change? | `bounded_drift_calibration.py:discover_candidates`, `decode_rgb`, `decode_mask`, repository `2811e7a`; N057 attempt 3 | raw | StoredCandidate binds source/raw/support/final digests. Decode the approved support, never derive it from candidate differences. | source-verified |
| Can installed Pillow encode RGBA outlines and RGB differences? | Installed Pillow 12.3.0 `PIL/Image.py:fromarray`; existing test `_png`, NumPy 2.5.3 | raw | `fromarray` consumes uint8 arrays; `save` encodes PNG to BytesIO. Use signed int16 subtraction before absolute difference, then uint8; no alignment or amplification. | source-verified |
| Existing package binding and old-label isolation? | `contact_sheet_html`, CLI `_label_package`, tests; PM fix and delta re-review in this task at `2811e7a` | raw | Package id is CSV SHA-256; old v2 storage keyed by package and output digest. v3 must use a new namespace plus question binding and export a question ID. Existing labels lack this preservation context and are quality-only. | source-verified; user requirement |

### Completion report

- **Work completed:** row/job/source-bound recorded edit requests; approved-mask inner outlines on both images; exact absolute RGB difference toggle; one local/global question per item; v3 storage and export identity. No mask or image is inferred from the edit intent, and no source pixels are pasted onto an output.
- **Important changes and reasons:** v2 user labels are quality-review evidence only, permanently excluded from preservation calibration. New CSV columns change the sheet digest; new storage namespace and question-aware saved-state validation prevent old labels from prefill. Export carries package ID, per-item output digest and local/global question ID. No CSV import is provided; the PM-owned ingestion step must allowlist these IDs and reject old/missing question IDs.
- **Problems/remaining work:** connected browsers are unavailable (`chrome` unavailable, browser inventory empty), so visual/file-browser QA is `not_run`. CPU tests use a labelled Node DOM/storage double; they prove execution and data/controls, not browser rendering or image quality. Independent high-risk review and all ingestion/calibration remain pending.
- **Environment:** Windows, canonical Python 3.12.10, NumPy 2.5.3, Pillow 12.3.0, pip 25.0.1; canonical environment unchanged. Parent and copied-source import origins asserted. No installs, GPU, provider/network calls, secrets access or `runs/` writes.
- **Skills:** the computer-use skill was read for optional browser QA; the available browser tool reported no browsers. Config-audit/handoff obligations are fulfilled in this task template; no claim of loading unavailable skills.

### Checks and commands

Every Python command uses `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src`, `TMP=TEMP=<worktree>/.tmp/r3p-label-fix`, and local Ruff, mypy and Hypothesis cache roots.

| Check | Command/scope | Result |
|---|---|---|
| Affected CPU tests | `-m pytest tests/unit/test_bounded_drift_realdata.py -n 2 -o pythonpath=<worktree>/src --basetemp=.tmp/r3p-label-fix/pytest -p no:cacheprovider` | 43 passed (first implementation check); final validation recorded below |
| Static checks | `-m ruff check`, `-m ruff format --check`, `-m flake8`, `-m mypy --cache-dir .tmp/r3p-label-fix/mypy`, all three changed Python files | Initial lint found five long lines, corrected; final validation recorded below |
| Targeted mutations | copied `src` under task-owned scratch; each child asserts package/module origin and uses `-o pythonpath=<copy>/src`; one focused test, no parallel workers | 8/8 killed, details below |
| Browser | computer-use browser creation/inventory | `not_run`: no browser available; no tab/server started |
| Full suite/Linux/GPU/live/quality/performance | Outside this offline page task | `not_run` |

| Mutant | Changed behaviour | Focused regression | Result |
|---|---|---|---|
| M1 | Read v2 storage | `test_page_rejects_v2_labels_wrong_questions_digests_and_saved_shapes` | killed |
| M2 | Ignore output digest | same | killed |
| M3 | Ignore question identity | same | killed |
| M4 | Treat global as local | `test_label_request_question_scope_and_outline_data_are_bound` | killed |
| M5 | Fill support instead of outline | same | killed |
| M6 | Subtract uint8 (wraparound) | same | killed |
| M7 | Ignore authorization job binding | `test_recorded_edit_request_refuses_unbound_evidence[job]` | killed (`DID NOT RAISE`) |
| M8 | Hide recorded instructions as missing | `test_label_request_question_scope_and_outline_data_are_bound` | killed |

The mutation harness initially recognized only `AssertionError`, so it misclassified M7's expected `DID NOT RAISE` failure as not killed. The saved failure was inspected and classified correctly; M1-M7 were not replayed. M8 then ran separately. No setup/collection failure is counted as a kill. All scratch logs are removed after these outcomes are recorded here.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Preview pixel budget | `label-package --max-image-pixels`, CLI and `contact_sheet_html` | positive integer; existing bounded RGB decoder rejects oversized inputs | package command uses 16777216 | CLI test overrides 24576; 1000 refuses with no output; 0 refuses; direct-page budget test | configurable |
| Output/package location | existing `--project-root`, `--output-dir` | resolved under project `.tmp`, create-only | this worktree `.tmp/r3p-labels-v3` with canonical read-only run inputs | existing CLI wrong-directory and repeat-output refusal tests | configurable |
| Package schema v3 and sheet digest | `LABEL_PACKAGE_SCHEMA_VERSION`, manifest `package_id`, CSV SHA-256 | lowercase 64-hex package ID; source/output/raw/mask digests rechecked | generated manifest/page | CLI three-bound-files test; saved-state test; bad-ID and tamper sweeps | protocol-bound |
| Request text | `LabelItem.edit_request` from exact report job authorization | reviewed instruction list of nonempty strings; empty/missing records remain explicit | CSV/manifest per item | request/scope/outline test; missing global context fixture | protocol-bound |
| Request evidence path | `edit_request_evidence_path` | row report job id, store containment, exactly one artifact, root-relative path | CSV/manifest per item | unbound-evidence `[job,multiple]` tests | protocol-bound |
| Request evidence digest | `edit_request_evidence_sha256` | artifact bytes match SHA-256 filename; both source digests match item | CSV/manifest per item | unbound-evidence `[digest,source]` tests | protocol-bound |
| Global edit flag | `LabelItem.global_edit`, CSV/manifest | no approved mask => global question; approved global discovery still enforced | three real global rows | metadata and behavioral global-path tests; M4 | protocol-bound |
| Question ID and text | `LOCAL_LABEL_QUESTION`, `GLOBAL_LABEL_QUESTION`, `LABEL_QUESTIONS` | scope-derived allowlist; stored/exported question must match item | CSV, manifest question registry, page | one-question/export probe and wrong/missing-question rejection; M3 | protocol-bound |
| Answer mapping and note | `LABEL_VALUES`, page answers | local no-visible-change/global-kept => good; changed => bad; unsure; note string | page/export | behavioral answer/note CSV quoting test; bad saved label/type probes | protocol-bound |
| Storage namespace | `preservation-labels-v3:<CSV digest>` | no v2 lookup/migration; saved output/question/shape validation | page script | v2, other-package, wrong-digest/question and malformed-state behavioral sweep; M1-M3 | protocol-bound |
| Mask-outline preview | page `mask_outline_data` | decode only verified support at source geometry; 4-neighbour inner boundary, holes/frame edges retained | same RGBA PNG overlay on source and output | exact outline and holes/frame-edges tests; behavioral same-outline check; M5 | protocol-bound |
| Absolute-difference preview | page `absolute_difference_data` | verified equal-size RGB; signed int16 absolute difference, no alignment/amplification | embedded PNG, toggle on output frame | exact array comparison and behavioral toggle; M6 | protocol-bound |

**Retained literal classification:** all new schema/field/question/answer/storage/export strings, missing-request marker, instructions, PNG/RGBA/RGB encoding identities, signed difference arithmetic, 4-neighbour boundary indices, magenta RGBA values and CSS/layout/filter values are protocol-bound data or presentation constants, with no effect on calibration thresholds or approved edit scope. Root/store containment, exact-one-artifact/id rules, saved-byte/question consistency, and positive pixel validation are safety-bound fail-closed invariants. Existing displacement/Qwen constants and unchanged CLI defaults retain the earlier task audit's protocol/artifact/configurable classifications. Synthetic shapes, text, digests, DOM/storage/Blob doubles, Node probe timeout and fixture budgets are test-only. No new deployment profile, service, material hidden default or unclassified literal.

### Self-review and handoff

- **Current status:** REVIEWING; implementation and CPU validation complete, independent review pending. Package hashes and Git outcome are recorded below.
- **What was already done:** all requested page behaviour, protocol separation, bound 36-item package and focused tests/mutants; review checked correctness, corrupt/missing inputs, evidence binding, hostile text/sentinels, settings, lifecycle and docs. Duplicate item IDs now refuse; sentinels are replaced before data insertion; saved arrays/invalid values fail closed. N057 records the invalid-label discovery.
- **What the next agent must do:** review this high-risk delta; visually inspect the file page when a browser is available; obtain new preservation labels; implement N3 ingestion with exact manifest/CSV package binding, non-label equality, file digest revalidation and explicit per-item question-ID allowlist. Keep global scoring separate. PM can rebuild the package create-only at canonical `.tmp/r3p-labels-v3/` if needed; link paths depend on output location, so do not simply move the HTML.
- **What must not be repeated:** never import, migrate, prefill or calibrate from v2 labels; preserve them only as quality-review evidence. Do not modify/regenerate WP8 runs, replay diagnosis/calibration or unchanged mutants, adopt thresholds, flip profiles or promote unit/DOM evidence to live/visual quality acceptance.

### Final validation, package and blockers

Final checks: **43 passed in 8.29 s**, two workers; Ruff check and format check, Flake8 and mypy passed on all three changed Python files. Mypy printed only existing unused-override notes. `git diff --check` passed. AGENTS.md and CLAUDE.md were verified byte-identical and remain unchanged. The configured Git identity was read as `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`; no hooks or attribution changes were made.

The package command used:

```text
python scripts/bounded_drift_realdata.py label-package
  --project-root D:/Project_github/Enhance_Diffusion_model_pipeline
  --run runs/r2-editor-comparison/wp8-final-e
  --run runs/r2-editor-comparison/wp8-final-q
  --run runs/r2-editor-comparison/wp8-final-d
  --run runs/r2-editor-comparison/wp8-final-c
  --held-out-report .tmp/worktrees/r3-bounded-drift/.tmp/calibration/held-out-3.json
  --group sdxl_composite=sdxl-images-edit:composite_final
  --group flux_native=flux2-klein-images-edit:native_raw
  --group qwen_native=qwen-image-images-edit:native_raw
  --group global_relight=*:global_raw
  --group sdxl_native=sdxl-images-edit:native_raw
  --output-dir .tmp/worktrees/r3-bounded-drift/.tmp/r3p-labels-v3
  --max-image-pixels 16777216
```

The executable/environment are the canonical ones recorded above. The final package was rebuilt create-only after deleting only its three task-owned draft files; no canonical package/evidence files were changed. A read-only verification compared all original non-label identity columns across 36 rows, rehashed every source/output/raw/mask/request artifact, checked LF output, page links and embedded views, schema/package digest and global question counts. All 36 have recorded requests; all retain `held_out_3_seen=yes`, `split=calibration`; labels and notes start empty. No item was omitted. Embedded full-resolution difference PNGs make the HTML approximately 87.4 MiB; browser load/render performance has not been measured.

| File under this worktree `.tmp/r3p-labels-v3/` | Bytes | SHA-256 |
|---|---|---|
| `index.html` | 91685745 | `4454a35cb1dc7e79d875218c4f688cc35a491019cf7965057b020a5a359dd0be` |
| `labels.csv` | 49800 | `56689ea2f4c045cab516249e70cfb723a9b1ed4c4f465b019220d26259210592` |
| `manifest.json` | 46762 | `4cfceb5ef316e520152f34dfb07a2ad20f0676757199bbab4dac3ddf42df9b22` |

- **Git outcome:** `git add --` of the ten intended changed files failed: `Unable to create 'D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r3-bounded-drift/index.lock': Permission denied`. Canonical Git metadata is read-only to this sandbox. No staging or commit occurred; there is no staged diff. Commit is `not_run` because staging is blocked. Branch/HEAD remain `r3-bounded-drift-20261006` / `2811e7aa3c14dabf8c2a73ed4659c659d9087a3e`. Push is `not_run` (not requested).
- **Cleanup outcome:** the only new scratch tree is `.tmp/r3p-label-fix/`, **81655600 bytes**, verified under the worktree with zero reparse points. Tool approval policy rejected both containment-checked and narrower native PowerShell deletion with only `blocked by policy`; elevation/approval is unavailable. **0 bytes reclaimed** from that tree; it remains for the PM to remove. Final `.tmp/r3p-labels-v3/` is retained intentionally. Pre-existing `.tmp/calibration`, `.tmp/mutants`, `.tmp/r3p-att3` are not owned by this task and are untouched. No running process remains.
- **PM completion steps:** stage/commit the ten intended files from an authorized Git environment; remove only `.tmp/r3p-label-fix/`; independent review and browser inspection; acquire new preservation labels and implement bound ingestion before calibration. The page fix is ready for CPU/source review, but Git and cleanup requirements are blocked by this execution environment, not declared complete.
- **Hash-scope impact:** the offline module change alters the WP8 implementation closure; historical evidence is used read-only, never rebound or requalified by this task.

## PM fix after label page v3 review 1 (2026-10-07)

- Sol review 1 (.tmp/codex-reviews/r3p-labelpage-review-sol.md): F1 P2 reproduced, '<!--<script>' in request/case text switched the HTML tokenizer to the double-escaped script state and broke the page. Class fix: new _script_json escapes <, >, &, U+2028 and U+2029 in every JSON value embedded in the script (items, columns, package id, questions); parametrized regression test (4 hostile forms). 47 passed; ruff, flake8, mypy clean.
- F2 P3 (stale 'uncommitted' wording in continuity docs): superseded by the docs-condense restructure; no edit here.
- Package rebuilt create-only at canonical .tmp/r3p-labels-v3/ (links are relative to that location): index.html 2e6823d80754eb43163692ef30ca6f53c4f4ceed9559d1cbae74227be223e10a, labels.csv 56689ea2f4c045cab516249e70cfb723a9b1ed4c4f465b019220d26259210592, manifest.json 4cfceb5ef316e520152f34dfb07a2ad20f0676757199bbab4dac3ddf42df9b22 (same 36 items and package id as the worktree build).

## Preservation labels received and N3 brief (2026-10-07, decision 166)

- The user returned the v3 preservation labels: `.tmp/r3p-labels-v3/returned/labels-filled-preservation-v3-20261007.csv` (sha256 `5e1a54e3ec6a0e8ff8a30f76b50d960993cbeccd0ef12035dce361e714fa8bba`, 36 rows, package_id equals the labels.csv digest `56689ea2...`). Result: 32 good, 4 bad (flux C10, flux xml-umbrella, sdxl global relight), 0 unsure, 0 blank. User notes: the sdxl_native rows looked identical to sdxl_composite (expected: same raw candidate, before vs after composite; the page did not label the role clearly, P3), and Qwen-Image 2.1 edits look very good.
- Gemini pre-mortem: tasks/R3_N3_INGESTION_PREMORTEM.md. PM rulings on its flaws: F1 non-label columns are `item_id` through `split` (compared exactly with labels.csv); `package_id` is checked separately against the manifest; `label` and `note` are the user fields. F2 the verified asset set is source, output, raw and edit_request_evidence, plus mask when not global; global rows must have empty mask fields. F3 any blank label fails ingestion closed. F4 scoring is per route; a route below the pre-registered sample floor is reported `insufficient_sample` and stays review-only; no route blocks another. F5 report schema `bounded-drift-scoring-report-v1`, written create-only under `.tmp/calibration/`.
- Next: Sol implements N3 ingestion and per-route scoring (high-risk: evidence binding), turns the pre-mortem attacks into tracked tests, runs ingestion and scoring once on the returned CSV (CPU only), and reports. No threshold adoption or profile change without the user.

## N3 implementation brief (2026-10-07)

- **Task name / responsible role / model:** R3-P N3 implementer, GPT-6.1 Sol, high effort (evidence binding).
- **Preloaded skills:** None; source and official Python documentation suffice.
- **Objective / expected output:** Strict returned-CSV ingestion and per-route pre-registered scoring; immutable JSON report, tracked attack/property tests, CPU real run.
- **Current status:** IMPLEMENTING.
- **What was already done:** Read worktree rules and canonical release 0.22, entrypoint documents, lessons, N3 catalogue, N057, pre-registration and existing measurement/CLI code. Canonical Python 3.12.10, pip 25.0.1 and worktree import origin verified.
- **Scope and affected files:** New bounded_drift_scoring library and unit tests, existing realdata CLI, this task only. Existing implementation-notes modification is user-owned and untouched.
- **Acceptance criteria:** All 33 catalogue attacks tracked; CSV tampering/permutation properties; 3-10 changed-line mutants; affected tests and four static tools; one real run; no profile adoption.
- **Constraints and security cautions:** CPU/read-only package and canonical venv; no secrets, installation, GPU/provider calls, commits or shared PM document edits. Scratch stays worktree-local and is removed.
- **What must not be repeated:** Earlier v2 quality labels, held-out split reassignment, run-3 threshold reuse, synthetic regeneration or real scoring retries.

### Configuration impact

New required ingest-labels CLI/library inputs: project_root, package_dir, returned_csv, expected_package_id, returned_sha256, synthetic_report; output report path and max_image_pixels/max_candidate_bytes resource bounds. Paths are root-contained, link/reparse-free and secret-free; reports are create-only in a project-contained .tmp/calibration directory (worktree-owned here). Artifact identities bind run-3 synthetic metrics and the registered geometry; geometry and profiles remain unchanged. No model/provider/device/concurrency/inference/timeout/lifecycle settings change: offline synchronous CPU tool only.

### Research required before code and plan

Task lines 915-935 define unsure exclusion, calibration-only split, per-route real-plus-synthetic derivation, 1.5 headroom, >=5 real goods and >=3 real OR scope-decisive synthetic bads, complete own-scope resubstitution, SDXL composite/FLUX native roles and deferred Qwen/global/native-SDXL. N057 lines 310-314 confirms these; catalogue SCORE-04 wording requiring real bads is superseded by the exact pre-registration. Python 3.12 csv documentation (https://docs.python.org/3.12/library/csv.html) specifies string fields, strict=True errors, CR/LF recognition and newline='' for quoted embedded newlines. Codec documentation (https://docs.python.org/3.12/library/codecs.html#encodings.utf_8_sig) specifies leading BOM removal. Use utf-8-sig + StringIO(newline=''), exact schemas/record widths and no token normalization.

Implementation sequence: validate pinned package/manifest/canonical/returned CSV identities and row scope before assets; preflight all five asset kinds before metrics; reuse derive_thresholds with pinned run-3 decisive metric replay and verified real candidates; require own-scope separation and report withheld thresholds on failure. Add attack/property/configuration/CLI tests, run bounded checks and targeted copied-source mutants, score once and append completion. Failure writes no report; route insufficiency/deferral never blocks another route. Free notes stay inert JSON strings.

## N3 handoff (2026-10-07)

**Result:** N3 implemented; READY for independent review, NOT READY for threshold adoption. `ingest_labels` and `score_labels` in `src/image_correction/bounded_drift_scoring.py` enforce externally pinned package/return digests, strict CSV/manifest/row/question/split binding and all asset digests before metrics. The `ingest-labels` CLI passes lexical paths to the guard; no link resolution precedes inspection. The verifier receives guarded bytes. Reports are create-only; profiles stay `pixel_exact`.

| Delivery group | Real good / bad / unsure | Resubstitution | Outcome |
|---|---:|---|---|
| SDXL composite | 9 / 0 / 0 | 9/9 goods pass; 4/50 synthetic bads missed | resubstitution_failed |
| FLUX native | 8 / 2 / 0 | 3/8 goods pass; 2/2 real bads refused; 9/32 synthetic bads missed | resubstitution_failed |
| Qwen native | 5 / 0 / 0 | not_run: matched-canvas decision/rerun pending | deferred |
| Global relight | 2 / 1 / 0 | not_run: fewer than five real goods | insufficient_sample / review-only |
| SDXL native | 9 / 0 / 0 | not_run: pre-registration requires a separate user request | not_requested |

The exact returned digest matches the supplied `5e1a54e3...fa8bba`. It has **33 good, 3 bad, 0 unsure, 0 blank**, correcting the earlier brief's 32/4 summary. All 36 items and 96 distinct assets validated. No route received qualified thresholds; failed proposals remain explicitly recorded only for audit. Report: `.tmp/calibration/r3p-n3-scoring-report-20261007.json`, SHA-256 `b36eb7f1e6d0fdb4da9b5a7b43b4ca8b44f3cc2f8a83b4ee6980f1c092e088dd`; mutant report: `.tmp/calibration/n3-mutants.json`, SHA-256 `816c027aa9cc180b52766e0fda965101f67fbfba5a9f0fc20eecf0aa9384a13c`.

| Checks | Result / evidence class |
|---|---|
| Affected scoring, realdata and calibration tests; `pytest -n 2 --basetemp=.tmp/n3-scratch/pytest-final3` | 177 passed, 1 skipped; CPU unit/contract, scalar doubles and real tiny-image verifier |
| Final CLI root-guard delta plus existing realdata tests | 48 passed; CPU unit/contract |
| Hypothesis CSV metadata tampering, row permutations, note roundtrip | Passed, default derandomized ci profile |
| Changed-line mutants M1 digest, M2 metadata, M3 question, M4 quote grammar, M5 floor, M6 resubstitution, M7 create-only, M8 reparse | 8/8 killed; eight focused controls passed; copied-source origin asserted; one worker |
| ruff check; ruff format --check; flake8; mypy; git diff --check | Passed; static (mypy only reports existing unused override sections) |
| Real ingestion/scoring | Once, exit 0; CPU measurement plus frozen synthetic metric replay |
| Cleanup | Removed own basetemps, copied source, mutant trees, Hypothesis/mypy caches, pytest cache and newly created ruff entries; reclaimed 136,985,338 bytes. Kept the two cited reports and pre-existing evidence/cache metadata; no owned processes remain. |

### Attack-to-test table

All names are in `tests/unit/test_bounded_drift_scoring.py`; each is `test_atk_<class>_<two-digit ID>_<suffix>` below (suffixes listed in ID order).

| Catalogue attacks | Tracked test suffixes, in numeric order |
|---|---|
| ATK-ID-01 through 10 | package_id_mismatch; non_label_metadata; question_scope; old_question; image_tampering; authorization_tampering; v2_csv; duplicate_rows; row_reordering; shared_raw_identity |
| ATK-CSV-01 through 08 | bom; crlf; unquoted_commas; embedded_newlines; spreadsheet_booleans; scientific_hash; formula_inert; label_taint |
| ATK-PLAT-01 through 05 | path_traversal; symlink (plus windows_junction); posix_paths; missing_file; global_null_mask |
| ATK-SCORE-01 through 06 | held_out_split; global_isolation; unsure_exclusion; sample_floor; one_sided; resubstitution_disagreement |
| ATK-FAIL-01 through 04 | partial_csv; blank_labels; extra_columns; empty_csv |

Additional siblings cover strict unquoted quotes, UTF-8/NUL, pinned synthetic/returned evidence, manifest registry fields, own-scope bad detection, non-finite/unavailable replay, lexical CLI roots, resource effectiveness and secret-path refusal. Windows symlink creation is skipped for lack of privilege; the real Windows junction and labelled reparse-gate tests pass.

### Research evidence

| Source / version | Raw or summary | Finding / evidence class |
|---|---|---|
| Task lines 915-935, especially 922-932; N057 lines 310-314 | Raw repository text | >=5 **real goods**, >=3 real OR synthetic decisive scope bads; same 1.5 headroom/midpoint rule; complete own-scope resubstitution; SDXL composite and FLUX native; Qwen/global/native-SDXL exceptions. Specification; catalogue's real-bads-only floor is superseded by the exact pre-registration. |
| Python 3.12 [csv documentation](https://docs.python.org/3.12/library/csv.html), reader/dialect and newline footnote; [utf-8-sig codec](https://docs.python.org/3.12/library/codecs.html#encodings.utf_8_sig) | Official documentation | CSV returns strings; newline='' preserves quoted CRLF/newlines; strict=True rejects malformed records but accepts unquoted interior quotes, so N3 adds a quote-state guard; utf-8-sig strips only the leading BOM. Documentation plus tracked Python 3.12.10 experiments. |
| Existing derive_thresholds / THRESHOLD_FIELDS, technical verifier request and verify_raw_candidate; run-3 artifact task line 609 | Raw source / digest-verified JSON | Reused contracts, geometry and safety clipping; synthetic scalar resubstitution is labelled replay, never live inference. Code inspection and CPU measurement. |

### Configuration audit

Schema/source: required argparse options in `scripts/bounded_drift_realdata.py` and keyword arguments/validation in `bounded_drift_scoring.py`. Example: exact run below; no profile changes or operational defaults added.

| Value / CLI option | Validation | Override or failure test | Literal class |
|---|---|---|---|
| project_root / --project-root | Existing directory, lexical containment; every component link/reparse/secret-free | cli_options_origin_and_dispatch; reparse_gate_before_read; PLAT-02 | configurable |
| package_dir / --package-dir | Root-contained regular manifest/CSV; exact pinned schema and identities | configuration_failures; manifest_binding_fields; ID-01,07 | configurable |
| returned_csv / --returned-csv | Root-contained regular file; pinned bytes, exact header/rows/metadata | configuration_failures; returned_digest_mismatch; ID-02,08,09 | configurable |
| expected_package_id / --expected-package-id | Lowercase 64-hex; manifest ID = canonical CSV digest | ID-01; external_digests_and_manifest_binding; manifest_binding_fields | configurable (supplied identity artifact-bound) |
| returned_sha256 / --returned-sha256 | Lowercase 64-hex; exact returned-byte digest | returned_digest_mismatch; CLI dispatch | configurable (supplied identity artifact-bound) |
| synthetic_report / --synthetic-report | Root-contained; frozen RUN3_SHA256 and schema | configuration_failures; pinned_synthetic_refused; real run | configurable (run-3 digest artifact-bound) |
| output / --output | Project-contained .tmp/calibration; outside package; exclusive creation | output_configuration_create_only; configuration_failures; M7 | configurable; create-only safety-bound |
| max_image_pixels / --max-image-pixels | Required strict positive int; verifier canvas/protocol bounds | output_configuration_create_only; resource_validation_with_scoring_double; real_resource_bounds_are_effective | configurable |
| max_candidate_bytes / --max-candidate-bytes | Required strict positive int; verifier byte/protocol bounds | Same resource/override tests; CLI dispatch | configurable |
| 36 items, group/role registry, question/header/label enums, floors 5/3, schema IDs, replay metric names | Fixed pre-registration and wire contracts | 33 attacks, scalar replay tests, properties, real run | protocol-bound |
| No links/reparse/secrets, regular files, digest checks, no output overwrite; native output = raw | Evidence/security invariants | ID/PLAT/configuration tests, M1/M7/M8 | safety-bound |
| Test textures, labels, doubles and resource overrides | Test fixtures only | Affected suite | test-only |

No model/provider/device/topology/workers/concurrency/inference/retry/deadline/cache/lifecycle configuration changes: synchronous offline CPU scoring only. Retained paths supplied by the CLI are configurable; run-3 identity is artifact-bound; parser delimiters, quote states, hashing format and stdlib file flags are protocol/security constants. No unclassified literal or hidden material default identified.

**Commands / environment:** canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (3.12.10, pip 25.0.1), read-only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, TMP/TEMP/HYPOTHESIS_STORAGE_DIRECTORY under `<worktree>/.tmp/n3-scratch`. No installation. Static commands target only the new module, CLI and scoring tests; mypy targets module and CLI with project-local cache. The final CLI delta used `pytest tests/unit/test_bounded_drift_scoring.py::test_cli_options_origin_and_dispatch tests/unit/test_bounded_drift_realdata.py -n 2 --basetemp=.tmp/n3-scratch/pytest-cli-delta`.

```text
python -m pytest tests/unit/test_bounded_drift_scoring.py tests/unit/test_bounded_drift_realdata.py tests/unit/test_bounded_drift_calibration.py -n 2 --basetemp=.tmp/n3-scratch/pytest-final3
python -m ruff check --no-cache src/image_correction/bounded_drift_scoring.py scripts/bounded_drift_realdata.py tests/unit/test_bounded_drift_scoring.py
python -m ruff format --check src/image_correction/bounded_drift_scoring.py scripts/bounded_drift_realdata.py tests/unit/test_bounded_drift_scoring.py
python -m flake8 src/image_correction/bounded_drift_scoring.py scripts/bounded_drift_realdata.py tests/unit/test_bounded_drift_scoring.py
python -m mypy --cache-dir .tmp/n3-scratch/mypy src/image_correction/bounded_drift_scoring.py scripts/bounded_drift_realdata.py
python scripts/bounded_drift_realdata.py ingest-labels --project-root D:/Project_github/Enhance_Diffusion_model_pipeline --package-dir .tmp/r3p-labels-v3 --returned-csv .tmp/r3p-labels-v3/returned/labels-filled-preservation-v3-20261007.csv --expected-package-id 56689ea2f4c045cab516249e70cfb723a9b1ed4c4f465b019220d26259210592 --returned-sha256 5e1a54e3ec6a0e8ff8a30f76b50d960993cbeccd0ef12035dce361e714fa8bba --synthetic-report .tmp/worktrees/r3-bounded-drift/.tmp/calibration/synthetic-3.json --output .tmp/worktrees/r3-bounded-drift/.tmp/calibration/r3p-n3-scoring-report-20261007.json --max-image-pixels 16777216 --max-candidate-bytes 67108864
```

**not_run:** GPU/cloud/provider calls, fresh test split, visual/quality/performance qualification, Linux/CI, threshold adoption/profile edits, independent reviews and commit/push (sandbox blocked; left uncommitted). Old synthetic generation/mutants were not replayed. Initial test-authoring failures (manifest-error regex and pixel-budget expectation) were corrected; final runs above pass. Self-review covered CSV/identity/scope siblings, configuration effectiveness, API use, filesystem/secrets, failure paths, report creation, lifecycle and Git scope.

- **Current status:** REVIEWING; implementer work complete, calibration adoption NOT READY. Branch `r3-bounded-drift-20261006`; changed CLI, new scoring module/tests, task file only; pre-existing `implementation-notes.md` modification untouched.
- **What was already done:** Implementation, all 33 tracked attack mappings, properties, eight mutants, affected/static checks, one real run, scratch cleanup and this report.
- **What the next agent must do:** Independent high-risk review of this diff/report; PM/user decide new data or method changes. Neither SDXL composite nor FLUX separates these sets under the registered rule.
- **What must not be repeated:** Real scoring or retuning on this same evidence, v2 label reuse, synthetic substitution for fresh test failures, calibration-to-test migration, profile adoption, secrets/package/evidence edits, shared PM-document updates or sandbox commit attempts.
