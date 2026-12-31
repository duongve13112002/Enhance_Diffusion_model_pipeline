> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QCS Attempt 1 — Phase 1 research and design

## Task brief

- **Task name:** R3-QCS, user decision 164 (2026-10-07).
- **Responsible role:** Implementer; PM owns integration and subsequent live authorization.
- **Task difficulty and assigned model:** Tier 2, GPT-6.1 Sol; evidence binding makes the eventual runtime change high-risk. No delegated agents launched here.
- **Reasoning effort and reason:** Source/API and evidence-boundary analysis; no claim of an independently configured effort override.
- **Preloaded skills:** Read `.claude/skills/{config-audit,handoff-report,gpu-live-run}/SKILL.md`; the GPU skill informs the proposed procedure only.
- **Objective:** Design a validated condition-size policy that preserves today's default and permits one source image to be compared under A and B before any default change.
- **Current status:** PLANNING — Phase 1 complete; runtime implementation is not authorized in this phase.
- **What was already done:** R3-P recorded displacement of raw Qwen outputs; `tasks/STATUS.md` under “Qwen displacement” identifies condition/output size mismatch as the adapter-side hypothesis. This task does not establish that changing it fixes displacement.
- **Scope and affected files:** This task file plus concise R3-QCS continuity entries in `IMPLEMENTATION_PLAN.md`, `PROJECT_CONTEXT.md` and `STATUS.md`. Proposed runtime delta: `config.py`, `qwen21_editor.py`, `qwen_prompt_contract.py`, `qwen_prompt_tokens.py`, `editor_service.py`, `editor_contracts.py`, `images_edit_endpoint.py`, `openai_images_editor.py`, `qwen21_qualification.py`, route composition/qualification consumers where needed; focused tests; one comparison script and its documentation.
- **Expected output:** Research table, configuration impact/audit plan, route matrix, sizing/evidence design, future operator procedure, affected hash scopes and handoff.
- **Acceptance criteria:** Every research question answered with its evidence class and version; no unsupported runtime control silently sent; B's size mismatch explicitly handled; no runtime/GPU/credential/dependency/Git mutation.
- **Constraints and security cautions:** Branch `r3-qwen-condition-size-20261007`, base `450e2b3fd9459c5a535bafd8389a74a1b793cf8f`. Canonical `.venv` read-only; no `.secrets/` access. No installs, model downloads, provider calls, GPU work, commits or pushes.
- **What must not be repeated:** Do not author the attack catalogue. PM will obtain a fresh Gemini pre-mortem after this design. Do not transplant WeeLLM capability or token-budget evidence to external runtimes.

### Research required before code

1. Where do project code, pinned WeeLLM and installed Diffusers select condition versus output dimensions?
2. Which sizing parameters actually exist and take effect on each runtime?
3. Can each route implement A/B faithfully, and what prevents advertising support today?
4. Which source/configuration/evidence hashes and geometry checks must change?

### Configuration impact

**Phase 1: none in runtime** — research/design only. The following is the Phase 2 proposal, not implemented configuration.

- Add `condition_size_policy: Literal["runtime_default", "match_output", "match_condition"]` to `QwenImageRouteSettings` at `editor.local.qwen_image` and `editor.additional_local_routes[*].qwen_image`. Carry it in `Qwen21BackendConfig` and `QwenPromptContract`; route copies live at `editor.openai_images[_routes[*]].qwen_prompt_contract` and listener copies at `*.qwen_prompt_contract`. Require all copies to agree. Preserve omission as the documented compatibility default `runtime_default`; write it explicitly in every applicable profile.
- Existing `condition_resolution` stays validated at 256–2048, multiple of 32. It determines conditions under `runtime_default` and B; A replaces it with an explicitly recorded request-derived effective resolution. Reject inconsistent prompt/backend policy or resolution bindings.
- Declare default policy in `configs/dev.yaml`, `configs/qwen-image-2-1.example.yaml` (including safetensors examples), and every other actual Qwen profile found by a targeted scan. `configs/linux-h200.yaml` currently has `qwen_image: null`: do not invent a Qwen deployment. The SGLang example remains deliberately unqualified (`qwen_prompt_contract: null`); document refusal instead of fabricating a contract. Ignored live profiles must be inventoried by the PM at integration.
- Model family/variant/task/format, artifact closure, provider/endpoint, device topology/dtype, RAM/VRAM budgets, workers/batching, steps/CFG/KV-cache/seed, retries, deadlines, cache/temp paths and transient lifecycle keep their existing configuration. Increased A condition geometry must pass existing admission/resource limits; do not raise budgets automatically. B changes diagnostic output geometry only; production source-size correction refuses a mismatch.
- The comparison script accepts explicit profile/route/source/prompt/seed/output arguments and a validated resource-sampling interval (proposed `--sample-interval-seconds`, finite positive, explicitly required). Source and output artifacts stay under `runs/`; temporary child files remain under the worktree `.tmp/`. Two arms/one source/one output per arm are the task's fixed evaluation scope, not service capacity defaults.

## Completion report

- **Work completed:** Source and documentation research; CPU-only environment/geometry/manifest probe; proposed design and planned checks in this file.
- **Result and evidence:** Canonical Python and pip originate in the canonical `.venv`; `image_correction` import origin asserted under this worktree's `src`. Installed WeeLLM is `0.1.0`, Diffusers `0.41.0.dev0`, pip `25.0.1`. The extracted installed geometry function returned `1024 -> (1248,832)`, `1248 -> (1536,1024)`, `1254 -> (1536,1024)` for aspect ratio 1536:1024. This is a CPU geometry experiment, not inference.
- **Important changes and reasons:** Propose exact source-condition matching through the real scalar control; retain aspect ratios of ordered references. Propose production refusal for B rather than introduce a resizing/preservation contract in this task.
- **Problems, risks and remaining work:** External pin-specific condition mappings are not established; refuse those routes. Current docs are primary documentation, not deployed endpoint evidence. Phase 2 waits for the PM's Gemini pre-mortem and explicit implementation instruction. The three R3-QCS continuity entries now reflect Phase 1; product documentation remains acceptance work under decision 113.

### Research evidence

