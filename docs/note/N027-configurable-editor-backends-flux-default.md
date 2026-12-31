# N027 Configurable editor backends with FLUX.2 Klein as default

Status: research complete; plan approved by the user on 2026-09-24 and detailed in [R2 task](../../tasks/archive/closed-20261231/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md). Plan item 2 was implemented in R2 WP3 on 2026-09-25 (see below); the other items are tracked in their own work packages. Owner: Claude (user-delegated).

## Question and purpose

The user wants FLUX.2 Klein, not SDXL, as the default editing/reference backend, and wants one diffusion editor service whose model is chosen by configuration (change config and restart) across SDXL, FLUX.2 Klein, Qwen-Image-2.1 and Gemini. On the 8 GB development machine the local runtime is WeeLLM; on the server the user will deploy vLLM-Omni or SGLang behind an OpenAI-compatible images API. The user also asked to update WeeLLM for its new GGUF support.

User decisions recorded on 2026-09-24: WeeLLM is accepted as MIT-licensed; switching is by configuration plus restart; Qwen-Image-2.1 should run locally through WeeLLM with VRAM/RAM budgets like FLUX.2 Klein; research comes before implementation.

## Sources and evidence

- Code inspection: `config.py` (`EditorSettings`, `EditorServiceSelectionSettings`, `LocalEditorSettings`), `managed_service_server.py`, `local_editor.py`, `flux2_editor.py`, `flux2_private_http.py`, `openai_images_editor.py`, `qwen21_artifacts.py`, `qwen21_component_mapping.py`, profiles `configs/r1-c06-three-route-evaluation.example.yaml` and `configs/flux2-klein-native-mask.example.yaml`; notes [N010](N010-sprint5-gemini-fallback-weellm-flux2.md), [N016](N016-qwen-image-2-1-weellm-service-planning.md), [N018](N018-editor-reference-limits-and-evidence.md), [N020](N020-qwen21-component-mapping.md).
- WeeLLM (GitHub `Jit-Roy/WeeLLM`, accessed 2026-09-24): `pyproject.toml` declares `license = { text = "MIT" }` and the MIT classifier; the repository still has no LICENSE text file. Latest commit `9ba38ac8f578` (2026-09-24). Relevant history: Qwen-Image 2.1 support and GGUF key map (`8be7df771f51`, `d833211e8f30`, 2026-09-20), GGUF/quantized speed-ups (`03a6358a1318`, `c2be3382f8cc`, 2026-09-21), ComfyUI `comfy_quant` safetensors handling (`8db48b0bb240`), and new GGUF dtype/integer support (`b7c62d9b49ad`, `978ccefbbf84`, `9ba38ac8f578`). The README lists FLUX.2 Klein 4B/9B and Qwen Image 2.1 for generation and editing with `vram_budget`/`ram_budget` controls. The project currently pins the older `0a60b4d1335d`.
- WeeLLM latest dependencies: `diffusers @ git+https://github.com/huggingface/diffusers` (unpinned main), `transformers>=5.14.1`, `huggingface_hub>=1.32.0`, `torchao>=0.18.0`, `av`, `peft` (requirements file).
- Diffusers on PyPI: latest release is 0.40.0 (2026-08-20). Its `qwenimage` pipeline package has the Qwen-Image/Edit/EditPlus/Inpaint pipelines but no Qwen-Image-2.1 classes, which exist only on Diffusers main (N016).
- Licenses (Hugging Face API/model card, accessed 2026-09-24): `black-forest-labs/FLUX.2-klein-4B` is Apache-2.0; `Qwen/Qwen-Image-2.1` is the "Qwen Research License Agreement" (`license:other`), which may restrict commercial use; its card allows up to 10 reference images.
- Server runtimes (web search, accessed 2026-09-24): vLLM-Omni serves FLUX.2 Klein through `/v1/images/edits` with multi-image input limited by model metadata to four references ([PR 7430](https://github.com/vllm-project/vllm-omni/pull/7430), [Image Edit API](https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_edit_api/)); SGLang Diffusion documents day-zero Qwen-Image-2.1 support with multi-image editing and an OpenAI-compatible API ([LMSYS blog](https://www.lmsys.org/blog/2025-11-07-sglang-diffusion/), [SGLang cookbook](https://cookbook.sglang.io/diffusion/Qwen-Image/Qwen-Image-Edit)). These are documentation claims, not project qualification.

## Findings

1. Configuration-selected routes already exist. `editor.services` names routes with protocol (`project_editor_v1`, `gemini_interactions`, `openai_images_edit`) and backend (`sdxl_inpainting`, `flux2_klein_native_mask`, `gemini`, `external`); `correction.candidate…ordered_service_ids` chooses the order (for example `[sdxl, flux2-klein, gemini-c06]`); `editor-serve --service-id` starts the matching managed runner. Switching by config plus restart therefore needs no new orchestration concept; it needs every backend to be a normal, qualified route.
2. FLUX.2 Klein 4B (distilled, Q4_K_M transformer, Qwen3-4B Q5_K_M text encoder) is downloaded and runs through WeeLLM with explicit `weellm_vram_budget_gb`, `weellm_vram_reserve_gb`, `weellm_ram_budget_gb`, `weellm_prefetch` and `weellm_cache_to_ram` settings (B3: the three budgets are now integer bytes in the shared `resources` block; WeeLLM receives bit-identical GiB arguments). It is locked behind private-evaluation gates (license-ambiguity acknowledgement, three live reports, `evaluation_only: true`, `production_eligible: false`) that exist only because of the missing LICENSE file, which the user has now resolved. Native-mask editing is qualified historically; ordered references are a private evaluation contract; the current HTTP evidence is stale after service changes.
3. SDXL is the only fully qualified local route; its adapter hard-requires Diffusers `0.40.0` and accepts no references.
4. Gemini is implemented and route-selectable but needs `allow_cloud=true` and a paid-call budget.
5. Qwen-Image-2.1 has only artifact identity work: 18 non-weight official files are downloaded and verified; about 14.6 GB of weights (Q4_K_M transformer, int8 Qwen3-VL encoder, VAE) are not downloaded; the community ComfyUI VAE shares zero tensor names with the official Diffusers VAE (N016); no loader exists; `LocalEditorSettings.backend` has no Qwen value. It needs Diffusers main and the newer WeeLLM.
6. Updating WeeLLM to its latest commit pulls unpinned Diffusers main. That breaks the SDXL `diffusers == 0.40.0` gate and changes the implementation identity that SDXL, FLUX and service evidence bind. It must be done by pinning exact WeeLLM and Diffusers commits, updating requirement files and re-qualifying every local route. `huggingface_hub` must move from 1.31.0 to at least 1.32.0 and `torchao`, `av`, `peft` become new dependencies.
7. Reference limits differ per runtime and must stay capability-bound: SDXL 0; FLUX.2 Klein 4 on vLLM-Omni, local WeeLLM unqualified; Qwen-Image-2.1 up to 10 by model card, 4 on the current vLLM-Omni recipe; Gemini configured at most 4.

## Decision impact and approved plan

Approved on 2026-09-24. The user accepted the Qwen-Image-2.1 download and the Qwen Research License because the project is research; code must still be production quality, and the license must be revisited before any commercial use.

1. Pin WeeLLM `9ba38ac8f578` and a Diffusers main commit that contains Qwen-Image-2.1; resolve dependencies inside `.venv` with project-local caches; replace the SDXL exact-version gate by the pinned identity; re-qualify SDXL, FLUX and SAM.
2. Promote FLUX.2 Klein to a normal managed route (record the user's MIT decision, remove only the license-ambiguity gate, keep evidence and capability binding), qualify native mask, references, service concurrency and HTTP, and make it the first entry of `ordered_service_ids` in the development profiles.
3. Add a `qwen_image_2_1` WeeLLM backend behind the same `project_editor_v1` service: exact component closure using official Diffusers VAE/config, VRAM/RAM budgets, capability-bound reference limit, live qualification on 8 GB. Requires downloading about 14.6 GB (approved).
4. Keep server deployment on the existing `openai_images_edit` external route for vLLM-Omni/SGLang, with per-endpoint qualification for FLUX.2 Klein and Qwen-Image-2.1.
5. Document one backend capability table and one switching recipe; keep each switch a config edit plus restart.

WP3 outcome for item 2 ([task](../../tasks/archive/closed-20261231/R2_WP3_FLUX_DEFAULT_ROUTE_TASK.md)):

- The license-ambiguity and private-evaluation selectors were removed, and the MIT decision is recorded. The loader still requires the installed WeeLLM metadata to declare MIT.
- `production_eligible`/`evaluation_only` are explicit profile decisions.
- `dev.yaml` and the local evaluation profiles order `[flux2-klein, sdxl]` with FLUX production eligible, which awaits PM/user confirmation.
- The time-embedding bridge was replaced by an exact key-coverage proof ([N031](N031-r2-editor-runtime-pins.md)).
- Fresh base, service and HTTP reports were bound on Windows/RTX 5070. The reference profile's HTTP report exercised exactly three ordered references.
- Superseded 2026-10-01 (audit D4): correction reaches FLUX references only through the served Images Edit route, where `support_assembly` checks the rights of each reference; no separate reference-rights gate exists.

## Validation still required

Apart from the WP3 FLUX Windows evidence, the items above are live-unqualified until their re-qualification runs. FLUX preservation and reference-conditioning quality are still unmeasured, and PM durable C06/tags-mug E2E with FLUX remains pending. The Diffusers main commit choice, WeeLLM behavior on the 8 GB profile for Qwen-Image-2.1, reference quality and preservation quality have no project evidence yet.

## Index update

Rows N027 and N028 added to [README.md](README.md).
