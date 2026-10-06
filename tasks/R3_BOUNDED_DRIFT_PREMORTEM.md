# Pre-Mortem Attack Catalogue: R3-P Bounded-Drift Preservation

This pre-mortem analyses the high-risk transition from binary pixel-exact preservation (`deterministic_composite`) to calibrated bounded drift (`bounded_drift` in `native_only` and composite routes). It inventories concrete failure modes across 6 vulnerability classes where the system will produce an incorrect result: silently certifying corrupted content, falsely rejecting valid candidates, or violating evidence gating.

---

## Class 1: Metric Blind Spots

### ATK-MBS-01: Small-Object Deletion Under Connected Component Threshold
* **Class:** Metric blind spots
* **Scenario:** A 1024×1024 portrait has a salient 12×12 px mole, brand mark, or earring outside the edit support mask. A whole-frame editor running `native_only` (Qwen) erases or blurs it. Changed pixel count is 144 px (0.014% of canvas). The largest connected component threshold is configured at 0.05% of canvas (~524 px), and gross leakage threshold is 1.0%.
* **Wrong result:** Automated pass (`bounded_drift_verified` $\to$ `PASSED_AUTOMATED_CHECKS`), yet a permanent facial or security feature outside the edit was lost.
* **Invariant:** Non-support deletion of high-contrast salient features must not be excused by canvas-wide fraction thresholds; component thresholds must enforce an absolute pixel floor or tile-relative area bounds.
* **Test idea:** Synthetic image pair with a 10×10 px high-contrast circle outside support erased in the candidate; verify bounded drift fails.
* **Citation:** [`files/technical_verifier.py:460-474`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L460-L474).

---

### ATK-MBS-02: Texture Swapping with Matched Sobel Edge Response
* **Class:** Metric blind spots
* **Scenario:** The non-support background has natural fine texture (e.g. grass lawn or tweed fabric). The diffusion editor replaces it with an artificial synthetic pattern (e.g. cobblestone or repeating noise) with identical mean color ($L^*, a^*, b^*$) and matching edge gradient magnitude and frequency.
* **Wrong result:** Sobel edge Dice exceeds 0.90, gradient SSIM passes, CIEDE2000 mean/p95 passes, and component thresholds pass. Candidate passes automatically despite semantic texture replacement.
* **Invariant:** Content outside support must retain structural phase and texture orientation; edge metrics cannot rely solely on magnitude/density Dice.
* **Test idea:** Synthetic pair replacing a 128×128 grass patch with phase-shifted procedural noise having matched edge density; verify structural check fails.
* **Citation:** [`files/technical_verifier.py:396-401`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L396-L401); TASK.md:35.

---

### ATK-MBS-03: Semantic Colour Flip Diluted by Tile and Global CIEDE2000 Averaging
* **Class:** Metric blind spots
* **Scenario:** Outside support, an eye iris (60 px) changes from blue ($L^*=70, b^*=-35$) to hazel brown ($L^*=40, b^*=25$) ($\Delta E_{00} \approx 42$).
* **Wrong result:** Across a 128×128 tile (16,384 px), 60 pixels of $\Delta E_{00} = 42$ shifts the tile mean by only $0.15$. The 95th percentile of the tile is dominated by the remaining 99.6% unchanged pixels ($p95 = 0.0$). Passes automated checks.
* **Invariant:** Localised color shifts in unmasked features must be caught by maximum $\Delta E_{00}$ bounds or tile $p95$ computed strictly over active changed pixels.
* **Test idea:** Synthetic pair with a 10×10 saturated dot flipped from blue to brown inside a 128×128 tile; assert tile verification flags the drift.
* **Citation:** [`files/technical_verifier.py:85-87, 510-525`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L85-L87); TASK.md:36, 38.

---

### ATK-MBS-04: High-Contrast Text Alteration Preserved by High Edge Dice
* **Class:** Metric blind spots
* **Scenario:** A background street sign outside support reads "STOP". The candidate alters it to "STEP" (one character stroke modified, ~18 px changed).
* **Wrong result:** Sobel edge Dice between "STOP" and "STEP" is $> 0.91$. The connected component is 18 px (below component threshold). Color difference is negligible. Bounded drift passes automatically with corrupted text.
* **Invariant:** High-contrast edge topology changes must fail automated preservation outside support.
* **Test idea:** Render "STOP" vs "STEP" at 32pt outside support; verify structural metric fails.
* **Citation:** TASK.md:35, 53.

---

### ATK-MBS-05: Mask-Boundary Diffusion Bleed in `native_only`
* **Class:** Metric blind spots
* **Scenario:** In `native_only`, Qwen edits an object inside support. Diffusion bleeds 4–8 px outside the mask boundary into the background, generating a noticeable halo.
* **Wrong result:** The bleed area is small relative to the global non-support canvas. If tile boundaries cut across the mask, the halo is diluted. Bounded drift certifies the raw image, delivering visible edge halos.
* **Invariant:** A dedicated boundary dilation band outside support must be evaluated with strict leakage thresholds in `native_only`.
* **Test idea:** Synthetic pair with a 5 px Gaussian color halo surrounding the edit mask; assert rejection.
* **Citation:** [`files/technical_verifier.py:460-474`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L460-L474); [`files/deterministic_composite.py:1048-1053`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L1048-L1053).

