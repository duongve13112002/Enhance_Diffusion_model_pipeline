> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 configurable editor backends, FLUX.2 Klein default, Qwen-Image-2.1 and SAM startup deadline

## Task brief

- **Task name:** R2-CONFIGURABLE-EDITOR-BACKENDS.
- **Responsible role:** PM plus implementer (Claude by user delegation, or any later agent following this file). Candidate/plan reviews by an agent are recorded as agent review under user delegation, never as human review.
- **Task difficulty and assigned model:** Hard overall (dependency migration, three GPU backends, lifecycle protocol change). Routing, effort and skills per work package are in the [delegation plan](#delegation-plan-claude-code) under the CLAUDE.md section 13 host policy: on Claude Code, Sonnet 5 for easy/medium work, Opus 5.5 for hard work, Fable 5.1 only after a recorded Opus blocker.
- **Reasoning effort and reason:** Set per work package in the delegation plan. WP1 and WP4 use `xhigh` because pinning an unreleased Diffusers commit or loading a new 14.6 GB model family can silently break qualified routes.
- **Objective:** FLUX.2 Klein becomes the default local editing/reference backend. The same `project_editor_v1` editor service loads SDXL, FLUX.2 Klein or Qwen-Image-2.1 as chosen in configuration (change config, restart); Gemini and server runtimes (vLLM-Omni/SGLang) stay selectable routes. SAM 3 and every managed editor worker get a separate, configurable worker startup deadline. A transparent `deterministic_composite` preservation strategy (WP11, the queued PX-01 task) lands before the three-editor comparison. Every service becomes independently deployable on separate hosts with inbound authentication, HTTPS, configurable GPU sharing and measured concurrent multi-request handling (WP12).
- **Current status:** `PLANNING` complete; research in [N027](../docs/note/N027-configurable-editor-backends-flux-default.md) and [N028](../docs/note/N028-sam3-cold-start-deadline.md). Plan amended on 2026-09-25 with decisions 11-23 (WP12 added by decisions 20-23). No runtime change has started.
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
- **User decisions (2026-09-25, confirmed in chat):**
  11. No vLLM, vLLM-Omni or SGLang endpoint exists yet. Their behavior is covered by test-only mock servers under `tests/` that emulate the documented wire protocol of a pinned runtime version (the latest stable release at research time unless the user names one). Evidence is labelled `mock_contract`; live qualification stays `not_run`; no profile may point at a mock, and no runnable mock server ships outside the tests.
  12. The worker startup deadline applies to SAM 3 and to every managed editor worker (SDXL, FLUX.2 Klein, Qwen-Image-2.1), each with its own validated configuration value.
  13. PX-01 `deterministic_composite` ([PIXEL_EXACT_TASK](PIXEL_EXACT_TASK.md)) joins R2 as WP11, after WP4 and before WP8, so the three-editor comparison measures edit quality rather than VAE round-trip loss outside the mask.
  14. Delegation follows the host policy in CLAUDE.md section 13: on Claude Code, Sonnet 5 for easy/medium, Opus 5.5 for hard, Fable 5.1 only after a recorded Opus blocker. Effort and preloaded skills are fixed per checked-in `.claude/agents/*.md` definition. CLAUDE.md and AGENTS.md stay byte-identical.
  15. Each work package that passes its gates is committed and pushed directly to `origin/main` of `duongve13112002/Enhance_Diffusion_model_pipeline`, then CI is observed.
  16. The user started implementation of every R2 work package on 2026-09-25 and will not monitor progress. The PM asks only when a decision is genuinely the user's; otherwise it records decisions and proceeds.
  17. The PM session that started R2 did not load `.claude/agents/`; the user chose to continue in it. Delegation therefore uses the general-purpose agent with the per-call `model` (`sonnet`, `opus`, `fable`) from the delegation plan. Per-task effort cannot be set in this session (agents inherit the session effort) and skills are loaded by instructing the agent to read `.claude/skills/<name>/SKILL.md` first. Each assignment records this constraint; a later session that loads the definitions uses them as written.
  18. WP9 cap: at most 15 logical paid calls to `gemini-3.1-flash-lite` (five cases × three stages), one physical attempt each, no retry, accounted in a separate diagnostic budget role.
  19. WP8: when Qwen's normal call plus one repair still fails, the PM (Claude Opus 5.5) may simulate the stronger planner for that case, as the earlier Luna simulation did. The Qwen failure evidence is preserved, the simulated plan is labelled replay/simulation evidence and reviewed, and it is never a runtime service. Cases with supplied references send the case's fixture references as explicit references; retrieval is `not_run` because no curator-approved corpus or active index exists; a backend without reference support reports `unsupported`.
  20. Every project service must be deployable on its own, on a separate host or cluster: the correction (post-processing) service, the VLM, SAM 3, each editor service (SDXL, FLUX.2 Klein, Qwen-Image-2.1) and the knowledge/embedding services. A service reaches the others only through their versioned network protocols. It uses no shared filesystem, and it needs neither another service's process nor another service's configuration section to start. Every service handles many concurrent requests (bounded admission plus overlap, micro-batching or parallel workers, CLAUDE.md section 8) and reports its effective capacity. Here "diffusion" means the editor services. The upstream generation pipeline stays a separate project that calls the correction service API.
  21. Every non-loopback call uses HTTPS and an opaque project-local service key, and the receiving service checks the key. Configuration chooses where TLS terminates: in the service itself (certificate and private key under `.secrets/`) or at a declared reverse proxy or ingress (trusted proxy addresses listed explicitly). mTLS is out of scope.
  22. Configuration chooses how services share GPUs:
      - `dedicated`: each service owns its configured GPU IDs, and a profile that assigns one GPU to two services fails validation.
      - `host_lease`: services on the same host take a host-local GPU lease before loading a model and release it on unload or process exit. This mode is for shared-GPU hosts such as the 8 GB development machine.

      Services never coordinate over the network for GPU access.
  23. Deliverables:
      - a serve command and a configuration profile for each service;
      - an example cluster profile;
      - a Dockerfile for each service and an example docker-compose file;
      - a multi-process loopback cluster smoke on this machine with measured concurrency.

      A real multi-host run stays `not_run` until the user supplies hosts. Docker is not installed on this machine, and its image layers would sit in Docker's data root outside the project root. Local image builds are therefore `not_run`: the files are checked statically, and the user builds them on the server.
- **What was already done:** see N027/N028. Route selection (`editor.services`, `correction.candidate…ordered_service_ids`, `editor-serve --service-id`) already exists; SDXL is qualified; FLUX.2 Klein 4B (Apache-2.0) is downloaded and runs through WeeLLM behind private-evaluation gates; Qwen-Image-2.1 has 18 verified official metadata files only.
- **Scope and affected files (expected):** `requirements-editor.txt`, `requirements-flux-private-eval.txt`, `docs/dependencies-and-environments.md`, `config.py`, `local_editor.py`, `flux2_editor.py`, `flux2_private_http.py`, `flux2_artifacts.py`, `editor_service.py`, `editor_worker.py`, `managed_service_server.py`, `correction_production.py`, new `qwen21_editor.py`, `qwen21_artifacts.py`, `qwen21_component_mapping.py`, `sam3_process.py`, `sam3_worker.py`, `sam3_service.py`, `sam3_client.py`, `support_assembly.py`, `editor_process.py`, `editor_client.py`, for WP11 `editor_contracts.py`, `technical_verifier.py`, `correction_pipeline.py` and candidate artifact handling, for WP10 `qwen_client.py`, `qwen_service.py`, every profile with `editor`/`segmentation`/`vision`, docs (`docs/editors.md`, `configs/README.md`, README, N027/N028), tests including test-only vLLM/SGLang mock servers, and the delegation tooling in `.claude/agents/` and `.claude/skills/`.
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
- New per-route editor worker startup deadline for every managed editor route (SDXL, FLUX.2 Klein, Qwen-Image-2.1); the exact field path is chosen at implementation and recorded in the audit. Editor client, HTTP and candidate timeouts must cover startup plus inference, validated at startup.
- WP11: the PX-01 inventory (strategy selection per route, binary support-mask threshold and validation, canonical RGBA8/EXIF/alpha handling, lossless final output, raw/final artifact paths and sizes, comparator behavior, strategy-specific evidence binding).
- WP7/WP10 mocks add no runtime setting; they are test doubles. The external runtime identity and pinned version (`vision.runtime`, external editor provider/runtime/model identity) are runtime settings and need validation, profile entries and failure tests.
- Dependency identities: exact WeeLLM commit, exact Diffusers commit, `huggingface_hub>=1.32` pin, new `torchao`, `av`, `peft` pins.
- WP12, per service:
  - a standalone profile that holds only that service's section plus common paths and logging;
  - the inbound service-key file, required on a non-loopback bind;
  - the TLS mode (`service`, `proxy`, or none on loopback), with the certificate and key paths or the trusted proxy addresses;
  - the GPU sharing mode (`dedicated` or `host_lease`), the lease directory and the lease acquisition timeout;
  - explicit concurrency, queue and deadline limits in every profile;
  - the remote identity bindings (endpoint, protocol version, model identity, key file) that the correction service uses for each downstream service.

  Docker and compose files carry no runtime default. Models, caches and secrets are mounted from project-local paths and never baked into an image.

## Work packages

Order: WP0 → WP1 → WP2 → (WP3, WP5) → WP4 → WP6 → WP7 → (WP10, WP11) → WP12 → WP9 → WP8. WP12 comes before WP9 and WP8 because it changes service code paths that qualification evidence binds; running the comparisons first would leave them measured on superseded service boundaries. WP10 comes before WP9 because the diagnostic needs per-request thinking; WP11 comes before WP8 so local edits are compared after a transparent composite; WP8 runs last with the best qualified VLM configuration. The members of each parenthesized pair both touch `config.py` and profiles, so they run concurrently only when the PM assigns disjoint file ownership (or separate worktrees merged by the PM); otherwise they run in sequence. Stop and report after any failed gate instead of loosening it.

### Delegation plan (Claude Code)

Agent definitions live in `.claude/agents/`; each fixes model, effort and preloaded skills. The PM performs small, low-risk work directly. Every hard work package gets an independent review by a different agent before commit.

| Work package | Difficulty | Agent definition (model, effort) | Preloaded skills | Effort reason |
|---|---|---|---|---|
| WP0 baseline | Easy | PM directly | — | Mechanical recording and suite run |
| WP1 dependency migration | Hard | `opus-implementer-xhigh` (Opus 5.5, xhigh) | config-audit, gpu-live-run, handoff-report | Unreleased Diffusers pin can silently break SDXL/FLUX/CI install |
| WP2 SDXL/SAM re-qualification | Medium | `sonnet-implementer-medium` (Sonnet 5, medium) | config-audit, gpu-live-run, handoff-report | Existing documented live procedure |
| WP3 FLUX default route | Hard | `opus-implementer-high` (Opus 5.5, high) | config-audit, gpu-live-run, handoff-report | Gate removal must keep evidence binding intact |
| WP5 SAM/editor startup deadlines | Hard | `opus-implementer-high` (Opus 5.5, high) | config-audit, gpu-live-run, handoff-report | Worker IPC and Windows Job/Linux process-group lifecycle |
| WP4 Qwen-Image-2.1 backend | Hard | `opus-implementer-xhigh` (Opus 5.5, xhigh) | config-audit, gpu-live-run, handoff-report | New model family, key/shape closure, 8 GB budget |
| WP6 capability table and switching recipe | Easy | `sonnet-implementer-low` (Sonnet 5, low) | config-audit, handoff-report | Documentation plus one profile-loading test |
| WP7 external Images Edit correction executor, profiles and mocks | Hard (re-rated 2026-09-25 after the user expanded the scope, N034) | `opus-implementer-high` (Opus 5.5, high) | config-audit, handoff-report | New correction executor and data-boundary classification decide where private images go |
| WP10 runtime parameter research | Medium | `sonnet-researcher-medium` (Sonnet 5, medium) | handoff-report | Documentation and pinned-source reading |
| WP10 runtime adapter implementation | Hard | `opus-implementer-high` (Opus 5.5, high) | config-audit, gpu-live-run, handoff-report | Cross-runtime contract with fail-closed validation |
| WP11 deterministic composite | Hard | `opus-implementer-high` (Opus 5.5, high) | config-audit, gpu-live-run, handoff-report | Exact-pixel provenance is safety-critical |
| WP12 independent services: config, auth, TLS, GPU lease, concurrency | Hard | `opus-implementer-high` (Opus 5.5, high) | config-audit, gpu-live-run, handoff-report | Inbound authentication, TLS and cross-process GPU leasing are security- and lifecycle-critical |
| WP12 Dockerfiles, compose and cluster smoke harness | Medium | `sonnet-implementer-medium` (Sonnet 5, medium) | config-audit, gpu-live-run, handoff-report | Follows the WP12 contracts; static validation only |
| WP9 Gemini diagnostic | Medium | PM runs paid calls; `sonnet-implementer-medium` prepares the harness | config-audit, gpu-live-run, handoff-report | Paid-call cap must stay under PM control |
| WP8 three-editor comparison | Medium | PM views every image; `sonnet-implementer-medium` builds the gallery | config-audit, gpu-live-run, handoff-report | Visual judgement stays with the PM |
| Independent QA, hard packages | — | `opus-qa-high` (Opus 5.5, high) | config-audit, handoff-report, code-review, security-review | Reviewer must differ from implementer |
| Independent QA, easy/medium packages | — | `sonnet-qa-medium` (Sonnet 5, medium) | config-audit, handoff-report, code-review | Reviewer must differ from implementer |
| Escalation | — | `fable-escalation-high` (Fable 5.1, high) | config-audit, gpu-live-run, handoff-report | Only after an Opus attempt with a recorded blocker |

The PM may raise or lower an effort at dispatch when evidence justifies it, by adding a new definition and recording the reason in this file.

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

### WP5 SAM and editor worker startup deadlines (option A)

1. Add a `ready` frame to the SAM worker protocol, emitted after model load and device placement.
2. `sam3_process.py`: bound spawn-to-ready by `worker_startup_timeout_seconds` and ready-to-result by the existing request deadline; report `startup_timed_out` separately from `deadline_exceeded`.
3. Service and clients: the HTTP deadline, `Sam3ExternalClient` timeout and support-assembly `sam_timeout_seconds` must cover startup plus inference; validate that the configured values are consistent.
4. Config: `segmentation.worker_startup_timeout_seconds` in every profile (development value chosen to cover the observed 100 s cold import, for example 180 s), with validation, non-default override and failure tests.
5. Apply the same split to every managed editor worker (user decision 12, 2026-09-25): a `ready` frame after import, model load and placement; a per-route startup deadline in configuration for SDXL, FLUX.2 Klein and Qwen-Image-2.1 (their load times differ); `startup_timed_out` distinct from the inference deadline; editor client, HTTP and candidate timeouts that cover startup plus inference. For WeeLLM routes, define "ready" at the point where the adapter has loaded what it needs before the first denoising step and document that choice. Development values come from the WP2-WP4 measurements, not guesses.
6. Acceptance: CPU tests for both timeout paths on SAM and on the editor worker; non-default override and inconsistent-timeout failure tests; live SAM and editor runs record separate startup and inference durations.

### WP6 Switching recipe and capability table

1. `docs/editors.md`: one table per backend with runtime, license, references, mask support, VRAM/RAM, evidence file and status.
2. `configs/README.md`: the exact switching recipe (edit `editor.local.backend` or the route list, restart `editor-serve`, required evidence).
3. A test that loads each example profile and asserts the selected route and backend without code changes.

### WP7 Server route (vLLM-Omni / SGLang)

Scope expanded by user decisions on 2026-09-25 ([N034](../docs/note/N034-external-images-edit-data-boundary.md); `tasks/STATUS.md` items 5-10):

- a real durable-correction executor for `openai_images_edit`;
- a required per-route `data_boundary: self_hosted | third_party`;
- a per-route extension-field allowlist (for example `seed`);
- per-route mask encoding (`openai_alpha | binary | none`).

The detailed brief is [R2 WP7](R2_WP7_EXTERNAL_IMAGES_EDIT_TASK.md). The steps below remain part of it.

1. Keep the existing `openai_images_edit` external route; add example profiles for FLUX.2 Klein and Qwen-Image-2.1 endpoints with exact provider/runtime/model identity.
2. Qualification needs a real endpoint; mark live results `not_run` until the user supplies one.
3. Test-only mock servers (user decision 11): research the documented `/v1/images/edits` behavior of the pinned vLLM-Omni and SGLang Diffusion versions first, record it in a note, then add loopback mock servers under `tests/` that emulate it: multipart source and ordered reference uploads, accepted and rejected fields, per-runtime reference limits, response schema, error statuses (400, 413, 422, 429, 5xx), timeouts, truncated or oversized bodies. Contract tests run the real `openai_images_edit` adapter against each mock and assert the exact request it sends and its handling of every error. Label the evidence `mock_contract`; never let a profile resolve to a mock.
4. Runtime facts from [N030](../docs/note/N030-openai-compatible-runtime-protocols.md) (research and PM addendum, 2026-09-25). FLUX.2 Klein external: vLLM-Omni `v0.30.0rc1` (pre-release, PR #7430), at most four input images, HTTP 400 when exceeded. Qwen-Image-2.1 external: only SGLang `main` at or after unreleased commit `f9c2791460b3` supports it, through ordered condition images with no mask; its reference cap is unconfirmed. vLLM-Omni has no Qwen-Image-2.1 pipeline. The SGLang `mask` field is a no-op, so the SGLang example profile must declare no mask capability. The vLLM-Omni `mask_image`/`reference_image` binding is unconfirmed until a live check, so send the source and references as ordered repeated `image` parts, source first. The mocks must reproduce each runtime's error body (FastAPI `{"detail": ...}` for both image routers) and must not invent a shared contract.

### WP8 Full-flow comparison of SDXL, FLUX.2 Klein and Qwen-Image-2.1 (user requirement, 2026-09-24)

The user asked that, once WP0-WP7 are done, the complete flow is run on many cases and each case is edited by all three local editors to find which one works best.

1. Cases: every defined evaluation case with the project's own images. At planning time these are the 14 cases C01-C14 in `configs/evaluation/sprint4-cases.yaml` (7 source images and 2 references in `outputs/sprint4/fixtures/`) plus the constructed multilingual/format prompts from N026 (Vietnamese, JSON, XML, tags). Confirmed by the user on 2026-09-24.
2. Flow per case: the full durable-service path, meaning knowledge/embedding reference retrieval where the case uses references, Qwen planner, agent plan review under user delegation, observation audit, SAM 3 support, editor, technical and observation verification, and agent candidate review. The upstream prompt-enhancement and generation service is not part of this repository; the user chose to start from the existing fixture images and original prompts, passing a case's enhanced prompt only as the optional non-authoritative input. The report must state that upstream enhancement and generation were not exercised.
3. Fair comparison: plan and review each case once, then run the same approved plan, support masks and seed policy on each editor by switching the configured route (`ordered_service_ids` with one editor at a time) and restarting `editor-serve`. A backend that cannot satisfy a strict requirement, such as references on SDXL, is reported as `unsupported`, not as a failure and not by silently dropping the reference.
4. Preservation: local-mask candidates are reported both raw and after the WP11 `deterministic_composite`, applied identically to all three editors; full-mask (global) edits are reported raw only.
5. Self-validation: the agent views every source, mask and candidate image, writes a short visual judgement per requirement and preservation goal, and compares it with the automatic verifier verdict. These judgements are agent review under user delegation, not human review.
6. Scope: the three local editors only; Gemini stays off (`allow_cloud=false`), confirmed by the user.
7. Output for the user: a private HTML comparison page (published as an artifact; one row per case with source, mask and the SDXL, FLUX.2 Klein and Qwen-Image-2.1 results) built from a per-case, per-model gallery (source, mask, raw candidate, final candidate, verifier verdict, agent judgement, time, peak VRAM/RAM) in an ignored project folder `runs/r2-editor-comparison/<run-id>/`, plus a summary table ranking the three editors by accepted cases, preservation failures, unsupported cases and cost.
8. Only one heavy model is resident at a time on the 8 GB machine; every service is stopped and the GPU returned to baseline after each editor pass.
9. Acceptance: every case has a recorded outcome for every editor (`accepted`, `rejected`, `review`, `unsupported` or a precise failure code); the gallery and summary exist; no outcome is claimed without its image having been viewed.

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
6. Qualification: CPU contract tests with recorded request payloads per runtime; test-only vLLM and SGLang chat-completions mock servers (user decision 11) that emulate the researched behavior of the pinned versions, including unsupported-field rejection, reasoning separation and structured-output errors, labelled `mock_contract`; live qualification of managed llama.cpp on this machine; vLLM and SGLang live results marked `not_run` until the user supplies endpoints, then qualified per endpoint and version.
7. Example profiles: `configs/vlm-llamacpp.example.yaml`, `configs/vlm-vllm.example.yaml`, `configs/vlm-sglang.example.yaml`.

Configuration impact (WP9-WP10): new `vision.runtime` and version identity; per-request thinking and budget fields; seed, repetition and frequency penalties and stop fields; per-stage override blocks; a per-stage diagnostic provider selection with paid-call cap; `top_k`/`min_p` allowed on external runtimes once qualified. Each needs validation, profile entries and override or failure tests.

### WP11 Transparent `deterministic_composite` preservation (PX-01, user decision 13, 2026-09-25)

Why: SDXL, FLUX.2 Klein and Qwen-Image-2.1 edit in a VAE latent space, so decoding changes pixels outside the mask even when the model did not edit there (tags-mug: about 99% of outside-mask pixels changed, rejected as `outside_support_changes`). The Diffusers v0.40 inpainting guide states that inpaint-specific checkpoints are more likely to change the unmasked area and offers `VaeImageProcessor.apply_overlay()` to keep it, at the cost of less natural transitions. Without a transparent composite, WP8 would mostly measure VAE loss instead of editing ability.

1. Follow [PIXEL_EXACT_TASK](PIXEL_EXACT_TASK.md) and complete its precise Configuration impact before editing. The strategy is explicit per route; there is no implicit fallback.
2. Keep the raw editor candidate immutable. The final image takes candidate pixels only inside the reviewed binary support mask and source pixels elsewhere; bind source, mask, raw and final hashes; verify zero decoded-pixel mismatch outside the mask on canonical EXIF-corrected RGBA8; write lossless PNG.
3. Reject wrong canvas, crop or resize, missing or mismatched hashes, alpha/EXIF ambiguity and a full/global mask with no protected outside area; an empty mask is a verified no-op. Global edits such as C06 relighting stay on semantic preservation with the raw candidate.
4. Never claim that the editor itself preserved the outside pixels; `native_only` stays unsupported unless a backend passes its own exact evidence.
5. Acceptance: CPU adversarial comparator tests; real-raster runs on at least tags-mug and one umbrella case with each local editor available at that point; the PM views raw and final images for seams and naturalness; all services stopped.

### WP12 Independently deployable services with concurrent multi-request handling (user decisions 20-23, 2026-09-25)

Why: on the server the user runs services on different clusters that call each other. Today VLM, SAM 3 and the editors already have `managed_local` and `external` modes, the correction service has its own API with `max_concurrent_jobs`, and SAM 3 and the editors have bounded micro-batching. The PM found these gaps on 2026-09-25:

- `managed_service_server.py` does not check a service key on inbound requests, although the clients send one.
- There is no TLS path, and `proxy_headers_enabled` is fixed to `False`.
- Every service loads the whole configuration.
- No concurrency evidence exists across separate processes or hosts.
- Independent services sharing one GPU have no way to stop two of them loading models at once.

Steps:

1. **Audit first.** Record for every service:
   - its serve entry point;
   - the configuration sections it needs at startup;
   - inbound authentication and TLS;
   - how images cross the wire (bytes only);
   - its service-info, readiness and capacity reporting;
   - its concurrency model and existing evidence.

   Save the gaps as a note under `docs/note/` before editing code.
2. **Standalone profiles.** Each service starts from a profile with only its own section plus common paths and logging. The correction service knows each downstream service only by endpoint, protocol version, model identity and key file, and it verifies that identity before use. Keep `managed_local` as the single-host development mode.
3. **Inbound authentication.** A non-loopback bind requires a key file, a constant-time comparison and a 401 response without detail. Never log the key. Loopback without a key stays allowed. Test a missing key, a wrong key and a correct key.
4. **TLS.** Add `service` mode (certificate and key paths under `.secrets/`, validated) and `proxy` mode (explicit trusted proxy addresses; proxy headers are honored only from them). Remote client URLs must be HTTPS. Loopback stays plain HTTP.
5. **GPU sharing.**
   - `dedicated`: validation rejects a profile that assigns the same GPU ID to two services on one host.
   - `host_lease`: an OS-level lock in a project-local lease directory, a bounded and configurable acquisition timeout, release on unload, crash or process exit, and the lease state in service-info. Under compose, the lease directory is a shared volume.
6. **Concurrency.** Each service shows non-sequential execution under many requests:
   - SAM 3 and editor micro-batching;
   - llama.cpp parallel slots or a documented capacity limit;
   - correction jobs that overlap across stages.

   Each also shows bounded admission with backpressure (a documented status for a full queue) and deadlines. CPU tests use explicit test doubles. Live overlap is measured separately.
7. **Docker.**
   - One Dockerfile per service with pinned base images and pinned dependency profiles.
   - An example `docker-compose` file.
   - Models are mounted read-only from project-local `models/`. Caches, temp and outputs go to mounted project-local directories. Secrets are mounted from `.secrets/` and never copied into an image.
   - A test parses the compose file and checks these rules.
   - Image build is `not_run` locally (decision 23).
8. **Cluster smoke.**
   - Run each service as its own process from its own profile on separate loopback ports.
   - Exercise the remote security path: HTTPS with a certificate the test generates under `.tmp/`, and dummy test-owned keys.
   - Use `host_lease` on the 8 GB GPU.
   - Send concurrent correction jobs, then record per-service overlap, queueing, latency, peak VRAM and the final GPU baseline.
   - Stop every process.
   - A real multi-host run is `not_run`.
9. **OpenAI Images Edit endpoint for every local editor** (user decision, 2026-09-25, N034).
   - `editor-serve` exposes `/v1/images/edits` for SDXL, FLUX.2 Klein and Qwen-Image-2.1.
   - It follows the OpenAI alpha mask convention, strictly validated, and accepts versioned extension fields only from the route's allowlist.
   - Correction then reaches every local editor only through that endpoint and the WP7 executor. `/v1/edit` remains only for internal qualification and smoke tools.
   - The P2-B deadline clamp, P2-A batch window, P3-8 literal and P3-A token fix land in the same change.
   - The editor GPU re-qualification also qualifies the FLUX ordered-reference route with three references at 1536x1024 (user decision, 2026-09-25).
10. **Documentation.** Write a deployment guide (topology, profiles, keys, TLS modes, GPU sharing, compose, scaling). Update `docs/architecture.md`, `docs/gpu-execution.md`, `configs/README.md` and README.

Acceptance:

- Every service starts from its standalone profile.
- Authentication and TLS failure tests pass.
- `dedicated` overlap is rejected, and the `host_lease` contention and crash-release tests pass.
- The cluster smoke evidence shows real overlap and a clean shutdown.
- Compose validation passes.
- The full Windows suite with `--cov-fail-under=85` and the static gates pass, and Linux and Windows CI are green.
- Independent QA includes a security review.

## Completion report

- **Work completed:** WP0 (PM, 2026-09-25).
- **Result and evidence:**
  - WP0 baseline on unchanged commit `389c2e9` (plus the test-hygiene fix below, which did not affect this run): Flake8, Ruff check/format, strict mypy (120 files), compileall and `pip check` pass; `pytest --cov-fail-under=85` 2,673 passed, 17 skipped, 85.26% branch-aware coverage in 162.7 s (Windows, Python 3.12.10). Log: ignored `runs/r2-baseline/gates.log`.
  - Baseline environment: ignored `runs/r2-baseline/pip-freeze.txt` (90 lines, SHA-256 `2028de7ab913b3efdf412e15bb3856733fff632378e826c2a7e7ef63f8ee3377`): torch 2.14.0+cu130, diffusers 0.40.0, transformers 5.17.0, accelerate 1.15.0, gguf 0.19.0, huggingface-hub 1.31.0, safetensors 0.8.0, numpy 2.5.3, google-genai 2.23.0, openai 3.13.0, WeeLLM `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a`.
  - Evidence bound before R2 (SHA-256): SDXL Sprint 4 `runs/sprint4-sdxl-live/qualification-v4/sdxl-editor-qualification.json` `4126e574…9685` (still referenced by `configs/dev.yaml`, `linux-h200.yaml` and two R1 examples although the SDXL adapter changed in N026, so these bindings were already stale); SDXL N026 re-qualification `runs/claude-e2e/sdxl-requal/qualification/sdxl-editor-qualification.json` `45ee143e…0f30` and `…/service-concurrency/sdxl-editor-service-concurrency.json` `02e635e8…97`; private FLUX `runs/r1-flux-refresh-base-v1/flux2-private-qualification.json` `a32550e6…4be1d`, `runs/r1-flux-refresh-service-v2/flux2-private-service-concurrency.json` `639440ee…21d8`, `runs/r1-flux-refresh-http-v4/flux2-private-http-qualification.json` `dd0792a7…b8c7`. All become stale for the changed paths after WP1.
  - Rollback recipe: `git revert` the R2 commits, then with project-local `TEMP`/`TMP`/`PIP_CACHE_DIR` run `.venv\Scripts\python.exe -m pip install --no-deps -r runs/r2-baseline/pip-freeze.txt` (add `--index-url https://download.pytorch.org/whl/cu130` only if torch changed), uninstall packages absent from the freeze (compare `pip freeze`), and run `pip check`.
  - Test hygiene found during WP0: `tests/unit/test_r1_cli_manifests.py` created a uniquely named directory under the real `runs/` for every test and never removed it; 1,396 such directories (about 405 MB) had accumulated. The test now removes each directory it creates (14 passed, zero left behind), and the leftovers were deleted.
- **Important changes and reasons:** none yet.
- **Problems, risks and remaining work:** Diffusers main is unreleased and may break SDXL or FLUX; Qwen-Image-2.1 on 8 GB through WeeLLM may take many minutes per image; the Qwen Research License is acceptable only for this research project and must be revisited before any commercial use.

### Configuration audit

To be filled per changed value when implementation lands (see the Configuration impact list above).

## Handoff

- **Current status:** plan approved by the user on 2026-09-24, extended the same day with WP8-WP10 and amended on 2026-09-25 with decisions 11-15 (test-only runtime mocks, editor startup deadlines, WP11 composite before WP8, Claude delegation policy, push to `main`); implementation not started; waiting for the user's explicit start command.
- **What was already done:** research in N027 (editor backends), N028 (SAM cold start) and N029 (VLM multilingual weakness and settings coverage); decisions 1-10 recorded above; CI green on Linux and Windows for commit `9c95c71`. The Windows Node curator keyboard-navigation test is a known 5,000 ms flake that passed on rerun.
- **What the next agent must do:** read this file, `tasks/PROJECT_CONTEXT.md` and N026-N029. Then start at WP0 and follow the order WP0 → WP1 → WP2 → (WP3, WP5) → WP4 → WP6 → WP7 → (WP10, WP11) → WP12 → WP9 → WP8, dispatching each package with the agent definition in the delegation plan. After every work package, obtain the independent review, update this file's completion report and configuration audit, `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `implementation-notes.md`, then commit, push to `origin/main` and observe CI. Stop every service and GPU allocation you start. Confirm the paid Gemini call cap with the user before WP9. Research exact runtime parameter names and the pinned vLLM-Omni/SGLang versions before writing the WP7/WP10 mocks or adapter code.
- **What must not be repeated:** unpinned installs, stale evidence reuse, silent model/VAE substitution, SAM root-cause claims that N028 already excluded (disk speed, bytecode compilation); blaming the prompt parser for the vi/JSON failures (N029: they are semantic audit errors); wiring Gemini as a hidden audit/verifier fallback; guessing vLLM/SGLang parameter names.
