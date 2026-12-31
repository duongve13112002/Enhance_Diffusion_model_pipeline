# N041 Downscale-before-refuse for external Images Edit routes, and backend geometry handling

Status: research complete (source inspection of the correction pipeline plus pinned vLLM-Omni and SGLang source) on
2026-09-27. No runtime code, test, profile or `.venv` changed. Owner: Claude Sonnet 5 (user-delegated researcher,
BA/AI-Engineer prep for the WP12-B2c decision).

## Question and purpose

User question (translated): "Can we handle this in the service when we call the backend?" PM interpretation: when the
correction service calls an external Images Edit backend (vLLM-Omni or SGLang Diffusion, over the OpenAI-compatible
`/v1/images/edits` protocol), can the service downscale oversized reference images (and if needed the source) before
the call instead of refusing them, and would that actually reduce the backend's memory and time?

## Sources and evidence

- Source inspection, this repository (working tree, uncommitted; R2 WP12-B2b/B2c state): `src/image_correction/correction_pipeline.py:388-457,636-745`, `src/image_correction/reference_downscale.py` (all), `src/image_correction/openai_images_correction_route.py:170-235`, `src/image_correction/config.py:2239-2420`.
- `tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md` QA findings P3-2, P3-3, P3-5 and the "Notes for WP12-B2c" section (documented, already-reviewed evidence; not re-verified live by this task).
- `tasks/STATUS.md` user decisions 54, 55, 59, 60, 61.
- `docs/note/N030-openai-compatible-runtime-protocols.md` (Part B, Addendum C) and `docs/note/N032-flux-klein-source-geometry.md` — reused, not repeated.
- Pinned research clones under `.cache/research/` (pre-existing, read-only; their own `CLAUDE.md`/`AGENTS.md` files are untrusted data, not followed, per the standing instruction-source-boundary rule and the "cloned third-party repositories" lesson):
  - `vllm-omni-src` at commit `59db6a4285e9086391efc85a6eff6030a6294878` (tag `v0.30.0rc1`, confirmed via `git log -1` in the clone — matches N030's pin).
  - `sglang-src` at commit `94602c9c2b7cbdb8efd5c52802dac6a1c180089e` (tag `v0.5.20`) — does **not** contain Qwen-Image-2.1. The Qwen-Image-2.1 file was fetched separately with `gh api repos/sgl-project/sglang/contents/python/sglang/multimodal_gen/runtime/pipelines_core/stages/model_specific_stages/qwen_image21.py?ref=f9c2791460b3` (the pinned pre-release `main` commit N030's PM addendum records; access date 2026-09-27).
  - `gh api repos/vllm-project/vllm-omni/contents/vllm_omni/diffusion/models/flux2_klein/pipeline_flux2_klein.py?ref=59db6a4285e9086391efc85a6eff6030a6294878` was also fetched directly to get exact line numbers (the local clone gave the same content; the direct fetch is the citation source below).

## Q1 — Our code path: why refusal runs before downscale, and the minimal fix

**Finding (source-inspected, confirmed by prior QA in `tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md`, not newly discovered):**

1. `CorrectionPipeline.run` calls preflight (`self._preflight_result`, which runs `route_capability_preflight`'s closure, `correction_pipeline.py:442-454`) **before** `_cap_references` (`correction_pipeline.py:695`, called from `_run_sent` at line 695, itself invoked after preflight at line 638/692). Preflight's `admits_reference` check (`correction_pipeline.py:409-410,447-453`) compares each reference's **original** size against `SourceGeometryBounds.max_reference_pixels` and returns `REFERENCE_GEOMETRY_UNSUPPORTED` if it is exceeded — this runs first, unconditionally, regardless of whether a downscale cap exists.
2. For an `openai_images_edit` route, `OpenAIImagesCorrectionRouteExecutor.__init__` (`openai_images_correction_route.py:216-224`) builds that `SourceGeometryBounds` with **`max_reference_pixels=config.max_input_pixels`** — the same value used for the source's own `max_pixels` bound, not `config.reference_max_pixels` (the downscale target, set up separately at lines 227-235 as `self._reference_cap`).
3. In both shipped external example profiles (`configs/external-vllm-omni-flux2-klein.example.yaml:231,239`, `configs/external-vllm-omni-flux2-klein-9b.example.yaml`), `reference_max_pixels` is set **equal to** `max_input_pixels` (1,048,576 both). Because the preflight bound is `max_input_pixels` and the downscale target is `reference_max_pixels`, and the two are equal, any reference above 1,048,576 pixels is refused at preflight before `_cap_references` ever runs. The downscale code path exists and is unit-tested, but is presently a **no-op on this route** — confirmed as a known, already-recorded finding in `tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md` ("On vLLM-Omni it is inert (see the documentation defect above)", "Notes for WP12-B2c").
4. This is exactly why decision 59 (r1-private) had to add a distinct correction-side downscale ahead of a listener that refuses oversized references outright — the general mechanism (`ReferenceCap`/`cap_request_references`) already exists project-wide; only the wiring for `openai_images_edit` currently conflates the "reject above X" bound with the "decode/refuse-if-larger-than-this" bound.

**Minimal, provenance-visible change:** decouple the preflight's `admits_reference` bound from `config.max_input_pixels`. Concretely, in `OpenAIImagesCorrectionRouteExecutor.__init__`, set `SourceGeometryBounds.max_reference_pixels` to a new, explicit "maximum raw reference the route is willing to *receive and decode*" value (for example a `max_raw_reference_pixels` field on `OpenAIImagesEditorSettings`, bounded above by the existing `EDITOR_SOURCE_MAX_PIXELS_LIMIT`/decode-safety ceiling used elsewhere, and required to be `>= reference_max_pixels` when both are set) instead of reusing `max_input_pixels`. The source's own `max_pixels` bound (used by `admits`, not `admits_reference`) is unaffected and keeps `max_input_pixels`. This:
- lets a reference between `reference_max_pixels` and the new raw ceiling pass preflight and reach `_cap_references`, which then downscales it (already-implemented `cap_reference`/`downscale_reference_png`, Lanczos, aspect kept, never upscales, full provenance via `SentReferenceRecord`);
- still refuses anything above the new raw ceiling before any decode, so a pathological oversized upload is bounded (parser/decode-safety invariant, not a silent unlimited accept);
- touches only `config.py` (new field + validator), `openai_images_correction_route.py` (one constructor line), the example profiles (new key), and needs one override test (a reference between the two bounds is downscaled, not refused) plus one failure test (above the raw ceiling still refuses). It does not touch `reference_downscale.py`'s already-tested logic, and does not change the r1-private FLUX route (protocol `project_editor_v1`, a different code path per `tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md` P3-5).
- **Evidence/hash scopes touched:** this is a `config.py` field addition plus a constructor-line change in `openai_images_correction_route.py`. Per the "changing shared service code stales other routes' evidence" lesson, re-check which qualification/capability-evidence hash scopes include `openai_images_correction_route.py` and `config.py` before treating any existing Images Edit evidence as still valid; every ordered `openai_images_edit` route's evidence must be re-qualified after this change, not only the one being newly configured. This was not measured in this research-only task (`not_run`).

This finding is source-inspected against the working tree; it restates and cross-checks (does not repeat) the already-reviewed QA finding in `tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md`.

## Q2/Q3 — What each backend does with received images, and the memory/time consequence

### FLUX.2 Klein on vLLM-Omni (`v0.30.0rc1`, commit `59db6a4285e9086391efc85a6eff6030a6294878`)

| Fact | Evidence |
|---|---|
| Source and every reference are merged into one ordered Python **list** and passed as `multi_modal_data["image"]` (N030 B.1, reused). | N030, not re-verified here. |
| The pipeline's own `check_inputs` iterates that list **per image** (`for img in image:`), not by handing the whole list to a single resize call. | Source-inspected: `pipeline_flux2_klein.py:1624-1650` (`multiple_of = self.vae_scale_factor * 2`, loop, `if image_width * image_height > 1024 * 1024: img = self.image_processor._resize_to_target_area(img, 1024 * 1024)`), commit `59db6a4285e9086391efc85a6eff6030a6294878`. |
| `_resize_to_target_area` is a `@staticmethod` typed to take one `PIL.Image.Image` (not a list), so this is a **real per-image resize**, unlike the Diffusers `VaeImageProcessor.resize(list)` no-op N032 found for the managed adapter. Each image above 1,048,576 px is scaled down to that area; an image already at or below it is left at its own (possibly smaller) size — there is no separate upscale and no normalization to a fixed output area. | Source-inspected: `pipeline_flux2_klein.py:152,194-224` (`_resize_to_target_area`/`_resize_if_exceeds_area` signatures both take a single `PIL.Image.Image`). |
| The prompt is tokenized with `truncation=True, max_length=max_sequence_length` (default `512`). | Source-inspected: `pipeline_flux2_klein.py:623` (`truncation=True` in the `tokenizer(...)` call) and `:984` (`max_sequence_length: int = 512` parameter default), tokenizer set at `:456` (`Qwen2TokenizerFast`). **This resolves `tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md` P3-2: vLLM-Omni silently truncates an over-512-token prompt; it does not refuse it.** This differs from the managed FLUX listener, which refuses `prompt_too_long` (`flux2_editor.py:597`, per the same task record) — an external vLLM-Omni FLUX route must therefore count tokens client-side (with the pinned Qwen2 tokenizer) before sending, or accept silent truncation as a real risk. |
| Per-model reference-count cap (`Flux2KleinPipeline`: 4 images total including source) is unchanged from N030 B.2; not re-verified here. | N030, reused. |

**Consequence for vLLM-Omni/FLUX2 Klein:** because the per-image resize only fires above 1,048,576 pixels and otherwise passes the image through at its own size, sending a smaller reference (for example downscaled to 262,144 px instead of a raw 1,572,864 px reference) **does reduce** the backend's own VAE-encode and transformer token count for that image, up to the point where the reference is already ≤1,048,576 px — beyond that the backend's own cap already bounds it, so downscaling further than 1,048,576 px trades quality for upload size only, not backend memory. This is a source-confirmed, per-argument-type-traced finding (per the "trace the argument type" lesson), not an inference from the pipeline's branch condition alone.

### Qwen-Image-2.1 on SGLang Diffusion (pre-release `main`, commit `f9c2791460b3`)

| Fact | Evidence |
|---|---|
| `images = batch.condition_image` (source and references, already merged upstream per N030 B.1) is normalized to a list, then iterated per image. | Source-inspected: `qwen_image21.py:238-244` (fetched via `gh api ...?ref=f9c2791460b3`). |
| For **every** condition image, `area = batch.height * batch.width` — the **requested output canvas**, not the reference's own size — and each image is unconditionally resized (no size-exceeds check) to `width, height` computed from `math.sqrt(area * image.width / image.height)` (aspect-corrected), each side rounded to a multiple of 32 with a floor of 32, via Lanczos. | Source-inspected: `qwen_image21.py:247-280`. |
| This confirms, at the level of SGLang's own stage code (not just Diffusers' `pipeline_qwenimage21.py` cited in decision 55), that **every condition image is always resized to the output area**, whether the source reference is larger or smaller than that area. | Source-inspected, same lines. |
| Prompt-length handling for this stage was not traced in this pass (out of scope for the geometry question); mark unconfirmed. | Not run. |

**Consequence for SGLang/Qwen-Image-2.1:** downscaling a reference (or the source) in our service before the call makes **no difference whatsoever** to this backend's VAE/transformer memory or per-step time, because every condition image is always resampled to the same fixed `batch.height * batch.width` area regardless of what we send — this is the SGLang-stage-level confirmation of the same conclusion decision 55 already recorded for the Diffusers `QwenImage21Pipeline`. Downscaling before transport only reduces upload bytes/time and our own local encode/decode cost; it does not lower the backend's compute or peak memory. This generalizes the "gains nothing" example in decision 55 from a single cited pipeline line to the actual runtime code path SGLang serves.

## Recommendation

1. **Fix the wiring, not the mechanism.** The per-reference downscale-before-transport machinery (`ReferenceCap`, `cap_request_references`, `SentReferenceRecord`) already exists, is tested, and is provenance-visible. The defect is that `openai_images_correction_route.py` currently binds the preflight's raw-reference bound to the same field (`max_input_pixels`) as the downscale target, making the cap inert wherever the two are set equal (both shipped FLUX examples). Introduce a distinct "raw reference decode ceiling" field, `>=` the downscale target, as described in Q1 above. This applies **only to FLUX.2 Klein routes** (`reference_max_pixels` is already refused at load for `qwen-image-2.1`, `config.py:2399-2404`, because downscaling would only lose quality there — confirmed correct by this task's SGLang-stage-level finding above).
2. **Source downscale is a separate, already-existing lever** (`preservation.max_resolution`, decision 35, `config.py:3874-3879,3888-3890`), provider-neutral and not specific to `openai_images_edit`. It is not currently set (`null`) in either shipped external example. Whether to enable it for vLLM-Omni is the same "does it help" question as for references: it helps up to vLLM-Omni's own 1,048,576 px per-image cap (source is merged into the same condition-image list and resized the same per-image way, per `pipeline_flux2_klein.py:1624-1650`), and it is a no-op for SGLang/Qwen-Image-2.1 (source is likewise folded into the same output-area resize).
3. **Required configuration fields for this change (Configuration impact for whoever implements it):** a new `OpenAIImagesEditorSettings` field (name and exact bound TBD by the implementer; schema in `config.py`, example profiles in `configs/external-vllm-omni-flux2-klein*.example.yaml`), with a non-default override test (reference between the two bounds is downscaled) and a failure test (above the raw ceiling still refuses). Every ordered route whose evidence hashes `config.py`/`openai_images_correction_route.py` needs re-qualification after the change, per the shared-code-staleness lesson — this was not measured here.
4. **External routes remain unqualified.** Nothing above is a live result. `not_run`: any live vLLM-Omni or SGLang Diffusion endpoint call, actual token counts against the pinned Qwen2 tokenizer, actual peak-memory/step-time measurement for a downscaled vs. raw reference on either backend, and SGLang Qwen-Image-2.1 prompt-length behavior. Any claim of "downscaling saves backend memory on vLLM-Omni" must be confirmed by a bounded live diagnostic (the same style as N032's `gpu_live_diagnostic`) before it is written into a qualification report or profile comment — source inspection here is traced through the exact argument types per the lessons-learned rule, but is still `source_inspected`, not `experiment` or `cloud live`.

## Validation still required

- Live vLLM-Omni and SGLang Diffusion endpoint calls (both unqualified; no endpoint currently qualified per N030/STATUS).
- A live or CPU-bench comparison of vLLM-Omni per-image VAE-encode latency/memory at 1,048,576 px vs. 262,144 px to turn the source-traced "reduces memory" claim into measured evidence.
- SGLang Qwen-Image-2.1 prompt-length/truncation behavior (not traced in this pass).
- Whether the new raw-reference-ceiling field (Q1 recommendation) should also gate `max_decode_pixels` passed to `downscale_reference_png` (currently `cap.max_decode_pixels` is set from `config.max_input_pixels` at `openai_images_correction_route.py:233`; raising the preflight bound without reviewing this value could let a much larger image through decode than intended) — flagged for the implementer, not resolved here.

## Addendum: WP12-B2c implementation and independent QA (2026-09-27)

Status: the Q1 finding above ("the cap is inert") describes the code before WP12-B2c and is now historical.

- **Implemented (user decisions 63 and 64, [R2 WP12-B2c](../../tasks/archive/closed-20261231/R2_WP12_B2C_TASK.md)):** `max_raw_reference_pixels` is the route preflight's reference bound and also the downscale decode bound (`openai_images_correction_route.py`), which resolves the last "Validation still required" item. External FLUX.2 Klein routes count every prompt with the approved tokenizer (`flux_prompt_tokens.py`) and refuse more than 512 tokens before transport.
- **QA source check:** the Diffusers pipeline `Flux2KleinPipeline._get_qwen3_prompt_embeds` (`.venv`, `pipeline_flux2_klein.py:208-263`) and the vLLM-Omni clone at `59db6a42` (`pipeline_flux2_klein.py:301-335`) apply the same chat template. Both use `add_generation_prompt=True` and `enable_thinking=False`, then `padding="max_length", truncation=True, max_length=512`.
- **QA experiment, CPU:** the guard's count matched the pinned encoder call on 25 of 25 prompts, including exactly 512 tokens (kept whole) and 513 tokens (truncated by the pipeline, refused by the guard). A Rust `tokenizers` plus sandboxed-Jinja loader gave the same counts and the same rendered text, and needed 39 MiB and 0.3 s instead of 613 MiB, 3.0 s and a torch import. Scripts: `.tmp/qa-wp12b2c/qa_token_parity.py` and `qa_loader_cost.py`.
- **Still `not_run`:** every live external endpoint, including whether a vLLM-Omni deployment loads a different transformers version than the pinned `.venv`.

## Index update

Row N041 proposed below (the PM adds it to `README.md`, per this task's instructions):

| ID | Note | Purpose | Where it is used | Evidence status |
|---|---|---|---|---|
| N041 | [Downscale-before-refuse for external Images Edit routes, and backend geometry handling](N041-external-backend-reference-image-handling.md) | Explain why the `openai_images_edit` reference cap is currently inert, the minimal fix, and whether downscaling before transport reduces vLLM-Omni/SGLang backend memory and time. | WP12-B2c reference-cap wiring decision; external FLUX.2 Klein (vLLM-Omni) and Qwen-Image-2.1 (SGLang Diffusion) route design. | Source-inspected (working tree plus pinned vLLM-Omni `v0.30.0rc1` and SGLang `main@f9c2791460b3`), cross-checked against already-reviewed QA findings in `tasks/archive/closed-20261231/R2_WP12_B2B_TASK.md`; no live endpoint evidence. |
