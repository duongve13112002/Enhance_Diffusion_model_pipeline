# Per-reference size for FLUX.2 Klein and Qwen-Image (decision 447, research step)

Task: R3-MULTIREF-SIZE (branch `r3-multiref-size-20261022`, base `20eb51fd`). Requirements: R-261 (reference contract). User words (decision 447): do option D now, before the decision-439 rerun resumes: every reference keeps its own size instead of the first one's; check the Qwen-Image flow for the same problem. Research only. No code was changed, no GPU step, no download, no network call. The BFL model cards and the `black-forest-labs/flux2` repository were not read (network not allowed); the model-level answer comes from the pinned Diffusers source, which cites the BFL code.

Runtime read: `.venv` Diffusers `0.41.0.dev0`, commit `e0118ade2f60234c41bacf40330a7e2f61108849` (from `direct_url.json`). Two probes ran on CPU with tiny tensors and no model: `.tmp/r3-multiref-size/probe_ids.py` and `probe_crop.py` (scratch, removed before handoff; results quoted below).

## Answers

| # | Question | Answer |
|---|---|---|
| 1 | FLUX model level | Yes. The transformer takes every reference as its own token block. Each block has its own height and width and a distinct time coordinate (`10, 20, 30, ...`), so differently sized references are native. |
| 2 | Where one size is forced | Only in the **native-mask inpaint pipeline** (`Flux2KleinInpaintPipeline`), which is upstream Diffusers code, not ours. It sizes the whole reference list from `image_reference[0]` and crops the rest to it. The regular `Flux2KleinPipeline` (generation with references, global edit) loops per image at each image's own size (read in the pinned source). vLLM-Omni is reported to do the same (N041), but that was not re-read from its source. |
| 3 | Qwen | No forcing. Each condition image is resized to its own aspect-preserving size from one area target, never cropped, padded or refused for being a different size. |
| 4 | Our guard | `require_uniform_reference_sizes` (`reference_downscale.py:129`) is route-agnostic: it refuses mixed sizes on every FLUX route that declares `reference_max_pixels`, including routes whose pipeline would handle them. |

## Research evidence

Classes: documented, code inspection (source-verified), experiment (CPU probe), assumption.

