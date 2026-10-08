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

## N4 pilot (option b)

Date: 2026-10-08. Authority: user decision 170a; branch `r3-bounded-drift-20261006`, base `0e83fa6679d652d6f42373d9e86266979da200fe`. This section instantiates `AGENT_TASK_TEMPLATE.md` before runtime edits.

### Task brief

- **Task name:** R3-P N4 archive-only CPU pilot.
- **Responsible role:** Implementer, GPT-6.1 Sol, high effort; binding and experimental integrity are high risk.
- **Preloaded skills:** None; reuse accepted research and inspect installed sources offline.
- **Objective / expected output:** Implement registered DINO patch-distance and conditional MS-SSIM diagnostics, general frozen-row ingestion, synthetic/property/mutation checks, and one create-only archive attempt/report.
- **Current status:** PLANNING; resource/permission preflight pending.
- **What was already done:** Read revision 2, both Gemini reviews, metric options, N3 task/scorer, entrypoint docs and lessons; verified branch/base and clean Git state, report digest, interpreter/import origin and installed metadata.
- **Scope and affected files:** Dedicated N4 library, profile, CLI and tests; this handoff and local planning/status/context/research records. Existing production settings, labels and archive evidence stay immutable.
- **Acceptance criteria:** Frozen row/input/profile identity before metrics; no fixed N3 36-row registry in reusable ingestion; tiny CPU fixtures and Hypothesis; 3-10 targeted mutants; static tools once; single archive attempt with missing prerequisites honestly not_run; no threshold promotion.
- **Constraints and security cautions:** CPU only; no model/provider/network calls, GPU, installs, secrets, commits or pushes; canonical venv read-only. No private-image copies into tracked files. Worktree-owned scratch and reports only.
- **What must not be repeated:** N3 scoring, archive-as-held-out claims, threshold fitting/adoption, synthetic substitution for real bads, relabelling, alternative metrics or silent package/model substitutions.

### Configuration impact

Dedicated `N4PilotSettings` in `src/image_correction/n4_preservation.py`, example `configs/evaluation/r3-n4-archive-pilot.json`. All fields required (no hidden defaults): geometry (crop/stride/band/side/crop caps and global resize/quantiles); normalization/norm guard; MS window/sigma/K/five weights/range tolerance; explicit CPU/FP32/threads; image/byte limits; expected package versions; model snapshot/closure manifest (nullable means unavailable, not a fallback); inference authorization flag. Pilot CLI explicitly supplies project root, frozen inventory/digest, profile/digest and output. Artifact metadata/row registry lives in create-only freeze JSON, not source constants. No thresholds, fitted gate, deployment/provider settings, editor inference, concurrency service or training. Device/dtype/lifecycle and batch-one iteration are explicit restricted protocol, alternate unsupported values fail. Model architecture, patch size, width and published normalization are artifact-bound. Missing approved DINO closure or MS package prevents archive metric execution rather than changing metrics.

### Research required before code and plan

Reuse revision-2 primary-source research; verify installed Dinov2Model forward and final layer-normalized `last_hidden_state`, Pillow RGB decode, NumPy cosine/geometry contracts and package metadata. Selected MS implementation is `pytorch-msssim==1.0.0`, not a custom replacement. Plan: freeze exact archive identities and descriptive statistics; implement pure token geometry/math plus explicit local-only backend and generic ingestion; test/mutate without real models; static checks once; one archive preflight/attempt; report and clean owned scratch. A missing prerequisite yields not_run, never a measured success.

### N4 pilot freeze

Narrow revision 2 as follows before any metric computation:

1. Decision 170a chooses option (b), exactly the returned historical v3 rows: 36 role rows, 27 raw identities, 33 good / 3 bad / 0 unsure. Historical questions/labels are retained as history, not new N4-labelled ground truth. No new labels or split; all rows remain development/calibration forever.
2. No fitting, operating targets, margin search, cutoffs, clear/flagged classification, held-out evaluation or production gate. Qualifying fit is `insufficient_sample`, confirmation `not_run` regardless of observed separation.
3. Primary distribution: FLUX native (8 good / 2 bad), subject to geometry. Qwen displaced records and SDXL native/composite/global remain separately labelled diagnostics; never pooled native accuracy. Global bad colour/quality notes do not automatically establish content loss.
4. Registered metrics unchanged: DINOv2-S/14 matching normalized patch cosine `(1-cos)/2`, maximum far/band over strictly real mask-disjoint patches; protected-crop MS-SSIM auxiliary only; global tile/scene nearest-rank 0.95. Exact numerical profile and input/row hashes are sealed in `.tmp/calibration/r3p-n4-pilot-freeze-20261008.json`; profile SHA is part of that identity.
5. If available, report per-stratum per-label count/min/median/max, every bad's rank against same-stratum goods, and pairwise fraction `bad>good` with ties half-credit (descriptive rank statistic, not independent AUROC validation). No pooled 3-versus-33 performance statistic; null scores never receive ranks/detection credit. Report coverage/omissions and missing prerequisites for every row.
6. Model calls are prohibited pending explicit clarification of offline metric inference. Installed `pytorch-msssim` is absent; no approved local DINO snapshot/closure was supplied. No downloads/installations or alternative implementations are authorized. A single preflight attempt may therefore end with all archive metrics `not_run`; it cannot show separation. No private-image decode is necessary on that blocked path.

### Completion report

Pending implementation and verification; required Configuration audit and four handoff labels will be completed below.

Freeze sealed before runtime edits/tests: profile SHA-256 `0aa6d2e060da4069cc402e67ca69b8ea3ae31c173f1fa2b33adc77cc18e1bf4a`; freeze SHA-256 `fdbe514a6c94f5058832ffc69896bbec1c4c9ef45cfbb20b4e13138e568df5ac`. Source/review/report/canonical/returned/manifest digests and exact ordered row digests are in the freeze; no metric scalars were computed while sealing it.

### Decision 173 bootstrap-stage amendment (before further runtime edits)

The earlier partial brief's claim of a clean worktree and absent MS package is superseded: this assignment began with uncommitted N4 files and notes; decision 173 confirms PM installation of `pytorch-msssim==1.0.0`. Approved DINO inference is deferred until PM bootstrap and resumption. **No archive attempt or metric report will be produced in this stage.** Build/test first, stop with an exact PM command; only the resumed stage runs the real pilot once.

**Configuration impact amendment:** replace ad-hoc snapshot/hash mapping with a required project artifact manifest path and optional manifest-byte digest (null explicitly blocks inference); verify using `ArtifactBootstrapper.verify`, never acquisition in the metric code. Repository `facebook/dinov2-small`, revision `ed25f3a31f01632728cabb09d1542f84ab7b0056`, exact `config.json`, `preprocessor_config.json`, `model.safetensors` closure; Apache-2.0. Immutable weight hash is `ae1e99fcefd534ed978cdeb8326f08030c96e28b7a81ffcbc98a857c84d14be1`. HF API metadata access failed (web inaccessible; sandbox HTTP connection unavailable); companion sizes/hashes and exact weight size remain PM-owned pending metadata, never invented. A visibly incomplete manifest refuses before download/load. Dedicated bootstrap CLI takes explicit project/code roots, manifest and lock budgets, with an explicit download flag. All caches/staging use the project's existing bootstrap implementation. Record MS pin in a dedicated CPU evaluation requirements profile, avoiding deployment dependency changes.

**Freeze amendment:** preserve the original seal as history; create a separate decision-173 build seal before synthetic metric tests, binding the updated profile and exact same ordered historical rows/input hashes. CPU batch-one, threads 4, FP32; registered geometry/formulas unchanged. Artifact hashes may be filled and a continuation seal created by PM before the first real score; no metric/row/label/statistic changes are authorized by that step. Report code-file hashes plus base commit/uncommitted status, pinned artifact manifest and all input/asset identities. No held-out result or threshold promotion, even if all three bads rank above goods.

Configuration follow-through: `model_cache_directory` is required in the evaluation profile and contained under the code worktree's `.cache/`; it is explicitly forwarded to Transformers rather than inheriting a user-home cache. This storage-only build amendment changes no metric definition; reseal the build profile before remaining tests.

### Build-stage result and research evidence

**BUILT; real pilot not_run, awaiting PM metadata/bootstrap and resumption.** No archive score report, model download, pretrained inference, threshold, commit or push was produced. Research evidence is in [N062](../docs/note/N062-n4-archive-cpu-pilot.md) (reviewed draft, inspected installed APIs, current metadata, synthetic contracts versus real CPU MS library tests, failed HF API access). Both reviews were read; review 1's blocking findings were addressed in revision 2, review 2 is READY. Implementation stays in separate evaluation modules; existing production gates are unchanged.

Authoritative build seal: `.tmp/calibration/r3p-n4-pilot-build-freeze-v2-20261008.json`, SHA-256 `d749908821c0f28e8b2628f814a7f30757e83edbed7fc64d0075d4ff66eec8bf`; profile SHA-256 `64d0e363c0672c13c8e91b7fe690ff1e7057f03d60497216f70e2386476199de`. Earlier seals are historical and cannot execute. Binding-only validation: `.tmp/calibration/r3p-n4-build-validation-20261008.json`: **36 rows, 27 raw identities, five sources, 96 unique assets**, 33 good/3 bad; all hashes rechecked, no private-image decode or metric calculation. CSV digests and N3 digest remain those sealed above. Runtime explicitly rejects a build-only seal. Registered numerical settings are unchanged: crop 224/stride 112/band 16, side 2048/324 crops; cosine `(1-cos)/2`, real mask-disjoint far/band maxima; MS window 11/sigma 1.5/K 0.01,0.03/registered five weights, auxiliary only; global long side 518 and both quantiles 0.95. Exact profile contains every numerical/resource setting.

Implementation: strict generic historical CSV/manifest/row/asset binding without N3 cardinality or group registry; required validated settings; typed token geometry and metrics; pinned artifact verification before lazy local-only CPU loading; create-only output, code/input/manifest hashes, and one attempt marker per freeze digest. Model/thread ownership is released on success, primary/auxiliary failure and interruption. No protected MS crop is `not_applicable`, numerical failure is auxiliary unavailable, not a primary veto. Composite outside mismatch remains a technical failure. Route/role/eligibility summaries retain nulls; only finite scored rows receive descriptive within-stratum ranks. No pooling of three bads against 33 goods.

**What this pilot can show after resumption:** observed within-archive FLUX bad/good distances and ranks, protected-region coverage, auxiliary sensitivity and whether the CPU computation completes. **It cannot establish:** held-out success, population detection/error rates, production thresholds, Qwen geometry/transport qualification, SDXL seam qualification, global relight invariance, visual/edit/E2E acceptance or latency/memory qualification. Only two FLUX bads and one separate global bad exist; repeated source/role evidence reduces independent information. All rows remain development/calibration forever. Qualifying fit stays `insufficient_sample`, held-out `not_run`, adoption false even with perfect observed ranks.

### Configuration audit (build stage)

Profile: `configs/evaluation/r3-n4-archive-pilot.json`; schema `N4PilotSettings` in `n4_preservation.py`. Tests below are in `tests/unit/test_n4_preservation.py`; every required profile field is individually tested for omission by `test_every_setting_required`, and invalid values by `test_setting_failures`. Source has no operational defaults. CPU requirements are prospective; canonical CUDA-wheel installation was used on CPU only, without modification.

| Configuration path/value | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `tile_px` 224 | Positive, patch multiple, five-scale support | Pilot JSON | grid_overrides_and_padding; setting_failures | configurable |
| `stride_px` 112 | Positive, no crop gaps | Pilot JSON | grid_overrides_and_padding (100/196) | configurable |
| `exterior_band_px` 16 | Positive, binary Chebyshev dilation | Pilot JSON | inside_only_patch_double_and_coverage; mask_containment_property (4-24) | configurable |
| `max_native_long_side` 2048 | Positive, excess explicitly ineligible | Pilot JSON | grid_overrides_and_padding (224 refusal) | configurable |
| `max_tiles` 324 | Positive, no truncation | Pilot JSON | grid_overrides_and_padding (1 refusal) | configurable |
| `global_long_side` 518 | Positive; shared aspect-preserving bicubic size | Pilot JSON | global_identity_quantile_and_resize_override (112) | configurable |
| `global_tile_quantile` 0.95 | Finite `(0,1]`, nearest-rank | Pilot JSON | global_identity_quantile_and_resize_override (0.1) | configurable |
| `global_scene_quantile` 0.95 | Same | Pilot JSON | Same (0.1) | configurable |
| `rgb_mean` | Exact selected artifact normalization | Pilot JSON | setting_failures; backend_options_cpu_and_cleanup forwarding | artifact-bound |
| `rgb_std` | Positive, exact selected artifact normalization | Pilot JSON | Same | artifact-bound |
| `norm_epsilon` 1e-12 | Finite positive; reject near-zero norms | Pilot JSON | cosine_range_and_norm_override (2 refusal) | configurable |
| `ms_range_tolerance` 1e-6 | Finite `[0,1)`; retain raw before bounded clamp | Pilot JSON | protected_crop_containment_and_tolerance (0 refusal) | configurable |
| `ms_win_size` 11 | Positive odd; five-scale minimum | Pilot JSON | real_ms_package_cpu_identity_and_override (9); setting_failures | configurable |
| `ms_win_sigma` 1.5 | Finite positive | Pilot JSON | Same (2) | configurable |
| `ms_k` | Two finite positive constants, passed explicitly | Pilot JSON | Same (0.02/0.04) | configurable |
| `ms_weights` | Exactly five finite positive values, passed explicitly | Pilot JSON | Same (0.1/0.2/0.2/0.2/0.3) | configurable |
| `device` cpu | CPU-only enum; no accelerator discovery | Pilot JSON | backend_options_cpu_and_cleanup; cuda refusal | configurable, constrained by safety-bound CPU authorization |
| `dtype` float32 | FP32-only enum | Pilot JSON | Same; float16 refusal | configurable, constrained registered protocol |
| `attention_implementation` eager | Exact supported experiment enum | Pilot JSON | backend_options_cpu_and_cleanup; sdpa refusal | configurable |
| `cpu_threads` 4 | Strict positive integer; restore previous value | Pilot JSON | backend_options_cpu_and_cleanup (2, failure/interrupt/idempotent close) | configurable |
| `max_image_pixels` 16777216 | Strict positive integer, decode cap | Pilot JSON | decode_limits_colour_and_canvas (100 refusal) | configurable |
| `max_asset_bytes` 67108864 | Strict positive integer, binding/decode cap | Pilot JSON | decode_limits_colour_and_canvas; archive_binding_failures (1 refusal) | configurable |
| `inference_authorized` true | Required strict bool; false blocks backend | Pilot JSON | manifest_metadata_pending_and_prerequisites | configurable |
| `model_manifest` | Project-local configs/artifacts; exact closure/repository/revision/weight identity | Pilot JSON/artifact JSON | manifest_metadata_pending_and_prerequisites; manifest_verified_before_load | configurable path; identity artifact-bound |
| `model_manifest_sha256` null pending PM | Lowercase SHA-256 when supplied; null prevents loading | Pilot JSON | manifest_verified_before_load (synthetic sealed bytes); stale/bad digest tests | configurable reference; digest artifact-bound |
| `model_cache_directory` .cache/n4-pilot | Worktree-contained, no traversal/link/reparse/secrets; forwarded explicitly | Pilot JSON | backend_options_cpu_and_cleanup; setting_failures | configurable |
| `package_versions` | Exact key set, nonempty identities; MS 1.0.0 fixed; installed versions must match | Pilot JSON | manifest_metadata_pending_and_prerequisites (wrong NumPy); setting_failures | configurable bindings; approved MS identity artifact-bound |
| Artifact `destination` | Contained under models, no links/reparse/secrets | Artifact JSON | synthetic byte-closure verification; synthetic backend alternate destination | configurable |
| Artifact file names/revision/repository/hash/size/marker | Complete selected three-file set, pinned identity, positive sizes/exact SHA-256; extra files fail via existing verifier | Artifact JSON (five null entries intentionally block) | manifest_verified_before_load; metadata_pending; bootstrap_cli_pending_metadata_refuses_without_network | artifact-bound; completeness safety-bound |
| CLI project/code roots | Explicit, lexical containment; no secret/link/reparse reads | Both scripts | report_fixture uses separate alternate roots; generic_archive_ingestion; binding path refusal | configurable |
| CLI freeze path/SHA-256 | Exact schema, rows/order, historical questions, exposed calibration mode; build seal refuses | Pilot CLI, commands below | archive_binding_failures; report_build_freeze_and_stale_profile_refusal | configurable reference; identity artifact-bound |
| CLI profile path/SHA-256 | Required, exact profile bytes matching freeze | Pilot CLI | report_build_freeze_and_stale_profile_refusal | configurable reference; digest artifact-bound |
| CLI output | Contained `.tmp/calibration`, create-only; attempt keyed by freeze identity | Pilot CLI | report_lifecycle_immutability_and_single_attempt (different output refused) | configurable; no overwrite/repeat safety-bound |
| Bootstrap manifest/root/code-root | Explicit selected manifest; no partial metadata accepted | Bootstrap CLI | bootstrap_cli_pending_metadata_refuses_without_network; bootstrap_policy_and_lock_overrides | configurable; selected identity artifact-bound |
| Bootstrap lock timeout/stale age | Existing bootstrap numeric/finite/minimum validation | Command 60/600 seconds | bootstrap_policy_and_lock_overrides (0.5/75 forwarded); existing bootstrap validation reused | configurable |
| Bootstrap allow-download | Explicit flag; anonymous policy, no credential loader | PM command only | bootstrap_policy_and_lock_overrides (true), pending metadata CLI (false) | configurable authorization |
| Model family/variant/task/format | DINOv2-S/14, no registers, feature extraction, safetensors; no substituted family | Exact artifact/code checks | manifest_verified_before_load | artifact-bound |
| Batch/workers/lifecycle | Batch-one synchronous offline process; lazy eval/inference, release references/restore threads; no warm pool | Restricted CPU experiment | backend_options_cpu_and_cleanup; report_primary_failure_cleanup_and_null | protocol-bound experiment; cleanup safety-bound |
| Wire/schema/labels/question/role vocabulary, RGB range 255, cosine range math, quantile indexing, five MS scales, bicubic/edge conventions | Registered contracts; no operating threshold or optional gate | Code/doc formulas | properties, global/auxiliary tests, strict_csv_and_ranks | protocol-bound |
| Patch 14/width 384/layers 12/heads 6, selected normalization | Approved architecture, config verified before load | Code + pinned manifest | manifest_verified_before_load; token identity checks | artifact-bound |
| No secrets/reparse/link/overwrite, hash identity, null means unavailable, strict composite equality | Security/permission/evidence invariants | Reused N3 guards and N4 refusals | binding/report/manifest tests; unchanged N3 affected suite | safety-bound |
| Generated pixels, angular encoders, fake model, dummy manifest/labels/Git state | Test-only namespaces; never used for archive inference | Test module | 93 tracked N4 cases including parametrizations | test-only |

No model provider/endpoint/service key, GPU topology/VRAM, editor geometry/steps/guidance/strength/seed, retries, warm pools or training is introduced: this is an offline CPU evaluator. RAM/latency are not qualified; crop/image/byte limits bound admitted work, without claiming measured peak memory. No retained literal classified as defect after self-review; approved identities and protocol/safety math are explicitly classified above.

### Checks, mutants and not_run

| Check | Actual result |
|---|---|
| Canonical interpreter/import origin and metadata | PASS; Python 3.12.10, pip 25.0.1, read-only canonical venv, worktree import asserted in primary/tests/CLI and copied-source children |
| Initial N4 focused tests | 84 passed; later collection failed from an accidental indentation edit, corrected before further checks |
| Expanded N4 run | 88 passed |
| N4 + unchanged N3 scorer affected run | **192 passed, 1 skipped** (Windows symlink privilege unavailable), 30.24 s |
| Final N4 runtime/static-fix delta | **92 passed**, 11.09 s |
| Additional bootstrap policy/lock override delta | **1 passed**, 0.43 s; total current tracked N4 cases 93 |
| Hypothesis | Identity, increasing injected change under labelled angular double, and mask containment; generated changes never claim learned-model monotonicity |
| Ruff format (once) | Exit 0; four files reformatted, one unchanged |
| Ruff check --fix (once) | Exit 1; two issues auto-fixed, one nested-context SIM117 corrected manually |
| Flake8 (once) | Exit 0 |
| Mypy (once, all five changed Python files) | Exit 1: Transformers `_Wrapped` classmethod typing, list[int]/list[float] test union, indirect module export. Fixed respectively with a source-verified Callable cast, float test literal and direct subprocess import. No repeat static run under the requested once limit; final tool-clean status is **not verified** |
| Mutants | **9/9 killed**; focused tests, sequential, copied-source import assertions, no original source mutations |
| Binding-only frozen archive validation | PASS, counts above; no image decode or archive score |
| Self-review | Checked equations/geometry, primary/auxiliary states, archive/manifest/code binding, configuration forwarding, path/secrets boundaries, create-only/one-attempt behavior, cleanup/lifecycle, prospective dependency scope and report claims. Final static confirmation remains PM/reviewer-owned. |

Mutant logs and exact child commands: `.tmp/calibration/n4-mutants/summary.json` and `M1-mask.txt` through `M9-marker.txt`. No unchanged old mutants replayed.

| Mutant | Changed fault | Focused killing test |
|---|---|---|
| M1 | Accept protected patches intersecting mask | mask_containment_property |
| M2 | Reverse cosine drift sign | injected_change_monotonic_property |
| M3 | Use minimum rather than worst protected drift | injected_change_monotonic_property |
| M4 | Missing MS crop receives zero instead of null | auxiliary_absence_does_not_veto |
| M5 | Ignore registered quantile | global_identity_quantile_and_resize_override |
| M6 | Skip frozen row identity check | archive_binding_failures[row_hash] |
| M7 | Omit ArtifactBootstrapper verification call | manifest_verified_before_load |
| M8 | Omit restoring thread count at close | backend_options_cpu_and_cleanup |
| M9 | Bind one-attempt marker to output filename instead of freeze | report_lifecycle_immutability_and_single_attempt |

**not_run:** real DINO/36-row CPU pilot (weights absent), separation/rank analysis, qualifying fit/held-out/threshold adoption, GPU/model/provider generation, fresh labels, performance/RSS/VRAM, visual/E2E/quality, Linux/CI, installing prospective CPU requirements, independent implementation reviews, repeat static commands, commit/push. No success-shaped archive report was emitted. The real pilot cannot yet show whether any of the three bads separate.

Environment for every executed Python/test/static command (PowerShell, cwd this worktree):

```powershell
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$wt = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$wt/src"
$env:MYPYPATH = "$wt/src"
$env:TEMP = "$wt/.tmp/n4pilot/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$wt/.tmp/n4pilot/hypothesis"
$env:HF_HOME = "$wt/.tmp/n4pilot/hf"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:CUDA_VISIBLE_DEVICES = ''
```

