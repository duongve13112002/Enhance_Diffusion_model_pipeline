# R2 configurable editor backends, FLUX.2 Klein default, Qwen-Image-2.1 and SAM startup deadline

## Task brief

- **Task name:** R2-CONFIGURABLE-EDITOR-BACKENDS.
- **Responsible role:** PM plus implementer (Claude by user delegation, or any later agent following this file). Candidate/plan reviews by an agent are recorded as agent review under user delegation, never as human review.
- **Task difficulty and assigned model:** Hard (dependency migration, three GPU backends, lifecycle protocol change). If the GPT-6 model policy applies to a later agent, use Sol with high effort for WP1-WP4 and Luna with medium effort for WP5-WP7.
- **Reasoning effort and reason:** High for WP1-WP4, because pinning an unreleased Diffusers commit and changing a worker protocol can silently break qualified routes.
- **Objective:** FLUX.2 Klein becomes the default local editing/reference backend. The same `project_editor_v1` editor service loads SDXL, FLUX.2 Klein or Qwen-Image-2.1 as chosen in configuration (change config, restart); Gemini and server runtimes (vLLM-Omni/SGLang) stay selectable routes. SAM 3 gets a separate worker startup deadline.
- **Current status:** `PLANNING` complete; research in [N027](../docs/note/N027-configurable-editor-backends-flux-default.md) and [N028](../docs/note/N028-sam3-cold-start-deadline.md). No runtime change has started.
- **User decisions (2026-09-24, confirmed in chat):**
  1. The plan below is approved.
  2. WeeLLM is accepted as MIT (its `pyproject.toml` declares MIT; the repository has no LICENSE text file). Dev uses WeeLLM because of limited VRAM; the server will use vLLM or SGLang behind an OpenAI-compatible images API.
  3. Qwen-Image-2.1 weights (about 14.6 GB) may be downloaded; the Qwen Research License is acceptable because the project is research, although code must stay production quality.
  4. Switching is config plus restart, not per-request model selection.
  5. SAM option A: a separate worker startup deadline in addition to the inference deadline.
  6. WeeLLM should be updated to a current revision for its new GGUF formats.
  7. After implementation, run the full flow (WP8) on C01-C14 and the N026 prompts with SDXL, FLUX.2 Klein and Qwen-Image-2.1. Start from the existing fixture images and original prompts. Gemini stays off for this comparison. The agent must view every output image. Deliver a private HTML comparison page per case and model.
  8. Run a Gemini diagnostic (WP9) to test whether the Vietnamese/JSON/Chinese weakness is a Qwen limit. It is approved in principle; confirm the exact paid-call cap right before running.
  9. Support every relevant VLM setting (WP10) for llama.cpp, vLLM and SGLang OpenAI-compatible deployments.
  10. Record plans only; implementation starts on the user's explicit command.
- **What was already done:** see N027/N028. Route selection (`editor.services`, `correction.candidate…ordered_service_ids`, `editor-serve --service-id`) already exists; SDXL is qualified; FLUX.2 Klein 4B (Apache-2.0) is downloaded and runs through WeeLLM behind private-evaluation gates; Qwen-Image-2.1 has 18 verified official metadata files only.
- **Scope and affected files (expected):** `requirements-editor.txt`, `requirements-flux-private-eval.txt`, `docs/dependencies-and-environments.md`, `config.py`, `local_editor.py`, `flux2_editor.py`, `flux2_private_http.py`, `flux2_artifacts.py`, `editor_service.py`, `editor_worker.py`, `managed_service_server.py`, `correction_production.py`, new `qwen21_editor.py`, `qwen21_artifacts.py`, `qwen21_component_mapping.py`, `sam3_process.py`, `sam3_worker.py`, `sam3_service.py`, `sam3_client.py`, `support_assembly.py`, every profile with `editor`/`segmentation`, docs (`docs/editors.md`, `configs/README.md`, README, N027/N028), tests.
- **Expected output:** pinned dependencies; re-qualified SDXL/FLUX/SAM evidence; FLUX route production-selectable and first in development profiles; working Qwen-Image-2.1 WeeLLM backend with live evidence on the 8 GB profile; SAM startup deadline; one backend capability table and switching recipe; tests; notes; pushed commits with green CI.
- **Acceptance criteria:** full Windows suite plus static gates green; Linux and Windows CI green; each local backend has current capability and service-concurrency evidence on this machine; a durable-service E2E run for C06 and the tags-mug case with FLUX.2 Klein produces candidates that go through technical and observation verification; switching `ordered_service_ids` and `editor.local.backend` between SDXL, FLUX and Qwen-Image and restarting works without code edits; every started service and GPU allocation is stopped.
- **Constraints and security cautions:** project `.venv` only, all caches/temp/wheels/downloads under the project root; no `.secrets/` access except through project code; `allow_cloud=false` unless the user enables Gemini; pin exact commits and hashes; never silently substitute a model, quantization or VAE; do not change OS security settings.
- **What must not be repeated:** installing unpinned `diffusers @ main`; reusing evidence produced for an older implementation; treating SDXL whole-image inpainting as a relighting editor; asking the 2B model for IDs/offsets/plans.