| Question | Source (file:line, version) | Read | Finding | Class |
|---|---|---|---|---|
| Q1 position ids per reference | `diffusers/pipelines/flux2/pipeline_flux2_klein_inpaint.py:366-428` (`_prepare_image_ids`), Diffusers `e0118ade2f60` | raw | Takes a list of latents of different `height`/`width` ("with different dimensions", docstring :375). Latent `i` gets time coordinate `10 + 10*i`, then its own `(h, w)` grid. A `(B_i, C, H, W)` entry with `B_i` not equal to 1 or the batch size becomes `B_i` blocks of one shape, each with its own time coordinate (:408-424). | code inspection |
| Q1 packing | same file `:622-665` (`prepare_image_latents`) | raw | Encodes each list entry with the VAE, packs it, concatenates along the sequence axis. Entries may differ in size. | code inspection |
| Q1 CPU check, mixed sizes | `_prepare_image_ids([src 8x8, portrait 8x6, landscape 6x8], 1)` | probe | Shape `(1, 160, 4)`, time coordinates `[10, 20, 30]`. Mixed sizes are accepted. | experiment |
| Q1 CPU check, same size | `_prepare_image_ids([src, (2,C,6,6)], 1)` vs `[src, (1,C,6,6), (1,C,6,6)]` | probe | Ids are `torch.equal` at batch size 1 (shape `(1, 136, 4)`). Batch size 2 differs; irrelevant, because the adapter refuses a reference call with more than one item (`flux2_editor.py:407-411`). | experiment |
| Q1 upstream non-inpaint pipeline | `pipeline_flux2_klein.py:762-811`; `pipeline_flux2.py:887-927` | raw | Per image: own `img.size`, resize to 1 MP only if above (`_resize_to_target_area`, LANCZOS, `image_processor.py:108-116`), floor to 16, `preprocess(..., resize_mode="crop")` at that image's own size (a crop of at most 15 px), then `prepare_image_latents(images=[...])`. The BFL `flux2` repository is cited in that file only for `concatenate_images` (`image_processor.py:~156`), not for this loop. | code inspection (BFL repo and model card not read) |
| Q2 where the inpaint pipeline forces one size | `pipeline_flux2_klein_inpaint.py:1037-1056` | raw | `img_reference = image_reference[0]`; `raw_ref_h, raw_ref_w` from it (:1037-1038); `image_reference_width/height = floor16(first)` (:1048-1049); one `preprocess(image_reference, h, w, resize_mode="crop")` for the whole list (:1051-1056). | code inspection |
| Q2 the 1 MP resize does not run for our input | `:1040-1046`; `diffusers/image_processor.py:463-520` (`VaeImageProcessor.resize`) | raw | `resize` handles PIL, `torch.Tensor`, `np.ndarray` only; a list is returned unchanged. Matches N032. | code inspection |
| Q2 crop semantics | `diffusers/image_processor.py:685-690` (`preprocess`); `pipelines/flux2/image_processor.py:125-153` (`_resize_and_crop`) | raw | Each list item goes to the centre crop to `(width, height)`; no resize. A larger item loses its borders, a smaller one is padded black. | code inspection |
| Q2 measured distortion today | `probe_crop.py`, `Flux2ImageProcessor(vae_scale_factor=16)`, refs 1248x832 and 832x1248 with no zero pixel | probe | Landscape first: the portrait reference is cropped to 832x1248 -> 1248x832 with **33.3 % black padding and 66.7 % of its source pixels kept**. Portrait first: the same for the landscape reference. Per-reference preprocessing: 0.0 % padding, each at its own 16-floored size. | experiment |
| Q2 ownership | `.venv/.../direct_url.json` | raw | The file is the upstream Diffusers commit pin; the project does not own or edit it. `verify_pinned_diffusers` pins the commit (`flux2_editor.py:894`). | code inspection |
| Q2 our call | `flux2_editor.py:437-438` | raw | `kwargs["image_reference"] = list(items[0].references)`. `_load` (:491-512) is the single place every FLUX inpaint pipeline passes through (WeeLLM GGUF loader and `load_safetensors_pipeline`), after `_validate_native_inpaint_call`. | code inspection |
| Q2 regular routes already per size | `flux2_image_backend.py:159-199` (generation), `:423-448` (global edit, `images=[source, *references]`), `:333-347` | raw | Both routes call `Flux2KleinPipeline` with a flat list. No size-equality check exists in the backend. | code inspection |
| Q2 vLLM-Omni FLUX | N041, `pipeline_flux2_klein.py:1624-1650` @ vLLM-Omni `59db6a4285e9` | summary | Per-image loop, same as the regular Diffusers pipeline. | documented (our note N041; not re-read upstream) |
| Q2 VRAM per token | `docs/editors.md:~320-327`, measured 8 GB, 3 references: 1536x1024 (18,432 ref tokens) 7,272 MiB, 179 s; 1248x832 (12,168) 5,988 MiB, 146 s; 624x416 (3,042) 4,298 MiB, 108 s | summary | About 0.19-0.20 MiB per reference token between the measured points (derived here). Latency includes a cold load. | documented (derived slope: assumption) |
| Q2 aggregate bound | `flux2_editor.py:402-403`, `:577-584`; `configs/dev.yaml:988` (3,145,728) | raw | The aggregate raw-pixel budget already bounds the sum of reference tokens, whatever the per-reference sizes. 3,145,728 px = 12,288 tokens, the envelope measured at 5,988 MiB. | code inspection |
| Q3 Qwen model level | `pipelines/qwenimage21/pipeline_qwenimage21.py:652-663`, `:712-720` | raw | Per image: `calculate_dimensions(output_resolution**2, w/h)` (:148-156, aspect kept, each side rounded to 32), `resize` for the text encoder and `preprocess(...).unsqueeze(2)` for the VAE at that size; `img_shapes` lists one shape per image, then the target. No crop, no pad. Same for `qwenimage/pipeline_qwenimage_edit_plus.py:697-706` (area 384x384 for the VLM, 1024x1024 for the VAE). | code inspection |
| Q3 SGLang | N041 (`qwen_image21.py:238-280` @ `f9c2791460b3`) | summary | Same per-image rule, but the area is the requested output canvas. | documented (our note; not re-read) |
| Q3 our Qwen adapter | `qwen21_editor.py:765-782` (`edit_batch`), `:789-805` (kwargs), `qwen_condition_size.py:30-39, 150-171`, `qwen21_editor.py:346-357` (RoPE frames) | raw | Passes `[source, *references]` unchanged. The only equality checks are `item.source.size == first_size` and the aggregate pixel budget; references may differ. `condition_dimensions` already plans a size per input. Height and width are passed explicitly, so the pipeline's "size from `image[-1]`" default is not used. `reference_max_pixels` is refused for `qwen-image-2.1` (`config.py:4014-4019`, binding validator: "resizes every reference to the output area"), so `cap_request_references` and its uniformity check never run on Qwen. | code inspection |
| Q3 portrait + landscape numbers | `condition_dimensions` (probe) | probe | Resolution 1024: 768x1024 -> 896x1184, 1024x768 -> 1184x896, 1536x1024 -> 1248x832, 1024x1536 -> 832x1248. Resolution 640: 768x1024 -> 544x736, 1024x768 -> 736x544. Each keeps its own orientation; aspect error stays under 1 % here. | experiment |
| Q3 live evidence | `docs/editors.md` Qwen section | summary | No live Qwen run mixes orientations. 8 GB Qwen-Image is not run on the laptop (decision 280). | documented |
| Q4 correction guard | `reference_downscale.py:129-135, 350-376`; `correction_pipeline.py:1352-1379` | raw | `cap_request_references` checks planned sent sizes first and raises `reference_geometry_mismatch`, before any decode. Runs on every route with a `ReferenceCap`. | code inspection |
| Q4 listener and harness | `private_flux_evaluation.py:106-125` (listener refuses `reference_too_large`, `reference_size_not_multiple`, `reference_geometry_mismatch`); `flux2_private_http.py:1906-1933` (`_capped_reference_request`); `images_edit_qualification.py:764-770, 1009-1024` (refusal probes) | raw | The listener check applies to the mask capability only (`request.capabilities == self.capabilities`). The served report requires the mismatch refusal as a live probe, so a policy change reshapes that evidence. | code inspection |
| Q4 generation branch | sibling worktree `r3-gen-ref-downscale` (uncommitted): `config.py:~9055-9064`, `generation_reference_send.py` | raw, read-only | `size_policy: Literal["keep_first_size", "send_none"]`, justified by "the one-size rule of the pinned pipeline". Generation runs the regular pipeline (above), which has no such rule. | code inspection |
| Q5 byte stability | `pipeline_flux2_klein_inpaint.py:543-556` | raw | `_encode_vae_image` uses `sample_mode="argmax"`, so no RNG is consumed. Encoding N references as one batch (today) versus N batches of one (new) can differ in the last float bits on the GPU. | code inspection; the size of the difference is an assumption |