---

### ATK-MBS-06: Downsampling Aliasing and High-Frequency Line Erasure
* **Class:** Metric blind spots
* **Scenario:** The background contains fine 1-pixel power lines or wire mesh. The candidate erases them. Bounded drift downsamples the image to long side 256 before computing gradient SSIM and edge Dice.
* **Wrong result:** Downsampling blurs or discards 1-pixel lines in the source (Nyquist limit). Downsampled SSIM and Sobel Dice show $> 0.98$ agreement, masking the complete deletion of physical structures.
* **Invariant:** Downsampling must not filter out high-frequency edge components; edge verification must evaluate full resolution or bounded multi-scale edge maps.
* **Test idea:** 1024×1024 synthetic image with 1-pixel grid erased in candidate; show downsampled check passes while full-res fails.
* **Citation:** [`files/deterministic_composite.py:578-583`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L578-L583); TASK.md:35.

---

### ATK-MBS-07: Uncompensated Shift Causing False Rejection of Valid Candidates
* **Class:** Metric blind spots
* **Scenario:** A candidate undergoes an innocuous 1-pixel spatial shift due to VAE decoding. Phase correlation detects a 1-pixel translation (within shift tolerance $T=2$). Per TASK.md:37, this shift is *never used to compensate other metrics*.
* **Wrong result:** A 1-pixel uncompensated shift misaligns sharp edge maps, causing Sobel edge Dice to plummet from 1.0 to $< 0.35$ and tripping gross-leak thresholds on every high-contrast edge. A flawless candidate is falsely rejected.
* **Invariant:** When global shift is within validated tolerance, edge metrics must evaluate tolerance-dilated masks or aligned buffers to prevent false rejections.
* **Test idea:** Shift a test image by 1 px horizontally; compute uncompensated edge Dice; confirm false rejection occurs under default thresholds.
* **Citation:** TASK.md:37; [`files/technical_verifier.py:396-401`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L396-L401).

---

### ATK-MBS-08: Tile Boundary Dilution in Skewed Non-Support Pockets
* **Class:** Metric blind spots
* **Scenario:** The non-support area forms a tiny 8-pixel sliver inside a 128×128 tile (the other 16,376 px belong to the edit mask). The candidate completely alters all 8 pixels.
* **Wrong result:** If tile metrics normalize by total tile area, the leak ratio is $8 / 16384 \approx 0.00049$ (passes). If normalized by non-support pixels without minimum sample filtering, 1 noise pixel fails the tile.
* **Invariant:** Tile metrics must define valid sample bounds ($N_{outside} \ge \text{MIN\_TILE\_PIXELS}$) or merge underpopulated tile slivers into adjacent tiles.
* **Test idea:** Construct a mask leaving 8 non-support pixels in a tile corner, corrupt all 8; assert proper detection without sample dilution.
* **Citation:** [`files/technical_verifier.py:460-474`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L460-L474); TASK.md:38.

---

## Class 2: Mask, Support and Region Binding

### ATK-MSB-01: Full-Canvas Support Mask Yields Vacuous Pass in `native_only`
* **Class:** Mask, support and region binding
* **Scenario:** An unapproved request or bug passes a solid white support mask (`outside_pixels == 0`). In composite mode, line 914 raises `SUPPORT_MASK_FULL`. In `native_only`, `deterministic_composite` is bypassed. In `technical_verifier.py:464-465`:
  `outside_area = len(support_flags) - support.area_pixels`
  `outside_ratio = outside_count / outside_area if outside_area else 0.0`
* **Wrong result:** Because `outside_area == 0`, `outside_ratio` defaults to `0.0`. All outside-support metrics evaluate to empty/zero. A full-canvas overwrite passes automated checks without global edit approval.
* **Invariant:** A local edit route must refuse `outside_pixels == 0` as `SUPPORT_MASK_FULL` regardless of preservation mode.
* **Test idea:** Pass an all-white support mask to bounded-drift verification with `global_edit=False`; verify it is refused.
* **Citation:** [`files/technical_verifier.py:464-466`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L464-L466); [`files/deterministic_composite.py:914-916`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L914-L916).

---

