# N039 WP12-A2: served Images Edit parsing, composite resize and dilation, and editor CPU offload

Status: research complete for the WP12-A2 implementation (installed-source inspection plus CPU tests on Windows on 2026-09-26). No GPU, network, model download or paid call. Owner: Claude (`opus-implementer-high`, R2 WP12-A2).

## Question and purpose

WP12-A2 relies on four library behaviours that it does not own:

1. How the pinned OpenAI Python SDK encodes an Images Edit request, so that the project's own `POST /v1/images/edits` parser accepts exactly that shape.
2. Which limits `python-multipart` enforces, so the parser is bounded without trusting defaults.
3. How Pillow resizes RGB, RGBA and binary masks, so decision 35 (`max_resolution`) can downscale an editor canvas and restore it deterministically.
4. Whether Diffusers model CPU offload can be combined with the WeeLLM-streamed FLUX.2 Klein and Qwen-Image-2.1 pipelines (decision 34).

Used by `src/image_correction/images_edit_endpoint.py`, `deterministic_composite.py`, `composite_transport.py`, `correction_pipeline.py` and `config.py`.

## Sources and evidence

All paths are under `.venv/Lib/site-packages/`, read on 2026-09-26 (installed-source inspection):

- `openai` 3.13.0: `resources/images.py` lines 574-578 and 1594-1598, `_utils/_utils.py` lines 47-67, `_base_client.py` line 627, `_client.py` line 623.
- `python-multipart` 0.0.32: `python_multipart/multipart.py` lines 144-147 and 995-1030 (`MultipartParser.__init__`), 1094 and 1220 (limit checks).
- Pillow 12.3.0: `PIL/Image.py` lines 148-161 (`Resampling`), 2329 (`resize`), 2408 (premultiply before a non-nearest filter).
- diffusers 0.41.0.dev0: `pipelines/pipeline_utils.py` lines 1174-1230 (`enable_model_cpu_offload`) and 1292-1344 (`enable_sequential_cpu_offload`); `pipelines/flux2/pipeline_flux2_klein_inpaint.py` line 211; `pipelines/qwenimage21/pipeline_qwenimage21.py` line 179.
- WeeLLM 0.1.0: `weellm/pipelines/weebasepipeline.py` lines 289-371 (`from_pretrained`, VRAM/RAM budgets) and 856-889, 1019-1020 (meta-tensor handling).

Evidence types: installed-source inspection, and CPU tests (`tests/unit/test_images_edit_endpoint.py` drives the real SDK over a loopback uvicorn server; `tests/unit/test_composite_transforms.py` exercises the resize and dilation paths).

## Findings

### OpenAI SDK 3.13.0 request shape

- `images.edit` builds `multipart/form-data` through `extract_files(body, paths=[["image"], ["image", "<array>"], ["mask"]])`. The client uses `array_format="brackets"`, so a list of images becomes repeated `image[]` parts in list order, and a single image becomes one `image` part.
- Text fields (`prompt`, `model`, `n`, `size`, `response_format` and any `extra_body` field such as `seed`) are sent as plain form parts without a `Content-Type` header.
- The API key is sent as `Authorization: Bearer <key>`.
- Consequence: the served endpoint accepts either `image` or `image[]` but never both in one request (the order would be ambiguous), rejects a text part that carries a content type, and compares the Bearer credential through the WP12-A1 constant-time service-key path.

### python-multipart 0.0.32 limits

- `MultipartParser(boundary, callbacks, max_size=inf, max_header_count=8, max_header_size=4224)`. `max_size` defaults to unbounded; the per-part header count and header-line size are bounded by the module defaults.
- The endpoint therefore sets every bound explicitly: `max_size` equals the route's request-body limit, `max_header_count=2` (only `Content-Disposition` and `Content-Type` are allowed), `max_header_size=1024`, and each part is capped in the data callback (image bytes, prompt bytes, 64-byte short fields). The streaming loop also counts raw bytes, so a body that exceeds the limit fails with 413 before parsing completes.

### Pillow 12.3.0 resize

- `Resampling.NEAREST=0`, `LANCZOS=1`, `BICUBIC=3`.
- `Image.resize` converts `RGBA` to premultiplied `RGBa` before any non-nearest filter (line 2408). A source that is RGBA with opaque alpha is therefore converted to `RGB` before the BICUBIC resize and back to `RGBA` afterwards. The composite path already refuses any alpha below 255, so this is lossless.
- NEAREST at an exact 2x downscale samples the odd source pixels, so a one-pixel feature at an even coordinate disappears. `plan_sent_edit` refuses a mask whose downscaled form is empty (`composite_resolution_mask_lost`) instead of sending an empty edit region; a CPU test covers the single-even-pixel case.
- `Image.getdata` is deprecated in this Pillow; tests count pixels through `histogram()` instead.
- Determinism: the verifier re-derives the sent source digest by re-running the same downscale. That equality holds for the same Pillow build; a different Pillow version could change BICUBIC output and would then fail re-verification closed. This is recorded as a risk, not a guarantee.

### Diffusers offload versus WeeLLM streaming