Installed paths below are relative to `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Lib/site-packages/`. Project paths refer to base `450e2b3`. External docs were accessed 2026-10-07; they are rolling documentation unless otherwise stated.

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Project sizing today | `src/image_correction/qwen21_editor.py:443–510,972–1075`; `editor_service.py:954–1005`; `config.py:1561,2089` | Raw | Backend passes original source/reference PIL images, `width/height=source`, and `output_resolution=condition_resolution`; output must equal source size. Backend builder carries the configured scalar. Returned RGBA is flattened over white by existing adapter behavior. | source-verified |
| Exact installed runtime | `weellm-0.1.0.dist-info/direct_url.json`, `diffusers-0.41.0.dev0.dist-info/direct_url.json`; project `config.py:228`, `requirements-editor.txt:9` | Raw + metadata probe | WeeLLM `de0fa799329d24448fbdad65fcea57eaa6d653ba`; Diffusers `e0118ade2f60234c41bacf40330a7e2f61108849`. Separate R3 `f9330d1` bump is not this environment or base. | source-verified / experiment |
| Does WeeLLM resize this call? | `weellm/pipelines/image/weeimagetoimagepipeline.py:50–74`, `weellm/pipelines/weebasepipeline.py:167–209`, same pin; project loader above | Raw | Wrapper filters unsupported kwargs and can align inputs/disable `_auto_resize`. Project returns `wrapper._pipeline` and calls it directly: wrapper resizing/filtering does not run during this inference. Never rely on wrapper acceptance of an unknown parameter. | source-verified |
| Actual Qwen 2.1 controls and preprocessing | `diffusers/pipelines/qwenimage21/pipeline_qwenimage21.py:149–157,505–532,597–665,842–849`, `image_processor.py:462` at installed pin | Raw | `QwenImage21Pipeline.__call__` explicitly accepts integer `output_resolution`, `width`, `height`, ordered `image`, steps, generator and `use_kv_cache`; no condition-size tuple or resize-disable parameter. Each condition's aspect ratio is retained at area `output_resolution²`, with each side rounded to 32. Explicit output dimensions are floored to 32 independently. Resized PIL input feeds Qwen vision encoding; the same dimensions feed VAE preprocessing. `return_dict=True`, `output_type="pil"` returns `QwenImagePipelineOutput.images`. | source-verified |
| Distinguish installed edit classes | `diffusers/pipelines/qwenimage/pipeline_qwenimage_edit.py:506,623–665`; `pipeline_qwenimage_edit_plus.py:66–67,646,699–705`, same pin | Raw | Older `QwenImageEditPipeline` fixes condition area to 1024²; Edit Plus uses 384² vision and 1024² VAE areas. Neither is the selected 2.1 pipeline; their controls cannot be substituted. | source-verified |
| A representability | Extracted installed `calculate_dimensions`, compiled alone by the CPU probe | Raw function + execution | For 1536×1024, scalar 1248 yields exactly 1536×1024; scalar 1024 yields 1248×832. Upload pre-resizing alone cannot change the pipeline's area choice. Condition spatial area increases by 1.515× here; VRAM/quality improvement is unmeasured. | experiment / source-verified |
| Actual geometry observation API | Installed 2.1 `encode_prompt(image=...,device=...,num_images_per_prompt=...)` at 333; `prepare_latents(images,batch_size,num_channels_latents,height,width,dtype,device,generator,latents=None)` at 446 | Raw | Can observe ordered resized PIL dimensions before text encoding and ordered VAE tensor spatial dimensions before encoding, without extra model work. Preserve forwarded arguments/return values, dtype/device and single-use child lifecycle; remove observers in `finally`. Device remains pipeline execution device; latent dtype is prompt-embedding dtype. | source-verified |
| SGLang sizing and HTTP parameters | [Qwen 2.1 cookbook](https://docs.sglang.io/cookbook/diffusion/Qwen-Image/Qwen-Image-2.1), [Images API](https://docs.sglang.io/docs/sglang-diffusion/api/openai_api); reused [N030](../docs/note/N030-openai-compatible-runtime-protocols.md), [N047](../docs/note/N047-qwen21-preauthorization-prompt-budget.md); profile pin `main:f9c2791460b3` | Docs raw text; existing pin-specific research summary | HTTP edits document multipart images and `size=WxH`; cookbook requires positive 32-aligned dimensions and describes conditions at requested output area. No independent 2.1 condition-area control is established. Historical N030 lists seed/steps/CFG fields. Project refuses this identity's prompt mapping. The pinned model-stage object was absent from the local research clone and remote raw retrieval failed; rolling docs cannot close that pin-specific gap. | documented; historical source summary, not fresh pin verification |
| vLLM-Omni sizing and HTTP parameters | [2.1 recipe](https://recipes.vllm.ai/Qwen/Qwen-Image-2.1), [Images Edit API](https://docs.vllm.ai/projects/vllm-omni/en/latest/serving/image_edit_api/); raw local research `vllm_omni/entrypoints/openai/api_server.py` at `59db6a4285e9086391efc85a6eff6030a6294878` | Docs raw text; pinned server raw | Recipe describes untagged PR #7759 Qwen support, conditions near 1024², and explicit `size`, seed, steps and CFG. Tagged server declares `size`, seed, steps and CFG but no `output_resolution` edit form control; its tree contains no Qwen 2.1 implementation. No deployable Qwen version or independent condition-area control is qualified here. | documented / source-verified |
| Project route/evidence boundaries | `qwen_prompt_contract.py:14–20,60`; `qwen_prompt_tokens.py:78–142`; `qwen21_qualification.py:202–399,2372–2420,2965`; `images_edit_endpoint.py:452–476`; `openai_images_editor.py:1159–1168`; `tests/unit/test_evidence_hash_scopes.py:130–171` | Raw + AST manifest probe | Only exact managed model/runtime mapping is accepted. Shared prompt counting and report validators currently assume fixed condition resolution. Managed Images Edit responses require source-size PNGs. Full import-closure manifests propagate changes across editor families. | source-verified / experiment |

### Proposed design

**Fail-closed invariant:** one immutable sizing plan binds policy, configured/effective resolution, ordered input geometry, expected condition geometry and requested output. The same plan drives pre-review, selected authorization, admission, child inference and report validation. A backend must implement it exactly or refuse before compute/transport. Predicted dimensions alone are never labelled observed.

| Value | Condition preparation | Requested output | Mismatch behavior |
|---|---|---|---|
| `runtime_default` (default) | Existing `condition_resolution²` area per ordered image | Existing source dimensions | Existing geometry refusal; today's pixel path unchanged |
| `match_output` (A) | Choose the 32-aligned scalar in existing 256–2048 range nearest `sqrt(output_width*output_height)` **among scalars whose pinned calculation equals the source/output dimensions exactly**; lower scalar breaks a tie. Other references retain their aspect ratios at that area. | Source dimensions | No exact scalar, resource/position overflow or observed mismatch: precise refusal; no approximate substitute |
| `match_condition` (B) | Existing configured condition resolution | Source-first condition dimensions from the pinned calculation, never dimensions derived from the last reference | Production source-size correction: `condition_output_size_mismatch` before model load when output differs from source. Diagnostic script retains the smaller raw output; no resize, composite or preservation acceptance |

At 1536×1024 with configured resolution 1024: default is condition 1248×832/output 1536×1024; A is 1536×1024/1536×1024; B is 1248×832/1248×832. The scalar search is request-derived, not a new deployment default. Validate every expected condition/output side and pixel count against applicable configured bounds, including references. Compute actual prompt/RoPE budgets from effective condition sizes, preserve reserved-token refusal and reference ordering. Include policy/effective geometry in batch compatibility; keep the existing requirement that a batch shares one source/reference set.

| Route | `runtime_default` | A | B | Capability/refusal |
|---|---|---|---|---|
| Managed WeeLLM, exact installed pair | Existing behavior | Source/API-supported proposal; live qualification pending | Source/API-supported diagnostic; production refusal on mismatch | Advertise only the configured policy after fresh same-policy evidence; `/v1/images/edits` remains source-size. No new private request protocol. |
| External SGLang, example `main:f9c2791460b3` | Preserve declared runtime behavior; currently unqualified | Rolling docs suggest native output-area matching, but pin-specific algorithm/observations unverified | `size` exists; independent fixed condition sizing not established | Refuse with `condition_size_policy_unqualified` (and existing unsupported prompt mapping); no provider call. Do not advertise either option. |
| External vLLM-Omni | Currently no qualified Qwen route | No established condition-area edit control | Recipe suggests fixed-area conditions plus explicit `size`, but exact deployed Qwen identity unpinned | Refuse with `condition_size_policy_unqualified`, explaining missing exact Qwen runtime/model mapping and control evidence. No fake Qwen profile from the FLUX tag. |

For managed evidence, add a typed geometry record to raw provenance and qualification cases: `condition_size_policy`, `configured_condition_resolution`, `effective_condition_resolution`, `source_size`, ordered `condition_input_sizes`, ordered **observed** `condition_vlm_sizes`/`condition_vae_sizes`, `requested_output_size`, `actual_output_size`, `size_mismatch_action` (`none`/`refused`), and observation revision. Bind source/reference/raw-candidate hashes, exact provider/model/runtime, profile and sizing-plan digest. The CPU preflight record has `expected_condition_sizes`; it must not impersonate the observation record. Keep existing RGBA-to-white conversion explicit in comparison metadata.

Observe at the audited `encode_prompt`/`prepare_latents` boundaries, compare with the plan, and restore methods in `finally`; no global monkeypatch or shared mutable observer. Carry the record through child serialization and an optional typed OpenAI response extension, parsed and checked by the managed client; no mandatory private endpoint. External responses without trustworthy condition observations cannot qualify the new policy. Version the prompt algorithm and Qwen evidence rather than accept old contracts with changed semantics; coordinate the exact new revision with R3-A1's already proposed v7.

### A/B one-image script (proposal; not implemented or run)

Add `scripts/qwen21_condition_size_compare.py`, using the real managed backend/transient child and an explicit diagnostic result that permits B's smaller output; do not weaken `EditorResult` or the source-size Images Edit contract. Proposed invocation:

```text
<canonical-python> scripts/qwen21_condition_size_compare.py --project-root . --config <profile> --route-id <managed-qwen-route> --source runs/<input>.png --prompt-file runs/<instruction>.txt --seed <seed> --output-directory runs/<new-r3-qcs-id> --sample-interval-seconds <interval>
```

Read implemented `--help` before running. Apply the repository GPU procedure: doctor/offline bootstrap without download, baseline board VRAM/processes/ports, explicit artifact/runtime verification and source-origin assertions. Freeze one source, instruction and seed; run exactly A once then B once, batch one/no extra references, in separate transient children with teardown between them. Reuse profile steps/dtype/KV/cache/resource/deadline settings; record effective A/B profiles without silently modifying the original. No sweep, cloud call or retry; on an operational failure record it and mark the remaining arm `not_run`.

Write source, native A/B PNGs, profile projections, environment/artifact/source-code identity, observed geometry and prompt budgets, startup/inference durations, sampled peak VRAM/process-tree RSS, before/after memory/ports/child ownership, and a hash manifest under the new `runs/` directory. Preserve failures and partial outputs. No automatic upsample of B or same-size preservation score against it. User review decides whether to pursue an explicit recorded resize later and whether any default should change. A/B diagnostic evidence alone never mints production capability or concurrency qualification.

### Evidence hash scopes affected

**Phase 1 actual:** no runtime/configuration hash scope changes. This task file is outside the runtime manifests.

**Phase 2 planned source changes:** nine existing implementation scopes are affected (verified from current manifests; recompute exact membership after code exists):

| Scope | Manifest owner |
|---|---|
| Qwen base | `qwen21_qualification.BASE_IMPLEMENTATION_FILES` |
| Qwen service | `qwen21_qualification.SERVICE_IMPLEMENTATION_FILES` |
| Qwen HTTP | `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` |
| FLUX private HTTP | `flux2_private_http.IMPLEMENTATION_FILES` |
| Gemini reference smoke | `gemini_reference_smoke.IMPLEMENTATION_FILES` |
| Served Images Edit micro-batch | `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` |
| Served Images Edit capacity-one | `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` (includes micro-batch scope) |
| FLUX service concurrency | `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` |
| SDXL service concurrency | `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` |

Also change/bind Qwen base configuration digest (`asdict(backend)`), service/wire capability and transport configuration digests, Qwen HTTP route/local-settings digest, served profile/runtime-settings digests, and capability identity containing the revised prompt/size contract. New comparison reports bind script/source/profile/environment and artifact identities. Model weight/processor file hashes and SDXL/FLUX two-file base implementation scopes are unchanged by this proposed delta. Existing historical evidence stays immutable; no digest substitution/rebinding to claim a new-policy run. PM inventories both tracked and ignored bindings and schedules required requalification after integration.

### Configuration audit

No runtime operational value changed in Phase 1. The table is the **proposed Phase 2 audit**, with all tests `not_run`; it is not release acceptance.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test (planned) | Retained-literal class |
|---|---|---|---|---|---|
| Policy/default | `*.qwen_image.condition_size_policy`, mirrored `*.qwen_prompt_contract.condition_size_policy` | Strict literal; backend/listener/route equality; supported identity only | Every active Qwen profile, explicit `runtime_default` | Default/omission parity, each value, invalid value/type, cross-binding disagreement, non-Qwen refusal | configurable |
| Configured/effective condition resolution | Existing `condition_resolution`; immutable per-request sizing plan | Existing bounds/alignment; A exact-match scalar selection; no silent fallback | Existing 1024 profiles; comparison A/B projections | Non-default 512 resolution, rectangular/portrait/square A, no exact scalar, actual mismatch, reference ordering | configurable |
| Geometry rounding multiple 32 | Pinned pipeline calculation | Exact installed arithmetic; no new configurable rounding | All Qwen profiles | Rounding-boundary and rectangular parity tests | protocol-bound |
| Output size | Existing source/output geometry settings; B sizing plan | Existing side/pixel/resource limits; diagnostic explicit native size | A/B projections | B 1248×832 retention, malformed output and tampered geometry | configurable |
| Production source-size contract | Existing source-size canvas capability | Mismatch refusal before compute; no resize | All production Qwen profiles | B no-call mismatch refusal; aligned-source success | protocol-bound |
| Comparison inputs/seed/output path | Explicit CLI profile/route/source/prompt/seed/output arguments | Typed seed; resolved project containment; source/output under `runs/`; new destination only | Documented invocation above | Non-default seed/output, outside-root/junction/existing-output refusal, one-image/two-arm cap | configurable; call cap is safety-bound |
| Measurement cadence | `--sample-interval-seconds` | Required finite positive numeric value; bounded by run deadline/teardown | Explicit invocation | Non-default cadence effect; zero/NaN/infinity refusal | configurable |
| Runtime/package identity | Existing runtime/package pins | Exact mapping and artifact hashes | Same exact-route qualification profiles | Mismatched identity/hash refusal | artifact-bound |
| Observation protocol | Revised prompt/evidence/observation identifiers | Ordered observed sizes; observers restored on success/failure/cancellation | Same exact-route qualification profiles | Stale policy evidence, missing observations, tampered geometry, restoration | protocol-bound |

Planned verification: affected config/editor/routes/prompt-preflight/qualification/Images Edit/worker/evidence-scope tests only; add comparison tests with labelled doubles. Assert worktree and copied-source origins with forward-slash `PYTHONPATH` and pytest `-o pythonpath=`. Use canonical Python, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree-local `TMP/TEMP` and pytest basetemp, `-n` at most 2; Ruff/format, flake8 and mypy on changed Python files. After PM triages the Gemini pre-mortem, add its invariant test table and 3–10 changed-line mutants (no old broad replay). Complete exact test names/results and classify each retained literal individually in Phase 2.

### Checks and open questions

- **Run:** `git rev-parse HEAD`, `git branch --show-current`, read-only `rg`/source reads, official docs browsing, and canonical Python `.tmp/r3-qcs-phase1/probe.py` with the environment above. Probe exited 0: asserted source origin, metadata/pip origin, extracted installed geometry and AST manifest intersections. Scratch probe removed after use.
- **Limitations:** SGLang pin raw reads failed (object absent locally; web cache misses; direct fetch could not connect). Reused N030/N047 and current official docs explicitly as documentation/summary evidence. This is a refusal boundary, not verified pinned support. Initial shell quoting/glob errors were corrected; no runtime or environment changes resulted.
- **not_run:** pytest, mutation testing, Ruff/flake8/mypy (no Python candidate), GPU/cloud/live/visual/performance/endpoint qualification, Gemini pre-mortem, commit/push. No services or model processes started.
- **Document checks/Git/cleanup:** `git diff --check` and the new-file `git diff --no-index --check -- NUL tasks/R3_QWEN_CONDITION_SIZE_TASK.md` emitted no whitespace errors (the latter exits 1 for the added file). AGENTS/CLAUDE SHA-256 equality passed. Working tree contains this untracked task plus three R3-QCS continuity additions; no runtime diff. Scratch probe and its empty directory were removed; reclaimed bytes were not measured. Commits are blocked in this sandbox; all changes remain uncommitted.
- **Open for PM review:** (1) Approve B's diagnostic-only smaller output plus production mismatch refusal, or request a separately explicit resize contract. (2) Coordinate prompt/evidence revision with R3-A1 v7 and the separate WeeLLM bump before coding. (3) Select the single source/instruction/seed and resource profile for the future operator run. (4) Supply exact external deployment revisions and observation/control evidence if external enabling is wanted; otherwise retain precise refusals. None requires a question to block this research-only phase.

## Handoff

- **Current status:** PLANNING — Phase 1 research/design complete; no runtime release claim.
- **What was already done:** Verified managed sizing and installed pins; demonstrated the rectangular scalar mapping on CPU; documented route refusals, configuration/evidence/script design and nine prospective source hash scopes. Changes are documentation only; the three continuity entries supersede the earlier pre-mortem blocker.
- **What the next agent must do:** PM obtains fresh Gemini pre-mortem against this design, resolves the design choices/revision coordination, and explicitly authorizes Phase 2. Then implement, populate real audit results, run focused checks/mutants and obtain high-risk review. GPU A/B remains a separately authorized operator action.
- **What must not be repeated:** Do not write the Gemini catalogue, run GPU/provider calls, change defaults, install/bump dependencies, weaken the source-size contract, infer external support, modify historical evidence, inspect `.secrets/`, or commit/push in this sandbox. Reuse verified source findings unless their bytes/pins change.

## PM decisions on the phase 1 open questions (2026-10-07, user away: PM decisions pending user review, P-164a..d)

- P-164a: B stays diagnostic-only (smaller native output kept, no resize); production Qwen routes refuse `match_condition` with `condition_output_size_mismatch` before model load. Conservative: no new resize contract without the user.
- P-164b: `runtime_default` must keep today's request, prompt and evidence bytes; only the new policies carry the new geometry record. The PM assigns the final Qwen evidence revision number at the R3 batch merge together with A1 v7 and the WeeLLM bump (requalification is planned there anyway).
- P-164c: the A/B source, instruction and seed are chosen by the PM from existing managed-Qwen WP8 inputs at GPU time; not needed for phase 2.
- P-164d: external SGLang and vLLM-Omni keep the precise `condition_size_policy_unqualified` refusal.
- Shared files (STATUS, PROJECT_CONTEXT, IMPLEMENTATION_PLAN) are PM-owned after the docs condense (release 0.22); agents record only in this task file.

## User approval and phase 2 authorization (2026-10-07, decision 166)

- The user approved P-164a..d. P-164b is clarified after the pre-mortem (Flaw 3): `runtime_default` keeps today's request and prompt bytes; implementation and base-config digests may change, and evidence is requalified at the R3 batch merge (no backward-compatible digest hacks, no historical rebinding).
- Phase 2 is authorized. Fix list from the pre-mortem (tasks/R3_QWEN_CONDITION_SIZE_PREMORTEM.md): Flaw 1 (prompt contract must carry the request-dynamic effective resolution), Flaw 2 P1 (validate every source and reference condition after scaling against the configured side and pixel bounds; refuse before model load), Flaw 4 P2 (policy and effective resolution in BackendCompatibilityKey, include local_editor.py), Flaw 5 P2 (document the exact-scalar refusal surface and add a preflight check). Turn all 28 attacks into a tracked test table.

## Phase 2 task brief (AGENT_TASK_TEMPLATE)

- **Task name / responsible role:** R3-QCS phase 2; implementer, tier 2 attempt 1, assigned GPT-6.1 Sol/high. No delegation; PM owns review/integration.
- **Objective / expected output:** Implement approved policies, immutable plan, measured geometry and isolated A/B operator, with CPU attack/property tests and audit.
- **Current status:** REVIEWING; see the Phase 2 handoff.
- **What was already done:** Phase 1 research and user-approved P-164a..d above.
- **Scope and affected files:** Phase 1 delta plus `local_editor.py`, sizing/diagnostic modules, worker protocol consumers and affected hash manifests; tests, active profiles, this file only for records.
- **Acceptance criteria:** All 28 attack rows, exact scalar and bounds properties, default request/prompt parity, 3–10 mutants and requested static checks; no live acceptance claim.
- **Constraints / what must not be repeated:** Canonical environment read-only, CPU/doubles only; no network, secrets, installs, GPU, commit/push or shared task-file edits.
- **Preloaded skills:** Repository `config-audit` and `handoff-report`; phase 1 GPU procedure reused without execution.

### Research required before code

Reuse Phase 1 table; re-read installed sizing/observation boundaries and project prompt fields only.

### Research evidence

| Source/version | Read | Finding | Class |
|---|---|---|---|
| Installed Diffusers `0.41.0.dev0`, `e0118ade`; `pipeline_qwenimage21.py` sizing and encode/latent calls | Raw | Area scalar; Python round to 32; ordered PIL vision and pre-VAE tensors use the same resize; explicit output bypasses last-reference fallback. Observer must forward every argument and restore instance methods. | source-verified |
| `qwen_prompt_contract.py`, `qwen_prompt_tokens.py`, current worktree | Raw | Frozen strict startup contract holds configured resolution; dynamic plan must reach every counter caller. Existing template and algorithm v1 stay unchanged for default. | source-verified |
| Phase 1 Research evidence above | Reused | Runtime pins, API/lifecycle, external refusal and storage evidence unchanged; no fresh external fetch. | source-verified / documented as labelled above |

### Configuration impact

Implement the Phase 1 proposed audit: strict defaulted policy on Qwen route/backend/prompt contract; copies must agree. Existing scalar/bounds govern each immutable request plan and scaled references; no automatic budget changes. Add explicit default to all active tracked Qwen profiles and commented safetensors examples. Model/provider/artifact/device/dtype/RAM/VRAM/concurrency/steps/KV/seed/retry/deadline/storage/lifecycle settings remain inherited and validated. CLI explicitly requires root/profile/route/source/prompt/seed/output/cadence; one image and two isolated arms are safety scope. Diagnostic permission belongs only to the operator child path, never production configuration. Default request and prompt bytes remain unchanged; config/source hashes intentionally change and require fresh evidence.

### Plan

1. Pure frozen plan and observed record; exact search and post-scale bounds.
2. Bind plan to backend admission/counting/compatibility/inference, provenance, HTTP validation and qualification.
3. Isolated diagnostic operator and preflight-only lookup; update profiles.
4. Attack/property regressions, focused suites, targeted copied-source mutants, static checks, self-review and scratch cleanup; append handoff here.


## Phase 2 handoff

- **Current status:** REVIEWING — implementation and scoped CPU checks complete; release/live acceptance pending. Branch `r3-qwen-condition-size-20261007`, unchanged HEAD `80eca7bf2b133635b3555a58580d0f51a411c211`; changes uncommitted, no push.
- **What was already done:** Approved policies, frozen sizing plan, dynamic RoPE, scaled source/reference bounds, compatibility binding, measured vision/VAE observations, provenance/IPC/HTTP/base/service verification, external refusals, separate diagnostic result/process and operator script. Default request/prompt serialization is preserved; both active profile files and commented safetensors examples explicitly declare the default. No resized/composited B candidate or production capability is minted.

| Check / evidence class | Result |
|---|---|
| Latest affected suite, unit/mock_contract | 360 passed, 4 processor-artifact skips; all 28 attack rows below pass |
| Final operator / paths-cadence / SDK deltas, mock_contract | 8 / 2 / 1 passed respectively |
| Earlier wider affected perimeter, unit/mock_contract | 524 passed, 18 processor-artifact skips; overlapping runs are not summed |
| Exact search, scaled bounds, installed sizing parity | Three derandomized Hypothesis properties passed |
| Changed-line copied-source mutants | 7/7 killed; source origin asserted; no broad replay |
| Ruff / format / flake8 / mypy | Passed: 23 Python files lint/formatted; 21 runtime/operator files typed; late deltas checked separately |
| Real lifecycle selection | 6 failures before child launch: worktree `.venv` absent; 198 other tests passed in that selection |
| Diff and instruction boundaries | `git diff --check` passed; shared PM records and AGENTS/CLAUDE unchanged |

**Research evidence:** Phase 1 and the Phase 2 pre-code table above are reused. Supplementary primary reads: installed OpenAI 3.13.0 `openai/_models.py` and `types/images_response.py` retain optional response extensions (`extra="allow"`), verified with an SDK model without transport; psutil 7.2.2 `net_connections(kind="inet")` signature/doc returns socket records; project `resource_envelope._run_bounded_probe_process` supplies bounded driver inventory. These are source-verified CPU interfaces; board/process/port measurements in operator tests are labelled doubles. Diffusers `prepare_latents` receives VAE tensors positionally, while `encode_prompt` receives PIL images by keyword; both are observed without changing forwarded dtype/device/arguments.

**Configuration audit / attack coverage:** Complete rows, exact test names and literal classes are below. No new resource, model, provider, precision, inference, retry, deadline or lifecycle default is hidden; the only compatibility default added is the approved `runtime_default` policy.

**Hash scopes changed:** Qwen base/service/HTTP; FLUX private HTTP; Gemini reference; served micro-batch/capacity-one; FLUX and SDXL service concurrency; **SDXL two-file base also changes** because `local_editor.py` changed (correction to Phase 1's nine-scope forecast). New geometry/diagnostic modules are in the corresponding manifests; import-closure tests pass. Backend `asdict` now binds policy; route/listener/capability/profile digests bind non-default contracts. Operator manifests bind script, source/profile projections, package identities and raw A/B candidates. FLUX two-file base and model artifact hashes are unchanged. Historical evidence remains immutable; no compatibility digest hack or rebinding.

- **What the next agent must do:** PM obtains fresh high-risk reviews, integrates locally, resolves the worktree/canonical interpreter lifecycle-test setup, assigns the final qualification revision with A1/WeeLLM at R3 freeze, inventories ignored live profiles and requalifies affected bindings. Update product docs at acceptance. GPU A/B needs separate authorization and PM-selected input/prompt/seed.
- **What must not be repeated:** No default change, dependency install, model substitution/download, GPU/provider run, historical evidence rewrite, shared task-file edit or sandbox commit. Do not treat doubles, expected sizes, HTTP success or diagnostic B as live/visual/preservation evidence.

**not_run / limitations:** GPU A/B, GPU/multi-GPU/Linux/live endpoint qualification, quality/performance, independent review, full suite and commit/push. Processor-backed CPU parity tests skip when their approved files are absent. Remaining real lifecycle cases are not run because `.venv` is absent in this worktree; canonical Python is usable read-only, and no environment workaround was made. The initial endpoint selection inadvertently ran two existing loopback SDK tests; later selections exclude them. No external network/provider call occurred, and `.secrets` was never inspected. Source sizing parity is a CPU experiment, not displacement improvement.

**Cleanup:** Removed 222,395,467 bytes (212.09 MiB), 2,582 files and 0 links without following them: `.tmp/tests`, `.tmp/qwen-image-editor`, `.tmp/editor`, `.cache/editor`, `.cache/qwen-image-editor`, `.tmp/r3-qcs`. No reports/scratch retained outside this task file. The zero-byte dummy worker log under `runs/editor-worker-logs` and test-owned files under `models` remain protected by the no-delete boundary; no model, environment, secret or runs evidence tree was removed. No agent-owned server/GPU/model process was started; pytest/tool children finished.

### Phase 2 attack-to-test table

All names are in `tests/unit/test_qwen_condition_size.py`; result class is unit/mock_contract, including synthetic PID sequencing for CONC-03.

| Attack | Tracked test | Result |
|---|---|---|
| ATK-BIND-01 | `test_atk_bind_01_sizing_plan_digest_differs_across_policies_with_same_input_size` | passed |
| ATK-BIND-02 | `test_atk_bind_02_cross_binding_policy_disagreement_fails_config_validation` | passed |
| ATK-BIND-03 | `test_atk_bind_03_stale_policy_evidence_fails_qualification_for_different_policy` | passed |
| ATK-BIND-04 | `test_atk_bind_04_unversioned_or_missing_observation_evidence_fails_validation` | passed |
| ATK-GEOM-01 | `test_atk_geom_01_match_output_scalar_search_strictly_32_aligned` | passed |
| ATK-GEOM-02 | `test_atk_geom_02_match_output_refuses_when_no_exact_scalar_exists` | passed |
| ATK-GEOM-03 | `test_atk_geom_03_scalar_search_tie_breaks_to_lower_scalar` | passed |
| ATK-GEOM-04 | `test_atk_geom_04_exact_scalar_search_portrait_landscape_square_symmetry` | passed |
| ATK-GEOM-05 | `test_atk_geom_05_match_output_rejects_reference_exceeding_max_side_after_scaling` | passed |
| ATK-GEOM-06 | `test_atk_geom_06_prompt_preflight_uses_effective_resolution_for_rope_budget` | passed |
| ATK-GEOM-07 | `test_atk_geom_07_match_output_enforces_scaled_reference_pixel_budget` | passed |
| ATK-PROTO-01 | `test_atk_proto_01_images_edit_endpoint_refuses_match_condition` | passed |
| ATK-PROTO-02 | `test_atk_proto_02_response_extension_plan_digest_mismatch_rejected` | passed |
| ATK-PROTO-03 | `test_atk_proto_03_external_routes_refuse_condition_size_policy` | passed |
| ATK-PROTO-04 | `test_atk_proto_04_config_and_plan_digests_platform_invariant` | passed |
| ATK-PROTO-05 | `test_atk_proto_05_comparison_script_aborts_arm_b_if_arm_a_teardown_fails` | passed |
| ATK-CONC-01 | `test_atk_conc_01_batch_compatibility_key_isolates_different_sizing_policies` | passed |
| ATK-CONC-02 | `test_atk_conc_02_observers_unconditionally_restored_on_exception` | passed |
| ATK-CONC-03 | `test_atk_conc_03_comparison_script_runs_separate_subprocesses` | passed |
| ATK-CONC-04 | `test_atk_conc_04_concurrent_requests_do_not_mutate_backend_state` | passed |
| ATK-FAIL-01 | `test_atk_fail_01_no_exact_scalar_fails_before_model_allocation` | passed |
| ATK-FAIL-02 | `test_atk_fail_02_observed_condition_mismatch_aborts_and_discards_output` | passed |
| ATK-FAIL-03 | `test_atk_fail_03_missing_runtime_observations_fails_report_verification` | passed |
| ATK-FAIL-04 | `test_atk_fail_04_preservation_evaluator_rejects_diagnostic_b_output` | passed |
| ATK-CFG-01 | `test_atk_cfg_01_condition_size_policy_omission_parity` | passed |
| ATK-CFG-02 | `test_atk_cfg_02_invalid_condition_size_policy_rejected` | passed |
| ATK-CFG-03 | `test_atk_cfg_03_non_qwen_routes_forbid_condition_size_policy` | passed |
| ATK-CFG-04 | `test_atk_cfg_04_invalid_condition_resolution_fails_under_all_policies` | passed |

### Phase 2 Configuration audit

Actual schema uses `editor.local_services[service_id]`, rather than the Phase 1 shorthand `additional_local_routes`.

| Value | Configuration path / schema | Validation | Profile/example | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Policy/default and copies | `*.qwen_image.condition_size_policy` (`QwenImageRouteSettings`, backend); `*.qwen_prompt_contract.condition_size_policy` (`QwenPromptContract`) | strict Literal; backend/listener/client equality; production B and external route refusal | `dev.yaml`, `qwen-image-2-1.example.yaml`, commented safetensors examples | CFG-01/02/03, BIND-02, PROTO-01/03; `test_active_qwen_profiles_explicitly_declare_default` | configurable |
| Configured/effective resolution | existing `condition_resolution`; frozen plan | 256–2048/32; exact nearest scalar with lower tie; no approximate fallback | inherited 1024; explicit 512 test projection | CFG-04, GEOM-01/02/03/04; `test_nondefault_configured_resolution_and_dynamic_override` | configurable |
| Rounding | pinned calculation and plan | round both sides to 32; CPU parity against extracted installed function | all Qwen profiles | `test_condition_dimensions_matches_installed_source_property`, exact-search property | protocol-bound |
| Source/reference/output bounds | existing `source_max_side`, `source_max_pixels`, `max_total_reference_pixels`; effective plan | raw and scaled sides/pixels, raw and scaled reference sum; no budget increase | existing managed bounds, A/B projections | GEOM-05/07, FAIL-01; `test_scaled_reference_bounds_property_never_admits_over_budget` | configurable |
| Source-size production contract | source-size canvas and policy | B refused before allocation/transport; native B retained only in diagnostic type; scoring rejects mismatched geometry | all production profiles; operator B | PROTO-01, FAIL-04; `test_diagnostic_process_refuses_production_entry_before_compute` | protocol-bound |
| Operator root/profile/route/source/prompt/seed/output | required CLI; validated project paths and selected `LocalEditorSettings` | one source/two arms; explicit seed range; new runs destination; resolved link containment; frozen source bytes | script help/task invocation | CONC-03, PROTO-05; path/existing-output/junction tests, seed 19 and non-default output | configurable; two-arm call cap safety-bound |
| Measurement cadence | required `--sample-interval-seconds`, sampler argument | finite positive and within run deadline; actual wait consumes override | explicit operator argument | `test_sampling_interval_invalid_values_refuse`, `test_sampling_nondefault_interval_reaches_the_real_wait`; operator 0.037 double | configurable |
| Runtime/package identity | existing pins, package/route evidence, transport identities | exact artifact/config/source binding; no SGLang/vLLM aliasing | existing packages; deliberately unqualified SGLang example unchanged | BIND-03, PROTO-03, existing route/qualification hash tests | artifact-bound |
| Observation/evidence protocol | frozen geometry/transport/provenance records, plan digest | ordered measured VLM/VAE sizes and output; source/ref/raw/provider/model/capability/runtime binding; mandatory new-policy observations; restore hooks on BaseException | new-policy qualifications and A/B records only | BIND-01/04, PROTO-02, CONC-02, FAIL-02/03; parent worker binding and early encoder refusal tests | protocol-bound |
| Child source/temporary/lifecycle boundary | existing process root and budgets; credential-free child environment | root/src import assertion, no user site/bytecode; owned IPC/deadlines/teardown; script stops before B on failure | existing managed process profiles | `test_child_environment_binds_source_and_disables_dependency_writes`, PROTO-05/CONC-03; five no-child process checks; live lifecycle blocked as reported | safety-bound |

### Retained literal classification and self-review

- **configurable:** the three policy values and approved compatibility default; operator values come only from required arguments or inherited validated profiles. No additional material numeric deployment default is added.
- **protocol-bound:** geometry 32, VAE spatial indexing, scalar parser limits 256/2048, source-plus-reference schema bounds 1/10 and 9, SHA-256 syntax, field/error/revision/media/status strings, stable output filenames and standard Images Edit/worker transport values. Retained pipeline call choices `true_cfg_scale=1.0` (no negative-prompt contract), `num_images_per_prompt=1`, `output_type="pil"`, `return_dict=True`, and the `latents` callback follow the existing selected call contract. Optional None means absent evidence and is never replaced with predicted observations.
- **artifact-bound:** existing pinned repository/revision/package/processor identities and package names selected for version metadata; none is replaced or inferred from a filename.
- **safety-bound:** the fixed A-then-B/no-retry diagnostic scope, diagnostic-only/no-capability flags, exclusive file creation, positive/finite/bounded input guards, root-local runs/src/cache/temp boundaries and offline/no-user-site/no-bytecode child settings. Boolean control/sentinel literals implement these guards or the named wire contracts, not quality choices.
- **test-only:** every literal in the new regression/double file and the added field in the existing qualification double. **defect:** none left identified in the runtime delta.
- Self-review covered API/source parity, all acceptance/audit rows, default serialization, exact search and ordering, post-scale bounds, alias/refusal sibling forms, missing/tampered observations, raw provenance, lifecycle cleanup and platform paths, secret boundaries, all ten hash scopes, tests and truthful docs. Primary-source and case evidence are distinguished; external support, visual improvement and live resource return remain unclaimed. A forecast error (SDXL base scope) and over-broad loopback/lifecycle selections are recorded here for PM review.

### Phase 2 commands and targeted mutants

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; pip import origin verified under that environment. All commands used `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, worktree-local TMP/TEMP/Hypothesis/Ruff/mypy caches, and offline library flags. Package origin was asserted in the checkout and in each copied-source child. No installation occurred.

- Wider affected command: `python -m pytest` on `test_qwen_condition_size.py`, `test_qwen21_editor.py`, `test_qwen21_routes.py`, `test_qwen21_qualification.py`, `test_qwen_prompt_preflight.py`, `test_openai_images_editor.py`, `test_images_edit_endpoint.py`, `test_evidence_hash_scopes.py`, `test_config.py`; `-n 2 --basetemp=.tmp/r3-qcs/pytest-main -q`, with `-k 'not real_openai_sdk_adapter_round_trips_through_a_loopback_listener and not the_served_422_code_survives_on_the_correction_path'`.
- Final affected command: same selector, `-n 2 --basetemp=.tmp/r3-qcs/pytest-verification -q`; modules QCS/Qwen qualification/editor/routes, OpenAI adapter, Images endpoint, worker, hash scopes; five explicit `test_editor_process.py` nodes: entire base64 result capacity, invalid startup budget, expired work no spawn, SDXL out-of-envelope no child, FLUX admission no load.
- Final delta commands: QCS `-k 'comparison or scalar_lookup_cli'` (8); `-k 'sampling_nondefault or junction_or_link'` (2); `::test_atk_proto_02_response_extension_plan_digest_mismatch_rejected -n 0` (1). Every basetemp was `.tmp/r3-qcs/pytest-*`.
- Static: `python -m ruff check <23 changed/new Python files>`; `python -m ruff format --check <same>`; `python -m flake8 <same>`; `python -m mypy <21 runtime/operator files>`; late test/script/comment deltas checked separately. `git diff --check` passed.
- CPU lookup: `python scripts/qwen21_condition_size_compare.py --preflight-size 1536 1024` -> 1248; `--preflight-size 320 576` -> structured `no_exact_condition_scalar` refusal. The full operator was never run.
- Mutants: each fresh source copy ran only its tabled node using canonical `python -m pytest <node> -o pythonpath=<copy>/src -n 0 --basetemp=<copy>/pytest -q`; `QWEN_EXPECTED_SOURCE_ROOT` and a separate import-origin assertion bound the copy. All seven returned pytest 1 with a regression failure, not a collection error. Later changes did not alter these mutation targets; unneeded replay is `not_run`.

| Mutant | Changed-line fault | Killing test | Result |
|---|---|---|---|
| M1 | unaligned scalar pool | `test_atk_geom_01_match_output_scalar_search_strictly_32_aligned` | killed |
| M2 | approximate fallback | `test_atk_geom_02_match_output_refuses_when_no_exact_scalar_exists` | killed |
| M3 | ignore scaled bounds | `test_atk_geom_05_match_output_rejects_reference_exceeding_max_side_after_scaling` | killed |
| M4 | static RoPE resolution | `test_atk_geom_06_prompt_preflight_uses_effective_resolution_for_rope_budget` | killed |
| M5 | defer observer mismatch until after encoder | `test_observer_rejects_mismatch_before_encoder_runs` | killed |
| M6 | permit production B | `test_atk_fail_04_preservation_evaluator_rejects_diagnostic_b_output` | killed |
| M7 | retain observer after exception | `test_atk_conc_02_observers_unconditionally_restored_on_exception` | killed |

## PM triage of phase 2 review round 1 (2026-10-08)

- Reviews: Gemini READY (`tasks/R3_QCS_REVIEW_1_GEMINI.md`); Sol 6.1 FAIL (`tasks/R3_QCS_REVIEW_1_SOL.md`).
- Accepted, both reproduced:
  - **F1 (P2)** incomplete propagation of the mandatory sizing plan: the production correction executor's final pre-dispatch recount (`openai_images_correction_route.py:482`) calls the shared prompt counter without `sizing_plan`, so a valid `match_output` request is refused `qwen_prompt_budget_unsupported` before transport.
  - **F2 (P2)** evidence retention after cleanup: `scripts/qwen21_condition_size_compare.py:263-297` publishes the completed raw candidate, hashes and observations only after close, GPU return and probes succeed; an exception there loses them.
- Not a defect: six Windows lifecycle tests fail before launch because the worktree has no `.venv` (unchanged `resolve_project_path(root, ".venv", require_exists=True)`); record `not_run`, do not work around.
- Reviewer note kept as a non-blocking observation: `images_edit_response` helper can relabel references if upstream validation is bypassed; production gates at `editor_service.py:630` and `editor_process.py:616` stop it.

## Phase 2 attempt 2 brief (Sol 6.1, tier 2 attempt 2)

- **Objective:** fix F1 and F2 as classes in one attempt, nothing else.
- **F1 class:** every caller of the shared Qwen prompt counter and every pre-dispatch recount uses one shared plan builder bound to the request (policy, effective resolution, ordered input sizes, target). Sweep all callers (`correction_production.py:669`, `openai_images_editor.py:1125`, `openai_images_correction_route.py:482` and any other) and record the sweep. Default policy calls and bytes stay unchanged. Tracked regression: the production executor reaches a labelled transport for a valid A request and refuses dynamic RoPE overflow before transport.
- **F2 class:** once `adapter.run` returns a validated result, retain it at once with exclusive writes (raw PNG, candidate hash, observations, timings); then run cleanup and baseline checks and append their outcomes; keep failure classification and the A-before-B stop. Tracked regressions for exceptions from close, GPU return, board and port probes (both arms by the shared body), asserting retention and B `not_run`. Retention never marks cleanup, qualification or preservation as passed.
- **Configuration impact:** none expected (no new setting); if a literal is added, classify it.
- **Checks:** ruff, format, mypy once; affected test files only (`test_qwen_condition_size.py`, `test_openai_images_editor.py`, `test_qwen_prompt_preflight.py`, the correction route tests and the compare script tests) with `-o pythonpath=<worktree>/src`, `-n` at most 2, worktree basetemp; 3-10 mutants on the changed lines.
- **Must not repeat:** full suite, broad mutation replay, default changes, B production enablement, evidence rebinding, network, GPU or provider calls, worktree `.venv` workarounds.

## Attempt 2

### Task brief (AGENT_TASK_TEMPLATE)

- **Task name / responsible role:** R3-QCS Phase 2 Attempt 2; delegated implementer.
- **Task difficulty and assigned model:** Tier 2, GPT-6.1 Sol / high effort as requested; request/evidence binding warrants source and failure-path analysis. No delegation.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** close F1 mandatory-plan propagation and F2 completed-result retention as classes.
- **Current status:** IMPLEMENTING.
- **What was already done:** PM accepted both Sol review findings; first-attempt research and default parity remain historical evidence.
- **Scope and affected files:** shared prompt-plan helper and its three callers; comparison script; tracked QCS/correction-route regressions; this handoff. Base `776fdd8`, branch `r3-qwen-condition-size-20261007`.
- **Expected output / acceptance criteria:** valid A reaches labelled production transport; dynamic overflow refuses; every completed diagnostic survives subsequent operational failures; default calls/bytes unchanged; 3-10 focused mutants killed; affected CPU tests and static checks recorded.
- **Constraints and security cautions / What must not be repeated:** no network, GPU, artifacts/models/providers, secrets, installs, evidence rebinding, production B or default changes; canonical venv read-only; six worktree-venv lifecycle nodes not_run; commit here without push.

### Research required before code

Project-owned contract propagation and failure ordering only: locate every counter caller, its geometry/resource envelope, and all post-result failure siblings. No new external API or algorithm. Reuse Phase 1/2 pinned Diffusers/WeeLLM research; no network refresh is authorized.

### Research evidence

| Question | Source and version | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Mandatory-plan callers | `qwen_prompt_tokens.py`, `correction_production.py`, `openai_images_editor.py`, `openai_images_correction_route.py` at `776fdd8` | Raw | Three production counter callers; two separately build non-default plans, final executor builds none. Centralize their optional plan construction, retaining default call shapes and each existing envelope. | source-verified |
| Retention/cleanup order | `scripts/qwen21_condition_size_compare.py`, `qwen_condition_diagnostic.py`, `editor_process.py` at `776fdd8` | Raw | `run` returns an immutable hash/PNG/geometry-validated result; snapshot exposes completed startup/inference durations. Sampling, close, snapshot, GPU return, ports, board, finalizer methods can fail after return. Retain before those operations and guard finalization so reports survive. | source-verified |
| External interfaces | Phase 1 and Phase 2 Research evidence above | Reused summary | No selected runtime API, model identity, geometry formula, tokenizer, SDK or dependency changes. Existing exclusive file writes/JSON/base64/dataclass APIs are reused. | source-verified (reused) |

### Configuration impact

**None added or changed.** `QwenPromptContract.condition_size_policy/condition_resolution` and existing validated route input/reference/character limits continue to drive plans; model/provider/endpoint/device/dtype/resources/workers/steps/guidance/seed/retry/deadline/path/lifecycle settings and profiles remain unchanged. The comparison changes only diagnostic evidence ordering and failure reporting. Default counter calls retain their original keyword shapes; B remains diagnostic-only. New report keys/filenames are protocol-bound, exclusive retention and stop-before-B are safety-bound, regression values test-only.

### Implementation plan

1. Add one shared optional prompt-plan builder binding contract policy/resolution, ordered inputs and target, using the existing strict sizing builder; propagate through all three callers with their existing envelopes.
2. Save native PNG and immutable result record immediately after `run`; save completed process timings before sampling/close/baseline verification. Guard each finalization sibling, retain failure classification and stop before another arm.
3. Track real executor-entry tests with labelled composer/transport boundaries; valid/default/reference cases and overflow/geometry/B refusals. Parameterize post-result failures across both arms and finalizers, and test exclusive writes.
4. Run only affected files/non-network nodes with source-origin isolation; ruff check/format and configured mypy once; 3-10 copied-source focused mutants. Self-review, append results/audit/handoff, clean owned scratch, inspect and commit without push.

### Completion report

- **Work completed:** `qwen_prompt_tokens.prompt_sizing_plan` centralizes non-default plan construction and binds the target. Pre-review, adapter preparation and the production executor use it with their existing envelopes. The final executor passes the plan into the real counter, retaining default keyword omission. Comparison retains native PNG plus exclusive `result-{arm}.json` immediately after validated return, then exclusive `timing-{arm}.json` before sampling/close/probes; finalizer exceptions are recorded per stage and cannot suppress arm/comparison/manifest publication or allow B after A fails.
- **Result and evidence:** bounded Windows CPU unit/mock-contract tests only; exact checks and mutants below. No runtime or quality qualification is claimed.
- **Important changes and reasons:** use the existing strict sizing algorithm; no new deployment setting or geometry approximation. Separate immutable result/timing records from final operational status so failed cleanup never grants acceptance. Guard sampler stop/peaks and final snapshot as F2 siblings, rather than repairing only close/GPU-return examples.
- **Problems, risks and remaining work:** fresh delta review and PM integration/requalification remain. No evidence was rebound. A storage failure can prevent a write; exclusive collisions fail closed without overwrite or inference retry. If snapshot itself fails, native result, geometry, hash and wall duration survive, but unavailable process timing is not invented.

### Implementer sibling sweep

| Class / sibling | Source inspection and tracked proof | Result |
|---|---|---|
| F1: final production dispatch | `OpenAIImagesCorrectionRouteExecutor.execute`, real entry/composer callback/counter/transport gate; labelled authorization/composer/async transport boundaries (constructor identity is covered separately). `test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call` covers default/A, zero/two differently shaped ordered references. | A reaches transport; default omits the new keyword; exact ordered inputs, target and plan asserted; owned gate/call released. This is not full authorization/SAM/provider execution. |
| F1: dynamic budget/failure siblings | `test_qwen_executor_refuses_dynamic_rope_overflow_before_transport`: same text reaches frame 8191 at configured resolution but overflows at effective 1248. `test_qwen_executor_refuses_unrepresentable_over_budget_or_production_b_before_transport` covers unrepresentable rectangle, 1,000,000-pixel override and B. | All refuse before labelled transport. |
| F1: pre-review, registration/import | `_qwen_route_budget_fits` uses shared helper only for non-default policy; registration/import still recount exact hash-bound references through this function. `test_shared_plan_propagates_through_pre_review_and_adapter` checks A/default, configured 512 and effective 1248; existing preflight registration/import reference tests run. | Same immutable plan reaches real counter; default call shape unchanged. Existing conservative square pre-review versus exact registration behavior retained. |
| F1: adapter and other consumers | `_prepare_request` uses shared helper with existing pixel/reference limits; same sibling test builds synthetic validated HTTP evidence/config and reaches preparation without transport, asserting exact instruction/source bytes. `rg` sweep of `QwenPromptCounter`, `counter.check`, `build_sizing_plan`, `prompt_sizing_plan` in `src/image_correction` finds these three recount callers; `external_openai_services` only constructs counters. Backend/worker/qualification use the existing strict geometry builder/budget functions separately. | No fourth shared-counter caller found. Backend/listener effective geometry, external refusal and B isolation remain unchanged. |
| F1: helper invariant | `test_shared_prompt_plan_preserves_default_and_refuses_production_b`; Hypothesis `test_shared_prompt_plan_binds_exact_target_property`. Existing scaled/reference/plan binding regressions run in QCS file. | Default yields absent plan; A binds exact target/ordered inputs; production B refuses. |
| F2: common A/B body | `test_comparison_completed_result_survives_post_result_failures` parameterizes both arms across close, GPU return, board, ports, immediate sampling, sampler stop, peaks and snapshot (16 cases). | Native PNG, bound source/candidate hash, measured geometry, immutable result and wall duration retained; completed process timing retained whenever snapshot returns; final reports/manifest match disk hashes. A failure leaves B not_run; B failure retains completed A. |
| F2: cleanup and storage siblings | Same matrix verifies finalizer errors remain failed, every started process double closes, and no capability is minted. `test_comparison_retention_never_overwrites_existing_evidence` covers PNG/result/timing collision; existing no-return inference failure, false cleanup snapshot and distinct-child tests run. | Exclusive writes preserve existing bytes, fail closed and stop; operational failure never returning a result does not invent one. |

### Configuration audit delta

No schema, profile, package pin, model/provider/endpoint, device/dtype/resource/concurrency/inference/timeout/path or lifecycle setting changed. Phase 2's ten-row audit remains the baseline; these rows cover every changed behavior and retained literal in this delta.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Policy and configured/effective resolution at every recount | Existing `*.qwen_prompt_contract.condition_size_policy/condition_resolution`, `QwenPromptContract`; same backend policy | Shared strict plan; default returns None without adding a counter keyword; B builder refuses production | Existing Qwen dev/example profiles unchanged | `test_shared_plan_propagates_through_pre_review_and_adapter` (512 -> 1248), `test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call`, helper A/default/B test | configurable (existing policy values); absence/control sentinels safety-bound |
| Ordered input sizes and requested target | Existing request source/reference descriptors and source-size canvas | Immutable plan, exact target equality; no reorder or approximate scalar | Existing Qwen profiles | executor zero/two-reference cases; exact-target Hypothesis property; unrepresentable dispatch case | protocol-bound (request/plan field names and `sizing_plan_mismatch`) |
| Source/scaled/reference geometry limits | Existing `OpenAIImagesEditConfig.max_input_pixels/max_reference_images`; pre-review existing global side/pixel bounds | Shared builder checks raw/scaled limits, scaled reference total and output; unchanged envelope arguments | Existing route profiles; no ceilings increased | dispatch non-default 1,000,000-pixel refusal; existing GEOM-05/07 and bounds property in QCS | configurable; no new numeric runtime literal |
| Prompt characters/tokens/RoPE | Existing route `max_prompt_characters`, contract `max_prompt_tokens` | Real counter consumes effective resolution; existing reserved-token/overflow guards | Existing Qwen profiles | dynamic frame-8191/default-versus-A executor refusal; sibling real counter tests | configurable; existing refusal reason/keyword protocol-bound |
| Completed raw/geometry/hash/timing retention | Existing required operator output directory, diagnostic result protocol | Validated frozen result; native exclusive PNG, result JSON, then process-timing JSON; no resizing or rebinding | Existing explicit comparison CLI; no production profile enables B | post-result failure matrix; PNG/result/timing collision tests | protocol-bound (result/timing filenames, JSON/schema keys); exclusive creation safety-bound |
| Cleanup outcomes and A-before-B stop | Existing transient process/sampler lifecycle and inherited deadlines | Each finalizer guarded; failures append stage codes, mark failed and prevent next arm; no accepted cleanup/qualification invented | Existing comparison A/B scope; no timeout or retry change | matrix close/stop/peaks/snapshot on both arms; existing PROTO-05 | protocol-bound (status/error/stage keys); per-arm bound capture and stop sentinel safety-bound |
| Regression-only values | None in runtime | Tiny fixtures and labelled doubles; no successful fake service | Tests only | affected selection and seven mutants | test-only |

Retained-literal inventory: no new configurable default or artifact identity. All new runtime strings name existing policies or report/error/field/file protocols; None/control/closure values implement default compatibility, exclusive retention and failure stop. All added test numbers, paths, identities, colors and transport labels are test-only. **defect:** no known F1/F2 defect remains after self-review.

### Checks and targeted mutants

Canonical read-only Python/pip origins verified: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` and that venv's `Lib/site-packages/pip`. Every pytest command uses `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<selected src>;<owned guard>`, `QWEN_EXPECTED_SOURCE_ROOT=<selected src>`, `CUDA_VISIBLE_DEVICES=-1`, offline flags, owned TMP/TEMP/TMPDIR/Hypothesis/Ruff/mypy paths. `-o pythonpath=` uses forward slashes, `-p no:cacheprovider -p attempt2_guard`, at most two workers and owned `.tmp/r3-qcs-attempt2/pytest-*` basetemps. The autouse scratch guard asserts source origin in each worker; each mutant also asserts origin in a separate child before pytest. No installs.

| Check | Actual command/selection | Result |
|---|---|---|
| Affected CPU tests | `python -m pytest tests/unit/test_qwen_condition_size.py tests/unit/test_openai_images_editor.py tests/unit/test_qwen_prompt_preflight.py tests/unit/test_correction_production.py`, plus correction-route nodes: three `test_qwen_executor_*` functions and `test_example_profiles_fail_composition_without_real_evidence`, `test_production_composition_refuses_the_example_before_any_service_starts`, `test_production_composition_builds_the_executor_from_bound_evidence`, `test_executor_refuses_identity_drift_and_changed_controls`, `test_transport_gate_and_owned_call_are_bounded_and_idempotent`; `-n 2 --basetemp=.tmp/r3-qcs-attempt2/pytest-affected --tb=short -q` and flags above | **219 passed, 14 skipped**, 15.50 s. Skips require absent approved processor files; no artifact acquisition. |
| Final lint-delta tests | QCS file `-k 'shared_prompt_plan or completed_result_survives or retention_never_overwrites'`, same flags, `-n 2 --basetemp=.tmp/r3-qcs-attempt2/pytest-final-delta` | **23 passed**, 8.25 s; checks explicit per-arm closure binding and final test dictionary edits. Unchanged sibling/route cases reuse the affected run. |
| Ruff | `python -m ruff check <7 changed Python files>`; `python -m ruff format --check <same>` | **pass**, seven files formatted. Initial import-only fix/format applied; first full lint found loop-entry closure binding and two dict-call styles, repaired before final lint. |
| Mypy (configured runtime scope plus operator, one invocation) | `python -m mypy src/image_correction scripts/qwen21_condition_size_compare.py`, worktree-local cache | **pass**, no issues in 175 source files. No repeat. |
| Mutants | `python .tmp/r3-qcs-attempt2/run_mutants.py`; each copy runs only the tabled node, `-o pythonpath=<M#/src> -n 0 --basetemp=<M#/pytest> --tb=short -q`, guard/environment above | **7/7 killed**, pytest exit 1 for regression failures, no collection/import failure. |
| Diff/self-review | `git diff --check`; inspected all eight-file changes, literal inventory, every recount sibling, no-return/post-return/storage/finalization paths, A/B gates, default call/byte preservation, config/security and test limits | **pass**; default instruction/source bytes and unchanged call shapes asserted, no runtime settings/profiles/prompts/protected evidence edited. |

Initial regression-development runs are not passing evidence: first 7 passed/24 failed (JSON tuples versus lists; missing `placement_planning` in isolated executor); corrected run 27 passed/4 failed because an overly broad scratch socket guard intercepted asyncio's Windows internal socketpair (blocked before connection). The source-only guard and no-I/O labelled coroutine runner fixed that harness. Executor/sibling run then 8 passed/2 failed: HTTP fixture reused the managed backend's full runtime label instead of the prompt protocol label; the next two-node run reproduced that fixture gap, then the corrected-identity run refused the fixture's unapproved seed. Adding the existing synthetic seed permission fixed it; final affected run above passes. No failure is relabelled runtime evidence. Lesson for PM acceptance: construct synthetic endpoint identity from its exact HTTP contract and exercise existing required permissions; a backend diagnostic identity is not an HTTP endpoint identity. Normalize JSON before comparing decoded records.

| Mutant | Changed-line fault | Focused killing test (all under `tests/unit/`) | Observed failure |
|---|---|---|---|
| M1 | Omit executor `sizing_plan` keyword | `test_openai_images_correction_route.py::test_qwen_executor_dispatches_with_request_bound_plan_and_preserves_default_call[False-match_output]` | valid A unsupported instead of transport reached |
| M2 | Disable shared helper target equality | `test_qwen_condition_size.py::test_shared_prompt_plan_binds_exact_target_property` | mismatched target accepted; Hypothesis minimum 256x256 |
| M3 | Ignore configured executor pixel limit by multiplying it | correction-route `::test_qwen_executor_refuses_unrepresentable_over_budget_or_production_b_before_transport[match_output-size1-limits1]` | over-budget request reaches transport |
| M4 | Move retention back after cleanup/probes | QCS `::test_comparison_completed_result_survives_post_result_failures[close-A]` | completed candidate missing |
| M5 | Replace exclusive PNG `xb` with overwrite `wb` | QCS `::test_comparison_retention_never_overwrites_existing_evidence[candidate-A.png]` | collision no longer refuses |
| M6 | Remove sampler-stop finalizer guard | QCS `::test_comparison_completed_result_survives_post_result_failures[stop-A]` | finalizer exception escapes and suppresses final reports |
| M7 | Disable failed-state propagation from finalization | same stop-A node | comparison reports completed despite failure |

### not_run and residuals

- **not_run:** six unchanged Windows worktree-venv lifecycle nodes listed in Sol Review 1 (worktree `.venv` absent, no workaround); all socket/loopback correction-route tests; full suite; old/reviewer/broad mutants (unchanged targets); network, provider/cloud, GPU/model/artifact calls or downloads; real diagnostic A/B, Linux/multi-GPU, visual/preservation/performance/live qualification; evidence rebinding; push.
- The 14 processor-dependent skips are separate from those six lifecycle not_run nodes. No compute child, service server, provider or GPU job was started. CPU Python test workers/probe processes ran and exited; compute/process/resource boundaries are labelled doubles.
- **Residuals:** independent delta review, PM integration, final runtime pins/evidence revision, fresh qualification of stale affected scopes and acceptance documentation remain external gates. Pre-existing reviewer helper-only reference observation is unchanged and non-blocking per PM triage. No default change or production B enablement.

### Git delivery and cleanup

- Intended branch verified as `r3-qwen-condition-size-20261007`, base/unchanged HEAD `776fdd816d15b77e1d628bace0702efb3bcfc808`; initial tracked status clean. Eight intended changed files; no unrelated changes, profile/prompt/secret/model/evidence files staged. Configured identity verified as `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`; no active pre-commit/message/post-commit hooks found.
- **Commit BLOCKED:** explicit eight-file `git add -- ...` failed: `Unable to create 'D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r3-qwen-cond/index.lock': Permission denied`. The canonical Git metadata is outside this worktree's writable root. No staged diff, commit or push exists; no index/metadata relocation or permissions workaround was attempted. PM must commit the reviewed candidate from an authorized context, e.g. English message `Fix Qwen sizing recount and diagnostic evidence retention`, without an attribution trailer.
- Cleanup completed: **281,579,680 bytes (268.54 MiB), 5,049 files and 840 directories removed**, zero links, no owned scratch retained. Removed owned `.tmp/r3-qcs-attempt2` (mutants, basetemps, caches, guard/runner/setup/logs) and the nine new test-owned roots under `.tmp/tests`; these roots were absent before this attempt. Each absolute root and every descendant was checked for resolved containment and non-link/reparse status before deletion. Small evidence is embedded in this task; no real project protected tree was a cleanup target. Final `git diff --check` passes; staged diff empty; exactly eight intended modified files remain at unchanged HEAD `776fdd8`.

### Handoff

- **Current status:** REVIEWING local candidate; F1/F2 implementation, tracked regressions, static checks and seven mutants complete; Git delivery BLOCKED by canonical index permissions.
- **What was already done:** three recount callers share one bound plan builder; both diagnostic arms retain completed native evidence across post-result failure siblings; audit/check/mutation evidence is embedded here.
- **What the next agent must do:** fresh review of this delta and its invariants; commit from an authorized Git context without attribution or push; PM integrates/requalifies only after acceptance and separately authorized live work.
- **What must not be repeated:** full suite/broad mutations, first-attempt research/default parity, original reviewer scratch probes superseded by tracked regressions, installs or worktree-venv workaround, secrets/network/GPU/provider calls, historical rebinding, default/B production changes or push.

## PM acceptance of phase 2 (2026-10-08)

- Attempt 2 (`2bb12ba`) delta reviews: Gemini READY (`tasks/R3_QCS_REVIEW_2_GEMINI.md`, 3 non-blocking notes), Sol 6.1 READY (`tasks/R3_QCS_REVIEW_2_SOL.md`, 65 passed, 2/2 reviewer mutants killed, F1 and F2 reproductions replayed).
- Accepted in CPU/source scope. Remaining gates: the single final Opus 5.5 review of the phase 2 candidate (decision 168), the one-image A/B GPU run and the user's review (decision 164), requalification of the affected scopes at the R3 batch merge, docs at acceptance.
- The SDXL base hash change is explained by Sol review 1 (shared `BackendCompatibilityKey` in `local_editor.py`); no SDXL inference change.


## PM triage of the final Opus review 3 (2026-10-08)

The CPU/source acceptance recorded above is **withdrawn**. Opus review 3 ([R3_QCS_REVIEW_3_OPUS.md](R3_QCS_REVIEW_3_OPUS.md)) reproduced two blocking defects that reviews 1 and 2 missed (logged as review misses; they do not count against the implementer's ladder budget).

| ID | Severity | Triage | Disposition |
|---|---|---|---|
| F1 | P1 | Confirmed, reproduced. Strict sizing models (`qwen_condition_size.py:58,149,174`) reject the JSON-array form of their tuples after `json.loads` + python-mode validation (worker frame `editor_worker_protocol.py:227`, `editor_client.py:412`, `qwen21_qualification.py:3186`). Every production `match_output` result is refused after inference. Fail-closed but it defeats the phase purpose. | Fix in attempt 3 as a class |
| F2 | P2 | Confirmed, reproduced against base. 10 tracked tests in unchanged files fail (sprint4 worker framing under the new import-origin check; 9 `test_editor_safetensors.py` Qwen nodes whose helper nulls the new `condition_size_policy` key). CI would go red. | Test-side fix in attempt 3; keep both production changes |
| F3 | P3 | Confirmed test gap (3 surviving mutants), code correct. | Include in attempt 3 (cheap, same files) |
| Notes | - | Error-code loss inside model validators, `max_input_pixels` passed as `max_side`, 422 mapping of two server-side refusals, `match_condition` accepted by production config, operator validation order. | Non-blocking; attempt 3 classifies the `max_side` literal and may fix the error-code loss if it touches the same validator; others recorded as residuals |

## Phase 2 attempt 3 brief

- **Invariant (fail-closed allowlist):** every sizing and geometry record crosses every JSON boundary it uses (worker frame, editor_client body, report files, HTTP transport) and revalidates to an equal model; field-level strictness (StrictInt, Literal, StrictBool) is kept, and only the tuple containers accept a JSON array. Binding refusals happen only on real mismatches.
- **F1 class:** fix the three models plus `QwenDiagnosticResult` and any sibling model on these paths; sweep every `model_validate(` consumer of a JSON-loaded payload carrying these models and record the sweep. Tracked regressions that go through the real path: framed `encode_frame`/`read_frame` → `parse_results`/`_decode_generation_result` for an A result; editor_client JSON body; `_read_model` of an A base report and an A service report. Each must fail on the current code.
- **F2:** monkeypatch the worker's `__file__` in `test_sprint4_failure_contracts.py` to the test's project source; add `condition_size_policy` to the `_local_settings` allowlist in `test_editor_safetensors.py`. Sweep unchanged consumers of every changed profile key and worker invariant.
- **F3:** one tampered-field regression per comparison (provenance `source_sha256` omission for default bytes; client source, reference and raw-candidate hash checks; full plan equality in `_require_geometry_observation`).
- **Tests to run (only):** `test_qwen_condition_size.py`, `test_editor_worker.py`, `test_sprint4_failure_contracts.py`, `test_editor_safetensors.py`, `test_qwen21_qualification.py`, `test_openai_images_editor.py`, `test_editor_contracts.py`, `test_qwen21_editor.py`; `.venv`-dependent lifecycle nodes stay `not_run`.
- **Must not:** change default request/prompt bytes, enable B in production, add settings, rebind evidence, rerun reviews 1-3 replays.

## Attempt 3 — JSON container interoperability and discriminating binding tests

### Task brief (completed AGENT_TASK_TEMPLATE)

- **Task name / role:** R3-QCS phase 2 attempt 3; implementer, no delegation.
- **Task difficulty and assigned model:** Tier 2; user assigned GPT-6.1 Sol, high effort. Host identity/effort is not independently observable here.
- **Reasoning effort and reason:** User-requested high; evidence-binding and wire-reader invariants.
- **Preloaded skills:** None newly invoked; reuse the task's existing pinned research and template.
- **Objective / expected output:** Close F1 as a container-interoperability class, repair F2 test consumers, discriminate every F3 comparison; tracked regressions, audit, checks, focused mutants and handoff.
- **Current status:** REVIEWING local candidate. Initial branch `r3-qwen-condition-size-20261007`, clean HEAD `2b177325af1e5d410444d95a9856f27fe25ce633`.
- **What was already done:** PM triage above is authoritative; earlier CPU acceptance was withdrawn. Earlier research/review evidence is reused, not replayed.
- **Scope and affected files:** Two runtime files (`qwen_condition_size.py`, `qwen_condition_diagnostic.py`); four test files (`test_qwen_condition_size.py`, `test_qwen21_qualification.py`, `test_sprint4_failure_contracts.py`, `test_editor_safetensors.py`); this task file.
- **Acceptance criteria:** Equal JSON round trips through real readers, strict scalar/Literal/bool refusal, default byte omission unchanged, mismatches still refused, F2 consumers green, each F3 guard discriminated.
- **Constraints and security cautions:** Canonical venv read-only; no installs, GPU/model/provider/network calls, secrets access, evidence rebinding or push. No edits to STATUS, PROJECT_CONTEXT or IMPLEMENTATION_PLAN. Only the eight brief-listed test files run; worktree-venv lifecycle stays not_run.
- **What must not be repeated:** Prior differential/review replays, broad/full suites, unchanged-target mutants, artifact acquisition or worktree-venv workarounds.

### Research required before code

Does installed Pydantic support per-container array decoding while retaining strict scalar elements, and which project readers carry these records? No new external API, sizing algorithm or integration; reuse phase-1 source research, no network research.

### Configuration impact

**None added or changed.** Existing policy/resolution schemas and profiles remain intact. Only geometry tuple containers accept decoded JSON arrays; model strictness, StrictInt, Literal and strict string fields remain. `QwenDiagnosticResult.diagnostic_only` explicitly uses StrictBool. Default request/prompt/PNG serialization and inference/resource/endpoint/path/deadline/lifecycle settings are unchanged. B stays diagnostic-only.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Class |
|---|---|---|---|---|
| Container versus scalar strictness | Canonical venv Pydantic 2.13.5: `fields.py` Field(strict), `types.py` StrictInt/StrictBool; `version.py` | Raw | Field(strict=False) applies to tuple containers; Annotated Size applies it to nested pairs. StrictInt/StrictBool and model-level strict fields retain scalar refusals. Installed behavior verified below. | source-verified / experiment |
| Wire/read consumers and bindings | Project source at `2b17732`: worker protocol, process decoder, editor_client, Images Edit endpoint/client, Qwen qualification and diagnostic parser | Raw | Python validation after JSON decoding carries arrays; JSON-mode readers already accept them. Central nested-model repair covers both without reader rewrites or serialization changes. | source-verified |
| Geometry algorithm / external runtime API | Phase-1 Research evidence in this task, installed WeeLLM/Diffusers pins recorded there | Existing raw-source findings | No algorithm, pipeline arguments, device/dtype or lifecycle change; no repeated external research or compute. | source-verified, reused |

### Implementation plan and completion report

1. Before runtime edits, copied the template and completed Configuration impact/research/plan here. Added framed worker, client-body, report-file and strictness regressions; reproduced F1 and F2 against unchanged runtime/test consumers.
2. Relaxed only tuple containers: the shared nested Size alias, plan input/expected arrays, observed VLM/VAE arrays and transported reference-hash array. Kept model strict/frozen/extra-forbid and every existing validator; made diagnostic boolean strictness explicit.
3. Repaired only F2 fixtures: simulated worker source origin and safetensors helper policy allowlist. Added F3 default provenance byte omission, independent source/reference/raw-candidate hash tampering, and a self-consistent foreign full plan with equal policy/output.
4. Ran the authorized CPU selection, static checks, eight focused mutants and self-review. No release, live quality, preservation, concurrency or performance qualification is claimed.

### Implementer sibling sweep

| Class / siblings | Inspection and tracked proof | Result |
|---|---|---|
| F1 tuple inventory | All four Qwen sizing/observation/transport/diagnostic models; every tuple field and nested pair, including empty/nonempty reference hashes | Central aliases/fields cover every tuple; diagnostic has no own tuple, uses repaired nested observation and explicit StrictBool |
| F1 worker frame / parent binding | `test_a_result_crosses_real_worker_frame_and_parent_decode` (zero/one ordered reference), real encode_frame/read_frame/parse_results and parent decode | Both previously failed tuple_type; both pass. Each consuming decoder gets its own fresh frame because parse_results decodes candidate bytes in place |
| F1 client body | `test_a_result_crosses_editor_client_json_body`, real EditorExternalClient.edit with labelled in-memory transport | Previously invalid_response caused by tuple_type; equal result after fix; no HTTP call |
| F1 base/service report readers | `test_a_report_json_file_read_revalidates_nested_geometry[base/service]`, fresh test-owned synthetic reports, real _read_model | Both previously Qwen report is invalid/tuple_type; equal to JSON-mode model after fix. Codec evidence only, no historical report or binding changed |
| F1 remaining readers | All model_validate/model_validate_json consumers of the carrier types: qualification _read_model; in-process Qwen21HttpReport.model_validate; base/service/HTTP validators' JSON-mode reads; RawCandidateProvenance reads (including shared FLUX consumers); diagnostic parser; HTTP extension parser; _require_geometry_observation | No additional strict tuple carrier found. Existing lax report/editor models need no change. Generic editor-smoke Python JSON reader also uses lax models and inherits repaired provenance where applicable |
| F1 strictness/order/policy | Three-policy direct model round trips; new Hypothesis round-trip property with nondefault scalar, source sizes and two differently shaped ordered references; bad scalar property; string/float/Literal/extra and diagnostic 1/string/False refusals | Arrays normalize to equal immutable tuples, no scalar coercion or policy widening. HTTP path and existing real mismatch tests remain green |
| F2 unchanged profile consumers | `rg` over tests for qwen_image iteration/key nulling and policy/resolution allowlists | Only _local_settings had the stale nulling allowlist; all nine Qwen consumers pass after test-only repair |
| F2 worker origin consumers | `rg` over tests for editor_worker _run_generation and __file__; read test_editor_worker and sprint4 consumers | Only sprint4 success/OOM fixture reaches the new origin guard with simulated root. Two editor_worker refusal cases terminate earlier; both green. Fake-venv fixtures remain labelled doubles, no worktree environment created |
| F3 default bytes | Explicit byte comparison excludes the optional source/hash and geometry keys; M4 removes the source omission | Baseline green; missing omission killed |
| F3 independent hash bindings | Three one-field tampered extensions remain schema-valid and retain valid plan digest; positive actual server extension control | Source, ordered reference and raw-candidate mismatches each refuse; M5/M6/M7 each killed independently |
| F3 full plan binding | Valid observation positive control, then configured resolution 1024 -> 512 with same A policy/effective sizes/output and recomputed digest | Full-plan equality refuses; policy-only M8 killed. Schema validation cannot mask the comparison |

### Configuration audit delta

Baseline phase-2 audit remains applicable. No profile, material default, dependency pin or deployment setting changed. Rows below enumerate every changed container/behavior; configuration paths are existing record/schema paths, not newly configurable values.

| Operational value or behavior | Validated configuration/record path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Source size pair | QwenSizingPlan.source_size (Size) | JSON pair -> tuple; StrictInt, exact source binding | Existing profiles unchanged | framed A result, bad-scalar property | protocol-bound container flag; safety-bound strict integers |
| Ordered input pairs | QwenSizingPlan.condition_input_sizes | Outer and inner tuple normalization; existing 1..10 bound and source-first check | Existing profiles unchanged | referenced framed result; round-trip/order property | protocol-bound |
| Expected condition pairs | QwenSizingPlan.expected_condition_sizes | Tuple normalization; existing algorithm/effective geometry equality and 1..10 bound | Existing profiles unchanged | all-policy round trips; nondefault-scalar property | protocol-bound |
| Requested output pair | QwenSizingPlan.requested_output_size (Size) | Pair normalization, exact policy target | Existing profiles unchanged | framed A and diagnostic B round trips; existing B refusals | protocol-bound |
| Observed vision pairs | QwenGeometryObservation.condition_vlm_sizes | Tuple normalization, nonempty/equal to expected | Existing profiles unchanged | direct/file/framed readers; existing missing/mismatch tests | protocol-bound |
| Observed VAE pairs | QwenGeometryObservation.condition_vae_sizes | Tuple normalization, nonempty/equal to expected | Existing profiles unchanged | framed A; M2 | protocol-bound |
| Actual output pair | QwenGeometryObservation.actual_output_size (Size) | Pair normalization, exact requested output | Existing profiles unchanged | framed and A/B diagnostic round trips | protocol-bound |
| Ordered transported reference hashes | QwenGeometryTransport.reference_sha256s | Tuple normalization; max 9; strict strings, exact ordered request hashes | Existing endpoint extension unchanged | direct transport round trip, M3 and independent reference mismatch/M6 | protocol-bound |
| Diagnostic-only boolean | QwenDiagnosticResult.diagnostic_only | Explicit StrictBool and existing must-be-True validator | Diagnostic projection only | A/B round trips; 1/string/False refusals | safety-bound |
| Default provenance and request/response bindings | Existing RawCandidateProvenance optional fields and HTTP/full-plan comparison protocols | Existing omission and comparisons unchanged; new discriminating tests | Default profile unchanged | byte omission; independent hashes; foreign configured scalar; M4..M8 | protocol-bound fields; safety-bound binding comparisons |
| Simulated worker source and Qwen helper policy | Test worker __file__; helper condition_size_policy allowlist | Existing production guards retained | Test-owned synthetic settings only | old worker success/OOM and nine safetensors Qwen nodes | test-only |
| Existing permissive max_side argument | OpenAIImagesEditConfig.max_input_pixels passed to prompt plan max_side; no separate side field introduced | Existing configured pixel envelope; listener retains source-side bound | Existing profiles unchanged | Unchanged envelope tests in authorized files; new geometry properties do not raise production ceilings | configurable, existing value; residual recorded below |

Literal inventory: `strict=False` is protocol-bound JSON-container decoding, not an operational default; retained model strict/frozen/extra-forbid and diagnostic True guards are safety-bound. Size arity, observation revision, field/error names, scalar 256..2048/alignment 32 and cardinalities 1/10/9 are protocol-bound. Existing policy/resolution/resource settings remain configurable. Every new fixture number, path, dummy identity/authorization string, image color and time bound is test-only. No artifact identity or deployment literal added; no known F1/F2 defect remains.

### Checks table and commands

Canonical Python/pip origin verified under `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv`; imported image_correction verified under this worktree src. Every pytest run sets `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash `PYTHONPATH=<selected src>;<worktree>/.tmp/qcs-a3`, `QWEN_EXPECTED_SOURCE_ROOT=<selected src>`, offline flags, worktree `.tmp/qcs-a3/temp` for TMP/TEMP/TMPDIR and owned Hypothesis/Ruff/mypy caches. A scratch autouse plugin asserts origin in each pytest worker; sitecustomize asserts the selected import spec in child interpreters without importing heavy dependencies. CUDA_VISIBLE_DEVICES is unset for the mocked managed-CUDA admission tests (they deliberately reject ambient remapping); actual inference/GPU/resource boundaries are labelled doubles.

Common pytest flags: `-o pythonpath=<selected src with forward slashes> -p no:cacheprovider -p a3_guard -n 2 --basetemp=.tmp/qcs-a3/<run> --tb=short -q`. Mutants use `-n 0` and copied-src overrides.

| Check | Actual command / selection | Result |
|---|---|---|
| F1 red-before-fix | pytest QCS + qualification, `-k 'a_result_crosses or geometry_models_revalidate or json_array_geometry or diagnostic_json_arrays or a_report_json_file_read'`, basetemp red | 11 failed: framed, direct-model and diagnostic failures reproduce tuple_type; first client/report fixtures had setup gaps, separately corrected below |
| Corrected reader/F2 red-before-fix | pytest QCS + qualification + sprint4 + safetensors, `-k 'a_result_crosses_editor_client or a_report_json_file_read or test_worker_generation_success_and_oom or (qwen_image_2_1 or community)'`, basetemp red-boundaries | **13 failed, 28 passed**: client + base/service readers reproduce tuple_type; all ten F2 failures reproduce |
| Development delta after fix | Same four files with new regression/F2 selection, basetemp green | 52 passed, 2 harness failures: parse_results mutates the frame; second decode was fed already-decoded bytes. Fixed by reading the original encoded bytes into a fresh frame for each consumer |
| Authorized final CPU selection | `python -m pytest tests/unit/test_qwen_condition_size.py tests/unit/test_editor_worker.py tests/unit/test_sprint4_failure_contracts.py tests/unit/test_editor_safetensors.py tests/unit/test_qwen21_qualification.py tests/unit/test_openai_images_editor.py tests/unit/test_editor_contracts.py tests/unit/test_qwen21_editor.py` + common flags, basetemp authorized | **574 passed, 4 skipped**, 40.16 s; only missing pinned processor files skipped |
| Ruff changed Python files | `python -m ruff check <six changed Python files>`; `python -m ruff format --check <same>` | **pass**, six formatted. Initial import-order fix and two test formatting changes applied before final tests/static checks |
| Mypy configured scope, once | `python -m mypy src/image_correction` | **pass**, no issues in **174 source files**; one invocation only |
| Targeted mutants | `python .tmp/qcs-a3/run_mutants.py`; copied src, separate child origin assertion, one tabled tracked node each | **8/8 killed**, exit 1, each an expected test/invariant failure; no collection/setup failures |
| Self-review / diff | Inspect all seven changed files; `git diff --check`; scalar/container/binding/default/B, security/config/lifecycle and allowed-file scope checks | **pass**; no settings/profiles/prompts/PM-state/historical evidence files edited |

Fixture-development corrections: the first synthetic client URL lacked the required explicit port, and CPU-mocked managed admission rejected the ambient CUDA visibility remapping flag. Both were corrected before the red reader/F2 proof. The bad-scalar property initially fails with tuple_type before element validation, as expected on old code; on repaired code it specifically requires int_type. These harness failures are not production evidence.

### Targeted mutants

Each copy changes only the new tuple-code lines or the specific F3 comparison whose regression changed in this attempt. M4..M8 are new single-node coverage discriminators for F3, not replays of the earlier broad reviewer mutation runs. No unrelated mutants ran. Node names below are under `tests/unit/test_qwen_condition_size.py`.

| Mutant | Fault | Focused node | Observed kill |
|---|---|---|---|
| M1 | Remove nested Size container relaxation | `test_a_result_crosses_real_worker_frame_and_parent_decode[references0]` | tuple_type -> protocol invalid result |
| M2 | Restore strict VAE tuple container | same framed node | tuple_type -> protocol invalid result |
| M3 | Restore strict transported reference tuple | `test_geometry_models_revalidate_json_arrays_to_equal_models[match_output]` | transport reference_sha256s tuple_type |
| M4 | Remove default source_sha256 omission | `test_default_provenance_bytes_omit_optional_geometry_and_source_hash` | explicit byte mismatch |
| M5 | Remove only extension source hash equality | `test_http_geometry_extension_refuses_each_foreign_hash_independently[source_sha256]` | foreign extension accepted; expected refusal missing |
| M6 | Remove only ordered reference hash equality | same function `[reference_sha256s]` | expected refusal missing |
| M7 | Remove only raw-candidate hash equality | same function `[raw_candidate_sha256]` | expected refusal missing |
| M8 | Full-plan equality -> policy-only equality | `test_qualification_compares_full_plan_even_when_policy_and_output_agree` | DID NOT RAISE Qwen21QualificationError |

### not_run and residuals

- **not_run:** worktree-venv-dependent lifecycle nodes (absent .venv; no workaround), other test files/full suite, previous review/differential/attack replays, broad/unchanged mutants, network/provider/cloud/GPU/model calls, downloads/installations, diagnostic A/B live run, Linux/multi-GPU, quality/preservation/performance qualification, evidence rebinding and push. No lifecycle-dependent node occurs in the eight selected files; synthetic fixture venvs remain existing test doubles only.
- **Skipped (separate):** four Qwen editor processor parity nodes; approved pinned processor files absent, no acquisition.
- **Residuals:** fresh delta review, PM integration and requalification of affected frozen scopes. PM's non-blocking notes remain: validator error-code loss for extreme ratios (unchanged validators), permissive pixel-as-side envelope, 422 mapping of observation failures, production config accepts B then requests refuse, and operator validation/publication ordering. No runtime-default or B enablement change. The diagnostic/file-codec tests are CPU doubles, not deployable endpoint or GPU evidence.
- Default child tokenizer/startup-budget movement and stricter capability resolution/token matching from earlier attempts still require requalification; this attempt does not change them.

### Git delivery and cleanup

- **Commit BLOCKED:** explicit seven-file `git add -- ...` failed: `Unable to create D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r3-qwen-cond/index.lock: Permission denied`. No commit followed the staging failure; staged diff empty, seven intended files unstaged at unchanged HEAD `2b177325af1e5d410444d95a9856f27fe25ce633`. Configured author/committer verified as `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`; no active hooks or attribution trailer. No metadata/permission workaround or push. Intended English message: `Fix Qwen geometry JSON round trips and binding regressions`.
- **Cleanup BLOCKED:** automatic approval review rejected the contained native-PowerShell cleanup command with `blocked by policy` before execution. No deletion or alternate deletion route was attempted. **0 bytes reclaimed; 263,388,607 bytes remain**, 4,742 files and 2,708 directories across 106 owned roots, links 0. The read-only no-follow inventory covered `.tmp/qcs-a3` and 105 newly created children of `.tmp/tests`; no new child appeared in the other pre-inventoried temp/cache directories. `.tmp/qcs-a3/preexisting.json` distinguishes the pre-existing children to preserve; check logs and `mutants.json` remain there. PM can reconstruct the 105 owned names by subtracting that baseline from `.tmp/tests` before authorized cleanup. Never target real models/venv/secrets/runs evidence or ledgers. Python check/mutant workers completed; no service or compute child started.
- Final `git diff --check` passes; staged diff empty; only the seven intended files modified. Protected PM-state files, profiles, prompts and historical evidence are unchanged.

### Handoff

- **Current status:** REVIEWING local candidate; F1/F2 fixed and F3 discriminating coverage added; bounded CPU/static checks pass; commit and scratch cleanup blocked by permissions/policy.
- **What was already done:** Real frame/client/file-reader regressions proved red before repair; only tuple containers relaxed; strict fields/production guards kept; eight targeted mutants killed; audit and implementer sibling sweep above.
- **What the next agent must do:** Review this delta, then PM commits/integrates and removes the inventoried owned scratch from an authorized context; separately authorize live A/B and requalification at frozen source. Acceptance docs/lessons stay PM work under lean delivery.
- **What must not be repeated:** Full/broad/reviewer replays, installs/venv workaround, secrets/network/GPU/provider access, historical evidence rebinding, default request/prompt/byte changes, production B enablement, PM-state edits or push.

## Attempt 3 reviews and PM acceptance (2026-10-08)

- Delta reviews of `2b17732..5aeb2b1`: Gemini READY ([R3_QCS_REVIEW_4_GEMINI.md](R3_QCS_REVIEW_4_GEMINI.md)) and Sol READY ([R3_QCS_REVIEW_4_SOL.md](R3_QCS_REVIEW_4_SOL.md)). The Opus F1 reproduction passes, 215 malformed-input probes stay refused, the ten F2 cases pass with both production guards, each F3 comparison discriminates; 574 passed, 4 skipped; 3/3 reviewer mutants killed.
- **Accepted** in CPU/source scope. Residuals: Opus non-blocking notes (error-code loss inside model validators for extreme aspect ratios, `max_input_pixels` passed as `max_side`, 422 mapping of two server-side refusals, `match_condition` accepted by production config, operator validation order).
- **PM decision pending user review:** the one-image A/B GPU run is not in the decision 161c list of GPU batches allowed while the user is away, so it waits for the user's return or is folded into the R3 requalification batch with the user's approval. The R3 batch merge requalifies the affected evidence scopes.
