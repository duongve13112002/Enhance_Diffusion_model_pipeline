# R3 global structure pixel metrics (R-028, decision 512)

Date: 2026-10-29 (fix 1 the same day). Code inspection and CPU unit tests only; no GPU, model or
provider call. Dark by default: every committed profile keeps `automatic_global_pass:
completed_unverified_only`, so no global edit auto-passes until the round 504 edits calibrate the
thresholds. Dark also means **recorded only**: outside `structure_verified` the pixel verdict
(`pixel_verdict`, `pixel_reason_code` and the report in the receipt) changes no status, route or
delivery; a CHANGED pixel verdict there neither ends `NOT_COMPLETED` nor triggers a route
fallback. The input carries the mode (`GlobalStructurePixelInput.decides`, true only for
`structure_verified`), and the coordinator replay uses the same mode.

## What it is

A global edit may auto-pass only if the VLM inventory (`StructuralComparison`, decision 153b) **and**
two deterministic pixel metrics agree that no object was lost or added. The metrics live in
`src/image_correction/global_structure_metrics.py`; the decision is `evaluate_global_structure(evidence,
pixels, source_sha256=, candidate_sha256=)` in `structural_verification.py`.

1. Both images are decoded fully, EXIF-transposed and composited on one fixed grey matte (alpha), then
   reduced to an 8-bit BT.709 luma plane. A different canvas is never resized.
2. The plane is block-averaged by an integer factor so its long side is at most `analysis_max_side_px`.
3. Edge map: Sobel L1 gradient; an edge pixel is at least `edge_min_gradient` and within the strongest
   `edge_density_fraction` of the image (ties included).
4. Edge agreement is `min(recall, precision)`: the share of source edges with a candidate edge within
   `edge_match_tolerance_px`, and the share of candidate edges with a source edge. A lost object lowers
   recall, an added one lowers precision.
5. Unmatched edges (either side) are dilated by `changed_dilation_px`; the largest 8-connected component's
   share of the plane is the second metric. Ties go to the first component in scan order.

Colour and relight changes keep the luma gradient, so they are exempt as R-028 asks. All arithmetic is
integer (Pillow 12.3.0, numpy 2.5.3, Python 3.12, no scipy); thresholds compare exact rationals built from
the decimal the profile states (`0.8` is 4/5), so a boundary value gives the same verdict on every platform.

## Fail-closed rules

| State | Verdict | Reason code |
|---|---|---|
| no pixel input or report | unverified | `global_structure_pixel_evidence_missing` / `_invalid` |
| undecodable, too large, canvas mismatch, below `min_dimension_px`, computation error | unverified | `global_structure_<reason>` |
| report made under other parameters or another implementation version | unverified | `global_structure_pixel_parameters_mismatch` |
| report not bound to the verified source and candidate hashes | unverified | `global_structure_pixel_misbound` |
| source edge pixels below `min_edge_pixel_fraction` (flat canvas) | unverified | `global_structure_insufficient_texture` |
| candidate edge pixels below the floor (blanked) | changed | `global_structure_candidate_texture_lost` |
| edge agreement below `edge_agreement_min` | changed | `global_structure_edge_agreement_low` |
| largest component above `largest_changed_component_max_fraction` | changed | `global_structure_changed_component_large` |

`min_changed_area_fraction` must not exceed `largest_changed_component_max_fraction` (a floor above the
maximum would switch the maximum off); with that rule the maximum alone decides the component test.

When the input decides (`structure_verified`), the weaker verdict of inventory and pixels wins
(changed, then unverified, then unchanged); when it only records, the verdict is the inventory's
(an inventory CHANGED still ends `NOT_COMPLETED`, as before B1). An unreadable pixel input always
decides (fail closed). A decision
without a pixel report is the old inventory-only decision: it carries no `pixel` key, and the coordinator
refuses `structure_verified` for it. The coordinator replay measures the stored source and raw candidate
again, requires the result to equal the recorded report, and re-gates it against **this deployment's**
`correction.global_structure`, never against values in the record.

## Configuration

`correction.global_structure` (required in every profile, no source default, no source ceiling):
`edge_agreement_min`, `largest_changed_component_max_fraction`, `min_changed_area_fraction`,
`min_edge_pixel_fraction`, `edge_min_gradient`, `edge_density_fraction`, `edge_match_tolerance_px`,
`changed_dilation_px`, `min_dimension_px`, `analysis_max_side_px`, `max_image_pixels`. The committed
numbers are uncalibrated placeholders (0.8 / 0.1 / 0.005 / 0.01 / 48 / 0.15 / 2 / 3 / 64 / 512 /
67108864). `structure_verified` additionally needs the existing `structure_calibration` record.

## Known limits

- A small lost object that edge and component metrics miss (busy background, component below the noise
  floor) is caught only by the VLM inventory; the pass needs both.
- A flat source (night sky, blank canvas) is unverified by design.
- A chained multipass whole verification pairs a source other than the job's stored original, so it ends
  `global_structure_pixel_misbound` (fail closed) until that pairing is bound.
- The thresholds were never measured on real edits; live effect `not_run`. On a textured synthetic
  scene the committed values fail a lost disc, an added disc and a pure hue shift alike, so the pixel
  part is a gross-change guard until the 11 values are calibrated on real textured edits (documented in
  `test_global_structure_textured.py`, no target asserted). Calibrate before any profile selects
  `structure_verified`.
- The decode takes no process-wide warning filter (thread-safe): Pillow's own pixel ceiling and
  `max_image_pixels` are applied to the header size.

Tests: `test_global_structure_metrics.py` (pre-mortem Class 1, 9.3, 9.4 and Hypothesis properties),
`test_global_structure_pixel_gate.py`, `test_global_structure_replay.py`, `test_global_structure_config.py`.