- `DiffusionPipeline.enable_model_cpu_offload` calls `remove_all_hooks()`, moves the whole pipeline to CPU with `self.to("cpu")`, and then installs one `cpu_offload_with_hook` per component in `model_cpu_offload_seq`. Both pinned pipelines declare `"text_encoder->transformer->vae"`. `enable_sequential_cpu_offload` follows the same pattern with per-module hooks.
- WeeLLM `from_pretrained` constructs every component as a streamer whose parameters are meta-tensor placeholders; it streams real weights from RAM to VRAM under `vram_budget_gb` and `ram_budget_gb`. Its `_patch_to` deliberately skips meta tensors, and it overrides the VAE `device` property.
- Combining them would let Diffusers' hooks move and reload modules that WeeLLM owns and that hold meta parameters. Nothing in either codebase coordinates the two mechanisms, and the project has no evidence of the combination.
- Conclusion (source inspection only): with the pinned stack, Diffusers model or sequential CPU offload is not a supported option for the FLUX.2 Klein and Qwen-Image-2.1 adapters. WeeLLM's own budgets are the offload control; they are already explicit profile fields and are recorded in the qualification evidence. SDXL uses a plain Diffusers pipeline and keeps its existing `enable_model_cpu_offload` setting.

## Decision impact and tradeoffs

- Decision 34 is implemented as a precise load-time refusal: `enable_model_cpu_offload: true` on a `flux2_klein_native_mask` or `qwen_image_2_1` route fails with a message that points to `resources.gpu_vram_budget_bytes` and `resources.ram_budget_bytes` (B3; pre-B3 `weellm_vram_budget_gb` and `weellm_ram_budget_gb`). The alternative, a best-effort call to the Diffusers API, was rejected because it could corrupt the streamed components without an error. This is a PM decision approved, decision 159.
- Decision 35 restores the editor output with BICUBIC (never Lanczos, as requested), after the RGB conversion above, and composites inside the mask only; outside pixels are the exact source.
- Decision 30 dilation applies `mask_dilation_px` passes of a 3x3 `ImageFilter.MaxFilter` (chessboard distance, never past the border) and is counted twice in the composite cost bound.
- See `implementation-notes.md`, "R2 WP12-A2".

## Validation still required

- A live FLUX.2 or Qwen-Image run with a profile that lowers the WeeLLM budgets, to measure the real memory/time trade-off: `not_run`.
- A live served Images Edit call through `editor-serve` on GPU (WP12-B): `not_run`.
- Cross-Pillow-version determinism of the BICUBIC downscale: not tested; a version change should be treated as a re-verification risk.

## Round 2 addendum (WP12-A2 QA fixes, 2026-09-26)

Installed-source inspection plus CPU tests on Windows; no GPU, network or download.

### Pillow 12.3.0 PNG structure

- `PIL/PngImagePlugin.py` lines 76-90 (`_MODES`): a 16-bit RGB, LA or RGBA PNG opens as the 8-bit `RGB` or `RGBA` mode, so the decoded image no longer shows the declared depth. A 16-bit greyscale PNG opens as `I;16`.
- Lines 689-697 and 810-831: `n_frames` comes from the `acTL` chunk. A single-frame APNG (`acTL` with one frame plus `fcTL`) reports `n_frames == 1` and `is_animated == False`; two saved frames report `n_frames == 2`.
- Consequence (QA P2-1 and P3-8): the served mask decoder and `canonical_rgba8` read the PNG chunk structure themselves (`image_headers.read_png_structure`, IHDR bit depth and any `acTL`, `fcTL` or `fdAT` chunk) instead of trusting the decoded mode or `n_frames`.

### Diffusers 0.41.0.dev0 FLUX.2 Klein prompt length

- `pipelines/flux2/pipeline_flux2_klein_inpaint.py` lines 255-284 (`_get_qwen3_prompt_embeds`): the prompt is rendered with `apply_chat_template(..., tokenize=False, add_generation_prompt=True, enable_thinking=False)` and then tokenized with `padding="max_length", truncation=True, max_length=max_sequence_length`. The default is 512 (lines 261, 514 and 850).
- A longer templated prompt was therefore silently cut. The local FLUX tokenizer (`Qwen2Tokenizer`) adds 12 template tokens.
- Consequence (QA P2-2): the FLUX adapter passes `max_sequence_length=512` explicitly and counts the templated prompt with the pipeline's own tokenizer and the same template arguments before compute; a longer prompt is `prompt_too_long`.

### tokenizers 0.23.2 added tokens

- `tokenizers/__init__.pyi` line 1116 (`Tokenizer.get_added_tokens_decoder`): returns `{id: AddedToken}`. The pinned Qwen-Image-2.1 tokenizer has 26 added tokens, ids 151643-151668. Most are special; `<think>`, `</think>`, `<tool_call>` and similar markers are not.
- Consequence (QA P3-1): the Qwen reserved-token refusal reads this table from the loaded tokenizer instead of a hand list, and refuses all 26 (PM decision approved, decision 159 for the non-special ones).

## Index update

Indexed as N039 in [README.md](README.md).
