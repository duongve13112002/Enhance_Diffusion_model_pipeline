# R2 WP4 Qwen-Image-2.1 WeeLLM editor backend

## Task brief

- **Task name:** R2-WP4-QWEN-IMAGE-21-BACKEND.
- **Responsible role:** AI Engineer (delegated implementer), independent QA afterwards.
- **Task difficulty and assigned model:** Hard. Host Claude Code, Claude Opus 5.5 through the general-purpose agent with `model: opus` (planned definition `opus-implementer-xhigh`; not loaded in this PM session, R2 decision 17). Escalation to Fable 5.1 only after a recorded Opus blocker.
- **Reasoning effort and reason:** planned `xhigh`: new model family, mixed-format component closure, 8 GB budget and a 14.6 GB acquisition. Constraint: per-agent effort cannot be set in this session.
- **Preloaded skills:** `config-audit`, `gpu-live-run`, `handoff-report` (read `.claude/skills/<name>/SKILL.md` first).
- **Objective:** add a `qwen_image_2_1` backend behind the same `project_editor_v1` editor service, running Qwen-Image-2.1 through WeeLLM with VRAM/RAM budgets on the 8 GB machine, or report a precise, evidenced capability limit (R2 WP4; user decisions 3 and 6).
- **Current status:** `IMPLEMENTING` once dispatched.
- **What was already done:** [N016](../docs/note/N016-qwen-image-2-1-weellm-service-planning.md), [N020](../docs/note/N020-qwen21-component-mapping.md) and [N027](../docs/note/N027-configurable-editor-backends-flux-default.md). Official `Qwen/Qwen-Image-2.1` revision `b3179ad355be050328e483a9dfdd9e60cd62adfa` (18 metadata files verified locally by `qwen21_artifacts.py`); community component revision `9413f0d899d055df39504a93561ca4671d11e3b6` (transformer Q4_K_M GGUF, Qwen3-VL text encoder with 254 int8 `comfy_quant` layers, BF16 community VAE; 14.63 GB total). Header mapping is complete (297 transformer / 750 encoder / 238 VAE names and shapes), but the community VAE is BF16 against an F32 official architecture and needs a structural remap with 76 temporal-kernel squeezes; ConvRot/`comfy_quant` dequantization must be source-verified. WP1 installed Diffusers and WeeLLM pins that export the Qwen-Image-2.1 classes; WP3 made FLUX a normal route; WP5 added per-route editor startup deadlines. Open P2 from [QWEN21_DOWNLOAD_DEADLINE_TASK](QWEN21_DOWNLOAD_DEADLINE_TASK.md): the acquisition path lacks explicit HEAD, read-idle, whole-operation and lock deadlines.
- **WP1 findings that change this brief:**
  - The pinned Diffusers commit `e0118ade2f60`'s `QwenImage21Pipeline.__call__` has no `mask_image` parameter.
  - SGLang `main` also edits Qwen-Image-2.1 only through ordered condition images ([N030](../docs/note/N030-openai-compatible-runtime-protocols.md) addendum).
  - Therefore do not advertise native masked editing. Advertise reference/instruction editing, and state explicitly that outside-mask preservation depends on WP11 `deterministic_composite` unless you prove a native mask path in the pinned source.
  - `QWEN21_WEELLM_REVISION` (`d833211e…`) is stale. Re-derive it from the WP1 WeeLLM pin (`df785ea5`), with its own validation and tests ([N031](../docs/note/N031-r2-editor-runtime-pins.md)).
- **Scope and affected files:** `qwen21_artifacts.py`, `qwen21_component_mapping.py`, new `qwen21_editor.py`, `config.py`, `editor_service.py`, `editor_worker.py`, `editor_process.py`, `managed_service_server.py`, `correction_production.py`, `cli.py` (bootstrap/serve/smoke wiring), new `configs/qwen-image-2-1.example.yaml`, the Qwen-Image route in `configs/dev.yaml` (as a non-first route) and local evaluation profiles, `docs/editors.md`, N016/N020, tests. Weights go only to `models/editors/qwen-image-2.1/`.
- **Expected output:** pinned, hash-verified local components; full key/shape/dtype closure proof for the chosen files against the pinned Diffusers classes; a transient-child WeeLLM adapter with native mask/edit semantics as the pipeline supports them, ordered references bounded by evidence, a prompt length check against the text-encoder limit, VRAM/RAM budgets and the WP5 startup deadline; `qwen_image_2_1` in the backend enums, `service-info` and capability loading; live capability, service-concurrency and HTTP qualification on this machine with time per image and peak VRAM/RAM.
- **Acceptance criteria:** the service edits end to end on this machine within the configured budgets and passes its qualifications with GPU back at baseline, or the task reports an exact capability limit with evidence instead of a stub; full Windows suite with `--cov-fail-under=85` plus static gates pass.
- **Constraints and security cautions:** acquisition only from the pinned sources into the validated project-local path, with explicit, configured deadlines; verify size and SHA-256 after download; prefer the official Diffusers VAE (N016: the community VAE shares no tensor names with it) and download it with a pinned revision if chosen; never relabel, convert silently or substitute a quantization or VAE; use `--use-hf-token` only if a repository actually requires authentication (credentials only through project code; never open `.secrets/`); no cloud call; one heavy model at a time; the Qwen Research License applies (research use accepted by the user).
- **What must not be repeated:** Diffusers pipeline-level GGUF loading where the pinned library supports GGUF only at component/model level; inferring format from file extension; header agreement treated as payload proof.

### Configuration impact

- `editor.local.backend` / `EditorServiceSelectionSettings.backend`: add `qwen_image_2_1`.
- Qwen-Image artifact settings: transformer, text-encoder and VAE repository, revision, file paths, sizes and SHA-256, manifest path; family, variant, task, quantization and format as separate validated identities.
- WeeLLM runtime settings for the Qwen-Image route (`weellm_revision`, VRAM budget/reserve, RAM budget, prefetch, cache-to-RAM), required for WeeLLM backends and rejected otherwise.
- Inference settings exposed per route: steps, guidance, strength or its equivalent, seed policy, output geometry limits, prompt token limit, reference hard/soft limits bounded by exercised evidence (model card allows 10 inputs including SOURCE).
- Acquisition deadlines: HEAD, read-idle, whole-operation and lock timeouts.
- Worker startup deadline for the Qwen-Image route (from WP5) with its measured development value.
- Evidence bindings for capability, concurrency and HTTP reports.

## Completion report

- **Work completed:** pending.
- **Result and evidence:** pending.
- **Important changes and reasons:** pending.
- **Problems, risks and remaining work:** pending.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| pending | | | | | |

## Handoff

- **Current status:** pending.
- **What was already done:** pending.
- **What the next agent must do:** WP6 capability table and switching recipe.
- **What must not be repeated:** pending.
