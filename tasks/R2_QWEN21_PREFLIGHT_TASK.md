# R2 Qwen-Image-2.1 early exact prompt preflight

## Task brief

- **Task name:** P3 Qwen-Image prompt/position checks before one-shot authorization; Sol Attempt 1.
- **Responsible role:** Developer/AI Engineer; PM owns contract decisions and integration, fresh independent QA follows.
- **Task difficulty and assigned model:** Hard, GPT-6 Sol (`gpt-6-sol`).
- **Reasoning effort and reason:** High; prompt text, real image geometry, evidence identity and authorization must agree across client/listener boundaries.
- **Preloaded skills:** No relevant named project skills are exposed in Codex; follow AGENTS.md, LESSONS_LEARNED.md and the explicit template/audit gates here.
- **Objective:** Prevent a deterministic Qwen prompt/position refusal from first occurring after correction has issued or consumed reviewed authorization, without changing editing semantics or weakening existing guards.
- **Current status:** FLUX baseline `ec1e31c08841fbed0fccd9d377f4ced824669415` is committed and pushed to `origin/main`; independent QA accepted it; 5,055 Windows tests passed with 87.64% coverage. Live reports remain stale. User approved Qwen preflight in this same batch before combined GPU qualification.
- **What was already done:** PM traced managed Qwen's exact CPU tokenizer/template/position algorithm, source/reference transforms and current missing correction-side contract; read N033 and installed pinned source. See N047 for current pins and design evidence; N033's original WeeLLM pin is historical.
- **Scope and affected files:** New CPU-only Qwen prompt contract/counter modules as needed; existing `qwen21_editor.py`, configuration/resolution and external Images Edit composition, correction review/register/import/predispatch, editor capability/listener advertisement and qualification/evidence consumers, affected tests and explicit example/evaluation profiles. Update exact import-closure inventories, N047/index, docs/editors/contracts and this task audit. Do not change VLM planner, SAM, rights/review registry semantics, held-out data, inference model components, dependency pins or unrelated services.
- **Expected output:** A coherent reviewed patch/commit in the assigned implementation worktree, complete configuration audit, focused/full validation split, mutation proofs, exact stale-evidence inventory, six-section result and four-part handoff. No agent merge/push; PM integrates after independent acceptance. PM supplies the branch/checkout before runtime edits.
- **Acceptance criteria:** Required behavior and test matrix below; all operational choices mapped to validated settings/profiles with override/failure evidence. Independent QA READY plus PM canonical full gates before live qualification.
- **Constraints and security cautions:** Shared canonical `.venv` read-only by user choice; isolated source/temp/cache/output per worktree. Explicit `PYTHONPATH`, disabled user packages/dependency bytecode writes, asserted module/mutation import origin. No installs, external network, GPU, cloud, secrets, weights duplication, historical evidence rewriting or authorization reuse. Only approved small processor metadata/tokenizer inputs may be copied by PM. No silent download, fallback, truncation, reference omission or permissive estimate.
- **What must not be repeated:** Do not apply FLUX's 512 limit to Qwen, count only the user text when image positions matter, use generic chat rendering instead of the pinned raw template, infer runtime semantics from a model name, or treat managed evidence as external qualification.

## PM-owned design decisions

1. Reuse/factor the existing exact CPU tokenizer, reserved-token validation, condition-dimension and position-budget algorithm. Correction must not import torch/Transformers or load weights. Listener admission and client preflight must consume the same algorithm and exact pinned tokenizer identity. Keep tokenizer initialization bounded and safe for concurrent callers; do not change service micro-batching or lifecycle policy.
2. Preserve `edit_instruction_v06` for Qwen; do not introduce a compact prompt or change mandatory requirement/preservation wording. Before review, compile the same text the final request uses, with accepted frozen destination references only. Selected-route registration/import repeat the check; predispatch and listener remain defense-in-depth. Refusal must occur before registry/provider side effects at their respective boundary.
3. Check the existing character cap, configured Qwen prompt-token cap, reserved controls and complete position budget. Use verified source/reference dimensions in exact condition order, including existing `sent_geometry` downscale behavior from the route's preservation strategy. Do not execute SAM or create a fake mask to calculate a text/geometry budget. If exact preflight inputs are unavailable, return a precise setup/review/unsupported result, not a guessed count.
4. Add an explicit validated `qwen_prompt_contract` descriptor to Qwen route/listener/evidence paths. It binds approved processor repository/revision/manifest and exact required processor file identities, the pinned prompt/position algorithm revision, `max_prompt_tokens` and `condition_resolution`. Reuse `prompt_tokenizer_path` with model-specific verification. Managed contract values must match managed backend settings. No operational default for omitted Qwen fields; all affected profiles must declare values explicitly. Non-Qwen routes must not claim this descriptor.
5. Introduce `openai_images_edit_probe_v6` for Qwen's new evidence contract. Keep existing FLUX v5 and non-Qwen v4 semantics intact; old Qwen v4 cannot authorize the new guarded route. Preserve application wire 0.5/0.6 and standard Images Edit payloads. If source inspection exposes an incompatibility with this bounded revision design, return evidence and alternatives to PM before changing it.
6. Support managed and external route composition through the same preflight interface, but only for a budget algorithm/runtime/model mapping actually implemented and qualified. An external endpoint without matching evidence fails clearly; do not claim SGLang/vLLM equivalence or require an undocumented private endpoint. No external live deployment is available in this task. This task does not grant new reference capability or change WP8's existing Qwen-reference restriction.
7. Keep all earlier FLUX character/token and authorization guards. Generic helper factoring is allowed only when it reduces duplication without widening public authority or changing failure semantics; no large service rewrite. Report any extra source/settings impact to PM before implementing it.

