# N016: Qwen-Image-2.1 GGUF and WeeLLM Service Planning

Status: user-approved planning direction; implementation authorized on 2026-09-23 and queued behind R1 baseline closure. Owner: project PM. Created and sources accessed: 2026-09-21. Source/version claims require fresh verification before acquisition. This note extends N010-N012 without superseding their current FLUX, model-package or external-service findings.

Preflight refreshed 2026-09-23: [task brief and full-flow matrix](../../tasks/QWEN21_PREFLIGHT_TASK.md). Current installed Diffusers/WeeLLM are not the selected Qwen21-capable pair. Exact tensor compatibility and live capacity remain unproven.

## Question and purpose

Can Qwen-Image-2.1 Q4_K_M provide an additional real image-edit candidate on the Windows/RTX 5070 development machine through a WeeLLM microservice, while retaining compatible SGLang Diffusion and vLLM-Omni deployment boundaries? How many reference images can the existing project and each proposed runtime truthfully accept?

This note supports the future editor artifact manifest, managed WeeLLM service, external provider profiles, reference-limit configuration, concurrency/lifecycle qualification, pixel-exact work and candidate-coordinator evaluation policy. It records research and source inspection only. No model was downloaded, dependency installed, service started, credential read, provider called or GPU test run.

## User-confirmed direction

- Select Qwen-Image-2.1 `Q4_K_M` as an additional correction candidate for validating the current pipeline.
- On the development machine, deploy the model as a separate WeeLLM-backed microservice analogous to external SGLang Diffusion and vLLM-Omni services.
- Keep the same versioned provider-neutral transmission semantics so the pipeline does not depend on localhost, a shared model path or one runtime implementation.
- Retain the previously selected private non-commercial research/evaluation boundary until commercial model rights and WeeLLM license evidence are available.
- The user authorized implementation on 2026-09-23. A read-only source/package preflight may run independently; begin Qwen runtime edits or artifact acquisition only after the shared R1 editor/HTTP path is stable, a dedicated configuration-impact task brief and the package/license/resource validation gates. This does not depend on completing the 400-item corpus or human C06 acceptance.

## Sources and evidence

