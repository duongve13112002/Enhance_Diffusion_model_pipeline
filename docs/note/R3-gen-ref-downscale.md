# R3-GEN-REF-DOWNSCALE: generation references respect the generator's pixel budget

Status: implemented and CPU-tested with labelled doubles (2026-10-22). Not run: any GPU or live FLUX call, the FLUX http requalification, `scripts/check_evidence_composition.py`. Requirements: R-261 (references reach FLUX); decisions 55, 59, 439 B.

## Problem
The correction path downscales each reference (decisions 55, 59). The generation path sent the stored original bytes. The client decode ceiling (`reference_generation.max_reference_pixels`, 16,777,216) is larger than the listener's `source_max_pixels` (8 GB profile 1,572,864), so an approved asset passed the client and failed at FLUX with `reference_pixel_budget_exceeded`. In the store, 26 of 70 approved assets exceed the 8 GB bound.

## Behaviour
- `generation_reference_send.plan_reference_send` runs once per job, before the prompt is composed. For a FLUX.2 generator it uses `reference_downscale.planned_reference_size` and `downscale_reference_png` (Lanczos, lossless PNG, never cropped, never upscaled), the same functions as correction, with the values of the validated `generation_pipeline.reference_send` block (cap, size multiple, decode bound, aspect tolerance, size policy). There is no hidden constant. A reference that already fits and has multiple sides is sent unchanged, without a decode.
- A reference that cannot be resized is left out with the closed code of the correction path: `reference_downscale_unsupported` (EXIF orientation, palette, non-opaque alpha, unreadable or above the decode bound) or `reference_aspect_distorted`. The job continues without it and never fails at FLUX for size.
- Size policy (decision 447). Generation with references runs the regular `Flux2KleinPipeline` (`flux2_image_backend.py:161-195` `reference_generate_batch` -> `_regular_call` -> `select_regular` `:201`, loader `:226`; `mask_image` is refused `:232`). That pipeline encodes each reference at its own size (Diffusers `pipeline_flux2_klein.py:766-784`: per image, area capped at 1024x1024, floored to the VAE multiple, cropped only to its own floor). Only the native-mask inpaint pipeline forces the first size. So the committed value is `size_policy: per_reference`: each reference is downscaled on its own, keeps its aspect ratio, and none is left out for its size. `keep_first_size` stays available (and tested) for a pipeline that forces the first size: the references (in send order) whose sent size equals the first sent one's are kept and the others are left out as `reference_size_mismatch`. Nothing is resized or padded to force a match. Every left-out reference adds the cap `reference_send_dropped` (a correction cannot lift it).
- The kept references are renumbered 1..N in send order before the prompt is built, so the roster names exactly the images the generator receives.
- A Qwen-Image generator is never resized here: a reference above the cap is left out (`reference_downscale_unsupported`); the others are sent as they are. A hosted (Gemini) generator is unchanged.

## Record (`record["reference_send"]`, schema `generation-reference-send-v1`)
Per sent reference: original and sent asset, size, byte count and SHA-256, whether it was downscaled. Per left-out reference: asset, original SHA-256 and the closed reason. Also the cap, multiple, decode bound, aspect tolerance, policy, `judged_against: original`, `transmitted` (false when the job was text-only) and a SHA-256 over the canonical body. The bytes handed to the generator are verified against it immediately before the call (`reference_send_binding_mismatch` otherwise). `scripts/r3_e2e/preflight_check.py` (`references`) recomputes the digest and checks the cap, the sizes, the numbering, the closed reasons and that sent plus left-out assets equal the bundle's; a job without the record (stored earlier) is reported `absent`.

## Judged against the originals
`reference_trim`, the licence and the stored reference artifacts still bind the original bytes (`blob_id`). Reference verification and the acceptance items compare the candidate with the ORIGINAL bytes of the references that were sent, not the downscaled copy: the verdict is about the approved asset. The downscaled bytes are bound only by `reference_send`.

## Resume
The plan is a pure function of the stored originals and the profile block. A stored record must re-derive to the same digest (otherwise `reference_send_changed`). A job stored before the record existed is refused (`reference_send_unrecorded`) only if it already holds candidates and a sent reference would now be downscaled, or if its stored prompt names a reference that would now be left out; otherwise it resumes and records the plan.

## Tradeoffs
- The 1 MP cap is the same as correction (decision 59); a reference above it loses detail. The cap is a profile value up to that bound.
- The settings model lives in `config.py` because every profile section does; `config.py` is in the evidence scopes, so the FLUX http report (and the other manifests listing `config.py`) go stale (see the task file). The logic is in an uncovered module that no scoped module imports.