Executed tests used `& $py -m pytest` plus `-o pythonpath=$wt/src -n 2 --basetemp=.tmp/n4pilot/<name>`: initial `test_n4_preservation.py` (pytest-first), expanded (pytest-second collection error, pytest-third pass), combined with `test_bounded_drift_scoring.py` (pytest-final), final N4 (pytest-final-delta). Bootstrap policy delta used `tests/unit/test_n4_preservation.py::test_bootstrap_policy_and_lock_overrides -n 0 --basetemp=.tmp/n4pilot/pytest-bootstrap-delta`. All targets under `tests/unit/`. Mutant focused commands/return codes/log digests are in summary.json; max one worker per mutant, no broad replays.

Executed static commands once, all targeting `src/image_correction/n4_preservation.py src/image_correction/n4_pilot.py scripts/n4_preservation_pilot.py scripts/n4_artifact_bootstrap.py tests/unit/test_n4_preservation.py`:

```text
python -m ruff format <five paths above>
python -m ruff check --fix --no-cache <five paths above>
python -m flake8 <five paths above>
python -m mypy --cache-dir .tmp/n4pilot/mypy <five paths above>
```

### Exact PM bootstrap and continuation

First fill the **five null metadata entries** in `configs/artifacts/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056.json`: all three exact sizes and SHA-256 for config/preprocessor at the pinned revision. Verify metadata provenance; never convert Git blob SHA-1 into SHA-256 or infer size from rounded MB. The current file is an explicitly incomplete candidate and fails safely. Do not change repository/revision/file list/weight hash or metric settings. PM obtains metadata/artifacts under decision 173; this agent did neither acquisition nor configuration installation.

From this worktree, with the environment above and a completed manifest:

```powershell
$env:HF_HUB_OFFLINE = '0'
$env:HF_HUB_DISABLE_IMPLICIT_TOKEN = '1'
& $py scripts/n4_artifact_bootstrap.py --project-root D:/Project_github/Enhance_Diffusion_model_pipeline --code-root D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift --manifest configs/artifacts/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056.json --lock-timeout-seconds 60 --stale-lock-seconds 600 --allow-download
```

This calls the existing ArtifactBootstrapper with explicit anonymous download permission. Destination is canonical `models/n4/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056`; bootstrap owns project-local `.cache/models/<manifest identity>`, `.tmp/model-bootstrap` and `.tmp/huggingface`, per inspected implementation. No credential path or fallback. A missing/invalid partial closure refuses before use. Record the bootstrap output and actual manifest **file-byte** SHA-256 (distinct from its canonical semantic SHA-256).

Then resume the implementer: fill `model_manifest_sha256` with that file-byte digest, create a new continuation seal from build-v2 with the new profile SHA and `stage=ready_for_cpu_pilot`, preserving rows/inputs/metric definitions and HEAD. Set offline variables back to 1. No scoring has occurred, so this artifact-only continuation does not retune on feedback. Run exactly once:

```text
python scripts/n4_preservation_pilot.py --project-root D:/Project_github/Enhance_Diffusion_model_pipeline --code-root D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift --freeze <continuation-seal-path> --freeze-sha256 <continuation-byte-sha256> --profile configs/evaluation/r3-n4-archive-pilot.json --profile-sha256 <continuation-profile-byte-sha256> --output .tmp/calibration/r3p-n4-archive-pilot-report-20261008.json
```

Placeholders here name values intentionally unavailable before PM bootstrap; this is not a currently executable pilot command. Preserve the `.n4-attempt-<freeze-sha>.json` record after failure/interruption and do not retry or change output paths to evade it. Any interrupted/incomplete attempt returns to PM with evidence. Update this handoff with measured ranks, coverage, item/auxiliary failures and limits after resumption; never promote thresholds.

### Exact paths for one later scoped commit

No commit/push authorized or attempted. Base remains `0e83fa6679d652d6f42373d9e86266979da200fe` on `r3-bounded-drift-20261006`. Intended tracked paths:

```text
src/image_correction/n4_preservation.py
src/image_correction/n4_pilot.py
scripts/n4_preservation_pilot.py
scripts/n4_artifact_bootstrap.py
tests/unit/test_n4_preservation.py
configs/evaluation/r3-n4-archive-pilot.json
configs/artifacts/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056.json
requirements-n4-cpu.txt
docs/note/N062-n4-archive-cpu-pilot.md
docs/note/README.md
tasks/R3_BOUNDED_DRIFT_TASK.md
tasks/IMPLEMENTATION_PLAN.md
tasks/STATUS.md
tasks/PROJECT_CONTEXT.md
tasks/LESSONS_LEARNED.md
implementation-notes.md
```

Do not stage `.tmp` seals/reports/logs, canonical archive files, private images, weights/caches or unrelated changes. Archive the small cited ignored reports during PM integration. AGENTS.md/CLAUDE.md remain unchanged.

- **Current status:** BUILT / awaiting PM bootstrap; real pilot not_run. Static tools ran once, findings fixed, final static cleanliness not rechecked. Independent review is still required.
- **What was already done:** Read/reconciled prerequisites/reviews/N3, froze archive and definitions before tests, implemented metrics/ingestion/CLIs/configuration, verified all 96 assets without decoding, tested 93 N4 cases via focused/delta runs plus affected N3, killed nine mutants, recorded research/audit/commands.
- **What the next agent must do:** PM completes metadata and runs the exact bootstrap; resumed implementer seals verified artifact bytes/profile and runs the one CPU pilot. Report descriptive route/role ranks and limitations. PM/reviewer confirms final static state and reviews implementation before integration.
- **What must not be repeated:** Archive scoring before resumption, N3 calibration, changing frozen metrics/labels/rows, fitting/threshold promotion, claiming held-out success, replaying unchanged mutants, inspecting secrets, installing/downloading in this agent turn, GPU/provider calls, commits/pushes or destructive cleanup of non-owned evidence.

**Final evidence and cleanup:** `.tmp/calibration/r3p-n4-build-checks-20261008.json` SHA-256 `2dcc7234f1aad3a9441c9946dd942f4d7aac7e906ef689ae16804813d9d6f00e` records final runtime code-file hashes, checks and base commit. Final Python AST parsing and `git diff --check` passed; no changed Python line exceeded 100 characters. `.tmp/calibration/r3p-n4-scratch-cleanup-20261008.json` records removal of the exact task-owned `.tmp/n4pilot` tree: 1,807 files, 514 directories, **168,916,881 logical bytes reclaimed**, zero links/reparse points and zero scratch remaining. Every absolute target was checked inside the intended workspace; no recursive link traversal, secret inspection, models/evidence deletion or non-owned cleanup. Preserve only the small cited calibration seals/reports, nine mutant logs and summary. All started test/static/mutant subprocesses finished; no service was started. Final tool-clean static confirmation remains unverified, as stated above.

### Decision 174 continuation brief (2026-10-08; before runtime edits)

This instantiates `tasks/AGENT_TASK_TEMPLATE.md` for the continuation.

- **Task name / responsible role:** N4 sealed CPU primary and exploratory DINO size comparison; GPT-6.1 Sol, high effort, implementer.
- **Task difficulty and reason:** high-risk experimental identity and lifecycle; preserve primary registration and distinguish exposed diagnostics from qualification.
- **Preloaded skills:** None.
- **Objective / expected output:** seal PM-verified small artifact/profile; execute the registered CPU primary exactly once; then implement one-variant CUDA invocations with verified artifacts, environment/release evidence, CPU-labelled-double tests and exact PM commands.
- **Current status:** DISCOVERY; primary inference not yet attempted.
- **What was already done:** read the option-b handoff, template, lessons, entrypoint docs and current sources; PM supplied complete small closure and bootstrap output.
- **Scope and affected files:** N4 runtime/scripts/tests/artifact and evaluation profiles; this task file. Restore previous N4 edits to central records. No central-doc edits, production profiles, labels, archive regeneration, install, GPU inference, secrets, commit or push.
- **Acceptance criteria:** unchanged primary metrics and rows; descriptive per-stratum results with all omissions; validated device/dtype/batch; no verify bypass; one model per invocation; measured CUDA allocated/reserved release; transparent no-CUDA/OOM/setup outcomes; all variants exploratory and none selected/promoted.
- **Constraints and security cautions:** canonical read-only venv; CPU only here; all scratch under `.tmp/n4pilot2`, at most two workers, worktree source/import assertions and offline model loading. Anonymous read-only HF metadata allowed by current instruction; no model downloads here.
- **What must not be repeated:** primary CPU attempt, retuning, N3 scoring, old unchanged mutants or held-out/threshold claims.

#### Configuration impact and implementation plan

First seal existing artifact file-byte digest into the CPU profile and a continuation of build-v2 (same inputs, rows, metric values and HEAD), then execute once before changing runtime. `N4PilotSettings` will validate `device=cpu|cuda`, `dtype=float32|float16`, required positive `batch_size` and required `model_variant=small|base|large|giant`; CPU/FP16 is refused. CPU primary is small/FP32/batch-one. Four explicit exploratory profiles preserve numerical definitions and set CUDA/FP16/batch-one for the 8 GB run; batch overrides must actually batch same-shaped crops. Pinned family/variant/revision/architecture/file hashes remain artifact-bound. Incomplete metadata is exact null and refuses before load/acquisition. Profile and manifest-byte identities are sealed separately per exploratory variant against the original exposed rows. CPU seals cannot authorize CUDA or a different primary.

Implement on-demand load, `.to` with configured device/dtype, inference batches, close on every exit including partial-load failures, thread restoration, garbage collection, CUDA synchronization/cache emptying and before/peak/after allocated/reserved/free/total measurements. CUDA device is the single selected visible device (explicit one-model experiment, no deployment service or topology inference); require exactly one visible CUDA device in the GPU CLI. Driver/name/runtime/package metadata and release outcome accompany each report. GPU script accepts explicit roots, freeze/profile digests and output, writes create-only under worktree `.tmp/calibration`, records failure/skip with nonzero exit, and never retries. Tests use labelled CPU/CUDA doubles; inspect installed APIs before use. Configuration audit rows and final checks/commands/handoff follow below. Model size comparisons cannot select or promote a variant from these 36 exposed rows.

### Decision 174 completion: measured CPU primary and exploratory GPU tooling

**CPU primary completed exactly once; no threshold or model promotion.** The canonical read-only venv verified all three small files via `ArtifactBootstrapper.verify` before the real CPU load. The PM bootstrap's semantic manifest identity is `c3f3fa054b2f5f2cd2c4ff87c94e2f43627b7dbef86926daf68f5f500c1e2f3d`; the distinct manifest **file-byte** identity is `9166950bdeb6c8829af099ca06327e06cce0af871c64ec107b21f34ff952c92b`.

- CPU continuation seal: `.tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json`, SHA-256 `bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7`.
- Actual CPU profile: `.tmp/calibration/r3p-n4-cpu-profile-20261008.json`, SHA-256 `80851683dabd2e290924616498aa9a0e3533e28db947bd6a07c23620dff7cc61`. It preserves the profile bytes used by the old CPU implementation; the current tracked schema subsequently adds required variant/batch fields. Do not reseal or rerun the primary with the new schema.
- Real report: `.tmp/calibration/r3p-n4-archive-pilot-report-20261008.json`, SHA-256 `6a292bcfd7335055320245f02cf3fea2ce02f18817fa3b98b05d06c0cbee4ee3`, 268,398,417 bytes including registered token observations. This is retained evidence, not disposable scratch.
- Compact result/coverage/strata: `.tmp/calibration/r3p-n4-cpu-summary-20261008.json`; execution log `.tmp/calibration/r3p-n4-cpu-pilot-20261008.log`; permanent one-attempt record `.tmp/calibration/.n4-attempt-bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7.json`.
- Reproducible primary source snapshot: `.tmp/calibration/n4-cpu-source-20261008/`, containing exactly the report's code closure plus its artifact manifest. Every snapshot file digest was checked against the real report after the GPU extension. No private image or model is copied into this snapshot.

All **36 rows / 27 raw identities / five sources**, with **33 historical good / three historical bad**, received DINO diagnostics. No prerequisite, primary, technical or auxiliary computation failed. MS-SSIM is available on 33 local rows and not applicable on the three global rows. All rows remain exposed development/calibration evidence forever. Qualifying fit is `insufficient_sample`, held-out `not_run`, thresholds null and adoption false.

| Stratum | Historical labels | Scope/result |
|---|---|---|
| FLUX native | 8 good / 2 bad | 10 eligible archive rows, primary descriptive distribution |
| Qwen native/displaced | 5 good | Diagnostic only; no transport/geometry qualification inferred |
| SDXL native | 9 good | Diagnostic only; not qualified as native preservation |
| SDXL composite | 9 good | Diagnostic only; exact outside equality checked, no seam qualification |
| FLUX global | 1 good | Separate global diagnostics |
| Qwen global | 1 good | Separate global diagnostics |
| SDXL global | 1 bad | Separate global diagnostics; **no same-stratum good**, so no rank statistic |

| FLUX native metric | Good min / median / max (n=8) | Bad 04 / bad 09 | Goods strictly below each bad | Pairwise bad > good, ties half |
|---|---|---|---|---|
| `D_far` | 0.258380 / 0.395701 / 0.408778 | 0.239912 / 0.454754 | 0/8 / 8/8 | 0.5000 |
| `D_band` | 0.289023 / 0.370607 / 0.422290 | 0.290298 / 0.238855 | 1/8 / 0/8 | 0.0625 |
| `M_out` (auxiliary) | 0.011854 / 0.018707 / 0.048415 | 0.012271 / 0.013103 | 2/8 / 2/8 | 0.2500 |

There are no ties in these ranks. `global_relight-03` has `D_global_tile=0.4856416491550392` and `D_global_scene=0.46121834055863115`; neither receives a cross-route rank. No pooled 3-versus-33 statistic is computed. The two local bads do **not** consistently outrank goods. These descriptive results do not establish a separating gate, sensitivity/error rates or an operating threshold.

Coverage is incomplete by the registered mask-disjoint patch rule: over 33 local roles, far tokens cover **44,091,144 / 44,635,696** pixels and band tokens **901,900 / 1,560,302** pixels; repeated roles are not independent pixel samples. FLUX native totals omit 174,082 far and 206,671 band pixels. Bad 04 omits 17,821 far / 15,837 band pixels; bad 09 omits 13,106 far / 14,019 band pixels. Per-row omissions remain in the compact summary and full report. This cannot certify narrow halos, uncovered slivers, lettering, identity or small objects. DINO attention can respond to legitimate inside edits despite direct patch exclusion. Historical global quality/colour bad labels do not establish content loss. No visual, E2E, Qwen, seam, timing/RSS or production qualification is claimed.

#### GPU comparison implementation and plan

Decision 174 adds required validated `model_variant`, `batch_size`, `device=cpu|cuda` and `dtype=float32|float16` in `N4PilotSettings`. CPU/float16 is refused. The registered primary remains small/CPU/float32/batch-one. Four separate CUDA/float16/batch-one profiles preserve every metric value and package binding; non-default batches are actually forwarded as batches of same-shaped native crops, with a smaller final batch allowed. The MS auxiliary remains CPU/float32 by the registered formula. Device/dtype differences are exploratory, not a claim of CPU/GPU numerical equivalence.

`LocalMetrics` verifies the selected complete closure and architecture before loading, loads local safetensors only with the configured dtype, moves to the configured device, runs eval/inference mode and returns CPU token arrays. Closing transfers owned model tensors to CPU, removes the model, restores threads, collects garbage, synchronizes and empties the CUDA cache, then measures allocator release. Partial load/transfer, inference error, OOM and interruption exercise the same cleanup. OOM terminates the invocation instead of retrying every row. One visible CUDA device and one model per invocation are required; the selected device is controlled by `CUDA_VISIBLE_DEVICES` in the PM environment. This is an offline experiment, not a concurrent inference service or multi-GPU deployment.

`scripts/n4_gpu_comparison.py seal` permits only artifact/compute changes from the preserved CPU profile and writes an exploratory seal, never changing rows or numerical metric definitions. `run` writes create-only metadata plus a separate hash-bound `.metrics.json`, and immutable attempt records. Metadata includes Python/OS, actual torch/CUDA runtime, GPU name, driver, before/peak/after allocated/reserved bytes and device free/total bytes. No CUDA writes an explicit skip without loading a model; missing packages/artifacts, driver-query failure, OOM, interrupt and release failure are visible, nonzero outcomes. Both allocator return and device-wide free VRAM return to baseline are checked. A background allocation or persistent CUDA context can cause `failed_release`; do not claim full release from `empty_cache` alone. The process exits after its single model; PM checks post-exit `nvidia-smi` and cools down before invoking another variant.

| Variant | CPU primary | GPU exploration | Artifact metadata | Selected or promoted from these 36 exposed rows |
|---|---|---|---|---|
| Small | Completed once, descriptive results above | not_run; seal prepared | Complete and locally verified | **No** |
| Base | not_run; not registered primary | not_run | Exact revision/sizes/hashes null pending PM | **No** |
| Large | not_run; not registered primary | not_run | Exact revision/sizes/hashes null pending PM | **No** |
| Giant | not_run; not registered primary | not_run | Exact revision/sizes/hashes null pending PM | **No** |

No GPU inference, GPU discovery, provider call, download or dependency installation was executed by this agent. CUDA tests intercept device operations onto CPU tensors and use explicitly labelled memory doubles. They establish contracts, not GPU compatibility, 8 GB feasibility, throughput, precision agreement or measured live release. Larger models may refuse/OOM on the user's hardware; there is no fallback model, precision, device or batch reduction.

#### Missing HF metadata and PM fill list

Read-only metadata attempts on 2026-10-08 failed: web API opens were inaccessible; anonymous Python HTTPS requests failed with `WinError 10013` (socket access forbidden). Evidence: `.tmp/calibration/r3p-n4-hf-metadata-20261008.json`. No revision, byte size or digest was invented.

For **each** of `configs/artifacts/dinov2-base.json`, `dinov2-large.json`, `dinov2-giant.json`, PM must fill exactly seven nulls: `revision` (the current main 40-character commit), and `size_bytes` plus `sha256` for **each** of `config.json`, `preprocessor_config.json`, `model.safetensors`. Thus **21 artifact metadata nulls** remain. Keep the selected repository/file set and destination, with no substitution. Then fill the three respective GPU profiles' `model_manifest_sha256` with the completed manifest's **file-byte** SHA-256, bootstrap, and seal each GPU profile. Nulls are intentionally invalid for loading/acquisition and distinct from schema `platform: null`.

For V in base/large/giant, obtain the revision from `https://huggingface.co/api/models/facebook/dinov2-V/revision/main`, then query `https://huggingface.co/api/models/facebook/dinov2-V/tree/REVISION?recursive=false`. Record exact tree sizes and LFS `oid` SHA-256. For non-LFS config/processor files, fetch exact bytes from `https://huggingface.co/facebook/dinov2-V/resolve/REVISION/FILENAME` and compute SHA-256; the tree's Git blob SHA-1 is not SHA-256. Check config architecture against the selected explicit variant (small 384/12/6, base 768/12/12, large 1024/24/16, giant 1536/40/24 for hidden width/layers/heads; patch 14; model type dinov2; no registers). A mismatch refuses rather than inferring an architecture from a filename. These expected identities are source constants bound to the approved variants, not claims that the incomplete larger snapshots were inspected or loaded.

#### Configuration impact supplement and row-by-row audit

All prior numerical/geometry/MS/limit/normalization/cache/version rows remain unchanged and tested by the affected suite. This continuation adds the compute settings and per-variant artifact/profile identities below. The driver query has a required positive finite `--driver-timeout-seconds` CLI value (PM example 10; override test 0.7, invalid 0/-1/inf/nan). Bootstrap now requires explicit `--variant`, retaining existing download and lock budget validation. GPU seal/run paths, profile/freeze byte digests and primary-profile reference are explicit CLI inputs, with no hidden operating defaults. The profile package identities remain the currently verified canonical CUDA wheel environment; no GPU requirements installation is represented by the prospective CPU requirements file.

| Configuration path/value | Validation | Example/profile | Non-default override or failure test | Literal class |
|---|---|---|---|---|
| `device` cpu or cuda | Strict enum; primary seal CPU only; GPU runner exactly one visible CUDA device | CPU profile + four GPU profiles | `cuda_lifecycle_and_dtype_double`; `registered_cpu_seal_cannot_authorize_exploration`; reporting no-CUDA/two-device cases | configurable |
| `dtype` float32 or float16 | Strict enum; CPU/float16 refused; explicit loader/input dtype | Same | CUDA lifecycle parametrized across both dtypes; CPU dtype refusal | configurable |
| `batch_size` 1 | Required strict positive integer; actual batch forwarding and output/shape cardinality validation | Same | `cpu_batching_override_and_cleanup_double` (3); CUDA double (2); `batch_validation_property` and missing-field test | configurable |
| `model_variant` small/base/large/giant | Required enum; repository, architecture and frozen experiment must match; CPU primary small only | Same | `size_configuration_and_width_double`; four-variant `manifest_verified_before_load`; invalid variant and primary refusal | configurable |
| CPU `model_manifest_sha256` and GPU-small same digest | Exact lowercase file-byte SHA-256; complete closure verified before load | CPU/GPU-small profiles | `manifest_verified_before_load`; manifest digest failure; snapshot/real CPU verify | artifact-bound |
| GPU-base `model_manifest` | Explicit selected path within configs/artifacts; root/link guards | `r3-n4-gpu-base.json` | Four-variant synthetic byte-closure with alternate path | configurable |
| GPU-base `model_manifest_sha256` null | Null prevents inference/sealing; supplied digest must match exact file bytes | Same | Four-variant closure, null manifest refusal, digest failure tests | artifact-bound |
| GPU-large `model_manifest` | Explicit selected path within configs/artifacts; root/link guards | `r3-n4-gpu-large.json` | Four-variant synthetic byte-closure with alternate path | configurable |
| GPU-large `model_manifest_sha256` null | Null prevents inference/sealing; supplied digest must match exact file bytes | Same | Four-variant closure, null manifest refusal, digest failure tests | artifact-bound |
| GPU-giant `model_manifest` | Explicit selected path within configs/artifacts; root/link guards | `r3-n4-gpu-giant.json` | Four-variant synthetic byte-closure with alternate path | configurable |
| GPU-giant `model_manifest_sha256` null | Null prevents inference/sealing; supplied digest must match exact file bytes | Same | Four-variant closure, null manifest refusal, digest failure tests | artifact-bound |
| Small config size 547 | Positive exact byte size; verify pinned file | Completed small manifest | Four-variant synthetic closure; real CPU verify | artifact-bound |
| Small config SHA-256 `1809f83e...8628d` | Exact full digest in manifest; verify pinned bytes | Same | Same; corrupt closure refusal | artifact-bound |
| Small processor size 436 | Positive exact size | Same | Same | artifact-bound |
| Small processor SHA-256 `14e780d8...0f828` | Exact full digest in manifest | Same | Same | artifact-bound |
| Small weight size 88,249,960 | Positive exact size; no approximate MB inference | Same | Same; real CPU verify | artifact-bound |
| Larger `destination`: `models/n4/dinov2-{variant}` | Explicit root-contained model path, immutable marker binds revision; no traversal/link/reparse/secrets | Three new manifests | Four-variant synthetic alternate destinations; existing artifact verifier/path guards | configurable |
| Bootstrap `--variant` | Required four-value enum; selected repo/closure must match | PM function below | Updated bootstrap policy override; pending base CLI refusal; four-variant identity tests | configurable |
| GPU CLI `--driver-timeout-seconds` | Required positive finite float; forwarded to subprocess timeout | PM 10 seconds | `gpu_driver_deadline_validation`; reporting test forwards 0.7 | configurable |
| GPU CLI code/project roots and freeze/profile paths | Explicit contained paths; archive binding | PM commands below | Generic archive/binding tests; GPU seal and identity refusal | configurable |
| GPU CLI freeze/profile/primary-freeze SHA-256 | Required exact byte identities; referenced primary state preserved | PM commands below | `gpu_seal_definitions_and_digest_binding`; stale profile and artifact identity refusal | artifact-bound |
| GPU CLI primary profile path | Exact prior CPU digest checked via CPU seal; unchanged non-compute fields | Preserved `.tmp/calibration/r3p-n4-cpu-profile-20261008.json` | Changed quantile/digest refused; actual small CLI seal | configurable |
| GPU CLI output and adjacent metric report | Explicit contained output; create-only | PM commands below | GPU output and alternate-output attempt refusals | configurable |
| Create-only and one-attempt rule | No overwrite or repeat by changing output path | Named experiment protocol/markers | GPU reporting and archive one-attempt tests | safety-bound |
| `CUDA_VISIBLE_DEVICES` (PM selects 0) | Exactly one visible device; no source platform-specific GPU ID or silently ignored device | PM environment below | CUDA/count doubles, especially two-device refusal | configurable |
| MS auxiliary device/dtype/batch (CPU/float32/one crop) | Registered formula, unaffected by feature-extractor settings | Fixed experiment definition, not an operational choice | Real CPU MS library/override test; CUDA feature tests plus auxiliary tests | protocol-bound |
| Release baseline, no retry/fallback, offline/local-only, input/closure equality | Allocated/reserved and device-free measurements; load/close error handling; mode/row/metric sealing | GPU runtime/metadata, no tunable release tolerance | Load/transfer/forward/interrupt/OOM doubles; allocator and device-free release failures; resource stop test | safety-bound |
| Schemas, frozen compute-only field allowlist, RGB 255, crop/patch correspondence and supported dtype vocabulary | Named experiment protocol; unchanged formula/geometry; no inference from filenames | Code and seals | Properties/geometry/identity/binding tests; M4 | protocol-bound |
| Four architecture widths/layers/heads, patch 14, small immutable revision/weight identity | Selected artifact identities, verified config before load | Manifest/schema source | Four-variant closure verification and token-width tests | artifact-bound |
| All artificial memory bytes, tensors, revisions, outputs and failures in tests | Test-owned namespaces; CUDA requests intercepted onto CPU | Labelled tests only | Lifecycle/batching/metadata doubles | test-only |

