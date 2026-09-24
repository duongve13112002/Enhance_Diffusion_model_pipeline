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

Order: WP0 → WP1 → WP2 → (WP3 and WP5 in parallel) → WP4 → WP6 → WP7 → WP8. Stop and report after any failed gate instead of loosening it.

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

## Completion report

- **Work completed:** not started.
- **Result and evidence:** none yet.
- **Important changes and reasons:** none yet.
- **Problems, risks and remaining work:** Diffusers main is unreleased and may break SDXL or FLUX; Qwen-Image-2.1 on 8 GB through WeeLLM may take many minutes per image; the Qwen Research License is acceptable only for this research project and must be revisited before any commercial use.

### Configuration audit

To be filled per changed value when implementation lands (see the Configuration impact list above).

## Handoff

- **Current status:** plan approved by the user on 2026-09-24; implementation not started.
- **What was already done:** research (N027, N028); decisions recorded above; CI green on Python for commit `9c95c71`.
- **What the next agent must do:** start at WP0 and follow the order above; update this file's completion report, configuration audit and `tasks/STATUS.md` after every work package.
- **What must not be repeated:** unpinned installs, stale evidence reuse, silent model/VAE substitution, SAM root-cause claims that N028 already excluded (disk speed, bytecode compilation).