### Configuration impact

- `editor.local.backend` / `EditorServiceSelectionSettings.backend`: add `qwen_image_2_1` (and keep `sdxl_inpainting`, `flux2_klein_native_mask`, `gemini`, `external`).
- WeeLLM runtime settings (`weellm_revision`, `weellm_vram_budget_gb`, `weellm_vram_reserve_gb`, `weellm_ram_budget_gb`, `weellm_prefetch`, `weellm_cache_to_ram`) apply to both FLUX and Qwen-Image profiles; required when the backend uses WeeLLM, rejected otherwise.
- Qwen-Image artifact settings: transformer/text-encoder/VAE repository, revision, manifest path and file paths; reference hard/soft limits bounded by capability evidence (model card 10, runtime evidence decides).
- FLUX route flags: `production_eligible`, `evaluation_only`, `private_evaluation_enabled`, `private_license_ambiguity_acknowledged` become profile decisions; the license-ambiguity gate is removed from code for WeeLLM under the recorded user decision.
- `correction.candidate…ordered_service_ids`: development profiles list the FLUX route first.
- New `segmentation.worker_startup_timeout_seconds` (strict float, bounded) next to the existing `request_deadline_seconds`; SAM client and support-assembly timeouts derive from both.
- Dependency identities: exact WeeLLM commit, exact Diffusers commit, `huggingface_hub>=1.32` pin, new `torchao`, `av`, `peft` pins.

## Work packages

Order: WP0 → WP1 → WP2 → (WP3 and WP5 in parallel) → WP4 → WP6 → WP7 → WP10 → WP9 → WP8. WP10 comes before WP9 because the diagnostic needs per-request thinking; WP8 runs last with the best qualified VLM configuration. Stop and report after any failed gate instead of loosening it.

### WP0 Baseline and safety net

1. Record current `pip freeze` of `.venv` under ignored `runs/r2-baseline/` and copy the current SDXL/FLUX/SAM evidence paths and hashes into this file's completion report.
2. Run the full Windows suite and static gates on the unchanged tree; note the result.
3. Acceptance: baseline green; rollback recipe written (reinstall from the recorded freeze).

### WP1 Dependency migration (WeeLLM + Diffusers)

1. Choose WeeLLM commit (at planning time the latest was `9ba38ac8f578`, 2026-09-24; re-check and record the exact SHA and date).
2. Choose the Diffusers main commit that WeeLLM's code needs: it must export the Qwen-Image-2.1 pipeline/transformer/VAE classes and `Flux2KleinInpaintPipeline`. Verify by importing the classes from the installed commit, not from docs.
3. Dry-run the resolver inside `.venv` with `PIP_CACHE_DIR`, `TMP`, `TEMP` and build directories under the project; install with `--no-deps` where needed to keep exact pins; add `huggingface_hub`, `torchao`, `av`, `peft` exact pins; run `pip check`.
4. Update `requirements-editor.txt` (Diffusers commit, gguf, new pins) and `requirements-flux-private-eval.txt` (WeeLLM commit); update `docs/dependencies-and-environments.md`. CPU CI must still install: if the Diffusers git pin cannot install with `--only-binary`, split the editor-runtime profile from what CI installs and record why.
5. Replace the SDXL `diffusers == "0.40.0"` gate with the pinned Diffusers identity (version string plus commit recorded in `SDXL_RUNTIME_REVISION`), and update any other exact-version gates (FLUX, Qwen, SAM Transformers stays 5.17.0 unless WeeLLM forces a change).
6. Acceptance: CPU suite green; `doctor` passes; all three backends import; no network access at runtime.

### WP2 Re-qualify SDXL and SAM on the new stack

1. `editor-live-smoke` for SDXL and the service-concurrency smoke, as done in N026; update evidence paths/hashes in local and example profiles.
2. `sam3-live-smoke` (and parity, if the Transformers version changed); update evidence.
3. Acceptance: both pass; GPU returns to baseline after each run.

### WP3 FLUX.2 Klein as a normal default route