- Refresh on 2026-09-23: the [official Qwen-Image-2.1 repository](https://github.com/QwenLM/Qwen-Image-2.1) still states support for up to ten reference images, and the [official model license](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE) still limits use to non-commercial research/evaluation without a separate commercial license. The [WeeLLM repository](https://github.com/Jit-Roy/WeeLLM) advertises generic Qwen Image Edit and GGUF support, but its current README is not evidence that this exact Qwen-Image-2.1 package, multi-reference count or concurrency behavior works. Pinned code/API and artifact hashes still require fresh verification before installation or acquisition.
- [Qwen-Image-2.1 official repository](https://github.com/QwenLM/Qwen-Image-2.1) and [official model repository](https://huggingface.co/Qwen/Qwen-Image-2.1) at model revision `b3179ad355be050328e483a9dfdd9e60cd62adfa`, inspected 2026-09-21. Evidence type: official documentation and repository metadata, not live inference.
- [Diffusers Qwen-Image-2.1 documentation](https://huggingface.co/docs/diffusers/main/api/pipelines/qwenimage21), inspected 2026-09-21. Evidence type: official API documentation for `QwenImage21Pipeline`, ordered condition images, RGBA and sampling defaults.
- [`abenzerps/Qwen-Image-2.1-Uncensored-GGUF`](https://huggingface.co/abenzerps/Qwen-Image-2.1-Uncensored-GGUF) at revision `9413f0d899d055df39504a93561ca4671d11e3b6`, including its README, file tree and `SHA256SUMS`, inspected 2026-09-21. Evidence type: community model metadata and checksum inspection; no acquisition or execution.
- [`Jit-Roy/WeeLLM`](https://github.com/Jit-Roy/WeeLLM) at revision `d833211e8f307282db2147dc2c9a92bf4363bf5b`, inspected 2026-09-21. Evidence type: source inspection of the Qwen-Image-2.1 transformer streamer, GGUF key map, image pipeline, CLI and dependency metadata; no install or execution.
- [SGLang Qwen-Image-2.1 cookbook](https://docs.sglang.io/cookbook/diffusion/Qwen-Image/Qwen-Image-2.1), inspected 2026-09-21. Evidence type: official runtime documentation and reported measurements, not project live evidence.
- [vLLM-Omni Qwen-Image-2.1 recipe](https://recipes.vllm.ai/Qwen/Qwen-Image-2.1), [Images Edit API](https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_edit_api/) and [GGUF guide](https://docs.vllm.ai/projects/vllm-omni/en/latest/user_guide/quantization/gguf/), inspected 2026-09-21. Evidence type: official runtime/API documentation; the Qwen-Image-2.1 recipe identifies current pre-release limitations.
- Local project source inspection of `editor_contracts.py`, `config.py`, `openai_images_editor.py`, `local_editor.py`, `flux2_editor.py` and `support_assembly.py` on 2026-09-21. Evidence type: current worktree source, including uncommitted R1 changes; no runtime mutation.

## Findings

### Model capability and reference limits

1. Qwen-Image-2.1 is one unified `QwenImage21Pipeline` for text-to-image and image-conditioned editing. It uses a 7B visual transformer, a Qwen3-VL 8B condition encoder, an RGBA VAE and ordered condition-image blocks.
2. The official model release states a maximum of ten input/reference images, not fifteen. The correction contract always has one mandatory source image, so this route can expose no more than nine additional `EditRequest.references` even when the runtime proves all ten inputs.
3. The project core currently permits at most 64 references as a vendor-neutral safety bound. This is not a promise that every editor accepts 64. Current local SDXL and FLUX adapters accept zero references; Gemini is configured for at most four; external OpenAI Images Edit can configure up to 64 only when matching evidence exercised the advertised number.
4. The effective Qwen limit must be the minimum of application policy, nine additional references, runtime evidence, aggregate byte budget and aggregate pixel budget. The source and every reference count toward runtime input limits.
5. The current vLLM-Omni Qwen-Image-2.1 recipe limits a request to four input images, so that exact runtime would allow one source plus three additional references. SGLang documents multi-image editing but still needs a project capability probe for the exact selected limit. WeeLLM accepts a list of input paths and forwards a list to Diffusers, but does not enforce the official ten-image bound or provide live evidence for it.

### Artifact closure and identity

1. The selected `qwen-image-2.1-Q4_K_M.gguf` is the transformer only: `4,604,557,984` bytes with SHA-256 `833439e91bc1152d28f37aa198c7f6f4218b7de95754c2f7a318a2422ab4b2f8`.
2. The selected companion text encoder is `text_encoders/qwen3vl_8b_int8_convrot.safetensors`: `9,350,798,360` bytes with SHA-256 `8bfd0f6e12abf2d2d697ecc888e5e90b0d6741d6708f05799f53afa560452e8f`.
3. The selected VAE is `vae/qwen_image_2.1_vae_bf16.safetensors`: `675,509,688` bytes with SHA-256 `bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9`.
4. Those three files total approximately 14.63 decimal GB before processor, scheduler, architecture configuration, package cache and outputs. A complete architecture-component package must combine the pinned official base metadata with the selected component files; a GGUF extension or filename is insufficient format detection.
5. The community repository calls the package `Uncensored`, but its own card describes GGUF quantizations of the original upstream base weights and says the runtime has no added safety checker. The project must not record it as a distinct fine-tuned model identity without different weights and evidence.

### Runtime findings

1. WeeLLM added Qwen-Image-2.1 and its GGUF key mapping on 2026-09-20. The inspected code contains a dedicated transformer streamer and passes list-valued images into Diffusers. This is an implemented path, not README-only support, but it is one day old at inspection and has no project or upstream live qualification for this hardware/package.
2. WeeLLM resizes CLI input images and uses unpinned Diffusers-from-GitHub dependencies. Its repository has no license file although package metadata declares MIT. Pinning, installed-source API inspection, exact component-key/shape coverage and private-evaluation-only status are mandatory.
3. SGLang documents Qwen-Image-2.1 editing, multi-image input, component offload, parallelism and GGUF component paths. Its published full-precision RTX 4090 recipe peaks around 22.7 GiB, so it does not establish an 8 GB deployment. The development profile needs separate WeeLLM evidence.
4. vLLM-Omni documents `/v1/images/edits`, multi-image multipart inputs, request/step batching and transformer-only GGUF loading through a model-specific adapter. Its Qwen-Image-2.1 support is current pre-release work, advertises four input images and reports much larger native-memory requirements. It is an external stronger-host route, not evidence for the RTX 5070 WeeLLM service.
5. Neither a model card, successful import nor HTTP 200 proves natural editing, canvas preservation, concurrency, resource bounds or `pixel_exact` behavior. Capability remains keyed by provider, runtime revision, model/package identity and GPU topology.

### 2026-09-23 preflight corrections and hard gaps

1. The [pinned community repository](https://huggingface.co/abenzerps/Qwen-Image-2.1-Uncensored-GGUF/tree/9413f0d899d055df39504a93561ca4671d11e3b6) still exposes the three selected files. Its LFS metadata and [SHA256SUMS](https://huggingface.co/abenzerps/Qwen-Image-2.1-Uncensored-GGUF/blob/9413f0d899d055df39504a93561ca4671d11e3b6/SHA256SUMS) agree on the hashes above. Their exact byte total is 14,630,866,032 before closure and staging. These are public metadata checks, not locally acquired-file hashes.
2. The [community card](https://huggingface.co/abenzerps/Qwen-Image-2.1-Uncensored-GGUF/blob/9413f0d899d055df39504a93561ca4671d11e3b6/README.md) says its int8 Qwen3-VL encoder and BF16 VAE are packaged for ComfyUI. The [official base model index](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/b3179ad355be050328e483a9dfdd9e60cd62adfa/model_index.json) expects Diffusers `Qwen3VLForConditionalGeneration` and `AutoencoderKLQwenImage21`. Compatibility of the selected safetensors' original keys, int8 format, VAE tensor shapes and WeeLLM streamers remains an actual package blocker until complete metadata/header and state-key/shape checks succeed. The filenames and matching architecture labels do not prove it.
3. The current project `.venv` has Diffusers 0.40.0, Transformers 5.17.0, gguf 0.19.0, torch 2.14.0+cu130, OpenAI 3.13.0 and WeeLLM 0.1.0 from commit `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a`. Its installed Diffusers source lacks the Qwen Image 2.1 pipeline, transformer and VAE classes; installed WeeLLM is older than selected revision `d833211e8f307282db2147dc2c9a92bf4363bf5b`. The [current Diffusers Qwen21 page](https://huggingface.co/docs/diffusers/main/api/pipelines/qwenimage21) documents the needed classes but is for main/source, not the installed 0.40.0 release. A pinned, project-local compatible dependency set is required before an import or live claim; reuse the shared `.venv` if compatible and isolate Qwen only after a documented dependency/ABI or regression conflict.
4. Pinned [WeeLLM source](https://github.com/Jit-Roy/WeeLLM/tree/d833211e8f307282db2147dc2c9a92bf4363bf5b) has an actual Qwen21 transformer streamer and [GGUF key map](https://github.com/Jit-Roy/WeeLLM/blob/d833211e8f307282db2147dc2c9a92bf4363bf5b/weellm/io/ggufs/keymaps/transformers/qwen_image_21.py). Its [image editing wrapper](https://github.com/Jit-Roy/WeeLLM/blob/d833211e8f307282db2147dc2c9a92bf4363bf5b/weellm/pipelines/image/weeimagetoimagepipeline.py) silently filters unsupported kwargs. The project must reject unsupported masks, strengths or canvas requirements before calling it. That source does not establish this exact three-component set loads or works on 8 GB.
5. The current managed editor multipart path in `editor_service.py` reads only `metadata`, `source` and `mask`, then restores source/mask. **It cannot carry actual reference image bytes**, so managed multi-reference correction is currently a hard functional gap. The external `openai_images_editor.py` path already transports ordered `[source, *references]` multipart images. A managed Qwen service needs its own versioned, hash-bound ordered reference transport and tests before multi-reference full-flow evaluation.
6. [Diffusers Qwen21 API documentation](https://huggingface.co/docs/diffusers/main/api/pipelines/qwenimage21) says `image=[...]` is one ordered condition set shared by every prompt in a batch. Ordinary prompt-list batching cannot prove simultaneous execution of two independent requests with different reference sets. Use a source-verified per-request batch representation or isolated execution and measure real overlap within resource budgets. A sequential one-worker queue must not be advertised as concurrent capability.
7. [SGLang's current cookbook](https://docs.sglang.io/cookbook/diffusion/Qwen-Image/Qwen-Image-2.1) documents multi-image editing and component GGUF paths, but its batching section says image edits run separately and gives no verified ten-input or 8 GB limit. [vLLM-Omni's Qwen21 recipe](https://recipes.vllm.ai/Qwen/Qwen-Image-2.1) remains pre-release and caps its documented branch at four **total** images, so that branch can expose at most three additional references after the mandatory correction source. The official model maximum remains ten total only where the exact runtime passes it. Neither external profile inherits WeeLLM evidence.

### License boundary

1. Qwen-Image-2.1 uses the Qwen Research License Agreement. The inspected text permits non-commercial research/evaluation and requires a separate license for commercial use.
2. The quantized repository inherits that license. No production-eligible capability may be registered until commercial rights are documented.
3. WeeLLM's missing repository license text continues the risk recorded in N010. Private inspection/evaluation may proceed after an explicit start, but vendoring, redistribution and release eligibility remain blocked.

## Decision impact and tradeoffs

- Add a managed `qwen_image_21_weellm` adapter/service and retain external SGLang/vLLM-Omni profiles behind the common editor capability contract. The service must transport bytes over the wire and must not expose server-local model paths to clients.
- Pin `Q4_K_M`, the int8 text encoder, BF16 VAE, official base revision and WeeLLM revision. Download only the allowlisted files into project-local model storage after authorization.
- Advertise at most nine additional references and only after a progressive real-image test reaches ten total inputs. Runtime-specific lower limits override the model maximum.
- Treat the managed route as private evaluation. It can add a candidate to a reviewed pipeline evaluation but cannot silently replace existing routes or close a production gate under the current licenses.
- Begin with semantic multi-reference editing. Mask, canvas, RGBA and native pixel-exact support require separate evidence. The planned deterministic-composite pixel-exact path may consume a Qwen raw candidate while preserving that raw output and exact provenance.
- A service must prove real overlap or compatible batching. If WeeLLM cannot process independent reference sets non-sequentially within the configured one-GPU envelope, it remains disabled and returns honest capacity/unsupported evidence rather than queuing requests sequentially.

## Validation still required

- Installed-source verification for exact Diffusers, Transformers, GGUF and WeeLLM revisions and callable signatures inside the project `.venv`.
- Complete tensor-name/shape/required-key coverage and offline local-first package preflight.
- Progressive live inputs of one, two, four, eight and ten total images with ordered-role assertions, mixed sizes/aspect ratios, RGBA, duplicates, conflicts and aggregate byte/pixel failures.
- Real edits across people/products, Vietnamese uniforms, landmarks, foods, objects, typography, local/global changes and protected regions, with automated verification plus independent human naturalness review.
- Two-request non-sequential execution or compatible microbatch evidence, overload/cancellation/deadline tests, process-tree RAM and board-VRAM sampling, and zero owned residency after every terminal path.
- Separate external SGLang/vLLM-Omni capability probes for exact API, model identity, input count, concurrency and topology. Do not inherit managed evidence.
- Pixel-exact native and deterministic-composite real-raster matrices with zero outside-mask decoded-pixel mismatch and raw/final provenance.
- Commercial-license and WeeLLM-license evidence before production eligibility or redistribution.

## Index update

The active note register links this note to the queued Qwen-Image-2.1 editor route, multi-reference limits, WeeLLM development microservice, external SGLang/vLLM profiles and pixel-exact qualification plan.
