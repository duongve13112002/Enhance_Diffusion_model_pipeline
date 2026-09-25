# N032 FLUX.2 Klein source geometry on the pinned runtime

Status: verified on 2026-09-25 by pinned-source inspection and Windows live runs (RTX 5070 Laptop 8 GB, runtime `weellm-0.1.0-df785ea5ed87-diffusers-0.41.0.dev0-e0118ade2f60`). Owner: Claude (R2 WP5, user-delegated). No Linux run. Image quality is not certified.

## Question and purpose

The upstream generator emits 1536x1024 images (1,572,864 pixels). The FLUX route capped `source_max_pixels` at 1,048,576, so preflight skipped every real case (C06, tags-mug). The PM asked for the 1 MP literal to be replaced by a ceiling tied to evidence, with any remaining absolute maximum justified from the model card or pinned source.

## Sources and evidence

- Pinned source: `.venv/Lib/site-packages/diffusers/pipelines/flux2/pipeline_flux2_klein_inpaint.py` (Diffusers commit `e0118ade2f60`), step "2. Preprocess image", around lines 996-1010. When `raw_h * raw_w > 1024 * 1024` it calls `self.image_processor.resize(image, ...)`, then derives the working `height`/`width` from the image. The explicit `height`/`width` arguments are overwritten. The reference branch (around line 1040) has the same pattern.
- `diffusers/image_processor.py`, `VaeImageProcessor.resize`, handles only `PIL.Image.Image`, `torch.Tensor` and `np.ndarray`. A Python list falls through every branch and is returned unchanged, so `_get_raw_image_size(image[0])` still reports the original size.
- The project adapter (`flux2_editor.py`, `Flux2KleinNativeMaskBackend.edit_batch`) always passes `image=[...]`, `mask_image=[...]` and, when present, `image_reference=[...]` as lists. It then rejects any output whose size differs from the source (`invalid_output`).
- Live diagnostics (evidence type `gpu_live_diagnostic`; no capability minted; scratch driver `.tmp/r2wp5_flux_1536_diagnostic.py` calls the production loader and the pipeline directly with list inputs):
  - `runs/r2-wp5-flux-1536-diagnostic-c/diagnostic.json` (SHA-256 `0c7e98f6…`). A 1536x1024 source with a centred partial mask returned 1536x1024 after 15.5 s load and 44.6 s inference. Torch peak allocation was 2,274 MiB, peak board use 3,560 MiB, and board use returned to 0 MiB after exit.
  - `runs/r2-wp5-flux-1536-diagnostic-portrait/diagnostic.json` (SHA-256 `0f81f515…`). A 1024x1536 source returned 1024x1536 after 13.6 s load and 41.9 s inference, with the same peaks.
  - Two earlier attempts (`-diagnostic`, `-diagnostic-b`) failed before GPU work. The scratch process lacked `DIFFUSERS_OFFLINE=1`, and the loader correctly returned `unsupported_runtime`.
- Base re-qualification: `runs/r2-wp5-flux-base-v2/flux2-qualification.json` at 1536x1024, and `runs/r2-wp5-flux-base-reference-v2/flux2-qualification.json` at 1024x1024 for the reference example. The task record lists the figures and digests.

## Findings

1. The 1 MP ceiling is not a property of the adapter's call path on this runtime. The upstream pre-resize is intended to cap sources at 1 MP, but it is a no-op for list inputs, and the adapter only uses lists. The claim, written earlier in WP5 from source reading, that a 1536x1024 source "becomes about 1248x832" was wrong because it did not follow the argument type into `resize`. The live diagnostics disproved it.
2. The behavior depends on an upstream implementation detail. If a future Diffusers pin changes `resize` to handle lists, or the adapter passes a single image, the pipeline would resize the source. The adapter's output-geometry check would then fail closed with `invalid_output`, and the pinned runtime gate would first require a fresh qualification for the new pin.
3. The 8 GB profile fits 1536x1024: 6,110 MiB peak board use for the two-item batch, 3,225,096,192 bytes peak child RSS, about 50 s per single call and 83 s per two-item batch, including a fresh child load for each call.
4. No model-card resolution limit was available offline (the local component snapshot has no README, and downloads were not permitted), so no artifact-bound maximum is claimed.

## Decision impact and tradeoffs

- `config.py` no longer has `FLUX2_NATIVE_MAX_SOURCE_PIXELS`. The generic editor schema limits `EDITOR_SOURCE_MAX_SIDE_LIMIT = 8_192` and `EDITOR_SOURCE_MAX_PIXELS_LIMIT = 67_108_864` are parser bounds shared by `LocalEditorSettings`, `Flux2BackendConfig` and the FLUX report schema. They are not capabilities.
- The evidence-bound rule in `flux2_smoke.validate_flux2_qualification_report` works as follows:
  - A profile's `source_max_side`/`source_max_pixels` may not exceed the base report's larger side or pixel count.
  - `flux2-live-qualification` refuses a source that does not reach both profile limits.
  - Because the base report's config digest includes the geometry, a profile with different limits needs its own report.
- The development and local evaluation FLUX routes admit 1536 / 1,572,864.
- `r1-private-flux-evaluation.example.yaml` keeps 1024 / 1,048,576 with its own 1024x1024 base. The reason is that three references at 1536x1024 would exceed its unchanged 3,145,728-pixel aggregate reference limit, and that combination was never exercised. Raising it is a separate PM decision that needs a reference HTTP run at that geometry.
- Portrait 1024x1536 is admitted by the same limits. Only the direct diagnostic exercised it, not the base report cases.

## Validation still required

- A Linux/H200 run (`not_run`).
- Visual quality review at 1536x1024. The base report proves geometry, masks, batching and teardown, not edit quality.
- Re-check this note whenever the Diffusers or WeeLLM pin changes.

## Index update

Row N032 in [README.md](README.md).