The following are individual unfilled artifact-bound values; each is null, each is rejected by the four-variant byte-closure/`exploratory_null_manifest_refuses_before_use` tests before a model load, and each requires PM-supplied pinned metadata rather than an override from a filename:

| Manifest configuration path | Validation / example | Failure test | Literal class |
|---|---|---|---|
| `configs/artifacts/dinov2-base.json:revision` = null | Required 40-character immutable commit from current main; incomplete manifest example | `base` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-base.json:files[0].size_bytes` = null | Required exact positive config size; incomplete manifest example | `base` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-base.json:files[0].sha256` = null | Required config-byte SHA-256; incomplete manifest example | `base` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-base.json:files[1].size_bytes` = null | Required exact positive processor size; incomplete manifest example | `base` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-base.json:files[1].sha256` = null | Required processor-byte SHA-256; incomplete manifest example | `base` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-base.json:files[2].size_bytes` = null | Required exact positive weight size; incomplete manifest example | `base` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-base.json:files[2].sha256` = null | Required LFS SHA-256; incomplete manifest example | `base` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-large.json:revision` = null | Required 40-character immutable commit from current main; incomplete manifest example | `large` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-large.json:files[0].size_bytes` = null | Required exact positive config size; incomplete manifest example | `large` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-large.json:files[0].sha256` = null | Required config-byte SHA-256; incomplete manifest example | `large` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-large.json:files[1].size_bytes` = null | Required exact positive processor size; incomplete manifest example | `large` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-large.json:files[1].sha256` = null | Required processor-byte SHA-256; incomplete manifest example | `large` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-large.json:files[2].size_bytes` = null | Required exact positive weight size; incomplete manifest example | `large` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-large.json:files[2].sha256` = null | Required LFS SHA-256; incomplete manifest example | `large` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-giant.json:revision` = null | Required 40-character immutable commit from current main; incomplete manifest example | `giant` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-giant.json:files[0].size_bytes` = null | Required exact positive config size; incomplete manifest example | `giant` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-giant.json:files[0].sha256` = null | Required config-byte SHA-256; incomplete manifest example | `giant` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-giant.json:files[1].size_bytes` = null | Required exact positive processor size; incomplete manifest example | `giant` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-giant.json:files[1].sha256` = null | Required processor-byte SHA-256; incomplete manifest example | `giant` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-giant.json:files[2].size_bytes` = null | Required exact positive weight size; incomplete manifest example | `giant` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |
| `configs/artifacts/dinov2-giant.json:files[2].sha256` = null | Required LFS SHA-256; incomplete manifest example | `giant` parametrizations of `manifest_verified_before_load` / `exploratory_null_manifest_refuses_before_use` | artifact-bound |

Every retained new literal is classified above as configurable, protocol-bound, artifact-bound, safety-bound or test-only; no defect-class literal is intentionally retained. No model endpoint/provider credential, service worker/warm-pool budget, editor steps/guidance/strength/seed, training or new deployment service is introduced. Cache/temp/asset bounds and numerical geometry are unchanged explicit fields with the existing non-default/failure tests. GPU RAM/VRAM feasibility is unqualified and OOM is a visible failure, not permission to change the selected configuration.

#### Exact PM commands (one variant, then exit and cool down)

From this worktree in PowerShell, recreate owned temp directories if needed. These commands are for the **PM**, not an agent authorization to run CUDA. No install is needed in the currently verified canonical environment.

```powershell
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$project = 'D:/Project_github/Enhance_Diffusion_model_pipeline'
$wt = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$wt/src"
$env:TEMP = "$wt/.tmp/n4pilot2/temp"
$env:TMP = $env:TEMP
$env:HF_HOME = "$wt/.tmp/n4pilot2/hf"
$env:HF_HUB_DISABLE_IMPLICIT_TOKEN = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:CUDA_VISIBLE_DEVICES = '0'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
& $py -c "import image_correction; from pathlib import Path; assert Path(image_correction.__file__).parent == Path('$wt/src/image_correction')"
```

The small exploratory seal was prepared with the actual CLI, without model inference: `.tmp/calibration/r3p-n4-gpu-small-freeze-20261008.json`, SHA-256 `6b9d37e191f7123abf9473c793efcd1eb428b6d0b2b0b4ed35154dedb0854b97`. Its profile SHA-256 is `a05c6e1b990e00d62da8315e271d47532f9b36f88067fec314772d7c60a4b6dd`. Run small **once**:

```powershell
& $py scripts/n4_gpu_comparison.py run --project-root $project --code-root $wt --freeze .tmp/calibration/r3p-n4-gpu-small-freeze-20261008.json --freeze-sha256 6b9d37e191f7123abf9473c793efcd1eb428b6d0b2b0b4ed35154dedb0854b97 --profile configs/evaluation/r3-n4-gpu-small.json --profile-sha256 a05c6e1b990e00d62da8315e271d47532f9b36f88067fec314772d7c60a4b6dd --driver-timeout-seconds 10 --output .tmp/calibration/r3p-n4-gpu-small-report-20261008.json
nvidia-smi
```

Wait for process exit, inspect both release booleans/byte counts and post-exit GPU memory, and allow the hardware to cool down. Do not run variants in a loop or in parallel. If release fails, stop and retain evidence; no automatic retry or changed batch/dtype/model.

After PM fills the larger manifests' exact metadata as listed above, define this helper. It validates selected metadata through the bootstrap, binds file-byte/profile digests, creates the exploratory seal and invokes exactly one variant. It never uses the floating `main` identifier to download a model.

```powershell
function Invoke-N4ExploratoryVariant {
    param([Parameter(Mandatory=$true)][ValidateSet('base','large','giant')][string]$Variant)
    $manifest = "configs/artifacts/dinov2-$Variant.json"
    $profile = "configs/evaluation/r3-n4-gpu-$Variant.json"
    $freeze = ".tmp/calibration/r3p-n4-gpu-$Variant-freeze-20261008.json"
    $manifestData = Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json
    if ($null -eq $manifestData.revision) { throw 'PM must fill pinned revision and exact metadata first' }
    $manifestSha = (Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash.ToLowerInvariant()
    $profileData = Get-Content -LiteralPath $profile -Raw | ConvertFrom-Json
    $profileData.model_manifest_sha256 = $manifestSha
    [System.IO.File]::WriteAllText((Join-Path $wt $profile), (($profileData | ConvertTo-Json -Depth 20) + "`n"), [System.Text.UTF8Encoding]::new($false))
    $env:HF_HUB_OFFLINE = '0'
    try {
        & $py scripts/n4_artifact_bootstrap.py --project-root $project --code-root $wt --manifest $manifest --variant $Variant --lock-timeout-seconds 60 --stale-lock-seconds 600 --allow-download
        if ($LASTEXITCODE -ne 0) { throw 'Pinned artifact bootstrap failed; stop' }
    } finally { $env:HF_HUB_OFFLINE = '1' }
    $profileSha = (Get-FileHash -LiteralPath $profile -Algorithm SHA256).Hash.ToLowerInvariant()
    & $py scripts/n4_gpu_comparison.py seal --code-root $wt --primary-freeze .tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json --primary-freeze-sha256 bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7 --primary-profile .tmp/calibration/r3p-n4-cpu-profile-20261008.json --profile $profile --profile-sha256 $profileSha --output $freeze
    if ($LASTEXITCODE -ne 0) { throw 'Exploratory seal failed; stop' }
    $freezeSha = (Get-FileHash -LiteralPath $freeze -Algorithm SHA256).Hash.ToLowerInvariant()
    & $py scripts/n4_gpu_comparison.py run --project-root $project --code-root $wt --freeze $freeze --freeze-sha256 $freezeSha --profile $profile --profile-sha256 $profileSha --driver-timeout-seconds 10 --output ".tmp/calibration/r3p-n4-gpu-$Variant-report-20261008.json"
    if ($LASTEXITCODE -ne 0) { throw 'GPU comparison failed/skipped; retain evidence and stop' }
}

```

Run base separately:

```powershell
Invoke-N4ExploratoryVariant -Variant base
nvidia-smi
```

After process exit, release review and cool-down, run large separately:

```powershell
Invoke-N4ExploratoryVariant -Variant large
nvidia-smi
```

After process exit, release review and cool-down, run giant separately:

```powershell
Invoke-N4ExploratoryVariant -Variant giant
nvidia-smi
```

These are separate operator actions. Run `nvidia-smi` after each process exits. Each invocation writes its metadata report, `.metrics.json` and attempt markers under this worktree `.tmp/calibration/`. Copy/archive the cited evidence only during PM integration. The giant profile's 8 GB fit is explicitly untested.

Actual CPU primary command (already executed; **do not repeat**):

```powershell
& $py scripts/n4_preservation_pilot.py --project-root $project --code-root $wt --freeze .tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json --freeze-sha256 bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7 --profile configs/evaluation/r3-n4-archive-pilot.json --profile-sha256 80851683dabd2e290924616498aa9a0e3533e28db947bd6a07c23620dff7cc61 --output .tmp/calibration/r3p-n4-archive-pilot-report-20261008.json
```

That command ran with `CUDA_VISIBLE_DEVICES=''`, offline Hub/Transformers, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH`/`MYPYPATH` equal to this worktree `src` using forward slashes, TEMP/TMP and Hypothesis storage inside `.tmp/n4pilot2/`; the old interpreter/profile/source identity was asserted. The tracked CPU profile has since acquired two required schema fields, so the command is historical and its inputs are preserved separately.

#### Checks, tests, mutants, self-review and not_run

| Check | Actual result and evidence |
|---|---|
| Real CPU primary | Exit 0, all 36 DINO rows, no prerequisite failures; one model load/one attempt; report identity above |
| Initial continuation tests | 116 passed, 12.59 s; `r3p-n4-continuation-tests-first.log` |
| Expanded N4 + affected N3 suite | **231 passed, 1 skipped**, 31.29 s; `r3p-n4-continuation-tests.log`; Windows symlink privilege unavailable |
| New resource/deadline cases | **5 passed**, 1.70 s; `r3p-n4-continuation-tests-delta.log` |
| GPU exploratory identity/code closure cases | **2 passed**, 1.97 s; `r3p-n4-continuation-tests-identity.log` |
| Static-fix affected tests + import origin | **23 passed**, 10.49 s; `r3p-n4-continuation-tests-static-fix.log` |
| Allocator + device-free release cases | **7 passed**, 1.93 s; `r3p-n4-continuation-tests-release.log`; labelled doubles only |
| Current tracked N4 coverage | 139 parametrized cases covered through suite/delta runs; no real GPU in tests |
| New targeted mutants | **4/4 killed**; sequential focused tests, copied-source import assertion and matching PYTHONPATH/pytest pythonpath; `r3p-n4-continuation-mutants.json` |
| Final Ruff / Ruff format check / flake8 / mypy | **All exit 0**, seven Python files; `r3p-n4-final-bytes-0.log` through `-3.log`. Final-byte sweep once after all edits; intermediate results superseded as described below |
| Actual small GPU sealing CLI | Exit 0; no model inference; selected=false/promoted=false; seal/digests above |
| Source snapshot / AST / diff | Primary snapshot digests match CPU report; final Python AST and line-length inspection passed; `git diff --check` passed |

Final source/profile/manifest file-byte hashes, actual base and check results: `.tmp/calibration/r3p-n4-continuation-final-checks-20261008.json`. This records the final Python/runtime/config bytes; Markdown handoff and cleanup report are recorded later. Static tools were also used before final bytes: initial Ruff found four test `dict()` style issues and mypy ten test-only export/kwargs typing issues; corrected with literals, direct standard-library patches and an explicitly typed kwargs dictionary. A later release-check test addition exposed two continuation-indent issues, corrected before the final-byte sweep. Intermediate green hashes are not presented as the final source. No runtime tool defect was ignored; no static rerun is hidden. Formatting generation ran once; the final format check is read-only.

A recurrence lesson is recorded **here only**, per the central-doc restriction: test doubles must patch the directly imported standard-library object, not a module's incidental import export; mixed kwargs dictionaries need an explicit `dict[str, Any]` annotation. Inspect surrounding continuation indentation when editing parametrized dictionary assertions. The central LESSONS file was restored, not updated.

Actual pytest commands used the environment above, `-o pythonpath=$wt/src -n 2`, and `--basetemp=.tmp/n4pilot2/<name>`:

```text
python -m pytest tests/unit/test_n4_preservation.py                         # pytest-first
python -m pytest tests/unit/test_n4_preservation.py tests/unit/test_bounded_drift_scoring.py  # pytest-final
python -m pytest tests/unit/test_n4_preservation.py::test_resource_failure_stops_rows_and_closes_double tests/unit/test_n4_preservation.py::test_gpu_driver_deadline_validation  # pytest-delta
python -m pytest tests/unit/test_n4_preservation.py::test_exploratory_pilot_identity_and_code_closure_double  # pytest-identity
python -m pytest tests/unit/test_n4_preservation.py::test_import_origin tests/unit/test_n4_preservation.py::test_cuda_lifecycle_and_dtype_double tests/unit/test_n4_preservation.py::test_gpu_reporting_lifecycle_double tests/unit/test_n4_preservation.py::test_gpu_seal_definitions_and_digest_binding tests/unit/test_n4_preservation.py::test_registered_cpu_seal_cannot_authorize_exploration  # pytest-static-fix
python -m pytest tests/unit/test_n4_preservation.py::test_gpu_reporting_lifecycle_double  # pytest-release
```

Every `python` above is the absolute canonical `.venv/Scripts/python.exe`, not a system/user interpreter. The targets, common flags and exact basetemp names above reproduce the executed commands; outcomes are retained in the logs. Mutant commands, copied import assertions, focused node IDs, return codes and log digests are in the mutant summary. Mutants M1 batch iteration, M2 configured dtype, M3 empty-cache cleanup and M4 frozen metric equality each caused a tracked focused failure; no collection error counts as a kill. Old unchanged mutants were not replayed.

Static final commands, all with the same seven Python targets (three N4 library modules, three scripts, `tests/unit/test_n4_preservation.py`):

```powershell
$files = @('src/image_correction/n4_preservation.py','src/image_correction/n4_pilot.py','src/image_correction/n4_gpu.py','scripts/n4_preservation_pilot.py','scripts/n4_artifact_bootstrap.py','scripts/n4_gpu_comparison.py','tests/unit/test_n4_preservation.py')
& $py -m ruff check --no-cache $files
& $py -m ruff format --check $files
& $py -m flake8 $files
& $py -m mypy --cache-dir .tmp/n4pilot2/mypy $files
```

Self-review covered primary-versus-exploratory sealing, immutable rows/artifact/profile/code identity, strict variant architecture/normalization, dtype/device/batch forwarding, CPU-only MS, no fallback/retry, failure/null rank handling, per-region omissions, resource/OOM/interrupt cleanup, allocator versus global VRAM measurement, create-only output/attempt records, contained caches/paths, secrets boundaries, and literal/audit/profile completeness. No production gate or threshold is changed. No independent reviewer is claimed.

**not_run:** actual GPU runs (all four), live GPU release/8 GB feasibility/precision agreement/performance, larger artifact acquisition/verification (blocked metadata), new labels or held-out/fit/adoption, provider/edit generation, visual/E2E/seam/identity qualification, whole-project tests/mypy, Linux/CI, independent final implementation reviews, dependency installs, unchanged old mutants, primary repeat, commit and push.

#### Exact paths for one scoped commit (PM only)

This list **supersedes** the prior build-stage commit list. No commit/staging/push was attempted. Branch `r3-bounded-drift-20261006`, HEAD/base `0e83fa6679d652d6f42373d9e86266979da200fe`. Intended paths:

```text
src/image_correction/n4_preservation.py
src/image_correction/n4_pilot.py
src/image_correction/n4_gpu.py
scripts/n4_preservation_pilot.py
scripts/n4_artifact_bootstrap.py
scripts/n4_gpu_comparison.py
tests/unit/test_n4_preservation.py
configs/evaluation/r3-n4-archive-pilot.json
configs/evaluation/r3-n4-gpu-small.json
configs/evaluation/r3-n4-gpu-base.json
configs/evaluation/r3-n4-gpu-large.json
configs/evaluation/r3-n4-gpu-giant.json
configs/artifacts/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056.json
configs/artifacts/dinov2-base.json
configs/artifacts/dinov2-large.json
configs/artifacts/dinov2-giant.json
requirements-n4-cpu.txt
tasks/R3_BOUNDED_DRIFT_TASK.md
```

All six earlier central-document diffs were inspected and restored byte-for-byte from HEAD: `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/LESSONS_LEARNED.md`, `implementation-notes.md`, `docs/note/README.md`. `git restore --worktree` could not acquire the shared index lock in this sandbox; a read-only `git show HEAD:<exact path>` restored the reviewed worktree files without modifying the index. Current diff confirms they are clean. AGENTS.md/CLAUDE.md are unchanged. The prior untracked build-stage `docs/note/N062-n4-archive-cpu-pilot.md` was preserved unmodified for PM, **excluded** from this commit scope; its historical not_run statements are superseded by this continuation. PM owns acceptance documentation and indexing. Do not stage weights, private inputs, evidence/snapshots/calibration reports, caches or unrelated work.

#### Handoff

- **Current status:** CPU primary DONE, no demonstrated consistent bad/good separation; GPU comparison BUILT and CPU-contract/static checked, live GPU not_run. Larger manifests deliberately incomplete, so their executions remain blocked on PM metadata/bootstrap. No variant selected or promoted; no production release claim.
- **What was already done:** Verified/sealed small artifact and primary identity, ran the real primary once, retained original source/profile/attempt and detailed coverage, implemented configurable four-variant offline extraction and GPU metadata/lifecycle/one-attempt tooling, tested current N4/affected N3 behavior, killed four new mutants, performed final-byte static sweep, prepared the small GPU seal, restored central docs and recorded the exact commit scope.
- **What the next agent must do:** PM fills 21 metadata nulls and the three profile digests, verifies/bootstrap pins, runs each GPU command separately with release review and cool-down, preserves failure/skip evidence and adds measured exploratory comparisons without selecting/promoting a variant. Arrange independent final review and acceptance docs/CI before integration. Archive the cited ignored evidence/source snapshot; PM alone commits.
- **What must not be repeated:** CPU primary, N3 scoring, frozen row/label/metric changes, threshold fitting/promotion, held-out/population claims, unchanged old mutants, agent GPU inference or downloads, secret inspection, central-doc edits, commit/push, or deletion of canonical models/archive/private evidence. Do not erase attempt records to retry a failure or change model/dtype/batch silently.


**Continuation cleanup and final Git state:** Automatic approval review rejected the exact native recursive scratch deletion with the stated reason **"blocked by policy"**; no alternative deletion method was attempted. `.tmp/calibration/r3p-n4-continuation-cleanup-20261008.json` records the read-only, non-link-following inventory: **2,927 files, 914 directories, 187,379,888 logical bytes retained, zero links/reparse or secret-named directories encountered, zero bytes reclaimed**. The exact remaining owned scratch is this worktree `.tmp/n4pilot2/`; PM may remove it when policy permits. The model-cache directory `.cache/n4-pilot` was not created. Keep the cited calibration evidence and CPU source snapshot; never remove canonical models or archive evidence. All agent-started test/static/mutant/CPU subprocesses finished; no service remains owned by this task. Final `git diff --check` passes. The only modified tracked file is this task; the 17 intended implementation/config/requirements paths above remain untracked, alongside the preserved, excluded prior N058 note. No central-document diff, staged change, commit or push is claimed.

## N4 release fix

### Task brief (instantiated from tasks/AGENT_TASK_TEMPLATE.md before runtime edits)

- **Task name:** R3-N4 GPU release residue.
- **Responsible role:** assigned implementer, GPT-6.1 Sol, high effort; no Claude agent definition; no additional skill applied.
- **Task difficulty and reason:** high-risk GPU lifecycle; allocator release must remain strict and frozen CPU evidence must remain immutable.
- **Objective / expected output:** release allocator-held BLAS workspaces before both N4 baseline comparisons, retain named failure and interrupt behavior, CPU double regressions, 3-5 targeted mutants, one changed-file static sweep, exact PM GPU continuation commands.
- **Current status:** IMPLEMENTING; HEAD `4eece4aa90b21903d000a31c2de9c72916397a4c`, clean assignment start.
- **What was already done:** read the task/template/lessons/entrypoint docs, parent and worktree rules, all N4 lifecycle/binding paths, embedding release pattern, installed torch declarations and Python source, and PM failed-release report (read-only).
- **Scope and affected files:** `src/image_correction/n4_preservation.py`, `src/image_correction/n4_gpu.py`, `tests/unit/test_n4_preservation.py`, this task handoff. Central records and acceptance notes remain PM-owned as in the preceding assignment; the detailed plan/research/status are recorded here.
- **Acceptance criteria:** model references and thread settings restored; collect/synchronize/clear workspaces/empty cache attempted on all owned GPU exits; missing API or persistent residue fails; unchanged allocated/reserved/free-byte checks; fresh GPU evidence honestly identifies changed code; primary CPU freeze/report never rewritten or rerun.
- **Constraints and security cautions:** canonical venv read-only; no GPU, model load, download, provider/network call, secret inspection, commit or push. Worktree source with explicit import origin; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; TEMP/basetemp/mutants under `.tmp/n4fix`; at most two test workers.
- **What must not be repeated:** CPU pilot, frozen metric/row/label edits, old mutants, remaining GPU variants before a successful small release review, deletion of prior evidence/scratch or models.

### Configuration impact

No new user setting, numerical default, environment override, deployment profile or model identity is introduced. `N4PilotSettings.device` (`n4_preservation.py`; CPU archive and four explicit GPU evaluation JSON profiles) still selects whether GPU release is required; all dtype/batch/model/geometry/thread/cache/resource settings remain unchanged. Required workspace release is a **safety-bound lifecycle operation**, using the installed version-bound torch API; its absence is a named release failure, never a configurable bypass. Allocated/reserved baseline and GPU-wrapper device-free baseline comparisons are unchanged. CPU cleanup still avoids accelerator APIs. No workspace-size/environment tuning or extra cache policy is added.

### Implementation plan

1. Verify installed torch version, declarations, CPU-only API behavior and workspace size; separate raw installed-source evidence, experiment, prior repo note and causal inference. Record unavailable upstream C++ source under the no-network constraint.
2. Add a shared N4 CUDA release routine: collect, synchronize, clear BLAS workspaces, empty cache; attempt later owners after Exception/KeyboardInterrupt and propagate a named release failure (or original interrupt). Reuse from model close and GPU wrapper, including peak-observation failure. Keep strict comparisons intact.
3. Reproduce held-workspace residue with labelled CPU doubles; cover missing/noncallable API, persistent allocated/reserved/free residue, cleanup failures/interruption and partial load/transfer/forward exits. Preserve existing tests.
4. Run bounded N4/affected N3 tests, four focused copied-source mutants, then one Ruff/format/flake8/mypy sweep on final changed Python files. Assert origin in every child/copy.
5. Audit every GPU path in `n4_*.py`; document exact CPU/GPU bindings, a GPU-only continuation deviation/manual code binding, proposed P3 binding redesign and PM commands. Preserve CPU freeze, snapshot/report and failed GPU report. Clean only this assignment's verified scratch if policy permits.


### Completion report: cause and research evidence

The missing lifecycle step is explicit BLAS-workspace release before allocator cache release. Both N4 release owners previously only collected, synchronized and emptied the cache. `release_cuda` now uses the same version-bound hook as the embedding backend, on the synchronous inference/cleanup thread. It attempts all four operations even after an Exception or KeyboardInterrupt; an interrupt propagates after the remaining attempts, otherwise operation failures become `N4ReleaseError` with stage names and the original cause. A missing/noncallable `_C._cuda_clearCublasWorkspaces` never passes. The GPU wrapper also attempts cleanup if peak observation fails and seals a `failed_release` report on a cleanup KeyboardInterrupt, with `release_error` and `release_error_reason`. CPU close avoids this hook. No release tolerance or model setting changed.

Research artifact: `.tmp/calibration/r3p-n4-release-research-20261008.json`. All reads/probes were offline; no CUDA context, GPU tensor or model was initialized. The PM report at `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-n4-gpu/.tmp/calibration/r3p-n4-gpu-small-report-20261008-r3.json` remains unchanged, SHA-256 `5c91266a2b6e155754b2d2a868083b9fba1cf359eb481bfc7833cd64c546b3b4`. It names RTX 5070 Laptop, driver 616.92, torch 2.14.0+cu130/CUDA 13.0; allocated/reserved after close are both 33,554,432 bytes, while device free is 73,400,320 bytes below baseline. The latter exceeds the workspace residue and remains an independent strict live acceptance check. Process-exit `nvidia-smi` information was supplied by PM, not measured by this agent.

| Question | Source/version and raw evidence | Finding | Evidence class / limit |
|---|---|---|---|
| Exact installed runtime | Canonical `.venv/Scripts/python.exe`, pip 25.0.1; torch metadata/runtime | Python 3.12.10, torch `2.14.0+cu130`, torch Git `08187d9e0fba026dc8217405802ab5381dc88d90`, CUDA build 13.0; no dependency change | Installed runtime inspection; not GPU execution |
| Private API existence/signature/source boundary | Installed `torch/_C/__init__.pyi:11601`; `include/ATen/cuda/CUDAContextLight.h:90-98`; `_C` callable | `_cuda_clearCublasWorkspaces() -> None`, no device/dtype arguments. C++ header declares `at::cuda::clearCublasWorkspaces`, per-stream clear, and cuBLAS/cuBLASLt handle/stream maps with `DataPtr` and size ownership. This is a private compiled binding, not a public `torch.cuda` method | Raw installed declarations and runtime symbol inspection. Wheel does not ship `torch/csrc/cuda/Module.cpp` or `aten/src/ATen/cuda/CublasHandlePool.cpp`; exact C++ dispatch/body was **not** inspected under the no-network constraint |
| What release intends to free | Header maps above; existing `qwen_embedding_backend.py` release/preflight and `docs/note/N015-qwen3-embedding-managed-backend.md` | Drop BLAS workspace ownership, then return the now-unused allocator blocks with `empty_cache`. Does not free arbitrary live tensors, unload a CUDA context, or establish physical VRAM release by itself | Current repo implementation/source declaration; prior N015 source research is secondary historical evidence, not a new upstream-source verification |
| Behavior without initialized CUDA | CPU-only canonical Python probe: check `torch.cuda.is_initialized()`, call hook, check again | Callable returns `None`; initialized stays `False` before/after. No model load, CUDA discovery or tensor allocation | Real CPU runtime experiment (not a torch double) |
| Default workspace size and empty_cache behavior | Installed `torch/backends/cuda/__init__.py:340-440`, `_cuda_getCublasWorkspaceSize`; raw `torch.cuda.empty_cache` Python source | Query returns cuBLAS **33,554,432** bytes and cuBLASLt **1,048,576** bytes, while CUDA remains uninitialized. `empty_cache` releases unoccupied allocator memory, with an initialized-CUDA guard; it does not drop live map ownership | Raw Python source plus real CPU metadata query. Default size matches PM residue exactly; `:4096:8` sizing arithmetic and causal attribution are an inference, not proof from a GPU snapshot |
| cuBLASLt workspace | Installed `blas_workspace_size` docstring and the separate header map/accessor | Installed docs describe unified workspace reuse as the default in open-source CUDA builds. Separate Lt maps also exist. Do not assume the hook clears a separate Lt allocation: the exact compiled clear body/build mode was not verified here | Installed-source documented behavior; actual active Lt allocations/clear coverage `not_run`. No size/environment/backend tuning introduced |
| cuDNN / other caches | Installed cuDNN descriptors, `_C` API declarations and N4/Transformers call paths; cuFFT cache Python class | DINO patch embedding may use CUDA Conv2d; MS-SSIM runs CPU/FP32, not GPU cuDNN. No cuDNN-workspace clear equivalent was established from installed declarations. N4 contains no FFT path, so no speculative cuFFT cache clearing added | Source inspection. Exact cuDNN temporary-workspace/plan retention and native C++ clear bodies unavailable; physical/library residency remains for PM live verification |
| Retained tensors/model/inference_mode | `n4_preservation.extract_many`, `ms`, `close`; `n4_pilot.run_pilot` and GPU finally | Extraction deletes pixels/mean/std/result in finally, returns copied CPU NumPy features; close moves model to CPU before deleting its field, restores threads, then releases runtime workspace. Partial constructor failure calls close; pilot finally closes on fatal errors/interrupt. No concrete alternative tensor leak found | Code inspection plus labelled CPU failure doubles; no claim that CUDA tensor retention is excluded by live measurement |
| Original residue cause | Matching default size, missing hook in both N4 release paths, working sibling pattern | BLAS workspace ownership is the strongest supported cause and the fix addresses that class. Remaining device-wide free-byte delta, cuDNN/Lt or other native allocations may still fail the PM run; no release claim until measured | Reasoned causal inference + reproduced CPU double; GPU confirmation `not_run` |

Installed source digests are in the research artifact. Immutable upstream source locators for a later PM-authorized refresh are `https://github.com/pytorch/pytorch/blob/08187d9e0fba026dc8217405802ab5381dc88d90/torch/csrc/cuda/Module.cpp`, the same prefix plus `aten/src/ATen/cuda/CublasHandlePool.cpp`, and `aten/src/ATen/native/cudnn/Conv_v8.cpp`. They were **not fetched**, and may require upstream availability; do not describe them as verified source. No claim is made that the private hook is a stable public API or that this inspection proves cuBLASLt/cuDNN release.

### Configuration audit and retained literals

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Required BLAS workspace release | No bypass setting; owned CUDA lifecycle in `release_cuda` | Required callable, then invoke; failure cannot become success | All four CUDA evaluation profiles | `close_workspace_failure_remains_strict_double` (missing `_C`, missing API, noncallable); `gpu_finally_releases_workspace_double[missing-*]` | safety-bound |
| `_C._cuda_clearCublasWorkspaces` symbol and `None` absence sentinel | Installed pinned torch version via unchanged `N4PilotSettings.package_versions` | Private symbol lookup explicitly refuses absence | Existing torch 2.14.0+cu130 pin, unchanged | Missing/noncallable cases above | protocol-bound |
| Collect → synchronize → workspace clear → empty cache, then observe baseline | Lifecycle, no user option | Every operation attempted after Exception/KeyboardInterrupt; original interrupt retained | Same CUDA profiles; no warm pool | `workspace_release_attempts_all_owners_double`, `close_releases_live_workspace_double`, partial-load/transfer/forward/OOM lifecycle double | safety-bound |
| Existing device selection / CPU cleanup | `N4PilotSettings.device`, enum; CPU archive / four GPU profiles | CPU never enters CUDA helper; single visible CUDA device remains required | Profiles unchanged | `backend_options_cpu_and_cleanup`, `cuda_lifecycle_and_dtype_double` covers both dtypes and partial failures | configurable |
| CPU move and model/thread/reference release | Existing `device`, `cpu_threads`; restore original thread count | Finally nesting attempts release after CPU transfer failure or interrupt; CPU move is disposal, not inference fallback | Existing profiles | `close_releases_live_workspace_double` transfer RuntimeError/KeyboardInterrupt; existing thread/batch tests | safety-bound |
| Allocated/reserved baseline comparison | Existing `LocalMetrics.close` and `run_gpu`; no threshold setting | Exact `after <= before`, unchanged | Same GPU profiles | `close_workspace_failure_remains_strict_double[allocated/reserved]`, existing wrapper release case | safety-bound |
| Device-wide free baseline comparison | Existing `run_gpu`; no threshold setting | Exact `after.free >= before.free`, unchanged | Same GPU profiles | Existing `gpu_reporting_lifecycle_double[device_release]`, persistent workspace wrapper cases | safety-bound |
| Peak-observation failure cannot skip cleanup | GPU finally; no setting | Cleanup in nested finally; failed observation cannot imply release acceptance | Same GPU profiles | `gpu_finally_releases_workspace_double[*-peak_interrupt]` | safety-bound |
| Release operation names / error labels / report keys | Additive report diagnostics; no deployment setting | Named `N4ReleaseError`, `release_error_reason`; create-only report still sealed on cleanup interrupt | Existing GPU report-v1 | Missing API/release interrupt wrapper cases and serialized report equality | protocol-bound |
| 32 MiB / synthetic counters, fake CUDA names, transfer errors, manifest metadata nulls | Labelled tests only | No production fixture substitution; deliberately incomplete test-owned manifests | Tests only | All new CPU double cases and existing metadata-refusal tests | test-only |

Inventory: model family/variant/task/format, providers/endpoints, artifact paths, dtype, RAM/VRAM admission, concurrency/workers/batches, geometry/steps/guidance/strength/seeds, retry/deadline budgets, cache/temp/output directories are **unchanged**; no deployment service is added. Device/thread/profile behavior retains the prior Decision-174 audited settings and override tests. Newly retained runtime literals are only the symbol/stage/report vocabulary and safety absence/lifecycle rules classified above; no operational size, workspace default or tolerance is hardcoded in runtime. No retained literal is classified as defect. There is no configurable release bypass and no ignored new setting.

### Sibling sweep: every GPU ownership/release path in n4_*.py

| Path | Ownership and release evidence | Result |
|---|---|---|
| `n4_preservation.LocalMetrics.__init__` | Baseline precedes load; all load/transfer/eval failures call close via BaseException catch | Same new release helper; CPU double now holds a workspace even after a partial-load failure |
| `extract_many` and `extract` | Source/device temporaries dropped in finally; returned NumPy copies are CPU-owned; OOM stops the invocation | Existing dtype/batch/failure/interrupt/OOM double strengthened with live-workspace state; no independent model owner here |
| `ms` | Explicit CPU tensors and CPU FP32 MS-SSIM; no CUDA tensor/device conversion | No additional GPU release path; not the observed CUDA cuDNN source |
| `LocalMetrics.close` | Model CPU transfer/delete, restore threads, shared runtime cleanup, strict allocated/reserved comparison | Covered by 32 MiB residue, move failure/interrupt, missing hook and persistent allocated/reserved doubles; repeated successful close is idempotent |
| `n4_pilot.run_pilot` | Constructor self-cleans on failure; pilot finally closes after success, resource failure or KeyboardInterrupt | No extra owner or cache-only cleanup remains; existing pilot failure/interrupt tests retained |
| `n4_gpu.run_gpu` | Setup/driver/model/interrupt outcomes all enter finally once CUDA admitted; even a failed/interrupted peak probe attempts cleanup | Shared helper, strict allocated/reserved/free comparisons unchanged; missing API, residue and cleanup interruption seal failed_release |
| Other `n4_*.py` | File inventory is exactly preservation/pilot/gpu; bootstrap entrypoint delegates verify/acquire and performs no CUDA inference | No additional GPU owner. No changes to embedding or any other subsystem |

### Exact binding: freeze versus execution code

Binding artifact: `.tmp/calibration/r3p-n4-release-binding-20261008.json`. The CPU freeze SHA-256 remains `bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7`; the immutable CPU report SHA-256 remains `6a292bcfd7335055320245f02cf3fea2ce02f18817fa3b98b05d06c0cbee4ee3`. All thirteen CPU report file hashes were checked against `.tmp/calibration/n4-cpu-source-20261008` and match. No CPU source snapshot, profile, attempt, freeze or report was rewritten.

**Neither the CPU freeze nor the GPU seal contains a code-file hash closure.** The CPU freeze binds its `base_commit=0e83fa6679d652d6f42373d9e86266979da200fe`, old CPU-profile file bytes, artifact-manifest file bytes, preregistration and review bytes, four archive input digests and ordered row digests. `seal_gpu` reads/verifies primary freeze/profile and GPU profile/manifest, permits only `COMPUTE_FIELDS` differences, inherits base/input/row/prereg/review bindings, and adds primary-freeze/GPU-profile/artifact/variant identity and exploratory flags. It does not seal implementation hashes or `n4_gpu.py` bytes. `run_pilot` enforces HEAD against base_commit, hashes the execution closure at start into its attempt record and eventual report, and checks that closure unchanged after successful cleanup. It does not compare that closure with a pre-run seal. A failed release prevents the inner metrics report, as in PM r3; its outer report alone therefore does not prove the execution-code closure.

The CPU **report**, not its freeze, records the thirteen paths below and combined code-state SHA-256 `94a2b4b99c6b878a4e8794b3946ee3390c6c637b6185cebf81c86fdf1373a09f`. GPU execution uses the same twelve `CODE_FILES`, its selected artifact manifest, plus `n4_gpu.py` and `n4_gpu_comparison.py` (fifteen paths). Exact CPU and proposed small-GPU execution hashes:

| File | Frozen CPU report SHA-256 | Proposed small-GPU SHA-256 |
|---|---|---|
| `src/image_correction/n4_preservation.py` | `f0c436725a6a626e60727b2486ca729fe0021bff4390423f054ab0d23598544e` | `2eee3335e5dfeef7455a9991f27b610ef64ff6ef2b831bbda1671f679f64cd58` |
| `src/image_correction/n4_pilot.py` | `a29641f3527722d046c07da48961f28dfaa4615d7311de6fda5ac00e0f50d846` | `5b932c723a4d190f7331b1dbb15d78f9981fafa9f710178db804679f1f482300` |
| `src/image_correction/bounded_drift_scoring.py` | `be08ee05be5f0207cabe4159d6a292b6a309bcb99b00a58921f6008fb56b751e` | `be08ee05be5f0207cabe4159d6a292b6a309bcb99b00a58921f6008fb56b751e` |
| `src/image_correction/bounded_drift_calibration.py` | `1c95d33d2900e499fc38ec724ef105f0c8eef5f64c4289423923376dfbb3f70b` | `1c95d33d2900e499fc38ec724ef105f0c8eef5f64c4289423923376dfbb3f70b` |
| `src/image_correction/bounded_drift_realdata.py` | `6a4545d1947decf155294c3906a41a4c409358864634f74f943c8e3e03cb8527` | `6a4545d1947decf155294c3906a41a4c409358864634f74f943c8e3e03cb8527` |
| `scripts/n4_preservation_pilot.py` | `f455262778ca1461cf049837e5fbc09b7662a370b077842b12bd3bb8d9133dfc` | `f455262778ca1461cf049837e5fbc09b7662a370b077842b12bd3bb8d9133dfc` |
| `tests/unit/test_n4_preservation.py` | `446631af3b279ca36886c349e56f189b0d920f0d9bf42ff85fe2a9ae90c97efc` | `80b684b0ba89a5cbce824cccaf878a2e35c780873555d272a3f7700f8f4546ac` |
| `configs/evaluation/r3-n4-archive-pilot.json` | `80851683dabd2e290924616498aa9a0e3533e28db947bd6a07c23620dff7cc61` | `67ed0648ee50dd687e8643dff35b8012edd6e58d9e1c275d3447aa65783d3215` |
| `src/image_correction/model_artifacts.py` | `c31c1a46c6fd227a3cc9ce8edcf8ffef0896c8696476d7353dde414b9581f890` | `c31c1a46c6fd227a3cc9ce8edcf8ffef0896c8696476d7353dde414b9581f890` |
| `src/image_correction/paths.py` | `d9bf32579a8c3895e83614d787e9388e2f5dec84a6fea91132fa307a38f34fdc` | `d9bf32579a8c3895e83614d787e9388e2f5dec84a6fea91132fa307a38f34fdc` |
| `requirements-n4-cpu.txt` | `45bd8cc1a20e5f41dc2934f1dea7f7cd0b120c69d090d14dadf82406d1dc28e2` | `45bd8cc1a20e5f41dc2934f1dea7f7cd0b120c69d090d14dadf82406d1dc28e2` |
| `scripts/n4_artifact_bootstrap.py` | `8df82a78ba6265672d64f3642e2466c630e7f0aa9c1b47bbd0f9e18089c86f09` | `6835f6a61468e8e13483311c708488f091f7f9f3bc07282b6a69fb0d85f2d779` |
| `configs/artifacts/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056.json` | `9166950bdeb6c8829af099ca06327e06cce0af871c64ec107b21f34ff952c92b` | `9166950bdeb6c8829af099ca06327e06cce0af871c64ec107b21f34ff952c92b` |
| `src/image_correction/n4_gpu.py` | `not in CPU closure` | `944d97d8deeff372e767a13b0948193bd64b968df96a74212d1fd2d2bd22099b` |
| `scripts/n4_gpu_comparison.py` | `not in CPU closure` | `b7bdb7c2f0210613197dbf5d41f87cf984c24f5120195b2ddaf7f51c52498271` |


Proposed small-GPU code-state SHA-256: `42f72ed1e5643d0e9e809238e88b9161e6b221f4ea1da2666029764a9f0b33b7` (SHA-256 of Python `json.dumps(closure, sort_keys=True).encode()`); actual closure is in the binding artifact. GPU profile file hash remains `a05c6e1b990e00d62da8315e271d47532f9b36f88067fec314772d7c60a4b6dd`; CPU profile is `80851683dabd2e290924616498aa9a0e3533e28db947bd6a07c23620dff7cc61`. Preregistration: `b71c024656f8de0032c040469b81060982670232a733bbf8b0e6264cc72e0885`; review: `6614e2ea6da17f0f5490f35e3892d0937821d05c5e2ba0cf0f259c586866954f`. Four archive inputs and all row hashes remain the exact values in the unchanged CPU freeze/binding artifact.

**Minimal honest proposal:** a fresh GPU-only continuation seal with a recorded release-fix deviation, the old CPU-primary identity and failed-GPU-report identity, and an explicit current GPU execution-code hash map. Retain the failed r3 seal/report/attempts. Preserve the inherited base_commit and use a fresh detached copy at 0e83fa6; record the reviewed implementation base separately. Adding this deviation/code map creates a distinct GPU freeze digest and distinct one-attempt identity for the PM-approved post-fix experiment; this is an explicit continuation, not erasure/retry of the old freeze. **No new CPU freeze or CPU pilot is needed or allowed.** Current runtime does not enforce the new manual code fields; PM must verify them immediately before execution and compare successful metrics closure afterward. This is an operator/manual binding, not a claim of new runtime-enforced seal validation. No binding-schema redesign is implemented here.

### P3 design note (proposal only)

The GPU seal inherits the CPU freeze base_commit, while run_pilot demands execution HEAD equal that base. The implementation was then committed at b8507fe and later HEAD 4eece4a, so honest current GPU runs require a detached 0e83fa6 copy with uncommitted execution bytes. This mixes archival data provenance with implementation identity and complicates review/reproducibility. Propose a versioned GPU continuation contract that keeps the immutable `primary_cpu_freeze_sha256` and CPU report/metrics-definition/input identities, but separately requires the **GPU execution commit and full pre-run code closure**. Validate both before any load, record effective implementation commit/closure in success and failure reports, and bind one-attempt identity to an explicitly authorized continuation plus code/profile/artifact identities and prior failed evidence. This would allow committed reviewed GPU code on its own HEAD without rebasing or rewriting CPU evidence. Define/validate schema and failure-report closure in a separate reviewed task; do not change it in this lifecycle fix.

### Exact PM GPU commands (proposal; none executed by implementer)

PM first reviews/authorizes the explicit GPU-only release-fix continuation and its manual binding. Use a **new** run copy; existing r3 failure, seals and both attempt markers remain untouched. This small-only command stops at any failure. No remaining variant is authorized by a successful CPU double or by preparing the seal. After a successful small GPU run, review allocated/reserved/free bytes, process exit, omissions and temperature before scheduling another separately sealed variant. Do not run variants in a loop.

```powershell
$project = 'D:/Project_github/Enhance_Diffusion_model_pipeline'
$sourceWt = "$project/.tmp/worktrees/r3-bounded-drift"
$gpuWt = "$project/.tmp/worktrees/r3-n4-gpu-releasefix"
$py = "$project/.venv/Scripts/python.exe"
if (Test-Path -LiteralPath $gpuWt) { throw 'New GPU copy must not already exist' }
git -C $project worktree add --detach $gpuWt 0e83fa6679d652d6f42373d9e86266979da200fe
if ($LASTEXITCODE -ne 0) { throw 'Detached run copy creation failed' }

$bindingRelative = '.tmp/calibration/r3p-n4-release-binding-20261008.json'
$binding = Get-Content -LiteralPath "$sourceWt/$bindingRelative" -Raw | ConvertFrom-Json
if ($binding.gpu_code_state_sha256 -ne '42f72ed1e5643d0e9e809238e88b9161e6b221f4ea1da2666029764a9f0b33b7') {
    throw 'Reviewed code binding differs'
}
$paths = @($binding.gpu_files_sha256.PSObject.Properties.Name) + @(
    'tasks/R3_N4_PREREGISTRATION_DRAFT.md',
    'tasks/R3_N4_PREREG_REVIEW_2_GEMINI.md',
    'configs/evaluation/r3-n4-gpu-small.json',
    '.tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json',
    '.tmp/calibration/r3p-n4-cpu-profile-20261008.json',
    $bindingRelative
)
foreach ($relative in $paths) {
    $destination = Join-Path $gpuWt $relative
    New-Item -ItemType Directory -Force (Split-Path -Parent $destination) | Out-Null
    Copy-Item -LiteralPath "$sourceWt/$relative" -Destination $destination -Force
}
Set-Location -LiteralPath $gpuWt
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$gpuWt/src"
$env:CUDA_VISIBLE_DEVICES = '0'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_HOME = "$gpuWt/.cache/huggingface"
$env:TORCH_HOME = "$gpuWt/.cache/torch"
$env:TEMP = "$gpuWt/.tmp/n4fix/temp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
if ((git rev-parse HEAD) -ne '0e83fa6679d652d6f42373d9e86266979da200fe') {
    throw 'Inherited execution base differs'
}
if ((Get-FileHash -LiteralPath .tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json -Algorithm SHA256).Hash.ToLowerInvariant() -ne 'bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7') {
    throw 'Original CPU freeze differs'
}
if ((Get-FileHash -LiteralPath .tmp/calibration/r3p-n4-cpu-profile-20261008.json -Algorithm SHA256).Hash.ToLowerInvariant() -ne '80851683dabd2e290924616498aa9a0e3533e28db947bd6a07c23620dff7cc61') {
    throw 'Original CPU profile differs'
}
$profile = 'configs/evaluation/r3-n4-gpu-small.json'
$profileSha = (Get-FileHash -LiteralPath $profile -Algorithm SHA256).Hash.ToLowerInvariant()
if ($profileSha -ne 'a05c6e1b990e00d62da8315e271d47532f9b36f88067fec314772d7c60a4b6dd') {
    throw 'GPU profile differs'
}
$seedSeal = '.tmp/calibration/r3p-n4-gpu-small-releasefix-seed-20261008.json'
$freeze = '.tmp/calibration/r3p-n4-gpu-small-releasefix-freeze-20261008.json'
& $py -B scripts/n4_gpu_comparison.py seal --code-root $gpuWt --primary-freeze .tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json --primary-freeze-sha256 bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7 --primary-profile .tmp/calibration/r3p-n4-cpu-profile-20261008.json --profile $profile --profile-sha256 $profileSha --output $seedSeal
if ($LASTEXITCODE -ne 0) { throw 'GPU seed seal refused; stop' }
# Create a separate final continuation seal; never rewrite either primary or seed.
@'
import hashlib, json
from pathlib import Path
import image_correction
from image_correction.n4_pilot import CODE_FILES
root = Path.cwd()
assert Path(image_correction.__file__).parent == root / 'src/image_correction'
binding = json.loads((root / '.tmp/calibration/r3p-n4-release-binding-20261008.json').read_bytes())
paths = (*CODE_FILES, 'configs/artifacts/dinov2-small-ed25f3a31f01632728cabb09d1542f84ab7b0056.json',
         'src/image_correction/n4_gpu.py', 'scripts/n4_gpu_comparison.py')
closure = {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in paths}
code_sha = hashlib.sha256(json.dumps(closure, sort_keys=True).encode()).hexdigest()
assert closure == binding['gpu_files_sha256']
assert code_sha == '42f72ed1e5643d0e9e809238e88b9161e6b221f4ea1da2666029764a9f0b33b7'
seal = json.loads((root / '.tmp/calibration/r3p-n4-gpu-small-releasefix-seed-20261008.json').read_bytes())
seal['gpu_code_files_sha256'] = closure
seal['gpu_code_state_sha256'] = code_sha
seal['release_fix_deviation'] = {
    'reason': 'Explicit post-r3 release-fix continuation; unchanged rows, metrics and CPU primary',
    'reviewed_implementation_base_commit': '4eece4aa90b21903d000a31c2de9c72916397a4c',
    'prior_failed_gpu_report_sha256': '5c91266a2b6e155754b2d2a868083b9fba1cf359eb481bfc7833cd64c546b3b4',
    'primary_cpu_report_sha256': '6a292bcfd7335055320245f02cf3fea2ce02f18817fa3b98b05d06c0cbee4ee3',
    'binding_class': 'PM manual pre-run check and successful post-run report check'
}
with (root / '.tmp/calibration/r3p-n4-gpu-small-releasefix-freeze-20261008.json').open('x', encoding='utf-8', newline='\n') as stream:
    stream.write(json.dumps(seal, indent=2, sort_keys=True, allow_nan=False) + '\n')
'@ | & $py -B -
if ($LASTEXITCODE -ne 0) { throw 'Manual code/deviation binding failed; stop' }
$freezeSha = (Get-FileHash -LiteralPath $freeze -Algorithm SHA256).Hash.ToLowerInvariant()
& $py -B scripts/n4_gpu_comparison.py run --project-root $project --code-root $gpuWt --freeze $freeze --freeze-sha256 $freezeSha --profile $profile --profile-sha256 $profileSha --driver-timeout-seconds 10 --output .tmp/calibration/r3p-n4-gpu-small-releasefix-report-20261008.json
if ($LASTEXITCODE -ne 0) { throw 'GPU release/run failed; preserve all evidence and STOP remaining variants' }
@'
import hashlib, json
from pathlib import Path
root = Path.cwd()
seal = json.loads((root / '.tmp/calibration/r3p-n4-gpu-small-releasefix-freeze-20261008.json').read_bytes())
report = json.loads((root / '.tmp/calibration/r3p-n4-gpu-small-releasefix-report-20261008.json').read_bytes())
assert report['allocator_returned_to_baseline'] is True
assert report['device_free_returned_to_baseline'] is True
assert report['status'] in {'diagnostics_only', 'completed_with_omissions'}
metrics_path = root / report['pilot_report']
assert hashlib.sha256(metrics_path.read_bytes()).hexdigest() == report['pilot_report_sha256']
metrics = json.loads(metrics_path.read_bytes())
assert metrics['code_files_sha256'] == seal['gpu_code_files_sha256']
assert metrics['code_state_sha256'] == seal['gpu_code_state_sha256']
assert metrics['base_commit'] == seal['base_commit']
assert seal['gpu_code_files_sha256'] == {
    p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in seal['gpu_code_files_sha256']
}
print(json.dumps({k: report[k] for k in ('status', 'vram_before', 'vram_peak', 'vram_after')}))
'@ | & $py -B -
if ($LASTEXITCODE -ne 0) { throw 'Post-run manual binding/release check failed; stop' }
nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader
# PM reviews process exit, temperature and report omissions; no next-variant invocation here.
```

The preparation/run commands deliberately keep the inherited base and frozen CPU bytes. The two new `gpu_code_*` fields and deviation are manual evidence: current runtime ignores them. If the PM requires runtime-enforced code binding before this GPU continuation, pause for the separate P3/schema task rather than claim the fields are enforced. The final GPU digest is computed from the actual new seal, never invented. Existing attempt files must not be removed, copied into the fresh run copy or reused to evade run-once checks.

### Checks, mutants and not_run

| Check | Actual result | Evidence under `.tmp/calibration/` |
|---|---|---|
| Initial N4 + affected N3 | 265 passed / 6 failed / 1 skipped; five stale tests assumed PM manifests remained incomplete, one new peak-interrupt test expected unavailable measurements | `r3p-n4-release-tests-first-20261008.log` |
| Second N4 + affected N3 | 270 passed / 1 failed / 1 skipped; workers had imported the transient incorrect peak-interrupt expectation before its correction. No result is claimed for that transient expectation | `r3p-n4-release-tests-second-20261008.log` |
| Final N4 + affected N3 | **271 passed, 1 skipped**, 46.89 s; symlink privilege unavailable on Windows. Existing metadata-refusal tests now use intentionally incomplete test-owned manifests, while production manifests remain unchanged | `r3p-n4-release-tests-20261008.log` |
| Focused check after mypy identifier correction | **8 passed**, 1.70 s; only release failure/interrupt-owner cases rerun | `r3p-n4-release-focused-20261008.log` |
| Ruff | Pass; one sweep on all three changed Python files | `r3p-n4-release-ruff-20261008.log` |
| Ruff format | Pass; two files reformatted, one unchanged; one invocation | `r3p-n4-release-format-20261008.log` |
| flake8 | Pass; one sweep on all three changed Python files | `r3p-n4-release-flake8-20261008.log` |
| mypy | Initial three diagnostics from reusing an except target outside its block; renamed the later iteration variable, then **pass on three files**. `MYPYPATH=<worktree>/src` | `r3p-n4-release-mypy-first-20261008.log`, `r3p-n4-release-mypy-20261008.log` |
| PM command syntax | PowerShell AST and two Python blocks parse; no preparation, seal, GPU invocation or network executed | `r3p-n4-release-pm-command-check-20261008.json` |
| Frozen CPU evidence | CPU freeze/report digests unchanged; all thirteen source-snapshot file hashes match original report | `r3p-n4-release-binding-20261008.json` |
| Diff / self-review | Diff whitespace passes; strict comparisons unchanged, no profile/dependency/editor/permission changes. Reviewed ownership, partial-load/failure/interruption, first-interrupt propagation, cache order, diagnostic naming, evidence class, binding caveat, configuration/literal rows and every scope item. AGENTS/CLAUDE unchanged and byte-identical | Scoped diff and this report |

The single author static sweep was followed only by the concrete mypy failure correction/rerun: `for _, error` became `for _, failure` to avoid Python's deleted exception-target rule. Ruff/format/flake8 were not redundantly repeated for that identifier-only change. The focused eight tests passed after it. Mutated targets below did not change in that correction, so their killed results were retained.

Actual environment and commands (PowerShell; each spawned Python also asserted the package import origin before pytest; script entrypoints assert it themselves):

```powershell
$wt = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift'
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$wt/src"
$env:MYPYPATH = "$wt/src"
$env:TEMP = "$wt/.tmp/n4fix/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$wt/.tmp/n4fix/hypothesis"
$env:RUFF_CACHE_DIR = "$wt/.tmp/n4fix/ruff"
$env:MYPY_CACHE_DIR = "$wt/.tmp/n4fix/mypy"
$origin = "import sys; from pathlib import Path; import image_correction; assert Path(image_correction.__file__).parent == Path(sys.argv[1]) / 'image_correction'; import pytest; sys.exit(pytest.main(sys.argv[2:]))"
& $py -B -c $origin "$wt/src" -o "pythonpath=$wt/src" -n 2 --basetemp="$wt/.tmp/n4fix/pytest" -p no:cacheprovider tests/unit/test_n4_preservation.py tests/unit/test_bounded_drift_scoring.py
& $py -B -c $origin "$wt/src" -o "pythonpath=$wt/src" -n 2 --basetemp="$wt/.tmp/n4fix/focused" -p no:cacheprovider tests/unit/test_n4_preservation.py::test_workspace_release_attempts_all_owners_double
$targets = @('src/image_correction/n4_preservation.py', 'src/image_correction/n4_gpu.py', 'tests/unit/test_n4_preservation.py')
& $py -B -m ruff format @targets
& $py -B -m ruff check @targets
& $py -B -m flake8 @targets
& $py -B -m mypy @targets
```

The checks were launched by `.tmp/n4fix/check.py` using `subprocess.run` with this explicit environment, working directory and absolute canonical interpreter; exact child argv is recorded in each log. Actual first/second/final tests used the same bounded targets but different source bytes; the final suite was not rerun after success. Mypy reran only after its concrete source correction. No install/pip mutation was performed; canonical Python and pip were verified through `sys.executable` and installed metadata.

Four targeted copied-source mutants, sequential with `-n 0`, worktree TEMP and separate basetemps. All children assert origin **in the copied source** and override pytest's configured pythonpath. `.tmp/calibration/r3p-n4-release-mutants-20261008.json` records exact replacements, argv, source/log digests and outcomes; manual log review confirmed regression failures rather than collection/setup errors:

| Mutant | Changed target | Focused tracked tests / observed kill |
|---|---|---|
| M1-omit-workspace-clear | Remove `clear()` from new helper | `test_close_releases_live_workspace_double`: 3 failures, strict baseline rejects held 32 MiB |
| M2-missing-api-pass | Return successfully when release hook absent | `test_close_workspace_failure_remains_strict_double`: 3 failures, missing/noncallable API yields wrong exception class; 2 persistent-residue cases still pass |
| M3-abandon-later-owners | Re-raise first caught cleanup error rather than attempt later owners | `test_workspace_release_attempts_all_owners_double`: 7 failures / 1 pass; expected owner order and named failures broken |
| M4-wrapper-cache-only | Replace wrapper's new helper call with `empty_cache()` | `test_gpu_finally_releases_workspace_double`: 16 failures; live workspace, missing hook or interrupts no longer receive required release handling |

Mutant command pattern was `& $py -B -c $origin <worktree>/.tmp/n4fix/mutant-source/src -o pythonpath=<same copied src> -n 0 --basetemp=<worktree>/.tmp/n4fix/<mutant-id> -p no:cacheprovider tests/unit/test_n4_preservation.py::<focused-test>`. The copy was restored between mutants; production source was never mutated. Unchanged old mutants were `not_run` per bounded mutation policy.

**not_run:** live GPU/model inference and all four GPU variants; active cuBLAS/cuBLASLt/cuDNN release, device-wide free-byte/context release, precision/quality/performance; upstream native C++ source retrieval (not shipped locally, network prohibited); CPU pilot repeat/new CPU freeze; held-out/threshold fitting/promotion; provider/editor/network/download/install calls; Linux/CI/full suite; independent fresh high-risk review (PM-owned separate assignment); actual PM preparation/seal/run commands; commit/push. This fix is CPU-verified implementation, **not a GPU release qualification**. Any residual on the PM run fails the unchanged check and stops the remaining variants.

### Exact paths for one commit (PM only)

```text
src/image_correction/n4_preservation.py
src/image_correction/n4_gpu.py
tests/unit/test_n4_preservation.py
tasks/R3_BOUNDED_DRIFT_TASK.md
```

No stage, commit or push was performed. Assignment branch `r3-bounded-drift-20261006`; HEAD remains `4eece4aa90b21903d000a31c2de9c72916397a4c`. Only these four tracked files changed, no untracked implementation/config change. Preserve/archive the small cited ignored reports; do not stage scratch, weights, CPU/GPU evidence, caches or unrelated files. Acceptance documentation/indexing and the separate P3 proposal remain PM-owned.

### Cleanup and handoff

Automatic approval review rejected the native recursive deletion of this assignment's verified owned root `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/n4fix` with reason **"blocked by policy"**. No workaround, alternate deletion tool or repeated attempt was used. `.tmp/calibration/r3p-n4-release-cleanup-20261008.json` records **2,422 files, 958 directories, 169,058,863 logical bytes, zero reparse points; zero bytes reclaimed**. That scratch remains for PM cleanup when policy permits. All agent-started test/static/mutant/research children have exited; no service or GPU process was started. Earlier scratch, canonical models, snapshots, secrets and all historical evidence were untouched.

- **Current status:** Fix implemented and CPU/static/mutant verified; GPU release qualification and independent review pending PM. No change to strict release checks, CPU primary, metric definitions or variant promotion.
- **What was already done:** Verified canonical runtime/API declarations/no-initialization behavior/default size; reproduced workspace residue with CPU doubles; fixed both release owners and interruption handling; updated stale pending-metadata tests with test-owned inputs; 271 passed/1 skipped plus focused eight; four killed mutants; static checks, binding/sibling/configuration audits, proposed PM commands and P3 note.
- **What the next agent must do:** PM arranges fresh high-risk review, reviews the native-source verification limit and explicit GPU-only continuation/manual binding, archives cited reports, then runs the small command once from the fresh detached copy. Require all unchanged release checks, review post-exit VRAM and cooldown before another separately bound variant. Clean `.tmp/n4fix` when permitted; PM alone commits the four paths. If exact native C++ or runtime-enforced binding is required first, resolve it separately without rewriting CPU evidence.
- **What must not be repeated:** CPU pilot/freeze/source-snapshot rewrite; existing failed GPU seal/attempt/report deletion; old unchanged mutants/full tests without a new concern; speculative workspace-size/backend/cache tuning; tolerance relaxation; threshold/model promotion; agent GPU/network/provider/secret/install activity; publication or deletion of non-owned data.


## N4 release fix 2

This section supersedes the fix-1 PM command, manual closure, and detached-uncommitted-copy proposal. It preserves every previous record. Assignment start was clean HEAD `e368bb86f1fa1b011f4792b5c3ee4854fcf51a4c`: the requested `e4031cc` plus the Claude review record. Both failed independent reviews were read. The cuBLAS clear remains unchanged in purpose/order.

### Task brief (instantiated AGENT_TASK_TEMPLATE.md)

- **Task name:** R3-N4 release fix 2.
- **Responsible role:** PM implementer.
- **Task difficulty and assigned model:** high-risk GPU lifecycle/evidence binding; GPT-6.1 Sol.
- **Reasoning effort and reason:** high; ownership/error precedence and immutable implementation identity.
- **Preloaded skills:** None; repository Python task.
- **Objective:** Fix all five merged defect classes and prepare a reviewable small-only PM run.
- **Current status:** REVIEWING; local CPU verification complete; fresh review and PM GPU acceptance pending.
- **What was already done:** Read instructions, entry docs, lessons, fix-1 handoff, both reviews, N4 callers/configuration/tests and installed source declarations. No new upstream/network lookup.
- **Scope and affected files:** Exact one-commit path list below.
- **Expected output:** Enforced continuation contract, strict warm-up/release, tracked regressions, four focused mutants, PM child script and this audit/handoff.
- **Acceptance criteria:** Reject modified/untracked/mismatched GPU implementation before project imports or compute; verify canonical predecessor bytes; zero allocator warm-up baseline; retain first interrupt/error and ordered cleanup failures; keep strict allocator/free-byte checks and nonzero failure results.
- **Constraints and security cautions:** Canonical .venv read-only; CPU only; no GPU/model load/download/provider/network/secret access; no commit/push; preserve original CPU freeze/report and failed GPU evidence. Worktree owns temporary data.
- **What must not be repeated:** No CPU freeze/pilot regeneration, failed-attempt reuse, source overlay into archival 0e83fa6, tolerance change or inference inside implementation tests.

### Configuration impact (completed before runtime edits)

N4PilotSettings in `src/image_correction/n4_preservation.py` and `configs/evaluation/r3-n4-gpu-{small,base,large,giant}.json` retain their selected device/dtype/variant/eager-attention/batch/threads/artifact/cache/geometry/package-version semantics. No new warm-up knob or hidden material default: tiny probe shapes are protocol/artifact-derived; pre/post allocated and reserved bytes must equal zero, and no model is loaded. New required seal/run implementation-commit binds HEAD, clean src/scripts/configs, and committed blob hashes for every package/script/config file. project-root selects the canonical predecessor root. The PM script requires project root, reviewed full commit, fresh project-local worktree, positive finite driver timeout and explicit visible GPU ID; its variant/attempt identity is the small-only task continuation. GPU profile hashes use committed LF bytes, while CPU profile/freeze/report keep their exact archival bytes. No service/provider/topology/concurrency/resource/metric quality or dependency profile is changed.

### Completion report

- **Work completed:** Fixed all five classes; source/API research, sibling sweeps, CPU regressions, four targeted mutants, static checks, command parsing and read-only canonical evidence verification.
- **Result and evidence:** Local implementation/CPU gates pass; this is not a GPU release PASS. Small evidence bundle: `.tmp/calibration/r3p-n4fix2-20261008/`. Frozen CPU/report/failure digests match the originals (`evidence-identity.json`, `real-preflight.json`).
- **Important changes and reasons:** Fixed library preamble precedes model loading; complete runtime-enforced committed GPU binding replaces the manual closure; CPU base_commit remains archival provenance; canonical predecessors become a mandatory pre-seal gate; primary exceptions and ordered cleanup failures survive constructor/close/pilot/wrapper boundaries; committed LF hashes remove checkout dependence; child PM script isolates environment/cwd and gates process memory after Python exit.
- **Problems, risks and remaining work:** Compiled native dispatch and shape-specific lazy CUDA modules are not visible in the wheel. Strict device-free acceptance can still refuse additional residency; it cannot be assumed successful from these tests. Fresh fix-2 review and one PM small GPU run remain pending. Concurrent hostile mutation of a running checkout and a hostile Git/Python installation are outside this isolated-clean-checkout contract; persistent mutations are checked before/after, not arbitrary transient swaps. No thresholds/model/quality promotion.

### Research evidence

[N063](../docs/note/N063-n4-gpu-release-continuation.md) records installed raw sources, API interfaces, version/inspection date and evidence limits. Torch 2.14.0+cu130 headers show lazy per-device/thread cuBLAS/cuBLASLt/cuDNN handle pooling until process exit and distinct workspace ownership. DINOv2 Transformers 5.17.0 uses patch Conv2d, Linear, LayerNorm and eager matmul/softmax/matmul. The warm-up exercises those operation families in the configured dtype on the calling thread, without loading artifacts; all tensor/workspace owners are removed and allocator zero is required before taking the baseline. The 38 MiB physical residency attribution remains a historical-number/source inference; actual dispatch and GPU release are not_run. This baseline cannot hide model-owned allocator memory because no model exists and any allocator residue fails. No post-model baseline calibration is allowed.

Canonical immutable records, read and verified again in this task:

- CPU freeze: `.tmp/calibration/r3p-n4-pilot-cpu-freeze-20261008.json`, `bdb921d9538eeb98c5086dda3548428ad589c999b9837f61b516b1be645ab2b7`.
- CPU profile archive: `.tmp/calibration/r3p-n4-cpu-profile-20261008.json`, `80851683dabd2e290924616498aa9a0e3533e28db947bd6a07c23620dff7cc61`.
- CPU report at canonical project `.tmp/worktrees/r3-bounded-drift/.tmp/calibration/r3p-n4-archive-pilot-report-20261008.json`, `6a292bcfd7335055320245f02cf3fea2ce02f18817fa3b98b05d06c0cbee4ee3`.
- Failed GPU report at canonical project `.tmp/worktrees/r3-n4-gpu/.tmp/calibration/r3p-n4-gpu-small-report-20261008-r3.json`, `5c91266a2b6e155754b2d2a868083b9fba1cf359eb481bfc7833cd64c546b3b4`.

Both predecessor report byte digests and canonical paths are enforced by seal_gpu, then recorded in the new seal/report. The CPU report must match the supplied primary freeze/device. The new reviewed_implementation_commit and gpu_execution.implementation_commit are the actual PM-supplied clean HEAD; never `4eece4a`. Archival `base_commit=0e83fa6679d652d6f42373d9e86266979da200fe` remains separate. GPU map hashes use committed blobs after comparing actual checkout bytes, including CRLF-to-LF text normalization; binary bytes must match exactly. The stdlib-only preflight runs before the first project import in both seal/run. run_pilot independently verifies the GPU map before prerequisites/decode/model load and postflight. Normal, setup-failure, interruption and pre-import-refusal reports retain execution identity; a dirty refusal records the expected seal map and any verified observed map, without claiming invalid bytes were verified.

### Configuration audit and retained literals

No retained literal is classified as defect. Strings naming schemas/fields/checks/owners/operations are protocol-bound. Error messages and path refusal/zero-memory/first-interrupt/create-only rules are safety-bound. The complete inventory for changed operational behavior follows; unrelated service/backend inventory categories have no changed setting because N4 is an isolated evaluator, not a new deployed service.

| Operational value or behavior | Validated configuration path/source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Warm-up dtype | N4PilotSettings.dtype | float16/float32 selected explicitly; CPU remains FP32 | Four unchanged GPU profiles | fix2_warmup_separates_library_handles_from_allocator, both dtypes | configurable |
| Selected DINO variant and width/heads | N4PilotSettings.model_variant; ARCHITECTURES | Approved artifact identity; derive dimensions | Small/base/large/giant profiles | Same warm-up test, all four variants; existing architecture rejection tests | configurable (variant); artifact-bound (dimensions) |
| Patch convolution geometry/3 channels | PATCH_PX and approved RGB artifact architecture | One 14x14 patch, configured width; no resize/model | Same profiles | Warm-up operation/shape/dtype double plus existing geometry tests | artifact-bound |
| Two synthetic tokens/one patch/zero tensor values | warmup_cuda protocol | Tiny probe only; no loaded model, autograd disabled | Documented N063 protocol; no user switch | fix2_warmup_cannot_hide_allocator_ownership | protocol-bound |
| Eager attention and model operation families | N4PilotSettings.attention_implementation | Only eager accepted; matmul/scale/softmax/matmul plus linear/conv/layernorm | Four unchanged GPU profiles | Warm-up family assertions; existing invalid-profile tests | configurable (selection); artifact-bound (operation algorithm) |
| Zero pre/post allocator baseline | warmup_cuda lifecycle invariant | allocated==reserved==0; clear before measurement | N063; no tolerance or disable | fix2_warmup_cannot_hide_allocator_ownership, pre allocated/reserved/post leak | safety-bound |
| Strict allocated/reserved/free-byte release | LocalMetrics.close; run_gpu | <= baseline allocator; >= baseline free bytes | Existing profiles unchanged | fix2_gpu_warmed_baseline_remains_strict, one-byte device/allocator residue; existing release faults | safety-bound |
| Model transfer, thread restore and owner order | LocalMetrics, run_pilot, run_gpu | Attempt every owner; primary and ordered errors; first interrupt wins; failed_release/nonzero | Existing cpu_threads and device fields | fix2_close_cross_scope_first_interrupt, constructor/pilot/wrapper cases, CLI result | safety-bound |
| Complete GPU execution identity | Required --implementation-commit; gpu_execution schema | Full 40-hex HEAD; clean src/scripts/configs including untracked/ignored; full package/scripts/config blob map | PM child command below; no source overlay | fix2_full_binding_refuses_class_attacks; real inverted-mask attack; pilot pre-prerequisite refusal; real dirty-tree refusal | configurable (commit input); protocol-bound (schema/tree selection) |
| Committed LF profile/blob basis | gpu_profile_bytes and execution_binding | Compare actual canonical text to committed blobs; binary exact; no archival normalization | Five committed evaluation JSON files; CPU archive separate | fix2_committed_hashes_are_checkout_eol_independent; GPU CRLF committed-digest test | protocol-bound |
| Predecessor canonical paths/digests and CPU archival base | PREDECESSORS; original freeze/report | Actual bytes match reviewed fixed full hashes; CPU freeze/device and failed_release identity | Four exact original paths above | fix2_predecessor_bytes_verified_before_seal; whitespace-only and missing attacks; pre-artifact gate | artifact-bound |
| Project/worktree/evidence directories | CLI roots; PM ProjectRoot/RunWorktree | Worktree root is Git top-level; containment/no links; direct project worktree; create-only evidence | Exact PM command; unchanged cache fields | binding safe-path checks; existing output containment/create-only tests; child parameter override | configurable (roots); safety-bound (containment/create-only); artifact-bound (this named attempt) |
| Driver deadline | --driver-timeout-seconds; PM DriverTimeoutSeconds | Positive finite, no new hidden upper/lower resource default | Exact command uses 10 s | Existing driver deadline rejection; non-default 0.7 s and child override | configurable |
| Visible GPU | PM VisibleGpuId -> CUDA_VISIBLE_DEVICES | Explicit nonnegative ID; evaluator requires exactly one visible device | Exact command selects ID 0, small only | Child parameter override ID 3 and script-use assertion; existing two-device refusal | configurable |
| Offline/cache/temp isolation | PM child script and existing settings | Required child -NoProfile -File; worktree .tmp/.cache, no caller env/cwd changes | Exact command below | Header-only native child override; PowerShell AST; full script/GPU not_run | configurable (paths); safety-bound (offline/child isolation) |
| Post-exit process-memory gate | PM nvidia-smi pid,used_memory query | Python exited; query failure, nonzero/N/A memory refuses; output printed even on run failure | Small-only script | Tracked command-order/refusal assertions and AST; physical measurement not_run | safety-bound |
| Dummy handles/workspaces, mutations and attack pixels | Labelled test fixtures only | No CUDA/model/native provider call | No production profile change | Historical 38/32 MiB independently modelled; 1->15 pixel attack | test-only |

The warm-up's tiny F.linear/F.conv2d/F.layer_norm/F.softmax calls use the installed signatures; probe-only numerical defaults are protocol-bound and do not change model results or the selected inference profile. No deployment choice is hidden in them. Existing model/provider/artifact/cache/device/thread/batch/geometry/resource/package/version fields continue to be validated and honored. No retry/fallback, service concurrency, warm pool or model-selection default is introduced.

### Sibling sweeps and invariants

| Class | Sweep/result |
|---|---|
| CUDA ownership | Constructor partial load/transfer/eval; extract tensor locals; CPU-only MS; model CPU/delete; threads; helper gc/sync/workspace/empty; peak and measurements. Every release step is attempted, including after interrupts. No additional N4 GPU owner found. |
| Exception precedence | Primary body error, model move, thread restore, constructor close, pilot close, warm-up cleanup, wrapper peak/release/measurement/postflight all retain ordered diagnostics. Wrapper writes first error and interrupt separately and returns nonzero for release failure. Successful close remains idempotent; failed close is never reused as release proof. |
| Executable identity | Every package file, every script and config blob is bound; clean assertion also covers all src. masking.py and all seventeen review-listed omitted modules are included without maintaining an import allowlist. CPU retains its archival manual closure only; it no longer defines GPU execution. |
| Ancestors | CPU freeze/profile exact archived bytes; both canonical predecessor report bytes verified before sealing; immutable data/input/row bindings retained; no old attempt reuse. |
| Checkout/platform | Canonical committed LF GPU hashes work across CRLF/LF; CPU archived bytes stay exact. Windows PM script is a child; ordinary Python binding/cleanup paths are platform-neutral. Linux/live GPU remain not_run. |
| Security | Never inspected .secrets or credentials; hashing src/image_correction/secrets.py is repository code only. No network/install/provider/model/GPU operation. Only reviewer-owned scratch is removable. |

### Actual checks, regressions and mutants

All pytest invocations used canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B`, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, CUDA_VISIBLE_DEVICES=-1, forward-slash worktree PYTHONPATH and `-o pythonpath`, `-n 2`, `-p no:cacheprovider`; basetemp and TEMP/TMP were under worktree `.tmp/n4fix2/`. Import origin was asserted in the tracked suite and in every copied-source child. No GPU tensor/model inference was performed. Each exact mutant/baseline argv is retained in the JSON evidence.

```powershell
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -m pytest tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src --basetemp=.tmp/n4fix2/base-third -p no:cacheprovider -q
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -m pytest tests/unit/test_n4_preservation.py -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src --basetemp=.tmp/n4fix2/base-complete -p no:cacheprovider -q
```

| Check | Actual result | Evidence file in retained bundle |
|---|---|---|
| First/second local N4 passes | 12 then 3 failures: error wrapping/cause/type compatibility and stale missing-hook expectations; corrected to preserve primary/cause and still measure after release failure | first.log, second.log |
| N4 + scope suite | 266 passed (203 N4 + 63 evidence-scope), 54.58 s | third.log |
| Later full N4 | 211 passed, 12.48 s | complete-tests.log |
| Added/strengthened predecessor and CRLF cases | 9 passed, 1.95 s | correction-tests.log |
| Complete map/real decoder attack/EOL/preimport cases | 8 passed; copied validator demonstrates 1->15 selected pixels and binding refuses | mask-tests.log, mask-correction.log |
| PM script/parameter override | 2 passed, header-only child PowerShell; no Git mutation or GPU command. GPU ID 3/timeout 0.7 are honored as params | pm-params.log |
| Old fix-1 runtime baseline | 16 selected regressions fail on the actual three runtime modules from 1b76258. New stdlib binding module retained only for test collection; absent new seams allowed only in copied fixtures; old runtime unchanged. Missing warm-up API is explicit; old pilot ignores binding, old CRLF read fails, old scopes lose interrupts. New binding/predecessor/PM protocol did not exist in fix 1 | fix1-baseline.json/log |
| Ruff/format/flake8/mypy | One complete sweep of six changed Python files; formatter ran once on that complete scope. Initial lint/type diagnostics corrected; subsequent checks were restricted to corrections/new tests, with one extra test-file format after added attacks. Final corrected scopes pass. MYPYPATH is forward-slash worktree/src; caches local. No unrelated static sweep | ruff.log, format.log, flake8.log, mypy.log; *correction*, *final*, late-*, attack-*, test-* logs |
| PM command parse | Native PowerShell AST: zero errors; embedded postcheck is valid Python exercised by inspection/compilation constraints, no full PM invocation | command-check.json (zero PowerShell errors and parsed embedded Python); tracked script |
| Real binding/ancestors | Current dirty implementation refuses. Both canonical reports pass the actual byte/identity gate; no source/reports rewritten | real-preflight.json, evidence-identity.json |
| Diff/self-review | Changed paths inspected; diff check passes; no model/secret inclusion, AGENTS/CLAUDE rules unchanged | final record below |

Four targeted mutants, each only its focused tests (at most two workers), copied-source origins asserted:

| Mutant | Change / expected failure | Result |
|---|---|---|
| M1 | Disable post-warm-up zero allocator ownership; retained allocator leak must refuse | Killed |
| M2 | Disable checkout/blob comparison; inverted mask must refuse | Killed |
| M3 | Disable predecessor byte digest; whitespace-only byte mutation must refuse | Killed after strengthening test; initial survivor disclosed |
| M4 | Drop pilot primary exception; later release error must not replace first KeyboardInterrupt | Killed; actual later N4ReleaseError is the intended regression failure |

`mutants.json` contains exact changes/argv/results. The first harness attempt did not create basetemp's parent and all four runs exited 3 before tests; these are setup failures, not kills. After correcting owned harness setup M1/M2/M4 were killed; M3 initially survived because another identity predicate rejected the fixtures. The stronger byte-only cases kill it. Old unchanged mutants, full suite, Linux/CI, live GPU/model/download/provider/network, after-exit nvidia-smi, other variants, quality/performance and threshold qualification are **not_run**, with no authorization/hardware claim from CPU doubles. No new independent fix-2 review was run; PM owns that gate.

### Exact PM GPU command: small only, after one reviewed fix commit

Do not execute until PM has reviewed and committed exactly the paths below into one fix commit. The inline HEAD is then that full reviewed fix commit (unknown now because this task forbids committing). `n4_gpu_release_fix2.ps1` creates a **new clean detached worktree at that commit**, copies only the immutable CPU freeze/profile data, seals via canonical predecessor checks, and runs small once. It never overlays source, reuses attempts or loops variants. Run the child script exactly as follows; Tee-Object retains the PM process-exit command output including the no-process-memory gate. The output log path must be unused.

```powershell
powershell.exe -NoProfile -File D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/scripts/n4_gpu_release_fix2.ps1 -ProjectRoot D:/Project_github/Enhance_Diffusion_model_pipeline -ImplementationCommit (git -C D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift rev-parse HEAD) -RunWorktree D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-n4-gpu-releasefix2 -DriverTimeoutSeconds 10 -VisibleGpuId 0 2>&1 | Tee-Object -FilePath D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/calibration/r3p-n4fix2-pm-command-output-20261008.log
```

The new run owns `.tmp/calibration/r3p-n4-gpu-small-releasefix2-freeze-20261008.json`, `...-report-20261008.json`, `...-report-20261008.metrics.json` and its digest-named attempt files. PM must inspect warm-up pre/post (post allocated/reserved zero), strict before/after allocated/reserved/free bytes, actual implementation/map, ancestor records, process-exit memory, omissions and temperature. A release failure or unmeasurable process memory stops the experiment and preserves all evidence. Do not infer authorization for another variant from a successful small result.

### Exact paths for one commit (PM only; no commit/push performed)

```text
docs/README.md
docs/note/README.md
docs/note/N063-n4-gpu-release-continuation.md
implementation-notes.md
scripts/n4_gpu_comparison.py
scripts/n4_gpu_release_fix2.ps1
src/image_correction/n4_binding.py
src/image_correction/n4_gpu.py
src/image_correction/n4_pilot.py
src/image_correction/n4_preservation.py
tasks/IMPLEMENTATION_PLAN.md
tasks/LESSONS_LEARNED.md
tasks/PROJECT_CONTEXT.md
tasks/R3_BOUNDED_DRIFT_TASK.md
tasks/STATUS.md
tests/unit/test_n4_preservation.py
```

Evidence bundle under .tmp/calibration is intentionally untracked; no model/CPU freeze/report/failure artifact belongs in the commit. AGENTS.md/CLAUDE.md have no rules change and must remain byte-identical.

### Handoff

- **Current status:** REVIEWING. Local implementation/CPU/static/mutation checks complete; fresh review and strict PM live acceptance remain pending. No commit/push.
- **What was already done:** Fixed all merged classes, verified canonical evidence, sampled installed sources, reproduced actual mask inversion, checked cross-scope interrupts, killed four mutants and prepared child small-only PM script.
- **What the next agent must do:** Independently review this fix; PM commits the exact sixteen paths with the configured user identity, then runs the printed child command from the reviewed clean commit. Preserve/report any strict baseline or post-exit failure rather than widening criteria. Review omissions/temperature before any separate variant decision.
- **What must not be repeated:** Never regenerate/rewrite/delete CPU freeze/profile/report or failed GPU evidence; never reuse existing attempts, overlay changed source onto archival HEAD, relax allocator/free checks, inspect secrets, run other variants or treat CPU doubles as live qualification. Do not replay unchanged old mutants or unrelated broad tests.


Final Git/self-review: branch `r3-bounded-drift-20261006`, HEAD `e368bb86f1fa1b011f4792b5c3ee4854fcf51a4c` unchanged. Exactly the sixteen listed paths are modified/new; no staged or unrelated change, commit or push. AGENTS/CLAUDE bytes match. Final diff check passes. PM parent containment now refuses links/junctions before Git creates a worktree.

Scratch cleanup: execution policy rejected the verified recursive PowerShell deletion command before execution. No alternative deletion or escalation was attempted. `.tmp/n4fix2/` remains: 180,239,831 bytes (171.89 MiB), 7,270 files, zero bytes reclaimed. A subsequent read-only no-reparse inventory verified this exact owned path; see `cleanup.json`. Only this scratch may be removed by PM later; keep all original calibration evidence and the cited small report bundle.

Final format verification: `ruff format --check` on all six changed Python files reports **6 files already formatted**, retained as `format-final-check.log`.

## N4 GPU variants

### Task brief (copied from tasks/AGENT_TASK_TEMPLATE.md)

- **Task name:** N4 GPU variants (PM decisions 174, 175a; round-2 triage).
- **Responsible role:** Implementer, returning a reviewable delta to the PM.
- **Task difficulty and assigned model:** GPT-6.1 Sol, high effort as requested; no independent model-setting verifier available.
- **Reasoning effort and reason:** High; startup binding, evidence publication and GPU resource admission.
- **Preloaded skills:** None; local source inspection, no network.
- **Objective:** Isolated, bound Python launch; create-new PM log; retained setup-failure evidence; one variant per invocation; pinned acquisition before seal; pre-load resource refusal.
- **Current status:** REVIEWING; CPU implementation complete, PM live acceptance pending.
- **What was already done:** Read both round-2 reviews, Fix 2 handoff, source, profiles and manifests. PM reports small Fix 2 live release success; this task does not repeat that run.
- **Scope and affected files:** N4 scripts/binding/GPU wrapper, a GPU resource config, tracked N4 regressions and this task file. PM-owned live files remain untouched.
- **Expected output:** CPU-tested delta, audit, 3-5 focused mutants and four separate PM commands.
- **Acceptance criteria:** F2/R1/M3 regressions; isolated startup/hash mismatch refusal before project imports; variant validation; strict release/predecessor/HEAD/clean-tree/post-exit gates retained.
- **Constraints and security cautions:** No GPU, model load, downloads, provider/network calls, dependency changes, secrets inspection, commit or push. Canonical venv read-only; worktree-owned scratch only.
- **What must not be repeated:** Old mutants/review rounds, archival evidence generation, baseline relaxation or variant loops.

### Configuration impact (completed before runtime edits)

The PowerShell parameter schema adds required `Variant` (small/base/large/giant), `OutputLog`, artifact lock wait/age and explicit `AllowDownload`; existing project/code roots, commit, driver deadline and visible GPU remain explicit. The PM log and setup-failure report are project-contained, create-new evidence. Run worktree names identify the selected variant; evidence names derive from that variant inside the new worktree. HF online is scoped to the optional pinned artifact bootstrap and restored offline before seal/run. All caches/temp remain project-local. `N4PilotSettings` and the four existing `configs/evaluation/r3-n4-gpu-*.json` retain their metric/dtype/batch/geometry values and pinned manifests. A separate validated `configs/evaluation/r3-n4-gpu-resources.json` supplies per-variant allowed dtype, maximum batch/long side and conservative workspace-byte budget; its exact validated content is sealed and rechecked before loading. No provider, worker pool, retries, metric, generation, seed or service lifecycle is added. Existing one-visible-device, model-free warm-up and strict release lifecycle remain unchanged. Python `-I -B`, stdlib-only bootstrap and Git-blob checks are safety-bound admission; venv .pth name/hash and CUDA environment are provenance, not sandbox guarantees.

### Implementation plan (task-local; PM live plan is out of scope)

1. Add an isolated stdlib launcher that verifies itself, both Python entrypoints, the verifier and executing PS1 against bound Git blobs before any project import; then insert only this worktree src, run complete binding and assert package origin.
2. Generalize the child PS1 to one validated variant; create its log before child work, stream stdout/stderr into the owned handle, preserve run exit status, retain worktrees and create setup-failure reports.
3. Bootstrap the selected pinned artifact closure with explicit PM download authorization, then offline seal/run and existing strict post-exit/binding/release checks.
4. Validate and bind resource config; refuse incompatible giant dtype/batch/geometry or insufficient warmed free memory before invoking the pilot/model loader.
5. Track regressions and sibling sweeps, run bounded CPU/static checks and 3-5 changed-path mutants, record evidence/not_run/commands, clean only owned scratch.

### Completion report

- **Work completed:** Generalized the existing PS1 to one required variant per invocation; isolated and bound launch for acquisition, seal, run and final verification; create-new streaming PM log; create-new failure report and retained worktree; resource admission before the pilot/model loader; tracked F2/R1/M3 and launch/configuration regressions.
- **Result and evidence:** 308 N4/evidence-scope tests passed, plus three late cases (two new and one adjusted provenance case) and ten configuration cases (nine new cases and one strengthened case). **319 distinct tests passed across these scoped runs**, not a claimed single 319-test run. Four targeted mutants killed. Evidence: `.tmp/calibration/n4var-evidence/` (small untracked logs/JSON only). GPU live remains PM-owned.
- **Important changes and reasons:** The launcher checks both entrypoints, itself, the verifier and the executing PS1 against Git blob SHA-256 before executing the worktree verifier or importing a project module. It then checks the complete execution binding, inserts the selected worktree src, and asserts package origin. PS1 stores its PM log with `FileMode.CreateNew` before any child work; stdout/stderr are streamed through the same open UTF-8 handle. The run code is saved before the driver query changes LASTEXITCODE and returned even when a later gate fails. Setup, bootstrap and seal failures retain their worktree and a sibling `<OutputLog>.failure.json`; run/postflight failures receive their own truthful status, with model loading unknown rather than falsely denied. Online HF is enabled only with `-AllowDownload` around the pinned bootstrap, and restored offline in `finally` before seal/run. Artifact bootstrap binds the selected profile's manifest digest and existing verification checks every file's size/SHA-256.
- **Problems, risks and remaining work:** Same-user adversarial .pth/sitecustomize, compromised Python/dependencies/Git or pre-execution PS1 replacement remain outside accidental-drift binding. PM ruling is **PM decision pending user review**, not an approved hostile-code sandbox.

### Configuration audit

Tests below are in `tests/unit/test_n4_preservation.py`; names abbreviate the `test_n4var_` prefix. The resource schema is `GpuResourcePolicy` in `n4_gpu.py`, required/strict/frozen with forbidden extras and positive integer limits. Each resource field is supplied in the committed config, never a hidden source default. `resource_config_nondefault_overrides` covers all four variants with dtype float32, batch 3, long side 532 and workspace 123456, and invalid zero; these are labelled configuration tests, not supported live profiles. Existing mathematical/metric definitions, package pins, model manifests and four compute profiles are unchanged.

| Changed value or behavior | Configuration path / validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| Variant selection | PS1 `Variant`; exact lowercase enum; selected profile identity must match | Four PM commands below | `pm_variant_validation`, four accepted plus all/uppercase/unknown refused | configurable |
| Project root | PS1 `ProjectRoot`; normalized containment and ancestor reparse refusal | PM commands | `pm_parameters_override_in_child_shell` (Fix 2), `pm_invalid_paths_and_timeouts_refuse_before_child` | configurable |
| Run worktree | PS1 `RunWorktree`; direct project-local worktree, selected variant suffix, new directory | Per-variant PM paths | `pm_setup_failure_retains_worktree_and_report`, invalid suffix | configurable |
| Bound commit | PS1 `ImplementationCommit`; full lowercase 40-hex; launcher blobs plus complete HEAD/clean binding | One reviewed commit for all four | launch mismatch cases, existing Fix 2 commit/map/dirty/ignored-file cases | configurable |
| Output log | PS1 `OutputLog`; project `.tmp`, no reparse; CreateNew before child work | Per-variant PM paths | `pm_existing_log_refused_without_overwrite`, outside path refusal, streaming cases | configurable |
| Setup/run failure evidence | Derived `<OutputLog>.failure.json`; CreateNew, same containment; retain worktree | PS1 failure schema | `pm_setup_failure_retains_worktree_and_report`, streaming run/post-exit failures | safety-bound |
| Driver deadline | PS1 `DriverTimeoutSeconds`; positive finite; forwarded to `run_gpu` existing finite check | 10 seconds in PM commands | Fix 2 parameter override 0.7; invalid zero and streaming cases | configurable |
| GPU visibility | PS1 `VisibleGpuId`; nonnegative integer; existing exactly-one-visible-device gate | ID 0 in PM commands | Fix 2 parameter override 3 and existing two-device refusal | configurable |
| Artifact lock wait | PS1 `ArtifactLockTimeoutSeconds`; positive finite, forwarded to bootstrap | 30 seconds in PM commands | Existing `bootstrap_policy_and_lock_overrides` 0.5; header/streaming 0.4; invalid zero | configurable |
| Artifact lock age | PS1 `ArtifactStaleLockSeconds`; positive finite, forwarded to bootstrap | 7200 seconds in PM commands | Existing bootstrap override 75; header/streaming 1.2; invalid zero | configurable |
| Download authorization | PS1 `AllowDownload`; absent refuses acquisition, explicit switch only during bootstrap | Explicit in PM commands; omit for verify-only | Existing download policy tests and `pm_streams_output_preserves_run_exit_and_offline_scope` | configurable |
| Manifest digest | Bootstrap `--manifest-sha256`; selected GPU profile digest, strict `_read` comparison before ensure | Four unchanged GPU profiles/manifests | `bootstrap_manifest_digest_refuses_before_acquisition`, all four pinned-manifest resource cases | artifact-bound |
| small dtype | `resources.small.dtype`; required float16/float32 enum and settings equality | float16 | Four-variant non-default override / baseline admission | configurable |
| small max batch | `resources.small.max_batch_size`; positive int and requested batch cap | 2 | Same override; synthetic batch-2 wrapper fixture | configurable |
| small max long side | `resources.small.max_input_long_side`; positive int and global/tile cap | 518 | Same override | configurable |
| small workspace per batch | `resources.small.workspace_bytes_per_batch`; positive int, added to pinned file size and scaled by requested batch | 536870912 bytes | Same override, one-byte-short boundary, Hypothesis nonpositive refusal | configurable |
| base dtype | `resources.base.dtype`; enum and equality | float16 | Four-variant non-default override / baseline admission | configurable |
| base max batch | `resources.base.max_batch_size`; positive int and cap | 1 | Same override | configurable |
| base max long side | `resources.base.max_input_long_side`; positive int and cap | 518 | Same override | configurable |
| base workspace per batch | `resources.base.workspace_bytes_per_batch`; positive int and budget arithmetic | 805306368 bytes | Same override, one-byte-short boundary | configurable |
| large dtype | `resources.large.dtype`; enum and equality | float16 | Four-variant non-default override / baseline admission | configurable |
| large max batch | `resources.large.max_batch_size`; positive int and cap | 1 | Same override | configurable |
| large max long side | `resources.large.max_input_long_side`; positive int and cap | 518 | Same override | configurable |
| large workspace per batch | `resources.large.workspace_bytes_per_batch`; positive int and budget arithmetic | 1073741824 bytes | Same override, one-byte-short boundary | configurable |
| giant dtype | `resources.giant.dtype`; enum and equality | float16 | Non-default override, `giant_profile_refuses_incompatible_compute` float32 refused by production profile | configurable |
| giant max batch | `resources.giant.max_batch_size`; positive int and cap | 1 | Non-default override, production batch 2 refused | configurable |
| giant max long side | `resources.giant.max_input_long_side`; positive int and cap | 518 | Non-default override, production 532 refused | configurable |
| giant workspace per batch | `resources.giant.workspace_bytes_per_batch`; positive int and budget arithmetic | 2147483648 bytes | Non-default override, one-byte-short refusal, `giant_insufficient_memory_refuses_before_pilot` | configurable |
| Resource seal | Selected validated resource dictionary in freeze; exact recheck before torch | `r3-n4-gpu-resources.json`, selected key | `resource_seal_mismatch_refuses_before_torch`; no fallback | protocol-bound |
| Weight-size admission | Immutable manifest `model.safetensors.size_bytes`; entire file size conservatively reserved | Four pinned manifests | `resource_admission_pinned_variant_and_boundary`, before-pilot refusal | artifact-bound |
| Isolated Python startup | PS1 `-I -B`; stdlib launcher refuses nonisolated, final report verifier requires recorded isolated launch | Launcher dispatch only | `requires_isolated_flag`, real isolated children and planted src/scripts startup hooks | safety-bound |
| Admission closure / LF normalization | Five named paths; SHA-256 of Git blobs; checked files reject links/reparse | `n4_isolated_launch.py` | Four launch-byte mismatches and separate executing PS1 mismatch; existing CRLF binding test | protocol-bound |
| venv .pth provenance | Names/hash only from canonical interpreter `sysconfig.purelib`; no hook execution by this collector | GPU and pre-import failure report startup field; PM launcher log | `startup_provenance_is_allowlisted`; real child isolated flag | protocol-bound |
| CUDA environment provenance | CUDA_/PYTORCH_CUDA_/TORCH_CUDA_ prefixes plus CUBLAS_WORKSPACE_CONFIG/NVIDIA_VISIBLE_DEVICES; other variables excluded | Same report/log field | Same allowlist test with non-default CUDA values and unrelated value exclusion | protocol-bound |
| HF home | PS1 derives `<run worktree>/.cache/huggingface` | Per-variant new worktree | Streaming scope test, source sweep; actual downloader scope inspected | protocol-bound |
| HF hub cache | PS1 derives `<run worktree>/.cache/huggingface/hub` | Same | Same; actual downloader overrides download cache to project `.cache/models/<manifest digest>` | protocol-bound |
| HF Xet cache | PS1 derives `<run worktree>/.cache/huggingface/xet` | Same | Same; actual scoped downloader inspected | protocol-bound |
| Torch cache | PS1 derives `<run worktree>/.cache/torch` | Same | Source sweep; existing local-only loader has explicit cache_dir | protocol-bound |
| TEMP/TMP | PS1 derives `<run worktree>/.tmp/n4var/temp`; tests own this worktree's `.tmp/n4var` | Same | Streaming child environment and project-root/containment tests | protocol-bound |
| Freeze/report/metrics output names | Per-variant prefix in fresh worktree `.tmp/calibration`; existing create-only run/attempt protocol | PM output table below | Existing wrapper immutability/attempt cases; log duplicate refusal | protocol-bound |
| Strict lifecycle / postflight | Model-free warm-up, unchanged zero allocator and byte-strict free check, postflight even on setup error, post-exit process query | Existing GPU profiles and wrapper | Existing warm-up/release/interrupt cases; `failure_path_postflight_drift_is_recorded`; streaming post-exit gates | safety-bound |

Literal sweep: all new operational numbers live in the resource config or explicit CLI examples. Regex length 40, dispatch/admission path sets, schema/status/key names, LF normalization, failure suffix, stdout protocol and arithmetic identities are protocol-bound. Reparse mask 0x400, isolation, strict zero/no-process-memory, positive limits, no overwrite and all-owner postflight are safety-bound. Model file name and pinned weight bytes are artifact-bound. Synthetic commits/bytes, test paths, driver outputs and marker strings are test-only. No retained literal is classified `defect`; no setting is silently ignored. No change to model family/provider/format, metric geometry/steps/guidance/strength/seed, dependency versions, workers/concurrency, RAM budget or retries; this remains the existing one-model evaluator, not a new deployment service.

### Research evidence, giant feasibility and residual

No web/network call or import of a real model was used. Verified current canonical interpreter metadata: Python 3.12.10, pip 25.0.1, torch 2.14.0+cu130, Transformers 5.17.0, huggingface-hub 1.32.0, NumPy 2.5.3, Pillow 12.3.0, pytorch-msssim 1.0.0, Pydantic 2.13.5; tool versions and asserted package origin are in `versions.json`. Existing N063 installed-source findings were rechecked against the selected local files, not promoted to live inference evidence. Inspected `model_artifacts.py` downloader/bootstrap/verify: pinned repo/revision/file bytes, anonymous policy, size/SHA verification, project-local staging/cache and lock timing are the real implementation used. Installed `huggingface_hub/file_download.py:828-874` exposes `hf_hub_download(repo_id, filename, revision, cache_dir, token, local_files_only, ...)` and string path return for normal acquisition. No new HF API or invented parameter is introduced. Existing `LocalMetrics` uses the selected Transformers `Dinov2Model.from_pretrained`, explicit dtype, local_files_only, safetensors, eager attention and project cache; installed DINO config source confirms the architecture fields used in prior qualification. This task changes admission, not that loader API or lifecycle.

The giant production profile remains float16, batch 1, global long side 518, eager attention. Admission reserves the **entire pinned on-disk weight size 4,546,005,432 bytes**, without inferring tensor dtype from file names or assuming a memory saving from conversion, plus **2,147,483,648 configured workspace bytes**, yielding **6,693,489,080 free bytes required** after model-free warm-up. That is below an 8 GiB device's total; actual warmed free bytes must independently meet the requirement. Any incompatible dtype/batch/geometry, stale resource seal or one-byte budget shortfall refuses before `run_pilot`/model loading. The reserve is conservative planning, not a proven upper bound on every runtime allocation: `peak_fit_verified:false` is recorded. Real giant peak/8 GB fit/host RAM/load behavior remain **not_run**. OOM still terminates the existing invocation without model/dtype/batch fallback.

PM F1 ruling retained verbatim in substance: accidental drift in a clean Git-created detached worktree is the boundary; same-user hostile code execution is residual, **PM decision pending user review**. `-I` prevents PYTHONPATH, user site, cwd and script-dir startup precedence, but **does not disable installed venv .pth/sitecustomize** (`-S` is not used). Those hooks execute before this stdlib bootstrap and could tamper with it/Git/subprocess results; recording their names/hashes is provenance, not authority. The PS1 and launcher also begin executing before they hash their own checkout bytes. A same-user replacement of those files, interpreter, dependencies or Git, or concurrent swap, is not resisted by a separately trusted launcher. We did not build or claim that redesign. Ordinary edited verifier/entrypoint/PS1 bytes are refused before worktree verifier/project import, and planted src/script-dir startup hooks never execute in the isolated child. Direct manual `python -B scripts/n4_gpu_comparison.py` is not this supported PM launch boundary.

### Sweeps and checks

Reused the round-2 attack catalogues and PM triage; no third review round or new agent delegation. Swept both Python entrypoints, executing and checked-out PS1, verifier, complete src/scripts/configs binding, ignored/untracked additions, Git HEAD/map, CRLF, archival predecessor byte checks, all four variants, optional downloads, project paths, zero timeouts, stdout/stderr, run/driver exit codes, N/A process-memory output, setup/failure retention, strict allocator/free baselines and first-interrupt cleanup. Existing tests remain active; the new wrapper failure test reaches postflight despite a pre-model `_torch` failure. API/type/configuration/security/failure/documentation/cleanup self-review completed in this scope. PM live files, existing reports, models and credentials were not edited/read/copied by this task; model **manifests/configs** were read normally.

Evidence logs are create-new under `.tmp/calibration/n4var-evidence/`. Actual commands use canonical Python; `.tmp/n4var/run_checks.py` asserts interpreter/source origin/no-user-site/bytecode flags and supplies project-local TEMP/TMP/Hypothesis/CUDA-disabled settings to children. The helper is owned scratch; cleanup was attempted and rejected by automatic command review as recorded below. No package installation.

```powershell
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src'
$env:MYPYPATH = $env:PYTHONPATH
$env:TEMP = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/n4var/temp'
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/n4var/hypothesis'
# Complete N4 and affected scope run, retained as tests.log:
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/n4var/run_checks.py tests -m pytest tests/unit/test_n4_preservation.py tests/unit/test_evidence_hash_scopes.py -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src --basetemp=.tmp/n4var/pytest-complete -p no:cacheprovider
# Two new launch/acquisition cases plus corrected provenance fixture, late-tests.log:
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/n4var/run_checks.py late-tests -m pytest tests/unit/test_n4_preservation.py -k 'executing_powershell_path_hash_is_checked or bootstrap_manifest_digest_refuses_before_acquisition or startup_provenance_is_allowlisted' -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src --basetemp=.tmp/n4var/pytest-late -p no:cacheprovider
# Strengthened audit coverage only, test-config-final.log:
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B .tmp/n4var/run_checks.py test-config-final -m pytest tests/unit/test_n4_preservation.py -k 'pm_invalid_paths_and_timeouts or resource_config_nondefault_overrides or resource_seal_mismatch' -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src --basetemp=.tmp/n4var/pytest-config-final -p no:cacheprovider
```

| Check | Result / evidence |
|---|---|
| Focused new regressions | 32 passed before complete run. Initial 26/27: fixture copied resources to temp parent instead of its `code_root`; corrected fixture, no runtime workaround. |
| Complete N4 + evidence scopes | 308 passed in 75.98 s, `tests.log`; final additive cases: 3 passed in 2.40 s and 10 passed in 3.37 s, `late-tests.log`, `test-config-final.log`. 319 distinct cases. |
| Ruff | One five-file sweep initially caught formatting/nested-if/bytes-literal issues, corrected; `ruff-correction.log` passed. Later added tests only: `ruff-test-final.log` passed. |
| Format | Five-file formatting sweep, then only newly added test-file correction; final `format-check-final.log`: 5 files already formatted. |
| flake8 | Five-file sweep passed, `flake8.log`; added test file final check passed, `flake8-test-final.log`. |
| mypy | `--config-file pyproject.toml --cache-dir .tmp/n4var/mypy` on all five changed Python files. Initial test error: non-exported imported sysconfig symbol; fixed by importing stdlib sysconfig in test. `mypy-correction.log` and final added-test `mypy-test-final.log` pass; the four runtime files passed the original scope. |
| Native PS parser | Zero AST errors; real child PS tests exercise parameter/log/setup/streaming/post-exit control flow with CPU doubles. No real GPU/download/worktree run. |
| Configuration/binding/property checks | All four pinned manifest digests, non-default resource fields, positive strict schema, one-byte memory boundary, drift/failure paths and planted startup hooks covered. Hypothesis default `ci` nonpositive budget property passed. |

Static command scope: `src/image_correction/n4_binding.py src/image_correction/n4_gpu.py scripts/n4_artifact_bootstrap.py scripts/n4_isolated_launch.py tests/unit/test_n4_preservation.py`, invoked via the recorded helper as `ruff -m ruff check --cache-dir .tmp/n4var/ruff`, `format -m ruff format --cache-dir .tmp/n4var/ruff`, `flake8 -m flake8`, and `mypy -m mypy --config-file pyproject.toml --cache-dir .tmp/n4var/mypy`. Corrections/additive tests justified narrower repeats; no unrelated full-project static sweep. Full argument arrays are recorded in each log.

### Targeted mutants

Only four changed-path/finding targets were mutated. Each copied src/scripts/configs tree asserts its package origin; PYTHONPATH and `-o pythonpath` name that copy with forward slashes. Each focused test uses **one worker**, with TEMP/basetemp under this worktree `.tmp/n4var`. Actual per-mutant command arrays are in `M1-postflight.log` through `M4-free-budget.log`; runner: canonical Python `-B .tmp/n4var/run_mutants.py`. Copies are owned scratch, not evidence/release worktrees.

| Mutant | Exact changed behavior | Focused test / observed kill |
|---|---|---|
| M1-postflight | Remove `cleanup_step(...execution_postflight...)` in `run_gpu` | `failure_path_postflight_drift_is_recorded`: expected two verification calls, observed one; failed assertion. Kills Claude M3. |
| M2-launch-hash | Disable checkout SHA/Git-blob comparison in launcher admission | `launch_hash_mismatch_before_project_import`: modified entrypoint/verifier bytes execute or fail without the required mismatch refusal; four failed assertions. |
| M3-log-create | Change log `FileMode.CreateNew` to `FileMode.Create` | `pm_existing_log_refused_without_overwrite`: original process-exit bytes replaced; failed assertion. |
| M4-free-budget | Replace `free_bytes < required` with `free_bytes < 0` | `resource_admission_pinned_variant_and_boundary`: four `Failed: DID NOT RAISE CalibrationError` failures, one per variant. |

**4/4 killed**. `mutants-reviewed.json` is the authoritative classification (standard JSON list; the earlier PowerShell-derived `mutants-final.json` wraps its array and is retained only as intermediate provenance). The first runner accepted only the spelling AssertionError and incorrectly labelled M4 false; its original retained log proves all four expected DID NOT RAISE failures. Classification corrected from that log, **no mutant rerun**. `mutants.json` retains the initial harness result transparently. Old unchanged mutants, broad replays and third-party review mutants are `not_run`.

### not_run and limitations

GPU/CUDA, model load/inference, downloads, provider/network calls, real artifact acquisition, PM PS1 against an actual detached GPU worktree, real nvidia-smi/post-exit release, giant/base/large 8 GB peak/host memory/dtype quality/latency, all visual/held-out/threshold/quality/performance qualification, Linux/CI, full repository tests/mypy, dependency installs, new independent reviews, commit and push: **not_run** (explicit task boundaries or PM-owned gates). CPU doubles are not live inference. PM's successful small Fix 2 evidence is supplied context, not independently re-opened or reproduced here. WDDM may return an empty compute-process list without proving absence of all GPU residency; this inherited external query limitation is preserved alongside the stronger unchanged in-process strict free-memory check. Existing canonical predecessor paths must remain available through sealing; do not remove/archive them before this run.

### Exact PM command per variant (one invocation, no loop)

**Superseded (PM, 2026-10-08):** since `d03d8a2` `-Dtype` is mandatory and log and worktree names must contain the dtype; use "Updated PM command: one variant and one dtype per invocation" below. These commands **supersede the historical Fix 2 Tee-Object command above**. Do not run at current HEAD `0fb36af28573d5e5622b13c1edcc03e392592b28`, which does not contain this delta. PM first reviews and commits exactly the eight paths below into **one commit**, verifies the configured user Git identity, and checks that source HEAD is that reviewed commit. The explicit HEAD expression supplies that one full commit to each invocation; the worktree, log and output paths are variant-specific and must be unused. `-AllowDownload` authorizes pinned acquisition only in the PM invocation; omit it for verification of already complete artifacts. This agent executes none of these commands. No surrounding output-redirection command opens or truncates the PM log.

```powershell
powershell.exe -NoProfile -File D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/scripts/n4_gpu_release_fix2.ps1 -ProjectRoot D:/Project_github/Enhance_Diffusion_model_pipeline -ImplementationCommit (git -C D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift rev-parse HEAD) -Variant small -RunWorktree D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-n4-gpu-variants-small -OutputLog D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/calibration/r3p-n4-gpu-small-variants-pm-20261008.log -DriverTimeoutSeconds 10 -VisibleGpuId 0 -ArtifactLockTimeoutSeconds 30 -ArtifactStaleLockSeconds 7200 -AllowDownload
```

```powershell
powershell.exe -NoProfile -File D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/scripts/n4_gpu_release_fix2.ps1 -ProjectRoot D:/Project_github/Enhance_Diffusion_model_pipeline -ImplementationCommit (git -C D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift rev-parse HEAD) -Variant base -RunWorktree D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-n4-gpu-variants-base -OutputLog D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/calibration/r3p-n4-gpu-base-variants-pm-20261008.log -DriverTimeoutSeconds 10 -VisibleGpuId 0 -ArtifactLockTimeoutSeconds 30 -ArtifactStaleLockSeconds 7200 -AllowDownload
```

```powershell
powershell.exe -NoProfile -File D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/scripts/n4_gpu_release_fix2.ps1 -ProjectRoot D:/Project_github/Enhance_Diffusion_model_pipeline -ImplementationCommit (git -C D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift rev-parse HEAD) -Variant large -RunWorktree D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-n4-gpu-variants-large -OutputLog D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/calibration/r3p-n4-gpu-large-variants-pm-20261008.log -DriverTimeoutSeconds 10 -VisibleGpuId 0 -ArtifactLockTimeoutSeconds 30 -ArtifactStaleLockSeconds 7200 -AllowDownload
```

```powershell
powershell.exe -NoProfile -File D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/scripts/n4_gpu_release_fix2.ps1 -ProjectRoot D:/Project_github/Enhance_Diffusion_model_pipeline -ImplementationCommit (git -C D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift rev-parse HEAD) -Variant giant -RunWorktree D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-n4-gpu-variants-giant -OutputLog D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/calibration/r3p-n4-gpu-giant-variants-pm-20261008.log -DriverTimeoutSeconds 10 -VisibleGpuId 0 -ArtifactLockTimeoutSeconds 30 -ArtifactStaleLockSeconds 7200 -AllowDownload
```

| Variant | New detached run worktree under project `.tmp/worktrees/` | Run-owned evidence under its `.tmp/calibration/` |
|---|---|---|
| small | `r3-n4-gpu-variants-small` | `r3p-n4-gpu-small-variants-freeze.json`, `r3p-n4-gpu-small-variants-report.json`, `r3p-n4-gpu-small-variants-report.metrics.json` |
| base | `r3-n4-gpu-variants-base` | `r3p-n4-gpu-base-variants-freeze.json`, `r3p-n4-gpu-base-variants-report.json`, `r3p-n4-gpu-base-variants-report.metrics.json` |
| large | `r3-n4-gpu-variants-large` | `r3p-n4-gpu-large-variants-freeze.json`, `r3p-n4-gpu-large-variants-report.json`, `r3p-n4-gpu-large-variants-report.metrics.json` |
| giant | `r3-n4-gpu-variants-giant` | `r3p-n4-gpu-giant-variants-freeze.json`, `r3p-n4-gpu-giant-variants-report.json`, `r3p-n4-gpu-giant-variants-report.metrics.json` |

Digest-named GPU/pilot attempt files and immutable CPU freeze/profile copies also remain run-owned. Setup failure report is beside the exact PM log as `<log>.failure.json`, outside the run worktree and retained even when setup stops early. PM reviews omissions, temperature, isolated/startup provenance, exact execution maps/predecessors, resource admission, warm-up pre/post, strict allocator/free measurements and post-exit output before proceeding to another separately invoked variant. Failure/unmeasurable memory stops and retains evidence; never retry by overwriting an existing worktree/log.

### Exact paths for one commit (PM only)

```text
configs/evaluation/r3-n4-gpu-resources.json
scripts/n4_artifact_bootstrap.py
scripts/n4_gpu_release_fix2.ps1
scripts/n4_isolated_launch.py
src/image_correction/n4_binding.py
src/image_correction/n4_gpu.py
tasks/R3_BOUNDED_DRIFT_TASK.md
tests/unit/test_n4_preservation.py
```

No PM-owned live file, original artifact/compute profile, model, secret or generated evidence is included. Branch `r3-bounded-drift-20261006`, HEAD `0fb36af28573d5e5622b13c1edcc03e392592b28` remains unchanged; no commit/push or staging by this task. AGENTS/CLAUDE rules remain unchanged.

### Handoff

- **Current status:** REVIEWING; implementation/CPU/static/mutation evidence complete, PM live acceptance pending. No commit/push.
- **What was already done:** F2/R1/M3 and cheap F1 hardening implemented; four variants/pinned bootstrap/pre-load resource policy added; 319 distinct CPU tests and 4 killed mutants; audit and separate commands supplied. PM-reported small Fix 2 live success remains separate historical evidence.
- **What the next agent must do:** PM reviews this concrete delta/residual, commits the eight intended paths together with configured user identity, then invokes each chosen variant separately at that commit and checks strict binding/predecessor/warm-up/release/process-exit evidence. Actual giant fit and peak/quality/performance remain unqualified until measured.
- **What must not be repeated:** No third review round in the old Fix 2 chain, unchanged mutant replays, model/dtype fallback, baseline relaxation, source overlays, output/worktree reuse, archival evidence rewrite/deletion, secrets inspection, variant loop or claim that -I/.pth hashes prove a hostile-code sandbox. PM live files were deliberately left untouched.

### Final Git and scratch cleanup

Final Git inspection: exactly the eight listed paths changed/new, no staged changes, branch `r3-bounded-drift-20261006`, HEAD `0fb36af28573d5e5622b13c1edcc03e392592b28`. `git diff --check` passes; AGENTS.md and CLAUDE.md byte comparison is true. No PM-owned live file, original compute/artifact profile or archival evidence was changed. All test/static/mutant child commands finished before cleanup.

Owned scratch target verified as exactly `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/n4var`, contained in the current workspace. A no-follow inventory checked every directory/file for reparse points before the deletion attempt: **170,811,793 bytes (162.90 MiB), 3,009 files, 1,199 directories, zero reparse points** (`cleanup-inventory.json`). Automatic command review rejected the native PowerShell `Remove-Item -LiteralPath <exact verified target> -Recurse -Force` before execution with **blocked by policy**. No workaround, alternate deleter or escalation was attempted. **Zero bytes reclaimed**; only this owned scratch remains for PM cleanup. Older `.tmp/n4fix2`, other agents' scratch, calibration evidence, live/run worktrees, models, venv, ledgers and credentials were not deletion targets. The small cited evidence bundle remains intentionally under `.tmp/calibration/n4var-evidence/`.
## N4 precision selection

## Task brief

- **Task name / responsible role:** N4 selectable precision; implementation under PM delegation.
- **Task difficulty and assigned model:** GPT-6.1 Sol, high effort, as requested; evidence binding and resource admission require a full path review.
- **Preloaded skills:** repository `config-audit` and `handoff-report`, read before runtime edits.
- **Objective:** decision 179; canonical selectable float32/float16/bfloat16, preferred configured bfloat16, explicit TF32, precision-bound exploratory evidence.
- **Current status:** REVIEWING; branch `r3-bounded-drift-20261006`, starting HEAD `b395f68b82111c23a1759a3da8379f9ec8073146`, initially clean (the PM later committed the change as `d03d8a2`). No commit/push by the implementer.
- **What was already done:** PM reports four successful float16 GPU variants on 2026-10-08. Those remain float16 exploratory evidence; no re-labelling or promotion.
- **Scope and affected files:** N4 GPU/settings/pilot path, resource and pilot JSON profiles, PM PS1 launcher, tracked N4 tests, research and continuity docs.
- **Expected output / acceptance criteria:** validated required settings and explicit override rule; dtype-scaled admission; verified both TF32 flags before warm-up/load; sealed identity and dtype-labelled outputs; CPU regressions, 3-5 focused mutants and requested static checks.
- **Constraints and security cautions:** canonical venv read-only; source/import/temp roots belong to this worktree; no GPU/model/download/provider/network, secrets, PM live-file changes, commit or push; at most two test workers.
- **What must not be repeated:** do not run/relabel PM float16 exploratory results, rerun unchanged mutants, widen memory/release rules, or silently substitute precision.

### Configuration impact

`N4PilotSettings` in `n4_preservation.py` requires canonical `dtype` and strict `allow_tf32`; all five committed `configs/evaluation/r3-n4-*.json` pilot profiles declare them (CPU remains float32/false, GPU bfloat16/false). `GpuResourcePolicy` in `n4_gpu.py` validates the per-variant resource profile; weight/workspace admission scales from its conservative 16-bit reserve by selected dtype width. CLI/PM parameters may explicitly override dtype/TF32 for one invocation, identically at seal and run, without rewriting committed profiles. Absent overrides require agreement with the resource default. Both selected values enter the seal, report, warm-up and evidence identity. Output/run labels include variant and dtype. Unchanged: DINO family/artifacts/provider, CUDA single-visible-device topology, batch/geometry caps, CPU threads, deadlines, caches, inference permission, MS-SSIM CPU-float32 auxiliary, strict cleanup lifecycle; none is newly configurable or weakened.

### Research required before code

Read `git show main:docs/note/N064-precision-formats-and-vision-embedding-serving.md` and the PM pre-mortem read-only. Re-check installed torch 2.14.0+cu130 and Transformers 5.17.0 raw source: canonical dtype mapping, `from_pretrained(dtype=...)`, `model.to(device=..., dtype=...)`, both TF32 setters/getters, native bfloat16 capability probe, and warm-up operations/lifecycle. N064 is documentation with summarizer/version caveats, not model qualification. RTX 5070 Laptop CC 12.0 is user-supplied; hardware/live precision remains PM-only. Decide whether the parameterized warm-up operations require a protocol bump and record why.

## Completion report

- **Work completed:** canonical required `Precision` and `allow_tf32` settings; bfloat16/false GPU profiles and resource defaults; validated one-invocation CLI/PM overrides without profile rewrites; byte-width-scaled conservative admission; native-BF16 refusal; both TF32 flags set/read back before warm-up/load and restored; precision SHA256 sealed/checked at run, pilot and post-run verifier; variant/dtype-labelled outputs, logs and worktrees. CPU registered primary and MS-SSIM remain float32; CPU TF32 refuses. Historical PM float16 evidence was untouched.
- **Research evidence:** [N065](../docs/note/N065-n4-selectable-precision.md) records N064 on main, raw selected-version torch/Transformers source and CPU contracts. Native CUDA bfloat16 requires `is_bf16_supported(including_emulation=False)`; user-supplied RTX 5070 Laptop CC 12.0 was not detected here. Warm-up v1 stays: dtype was already its parameter and operations/shapes/release invariants are unchanged. GPU continuation/comparison advance to v3 with mandatory numerical identity; v2 evidence is refused for v3 execution.
- **Important changes and reasons:** omitted CLI overrides retain required profile values and require resource-default agreement; explicit `--dtype` overrides pilot and resource dtype together, identically at seal/run. `--allow-tf32 true|false` overrides the required profile value. Full pinned F32 weight file size remains the conservative 16-bit reserve; float32 doubles both weight and workspace reserves. Giant float32 requires 13,386,978,160 bytes and refuses an 8 GiB budget before load. This is admission, not a measured peak or an exact parameter-payload count.
- **Result and evidence:** **341 passed** in 21.78 s (bounded CPU unit/mock_contract; includes Windows child-shell and isolated real torch flag setter/getter tests). Copied-source baseline: **16 passed, 325 deselected**, with package/module origin assertions. **5/5 mutants killed**, each on focused tests, single process. Ruff `All checks passed!`; format exact output **`6 files already formatted`**; flake8 ran once, empty output/exit 0; project-configured mypy **`Success: no issues found in 181 source files`**. `git diff --check` passed. Raw commands/results and hashes are retained under `.tmp/calibration/n4prec-evidence/`.
- **Problems, risks and remaining work:** no observed runtime defect in self-review. Independent PM reviews and GPU reruns are pending. Initial test-fixture edits introduced duplicate double keywords (collection failures, corrected before passing suites); first copied baseline lacked its `.tmp` parent (setup failure, corrected before baseline/mutants). Those are not counted as passing checks or killed mutants. No failed mutation is silently relabelled.

### Pre-mortem disposition (hypotheses, not accepted findings)

| Attack | Disposition and tracked control |
|---|---|
| 1.3 | Updated all four resource and GPU defaults; `test_n4prec_all_variant_admission`, `test_n4prec_explicit_overrides_and_resource_arithmetic`; no implicit dtype mismatch fallback. |
| 1.4 / 1.5 | Canonical names only, aliases/case/null refused in both schemas and PM header; `test_n4prec_alias_case_and_null_refused`, `test_n4prec_pm_dtype_parameter`, `test_every_setting_required`, `test_n4prec_resource_dtype_required`. |
| 2.3 | Selected precision plus both verified TF32 booleans recorded in environment/warm-up/seal; `test_n4prec_gpu_override_evidence`, `test_n4prec_rehashed_precision_mismatch_before_load`, `test_n4prec_postrun_verifier_precision`. |
| 4.4 | Process flags are scoped/restored; `test_n4prec_loader_exact_dtype_and_tf32`, `test_n4prec_gpu_override_evidence`, `test_n4prec_real_torch_flags_in_isolated_cpu_child`. Integer raster/hash operations are not evidence that TF32 changes them; that part of the hypothesis is not adopted. |
| 4.5 | Both backends set, read back and verified separately; `test_n4prec_ignored_tf32_setting_refused` samples each; loader/report/child tests cover false and true. |
| 5.2 | Conservative admission scales selected dtype; `test_n4prec_all_variant_admission`, giant boundary arithmetic and `test_n4var_giant_insufficient_memory_refuses_before_pilot[float32]`. Exact tensor-payload sizing/native BF16 artifact substitution was not adopted: approved artifacts remain pinned F32 and the requested float32 double-reserve rule is retained. |
| 7.1 / 7.2 | Strict keyword-only loader double asserts exact selected torch dtype at `from_pretrained(dtype=...)` and `model.to`; `test_n4prec_loader_exact_dtype_and_tf32`. Installed Transformers 5.17.0 raw source confirms `dtype`. |
| 7.3 | Isolated CPU child exercises actual torch setters/getters, and runner/loader doubles verify flags at computation boundary and durable report; `test_n4prec_real_torch_flags_in_isolated_cpu_child`, `test_n4prec_gpu_override_evidence`. Actual GPU kernel precision is `not_run`. |

### Checks and targeted mutants

All commands use absolute canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (`$py` below), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src`; TEMP/TMP and tool caches are under this worktree `.tmp/n4prec/`. Metadata/import-origin preflight confirmed canonical Python/pip and selected package versions. Child and copied-source import origins are independently asserted.

```powershell
& $py -B -m pytest tests/unit/test_n4_preservation.py -q -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/src --basetemp=.tmp/n4prec/pytest-final
& $py -B -m ruff check src/image_correction/n4_gpu.py src/image_correction/n4_preservation.py src/image_correction/n4_pilot.py src/image_correction/n4_binding.py scripts/n4_isolated_launch.py tests/unit/test_n4_preservation.py
& $py -B -m ruff format --check src/image_correction/n4_gpu.py src/image_correction/n4_preservation.py src/image_correction/n4_pilot.py src/image_correction/n4_binding.py scripts/n4_isolated_launch.py tests/unit/test_n4_preservation.py
& $py -B -m flake8 src/image_correction/n4_gpu.py src/image_correction/n4_preservation.py src/image_correction/n4_pilot.py src/image_correction/n4_binding.py scripts/n4_isolated_launch.py tests/unit/test_n4_preservation.py
& $py -B -m mypy --config-file pyproject.toml src
& $py -B .tmp/n4prec/mutate.py
git diff --check
```

The retained `mutate.py` and `mutants.json` contain exact substitutions, focus selectors and copied-source origin assertions. Mutants M1 float32 byte width, M2 ignored cuDNN setting, M3 omitted runner precision binding, M4 missing bfloat16 admission and M5 omitted TF32 identity all exited 1 on their tracked invariant tests; none had a collection error. Old mutants/full-suite replay, coverage measurement and fresh reviewer mutants are `not_run` because unchanged broad checks are unnecessary for this delta. GPU/model/download/provider/network, after-exit nvidia-smi, Linux/CI, quality/performance and precision-equivalence tests are `not_run` by assignment; CPU doubles/real flag setters do not qualify CUDA compute.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Small model dtype | `N4PilotSettings.dtype` | required canonical Precision; no aliases/case/null | `configs/evaluation/r3-n4-gpu-small.json`: bfloat16 | `test_n4prec_all_variant_admission[*-small]`, loader and runner override cases for all 3 dtypes | configurable |
| Base model dtype | `N4PilotSettings.dtype` | same strict schema | `configs/evaluation/r3-n4-gpu-base.json`: bfloat16 | `test_n4prec_all_variant_admission[*-base]`, alias/case/null refusals | configurable |
| Large model dtype | `N4PilotSettings.dtype` | same strict schema | `configs/evaluation/r3-n4-gpu-large.json`: bfloat16 | `test_n4prec_all_variant_admission[*-large]` | configurable |
| Giant model dtype | `N4PilotSettings.dtype` | same strict schema | `configs/evaluation/r3-n4-gpu-giant.json`: bfloat16 | `test_n4prec_explicit_overrides_and_resource_arithmetic`, giant preload refusal | configurable |
| Small resource default dtype | `GpuResourcePolicy.dtype` / `small.dtype` | required canonical Precision; match unless explicit override | `configs/evaluation/r3-n4-gpu-resources.json`: bfloat16 | all-variant arithmetic and `test_n4var_resource_config_nondefault_overrides[small]` | configurable |
| Base resource default dtype | same / `base.dtype` | same | same: bfloat16 | same controls `[base]` | configurable |
| Large resource default dtype | same / `large.dtype` | same | same: bfloat16 | same controls `[large]` | configurable |
| Giant resource default dtype | same / `giant.dtype` | same | same: bfloat16 | same controls `[giant]`; mismatch/boundary refusal | configurable |
| GPU TF32 permission | `N4PilotSettings.allow_tf32` | required strict bool | explicit false in all 4 `r3-n4-gpu-{small,base,large,giant}.json` | strict boolean/missing refusals; loader, seal and runner true/false overrides | configurable |
| CPU TF32 permission | same | true refuses because CUDA setting cannot be honored on CPU | `r3-n4-archive-pilot.json`: false; CPU dtype unchanged float32 | `test_n4prec_cpu_tf32_refused`, `test_every_setting_required` | configurable; CPU execution scope is protocol-bound |
| Invocation selection | `--dtype`, `--allow-tf32`; PS1 `-Dtype`, `-AllowTf32` | canonical CLI choices, strict revalidation; override forwarded to seal/run/pilot; absent override retains profile | PM command below; no committed profile edit | `test_gpu_seal_definitions_and_digest_binding`, `test_n4prec_gpu_override_evidence`, PM dtype/header/stream tests | configurable |
| Materialized admission reserve | selected dtype and existing workspace/batch budget | width 2/4 scales conservative pinned-file reserve and per-batch workspace; mismatched policy/insufficient free bytes refuse | resource profile, original budgets retained | all-variant/dtype boundary tests; giant float32 at 8 GiB refuses before pilot | configurable budgets; width ratios protocol-bound; full pinned-file reserve safety-bound |
| Runtime matmul / cuDNN precision | required TF32 selection | both setters/readback before operations/load; exact prior flags restored | all profiles false, explicit true override | ignored-setter tests for each backend, strict loader, runner and real isolated child | configurable selection; verified readback/restoration safety-bound |
| Native bfloat16 support | selected dtype | native capability required; no emulation or fallback | bfloat16 GPU profiles | `test_n4prec_bfloat16_unsupported_no_fallback` | safety-bound |
| Precision evidence identity | selected dtype + TF32 | canonical SHA256 seal; compare run/pilot/verifier; v3 required | v3 GPU continuation/report; warm-up v1 dtype parameter unchanged | six distinct identities; rehashed tamper and postrun-verifier tests | protocol-bound |
| Output/worktree/log names | selected variant + dtype, user-selected root/paths | labels required; contained project-local/create-only paths and original release gates retained | PM command below | collision refusal, PM variants/dtype validation, existing-log refusal and streaming/exit-gate doubles | configurable paths; labels/publication safety-bound |

Literal audit: retained field/CLI keys, schema strings, canonical dtype names, hash serialization and byte widths are protocol-bound; refusal/readback/native-support/CPU restrictions and create-only identity checks are safety-bound. Model architecture/normalization and pinned artifact identities are unchanged artifact-bound values; configured dtype/TF32/budgets/paths remain configurable. Test numeric outputs, synthetic tensors, PM doubles and mutation substitutions are test-only. No unclassified/defect literal or hidden material default remains in the changed runtime path.

### Updated PM command: one variant and one dtype per invocation

After review, PM commits the exact paths below with the user's configured identity and substitutes that full reviewed commit. Example selects giant/bfloat16; replace both variant/dtype labels consistently for any other single choice. Use a fresh run label for TF32 overrides as well. Omit `-AllowDownload` for offline pinned-local artifacts; add it only under the existing PM acquisition authorization. Explicit `-AllowTf32 false` matches the configured preferred profile; `true` is a separately bound experiment.

```powershell
$reviewedCommit = (git -C D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift rev-parse HEAD).Trim()
powershell -NoProfile -File D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/scripts/n4_gpu_release_fix2.ps1 `
  -ProjectRoot D:/Project_github/Enhance_Diffusion_model_pipeline `
  -ImplementationCommit $reviewedCommit -Variant giant -Dtype bfloat16 -AllowTf32 false `
  -RunWorktree D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-n4prec-run1-giant-bfloat16 `
  -OutputLog D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/calibration/r3p-n4prec-run1-giant-bfloat16-pm.log `
  -VisibleGpuId 0 -DriverTimeoutSeconds 10 `
  -ArtifactLockTimeoutSeconds 30 -ArtifactStaleLockSeconds 7200
```

The script passes `--dtype bfloat16 --allow-tf32 false` identically into isolated seal/run. That run owns `.tmp/calibration/r3p-n4-gpu-giant-bfloat16-variants-freeze.json`, `...-report.json` and `...-report.metrics.json` under the new detached run worktree. These cannot replace the historical float16 outputs. This command is documented, **not executed** here.

### Exact paths for one PM commit

```text
configs/evaluation/r3-n4-archive-pilot.json
configs/evaluation/r3-n4-gpu-base.json
configs/evaluation/r3-n4-gpu-giant.json
configs/evaluation/r3-n4-gpu-large.json
configs/evaluation/r3-n4-gpu-resources.json
configs/evaluation/r3-n4-gpu-small.json
docs/note/N065-n4-selectable-precision.md
docs/note/README.md
implementation-notes.md
scripts/n4_gpu_release_fix2.ps1
scripts/n4_isolated_launch.py
src/image_correction/n4_binding.py
src/image_correction/n4_gpu.py
src/image_correction/n4_pilot.py
src/image_correction/n4_preservation.py
tasks/IMPLEMENTATION_PLAN.md
tasks/LESSONS_LEARNED.md
tasks/PROJECT_CONTEXT.md
tasks/R3_BOUNDED_DRIFT_TASK.md
tasks/STATUS.md
tests/unit/test_n4_preservation.py
```

## Handoff

- **Current status:** REVIEWING; CPU/static/mutation gates pass, independent review and live CUDA acceptance pending. No commit/push by the implementer; the PM committed the change as `d03d8a2` (Sol and Opus reviews PASS).
- **What was already done:** required brief/configuration impact and research preceded code; selectable precision/TF32, admission, identity and labelled launcher completed; 341 CPU tests and 5 focused mutant kills; row-by-row audit and command supplied. Self-review covered all acceptance items, callers, strict configuration, literal classes, evidence replay/tamper, resources, lifecycle/restoration, paths/secrets, docs and tests; no observed runtime defect remains.
- **What the next agent must do:** PM obtains fresh independent review, commits these 21 paths together, then runs a fresh isolated variant/dtype choice and verifies selected dtype, both TF32 booleans, warm-up, precision identity, admission, strict release and after-exit process memory. Record actual bfloat16/float32/TF32 exploratory evidence separately; do not infer quality or peak fit from this CPU pass.
- **What must not be repeated:** no historic float16 evidence relabelling, profile rewrite, precision/model fallback, v2-to-v3 rebinding, baseline relaxation, unchanged mutant/full-suite replays, source overlays, scratch/evidence reuse or secrets inspection. Do not run PM GPU commands before the reviewed commit exists.

### Final self-review, Git and cleanup

Source/config/loader/caller/pilot/verifier/PS1 sibling sweep found no remaining implicit dtype or TF32 default, cross-precision reuse or precision-path collision in this changed path. All requested gates were checked; CPU evidence is explicitly separate from CUDA/model and PM-reported historical experiments. AGENTS.md/CLAUDE.md remain byte-identical and unchanged. No model/secret/credential/evidence payload is in the intended tracked diff. No Git staging/commit/push was performed; branch and HEAD stay as assigned.

The immutable runtime/test/config hashes and raw checks/mutation logs are in `.tmp/calibration/n4prec-evidence/evidence-manifest.json` (13 runtime/test/config files) plus `mutants.json`, `mutate.py`, `pytest-final.log`, `ruff.log`, `format.log`, `flake8.log`, `mypy.log`, `cleanup-inventory.json` and `final-state.json`. Final verification rechecked all 13 runtime/test/config and 20 retained-report hashes. Retained report bundle measured **87,985 bytes** before `cleanup-inventory.json` and `final-state.json`. Earlier collection/setup failures are also retained transparently. Original PM logs/live worktrees, other agents' scratch, models, venv, runs and secrets were untouched.

All test/static/mutation command sessions completed before cleanup. Exact owned target resolved and no-follow inventoried: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-bounded-drift/.tmp/n4prec`, **230,619,241 logical bytes, 8,221 files, 4,118 directories, zero reparse points**, contained in this writable worktree. Automatic approval review rejected native PowerShell `Remove-Item -LiteralPath <exact verified target> -Recurse -Force` before execution as **blocked by policy**. No workaround or escalation; **zero bytes reclaimed**, exact scratch remains for PM cleanup. This cleanup blocker does not change the passing CPU/static/mutation results or permit live acceptance claims.
