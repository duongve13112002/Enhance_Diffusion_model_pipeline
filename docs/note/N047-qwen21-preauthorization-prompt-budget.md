# N047: Qwen-Image-2.1 preauthorization prompt-budget boundary

Status: PM source inspection and approved implementation design, 2026-09-28. No new Qwen inference or external provider qualification. Used by `R2_QWEN21_PREFLIGHT_TASK.md` after FLUX baseline `ec1e31c`.

## Verified inputs

The installed distribution metadata matches Diffusers `0.41.0.dev0@e0118ade2f60234c41bacf40330a7e2f61108849`, WeeLLM `0.1.0@de0fa799329d24448fbdad65fcea57eaa6d653ba`, tokenizers `0.23.2` and Transformers `5.17.0`. PM read the installed source without importing GPU runtimes. N033 remains useful historical evidence, but its original WeeLLM pin `df785ea5` is not the current selected pin; do not copy it into new evidence.

- Diffusers `pipelines/qwenimage21/pipeline_qwenimage21.py`: raw image-conditioned template, system text, ordered `<imageN>` placeholders, tokenizer-derived system drop, `calculate_dimensions` and condition resolution. The image path does not use ordinary `apply_chat_template` to render the whole prompt; substituting that API changes tokenization.
- Diffusers `models/transformers/transformer_qwenimage21.py`, `QwenImage21Rope.forward`: text advances the frame position; each condition image advances it by the larger latent side; the target block follows the text/conditions. Positive frame positions span 0–8191. This is a pinned artifact property, not FLUX's 512-token project ceiling.
- `qwen21_editor.py`: existing torch-free `_PinnedPromptTokenizer`, reserved-added-token rejection, `condition_dimensions`, `prompt_position_budget`, `_check_prompt`, and locked parent admission tokenizer. Preserve those semantics rather than invent a second estimator. The VAE scale 16 and geometry multiple 32 mirror the pinned model/pipeline. The system drop is derived, not a user-controlled constant.
- `config.py`: managed `qwen_image.max_prompt_tokens` (64–8192) and `condition_resolution` are already explicit. `OpenAIImagesEditorSettings.prompt_tokenizer_path` currently admits only FLUX; the Images Edit evidence/route has only the FLUX prompt descriptor. Qwen currently reaches its listener before prompt refusal and may already have consumed review authorization.
- `correction_runtime.py`: `CorrectionRequestAssets` includes verified source bytes, original request and destination reference bindings. Early Qwen counting must use real image geometry, not FLUX's text-only stand-in.
- `deterministic_composite.sent_geometry` and `composite_transport.plan_sent_edit`: a configured longest-side downscale rounds to the route's size multiple; source and oversized references may change size. `reference_max_pixels` is already refused for Qwen because Qwen resizes condition images itself. Do not add padding or a new image transform under this task.

## Design constraints

The exact V06 transport text, Python character ceiling, raw prompt token ceiling, reserved tokens and full position budget must agree at review, selected-route registration/import, predispatch and listener admission. Source/reference dimensions must reflect the existing sent-image transforms. Count every ordered condition image, source first. Pure prompt token fit alone is insufficient.

Factor the existing CPU-only algorithm so listener and correction cannot drift. Bind an explicit Qwen prompt descriptor to the existing model/processor manifest, template algorithm, selected limits and endpoint qualification. Managed settings must agree with the descriptor. Tokenizer setup verifies project-local exact approved bytes and does not need weights, torch or Transformers. No automatic artifact acquisition is introduced.

Qwen evidence uses a new revision rather than silently changing old v4 semantics. FLUX v5 and SDXL v4 semantics remain supported. Existing Qwen evidence without the new descriptor cannot prove preflight and becomes explicitly stale/unqualified. This does not change application wire schema 0.5/0.6 or the OpenAI Images Edit request shape.

An external runtime is not assumed to use WeeLLM's template merely because its model label says Qwen. Its configured budget algorithm and runtime/model identity require separately bound capability evidence; unsupported/unknown algorithms fail closed. Do not require remote filesystem access, claim ownership of remote memory, or advertise SGLang/vLLM live qualification from managed tests. No extra private network API may be made mandatory for an otherwise OpenAI-compatible external provider without a separately approved protocol decision.

## Tests and remaining evidence

Required CPU tests include exact V06 A/B parity, Unicode and literal text, every reserved control token, missing/changed tokenizer files, native instruction cap and position-frame boundaries, non-default condition resolution, actual sent source/reference geometry, selected-route recheck, zero authorization/provider side effects on refusal, concurrency-safe shared counters and no GPU imports. Use real approved tokenizer files for counting, clearly separate fake counters, and assert copied-source mutation origins. Run Windows full-suite/static/configuration gates after independent QA.

No claim is made about output image quality, Linux/H200, physical multi-GPU, external runtime equivalence or new reference capability. All changed import closures must be inventoried before the combined GPU qualification.