1. Remove only the WeeLLM license-ambiguity requirement from code and profiles, citing the user decision; keep all evidence, capability and key-coverage checks (`time_in` bridge, full transformer key coverage, component closure).
2. Upgrade the adapter to the new WeeLLM API if it changed; keep native `mask_image`/`strength` calls and bypass WeeLLM's kwargs filtering.
3. Make the FLUX route selectable like SDXL: `production_eligible` and `evaluation_only` are profile values; the correction production path must accept it when its evidence is current.
4. References: qualify ordered references through the same service (source plus up to the evidence-proven count; vLLM-Omni documents four). Advertise only what was exercised.
5. Run FLUX capability, service-concurrency and HTTP qualifications; update evidence.
6. Put the FLUX route first in `ordered_service_ids` in `configs/dev.yaml`, the local evaluation profiles and relevant examples; keep SDXL as a second route.
7. Acceptance: FLUX evidence current; `editor-serve --service-id <flux>` starts without private flags; a C06 and tags-mug durable run produces verified-or-rejected FLUX candidates.

### WP4 Qwen-Image-2.1 WeeLLM backend

1. Download the selected transformer (Q4_K_M GGUF), Qwen3-VL encoder and VAE into `models/editors/qwen-image-2.1/` through `qwen21_artifacts.py` with pinned revisions and SHA-256; prefer the official Diffusers VAE, since the community ComfyUI VAE shares no tensor names with it (N016). Never relabel or convert silently.
2. Extend `qwen21_component_mapping.py` to prove full key/shape closure for the chosen files against the pinned Diffusers classes.
3. New `qwen21_editor.py` adapter behind `project_editor_v1`: WeeLLM streaming with VRAM/RAM budgets, native mask/edit semantics as supported by the pipeline, ordered references bounded by evidence (model card allows 10 inputs including SOURCE), prompt handling within the text-encoder limit (reuse the tokenizer-check pattern from the SDXL fix), transient child per generation group like FLUX.
4. Add `qwen_image_2_1` to the backend enums, profiles (a new example profile), `service-info` and capability loading.
5. Live-qualify on the 8 GB profile: capability, service concurrency, HTTP. Record time per image (WeeLLM benchmarks suggest minutes) and peak VRAM/RAM.
6. Acceptance: the service runs Qwen-Image-2.1 end to end on this machine within budgets, or the task reports a precise capability limit with evidence instead of a success-shaped stub.

### WP5 SAM worker startup deadline (option A)

1. Add a `ready` frame to the SAM worker protocol, emitted after model load and device placement.
2. `sam3_process.py`: bound spawn-to-ready by `worker_startup_timeout_seconds` and ready-to-result by the existing request deadline; report `startup_timed_out` separately from `deadline_exceeded`.
3. Service and clients: the HTTP deadline, `Sam3ExternalClient` timeout and support-assembly `sam_timeout_seconds` must cover startup plus inference; validate that the configured values are consistent.
4. Config: `segmentation.worker_startup_timeout_seconds` in every profile (development value chosen to cover the observed 100 s cold import, for example 180 s), with validation, non-default override and failure tests.
5. Consider the same split for editor workers (same cold-import pattern); implement only if the user agrees or a live failure shows it.
6. Acceptance: CPU tests for both timeout paths; a live SAM run records separate startup and inference durations.

### WP6 Switching recipe and capability table

1. `docs/editors.md`: one table per backend with runtime, license, references, mask support, VRAM/RAM, evidence file and status.
2. `configs/README.md`: the exact switching recipe (edit `editor.local.backend` or the route list, restart `editor-serve`, required evidence).
3. A test that loads each example profile and asserts the selected route and backend without code changes.

### WP7 Server route (vLLM-Omni / SGLang)

1. Keep the existing `openai_images_edit` external route; add example profiles for FLUX.2 Klein and Qwen-Image-2.1 endpoints with exact provider/runtime/model identity.
2. Qualification needs a real endpoint; mark live results `not_run` until the user supplies one.

### WP8 Full-flow comparison of SDXL, FLUX.2 Klein and Qwen-Image-2.1 (user requirement, 2026-09-24)

The user asked that, once WP0-WP7 are done, the complete flow is run on many cases and each case is edited by all three local editors to find which one works best.