## The same problem on Qwen? No

The Qwen-Image-2.1 pipeline never forces one size. For a portrait plus a landscape reference at condition resolution 1024, the sources go in at 896x1184 and 1184x896, each with its own RoPE block and its own frame count (`condition_frames` already sums `max(latent_h, latent_w)` per image). The output canvas follows the source (`runtime_default`), because we pass height and width. Cost: tokens grow with each reference's own area, bounded by `max_total_reference_pixels` (1,048,576 in `qwen-image-2-1.example.yaml:387`). One thing to know: Qwen resizes every reference to the area target, so a small reference is *upscaled* (the client downscale cap is refused on Qwen). That is the model's design and not a size-forcing bug. **Label (PM answer 5): upstream behaviour, known by code inspection of `qwenimage21/pipeline_qwenimage21.py:652-663, 712-720`, not tested live.** No live portrait + landscape Qwen run exists; the 8 GB laptop cannot run Qwen-Image (decision 280), so the H200 round tests it (a small reference upscaled, portrait + landscape in both orders). No Qwen code changed: the Qwen routes declare `reference_size_policy: null` like `reference_max_pixels: null`, and `tests/unit/test_r3_multiref_size_policy.py` refuses a Qwen route that states either.

## What is actually wrong

1. **Only the native-mask inpaint pipeline** crops. Today it never happens in production: correction, the private HTTP harness, the served harness and the listener all refuse mixed sizes first (`reference_geometry_mismatch`). The fail-closed rule is therefore the whole protection, and it removes real functionality: a portrait plus a landscape reference cannot be used on the mask route at all.
2. **The same refusal is too strict on the regular routes.** Global edit and generation already encode each reference at its own size (vLLM-Omni is reported to; see the open item). Refusing mixed sizes there (correction applies it to every FLUX route with a cap) blocks inputs the model accepts. This is a guard whose reason ("the pipeline would crop") does not hold on those routes.
3. **The sibling generation branch** writes the false premise into a new config enum (`keep_first_size`). Generation uses the regular pipeline, so it can get `per_reference` immediately, with no adapter change.