### Implementation clarification: unqualified external example

PM confirmed during Attempt 1 that `configs/external-sglang-qwen-image-2-1.example.yaml` must remain explicitly noncomposable when the external runtime's exact prompt/position algorithm is unverified. Declare the absent contract explicitly and explain the setup requirement; add a precise expected-refusal test and update the example inventory. Do not assert the managed WeeLLM algorithm for SGLang or weaken Qwen validation merely to load the template. The existing short runtime-revision placeholder and `production_qualification: none` were already unqualified. This implements design decisions 5–6, not a new external capability or live qualification.

### Configuration impact

| Affected value/behavior | Source of truth / validation | Profiles and required non-default/failure evidence |
|---|---|---|
| Qwen instruction token cap | Existing managed `qwen_image.max_prompt_tokens`; new explicit Qwen route/listener/evidence descriptor must agree | Dev/example Qwen routes and matching listener; lower non-default cap, exact equality, one-token overflow, route/listener mismatch |
| Condition resolution / full position budget | Existing managed `qwen_image.condition_resolution`; descriptor, strict supported bounds/multiple; 8192 positions, VAE scale 16 and geometry multiple 32 remain pinned artifact properties | Existing 1024 profile plus supported non-default resolution; frame 8191/8192 boundary and multiple actual image geometries; do not make model properties overrideable |
| Client tokenizer path and approved identity | Existing `prompt_tokenizer_path`, extended Qwen-aware resolution; new descriptor and exact official processor manifest | Explicit project-local Qwen processor path; missing/changed/extra/symlink escape/identity mismatch; no acquisition fallback |
| Prompt projection and character ceiling | Existing `prompt_projection=edit_instruction_v06` and `max_prompt_characters` | Qwen managed/external examples; non-default character equality/overflow, exact A/B text and literal/control-token cases |
| Effective source/reference geometry | Existing preservation `max_resolution`, source size multiple and current reference rules, reused without changing their semantics | Non-default downscale and rounding refusal, ordered multiple conditions, no source/reference loss; unqualified references remain unsupported |
| Evidence/provider/runtime binding | Existing model/provider/runtime identity and qualification paths/digests, new Qwen v6 descriptor | Explicit profiles and qualifier inputs; missing/old/v4/wrong-family/runtime/template/limit contract refusals; no old-evidence rewrite |
| Counter concurrency / residency | Existing service request/batch/worker/lifecycle settings remain unchanged; initialization may use an internal synchronization primitive | Simultaneous independent requests, bounded load-once behavior, failure/cancellation safety, no GPU import or retained worker process |

No selected model/quantization/component, endpoint, device/GPU topology, RAM/VRAM envelope, batch/worker limit, image generation size/steps/guidance/seed, retry/deadline, cache/temp/output directory or service lifecycle policy change is authorized. These existing values must be inventoried as unchanged in the final audit. An unavoidable impact needs an amended brief and PM decision before editing it.

## Test and implementation gates

- Read N047 and verify accepted arguments/return types of any new library call against the installed pinned source. Prefer the already used `tokenizers` calls and project helpers. Record new findings rather than inferring behavior.
- Add deterministic unit/integration regressions for review creation and both selected registration/import paths; assert no authorization is persisted for an unfit selected Qwen route and no provider call occurs at B. Cover a fitting alternative route without granting an unfit selected route.
- Use real approved tokenizer files for Unicode, tags/JSON/XML-derived literal text, empty/control-token cases, exact cap boundaries, multiple condition images and position budgets. Label fake counters. Prove shared client/listener parity, including configured downscale/no-downscale and concurrent first use.
- Test every descriptor field omission/mismatch and every new operational field override. Preserve stale authorization refusal, reviewed-plan/source/rights provenance and fail-closed missing artifacts. Do not weaken a threshold to make tests pass.
- Copied-source mutations must kill removal of early/register-import/predispatch guards, contract identity comparison and geometry/position accounting, with exact import origins asserted. Keep source untouched by mutants.
- Maintain explicit profiles and table-driven fixtures; do not mechanically replace all Qwen labels or silently edit historical local run profiles/evidence. Enumerate affected ignored profiles for PM to stage freshly under `configs/evaluation/` after source acceptance.
- Author runs focused tests, scoped/full static and exact closure tests; independent QA reviews the frozen candidate in another checkout. PM runs the canonical full suite/coverage after integration. No GPU run until Qwen and other known hash-affecting work are accepted and the stale inventory is rebuilt.

## Completion report and Configuration audit

Pending assignment. Before handoff, provide: work completed; actual results/commands; changed paths/commit; reasons; risks/not_run/remaining work; source/evidence invalidation. Include the required row-by-row table with value/behavior, configuration path, validation, example/profile, non-default override or failure test, and exactly one retained-literal classification. Missing rows or evidence block completion.

## Handoff

- **Current status:** Approved P3 objective; PM has prepared the concrete design and configuration impact. Implementation starts only in the assigned branch after baseline delivery.
- **What was already done:** FLUX accepted/delivered; Qwen's existing algorithm and real image-transform path inspected; user chose shared read-only dependencies.
- **What the next agent must do:** Implement this bounded preflight/evidence contract, test and audit it, then submit exact candidate identity for fresh independent QA.
- **What must not be repeated:** No source mixing, hidden defaults, guessed tokenizer/runtime equivalence, cloud/model calls, source-pixel reinsertion, stale evidence reuse or premature visual/release claim.