1. Cases: every defined evaluation case with the project's own images. At planning time these are the 14 cases C01-C14 in `configs/evaluation/sprint4-cases.yaml` (7 source images and 2 references in `outputs/sprint4/fixtures/`) plus the constructed multilingual/format prompts from N026 (Vietnamese, JSON, XML, tags). Confirmed by the user on 2026-09-24.
2. Flow per case: the full durable-service path, meaning knowledge/embedding reference retrieval where the case uses references, Qwen planner, agent plan review under user delegation, observation audit, SAM 3 support, editor, technical and observation verification, and agent candidate review. The upstream prompt-enhancement and generation service is not part of this repository; the user chose to start from the existing fixture images and original prompts, passing a case's enhanced prompt only as the optional non-authoritative input. The report must state that upstream enhancement and generation were not exercised.
3. Fair comparison: plan and review each case once, then run the same approved plan, support masks and seed policy on each editor by switching the configured route (`ordered_service_ids` with one editor at a time) and restarting `editor-serve`. A backend that cannot satisfy a strict requirement, such as references on SDXL, is reported as `unsupported`, not as a failure and not by silently dropping the reference.
4. Self-validation: the agent views every source, mask and candidate image, writes a short visual judgement per requirement and preservation goal, and compares it with the automatic verifier verdict. These judgements are agent review under user delegation, not human review.
5. Scope: the three local editors only; Gemini stays off (`allow_cloud=false`), confirmed by the user.
6. Output for the user: a private HTML comparison page (published as an artifact; one row per case with source, mask and the SDXL, FLUX.2 Klein and Qwen-Image-2.1 results) built from a per-case, per-model gallery (source, mask, raw candidate, final candidate, verifier verdict, agent judgement, time, peak VRAM/RAM) in an ignored project folder `runs/r2-editor-comparison/<run-id>/`, plus a summary table ranking the three editors by accepted cases, preservation failures, unsupported cases and cost.
7. Only one heavy model is resident at a time on the 8 GB machine; every service is stopped and the GPU returned to baseline after each editor pass.
8. Acceptance: every case has a recorded outcome for every editor (`accepted`, `rejected`, `review`, `unsupported` or a precise failure code); the gallery and summary exist; no outcome is claimed without its image having been viewed.

### WP9 Gemini diagnostic: is the vi/JSON/zh weakness a Qwen model limit? (user requirement, 2026-09-24)

Background: in N026 the application-owned segmentation parsed tags, JSON, XML, prose and CJK correctly, and xml-umbrella was correct. The failures are semantic. json-lake's audit described the current sky instead of the target. vi-mug's audit added spurious table edits. zh-mug's planner could not split the sentence into atomic excerpts. Every profile used `thinking: false` and greedy or near-greedy sampling. The user asked to call Gemini on the same inputs to see whether Qwen3.5-2B is the cause.

1. Current capability (code inspection): Gemini exists only as the planner fallback (`requirement_planner.gemini_fallback`, model `gemini-3.1-flash-lite`). `audit_service.py`, `observation_audit.py`, `visual_verifier.py` and `observation_verify.py` call only the configured Qwen vision service. A Gemini diagnostic of the audit and verifier therefore needs a provider-neutral VLM stage client, not a hidden fallback.
2. Design: add an explicitly labelled `diagnostic` provider selection per stage (planner, audit, verifier) that can target Gemini with the same observation schemas and prompt revisions. It must be off by default, allowed only with `allow_cloud=true` and a per-run paid-call cap, and recorded as evaluation evidence. It is not a production fallback and must not change the Qwen-first rule for Sprint 4 cases.
3. Experiment matrix: vi-mug, json-lake, zh-mug, plus xml-umbrella and tags-mug as controls. For each case run Qwen with thinking off, Qwen with thinking on (budget from WP10) and Gemini. Keep identical images, prompts and schemas, and record raw replies, parsed plans and agent plan-review verdicts.
4. Decision rule: if Gemini is correct where Qwen fails on the same schema, record a model-capacity limit and propose a stronger VLM or thinking profile. If Gemini fails the same way, the prompt or schema design is the cause and must be fixed before blaming the model.
5. Cost and permission: the user approved the diagnostic in principle on 2026-09-24. The exact call cap (planned at most 15 logical calls, five cases × three stages) is confirmed with the user right before the run. Credentials are loaded only by project code from `.secrets/`.
6. Output: note N029 with the matrix, raw-evidence paths and conclusion, and an update of N026's remaining-work list.

### WP10 Complete, provider-aware VLM configuration for llama.cpp, vLLM and SGLang (user requirement, 2026-09-24)

The user may deploy the VLM with llama.cpp, vLLM or SGLang behind an OpenAI-compatible API and wants every relevant setting supported.

Current state (code inspection, `config.py` `VisionSettings`, `qwen_service.py`, `qwen_client.py`):