### ATK-MSB-02: Inverted Support Mask Inverts Edit and Verification Polarity
* **Class:** Mask, support and region binding
* **Scenario:** A client provides an inverted mask (0 = edit support, 255 = keep source). `validate_mask_png` only verifies values are 0 and 255.
* **Wrong result:** Bounded drift treats the small edit region as outside-support and the rest as support. The editor edits the small region, causing outside-support checks to fail, or allows massive background modifications.
* **Invariant:** Support masks must bind expected area ranges from the reviewed audit plan.
* **Test idea:** Invert an approved support mask; assert that plan area verification rejects the mask.
* **Citation:** [`files/technical_verifier.py:446-452`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L446-L452); [`files/support_assembly.py:446-452`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/support_assembly.py#L446-L452).

---

### ATK-MSB-03: Protected Region Overlapping Support Mask Silently Subtracted
* **Class:** Mask, support and region binding
* **Scenario:** An edit plan has a support mask overlapping a protected region by 15 px. To avoid failure, an implementer computes `effective_protected = protected & ~support`.
* **Wrong result:** Protection is silently removed from the border of the protected object, allowing the model to truncate or deform it without failing `max_protected_change_ratio`.
* **Invariant:** Protected regions and edit support masks must not intersect; any non-empty intersection must trigger `SupportStatus.NEEDS_REVIEW` during assembly.
* **Test idea:** Supply overlapping support and protected masks; assert assembly refusal rather than verification-time clipping.
* **Citation:** [`files/support_assembly.py:499-520`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/support_assembly.py#L499-L520); [`files/technical_verifier.py:510-525`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L510-L525).

---

### ATK-MSB-04: EXIF Orientation in Square Image Rotates Canvas Undetected
* **Class:** Mask, support and region binding
* **Scenario:** Source is 1024×1024 RGB without EXIF. Candidate has EXIF tag `Orientation=6` (Rotate 90 CW). In `deterministic_composite.py:414-415`, non-identity orientation is refused (`CANDIDATE_EXIF_AMBIGUOUS`). In `technical_verifier.py:560`, `_decode_full_image` silently transposes it via `ImageOps.exif_transpose`. Because the image is square, dimensions remain 1024×1024.
* **Wrong result:** The delivered image is rotated 90 degrees relative to the source. In `native_only`, bounded drift compares rotated pixels against the unrotated source, causing catastrophic verification failure.
* **Invariant:** Candidate bytes with non-identity EXIF orientation must be rejected as `CANDIDATE_EXIF_AMBIGUOUS` before decoding.
* **Test idea:** Pass a square candidate with EXIF Orientation=6; verify rejection in `verify_raw_candidate`.
* **Citation:** [`files/deterministic_composite.py:414-415`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L414-L415); [`files/technical_verifier.py:286-322, 560`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L286-L322).

---

### ATK-MSB-05: Non-Opaque Alpha Channel Accepted in `native_only`
* **Class:** Mask, support and region binding
* **Scenario:** Candidate output from Qwen has an alpha channel where non-support pixels have alpha=0 (transparent) or alpha=240. In `deterministic_composite.py:433-434`, `rgba.getchannel("A").getextrema() != (255, 255)` triggers `CANDIDATE_ALPHA_AMBIGUOUS`. In `technical_verifier.py:364`, mode `RGBA` is accepted.
* **Wrong result:** If converted to RGB during CIEDE2000 calculation, Pillow composites transparent pixels over default black, corrupting metrics. If delivered `native_only`, end users receive transparent holes.
* **Invariant:** Candidate alpha extrema must be strictly `(255, 255)` in all preservation modes.
* **Test idea:** Submit candidate with min alpha = 250; assert refusal with `CANDIDATE_ALPHA_AMBIGUOUS`.
* **Citation:** [`files/deterministic_composite.py:433-434`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L433-L434); [`files/technical_verifier.py:364-369`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L364-L369).

---

### ATK-MSB-06: ICC Profile Mismatch Ignored in `native_only`
* **Class:** Mask, support and region binding
* **Scenario:** Source PNG has an embedded Display P3 ICC profile. Qwen candidate is untagged sRGB. In composite mode, lines 948–965 refuse this pre-call (`ROUTE_OUTPUT_COLOR_MISMATCH`). In `native_only`, composite checks are bypassed.
* **Wrong result:** Candidate is delivered untagged. Rendered on client displays, non-support colors appear washed out. Furthermore, CIEDE2000 computed directly on raw byte arrays compares P3 coordinates as if they were sRGB, corrupting metric validity.
* **Invariant:** `native_only` routes must enforce color signature parity (`ColorSignature`) between source and candidate.
* **Test idea:** Source with Display P3 ICC profile and candidate untagged; assert rejection in `native_only`.
* **Citation:** [`files/deterministic_composite.py:947-965, 1043-1046`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L947-L965); [`files/correction_pipeline.py:1037-1041`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/correction_pipeline.py#L1037-L1041).

---

### ATK-MSB-07: 16-Bit Sample Buffer Length Mismatch
* **Class:** Mask, support and region binding
* **Scenario:** Candidate is a 16-bit PNG (`RGB;16` or `I;16`). `deterministic_composite.py:337` rejects bit depth != 8. In `technical_verifier.py:364`, `comparable_modes` does not check bit depth.
* **Wrong result:** In `_changed_pixel_flags` (`files/technical_verifier.py:574`), comparing 16-bit candidate ($2 \times W \times H \times 3$ bytes) against 8-bit source crashes with `ValueError("raw pixel buffers are incompatible")`. If both are 16-bit, single-byte indexing splits 16-bit words, corrupting threshold calculations.
* **Invariant:** Bit depth must be validated as exactly 8 bits for all inputs.
* **Test idea:** Pass a 16-bit PNG candidate; assert `CANDIDATE_PIXEL_FORMAT_UNSUPPORTED`.
* **Citation:** [`files/deterministic_composite.py:62, 337`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L62); [`files/technical_verifier.py:364-369, 572-585`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L364-L369).

---

## Class 3: Gate and Evidence-Class Logic

### ATK-GEL-01: `semantic_only` Reaching `PASSED_AUTOMATED_CHECKS` via Existing Fall-Through Path
* **Class:** Gate and evidence-class logic
* **Scenario:** A job runs with `preservation_mode: semantic`. Visual verification passes all checks. In `result_gate.py:106-111`:
  ```python
  if gate_input.preservation_mode == "pixel_exact" and not gate_input.exact_pixel_evidence:
      return _decision(FinalResultStatus.UNSUPPORTED, ("pixel_exact_evidence_unavailable",), ...)
  ```
  `preservation_mode == "semantic"` completely bypasses this check. Visual checks pass, reaching line 228:
  ```python
  return _decision(FinalResultStatus.PASSED_AUTOMATED_CHECKS, ("all_automated_checks_passed",), ...)
  ```
* **Wrong result:** `semantic_only` mode achieves `PASSED_AUTOMATED_CHECKS`, directly violating TASK.md:47 ("`semantic_only` reaches at most NEEDS_REVIEW").
* **Invariant:** `PASSED_AUTOMATED_CHECKS` must strictly require `preservation_evidence_class` in `{"pixel_exact_certified", "bounded_drift_verified"}`.
* **Test idea:** Hypothesis test generating valid inputs with `preservation_mode="semantic"`; assert status never equals `PASSED_AUTOMATED_CHECKS`.
* **Citation:** [`files/result_gate.py:49-50, 106-111, 228-233`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/result_gate.py#L49-L50).

---

### ATK-GEL-02: Missing Thresholds Treated as Silent Pass
* **Class:** Gate and evidence-class logic
* **Scenario:** A route profile omits `largest_component_max_fraction`. In the verifier, logic is implemented as `if threshold is not None and val > threshold: fail`.
* **Wrong result:** The omitted metric is skipped, silently passing severe small-object deletion.
* **Invariant:** Every bounded-drift threshold field must be required and validated; `None` is forbidden.
* **Test idea:** Instantiate settings with one threshold missing; assert Pydantic validation failure.
* **Citation:** [`files/config_preservation_excerpt_lines_3991-4421.py:371-377`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/config_preservation_excerpt_lines_3991-4421.py#L371-L377); TASK.md:72.

---

### ATK-GEL-03: `NaN` / `Inf` Metric Escaping Greater-Than Comparison
* **Class:** Gate and evidence-class logic
* **Scenario:** Outside-support area has zero variance or is 1 pixel. Division by zero in SSIM or CIEDE2000 produces `float('nan')`. The check condition is written as `if metric > threshold: fail`. In Python, `float('nan') > threshold` is `False`.
* **Wrong result:** Check is marked `PASSED`, and candidate is certified despite broken numerical output.
* **Invariant:** All metric values must pass `math.isfinite(val)`; non-finite values must yield `FAILED`.
* **Test idea:** Inject `float('nan')` into SSIM and CIEDE2000 outputs; verify report outcome is `FAILED`.
* **Citation:** [`files/technical_verifier.py:72`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L72); [`files/result_gate.py:115-120`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/result_gate.py#L115-L120).

---

### ATK-GEL-04: Global-Edit Approval Spoofing via `allow_global_edit` Misalignment
* **Class:** Gate and evidence-class logic
* **Scenario:** A request has `global_edit=True` passed to `verify_raw_candidate`, but `policy.allow_global_edit` was `False`. Or a local edit is flagged as global to gain relaxed structural thresholds and color exemption.
* **Wrong result:** Local background leakage escapes detection under global-edit exemptions.
* **Invariant:** `global_edit=True` in verification requires `policy.allow_global_edit == True` and matching approved global region IDs.
* **Test idea:** Submit `global_edit=True` with `policy.allow_global_edit=False`; assert rejection with `global_edit_unauthorized`.
* **Citation:** [`files/technical_verifier.py:125, 431-436`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L125); [`files/support_assembly.py:45, 500-513`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/support_assembly.py#L45).

---

### ATK-GEL-05: Replaying Evidence Across Differing Threshold Profiles
* **Class:** Gate and evidence-class logic
* **Scenario:** A candidate report verified under Route A (lenient thresholds) is replayed or cached for Route B (strict thresholds). The report binds image hashes but does not bind the route threshold digest.
* **Wrong result:** A drifted candidate passes under Route B without being evaluated against Route B's thresholds.
* **Invariant:** Evidence must bind `route_profile_sha256` and all threshold values into the report provenance.
* **Test idea:** Verify candidate under Profile A; submit report to Result Gate under Profile B; assert hash mismatch rejection.
* **Citation:** TASK.md:49; [`files/result_gate.py:144-152`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/result_gate.py#L144-L152).

---

### ATK-GEL-06: Native-Only Candidate Labeled as `pixel_exact_certified`
* **Class:** Gate and evidence-class logic
* **Scenario:** In `correction_pipeline.py:1037-1041`, exact evidence is inferred if `request.capabilities.supports_pixel_exact` is True. A backend claims native exact preservation, but diffusion drift alters outside pixels.
* **Wrong result:** Delivered image is labeled `pixel_exact_certified` despite containing drifted pixels.
* **Invariant:** For `native_only`, `pixel_exact_certified` requires `outside_support_changed_pixels == 0` measured on decoded pixels; capabilities cannot grant certification.
* **Test idea:** Backend with `supports_pixel_exact=True` produces 1 changed pixel outside support; assert evidence class cannot be `pixel_exact_certified`.
* **Citation:** [`files/correction_pipeline.py:1037-1041`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/correction_pipeline.py#L1037-L1041); [`files/result_gate.py:50, 106-111`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/result_gate.py#L50).

---

### ATK-GEL-07: Strategy Confusion in Bounded-Drift Seam Metric
* **Class:** Gate and evidence-class logic
* **Scenario:** A route running `native_only` executes bounded drift. The verifier attempts to compute the composite seam metric (raw vs composite). Because there is no composite, it either compares raw vs source (failing at the edit boundary) or defaults seam metric to 0.
* **Wrong result:** `native_only` falsely fails, or a composite route reuses the 0 seam value and ignores boundary seams.
* **Invariant:** Seam metric is strictly `NOT_APPLICABLE` for `native_only` and mandatory for `deterministic_composite`.
* **Test idea:** Run bounded drift on `native_only`; assert seam check is `NOT_APPLICABLE`.
* **Citation:** TASK.md:40; [`files/deterministic_composite.py:708-753`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L708-L753).

---

## Class 4: Numeric and Platform Determinism

### ATK-NPD-01: Transcendental Float Divergence in CIEDE2000 Between Windows and Linux
* **Class:** Numeric and platform determinism
* **Scenario:** CIEDE2000 requires 7 transcendental calls ($\sin, \cos, \text{atan2}, \exp$). In standard C runtimes (MSVCRT ucrtbase.dll vs Linux glibc libm), 64-bit float outputs diverge in the 52nd/53rd bit.
* **Wrong result:** On boundary values (e.g. metric = 2.0000000000000004 on Windows vs 1.9999999999999996 on Linux), the same candidate passes in Linux CI but fails on Windows.
* **Invariant:** Metric calculations must be deterministic across supported platforms (Acceptance Criterion 1); float threshold comparisons must use fixed-precision rounding (e.g. 6 decimal places).
* **Test idea:** Compute CIEDE2000 on synthetic patch pairs on Windows and Linux; assert byte-for-byte identical rounded results.
* **Citation:** TASK.md:92; AGENTS.md rule 4.

---

### ATK-NPD-02: UInt8 Wraparound in Vectorised Difference Computations
* **Class:** Numeric and platform determinism
* **Scenario:** In moving to NumPy for bounded drift, array subtraction is implemented as `diff = source_arr - cand_arr`. For `np.uint8`, $10 - 20 = 246$.
* **Wrong result:** A 10-level pixel change is computed as 246; or $(a - b)^2$ overflows modulo 256, turning massive changes into tiny values that pass verification.
* **Invariant:** All image arrays must be cast to `int16` or `float32` before arithmetic operations.
* **Test idea:** Property test asserting that vectorized difference matches pure Python integer `abs(int(a) - int(b))` for all $256 \times 256$ input pairs.
* **Citation:** [`files/technical_verifier.py:579`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L579).

---

### ATK-NPD-03: CIEDE2000 Hue Angle Discontinuity at $0^\circ / 360^\circ$ Boundary
* **Class:** Numeric and platform determinism
* **Scenario:** Non-support pixels have red hues near $0^\circ$. Source hue is $h'_1 = 1^\circ$, candidate hue is $h'_2 = 359^\circ$. Actual hue difference is $2^\circ$. Naive subtraction yields $\Delta h' = 358^\circ$.
* **Wrong result:** Without modular difference wrapping ($|\Delta h'| > 180^\circ$), $\Delta H'$ becomes enormous, producing $\Delta E_{00} > 40$ and falsely rejecting identical red hues.
* **Invariant:** Hue difference must implement the Sharma-Wu-Dhamal modular branch condition ($|\Delta h'| \le 180^\circ$).
* **Test idea:** Compute CIEDE2000 between $h=1^\circ$ and $h=359^\circ$; assert $\Delta E_{00} < 1.0$.
* **Citation:** TASK.md:36.

---

### ATK-NPD-04: Odd Canvas Dimensions Causing 1-Pixel Downsampling Shape Mismatch
* **Class:** Numeric and platform determinism
* **Scenario:** Source canvas is 1023×765. Downsampling to long side 512 scales width to 512 and height to $765 \times 512 / 1023 = 382.89$. If image and mask resize routines use differing integer truncation vs rounding, image is 512×383 while mask is 512×382.
* **Wrong result:** Vector operations crash with `ValueError: shape mismatch: objects cannot be broadcast`, or masks are offset by 1 row.
* **Invariant:** Target downsampled geometry must be derived by a single pure function shared by images and masks.
* **Test idea:** Run bounded drift on odd-sized pairs $(1023, 765)$; assert exact shape agreement.
* **Citation:** [`files/deterministic_composite.py:567-575`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L567-L575).

---

### ATK-NPD-05: Out-Of-Memory Crash on Maximum Canvas Bound
* **Class:** Numeric and platform determinism
* **Scenario:** Maximum image pixels is `MAX_TECHNICAL_IMAGE_PIXELS = 268_435_456` (16384×16384). A request submits a 16384×16384 image. Converting source and candidate to `float64` Lab arrays takes $16384 \times 16384 \times 3 \times 8 \approx 6.4\text{ GB}$ each. Intermediate CIEDE2000 arrays require $> 35\text{ GB}$ RAM.
* **Wrong result:** Worker process crashes with `MemoryError` or OOM kill on standard runners, violating CPU/memory bounds.
* **Invariant:** CIEDE2000 and tile metrics must process large canvases in streamed blocks/tiles bounded to $< 512\text{ MB}$ peak RAM.
* **Test idea:** Synthetic test with large virtual buffers verifying tiled processing does not allocate full-frame float64 buffers.
* **Citation:** [`files/config_preservation_excerpt_lines_3991-4421.py:237, 242`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/config_preservation_excerpt_lines_3991-4421.py#L237); [`files/technical_verifier.py:122`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L122).

---

## Class 5: Configuration

### ATK-CFG-01: Ordered Routes Preservation Strategy Invariant Deadlock
* **Class:** Configuration
* **Scenario:** Per TASK.md:60-63, Qwen is set to `native_only`, while SDXL keeps `deterministic_composite`. In `config_preservation_excerpt_lines_3991-4421.py:410-416`:
  ```python
  ordered = self.candidate_policy.ordered_service_ids
  strategies = {self.preservation[item].strategy for item in ordered if item in self.preservation}
  if len(strategies) > 1:
      raise ValueError("ordered correction routes must share one preservation strategy")
  ```
  If profile defines `ordered_service_ids: ["qwen", "sdxl"]`, configuration fails at startup!
* **Wrong result:** Configuration crashes at boot; or if validation is removed, advancing from Qwen to SDXL silently switches preservation strategy mid-job (violating Decision 114).
* **Invariant:** Ordered routes must share one strategy, OR fallback across strategies must be formally reconciled in policy contracts.
* **Test idea:** Test `CorrectionSettings` with ordered routes containing `native_only` and `deterministic_composite`; verify behavior against Decision 114.
* **Citation:** [`files/config_preservation_excerpt_lines_3991-4421.py:410-416`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/config_preservation_excerpt_lines_3991-4421.py#L410-L416); TASK.md:63.

---

### ATK-CFG-02: Silent Preservation Mode Downgrade on Default Flip
* **Class:** Configuration
* **Scenario:** In Step 7 (TASK.md:58), `PolicySettings.preservation_mode` default is flipped to `bounded_drift`. Legacy callers or test harnesses that omitted `preservation_mode` previously received `pixel_exact`.
* **Wrong result:** Unspecified callers are silently downgraded from pixel-exact certification to bounded drift without consent.
* **Invariant:** Material defaults must be declared explicitly in YAML profiles; source models must not silently alter runtime policy for existing callers.
* **Test idea:** Validate that omitted `preservation_mode` is rejected or explicitly logged during configuration audit.
* **Citation:** [`files/config_preservation_excerpt_lines_3991-4421.py:47`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/config_preservation_excerpt_lines_3991-4421.py#L47); TASK.md:58-63.

---

### ATK-CFG-03: Permissive Threshold Set Creating a Vacuous Check
* **Class:** Configuration
* **Scenario:** An operator sets `max_outside_support_change_ratio: 1.0`, `max_ciede2000_p95: 100.0`, `min_sobel_dice: 0.0`.
* **Wrong result:** The bounded drift check becomes a no-op that certifies arbitrary drift as `bounded_drift_verified`.
* **Invariant:** Threshold configuration fields must enforce strict sanity bounds (e.g. `min_sobel_dice >= 0.70`, `max_ciede2000_p95 <= 15.0`).
* **Test idea:** Attempt to load configuration with `min_sobel_dice = 0.2`; assert Pydantic validation error.
* **Citation:** [`files/config_preservation_excerpt_lines_3991-4421.py:243-245`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/config_preservation_excerpt_lines_3991-4421.py#L243-L245).

---

### ATK-CFG-04: Missing Bounded-Drift Section in Secondary Verified Route
* **Class:** Configuration
* **Scenario:** Route A (Qwen) declares bounded drift settings. Route B (FLUX) is registered in `preservation` but omits the bounded drift section.
* **Wrong result:** Route B either fails with unhandled `KeyError` or falls back to an unverified hidden source default.
* **Invariant:** Every route in `technical_verification` must explicitly define complete bounded-drift thresholds.
* **Test idea:** Register a route without bounded-drift settings; assert configuration load failure.
* **Citation:** [`files/config_preservation_excerpt_lines_3991-4421.py:392-396`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/config_preservation_excerpt_lines_3991-4421.py#L392-L396).

---

### ATK-CFG-05: Global Edit Profile Over-Relaxation Permitting Object Removal
* **Class:** Configuration
* **Scenario:** Global edit profile relaxes structural thresholds (`min_sobel_dice: 0.3`, `largest_component_max_fraction: 0.40`).
* **Wrong result:** A global edit intended to change lighting deletes a secondary subject; the deletion passes because thresholds are excessively loose.
* **Invariant:** Global edit structural thresholds must still bound connected component area to prevent object addition/deletion.
* **Test idea:** Synthetic pair removing a person in a global edit; assert failure against global structural thresholds.
* **Citation:** TASK.md:39; [`files/technical_verifier.py:431-436`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L431-L436).

---

## Class 6: Concurrency, Deadlines and Failure Paths

### ATK-CDF-01: Deadline Expiry Ignored During Connected Component Labelling
* **Class:** Concurrency, deadlines and failure paths
* **Scenario:** A noisy 16 Mpix candidate undergoes 2-pass connected component labelling over millions of pixels. Request deadline expires. The labelling loop does not check `should_stop()`.
* **Wrong result:** Worker thread blocks for multiple seconds past deadline, starving the worker pool and violating job timeout SLA.
* **Invariant:** Every loop iteration (tiles, CC passes) must poll `_check_stop(should_stop)`.
* **Test idea:** Mock `should_stop` returning True during CC labelling; verify `CompositeInterruptedError` is raised promptly.
* **Citation:** [`files/deterministic_composite.py:235-240, 514, 541`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/deterministic_composite.py#L235-L240); TASK.md:92.

---

### ATK-CDF-02: Zero-Division Crash on Textureless Backdrop
* **Class:** Concurrency, deadlines and failure paths
* **Scenario:** Non-support background is a flat, solid backdrop (e.g. green screen). Both source and candidate have zero Sobel edge pixels ($|E_s|=0, |E_c|=0$). Sobel Dice formula divides by $|E_s| + |E_c| = 0$.
* **Wrong result:** Unhandled `ZeroDivisionError` causes `technical_verifier` to fail with `technical_verifier_failed`, aborting a valid candidate.
* **Invariant:** Dice metric must explicitly return $1.0$ when $|E_s| = |E_c| = 0$.
* **Test idea:** Test bounded drift on two solid gray images outside support; assert Dice returns 1.0 without error.
* **Citation:** TASK.md:35; [`files/correction_pipeline.py:890-895`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/correction_pipeline.py#L890-L895).

---

### ATK-CDF-03: Partial Report Emitted on Metric Failure Crashing Result Gate
* **Class:** Concurrency, deadlines and failure paths
* **Scenario:** An unexpected error occurs during CIEDE2000 calculation. The handler sets `outcome = NEEDS_REVIEW` but leaves check IDs incomplete.
* **Wrong result:** In `technical_verifier.py:157`, Pydantic validator `require_unique_complete_checks` raises `ValueError("technical report must contain every stable check ID")`, causing a pipeline crash (`result_gate_failed`).
* **Invariant:** Handlers must populate all check IDs via `_early_report` even on unexpected exceptions.
* **Test idea:** Trigger simulated exception in phase correlation; assert emitted report passes validation and yields `NEEDS_REVIEW`.
* **Citation:** [`files/technical_verifier.py:152-164, 603-632`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/technical_verifier.py#L152-L164); [`files/result_gate.py:113-133`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/result_gate.py#L113-L133).

---

### ATK-CDF-04: Timeout in Seam Check Misclassified as Candidate Failure
* **Class:** Concurrency, deadlines and failure paths
* **Scenario:** In a composite route, CPU deadline expires during the seam check.
* **Wrong result:** Pipeline catches `Exception` and returns `PipelineStatus.FAILED` with `technical_verifier_failed` instead of stopping with timeout disposition.
* **Invariant:** `CompositeInterruptedError` must propagate to `_stop_result` to record deadline expiration truthfully.
* **Test idea:** Trigger timeout during seam metric; verify pipeline status is `PipelineStatus.NOT_COMPLETED` with deadline reason.
* **Citation:** [`files/correction_pipeline.py:925-937, 1265-1270`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/correction_pipeline.py#L925-L937).

---

## The 5 Attacks Most Likely to Slip Through

1. **`ATK-MBS-07`: Uncompensated Shift Breaking Edge Metrics on Valid Candidates**
   * *Why it slips through:* The brief explicitly mandates that shift is detected and tolerated up to $N$ px, but *never used to compensate other metrics*. Because VAE decoding frequently induces a 1-pixel sub-pixel shift, uncompensated Sobel edge Dice will drop severely, falsely rejecting valid candidates. Engineers following the brief literally will struggle to calibrate thresholds.
2. **`ATK-GEL-01`: `semantic_only` Reaching `PASSED_AUTOMATED_CHECKS` via Existing Fall-Through Path**
   * *Why it slips through:* In [`files/result_gate.py:106`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/result_gate.py#L106), the gate only checks `preservation_mode == "pixel_exact"`. Adding `bounded_drift` without rewriting the gate allowlist leaves `semantic` falling through to line 228, silently granting `PASSED_AUTOMATED_CHECKS` when visual verification passes.
3. **`ATK-MSB-01`: Full-Canvas Support Mask Yielding Vacuous Pass in `native_only`**
   * *Why it slips through:* In `deterministic_composite.py`, an all-white mask is caught by `SUPPORT_MASK_FULL`. In `native_only`, that function is never called, and `technical_verifier.py:465` defaults `outside_ratio` to `0.0` when `outside_area == 0`. An unapproved full-canvas overwrite will pass bounded drift with 0 outside pixels.
4. **`ATK-MBS-01`: Small-Object Deletion Below Connected Component Threshold**
   * *Why it slips through:* Area fraction thresholds (e.g. 0.05% of 1024×1024 = 524 px) are necessary to absorb VAE high-frequency noise. However, salient objects (earrings, moles, text glyphs) are under 200 px. Inpainting models frequently erase them, and the component filter will treat the erasure as noise.
5. **`ATK-NPD-02`: UInt8 Wraparound in Vectorised Array Differences**
   * *Why it slips through:* When replacing Python byte loops with NumPy for bounded drift performance, subtracting uint8 arrays (`a - b`) without explicit upcasting to signed integers causes silent modulo-256 wraparound. It runs without crashing while completely corrupting error calculations.

---

## Design Flaws in the Brief (`TASK.md`)

1. **The Ordered-Routes Strategy Contradiction (Decision 114 vs Decision 153)**
   * *The flaw:* TASK.md:60 sets Qwen to `native_only`, while line 63 mandates that SDXL/FLUX keep `deterministic_composite` AND that [`config.py:4396`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-bounded-drift/files/config_preservation_excerpt_lines_3991-4421.py#L410-L416) ("ordered correction routes must share one preservation strategy", Decision 114) must still hold. If a configuration specifies `ordered_service_ids: ["qwen", "sdxl"]`, configuration validation fails at startup.
   * *Resolution required:* The PM and architecture must decide whether Decision 114 is repealed (allowing mixed strategies across fallback routes with explicit reporting) or whether `native_only` and composite routes are forbidden from coexisting in the same ordered policy.

2. **The "Shift Tolerated But Never Compensated" Paradox**
   * *The flaw:* TASK.md:37 prescribes that phase correlation shift is "tolerated up to a configurable pixel count" but "never used to compensate other metrics beyond that tolerance." If a 1-pixel shift is tolerated, computing unaligned edge Dice and per-pixel leakage over sharp edges will cause massive false rejections. If edge metrics are uncompensated, shift tolerance is purely ornamental; if metrics are compensated, it violates the brief.
   * *Resolution required:* The brief must specify that edge maps are dilated by the shift tolerance radius prior to computing agreement, or that phase-aligned buffers are used strictly for edge Dice when global translation is within tolerance.

3. **Undefined Outside-Support Region for Global Edits**
   * *The flaw:* TASK.md:39 states that for approved global edits, the outside-support check skip becomes a "relaxed-threshold path" where structural metrics still apply. However, in a global edit, the edit covers the global regions (often 100% of the canvas). What is the non-support area? If non-support area is 0, the check is vacuous. If structural metrics are applied whole-frame, then the intentional edit itself is evaluated, directly penalising the edit.
   * *Resolution required:* Define explicit whole-frame structural invariance metrics for global edits (e.g. edge topology preservation across style transfers) distinct from outside-support leakage metrics.

4. **Flawed Formulation of the Composite Seam Metric**
   * *The flaw:* TASK.md:40 defines the seam metric as "edge agreement in the boundary band between the raw and the composite". But deterministic composite intentionally blends the raw candidate into the source across `inner_feather_px` using an erosion ramp. In the feather band, raw candidate edges and composite blended edges are *supposed* to differ because the composite is transitioning into source pixels.
   * *Resolution required:* The seam metric must evaluate edge continuity across the boundary transition (source-to-composite seam boundary), rather than penalizing edge divergence between the unblended raw candidate and the blended composite.
