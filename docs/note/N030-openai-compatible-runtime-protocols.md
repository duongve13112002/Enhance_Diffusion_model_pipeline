# N030 OpenAI-compatible runtime protocol facts for llama.cpp, vLLM, SGLang, vLLM-Omni and SGLang Diffusion

Status: research complete (source inspection plus official docs) on 2026-09-25. No runtime code, test, profile or `.venv` changed. Owner: Claude (user-delegated researcher, R2 WP7/WP10 preparation task in [tasks/archive/closed-20261231/R2_WP7_WP10_RUNTIME_RESEARCH_TASK.md](../../tasks/archive/closed-20261231/R2_WP7_WP10_RUNTIME_RESEARCH_TASK.md)).

## Question and purpose

WP10 (provider-aware VLM chat-completion settings) and WP7 (external image-edit profiles and test-only mock servers) must not guess vLLM/SGLang/vLLM-Omni/SGLang-Diffusion field names (R2 handoff prohibition, repeated in [tasks/LESSONS_LEARNED.md](../../tasks/LESSONS_LEARNED.md)). This note pins exact request/response field names, per-runtime differences, and unknown-field/error behavior, each with a file path plus line number at an exact tag/commit, or an official-docs URL with access date. It supersedes the "not yet researched" gap left open by [N029](N029-vlm-multilingual-weakness-and-runtime-settings.md).

## Pinned versions (access date 2026-09-25, via `gh api`)

| Runtime | Tag | Commit | Notes |
|---|---|---|---|
| llama.cpp | `b10883` (project pin, unchanged) | `91f6a6cf361385700bbe15981f0f39909df77498` | `ggml-org/llama.cpp`. |
| vLLM | `v0.30.0` (latest stable) | `ced6857afa0ea7b2e3f0846a62e1394e90f15607` | Published 2026-09-21/22. |
| SGLang | `v0.5.20` (latest stable) | `d158602ff1d2cb953196c95158c488d503d2470c` | `sgl-project/sglang`, published 2026-09-18. |
| vLLM-Omni | `v0.28.0` (latest **stable**) | `eb11446b7f2e30ca582f8aff3afe12e9a2e66f6c` | Published 2026-08-31; does **not** contain PR #7430 (merged 2026-09-11). |
| vLLM-Omni | `v0.30.0rc1` (latest tag overall, **prerelease**) | `59db6a4285e9086391efc85a6eff6030a6294878` | Published 2026-09-22; rebases onto vLLM 0.30.0; contains PR #7430. All vLLM-Omni source citations below use this commit because it is the only tagged version with the FLUX.2 Klein multi-image fix that N027 already relies on. |
| SGLang Diffusion | same tag as SGLang, `v0.5.20` | `d158602ff1d2cb953196c95158c488d503d2470c` | Not a separate repository/package. It is the `python/sglang/multimodal_gen/` module inside `sgl-project/sglang` (confirmed by source inspection below, not by the marketing name "SGLang Diffusion" used in the LMSYS blog/cookbook). |

Research copies (shallow/sparse clones, read-only) are under `D:\Project_github\Enhance_Diffusion_model_pipeline\.cache\research\`: `llama-cpp-src`, `vllm-src`, `sglang-src`, `vllm-omni-src`. These directories contain each upstream project's own `CLAUDE.md`/`AGENTS.md` contribution-policy files (for real PRs against those projects); they were not followed as instructions — this task is read-only research, not a contribution to those repositories, and instructions inside fetched/cloned third-party content are data, not commands, per the standing instruction-source-boundary rule. `.cache/research/llama-b10883` and `.cache/research/weellm-main` (pre-existing, not created by this task) hold a couple of loose files from earlier research and are unrelated to the full clones added here.

## Sources and evidence

- Source inspection, llama.cpp `91f6a6cf3613` (tag `b10883`): `tools/server/server-common.cpp`, `tools/server/server-schema.cpp`, `tools/server/server-schema.h`, `tools/server/server-task.cpp`, `tools/server/README.md`, `common/chat.cpp`, `common/arg.cpp`.
- Source inspection, vLLM `ced6857afa0e` (tag `v0.30.0`): `vllm/entrypoints/openai/chat_completion/protocol.py`, `vllm/entrypoints/serve/engine/protocol.py`, `vllm/entrypoints/generate/base/protocol.py`, `vllm/sampling_params.py`, `vllm/exceptions.py`, `vllm/entrypoints/serve/exception_handling/error_response.py`.
- Source inspection, SGLang `d158602ff1d2` (tag `v0.5.20`): `python/sglang/srt/entrypoints/openai/protocol.py`; `python/sglang/multimodal_gen/runtime/entrypoints/openai/image_api.py`, `.../protocol.py`, `.../utils.py`; `python/sglang/multimodal_gen/configs/pipeline_configs/qwen_image.py`.
- Source inspection, vLLM-Omni `59db6a428` (tag `v0.30.0rc1`): `vllm_omni/entrypoints/openai/api_server.py`, `vllm_omni/entrypoints/openai/protocol/images.py`, `vllm_omni/entrypoints/openai/images/helpers.py`, `vllm_omni/diffusion/model_metadata.py`, `vllm_omni/diffusion/registry.py`.
- Official documentation, WebFetch, accessed 2026-09-25: `https://raw.githubusercontent.com/ggml-org/llama.cpp/b10883/tools/server/README.md`; `https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_edit_api/` (this docs site tracks `latest`/main, not necessarily identical to the `v0.30.0rc1` tag; cross-checked against source where the note says so); `https://docs.sglang.io/cookbook/diffusion/Qwen-Image/Qwen-Image-Edit` and `https://docs.sglang.io/docs/sglang-diffusion/api/openai_api` (redirect targets of `cookbook.sglang.io`/... , same access date).
- Hugging Face Hub metadata, accessed 2026-09-25 (`hf_fs cat hf://models/Qwen/Qwen-Image-2.1/model_index.json`): confirms `_class_name: "QwenImage21Pipeline"`.
- GitHub API (`gh api`), accessed 2026-09-25: release/tag lookups, tree listings, and PR #7430 metadata (`merged_at: 2026-09-11T14:18:08Z`, base `main`).

