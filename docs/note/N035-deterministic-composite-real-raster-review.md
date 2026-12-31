# N035 Deterministic composite on real rasters: exactness, seams and feather

- **ID:** N035
- **Owner:** R2 WP11 implementer (Claude Opus 5.5 agent under user delegation)
- **Created:** 2026-09-25
- **Status:** live experiment plus CPU replay, and a CPU cost benchmark. The PM reviewed the images (below); the user has not.

## Question and purpose

- Does the `deterministic_composite` strategy keep every outside-mask pixel exact on real 1536x1024 editor output?
- What do the hard-edge and inner-feather seams look like for the current local editors?

The PM needs these answers to choose the dev `inner_feather_px` value (`tasks/STATUS.md` item 19) and to decide whether to advertise the strategy.

## Sources and evidence

**Code:** `src/image_correction/deterministic_composite.py`, the composite steps in `correction_pipeline.py` and `PipelineTechnicalVerifier` in `correction_composition.py`. Pillow 12.3.0.

**Live runs on 2026-09-25** (RTX 5070 Laptop 8 GB, `configs/dev.yaml`, seed 1729). Each run started and ended at 0 MiB of GPU memory, with one heavy model loaded at a time.

- **tags-mug, SDXL and FLUX.2 Klein (`gpu_live`):**
  - Ran through the in-process production composer: `ReviewedCorrectionComposer`, live SAM 3, live `editor-serve`, technical verification, composite, final verification and the live Qwen3.5-2B visual verifier.
  - Input was the stored reviewed authorization of job `r2-tags-mug-20260925044605`.
  - This is not the durable `correction-serve` flow. The FLUX durable route is refused while its HTTP report is stale (WP7), so the driver called `editor-serve` directly with capabilities from the service evidence.
- **C07 umbrella, SDXL and FLUX (`gpu_live`):**
  - Direct `editor-serve` calls.
  - The agent chose the SAM text query "umbrella" and wrote the instruction "Change the umbrella color to red." as a diagnostic. There was no planner and no reviewed plan.
- **Composites:** hard edge, 4 px feather and 8 px feather, computed on CPU from the live raw candidates (a replay). The outside-mask mismatch was measured three ways:
  - the provenance counter;
  - `verify_composite_outcome`;
  - an independent per-channel Pillow `ImageChops` count.
- **Artifacts:**
  - `runs/r2-wp11-live/` holds the run folders `*-tags-mug`, `*-c07-direct` and `c07-sam`, plus `gpu-phaseA.csv`.
  - `runs/r2-wp11-live/review/<case>/` holds the review sheets `sheet-overview.png` and `sheet-seam-crops.png`, the finals for each feather value, and the outside difference maps.
  - `runs/r2-wp11-live/review/review.json` holds the measurements.

## Findings

**Outside-mask exactness.** All 12 finals (4 cases x 3 feather values) have zero decoded-pixel mismatch outside the mask, on all three measures. The raw candidates changed between 1,465,651 and 1,529,738 outside-mask pixels (about 94-99% of the canvas). This is the VAE round trip plus regeneration. The independent count equals the provenance `raw_outside_changed_pixels` exactly.

**Mask and determinism.**
- SAM rebuilt the tags-mug support mask with exactly the stored job's 34,186 pixels.
- With seed 1729, the fresh SDXL and FLUX raw candidates are byte-identical to the stored `023919` SDXL and `044605` FLUX raw candidates. The replay on existing candidates and the fresh run therefore coincide.
- The pipeline's hard-edge final is byte-identical to the CPU-replay hard-edge final.

**Pipeline outcomes on tags-mug.**
- **SDXL:** `not_completed`, with `mandatory_visual_failure`, `mandatory_requirement_failed` and `mandatory_preservation_failed`. The composite passed technical verification, but SDXL kept the handle white.
- **FLUX:** `needs_review`, with `uncertain_new_issue`. The handle is red. Qwen passed every requirement and preservation check and raised one "uncertain" new issue.
- **Qwen evidence text is unreliable.** In the SDXL run, Qwen described the source handle as black, which it is not. The 2B verifier is not a quality judge.

**Seams.**
- **Hard edge:** clean when the editor keeps the silhouette, as FLUX did on C07.
- **Changed silhouette:** where the editor moved or thinned the object inside the mask, the hard edge shows a thin ghost outline. The source object's edge is replaced by candidate background. This happened with SDXL and, less visibly, with FLUX on the mug handle.
- **Feather 4 and 8 px:** these soften the jagged edge but blend source color into the band. On recolor edits this produces a pale halo (white handle) or a dark halo (black umbrella). On C07, feather looks worse than the hard edge.

**Physical coupling.** The composite discards effects outside the mask that the editor produced deliberately. The FLUX C07 raw candidate painted red reflections on the wet pavement, and the final keeps the source pavement. This is the intended rule, but it can look less natural.

## Decision impact and tradeoffs