## Proposed fix (smallest change that keeps the pin)

Do not edit site-packages (that would change the pinned-file identity). Fix it inside our adapter.

| File | Change |
|---|---|
| `flux2_editor.py` | In `_load` (single choke point, after `_validate_native_inpaint_call`) install a per-reference hook on the pipeline instance: a `Flux2ImageProcessor` subclass whose `preprocess` is intercepted only when `resize_mode == "crop"` and the input is a list of PIL images (the source path uses `"default"` or `"fill"`, `pipeline_flux2_klein_inpaint.py:990, 1015`). It runs the base `preprocess` once per item at `floor16(own size)` and returns a `_ReferenceSet` (a `list` of `(1,3,H,W)` tensors). A `prepare_image_latents` override flattens a `_ReferenceSet` into separate list entries; each entry then takes the existing `b_i == 1` branch with its own time coordinate. Verified: same-size ids are `torch.equal` to today's. A start-up self-check (like `_validate_native_inpaint_call`) refuses the pipeline if the hook points moved (`unsupported_runtime`), so a Diffusers re-pin fails closed. |
| `config.py` (route binding, near `reference_max_pixels` at :3844) | New validated value `reference_size_policy`: `one_size` (today) or `per_reference`, required explicitly in every committed profile (CLAUDE.md section 5, decision 315). `per_reference` is refused on a binding whose route is the native-mask inpaint pipeline unless the managed adapter declares the hook (capability, not inference from a filename). |
| `reference_downscale.py` | `ReferenceCap` gains the policy; `cap_request_references` skips `require_uniform_reference_sizes` under `per_reference`. The cap, the size multiple, the aspect tolerance and the records stay. |
| `private_flux_evaluation.py` | The listener takes the policy; under `per_reference` it keeps `reference_too_large` and `reference_size_not_multiple` (a non-multiple would be floor-cropped by up to 15 px) and drops only the mismatch refusal. |
| `flux2_private_http.py`, `images_edit_qualification.py`, `images_edit_served_evidence.py` | The harnesses and the served report's mismatch probe follow the policy (under `per_reference`, the second probe becomes an acceptance probe). |
| generation branch (other worktree, not touched) | Add `per_reference` to `size_policy`. Generation needs no adapter change. |
| Qwen | No code change. Optional: a CPU test pinning that `cap_request_references` never runs on Qwen and that `build_sizing_plan` accepts portrait + landscape. |

Effect:

| Aspect | Effect |
|---|---|
| Tokens | Per reference tokens = own area/256. Today = N x first-reference tokens. Equal when the areas are equal (probe: 6,144 vs 6,144 for 768x1024 + 1024x768; 8,112 vs 8,112 for 832x1248 + 1248x832). When the first reference is the smallest, the new total is larger; when the largest, smaller. |
| VRAM (8 GB) | About 0.19-0.20 MiB per reference token (derived from three measured points). The aggregate budget `max_total_reference_pixels` (3,145,728 on the 8 GB profiles, 12,288 tokens, 5,988 MiB measured) already bounds the sum, so no new envelope. |
| Latency | Grows with the sum of tokens; attention is quadratic in the total, so a larger total costs more than linearly. Same-size sets: unchanged. |
| Determinism | Same-size sets: identical ids and identical packed shapes. The VAE encodes N batches of one instead of one batch of N, so the last float bits may differ on the GPU. A pixel-identical output is **not** promised; the GPU plan measures the difference. |
| Quality | Removes the crop (33.3 % of the second reference's pixels lost) and the black padding (33.3 %) on the mixed case measured by the probe. |

## Requalification

Yes, GPU requalification of the FLUX evidence, and a wider set of stored reports goes stale than FLUX alone. Method: every module that holds a hash scope was imported and intersected with the 14 changed `src/image_correction` modules (`config.py`, `editor_service.py`, `external_openai_services.py`, `flux2_editor.py`, `flux2_private_http.py`, `flux2_reference_smoke.py`, `flux2_smoke.py`, `images_edit_qualification.py`, `images_edit_served_evidence.py`, `openai_images_correction_route.py`, `openai_images_editor.py`, `private_flux_evaluation.py`, `reference_downscale.py`, `runtime_pins.py`). Stale reports are refused at load (hash and schema checks), so this list is a planning matter, not a silent-acceptance risk.

| Scope (hash set) | Changed files it hashes | Stale | Required for the 8 GB FLUX generation route? |
|---|---|---|---|
| `images_edit_served_evidence` micro-batch (served report v8) | 13 of 14 (all but `flux2_reference_smoke.py`) | yes | **yes**: the FLUX Images Edit binding of the generation profile binds this report |
| same module, global-edit kind (v2) | the same 13 | yes | **yes**: the mask-free FLUX route (`flux2-klein-global-images-edit`) |
| `flux2_smoke._implementation_sha256` (FLUX base) | `flux2_smoke.py`, `flux2_editor.py` | yes | **yes**: bound by the served report |
| `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` (FLUX service) | `editor_service.py`, `flux2_editor.py`, `flux2_smoke.py` | yes | **yes**: bound by the served report |
| `flux2_private_http.IMPLEMENTATION_FILES` (FLUX private HTTP, 0.6) | 13 (all but `flux2_reference_smoke.py`) | yes | no for the generation profile (its routes bind served reports only); **yes** for the r1-private reference route |
| `flux2_reference_smoke.py` backend and probe digests | `flux2_editor.py`, itself | yes | no (reference route evidence only) |
| `images_edit_served_evidence` capacity-one (v5) | the same 13 | yes | no (Qwen capacity-one routes) |
| `qwen21_qualification` `HTTP_IMPLEMENTATION_FILES` | the same 13 | yes | no (Qwen routes) |
| `qwen21_qualification` `BASE_IMPLEMENTATION_FILES` | `flux2_editor.py`, `runtime_pins.py` | yes | no (Qwen routes) |
| `qwen21_qualification` `SERVICE_IMPLEMENTATION_FILES` | `editor_service.py` | yes | no (Qwen routes) |
| `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` (SDXL service) | `editor_service.py` | yes | no (SDXL route; bound by the served report of an SDXL binding) |
| `gemini_reference_smoke.IMPLEMENTATION_FILES` | the same 13 | yes | no (hosted Gemini reference route) |
| `gemini_smoke._implementation_sha256` | `config.py` | yes | no (hosted Gemini editor) |
| `embedding_live_smoke._IMPLEMENTATION_FILES` | `config.py` | yes | no (embedding service) |
| SDXL base (`editor_smoke.py`, `local_editor.py`, `resources.py`, `editor_contracts.py`) | none | no | no |

A Qwen, SDXL, Gemini or embedding report that is still wanted on the same checkout must be re-run too; none of that is needed for the FLUX generation route. Other points:

1. The pinned Diffusers files are untouched (the hook only reads their digests), so the commit pin itself is unaffected.
2. The qualified geometry was same-size references only; the new path is not covered by any existing report.
3. `tests/unit/test_evidence_hash_scopes.py` fails if a new module is missing from a scope, so the change adds no module.
4. Integration with the sibling branches rehashes the same scopes again (they edit `config.py` too); one requalification after the merge covers all.

Not needed: Diffusers re-pin, WeeLLM re-pin, model artifacts.

## GPU test plan (8 GB laptop, FLUX only, not run)

Setup: the r1-private FLUX reference route (`reference_max_pixels` 1,048,576; budget 3,145,728), 1024x1024 source (the qualified reference base), fixed seed and mask, a fresh child per run (single-use compute core). References are synthetic, no third-party content: a portrait 832x1248 and a landscape 1248x832 derived from one generated scene, plus a 624x416 landscape for the 3-reference case. Order: preflight and teardown follow the `gpu-live-run` skill (`nvidia-smi` before and after, board back to 0 MiB).

| Run | Code | References | Purpose | Check |
|---|---|---|---|---|
| A | current | single landscape | Baseline | peak, latency |
| B | current (a scratch driver calls the pipeline directly, bypassing the refusals, like the WP5 diagnostics; evidence type `gpu_live_diagnostic`) | landscape first + portrait | Show the "before": crop + pad | intercepted preprocessed tensor: pad fraction 0.333 |
| C | new | landscape first + portrait | The fix | each reference tensor is `floor16(own size)`; pad fraction 0; time coordinates `[10, 20, 30]`; peak; latency |
| C' | new | portrait first + landscape | Order independence | same checks; the two outputs differ only through attention order |
| D | new | two same-size references | Regression against the qualified path | ids and packed latents equal run to run with the old code (CPU compare of intercepted tensors); output pixel difference to the old-code run (expected tiny, report max and mean abs) |
| E | new | single landscape | Regression against A | output equal to A within the same tolerance as D |
| F | new | 832x1248 + 1248x832 + 624x416 (4,056 + 4,056 + 1,014 = 9,126 tokens; 2,336,256 px, inside the 3,145,728 budget) | Mixed 3-reference stress inside the budget | peak board <= 6 GiB budget and <= 6,114 MiB reference point; no OOM |

**Generation route (PM answer 2, same checks).** The 439 generation profile reaches the editor service's `POST /v1/images/edits` without a mask, and `Flux2ImageBackend` serves it with the regular pipeline. Code proof: `flux2_image_backend.py:201-206` (`select_regular`, called at `:214` for a mask-less `prepare_edit` and at `:316` by `_regular_call`, which both `generate_batch` `:369-384` and the mask-less `edit_batch` `:423-439` use); `_load` `:216-226` then asks `_load_pinned_weellm_pipeline(config, pipeline_name="Flux2KleinPipeline")` and refuses a call signature with `mask_image` (`:231`). The upstream class loops over the images, preprocessing each at its own size (`pipeline_flux2_klein.py:762-811`; an image above 1 MP is first scaled to 1 MP by `_resize_to_target_area`, which the inpaint path never does). `tests/unit/test_r3_multiref_size_policy.py::test_the_generation_route_loads_the_regular_per_image_pipeline` pins the class name, and `::test_the_regular_pipeline_never_gets_the_inpaint_hook` pins that the hook is not installed there.

| Run | Code | References | Purpose | Check |
|---|---|---|---|---|
| G | new | generation route (`/v1/images/edits`, no mask): landscape 1248x832 first + portrait 832x1248 | Mixed sizes on the regular pipeline | intercepted per-reference tensor size is the own size (x16 floor, no pad, no crop); position ids `10, 20, 30` with each grid; peak; latency |
| G' | new | generation route: portrait first + landscape | Order independence | same checks |
| G'' | new | generation route: two same-size references | Regression | tensors and ids equal to the pre-change run |

The hook on `prepare_image_latents`/the transformer call is a scratch driver (as for B), not product code.

Measurable checks (no eyeballing):
1. **Distortion:** a hook on `prepare_image_latents` records each tensor's shape and, on CPU, the black-pad fraction (pixels equal to `-1` in all channels) and the retained-source fraction. Pass: every reference has pad fraction 0 and its tensor size equals `floor16(own size)`. Run B must show the 0.333 the CPU probe measured.
2. **Position ids:** record `img_ids` at the first transformer call; pass when it equals the expected blocks (`10, 20, 30` with each reference's own grid).
3. **No worse than single-reference:** for D and E, tensor equality of the inputs, and the output pixel difference to the old-code run. For C and C', the edit stays inside the mask (the existing locality check, MAE outside the mask) and its MAE outside is not worse than run A. Semantic fidelity to the reference (does the object come from the second reference?) is a user-judged look, reported separately and not a gate.
4. **Resources:** peak board MiB and peak RSS from the existing samplers; latency split into worker startup and inference as in the served report.

Estimate: each run is one fresh child, about 50-110 s with 1024x1024 and references at the reference-route sizes (measured 108-179 s with three references including a cold load, 56 s for a plain 1536x1024 edit). 7 runs (A, B, C, C', D, E, F) x about 1.5-3 min = **14-20 GPU minutes**, plus about 10 minutes of preflight and report writing: **plan 30 minutes of laptop time**. The served/private-HTTP requalification after the fix (base, service, served, global-edit reports) is separate and is the larger cost: the earlier WP12-B2 re-runs took about 5-15 min per report; estimate **60-90 GPU minutes** in total, most of it not specific to this change.

## PM answers (2026-10-22) and the design as built

1. `reference_size_policy` (`one_size | per_reference`) is a required per-route profile value; a missing or invalid value is refused.
2. One FLUX requalification covers all routes, including the mixed generation-route runs G, G' and G'' above.
3. The instance hook is accepted; it binds to the pinned file hashes. No site-packages edit, no Diffusers re-pin.
4. This branch owns the guard change and the inpaint hook; the generation branch uses `per_reference` for the FLUX generation route. Integration: that branch merges first, this one rebases (both touch `config.py`).
5. Qwen upscaling a small reference is documented as upstream behaviour (code inspection), tested live only in the H200 round.

As built (CPU-tested; nothing run on a GPU):

| Piece | Where |
|---|---|
| Policy value, four places that must agree | binding (`OpenAIImagesEditBinding`, `OpenAIImagesEditConfig`), listener (`LocalEditorSettings`, `FluxReferenceListenerService`), adapter (`Flux2BackendConfig`), correction cap (`ReferenceCap.size_policy`); binding versus listener equality is checked at settings load |
| Guard | `cap_request_references` calls `require_uniform_reference_sizes` only under `one_size` |
| Listener | drops `reference_geometry_mismatch` under `per_reference`; the route capability id now includes the policy |
| Adapter | `_validate_reference_sizes`: `one_size` refuses mixed sizes, `per_reference` refuses a side that is not a multiple (would be floor-cropped) |
| Hook | `flux2_editor.install_per_reference_hook`, installed in `_load` only for `per_reference` on the native-mask pipeline; `verify_per_reference_hook_points` checks the class names and modules, `module_is_from_distribution`, and the LF-normalised SHA-256 of three Diffusers files (`runtime_pins.DIFFUSERS_REFERENCE_HOOK_FILES`) |
| Harnesses | HTTP report schema 0.6 records the policy; `images_edit_qualification` requires the mismatch probe only under `one_size` and refuses a capped listener without a known policy |
| Profiles | 19 YAML files; `per_reference` only on the r1-private listener and binding (our own code path, proven by the CPU tests); the EXTERNAL vLLM-Omni bindings (`linux-h200.yaml`, both examples) stay `one_size` (PM decision, fix round 1); null where the cap is null |

Findings during the build: (a) the first pinned digests were raw CRLF digests while the check normalises to LF; a test caught it and the values were recomputed LF-normalised (a Linux install of the same commit has LF files). (b) The hook leaves the source call alone and refuses any other `resize_mode="crop"` call shape. (c) The regular pipeline backend (`Flux2ImageBackend`) never installs the hook.

Not verified: GPU numerics (VAE batch of N versus N batches of one), real VRAM and latency with mixed sizes, Qwen upscaling, vLLM-Omni behaviour with mixed sizes (only N041 and code inspection).

## R3-Q2-EDITOR (decisions 448 A, 449; CPU-tested, nothing run on a GPU)

- **Mixed-size case (deferred P3-4).** Every `per_reference` served report whose listener serves, and whose binding sends, at least two references must carry exactly one `reference_mixed_sizes` case. It is an accepted request (a landscape `2u x u` plus a portrait `u x 2u`, `u = lcm(size multiple, 16)`, uniform test-owned PNGs) with a passing candidate check. It records the sent sizes read from the bytes, `expected_reference_tensor_sizes` (each own size floored to 16), the listener's size multiple and cap, and `pipeline_size_floor: 16`.
  - The loader (`images_edit_served_evidence.require_mixed_reference_case`) refuses a report unless the two sizes are one landscape and one portrait, every side is a multiple of the listener multiple and of 16, both fit the cap, and the expected tensor size equals the own size (no pad, no crop).
  - A route that does not qualify mixed sizes (`one_size`, one slot, no cap) must not carry the case. A cap that cannot fit the case refuses the plan.
  - Schemas: served v8 to v9 (TLS form v9 to v10), capacity-one v5 to v6 (TLS form v6 to v7). A capacity-one binding has no references, so the case never applies to it.
  - The 16 is the `Flux2ImageProcessor` default (`vae_scale_factor * 2`), source-verified in the installed Diffusers. `expected_reference_tensor_sizes` is the driver's expectation; the live tensor shape is run G of this note, `not_run`.
- **Reference tensor bound (deferred P3-5).** The finite-value scan reached `(args, kwargs)`, then the image list, then the `_ReferenceSet` at depth 3 and stopped one level short, so reference tensors were never checked. `_bounded_tensors` now always enters a `_ReferenceSet`, under the same 16-entry and 64-inspected limits (a set longer than 16 is scanned for its first 16 entries, the existing bound).
- **One-time scope (decision 449).** `image_generation.implementation_digest()` is the generation and global-edit evidence identity. It is checked at startup, on every `/v1/service-info` and on every edit request, and parsed 302 files with `ast.parse` and re-read them on every call. The closure and the file hashes are now computed once per process under a lock; the digest is the code loaded at startup (restart to pick up a change). The language-table digests stay live. A missing file raises `generation_scope_missing` and caches nothing.
  - Measured on this laptop (CPU, Python 3.12.10, 302 files, median of n runs): 8,571 ms per request before (n=10); 22.2 ms with only the file list cached and the bytes re-hashed (n=30); 0.84 ms frozen (n=500).
  - The frozen digest is byte-identical to the uncached algorithm (test).

## Open item: external vLLM-Omni per-reference handling

Status: open. The three external vLLM-Omni bindings keep `reference_size_policy: one_size` (the previous behaviour: correction refuses mixed sizes before transport). Reason: the claim that vLLM-Omni encodes each reference at its own size rests only on our summary note N041 (`pipeline_flux2_klein.py:1624-1650` @ vLLM-Omni `59db6a4285e9`), which this task did not re-read from the upstream source. To move any external binding to `per_reference`: read that file at the pinned revision (resize/crop per image, position ids, any server-side size forcing in the request path), record file:line here, then change the profile value; a live H200 mixed-size run on the vLLM-Omni server is a separate step.
