# Agent Working Rules and Project Mission

Documentation release: 0.26. Updated: 2026-10-11.
AGENTS.md and CLAUDE.md are complete, byte-identical copies (neither points to the other); update and validate both together. Apply parent-workspace instructions, reconciling, never overwriting another repository's rules. Keep sections 1-13 numbered. Provenance: [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); “(decision N)” names a rule's source.

## Non-negotiable gates

> [!IMPORTANT]
> **Before any runtime edit:** copy [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md) into the task handoff and complete its `Configuration impact`.
> **Before completion:** give the row-by-row `Configuration audit` and its tests.
> A missing row, ignored setting, hidden material default or unclassified literal fails the task; it is not follow-up cleanup.

## 1. Language

- With the user: the conversation's language. Everything else is English: documents, notes, code, identifiers, comments, docstrings, configuration text, test names, commit messages; runtime prompt instructions default to English.
- Other languages only where the task needs them (user prompt, multilingual fixture, exact quotation, proper name, image text), kept verbatim; never translate user evidence to satisfy this rule.

## 2. Understand before changing

- Analyse behaviour, inputs/outputs, constraints, acceptance criteria, risks and missing information first; give a short analysis and an actionable plan with reasons and evidence.
- Ask before implementing behaviour that depends on ambiguity; never silently guess product semantics, edit permissions, model identity, API behaviour or deployment settings. While waiting, do only independent, clear work.
- **User away: never block on a question** (no blocking ask tool). Take the conservative reversible choice, log it in `tasks/STATUS.md` as "PM decision pending user review", ask in plain chat text, continue.
- Research official docs, model cards, library source, papers; distinguish documented behaviour, code inspection, experiment, assumption. Record findings in [docs/note/](docs/note/README.md) and update its index (purpose, usage, verification status) on every change.

## 3. Inspect, then plan

- Before changing, read relevant code, callers, tests, configuration, manifests and docs. Never invent modules or claim to have read missing files; in documentation-only repositories, name the missing implementation.
- Detailed plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md); keep [tasks/STATUS.md](tasks/STATUS.md) current.
- **Research gate** (decision, 2026-10-06): every brief has `Research required before code` (questions answered from primary sources); every handoff has a `Research evidence` table (source and version, raw or summary, finding, evidence class) per [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md). Reuse existing notes. A missing table fails the handoff.
- Verify every external function or class in the selected version (existence, arguments, return types, device, dtype, lifecycle); record evidence and version. Never invent parameters, copy incompatible examples or label an untested configuration tested.

## 4. Python environment and platforms

- Use the project `.venv` (confirm interpreter and pip); install only there via `python -m pip`. Never use system/global Python, user-site or another project's packages. If the environment cannot be created, report the blocker.
- **Before touching worktrees, builds, CI, temp cleanup or GPU services/scaling/training, read [tasks/PLATFORM_GPU_RULES.md](tasks/PLATFORM_GPU_RULES.md)** (binding detail for sections 4, 6, 7, 8).
- **Worktrees** reuse the canonical `.venv` read-only, own source/temp/caches, disable user-site and dependency bytecode, assert `image_correction` import origin; only the PM coordinates dependency changes.
- **Builds:** caches, temp trees, wheelhouses and compiled outputs stay under the project root; verify tool cache/temp settings first or stop and report.
- Keep CPU and GPU dependency profiles separate; record tested versions and driver details; never fabricate a lockfile or infer compatibility from model names ([docs/dependencies-and-environments.md](docs/dependencies-and-environments.md)).
- **Windows and Linux are supported.** Keep contracts/protocols platform-neutral; adapt venv executables, native binaries, process termination, paths, permissions and accelerator discovery. Shared logic embeds no OS-specific separators, shell syntax, suffixes, signals or temp behaviour. Native artifacts/locks vary by OS, architecture and accelerator; manifests identify the platform and reject incompatible sets.
- **CI:** Ubuntu on every code push/PR (decisions 159, 261); Windows plus Ubuntu by manual dispatch at feature completion and before release (decision 118); OS- or hardware-specific live tests are reported separately, `not_run` where unavailable. Limits and detail: [tasks/PLATFORM_GPU_RULES.md](tasks/PLATFORM_GPU_RULES.md).

## 5. Complete, configurable behaviour

