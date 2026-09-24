# R2 WP3 FLUX.2 Klein as a normal, default editor route

## Task brief

- **Task name:** R2-WP3-FLUX-DEFAULT-ROUTE.
- **Responsible role:** AI Engineer (delegated implementer), PM live E2E and review, independent QA afterwards.
- **Task difficulty and assigned model:** Hard. Host Claude Code, Claude Opus 5.5 through the general-purpose agent with `model: opus` (planned definition `opus-implementer-high`; not loaded in this PM session, R2 decision 17).
- **Reasoning effort and reason:** planned `high`: removing the license gate must not remove evidence, capability, key-coverage or process-ownership checks. Constraint: per-agent effort cannot be set in this session.
- **Preloaded skills:** `config-audit`, `gpu-live-run`, `handoff-report` (read `.claude/skills/<name>/SKILL.md` first).
- **Objective:** turn the private-evaluation FLUX.2 Klein route into a normal managed `project_editor_v1` route that production composition can select when its evidence is current, and make it the first route in development profiles (R2 WP3, user decisions 2 and 6).
- **Current status:** `IMPLEMENTING` once dispatched.
- **What was already done:** FLUX.2 Klein 4B (Apache-2.0; Q4_K_M transformer, Qwen3-4B Q5_K_M text encoder) is downloaded and ran through WeeLLM behind private-evaluation gates. `EditorServiceSelectionSettings.validate_route` in `config.py` requires `private_evaluation_enabled`, `private_license_ambiguity_acknowledged`, `evaluation_only: true`, `production_eligible: false`, loopback only and `http_qualification` for `backend: flux2_klein_native_mask`; `private_flux_evaluation.py` (line ~88) checks the same flags. WP1 moved WeeLLM/Diffusers to new pins (see `tasks/R2_WP1_DEPENDENCY_MIGRATION_TASK.md`), so every earlier FLUX report is stale. N018 records reference limits (vLLM-Omni documents four references; local WeeLLM unqualified).
- **Scope and affected files:** `config.py` (FLUX route validation), `private_flux_evaluation.py`, `flux2_editor.py`, `flux2_private_http.py`, `flux2_artifacts.py`, `flux2_smoke.py`, `flux2_service_concurrency_smoke.py`, `flux2_reference_smoke.py`, `editor_service.py`, `managed_service_server.py`, `correction_production.py`, `cli.py` if `editor-serve` needs it, every profile with a FLUX route (`configs/dev.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-*.example.yaml`, ignored `configs/evaluation/*.local.yaml`), `docs/editors.md`, `configs/README.md`, N027, tests.
- **Expected output:** FLUX route valid with `evaluation_only`/`production_eligible` as profile decisions; license-ambiguity flag removed from code and profiles with the user decision cited; adapter working on the new WeeLLM API with native `mask_image`/`strength` calls (bypassing WeeLLM kwargs filtering as before); ordered references qualified through the same service up to the count actually exercised; fresh FLUX capability, service-concurrency and HTTP qualification evidence; `configs/dev.yaml` and local evaluation profiles list the FLUX route first in `ordered_service_ids`, SDXL second.
- **Acceptance criteria:** `editor-serve --service-id <flux route id> --config configs/dev.yaml` starts without private flags and stops cleanly; the three FLUX qualifications pass on this machine with GPU back at baseline; production composition selects FLUX when evidence is current and rejects stale evidence (tests); full Windows suite with `--cov-fail-under=85` plus static gates pass. The PM then runs the durable C06 and tags-mug E2E with FLUX (not part of your task).
- **WP1 finding that changes this brief:** WeeLLM `df785ea5` maps the FLUX timestep tensors directly to `time_guidance_embed`. The old `time_in` alias bridge in `flux2_editor.py` now finds nothing to map and fails closed with `unsupported_runtime` (see [N031](../docs/note/N031-r2-editor-runtime-pins.md) and the WP1 task report). Re-derive the key mapping from the pinned WeeLLM source. Remove or replace the bridge only with a proof that every transformer tensor still maps to exactly one expected name and shape. Record the change in the audit.
- **Constraints and security cautions:** full transformer key coverage (verify it against the new WeeLLM mapping; do not keep the obsolete `time_in` bridge blindly), component closure and hash-bound evidence checks; keep the atomic Windows Job launch helper; no model download (FLUX is already local; stop and report if anything is missing); no cloud call; one heavy model at a time.
- **What must not be repeated:** reusing pre-WP1 FLUX reports; advertising a reference count that was not exercised; widening the route to remote endpoints without the external protocol.

### Configuration impact

- Remove `private_license_ambiguity_acknowledged` (code and every profile); record the user decision (WeeLLM accepted as MIT, 2026-09-24) in the audit.
- `production_eligible`, `evaluation_only`, `private_evaluation_enabled`, `private_reference_evaluation_enabled`, `http_qualification`, `private_http_evidence_path/sha256`: decide which remain meaningful for a normal FLUX route, keep them explicit in every FLUX profile (no hidden defaults for material behavior), and test a non-default value or failure for each retained field.
- Reference limits for FLUX (hard/soft or equivalent existing fields): bounded by exercised evidence.
- `correction.candidate…ordered_service_ids` in development and local evaluation profiles: FLUX first, SDXL second.
- Evidence bindings: FLUX `capability_evidence_*`, `concurrency_evidence_*`, HTTP evidence in each FLUX profile.
- WeeLLM runtime settings (`weellm_revision`, `weellm_vram_budget_gb`, `weellm_vram_reserve_gb`, `weellm_ram_budget_gb`, `weellm_prefetch`, `weellm_cache_to_ram`) stay explicit in every FLUX profile.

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
- **What the next agent must do:** PM durable E2E (C06, tags-mug) with FLUX; then WP5.
- **What must not be repeated:** pending.