| Setting | Current support |
|---|---|
| `thinking`, `reasoning_budget_tokens` | Server-wide llama.cpp launch flags `--reasoning on/off` and `--reasoning-budget`; not per request, and nothing is sent to an external server |
| reasoning effort | None for Qwen; Gemini editor only has `thinking_level` |
| `sampling_temperature`, `sampling_top_p`, `sampling_presence_penalty` | Sent per request through the `openai` SDK |
| `sampling_top_k`, `sampling_min_p` | Sent through `extra_body` for managed llama.cpp only; external endpoints reject them as unqualified |
| seed, `repetition_penalty`, `frequency_penalty`, stop sequences | Not supported |
| Per-stage settings (planner, audit, verifier) | None; all stages share the `vision` block |

Plan:

1. Research first (official docs plus the pinned source of each runtime version): how llama.cpp b10883, vLLM and SGLang accept per-request thinking control (for example `chat_template_kwargs.enable_thinking` for Qwen templates), thinking budget, reasoning output separation, `top_k`, `min_p`, `repetition_penalty`, `seed`, stop sequences and structured output (`response_format` JSON schema and grammar backends). Record the supported and unsupported fields per runtime and version in a note. Do not invent parameter names.
2. Introduce an explicit `vision.runtime` identity (`llama_cpp` | `vllm` | `sglang`) with pinned version, plus a runtime adapter that maps one provider-neutral settings model to that runtime's documented request fields. An unsupported field fails validation at startup instead of being silently dropped.
3. Add the settings: per-request `thinking` and `thinking_budget_tokens` (with a separate server-launch default for managed llama.cpp), seed, `repetition_penalty`, `frequency_penalty`, stop sequences, and the existing temperature, top-p, top-k, min-p and presence penalty. Every field gets a strict type, bounds, a place in every profile and a non-default override test.
4. Per-stage overrides: optional `requirement_planner.vision_overrides`, `audit_vision_overrides` and `verification_vision_overrides` limited to sampling, thinking and output-token fields, merged over `vision` and validated against the runtime adapter.
5. Reasoning output: persist separated reasoning text only as ignored evaluation evidence if the user approves, never inside contracts; count reasoning tokens against `max_output_tokens` according to the runtime's documented behavior.
6. Qualification: CPU contract tests with recorded request payloads per runtime; live qualification of managed llama.cpp on this machine; vLLM and SGLang marked `not_run` until the user supplies endpoints, then qualified per endpoint and version.
7. Example profiles: `configs/vlm-llamacpp.example.yaml`, `configs/vlm-vllm.example.yaml`, `configs/vlm-sglang.example.yaml`.

Configuration impact (WP9-WP10): new `vision.runtime` and version identity; per-request thinking and budget fields; seed, repetition and frequency penalties and stop fields; per-stage override blocks; a per-stage diagnostic provider selection with paid-call cap; `top_k`/`min_p` allowed on external runtimes once qualified. Each needs validation, profile entries and override or failure tests.

## Completion report

- **Work completed:** not started.
- **Result and evidence:** none yet.
- **Important changes and reasons:** none yet.
- **Problems, risks and remaining work:** Diffusers main is unreleased and may break SDXL or FLUX; Qwen-Image-2.1 on 8 GB through WeeLLM may take many minutes per image; the Qwen Research License is acceptable only for this research project and must be revisited before any commercial use.

### Configuration audit

To be filled per changed value when implementation lands (see the Configuration impact list above).

## Handoff

- **Current status:** plan approved by the user on 2026-09-24 and extended the same day with WP8-WP10; implementation not started; waiting for the user's explicit start command.
- **What was already done:** research in N027 (editor backends), N028 (SAM cold start) and N029 (VLM multilingual weakness and settings coverage); decisions 1-10 recorded above; CI green on Linux and Windows for commit `9c95c71`. The Windows Node curator keyboard-navigation test is a known 5,000 ms flake that passed on rerun.
- **What the next agent must do:** read this file, `tasks/PROJECT_CONTEXT.md` and N026-N029. Then start at WP0 and follow the order WP0 → WP1 → WP2 → (WP3, WP5) → WP4 → WP6 → WP7 → WP10 → WP9 → WP8. After every work package, update this file's completion report and configuration audit, `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `implementation-notes.md`. Stop every service and GPU allocation you start. Confirm the paid Gemini call cap with the user before WP9. Research exact runtime parameter names before WP10 code.
- **What must not be repeated:** unpinned installs, stale evidence reuse, silent model/VAE substitution, SAM root-cause claims that N028 already excluded (disk speed, bytecode compilation); blaming the prompt parser for the vi/JSON failures (N029: they are semantic audit errors); wiring Gemini as a hidden audit/verifier fallback; guessing vLLM/SGLang parameter names.