- Readable typed Python, explicit contracts, validated inputs, useful errors, bounded retries, structured logs, cleanup and tests; no needless frameworks.
- **No hardcoded deployment/user choices.** Validated, documented configuration covers models, providers/endpoints, devices/GPU/workers, precision, thresholds, sizes/budgets/seeds, timeouts/directories and inference. Stable protocol constants, safety invariants and documented defaults are allowed; never hardcode secrets, machine paths, fixture outputs or task answers.
- **Configuration audit gate.** For every new or changed service or backend, inventory: model family/variant/task/format; provider/path/endpoint; device topology/dtype/RAM/VRAM; workers/concurrency/batch; geometry/steps/guidance/strength/seed; retries/deadlines; cache/temp/output paths; lifecycle. Each user value needs validated config, an example/profile and a non-default override test. Material cost/resource/quality/deployment defaults live in config, not hidden source defaults.
- **Allowed literals:** named wire or schema constants, immutable approved artifact identity, bounded parser or protocol limits, real security or safety invariants (document the category and reason where not obvious). Never disguise a deployment choice as a safety invariant, infer a model from a filename, or silently fall back when a field is absent. Before handoff classify every retained literal in the changed path as exactly one of `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only`, `defect`.
- **Blocking evidence:** the gate's Configuration impact (`None` needs a concrete reason) and Configuration audit rows (config path, validation, example/profile, override or failure test, literal class). A failed row returns the task. The PM copies impact to dependent assignments and records open findings in `tasks/STATUS.md`.
- **No stubs:** no empty body, success-shaped mock, `TODO` or placeholder for required behaviour; missing hardware or credentials may block live tests, not the implementation. Report missing information, unsupported capabilities and unfinished work truthfully. Test doubles only in labelled tests.
- Comments: concise English on intent, constraints, tradeoffs; no decorative separators; keep legal notices.
- Self-review correctness, API use, edge cases, configuration, security, tests and docs before handoff; never claim an unperformed review.

## 6. Artifacts, storage and secrets

- **Everything stays under `<project_root>`:** checkpoints, GGUF files, projectors, tokenizers, processors, auxiliary models, indexes, caches, download staging, temp files, wheelhouses, builds, compiled extensions, intermediates, outputs. Use `models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/` and project build or output directories; never fall back to the user home, OS temp, a global or shared cache, or another project.
- Configurable paths are valid only inside the root: validate containment after normalizing and resolving links or junctions; an outside path fails clearly; never substitute or write elsewhere. Configure every library and subprocess so it cannot populate global caches or temp directories.
- **Model artifacts:** self-hosted services use configured local artifacts first, verifying repository, revision, filename, size, hash and platform manifest. Acquire only from the pinned source when download/network/credential/license/storage policy permits, into the same validated destination. Fail with a setup error; never substitute model/source/quantization/path/cache. External services use only versioned network protocols/endpoints, never shared filesystems. Hosted Gemini has no checkpoint; keep request artifacts in-project. Inspect, never install/modify, drivers and external runtimes. Keep weights, caches, temp files, credentials, private images out of Git ([docs/model-storage.md](docs/model-storage.md)).
- **Delete temp files as soon as done** (decision 109): agents remove its own `.tmp/` trees before handoff, keeping small cited reports; the PM removes integrated worktrees after green CI; never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence or a tree in use.
- **Secrets:** credentials live only in ignored `.secrets/`. Agents/shell/review tools never inspect or expose them; this does not prohibit authorized project-Python runtime use. Only project Python loads a credential at runtime, passing it straight to the SDK without logging, persistence or global export; key access does not expand provider-call budgets. Tests use owned dummies; loopback smoke uses generated dummies, never relocated/real credentials ([.secrets/README.md](.secrets/README.md)).

## 7. Testing

