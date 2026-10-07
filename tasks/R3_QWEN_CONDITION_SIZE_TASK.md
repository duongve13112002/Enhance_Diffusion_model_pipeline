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
