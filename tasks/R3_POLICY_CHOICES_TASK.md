# R3-POLICY-CHOICES: policy choices fixed in source become configurable (N088 G5; phase 1: design)

## Task brief

- **Task name:** R3-POLICY-CHOICES (decisions 314(3), 315, 316(3); new requirement R-257: "policy choices are profile values at today's settings"; CLAUDE.md section 5 rule "Configurable, never clamped in source").
- **Phase:** 1 = DESIGN ONLY (no `src` code). Phase 2 implements after a Gemini pre-mortem and PM approval.
- **Responsible role:** designer `opus-policy-choices` (Claude Opus 5.5, effort high). High-risk parts: GPU/process lifecycle (warm pool), authorization (pass policy), architecture (planner chain, placement).
- **Objective (user's words):** "3 làm theo đề xuất của bạn nha" accepting the PM proposal: make (a) placements per audit, (c) the optional-unresolved-check policy, (d) the planner chain order, (e) the escalation model and (g) the budget-route backend set configurable with TODAY's values; (b) allow a warm pool but OFF by default (CLAUDE.md section 8: explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle timeout); (f) Claude zero retries stay fixed. Plus 316(3): "cho chỉnh model nha default là haiku tương tự gemini là 3.1 flash lite nha" - the Gemini model is configurable (default Gemini 3.1 Flash Lite) in this task; the Claude model of the count route is done in R3-COUNT-ROUTES (coordinate: one shared approved-identity/price-table mechanism if possible; read that task's design in `.tmp/worktrees/r3-count-routes/tasks/R3_COUNT_ROUTES_TASK.md`, read-only).
- **Evidence to read first:** `docs/note/N088-hardcoded-choices-audit.md` (G5) and `tasks/archive/hardcode-audit-20261014/report-A.md` #5, `report-B.md` #11, #12, #16, #17, #19, #20, #21, #25, #26, #28, #29. Re-verify each file:line.
- **Design questions:**
  1. (a) `max_placements_per_audit` (`config.py:~6700`, `observation_audit.py:1231`, "safety invariant I1: no pairwise proof that two texts name different objects"): what would a value > 1 require (pairwise distinctness proof)? If not implementable now, the honest design is: the field stays, values > 1 are refused with a named "capability not implemented" error (not a disguised safety clamp), documented; or design the proof. Recommend.
  2. (b) warm pool for SAM 3 and execution (`allow_warm_pool: Literal[False]`, `idle_grace_seconds: Literal[0]`, `resource_residency`): config shape (budgets RAM/VRAM/CPU, idle timeout, approval marker), lifecycle (load, idle unload, failure/cancel/test teardown), VRAM release proof, 8 GB laptop one-heavy-model rule, interaction with the GPU lease. Default off.
  3. (c) `result_gate.py` optional unresolved check -> NEEDS_REVIEW: config `optional_check_policy: block | advisory` (default block); what "advisory" must still refuse (mandatory violations, untrusted evidence never pass).
  4. (d) planner chain (`RequirementPlannerSettings`, `config.py:~4053`, `enabled: Literal[True]`, Qwen-first, one Gemini fallback, Claude roles excluded by validator ~7440): a configurable ordered chain with today's order; budgets per member; refusal rules for cloud members (decision 236 labels).
  5. (e) escalation model + Gemini editor/planner model (`model: Literal["gemini-3.1-flash-lite-image"]`, `output_resolution`), approved identities + price table validation.
  6. (g) budget-route backend set `{"flux2_klein_native_mask","qwen_image_2_1"}` (`correction_production.py:1421-1483`, `candidate_coordinator.py:2555`): a route/backend registry or configured set with capability checks; placement-job fallback rule.
  7. Also: `CorrectionCloudBudgetSettings` items are in R3-DAY-CEILING (do not duplicate); generation widening permissions (report B #29) - list as out of scope unless trivial.
  8. Fail-closed invariants, test plan (CPU doubles; warm-pool lifecycle tests with a fake GPU allocator), migration of profiles, docs, and which items are high-risk.
- **Expected output:** a "Design" section in this file (decisions with reasons and file:line evidence, config schema sketch, invariants, tests, open questions for the user), at most about 300 lines. No code.
- **Constraints:** read-only except this file; no tests, GPU, network or paid calls; never `.secrets`; no git writes.

### Research required before code

1. Transformers/torch VRAM release semantics for an idle-unloaded SAM 3 model (installed versions; reuse `docs/gpu-execution.md` and existing notes).
2. Gemini 3.1 Flash Lite model ids the project already pins (code + notes); no network needed.

### Configuration impact

Design phase: none in code; the design lists every new/changed setting.

## Design

Designer `opus-policy-choices`, revision 1, 2026-10-14. All paths under `src/image_correction/` at `e759112b`, re-verified by reading (the audit's line numbers were correct to within a few lines). Evidence labels: **code** = code inspection, **doc** = primary document, **assumption** = to verify in phase 2.

### 0. Summary of recommendations

| Item | Recommendation | New / changed settings | Risk |
|---|---|---|---|
| (a) placements per audit | Keep the field (a profile value, today 1). Widen the type to the wire bound; values > 1 are refused by a named **capability** error, not a "safety clamp". No pairwise proof is implementable without a lexicon; multi-kind ADD already exists through `vlm_reading` | `placement_planning.max_placements_per_audit` (type only) | low |
| (b) warm pool | Allowed, off by default: `resource_residency: warm_pool` + required `warm_pool` block (approval marker, RAM/VRAM/CPU budgets, resident workers); idle timeout = `idle_grace_seconds` (decision 275: 600 s when enabled); refused with `gpu_sharing.mode: host_lease` | SAM, local editor, execution: 3 keys widened + 1 block | **high** (lifecycle) |
| (c) optional checks | `correction.review.optional_check_policy: block \| advisory` (profiles: `block`). Advisory removes only the `optional_check_unresolved` reason | 1 key | **high** (pass authorization) |
| (d) planner chain | `requirement_planner.chain` ordered list (today `[local_vlm]` or `[local_vlm, gemini]`); per-member attempts; replaces scattered on/off switches; `enabled` becomes a validated bool | 1 list + `enabled` type | **high** (architecture, cloud) |
| (e) models | One mechanism: profile approval lists + source-reviewed adapter identity tables; Claude part owned by R3-COUNT-ROUTES (`claude.approved_model_ids`), Gemini part here (`gemini.approved_models`); `output_resolution` validated per model | 4 model fields `str`, 1 list | **high** (evidence binding) |
| (f) Claude retries | Stay fixed (`sdk_max_retries: Literal[0]`, `max_attempts_per_call: Literal[1]`), classified safety-bound, comment cites 314(3) | none | - |
| (g) budget-route backends | No new profile value: which backends run is already `candidate_policy` (`config.py:5601-5640`); refactor the closed `if/elif` to a source adapter registry with a named refusal for an unknown backend; remove the hidden `"sdxl_inpainting"` default | none (code registry) | medium |

### 1. (a) `max_placements_per_audit` (Q1)

- **Evidence (code).** `observation_audit.py:1222-1231`: closed English grammar (human F4 and the automatic `closed_grammar` planner) places one object per audit; `:3726-3737` groups by target identity, refuses `> limits.max_placements_per_audit` as `LIMIT_EXCEEDED` and `> MAX_AUTONOMOUS_PLACEMENT_GROUPS` as `TARGET_AMBIGUOUS`. `config.py:6732` pins `ge=1, le=1`; `config.py:7813-7822` multiplies it into the planning worst case. `vlm_reading` (`limits.count_reading`, `:3718-3725`) ignores it; bounded only by the protocol `MAX_PLAN_KINDS = 64` (`:1255`).
- **What > 1 needs.** A proof that two group texts denote disjoint sets (counter-examples in the code comment: dice/die, dogs/animal). Without it, verification counts each text separately, an overlap doubles a count, and a false pass follows. The proof needs lexical semantics (lemma, synonym, hypernym): either a lexicon (English-only, keyword-matching core; CLAUDE.md section 10 forbids building the core on that) or a model judgement, which is exactly what `vlm_reading` does (decisions 278, 282b: one-pass multi-kind ADD, refuses two kinds citing one count phrase or touching footprints, final verification decides).
- **Decision.** Not implementable honestly inside the closed grammar. Field stays a required profile value (today 1). Type `StrictInt, ge=1, le=MAX_PLACEMENT_GROUPS` (protocol-bound wire limit, 8). An `after` validator refuses any value > 1 with `ValueError("placement_planning.max_placements_per_audit > 1 is not implemented: the closed grammar has no pairwise distinctness proof (invariant I1); multi-kind ADD uses automatic_add planner vlm_reading")`. `MAX_AUTONOMOUS_PLACEMENT_GROUPS` comment relabelled "capability-bound (I1)"; literal class `safety-bound` (false-pass prevention, not a deployment choice). The runtime check `:3736` stays as defence in depth.
- **Rejected:** WordNet-style disjointness proof (new dependency, English-only, keyword core); raising `le` without a proof (false passes).

### 2. (b) Warm pool (Q2)

**Evidence.** Pins: `SegmentationSettings` `config.py:1479-1499`, `LocalEditorSettings` `:2111-2113, 2181-2189`, `ExecutionSettings` `:5155-5167`; `ResourceManager`/`AsyncResourceManager` refuse warm values (`resources.py:124-132, 270-278`). Today SAM unloads after **every batch** (`sam3_service.py:467-469` calls `_release_adapter` in the `finally` of `_process_batch`); unload of the managed adapter stops the child process (`sam3_process.py:525-535`), and the slot's host GPU lease is released only after a successful unload (`sam3_service.py:556-573`). The in-process adapter only drops references and calls `torch.cuda.empty_cache()` (`sam3_adapter.py:223-235`); torch 2.14.0+cu130 documents that this releases only *unoccupied cached* allocator memory (`.venv/Lib/site-packages/torch/cuda/memory.py:217-227`, doc); the CUDA context stays until process exit (assumption, standard CUDA behaviour; phase 2 cites a primary source or measures it). `GpuSharingSettings.host_lease` holds the OS lock "only while models are resident" (`config.py:591-598`). User: idle timeout 10 minutes (decision 275); CLAUDE.md section 8: explicit, user-approved profile with RAM, VRAM and CPU budgets and idle timeout.

**Schema** (same shape in `segmentation`, `editor.local[*]`, `execution`; keys keep their names so profiles at today's values keep their digests where these keys are hashed, `config.py:2643-2645`, `managed_service_server.py:599-601`):

```yaml
resource_residency: unload_when_idle   # | warm_pool
idle_grace_seconds: 0                  # 0 iff unload_when_idle; > 0 (finite) iff warm_pool; decision 275 value 600
allow_warm_pool: false                 # must equal (resource_residency == warm_pool): explicit consent, kept
warm_pool: null                        # required key; a block iff warm_pool, null otherwise
#  approval_decision: "275"            # pattern ^[0-9]{3}[a-z]?$; the DECISIONS_INDEX row approving this profile
#  profile_label: "h200-warm"          # ^[a-z0-9][a-z0-9._-]{0,63}$, logged and shown by doctor
#  max_resident_workers: 1             # 1..max_gpu_workers (or max_cpu_workers on CPU)
#  ram_budget_bytes: 8589934592        # per resident worker process
#  vram_budget_bytes: 6442450944       # per resident worker, per GPU; null only for device cpu
#  cpu_threads_budget: 2               # >= worker_cpu_threads
```

**Validators (fail closed, named):** consistency of the three keys and the block; `warm_pool` with `deployment_mode: external` refused (no owned process); with `gpu_sharing.mode: host_lease` refused (`warm_pool_requires_dedicated_gpu`: a resident worker would hold the host lease up to the idle timeout and starve the other heavy model; the 8 GB one-heavy-model rule, `docs/gpu-execution.md:37`); `worker_cpu_threads > cpu_threads_budget` refused; `vram_budget_bytes` null with `device: cuda` refused. No source ceiling on `idle_grace_seconds` or budgets beyond `> 0`, finite (decision 315).

**Lifecycle (phase 2):**
1. Load on demand, unchanged (startup deadline `worker_startup_timeout_seconds`).
2. After a successful batch, a warm slot keeps its adapter, child process and lease, and arms a per-slot idle deadline (`monotonic + idle_grace_seconds`). A new batch on the slot disarms it. A monitor thread owned by the service unloads expired slots through the existing `_release_adapter` (unload, then lease release). `unload_when_idle` keeps today's per-batch unload exactly.
3. **Immediate unload, never kept warm:** adapter error, response-count/validation failure, request timeout, cancellation, deadline expiry, unhealthy state, service close, test teardown (`_unload_all` ignores warmth).
4. **Budget proof at load:** the child reports in its `ready` frame its RSS and `torch.cuda.memory_reserved()` plus `torch.cuda.mem_get_info()` (assumption: phase 2 verifies these APIs in torch 2.14.0 source and the RSS read per OS: Windows `GetProcessMemoryInfo`, Linux `/proc/self/statm`). Over budget -> that worker is unloaded after its batch as if cold, and the service reports `residency: warm_refused_budget` in `lifecycle_snapshot()`, logs and doctor (visible, never silent).
5. **VRAM release proof:** release of a warm worker is proven only by child-process exit (job object/waitpid as today) followed by lease release; `empty_cache` is never offered as proof. Warm residency is therefore refused for an in-process adapter (`warm_pool_requires_process_worker`; phase 2 verifies which adapter each managed mode uses).
6. `ResourceManager`: at zero leases, schedule `stop` after `idle_grace_seconds`; `acquire` cancels a pending stop; `close` stops all now; a failed start or stop never stays warm.

**Committed profiles:** all keep `unload_when_idle / 0 / false / warm_pool: null` (today). A test refuses a tracked profile with `warm_pool` non-null unless its `approval_decision` exists in `tasks/DECISIONS_INDEX.md`(+archive) and the user approved it (today: none). The local editor is included because decision 315 forbids the same `Literal` there (Q-P2).

### 3. (c) Optional unresolved check (Q3)

- **Evidence (code).** `result_gate.py:315-335`: an applicable non-mandatory requirement VIOLATED/UNVERIFIABLE, or a non-mandatory preservation FAILED/UNVERIFIABLE, adds `optional_check_unresolved` -> NEEDS_REVIEW. Production correction freezes every requirement and preservation goal `mandatory=True` (`support_assembly.py:488-493, 1937`; `candidate_coordinator.py:2189`), ledger requirements are `mandatory: Literal[True]` (`requirement_ledger.py:266`), generation verifies only mandatory items (`visual_verifier.py:358-359`). So **today `advisory` would change no production decision**; optional items arise from evaluation cases (`evaluation_cases.py:99`) and future sources. Reported to the user truthfully (Q-U3).
- **Setting:** `correction.review.optional_check_policy: Literal["block", "advisory"]` (two named policy modes, not a pin), required in every correction profile, today `block`. Bound into the config digest and passed in `ResultGateInput`; recorded in `FinalResultDecision`.
- **Advisory still refuses** (each a test): execution failed/unsupported; pixel-exact evidence missing; technical FAILED/NOT_COMPLETED/NEEDS_REVIEW; visual report missing; coverage/schema problem; provenance mismatch; any mandatory requirement or preservation failure or UNVERIFIABLE; blocking or uncertain new issue; verifier uncertainty; **any** verifier disagreement, including on an optional check (decision 242); untrusted verifier. Advisory removes only `optional_check_unresolved`.
- **Pass record:** status `PASSED_AUTOMATED_CHECKS` with reasons `("mandatory_checks_passed", "optional_checks_advisory")` (new registry ids) instead of `all_automated_checks_passed`, plus the unresolved optional ids, so no consumer reads it as a full pass. Phase 2 greps every consumer of `all_automated_checks_passed` (ranking `candidate_coordinator.py:2176-2189`, `auto_references.py:90`).
- **Invariant:** the optional flag comes only from the trusted frozen registry; a verifier reply cannot change it (`_coverage_problem`, `result_gate.py:263-265`). Mandatory never comes from a model's "optional" label.

### 4. (d) Planner chain (Q4)

- **Evidence (code).** `RequirementPlannerSettings.enabled: Literal[True]` (`config.py:4056`); order is implicit: primary = local VLM unless `claude.roles.planner_primary` (`requirement_runtime.py:302-316`); one fallback from `gemini_fallback.enabled` (`:273-298`) or `claude.roles.planner_fallback` (`:317-319`) or Claude escalation (`:320`), mutually exclusive by validators (`config.py:7437-7452`, `claude_settings.py:107-110`). `RequirementPlannerService` runs "Qwen first, at most one Qwen retry, then one eligible fallback" (`requirement_planner.py:378-400`); the ledger evidence carries at most `PLANNER_ATTEMPT_PROTOCOL_LIMIT = 4` attempts (`contracts.py:29-33`).
- **Schema:**

```yaml
requirement_planner:
  enabled: true            # StrictBool; false refused while correction, automatic ADD or generation planning needs a ledger
  chain:                   # ordered, 1..2 members (protocol-bound: evidence holds one primary and one fallback)
    - member: local_vlm    # vlm.roles.planner (Qwen3.5-2B on 8 GB)
      attempts: 2          # normal + one retry (today); 1..2
    - member: gemini       # today only where gemini_fallback.enabled was true
      attempts: 1          # cloud: exactly 1 logical call per position (zero retries, below)
  max_attempts: 3          # unchanged; must be >= sum(attempts) of the chain, <= PLANNER_ATTEMPT_PROTOCOL_LIMIT
```

  Members: `local_vlm`, `gemini`, `claude` (labelled role `planner`), `claude_escalation` (decision 236 label). Chain membership replaces `gemini_fallback.enabled`, `claude.roles.planner_primary.enabled`, `claude.roles.planner_fallback.enabled` and `escalation.allows("planner")` as the switch; those keys are refused by name at load (no silent mapping); per-provider settings (model, tokens, repair attempts) stay in their blocks and are required iff their member is in the chain.
- **Refusal rules:** duplicates; a cloud member without `policy.allow_cloud`; more than one cloud member (protocol-bound: one fallback slot); `claude*` without `claude.enabled`, the labelled role/escalation enabled, an approved and priced model (section 5); `claude_escalation` anywhere but position 2 after `local_vlm` (decision 236: escalation only when the local VLM fails); `gemini` at position 1 (`gemini_planner_primary_unsupported`: no primary Gemini planner provider exists; capability, Q-U4). Budgets per member stay where they live: Gemini `gemini_planner_logical_call_limit`, Claude role/escalation limits; their source ceilings move in R3-DAY-CEILING, not here.
- **Today's values:** each profile's chain is computed from its current switches by a one-off migration script and reviewed; behaviour unchanged (test: the old and new profile produce the same provider sequence on a double).

### 5. (e) Model identities (Q5) - one mechanism with R3-COUNT-ROUTES

- **Claude** (owned by R3-COUNT-ROUTES design section 3, `.tmp/worktrees/r3-count-routes/tasks/R3_COUNT_ROUTES_TASK.md:140, 203`): `claude.approved_model_ids` (profile, today `[claude-haiku-5-5]`) + price row in `claude.escalation.budget.usd.prices_usd_per_mtok` (`claude_settings.py:252, 423-429`). `ClaudeEscalationSettings.model_id` becomes `str` validated by that rule; `claude_settings.py:419-420` keeps the equality with `claude.model_id`, message without the model name. This task consumes it; whichever task merges first implements it once (Q-P1).
- **Gemini** (here): pins `config.py:1712` (editor image), `:3978` (planner), `:4153` (diagnostic), adapters `gemini_editor.py:66-93`, `gemini_flash_lite_planner.py:45, 88`, `generation_registry.py:89-97, 396, 417-418`.
  - Source table `GEMINI_REVIEWED_MODELS` (artifact-bound: what the adapters were verified against): id -> `kind` (`text` | `image`), `model_revision` (today `gemini-3.1-flash-lite-image-hosted`), runtime `google-genai-2.23.0`, `supported_output_resolutions` (image: `{1024}`; R3-EXPLICIT-CONFIG research: "Gemini 3.1 Flash Lite Image only supports 1K", Google image-generation doc, not re-fetched here), `max_input_images` 14. Adding a model is a reviewed code change with API verification (CLAUDE.md section 3).
  - Profile `gemini.approved_models: [gemini-3.1-flash-lite, gemini-3.1-flash-lite-image]` (user approval, required wherever a Gemini role is configured).
  - `editor.gemini.model`, `requirement_planner.gemini_fallback.model`, `vlm_diagnostic.model`, the generation Gemini model become `str`; valid iff in the approved list AND in the reviewed table with the right `kind`; else `gemini_model_not_approved` / `gemini_model_unreviewed` / `gemini_model_kind_mismatch`.
  - `editor.gemini.output_resolution: StrictInt`, valid iff in the model's `supported_output_resolutions` (today 1024 in every profile).
  - Evidence binding: the model id already enters Gemini capability identity (`correction_production.py:1400-1405`); a changed model needs fresh concurrency/reference evidence. Price: the Gemini ledger counts calls, no USD table exists (Q-U5).

### 6. (g) Budget-route backend set (Q6)

- **Evidence (code).** `correction_production.py:1414-1496`: per-backend evidence loaders (`load_flux_route_binding`, `load_qwen21_route_binding`, SDXL `_load_editor_capabilities`, external) and expected backend ids; prompt-budget routes are derived from route config (`prompt_projection`, `model_variant`, `:309-349`), not from a backend list. Which backends run is a profile choice (`candidate_policy.ordered_service_ids`/`fallback_service_ids`, `config.py:5601-5640`); decision 313(3) (no Qwen-Image) is met by leaving that route out.
- **Decision:** no profile field (a backend without an adapter cannot be configured into existence). Refactor to `EDITOR_BACKEND_ADAPTERS: Mapping[str, EditorBackendAdapter]` (capability loader, expected backend id, prompt counter/budget factory, references rule); literal class protocol-bound ("implemented adapters"). Unknown backend -> `editor_backend_adapter_missing`. **Defect found (reasoned):** `getattr(selected, "backend", "sdxl_inpainting")` (`:1414`) and the `elif backend not in {...}` SDXL branch (`:1471`) give an absent or unknown backend the SDXL path (it then fails on model id, but with a misleading reason); the registry requires an explicit backend.
- **Placement fallback:** already configurable, `automatic_add.placement_fallback: primary_only | replan` (`config.py:5372-5377`, decision 287a); R3-EXPLICIT-CONFIG removes its `exclude_if` hidden default. F4 child placement runs the route its approved record binds (`config.py:5606-5610`): safety-bound (approved scope is bound to a route; another route needs re-approval).

### 7. Out of scope / coordination

- `CorrectionCloudBudgetSettings`, Gemini call limits/ceilings, `gemini_planner_logical_call_limit le=12`, `max_calls_per_run le=5`: R3-DAY-CEILING (314(1)).
- `SegmentationSettings`/`ExecutionSettings` explicit-profile gates: R3-EXPLICIT-CONFIG (in progress; keeps the three warm-pool keys as invariants). Phase 2 here starts after it merges and rebases on it.
- Generation widening permissions (report B #29, `config.py:6364, 7130`): not trivial (pose/layout/global-edit/partial results change what may pass); separate task after a user decision (Q-U6).
- Gemini `transport_retries: Literal[0]` (`config.py:1726, 3979`): same "no hidden paid calls" class as (f); kept, classified safety-bound (Q-U7).

### 8. Fail-closed invariants (attempt-1 tests)

I1 no placement plan with > 1 closed-grammar group passes. W1 a warm worker never survives an error, timeout, cancel, close or teardown. W2 warm residency never holds a `host_lease`. W3 release is proven by process exit + lease release only. W4 every budget overrun is visible. O1 `advisory` never turns a mandatory/untrusted/disagreeing/uncertain result into a pass; O2 the pass record is never `all_automated_checks_passed` when an optional check is unresolved. P1 no cloud planner call without allow_cloud, label, approved and priced model, ledger reservation. P2 the chain is the only order source; legacy switches refused. M1 no model id outside approved ∩ reviewed; M2 a changed model never reuses old evidence. B1 an unknown or absent backend never reaches a route.

### 9. Test plan (CPU, labelled doubles)

1. Config: accept/refuse per field; non-default override tests (warm block values, `advisory`, a two-member chain, a non-default approved Gemini model in a test-only reviewed table); every named refusal above; legacy keys refused by name; all committed profiles load at today's values (sweep).
2. Placement: `max_placements_per_audit: 2` refused with the capability message; 9 refused by the wire bound; I1 runtime path unchanged.
3. Warm pool with a fake adapter factory, fake clock and fake lease (no torch): idle unload at T, reuse before T, no unload while in flight, immediate unload on each failure class, close/teardown, budget overrun -> cold + snapshot flag, host_lease refusal, `ResourceManager` delayed stop/cancel. One opt-in GPU smoke (`tests/CPU_GPU_TEST_PLAN.md`): warm SAM on the user's GPU measures VRAM before load, while warm, after idle unload (nvidia-smi + `mem_get_info`), `not_run` without GPU.
4. Result gate: matrix of every reason x policy; advisory pass record reasons; consumer greps.
5. Planner: chain -> provider sequence on doubles equals today's for every committed profile; refusal rules; attempts sum vs `max_attempts`.
6. Models: table/approved/kind/resolution refusals; identity change invalidates evidence.
7. Backend registry: unknown/absent backend refusal; FLUX/Qwen/SDXL/external dispatch unchanged.
8. Mutants (decision 110, ~10): I1 refusal, warm disarm on new batch, immediate unload on error, host_lease refusal, advisory reason removal, disagreement still blocks, chain cloud-count rule, approved ∩ reviewed check, resolution check, registry unknown-backend.
9. Hypothesis property: for random gate inputs, `advisory` status equals `block` status except when the only review reason is `optional_check_unresolved`.

### 10. Migration and docs

Profiles (`configs/dev.yaml`, `linux-h200.yaml`, `configs/services/*.example.yaml`, the 23 files holding warm-pool keys, every profile with `requirement_planner`, `editor.gemini`, `vlm_diagnostic`, `correction.review`): add `warm_pool: null`, `optional_check_policy: block`, `chain`, `gemini.approved_models`; remove the legacy planner switches. Docs once at acceptance: `docs/gpu-execution.md` (warm pool), `configs/README.md`, `docs/verification.md` (policy), N067 row 7.1, N068 S9/P10, N088 G5 status, README config tables; R-257 row (PM).

### 11. Configuration audit preview (literals in the changed path)

| Literal | Class | Reason |
|---|---|---|
| `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1` | safety-bound | I1 false-pass prevention; capability message names the alternative |
| `MAX_PLACEMENT_GROUPS = 8`, `MAX_PLAN_KINDS = 64`, `PLANNER_ATTEMPT_PROTOCOL_LIMIT = 4`, chain length 2 | protocol-bound | wire/evidence schema size |
| `sdk_max_retries 0`, `max_attempts_per_call 1`, Gemini `transport_retries 0` | safety-bound | no hidden paid calls (314(3)) |
| `GEMINI_REVIEWED_MODELS`, `EDITOR_BACKEND_ADAPTERS` | artifact-/protocol-bound | reviewed adapter identities |
| `host_lease` x warm refusal | safety-bound | one-heavy-model rule, lease semantics |
| every value in sections 2-5 | configurable | profile values, today's numbers |

### 12. Open questions

- **Q-U1 (user):** (a) accept "values > 1 refused as not implemented; multi-kind ADD = `vlm_reading`"? (recommended)
- **Q-U2 (user):** warm pool on the 8 GB laptop where SAM and the editor share the GPU: refuse (recommended, simple, safe) or build lease-contention release (a waiter makes the warm holder unload early)?
- **Q-U3 (user):** `advisory` today changes no production result (every production check is mandatory); still add it (recommended, cheap) and should an optional VIOLATED also be advisory, or only UNVERIFIABLE?
- **Q-U4 (user):** a Gemini or Claude *primary* planner: keep Gemini primary unsupported (recommended)?
- **Q-U5 (user):** Gemini has no USD price table; add one later with a Gemini budget, or approval list only (recommended now)?
- **Q-U6 / Q-U7 (user):** generation widening permissions as a separate task? Gemini zero retries stay fixed like Claude?
- **Q-P1 (PM):** R3-COUNT-ROUTES implements `claude.approved_model_ids`; this task only consumes it. **Q-P2 (PM):** include the local editor warm pool (recommended, same pattern).

### 13. Research evidence

| Question | Source | Finding | Label |
|---|---|---|---|
| VRAM release by `empty_cache` | `torch/cuda/memory.py:217-229`, torch 2.14.0+cu130, transformers 5.17.0 installed | frees only unoccupied cached blocks; no availability increase for PyTorch | doc (docstring) |
| CUDA context after unload | none read | persists until process exit | assumption (phase 2 cites or measures) |
| Gemini ids pinned | code lines in section 5; notes N010, N045, N067 | `gemini-3.1-flash-lite`, `gemini-3.1-flash-lite-image`, revision `-hosted`, google-genai 2.23.0 | code |
| Flash Lite Image resolutions | R3-EXPLICIT-CONFIG research Q1 (Google image-generation doc) | 1K only | secondary, not re-fetched (no network) |
| RSS/memory APIs per OS | none read | `GetProcessMemoryInfo`, `/proc/self/statm`, `memory_reserved`, `mem_get_info` | assumption |

Handoff: design revision 1, design only. Current status: Design written. Done: evidence re-verified, sections 0-13. Next agent: Gemini pre-mortem (sections 2-5 high-risk), user answers Q-U1..U7, PM Q-P1/P2, then phase 2 after R3-EXPLICIT-CONFIG merges. Do not repeat: the file:line verification above. `not_run`: all tests (design phase).