- The evidence supports keeping `inner_feather_px: 0` in dev for recolor-type local edits. The PM chose 0 after viewing the sheets (see "PM visual review").
- No capability is advertised from this note alone. The user's own naturalness review is still pending.
- The SDXL failure on tags-mug is editor capability (N026), not a composite defect.
- See the WP11 entry in `implementation-notes.md` and `tasks/archive/closed-20261231/PIXEL_EXACT_TASK.md`.

## PM visual review (2026-09-25, agent review under user delegation)

The PM (Claude Opus 5.5) viewed `sheet-seam-crops.png` for FLUX tags-mug, FLUX C07 and SDXL tags-mug, plus `sheet-overview.png` for FLUX C07. The user delegated the choice of `inner_feather_px` to the PM (`tasks/STATUS.md` item 19).

- **FLUX C07 umbrella:**
  - The hard edge is clean and natural.
  - Feather 4 and 8 px pull the black source umbrella into the band and draw a dark outline around the red canopy, which is visibly worse.
  - The final keeps the source pavement reflections of a dark umbrella under a red one. The inconsistency is mild but visible.
- **FLUX tags-mug:**
  - The hard edge shows jagged white flecks along the outer handle boundary. The mask follows the source handle, which the raw candidate slightly reshaped.
  - Feathering replaces these with a pale halo, which is worse.
- **SDXL tags-mug:**
  - The edit itself failed: the handle stayed white and its shape changed.
  - The hard edge exposes a ghost double outline where the new handle shape and the source outline meet.
  - Feathering makes the double outline more visible.
- **Decision (PM, delegated):** keep `inner_feather_px: 0` (hard edge) in every dev route.
- **Known limitation:** when an editor reshapes the object inside the mask, a hard-edge composite can expose ghost outlines or flecks at the boundary. The composite still guarantees exact outside pixels, but it is not a naturalness fix.
  - Technical and observation verification, plus candidate review, must continue to judge the final image.
  - WP8 reports the raw and the final side by side, so this is visible.
  - A mask-dilation option would widen the edit permission, and it is not adopted without a user decision.
- **Qwen-Image-2.1 geometry gap:** its evidence qualifies only up to 1,048,576 px. The 1536x1024 fixtures (tags-mug, C07 and most Sprint 4 cases) would therefore be refused before transport in WP8.
  - PM decision approved, decision 159: attempt a 1536x1024 Qwen qualification during the WP12 editor re-qualification, within the 8 GB budget.
  - If it does not fit, WP8 reports Qwen as `unsupported` on those cases rather than resizing.

## CPU and RAM cost (after independent QA, 2026-09-25)

**Evidence class:** CPU benchmark on this development host (Windows 11, `.venv`, Pillow 12.3.0), synthetic noise rasters with a centred rectangular mask. It is a local measurement, not a Linux or H200 figure.

- **Feather band:** one MinFilter pass costs about 17.4 ns per pixel, and the band needs `inner_feather_px` passes. At 4 MP, feather 64 took 4.6 s for the band and about 10 s for the whole composite.
- **16 MP:** a hard edge composited in about 2.8 s; feather 16 in about 12.2 s. Independent QA measured 2.9 s at feather 0 and 40.5 s at feather 64, with about 1.1 GB of memory.
- **RAM:** peak RSS was 963 MiB at 16 MP (about 57 bytes per pixel) and did not change with the feather. The route's `max_image_pixels` therefore governs RAM; at the dev bound of 67,108,864 px that is about 3.6 GiB.
- **Change made:** the band was computed twice per composite (once for the blend and once for measurement); it is now computed once.
- **Bound chosen:** each composite route sets `max_feather_pixel_passes`, and loading fails when `inner_feather_px × max_image_pixels` exceeds it. The profiles use 2^30, about 19 s of band work at the measured rate, which admits feather ≤ 16 at 67,108,864 px. Cancellation and the work deadline are also checked before every pass.

**Evidence scope after the QA fixes.** The runs above predate the colour-signature, bit-depth and stored-mask changes. The real fixtures and raw candidates are 8-bit PNGs with no colour chunks, so the same inputs give the same pixels. The provenance JSON stored under `runs/r2-wp11-live/` does not carry the new `color_chunks` and `color_signature_sha256` fields, so it is historical evidence and does not validate against the current provenance model.

## Validation still required

- User visual review of `runs/r2-wp11-live/review/*/sheet-seam-crops.png` (the PM review is above).
- Qwen-Image-2.1 is `not_run`. Its qualified `source_max_pixels` (1,048,576) is below the 1536x1024 fixtures, so the route refuses both sources at geometry preflight.
- Durable `correction-serve` runs through the composite are `not_run`: FLUX and Qwen until the WP12 HTTP re-qualification, SDXL and FLUX in WP8.
- No Linux or H200 run exists.

## Index update

Row N035 added to [README.md](README.md).