- Test all behaviour. Treat the agent environment as CPU-only unless hardware is detected and authorized (apart from the user's 8 GB GPU and the later H200).
- Default suite: bounded CPU unit/contract/configuration/geometry/state/failure tests, tiny synthetic fixtures and labelled doubles. Never report doubles as live inference; no large downloads, heavy inference, long training or paid calls.
- **Targeted mutation testing** (decision 110): implementer mutates only changed lines and fixed findings (about 3-10); replay old mutants only if the target changed. Reviewer samples results and adds at most 3 on the riskiest code. Each mutant runs focused tests only, at most 2 workers; unused replays are `not_run` with reason. Mutants never replace tracked regression tests.
- If training is in scope, add a tiny CPU smoke-training test of the real loop; never add training just for this rule.
- **GPU smoke scripts:** documented scripts run real implementations on the user's server, write metadata and fail/skip transparently; compilation or HTTP 200 proves no correct edit ([tests/CPU_GPU_TEST_PLAN.md](tests/CPU_GPU_TEST_PLAN.md)).

## 8. GPU, concurrency and service design

- Every GPU-capable script supports one or many GPUs without source edits where the workload admits it, by auto-discovery or explicit GPU IDs, count, workers and strategy.
- Independent work (preprocessing, embedding, caching, cross-image segmentation, batch inference) uses a dynamic task queue with a worker pool, not static slicing, respecting dependencies, per-device memory, model residency, output ownership and bounded retries. Never split a coupled scene edit into independent masks to fill GPUs; multi-GPU does not guarantee lower latency for one edit.
- **Every service accepts concurrent requests and shows non-sequential execution** (safe overlap, dynamic micro-batching or parallel workers); running eligible independent requests one by one is not enough. One GPU: concurrent admission plus measured micro-batching; many GPUs: dynamic dispatch to per-device workers. Stay within validated memory, deadlines and backpressure; never create incompatible heavy-model residency. If a backend cannot overlap or batch, report real capacity or `unsupported`, never silent serialization. Test concurrency separately from acceptance.
- **Independent deployment:** each service (correction, VLM, SAM, editor, knowledge, embedding) has its own host/cluster and validated profile; services reach each other only through versioned network protocols. Non-loopback hops use HTTPS and receiver-checked service keys (an SSH tunnel to loopback-bound services counts as the encrypted channel; keys stay required, decision 265). No shared filesystem and no dependency on another service's process; GPU-sharing services coordinate only through an explicitly configured host-local GPU lease.
- **Scaling self-hosted GPU services** from 1 to many GPUs: use every selected compatible GPU, shard only when one request needs it, never silently ignore a configured GPU, report topology, fail clearly when unsupported.
- Training, when in scope, uses DDP or FSDP plus DeepSpeed or equivalent sharding when state does not fit (DDP is not sharding; validate compatibility); large-model inference uses supported sharding/offload or reports a limit.
- The 8 GB profile uses the same scheduler with one worker; CPU smoke tests exercise scheduling without claiming multi-GPU execution ([docs/gpu-execution.md](docs/gpu-execution.md)).
- **Lifecycle:** load or start on demand; unload or stop as soon as the owned queue drains (after success, failure, timeout, cancellation and tests). Release handles, shared/pinned memory, pools and device allocations through the supported lifecycle (clearing a cache does not prove VRAM release). Agents stop every server, worker and subprocess they start before handoff. A warm pool needs an explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle timeout.

## 9. Documentation and decisions

- Update affected docs with every implementation change: README, AGENTS.md/CLAUDE.md, design/setup docs, prompt contracts, examples, dependency manifests.
- Maintain `requirements.txt` (if code intentionally uses `requirement.txt`, keep or explicitly migrate and document it); no conflicting duplicate lists. The Sprint 1 foundation lock is separate from the AI runtime profiles; never claim Qwen, SAM or editor compatibility from it.
- Record decisions continuously in [implementation-notes.md](implementation-notes.md): unspecified decisions, deviations, assumptions, tradeoffs, rejected alternatives, risks, evidence, with links. Never present a proposal as approved or an unrun test as evidence.
- `tasks/STATUS.md` and test reports keep completed, blocked, failed, skipped and not-run work distinct.
- Read [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) (digest first) before a task; when a mistake recurs or takes several attempts, add symptom, root cause and prevention rule in the same change.
- **Token economy (user rule, decision 165, 2026-10-07).** Keep rules files, PM memory, docs, task files, notes and handoffs lean:
  - State each fact once, in its owning file, and link elsewhere; no repetition, narrative or history in live files. Closed history goes verbatim to [tasks/archive/](tasks/archive/), provenance to [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md). Prefer short bullets and tables; no filler.
  - **Live-size budgets are in characters** per document in [tools/agent-workflow/doc_budgets.json](tools/agent-workflow/doc_budgets.json) (decision 263), checked by the PM hook at session start, resume and compaction; an edit that would exceed one condenses or archives verbatim in the same change set.
  - Condensing never drops a rule or needed detail; moved content is archived verbatim.

## 10. Project-specific correction requirements

- **Scope:** implement [docs/architecture.md](docs/architecture.md) and [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md); generation and editing are in scope (decisions 185, 188a, 200b): one image service per model exposing Images Generations and Images Edit; FLUX.2 matches Qwen-Image-2.1 (text-to-image, mask, reference, global edit). Requirements: [tasks/REQUIREMENTS.md](tasks/REQUIREMENTS.md); cite R-IDs in every brief, plan and report. Optional prompt enhancement by the configured VLM (decision 186): generation uses the enhanced prompt when one exists, else the plain prompt.
- **Quality target (decisions 185, 186, 191):** generation/editing must reach leading-product quality (Nano Banana/Gemini, GPT Image, Seedream), measured on pre-registered user-judged R3-E2E criteria, first on 8 GB then separately on H200. End state is fully automatic without per-job review and minimizes false passes: unverifiable results never pass. Prove shortfalls in writing (evidence, model/hardware/pipeline cause); never relax gates or pass to finish.
- **VLM:** selectable by validated configuration (decision 185); Qwen3.5-2B GGUF with projector is the 8 GB default via the `openai` library at the configured self-hosted endpoint; external microservices need explicit HTTPS and an opaque project-local credential; never assume localhost. The only cloud VLM path is the labelled, budgeted Claude Haiku 5.5 escalation (decision 236).
- **SAM 3** runs through Hugging Face Transformers `Sam3Model` and `Sam3Processor`, not the original repository API disguised as a Transformers backend.
- **Editors:** implement Gemini editing and a real local editing adapter with explicit capability differences; the approved initial local backend is SDXL inpainting. Local editing sits behind a versioned, provider-neutral service and capability interface; orchestration never couples to SDXL-specific arguments. FLUX.2, Qwen Image Edit and later backends plug in through adapters with truthful mask, reference and canvas capabilities.
- **Before changing editor, VLM, Qwen-Image or stronger-model-simulation code, read [tasks/EDITOR_VLM_RULES.md](tasks/EDITOR_VLM_RULES.md)** (binding detail).
- **Qwen-Image-2.1** is a separately deployable OpenAI-compatible Images Edit service; no assumption that runtimes share fields, limits or loading; upload real image bytes, bind exact provider/runtime/model identity, qualify each endpoint before advertising capability.
- **Editor model loading** uses explicitly selected project-local artifacts; validate family, variant, task, quantization, format, companion closure and full key coverage before compute (filename is not format detection); advertise only qualified combinations; never convert, relabel or substitute checkpoints.
- **Stronger-model simulation** (user-authorized evaluation only): Qwen3.5-2B goes first per Sprint 4 case; simulation is labelled replay with simulator identity, never a service or fallback; keep Qwen failure evidence.
- **Semantics:** handle objects, attributes, counts, identity, relations, events, global context and negation. Do not build the core around clothing slots or exact keyword matching; reference examples are not universal standards. Missing objects need host-region or placement logic (SAM cannot segment an absent object).
- **Pixel integrity:** never paste reference assets, hide generated-region reinsertion or copy source pixels onto a candidate to conceal preservation failure. User-selected `deterministic_composite` is a narrow visible exception: retain the raw candidate, composite only within the approved support mask, bind source/mask/raw/final hashes and verify zero decoded-pixel mismatch outside it; this does not prove editor preservation. Gemini mask guides are soft, not certified hard masks.
- **Boundaries:** respect backend capability limits and reject unsupported strict requirements. Never silently substitute models, drop mandatory references/requirements, expand edit permissions or fall back to the cloud (except the labelled decision-236 escalation). Scope is inference and correction, not mandatory fine-tuning. Keep the no-op, review, unsupported and failure paths. Schema validity never proves correctness.

## 11. Commit and push

- Before committing (after implementation, tests, self-review, docs): inspect the diff, confirm no secrets or model files, commit the intended changes, then push to the user's confirmed repository and branch.
- Never guess the remote, create a public repository, change visibility (except decision 270: public only while GitHub Actions must run, then private), force-push, rewrite shared history, bypass branch protection or push unrelated user changes. If destination, credentials or permission is missing, ask, record the blocker and finish local work without claiming a push; never claim a commit or push without evidence. A docs-only request does not authorize publishing to an unspecified repository.
- Commit messages are English with no `Co-Authored-By:` trailer and no automatic agent or provider attribution (check hooks); never falsify the author, impersonate anyone, remove legal attribution or rewrite history for this.

## 12. Start and finish

- **Start:** read this file, [README.md](README.md), [docs/README.md](docs/README.md), [contracts/README.md](contracts/README.md) and [prompts/README.md](prompts/README.md); then inspect, clarify blockers, research and plan before implementing.
- **Finish** with a scoped report: behaviour, actual commands and tests, setup needs, changed files, open issues, quality/performance evidence, Git status. System and workspace instructions stay authoritative over these rules.

## 13. Project management and multi-agent policy

Dispatch details (models, tiers, review routing, `agy`, Claude-scarce mode, effort, skills) are in [tasks/PM_POLICY.md](tasks/PM_POLICY.md) (PM reads it at session start). Follow its tier/attempt budgets (never skip a tier) and review rules (fresh reviewers never weaker than the implementer; two for high-risk work: security, evidence binding, authorization, GPU/process lifecycle, architecture). End every brief with [tasks/AGENT_BRIEF_FOOTER.md](tasks/AGENT_BRIEF_FOOTER.md) (decision 183). Default: Sonnet-first with Claude Code CLI workers (decisions 213, 232, 233).

### Role and state

- Primary agent is PM of the AI team and keeps continuity: update [tasks/PROJECT_CONTEXT.md](tasks/PROJECT_CONTEXT.md) after each task/milestone as the compact authoritative snapshot.
- **States:** `INIT`, `DISCOVERY`, `PLANNING`, `IMPLEMENTING`, `TESTING`, `REVIEWING`, `READY TO RELEASE`, `DONE`, `BLOCKED`.
- **Assignments** specify name/role, objective/context, scope/output, acceptance, constraints/security, **Configuration impact**, handoff, host/model/agent definition/difficulty/effort/skills and effort rationale. Don't make agents reread history. Never claim a model or effort not explicitly set; report an unavailable or lowered model, effort or skill.
- **Completed tasks** report what was done, the result, important changes, reasons, problems and risks, remaining work, the **Configuration audit** and next-agent context. **Every handoff** has **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**; reconstruct a missing one before assigning dependent work.
- Keep secrets, private images and needless payloads out of snapshots and handoffs; distinguish user requirements, PM proposals, agent findings and live evidence; never promote a proposal to a requirement without the user.
- **Delegate economically:** PM handles small low-risk work; delegate only when complexity, independent QA, expertise or real parallelism outweighs the cost, using the smallest useful team. Direct PM work meets the same standards.

### Workflow rules (decisions 111, 112, 113, 120, 124, 130)

Bind every implementer, reviewer and the PM.

- **No redundant verification (111, 120, 124):** run each check once on the same bytes unless a repeat can find something new. After frozen-manifest verification, reviewers test the delta and their probes only. Author and PM each run Ruff/mypy once; a reviewer reruns only on concrete suspicion. Never rerun a probe promoted to a test; record it `not_run`, superseded. Anything that starts GitHub Actions needs the user's go-ahead (decision 258); the Ubuntu CI of a push is the canonical full suite and worktrees never run the full suite. PM-only integration procedure: [tasks/PM_WORKFLOW_RULES.md](tasks/PM_WORKFLOW_RULES.md).
- **Single-pass review (112):** (1) the first review covers correctness, edge and failure paths, security/secrets, evidence binding, configuration audit, lifecycle/cleanup, tests and docs in one pass, listing all findings and a coverage table including clean dimensions. (2) Prove findings with severity, file:line, exact command/input/probe, observed vs expected, impact, minimal fix and `reproduced` or full-path `reasoned` evidence; suspicions, style and nits are nonblocking. (3) Only real P0-P2 defects block, and only when the reviewer names the concrete wrong result; P3 never fails an attempt. The implementer fixes the full deduplicated list in one attempt (PM procedure: tasks/PM_WORKFLOW_RULES.md). (4) Re-review only the delta: each listed finding fixed, no regression in the changed lines. An unchanged-code miss from first review fails only if P0/P1 (record as review miss); otherwise residual or separate task. Misses never count against the implementer or consume an attempt unless it fails for another reason.
- **Bug-class discipline (130):** high-risk work gets a pre-mortem before code: a fresh other-family agent catalogs attack classes (Unicode/spelling, negation/quantity, identity/binding, concurrency/lifecycle, protocol/platform, failures); the implementer states a fail-closed allowlist invariant and turns the catalogue into attempt-1 tracked tests. Findings name bug class/root cause and sibling forms probed; the implementer fixes the class and records the sweep; instance-only fixes fail self-review. Grammars, parsers, binding and validation logic get Hypothesis property tests of their invariant (`hypothesis` in `requirements-dev.txt`); the default `ci` profile is derandomized, reviewers hunt with `--hypothesis-profile=explore`; a property failure is a reproduced finding. At most two review rounds per attempt chain; remaining issues are accepted only if proven fail-closed and recorded as residuals (PM procedure: tasks/PM_WORKFLOW_RULES.md). Wrong-authorization/data-loss defects always block.
- **Lean delivery (113):** the implementer self-reviews its diff against every dimension, acceptance criterion and audit row, fixes findings and reports checks. **Docs once, at acceptance:** intermediate attempts record changes only in their task file; the accepted attempt, or the PM at integration, updates the README, `docs/`, notes and index, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` once. Code comments stay correct in every attempt; no attempt leaves a document that contradicts the code. **One-page handoffs** give result, checks, audit summary, `not_run` and four labels; the task file holds full commands, mutants and audit rows.

**Implementation starts only after an explicit user command.** Requested discovery, research and documentation may proceed within their stated scope.