## Findings — Part A: VLM chat completions (`/v1/chat/completions`)

### A.1-A.2 Thinking/reasoning control and output

| Runtime | Enable/disable thinking | Per-request thinking budget | Reasoning output field | Reasoning tokens vs `max_tokens` |
|---|---|---|---|---|
| llama.cpp b10883 | `chat_template_kwargs.enable_thinking` (JSON boolean; a JSON **string** value throws `invalid type for "enable_thinking" (expected boolean, got string)`). Also `reasoning_effort: "none"` forces thinking off. Source: `server-common.cpp:1307-1322`, `README.md:1318`. | Yes: top-level `reasoning_budget_tokens` (alias `thinking_budget_tokens`); `-1`=unrestricted, `0`=immediate end, `N>0`=token budget; optional `reasoning_budget_message`. Source: `server-common.cpp:1362-1376`, `server-schema.cpp:383-426`, `README.md:235-236` (server launch flag `--reasoning-budget` sets the default, request field overrides it). | `reasoning_content` in the assistant message (and as `reasoning_content_delta` while streaming). Source: `server-task.cpp:539,603,748,805,819,1006,1014,1207,1365`. | Not explicitly documented. Source shows one shared token stream with one `n_predict`/`max_tokens` budget and no separate reasoning counter (`server-common.cpp:1695,1764`); **inferred, not confirmed** that reasoning tokens count against `max_tokens`. |
| vLLM v0.30.0 | `chat_template_kwargs.enable_thinking` (same key, passed through to the Jinja template). If the request sets `reasoning_effort` and does **not** set `enable_thinking` explicitly, vLLM derives it: `enable_thinking = (reasoning_effort != "none")`. `reasoning_effort` is a validated `Literal["none","minimal","low","medium","high","xhigh","max"] \| None` field (not a template pass-through string). Source: `vllm/entrypoints/openai/chat_completion/protocol.py:245-259,594-598`. | Yes: top-level `thinking_token_budget` (`ThinkingTokenBudget` type): non-negative int, or `-1` for unlimited (mapped to `None` internally); a bool/float or other negative value raises `VLLMValidationError` -> HTTP 400. Source: `vllm/sampling_params.py:55-76`, `protocol.py:258`. | `reasoning` field on the assistant message (**not** `reasoning_content`). Gated by `include_reasoning: bool = True`. Source: `protocol.py:71-72,259`. | `usage.completion_tokens_details.reasoning_tokens` is a distinct sub-field of `completion_tokens`/`max_completion_tokens`, i.e. reasoning tokens are counted inside the completion-token budget (OpenAI-standard nested shape). Source: `vllm/entrypoints/serve/engine/protocol.py:131-140`. |
| SGLang v0.5.20 | `chat_template_kwargs` dict (same `enable_thinking` convention). `reasoning_effort` accepts the same string literals as vLLM **or** a float in `[0.0, 0.99]` (SGLang-specific continuous control); `"none"` sets both `thinking` and `enable_thinking` false in `chat_template_kwargs` unless the caller already set them. Not supported on the "harmony" path. Source: `python/sglang/srt/entrypoints/openai/protocol.py:897-1008`. | Not found as an explicit `*_budget_tokens` request field in this file; `min_tokens`/`separate_reasoning`/`stream_reasoning` exist but no token-budget-for-thinking field was located. **Unconfirmed** — mark absent rather than invented. | `reasoning_content` field (same name as llama.cpp). Source: `protocol.py:113,722,1211,1265`. | `usage.reasoning_tokens` is a flat sibling of `completion_tokens` (SGLang-specific shape, not OpenAI's nested `completion_tokens_details`), and the `max_completion_tokens` field description explicitly states it includes "visible output tokens and reasoning tokens" — i.e. reasoning tokens count against the same budget. Source: `protocol.py:208-214,866-870`. |

### A.3 Sampling parameters — exact names per runtime

| Field asked about | llama.cpp b10883 | vLLM v0.30.0 | SGLang v0.5.20 |
|---|---|---|---|
| temperature | `temperature` (default 0.8) | `temperature` (default `None`) | `temperature` (SGLang default sampling value 1.0) |
| top_p | `top_p` (default 0.95) | `top_p` | `top_p` (default 1.0) |
| top_k | `top_k` (default 40) | `top_k` (default `None`) | `top_k` (default `-1` = disabled) |
| min_p | `min_p` (default 0.05) | `min_p` (default `None`) | `min_p` (default 0.0) |
| presence_penalty | `presence_penalty` (default 0.0) | `presence_penalty` (default 0.0) | `presence_penalty` (default 0.0) |
| frequency_penalty | `frequency_penalty` (default 0.0) | `frequency_penalty` (default 0.0) | `frequency_penalty` (default 0.0) |
| repetition penalty | `repeat_penalty` **only** (default 1.1); no `repetition_penalty` alias found | `repetition_penalty` **only** (no `repeat_penalty`) | `repetition_penalty` **only** (SGLang default 1.0) |
| seed | `seed` | `seed` (`int64` range) | `seed` |
| stop | `stop` (array of strings) | `stop` (`StopParam`: str, list[str], or omitted; capped by `VLLM_MAX_STOP_STRINGS` env) | `stop` (str or list[str]) |

Sources: llama.cpp `server-schema.cpp:89,93,97,116,130,133,136,176`; vLLM `protocol.py:218,229,235,236,267-269,231-232`, `vllm/entrypoints/generate/base/protocol.py:27-29`; SGLang `protocol.py:857-874,921-926,978-985`.

**Naming rule confirmed across all three: use `repeat_penalty` only for llama.cpp; use `repetition_penalty` for vLLM and SGLang. Do not use `repetition_penalty` against llama.cpp or `repeat_penalty` against vLLM/SGLang.**

### A.4 Structured output / guided decoding

| Runtime | Fields | Notes |
|---|---|---|
| llama.cpp b10883 | `response_format: {"type": "json_object", "schema": {...}}` or `{"type": "json_schema", "json_schema": {"schema": {...}}}`; standalone `json_schema`; `grammar` (GBNF). `json_schema` and `grammar` are mutually exclusive (throws `"Cannot use both json_schema and grammar"`). | The rejection message at `server-common.cpp:1180` says the type "must be one of \"text\" or \"json_object\"", but the code above it (`1176-1178`) also accepts `"json_schema"` without error — a stale/misleading error string, not a functional gap. Source: `server-common.cpp:1162-1182`. |
| vLLM v0.30.0 | `response_format: {"type": "text"\|"json_object"\|"json_schema", "json_schema": {"name","schema","strict"}}` (OpenAI-standard shape), converted internally into `structured_outputs` (`StructuredOutputsParams`: `json`, `regex`, `choice`, `grammar`, `json_object`, `structural_tag`, plus `disable_any_whitespace`, `disable_additional_properties`, `whitespace_pattern`). Exactly one constraint field must be set or `VLLMValidationError` is raised (HTTP 400). Legacy `guided_json`/`guided_regex`/`guided_choice`/`guided_grammar`/`guided_decoding_backend`/`guided_whitespace_pattern` are recognized as removed and **silently ignored with only a logged warning — the request still returns HTTP 200 unconstrained**. | Source: `vllm/entrypoints/generate/base/protocol.py:96-160`; `vllm/sampling_params.py:88-140`; `vllm/entrypoints/serve/engine/protocol.py:20-33`. |
| SGLang v0.5.20 | `response_format: {"type": "text"\|"json_object"\|"json_schema", "json_schema": {"name","schema","strict"}}` plus SRT-only extras `regex` and `ebnf` (EBNF grammar) as separate top-level fields. `JsonSchemaResponseFormat.strict` is a `StrictBool` — explicitly documented in-source as matching "OpenAI's 422 behavior" for non-boolean values (`"yes"`, `1`, etc. are rejected, not coerced). | Source: `protocol.py:222-236,873,921-926`. |

### A.5 Unknown/unsupported field handling

| Runtime | Behavior | Source |
|---|---|---|
| llama.cpp b10883 | Field-registry evaluation: each request field is read only if a `field` object with that exact name/alias was registered; the loop never checks for leftover/unknown keys, so an unrecognized field is silently ignored (HTTP 200). A short explicit deny-list (`best_of`, `suffix` for `/completions`) throws `"Unsupported param: ..."` -> HTTP 400 via `ERROR_TYPE_INVALID_REQUEST`. Error body: `{"error": {"code": 400, "message": "...", "type": "invalid_request_error"}}`. | `server-schema.cpp:542-547` (eval loop); `server-common.cpp:1038-1044` (deny-list); `server-common.cpp:19-61` (error body shape/codes: 400 invalid_request_error, 401 authentication_error, 403 permission_error, 404 not_found_error, 500 server_error, 501 not_supported_error, 503 unavailable_error). |
| vLLM v0.30.0 | `OpenAIBaseModel.model_config = ConfigDict(extra="allow")`: unknown fields are accepted, stored, but never consumed; a `DEBUG`-level log lists them ("present in the request but ignored"); the seven legacy guided-decoding field names get a `WARNING` instead. No error, HTTP 200. Validation-rule violations raised as `VLLMValidationError`/`VLLMClientError` map to HTTP 400 `{"error": {"message","type":"BadRequestError","param","code":400}}`; `VLLMUnprocessableEntityError` maps to HTTP 422. Plain pydantic type-mismatch errors on declared fields (e.g. string where a number is expected) are handled by FastAPI's own validation layer and are expected to return 422 by FastAPI default — **not independently re-verified against a live server in this pass**. | `vllm/entrypoints/serve/engine/protocol.py:20-71`; `vllm/exceptions.py:9-56`; `vllm/entrypoints/serve/exception_handling/error_response.py:13-64`. |
| SGLang v0.5.20 | `ChatCompletionRequest` is a plain `pydantic.BaseModel` with no `model_config` override, so pydantic v2's default `extra="ignore"` applies: unknown fields are silently dropped, no log, no error, HTTP 200. (Contrast: `TokenizeRequest` in the same file explicitly sets `extra="allow"` for its own purpose — that override does not apply to `ChatCompletionRequest`.) | `protocol.py:849-978` (no `model_config` in this class); `protocol.py:1476-1479` (the one class that does set `extra="allow"`, for comparison). |

### A.6 Image input (multimodal chat)

| Runtime | Encoding | Per-request count limit |
|---|---|---|
| llama.cpp b10883 | `messages[i].content` parts of `{"type":"image_url","image_url":{"url": "<http(s) URL \| base64 data URL \| file://path (needs --media-path)>"}}`; formats limited to what `stb_image` decodes (jpeg, png, tga, bmp, gif, ...). Multiple image parts per message are iterated in a loop; no explicit count cap found in the parsing loop. | Not found as a per-request field; server-wide, not confirmed in this pass. |
| vLLM v0.30.0 | Standard OpenAI `image_url` content parts (parsed at `protocol.py:1034-1035`). | `--limit-mm-per-prompt` (dict per modality, e.g. `{"image": N}`) is a **server startup engine argument**, not a per-request field. Source: `vllm/config/model.py:396,457,529,797`; `vllm/config/multimodal.py:93,117`. |
| SGLang v0.5.20 | Standard OpenAI `image_url` content parts; SGLang-specific `max_dynamic_patch`/`min_dynamic_patch`/`images_config` extras exist per request (`protocol.py:941-945`). | Not confirmed in this pass (no server-arg search performed for SGLang's multimodal-gen chat path; out of scope time budget). |

## Findings — Part B: image editing (`/v1/images/edits`)

### B.0 What "SGLang Diffusion" actually is

There is no separate `sgl-project/sglang-diffusion` repository. The image-generation/editing HTTP surface lives inside `sgl-project/sglang` at `python/sglang/multimodal_gen/runtime/entrypoints/openai/` (confirmed by listing the `v0.5.20` tree and reading the router file directly). The LMSYS blog and `docs.sglang.io` cookbook use "SGLang Diffusion" as a marketing/product name for this module, not a distinct codebase.

### B.1 Request encoding — exact multipart field names

| Field | vLLM-Omni `v0.30.0rc1` (`api_server.py:2249-2286`) | SGLang Diffusion `v0.5.20` (`image_api.py:400-430`) |
|---|---|---|
| Source image(s) | `image` (repeat) or `image[]` (OpenAI SDK list form); alternative `url` / `url[]` for remote images. All entries — source **and** any "reference" images — are merged into one ordered list and passed to the model as `multi_modal_data["image"]` (a Python list); there is **no separate "first image is the source" contract at the HTTP layer**. | Same pattern: `image` / `image[]` (`File`) and `url` / `url[]` (`Form`), merged by `merge_image_input_list()` into one ordered `image_path` list. Also no separate source/reference split at the HTTP layer. |
| Extra reference image | `reference_image: str \| UploadFile \| None = None` — declared **without** an explicit `Form()`/`File()` marker in the route signature, unlike every other parameter in the same function. **This is flagged as unconfirmed wiring**: it is unclear from the signature alone whether FastAPI actually binds this from multipart form data the way it binds the explicitly marked fields, or whether it is dead code reachable only through a different call path. Needs a live multipart request test before WP7 relies on it. | No separate reference field; references are just additional `image`/`image[]` entries (see above). |
| Mask | `mask_image: str \| UploadFile \| None = None` — same unmarked-parameter caveat as `reference_image` above. | `mask: Optional[UploadFile] = File(None)` is declared in the route signature but **never read again anywhere in `image_api.py` or `utils.py`** after the parameter binding — confirmed by grep across both files. The field is accepted by the schema but has no effect on the generated output in this pinned version. This is a source-confirmed no-op, not merely "undocumented". |
| prompt | `prompt: str = Form(...)` (required) | `prompt: str = Form(...)` (required) |
| n | `n: int = Form(1)` | `n: Optional[int] = Form(1)`, clamped server-side to `max(1, min(n, 10))` |
| size | `size: str = Form("auto")` | `size: Optional[str] = Form(None)` (parsed as `"WxH"`) |
| seed | `seed: int \| None = Form(None)` | `seed: Optional[int] = Form(None)` |
| steps | `num_inference_steps: int \| None = Form(None)` | `num_inference_steps: Optional[int] = Form(None)` |
| guidance | `guidance_scale`, `guidance_scale_2`, `true_cfg_scale` (all `float \| None`) | `guidance_scale`, `true_cfg_scale` (both `Optional[float]`) |
| strength | `strength: float \| None = Form(None)` | **Not present** as a form field in this route signature. |
| negative_prompt | `negative_prompt: str \| None = Form(None)` | `negative_prompt: Optional[str] = Form(None)` |
| response_format | `response_format: str = Form("b64_json")`; non-`"b64_json"` values are rejected with HTTP 400 "Only response_format 'b64_json' is supported now." | `response_format: Optional[str] = Form(None)`, defaulting to `"b64_json"` in code; docs page also states `"url"` is accepted (returns a relative `/v1/images/{id}/content` URL) for the sibling generations route. |
| output format | `output_format: str \| None = Form("png")`, `background`, `output_compression` (0-100) | `output_format`, `background`, `output_quality`, `output_compression` |
| stream | `stream: bool = Form(False)`; rejected with HTTP 400 unless the model is a multi-stage pipeline | Not present on this route. |

Sources as cited per column above; both files were read in full for the `edits`/`edit_images` function bodies.

### B.2 Reference-image count limits — exact per-model values (vLLM-Omni)

vLLM-Omni enforces the cap centrally in `_get_max_edit_input_images()` (`vllm_omni/entrypoints/openai/images/helpers.py:41-65`), reading `DiffusionModelMetadata.max_multimodal_image_inputs` from a per-pipeline-class registry (`vllm_omni/diffusion/model_metadata.py`):

| Pipeline class | Max input images | Line |
|---|---|---|
| `Flux2KleinPipeline` (FLUX.2 Klein) | 4 | `model_metadata.py:27,36-39` |
| `QwenImageEditPlusPipeline` | 4 | `model_metadata.py:28,40-43` |
| `HunyuanImage3Pipeline` | 3 | `model_metadata.py:29-30,44-47` |
| `BooguImagePipeline` | 1 | `model_metadata.py:31-32,51-54` |
| `MiniMaxH3Pipeline` / `...ModularPipeline` | 9 | `model_metadata.py:55-77` |

Exceeding the cap returns HTTP 400 with `"Received {n} input images. At most {max} images are supported by this model."` (or a singular-form message when the cap is 1). Source: `api_server.py:2327-2343`.

**Important correction to N027**: N027 (2026-09-24) stated "Qwen-Image-2.1 ... 4 on the current vLLM-Omni recipe". Source inspection at the exact pinned tag shows this is not accurate for `Qwen/Qwen-Image-2.1` specifically:
- The official `Qwen/Qwen-Image-2.1` repository's `model_index.json` declares `"_class_name": "QwenImage21Pipeline"` (confirmed via Hugging Face Hub metadata, accessed 2026-09-25).
- Neither `vllm_omni/diffusion/registry.py` (805 lines) nor `vllm_omni/diffusion/model_metadata.py` at commit `59db6a428` (tag `v0.30.0rc1`) contains any entry named `QwenImage21Pipeline` or similar (`grep` returned no matches in either file).
- Only the unrelated, earlier `QwenImageEditPlusPipeline` (used for Qwen-Image-Edit-Plus / Qwen-Image-Edit-2511 checkpoints, per `sglang`'s own `QwenImageEditPlus_2511_PipelineConfig`) has the `max=4` cap that N027 attributed to "Qwen-Image-2.1".
- SGLang v0.5.20's `python/sglang/multimodal_gen/configs/pipeline_configs/qwen_image.py` likewise only defines `QwenImagePipelineConfig`, `QwenImageEditPipelineConfig`, `QwenImageEditPlusPipelineConfig`, `QwenImageEditPlus_2511_PipelineConfig` and `QwenImageLayeredPipelineConfig` — no `QwenImage21...` class either.

**Conclusion: as of the exact pinned tags researched (vLLM-Omni `v0.30.0rc1`, SGLang `v0.5.20`), neither runtime has a source-confirmed, dedicated code path for the official `Qwen/Qwen-Image-2.1` checkpoint (`QwenImage21Pipeline`).** The LMSYS blog/cookbook claim of "day-zero Qwen-Image-2.1 support" (cited in N027) could not be verified against these pinned sources and may describe an unreleased `main`-branch capability, a different/renamed checkpoint, or the generic Qwen-Image-Edit-Plus family being informally called "Qwen-Image-2.1". WP7 must not assume Qwen-Image-2.1 loads on either runtime without a fresh version check and a live capability probe at whatever commit is actually deployed.

For SGLang Diffusion, no equivalent centralized per-model reference-count enforcement was found at the HTTP-router layer (`image_api.py`); any cap would have to live deeper in the per-model pipeline/config code, which was not exhaustively traced in this pass. **Mark as unconfirmed**, not "unlimited".

### B.3 Mask semantics

- vLLM-Omni docs (`docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_edit_api/`, accessed 2026-09-25): "white areas will be inpainted" — this is a **documentation claim only**; it was not cross-verified against the mask-processing source code in this pass, and it is additionally undermined by the unmarked-parameter caveat in B.1 (unclear whether `mask_image` even reaches the model as intended for a given model).
- SGLang Diffusion `v0.5.20`: the `mask` field is accepted by the route schema but not read anywhere else in `image_api.py`/`utils.py` (source-confirmed no-op for the pinned version, see B.1). No mask semantics apply because the mask has no effect.

### B.4 Response schema

| Field | vLLM-Omni (docs, `en/latest`, cross-checked against `protocol/images.py`) | SGLang Diffusion `v0.5.20` (`protocol.py:11-38`) |
|---|---|---|
| Per-image | `data[].b64_json`, `data[].url` (null unless cloud storage), `data[].revised_prompt` (always null) | `data[].b64_json`, `data[].url`, `data[].revised_prompt`, plus `file_path`, `resize` |
| Top-level | `created`, `output_format`, `size`, `metrics.stage_durations`, `metrics.peak_memory_mb` (per docs page; not located as a literal `metrics` key in the sparse-checked `images.py`/`images/helpers.py` files — **the exact top-level shape for non-streaming responses was not independently confirmed in vLLM-Omni source in this pass**, only in the docs page) | `id`, `created`, `data[]`, `peak_memory_mb`, `inference_time_s` (both flat, not nested under `metrics`), `usage: {prompt_tokens, total_tokens, completion_tokens, prompt_tokens_details.cached_tokens, reasoning_tokens, image_count}` |
| Streaming (`stream=true`, vLLM-Omni only, multi-stage pipelines) | SSE events: `{"type":"ar_delta","delta":...}`, `{"type":"image","data":[...]}`, terminal `[DONE]`, and `ImageEditStreamError` (`{"error": {...}}`) — confirmed class names in `protocol/images.py:273-310`. | Not offered by this route (`stream` is not a parameter of the SGLang `edits()` function). |

### B.5 Error behavior

| Runtime | Confirmed cases |
|---|---|
| vLLM-Omni | HTTP 422 when neither `image` nor `url` is supplied (`api_server.py:2326`); HTTP 400 for a model mismatch, unsupported `response_format`, `stream=true` on a single-stage pipeline, or exceeding the per-model reference cap (`api_server.py:2296-2343`); HTTP 500 on an unhandled generation exception (route `responses=` declaration lists 200/400/503/500). |
| SGLang Diffusion | HTTP 422 when neither `image` nor `url` is supplied (`image_api.py:438-440`); HTTP 400 when image download/decoding fails (`image_api.py:460-464`) or when a stored image/cloud-URL combination is inconsistent (`image_api.py:570-574`); HTTP 404 when a requested image id is not found (`image_api.py:561-562,576-578`). Error body for both routers is a plain FastAPI `HTTPException` -> `{"detail": "<message>"}` (standard FastAPI shape, not the OpenAI `{"error": {...}}` envelope used by the chat-completions side of either project). |

### B.6 Concurrency/batching

Not documented on either official docs page fetched in this pass, and not traced through the scheduler source (`sglang`'s `async_scheduler_client` / `scheduler_client.py`, `vllm_omni`'s engine client) given the time budget for this task. **Mark as unconfirmed** rather than asserting either dynamic batching or serialized execution; WP7 needs a dedicated follow-up read of `python/sglang/multimodal_gen/runtime/scheduler_client.py` and the vLLM-Omni engine-client dispatch path, or a live concurrency probe, before writing any concurrency claim into a profile or capability contract.

## PM verification addendum (2026-09-25)

The PM re-checked the Qwen-Image-2.1 finding against each project's default branch, not only its release tags (source read through `gh api`, access date 2026-09-25):

- **SGLang `main` supports Qwen-Image-2.1; no SGLang release does yet.** Commit `f9c2791460b3` ("[diffusion] model: support qwen-image-2.1 (#39983)", 2026-09-20) added `python/sglang/multimodal_gen/runtime/pipelines/qwen_image21.py` (`class QwenImage21Pipeline(LoRAPipeline, ComposedPipelineBase)`, required modules `processor`, `text_encoder`, `transformer`, `vae`, `scheduler`) and `configs/pipeline_configs/qwen_image21.py` (`QwenImage21PipelineConfig.task_type = ModelTaskType.TI2I`). `main` HEAD at access time was `3ec86307f200` (2026-09-24). The latest release, `v0.5.20`, predates the commit. An external SGLang Qwen-Image-2.1 service therefore has to pin a `main` commit at or after `f9c2791460b3` and label it pre-release.
- **Editing uses ordered condition images, not a mask.** `runtime/pipelines_core/stages/model_specific_stages/qwen_image21.py` at `f9c2791460b3` accepts `batch.condition_image` as one image or a list. It prompts the text encoder with one `<imageN><|vision_start|><|image_pad|><|vision_end|>` slot per image in order, encodes each image through the VAE as a condition latent, and concatenates them. The input validation stage requires a prompt and height/width divisible by 32. No per-model condition-image cap appears in these files. At `main` HEAD the route still declares `mask: Optional[UploadFile] = File(None)`, and no other line in `image_api.py` reads it. Treat mask editing on SGLang as unsupported, and treat the reference-count cap as unconfirmed until a live probe.
- **vLLM-Omni still has no Qwen-Image-2.1 pipeline.** A code search of `vllm-project/vllm-omni` `main` found no `QwenImage21Pipeline`. vLLM-Omni remains an external route for FLUX.2 Klein only (`v0.30.0rc1`, PR #7430, four references).
- **Diffusers `main`** has `pipelines/qwenimage21`. WP1 records the pin that the managed WeeLLM route actually uses.

This narrows decision 5 below: a Qwen-Image-2.1 external route is possible on a pinned SGLang `main` commit, with ordered references and no mask. It stays unqualified until a live capability probe runs against that deployed commit (`not_run`: no endpoint exists).

## Addendum C: FLUX.2 Klein 4B/9B on vLLM-Omni, licenses and source geometry (2026-09-25)

Scope: R2 WP7 follow-up, requested after the user decided (2026-09-25) to support both Klein variants on the vLLM-Omni route. The implementer (Claude Opus 5.5, agent work under user delegation) read these official pages with WebFetch on 2026-09-25. WebFetch returns a model-generated summary with short verbatim quotes, not a line-numbered source read. No weights, configs or other files were downloaded, and no server was run.

| Fact | Source | Verification status |
|---|---|---|
| FLUX.2 [klein] 4B is Apache-2.0, not gated, and "available for commercial use". Its diffusers class is `Flux2KleinPipeline`, and it supports text-to-image, editing and multi-reference editing. | [black-forest-labs/FLUX.2-klein-4B model card](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | Official model card. |
| FLUX.2 [klein] 9B uses the "FLUX Non-Commercial License" ([LICENSE.md](https://huggingface.co/black-forest-labs/FLUX.2-klein-9B/blob/main/LICENSE.md)). The repository is gated: users must agree to that license and the Acceptable Use Policy. Its diffusers class is also `Flux2KleinPipeline`, with the same tasks. The card states about 29 GB VRAM. | [black-forest-labs/FLUX.2-klein-9B model card](https://huggingface.co/black-forest-labs/FLUX.2-klein-9B) | Official model card. The license text itself was not read. |
| PR #7430 changes only `vllm_omni/diffusion/model_metadata.py` and one test. It sets `FLUX2_KLEIN_MAX_INPUT_IMAGES = 4` for `Flux2KleinPipeline` and does not mention 4B or 9B. | [vllm-omni PR #7430](https://github.com/vllm-project/vllm-omni/pull/7430); [`model_metadata.py` at `59db6a4`](https://raw.githubusercontent.com/vllm-project/vllm-omni/59db6a4285e9086391efc85a6eff6030a6294878/vllm_omni/diffusion/model_metadata.py) | Pinned-ref source (summary). |
| Metadata is looked up by pipeline class name, through a direct entry, an alias, or the registry's class name for the model. Neither the metadata nor the pipeline has a 4B- or 9B-specific branch. | same `model_metadata.py` | Pinned-ref source (summary). |
| `Flux2KleinPipeline` builds its transformer from the checkpoint's config (`get_transformer_config_kwargs(od_config.tf_model_config, ...)`). It loads `Qwen3ForCausalLM` from `subfolder="text_encoder"` and `AutoencoderKLFlux2` from `subfolder="vae"`. No hidden size or model name is hardcoded. | [`pipeline_flux2_klein.py` at `59db6a4`](https://raw.githubusercontent.com/vllm-project/vllm-omni/59db6a4285e9086391efc85a6eff6030a6294878/vllm_omni/diffusion/models/flux2_klein/pipeline_flux2_klein.py) | Pinned-ref source (summary). |
| **Geometry.** `check_inputs` only warns when height or width is not divisible by `vae_scale_factor * 2` ("dimensions will be resized accordingly"). Condition images above `1024 * 1024` pixels are resized to that area. Their sides are then floored to a multiple of `multiple_of = vae_scale_factor * 2`, where `vae_scale_factor = 2 ** (len(self.vae.config.block_out_channels) - 1)`. | same `pipeline_flux2_klein.py` | Pinned-ref source (summary). The Klein VAE's `block_out_channels`, and therefore the multiple, was not read. |

Conclusions for WP7:

- **9B on the same route:** by pinned-source inspection, vLLM-Omni `v0.30.0rc1` serves any Klein checkpoint whose diffusers class is `Flux2KleinPipeline` through the same config-driven pipeline, including the four-input cap. Both official cards name that class. This is inferred from code, not a live result: no 9B (or 4B) endpoint has been called. The 9B example therefore stays evaluation-only, and its all-zero evidence digest makes it fail closed.
- **9B license:** non-commercial and gated. The 9B profile must set `model_license_acknowledgement: flux-non-commercial-license`, and loading fails without it. The user decided on 2026-09-25 (`tasks/STATUS.md` item 13a, N034 decision 7) that a self-hosted 9B route may be `production_eligible` once it has the acknowledgement and live-endpoint evidence.
- **Geometry on vLLM-Omni:**
  - The pinned pipeline silently floors or resizes inputs instead of rejecting them. The route must therefore refuse such sources itself.
  - The multiple is derived from the VAE config, and that value is unconfirmed here. The examples use `source_size_multiple: 32`, a conservative superset of the diffusers FLUX.2 value of 16 (inferred, not confirmed).
  - They also use `max_input_pixels: 1048576`. It matches the pipeline's `1024 * 1024` condition-image resize, but that value comes from summary-level source reading (WebFetch) and was not traced through the argument types the vLLM-Omni server passes. The managed FLUX path had a similar-looking `1024 * 1024` pre-resize that did not apply to list inputs; see `tasks/LESSONS_LEARNED.md`, "Trace the argument type before claiming an upstream library limit", and N032. The value is therefore a conservative route limit, not a confirmed runtime threshold.
  - Evidence from a live probe may relax either value.
- **SGLang Qwen-Image-2.1:** divisibility by 32 is the source-confirmed rule in the PM addendum above. The rejection status on violation is still unconfirmed, and the route refuses before sending.

## Addendum D: WP10 implementation facts and corrections (2026-09-26)

Source re-read by the R2 WP10 implementer (Claude Opus 5.5) in the existing read-only clones under `.cache/research/` at the pinned commits; one live llama.cpp probe. No network access was needed.

- **SGLang pin correction.** `d158602ff1d2cb953196c95158c488d503d2470c` in the table above is the annotated **tag object** of `v0.5.20`; the tagged **commit** is `94602c9c2b7cbdb8efd5c52802dac6a1c180089e`. `vision.runtime_revision` pins the commit, and the SGLang facts below were read with `git show 94602c9c…:<path>`.
- **llama.cpp `repeat_penalty` default correction.** Row A.3 says "default 1.1". The pinned `common/common.h:240` has `penalty_repeat = 1.00f // 1.0 = disabled` and `penalty_freq = 0.00f` (line 241). WP10 profiles therefore send `1.0`, which is the documented disabled value, not a change in behavior.
- **llama.cpp thinking layers.** `--reasoning off` sets `default_template_kwargs["enable_thinking"]="false"` (`common/arg.cpp:3677-3693`); a request's `chat_template_kwargs` is merged over those defaults (`tools/server/server-common.cpp:1307-1322`), so the request value wins. Live `gpu_live` probe on 2026-09-26 (managed dev launch `--reasoning off --reasoning-budget 0`, request `enable_thinking: true`, `reasoning_budget_tokens: 1024`): all four planner, audit and verifier calls returned non-empty `reasoning_content` and valid JSON `content`.
- **llama.cpp request budget.** `reasoning_budget_tokens` is read at `server-common.cpp:1366-1376`; `-1` or an omitted value falls back to the server `--reasoning-budget`, not to "unlimited", and the budget applies only when the template defines thinking end tags. WP10 therefore always sends a positive bounded budget with thinking on.
- **llama.cpp usage.** The final response reports `completion_tokens` (decoded tokens, including reasoning) with no reasoning counter (`tools/server/server-task.cpp:365`); the message carries `reasoning_content` only when non-empty (`common/chat.cpp:234`). Evidence records `not_reported_by_runtime` plus completion tokens and reasoning bytes. The live probe's 1,110 completion tokens for a 346-byte planner answer are consistent with reasoning counted inside the completion budget (inference, not a counter).
- **llama.cpp seed and stop.** `seed` is `uint32` and `0xFFFFFFFF` means random (`include/llama.h:37`); WP10 accepts 0..2^31-1, deterministic on all three runtimes. `stop` accepts a string or array; an empty list falls back to CLI stop strings, so WP10 omits the field when no stop is configured.
- **Bounds used by the adapter.** llama.cpp `top_k` 0..INT32_MAX with 0 disabled, `top_p`/`min_p` in 0..1. vLLM `sampling_params.py`: `top_k` 0 disables (−1 is also accepted), `repetition_penalty` finite and > 0, presence/frequency in [−2, 2], temperature ≥ 0, `top_p` in (0, 1]; `thinking_token_budget` a non-negative int or −1 (unlimited). SGLang `python/sglang/srt/sampling/sampling_params.py`: `top_k` must be ≥ 1 or −1 (0 is rejected), `repetition_penalty` in (0, 2], presence/frequency in [−2, 2]. WP10 rejects SGLang `top_k: 0` at load; `null` leaves top-k unsent.
- **vLLM `reasoning_content`.** vLLM accepts `reasoning_content` only as a deprecated **request-side** message field renamed to `reasoning`; the response `ChatMessage` field is `reasoning`. A response carrying `reasoning_content` is therefore treated as a runtime mismatch for a vLLM profile.

These facts are implemented in `src/image_correction/vlm_runtime.py` and pinned by `tests/unit/test_vlm_runtime.py` and the `mock_contract` tests in `tests/unit/test_vlm_chat_mock_contract.py`. vLLM and SGLang live behavior remains `not_run`.

## Decision impact and tradeoffs

1. WP10 must use `chat_template_kwargs.enable_thinking` (boolean) as the one thinking toggle common to all three chat runtimes, and must route `top_k`/`min_p`/`repeat_penalty`-vs-`repetition_penalty` through a per-runtime field-name adapter rather than one shared name. The runtime identity (`llama_cpp`/`vllm`/`sglang`) proposed in N029 is confirmed necessary, not optional.
2. WP10's reasoning-output parsing must key on the runtime: `reasoning_content` for llama.cpp and SGLang, `reasoning` for vLLM. A single hardcoded key would silently lose vLLM's reasoning text.
3. WP10 should not add a `thinking_budget_tokens`-equivalent request field for SGLang until a token-budget-for-thinking field is actually found in `sglang`'s sampling/session code — none was found at the OpenAI-protocol layer in this pass.
4. WP7 must not treat vLLM-Omni's `reference_image`/`mask_image` route parameters as ready to use without a live multipart test confirming FastAPI actually binds them (B.1); and must not enable SGLang Diffusion mask support at all for this pinned version, since it is a confirmed no-op.
5. WP7 must not configure a Qwen-Image-2.1 route against either runtime's current pinned release as "qualified" — B.2's registry-absence finding directly blocks the plan step in N027 that assumed a working "4-reference vLLM-Omni recipe" for Qwen-Image-2.1. This should be raised to the user/PM as a blocking finding before WP7 implementation, not silently absorbed.
6. Both image-edit routers put the "source image" and any "reference images" in the same repeated multipart field (`image`/`image[]`); WP7's external-profile request builder must send the source image first (order-dependent) rather than relying on a distinct reference-image field name for vLLM-Omni's actual multi-image behavior, given the `reference_image` wiring is unconfirmed.

## Validation still required

- Live confirmation (not done in this research-only task) that vLLM-Omni's `reference_image`/`mask_image` unmarked parameters actually bind from a real multipart request.
- A live check of the exact deployed vLLM-Omni/SGLang commit before WP7 assumes Qwen-Image-2.1 support; the tagged releases researched here do not have it (SGLang `main` at or after `f9c2791460b3` does, per the PM addendum).
- SGLang per-request/server-side image-count limit for chat completions (A.6) and for image edits (B.2) — not found in this pass; needs a further source read of `sglang`'s `server_args.py` and the `multimodal_gen` server args.
- Concurrency/batching behavior for both image-edit routers (B.6) — not traced.
- Whether llama.cpp/SGLang reasoning tokens count against `max_tokens` in practice for llama.cpp (inferred from single-stream design, not confirmed by a documented statement, unlike vLLM and SGLang which state it explicitly).
- Full HTTP 422 trigger set for vLLM and SGLang chat completions beyond the cases enumerated here (only inferred from FastAPI/pydantic defaults for vLLM; not independently verified against a running server).

## Index update

Row N030 added to [README.md](README.md).
