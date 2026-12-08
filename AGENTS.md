# Agent Working Rules and Project Mission

Documentation release: 0.33. Updated: 2026-10-29.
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
- Ask before implementing behaviour that depends on ambiguity; never silently guess product semantics, edit permissions, model identity, API behaviour or deployment settings; meanwhile do only independent, clear work.
- **Step 0 (decisions 336, 878):** only a large task (new feature, architecture or contract change) stops after the [template](tasks/AGENT_TASK_TEMPLATE.md)'s Step 0 until its plan is read ([who reads it](tasks/PM_WORKFLOW_RULES.md)); every other task writes a short plan with a checkable finish line in its task file and continues in the same turn.
- **User away: never block on a question** (no blocking ask tool). Take the conservative reversible choice, log it in `tasks/STATUS.md` as "PM decision pending user review", ask in plain chat text, continue. The one exception (decision 336): a plan the user must read; only that task waits.
- Research official docs, model cards, library source, papers; distinguish documented behaviour, code inspection, experiment, assumption. Record findings in [docs/note/](docs/note/README.md) and update its index (purpose, usage, verification status) on every change.

## 3. Inspect, then plan

- Before changing, read relevant code, callers, tests, configuration, manifests and docs. Never invent modules or claim to have read missing files; in documentation-only repositories, name the missing implementation.
- Plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md); keep [tasks/STATUS.md](tasks/STATUS.md) current.
- **Research gate** (2026-10-06): every brief has `Research required before code` (questions answered from primary sources); every handoff has a `Research evidence` table per [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md); reuse existing notes. A missing table fails the handoff.
- Verify every external function or class in the selected version (existence, arguments, return types, device, dtype, lifecycle); record evidence and version; never invent parameters, copy incompatible examples or label an untested configuration tested.

## 4. Python environment and platforms

- Use the project `.venv` (confirm interpreter and pip); install only there via `python -m pip`. Never use system/global Python, user-site or another project's packages. If the environment cannot be created, report the blocker.
- **Before touching worktrees, builds, CI, temp cleanup or GPU services/scaling/training, read [tasks/PLATFORM_GPU_RULES.md](tasks/PLATFORM_GPU_RULES.md)** (binding detail for sections 4, 6, 7, 8: worktrees reuse the canonical `.venv` read-only, builds stay under the root).
- Keep CPU and GPU dependency profiles separate; record tested versions and driver details; never fabricate a lockfile or infer compatibility from model names ([docs/dependencies-and-environments.md](docs/dependencies-and-environments.md)).
- **Windows and Linux are supported.** Keep contracts/protocols platform-neutral; adapt venv executables, native binaries, process termination, paths, permissions and accelerator discovery. Shared logic embeds no OS-specific separators, shell syntax, suffixes, signals or temp behaviour. Native artifacts/locks vary by OS, architecture and accelerator: manifests name the platform and reject incompatible sets.
- **CI:** Ubuntu on every code push/PR (decisions 159, 261); Windows plus Ubuntu by manual dispatch at feature completion and before release (decision 118); OS- or hardware-specific live tests are reported separately, `not_run` where unavailable.

## 5. Complete, configurable behaviour

- **No hardcoded deployment/user choices.** Validated, documented configuration covers models, providers/endpoints, devices/GPU/workers, precision, thresholds, sizes/budgets/seeds, timeouts/directories and inference. Documented defaults and the allowed literals below are fine; never hardcode secrets, machine paths, fixture outputs or task answers.
- **Configurable, never clamped in source (decision 315, N088).** Every user or deployment choice (model, route or method, which verifier may attest, budget or call cap, limit, threshold, timeout, retry count, language list, pass policy) is a validated profile value. Source never pins it with a single-value `Literal`, never caps it with a constant (`le=SOME_CEILING`) and never hard-wires a route or provider in logic; today's value goes into every committed profile and a missing field is refused. A user-decided number is still a profile value, not a source constant. Only wire/parser, artifact and real integrity limits stay in source, each classified with its reason.
- **Configuration audit gate.** For every new or changed service or backend, inventory: model family/variant/task/format; provider/path/endpoint; device topology/dtype/RAM/VRAM; workers/concurrency/batch; geometry/steps/guidance/strength/seed; retries/deadlines; cache/temp/output paths; lifecycle. Each user value needs validated config, an example/profile, a non-default override test and a refusal test (missing or invalid value refused). Material cost/resource/quality/deployment defaults live in config, not hidden source defaults.
- **Allowed literals:** named wire or schema constants, immutable approved artifact identity, bounded parser or protocol limits, real security or safety invariants (document the category and reason where not obvious). Never disguise a deployment choice as a safety invariant, infer a model from a filename, or silently fall back when a field is absent. Before handoff classify every retained literal in the changed path as exactly one of `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only`, `defect`.
- **Blocking evidence:** Configuration impact (`None` needs a concrete reason) and every Configuration audit row (columns: [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md)); a failed row returns the task.
- **No stubs:** no empty body, success-shaped mock, `TODO` or placeholder for required behaviour; missing hardware or credentials may block live tests, not the implementation. Report missing information, unsupported capabilities and unfinished work truthfully. Test doubles only in labelled tests.
- Comments: concise English on intent, constraints, tradeoffs; no decorative separators; keep legal notices.
- Self-review correctness, API use, edge cases, configuration, security, tests, docs, every acceptance criterion and audit row before handoff, fix findings and report checks; never claim an unperformed review.

## 6. Artifacts, storage and secrets

- **Everything stays under `<project_root>`:** checkpoints, GGUF files, projectors, tokenizers, processors, auxiliary models, indexes, caches, download staging, temp files, wheelhouses, builds, compiled extensions, intermediates, outputs. Use `models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/` and project build or output directories; never fall back to the user home, OS temp, a global or shared cache, or another project.
- Configurable paths are valid only inside the root: validate containment after normalizing and resolving links or junctions; an outside path fails clearly; never substitute or write elsewhere. Configure every library and subprocess so it cannot populate global caches or temp directories.
- **Model artifacts:** self-hosted services use configured local artifacts first, verifying repository, revision, filename, size, hash and platform manifest. Acquire only from the pinned source when download/network/credential/license/storage policy permits, into the same validated destination; otherwise fail with a setup error. Never substitute model/source/quantization/path/cache. Hosted Gemini has no checkpoint (keep request artifacts in-project). Inspect, never install/modify, drivers and external runtimes. Keep weights, caches, temp files, credentials and private images out of Git ([docs/model-storage.md](docs/model-storage.md)).
- **Delete temp files as soon as done** (decision 109): agents remove their own `.tmp/` trees before handoff, keeping small cited reports; never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence or a tree in use.
- **Secrets:** credentials live only in ignored `.secrets/`. Agents/shell/review tools never inspect or expose them (authorized project-Python runtime use is allowed). Only project Python loads a credential at runtime, passing it straight to the SDK without logging, persistence or global export; key access does not expand provider-call budgets. Tests use owned dummies; loopback smoke uses generated dummies, never relocated/real credentials ([.secrets/README.md](.secrets/README.md)).

## 7. Testing

- Test all behaviour. Treat the agent environment as CPU-only unless hardware is detected and authorized (apart from the user's 8 GB GPU and the rented L40S).
- Default suite: bounded CPU unit/contract/configuration/geometry/state/failure tests, tiny synthetic fixtures, labelled doubles (never reported as live inference); no large downloads, heavy inference, long training or paid calls.
- **Targeted mutation testing** (decisions 110, 878): only for high-risk work (security, evidence binding, authorization, GPU/process lifecycle); the implementer mutates only changed lines and fixed findings (about 3-10), replaying old mutants only if the target changed; the reviewer adds none. Each mutant runs focused tests only, at most 2 workers; unused replays are `not_run` with reason. Mutants never replace tracked regression tests.
- If training is in scope, add a tiny CPU smoke-training test of the real loop; never add training just for this rule.
- **GPU smoke scripts** run real implementations on the user's server and fail/skip transparently; compilation or HTTP 200 proves no correct edit ([tests/CPU_GPU_TEST_PLAN.md](tests/CPU_GPU_TEST_PLAN.md)).

## 8. GPU, concurrency and service design

- Every GPU-capable script supports one or many GPUs without source edits where the workload admits it, via auto-discovery or explicit GPU IDs, count, workers and strategy.
- Independent work (preprocessing, embedding, caching, cross-image segmentation, batch inference) uses a dynamic task queue and worker pool, not static slicing, respecting dependencies, per-device memory, model residency, output ownership and bounded retries. Never split a coupled scene edit into independent masks to fill GPUs; multi-GPU does not guarantee lower latency for one edit.
- **Every service accepts concurrent requests and shows non-sequential execution** (safe overlap, dynamic micro-batching or parallel workers); running eligible independent requests one by one is not enough. One GPU: concurrent admission plus measured micro-batching; many GPUs: dynamic dispatch to per-device workers. Stay within validated memory, deadlines and backpressure; no incompatible heavy-model residency. A backend that cannot overlap or batch reports real capacity or `unsupported`, never silent serialization. Test concurrency separately from acceptance.
- **Independent deployment:** each service (correction, VLM, SAM, editor, knowledge, embedding) has its own host/cluster and validated profile; services reach each other only through versioned network protocols. Non-loopback hops use HTTPS and receiver-checked service keys (an SSH tunnel to loopback-bound services counts as the encrypted channel; keys stay required, decision 265). No shared filesystem and no dependency on another service's process; GPU-sharing services coordinate only through an explicitly configured host-local GPU lease.
- **Scaling self-hosted GPU services** from 1 to many GPUs (every selected compatible GPU used, no silently ignored GPU, topology reported, clear failure when unsupported; training and large-model sharding): see PLATFORM_GPU_RULES (section 4). The 8 GB profile uses the same scheduler with one worker; CPU smoke tests exercise scheduling without claiming multi-GPU execution ([docs/gpu-execution.md](docs/gpu-execution.md)).
- **Lifecycle:** load or start on demand; unload or stop as soon as the owned queue drains (after success, failure, timeout, cancellation and tests). Release handles, shared/pinned memory, pools and device allocations through the supported lifecycle (clearing a cache does not prove VRAM release). Agents stop every server, worker and subprocess they start before handoff. A warm pool needs an explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle timeout.

## 9. Documentation and decisions

- Update affected docs with every implementation change (README, AGENTS.md/CLAUDE.md, design/setup docs, prompt contracts, examples, dependency manifests); `tasks/STATUS.md` and test reports keep completed, blocked, failed, skipped and not-run work distinct.
- Maintain `requirements.txt` (if code intentionally uses `requirement.txt`, keep or explicitly migrate and document it) with no conflicting duplicate lists (docs/dependencies-and-environments.md). The Sprint 1 foundation lock is separate from the AI runtime profiles; never claim Qwen, SAM or editor compatibility from it.
- Record decisions continuously in [implementation-notes.md](implementation-notes.md): unspecified decisions, deviations, assumptions, tradeoffs, rejected alternatives, risks, evidence, with links. Never present a proposal as approved or an unrun test as evidence.
- Read [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) (digest first) before a task; when a mistake recurs or takes several attempts, add symptom, root cause and prevention rule in the same change.
- **Token economy (user rule, decision 165).** Keep rules, PM memory, docs, tasks, notes and handoffs lean: state each fact once, in its owning file, and link elsewhere; no repetition, narrative or history in live files; closed history goes verbatim to [tasks/archive/](tasks/archive/), provenance to [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); short bullets and tables, no filler. **Live-size budgets are in characters** per document in [tools/agent-workflow/doc_budgets.json](tools/agent-workflow/doc_budgets.json) (decision 263), checked by the PM hook at session start, resume and compaction; an edit exceeding one condenses or archives verbatim in the same change. Condensing never drops a rule or needed detail; moved content is archived verbatim.

## 10. Project-specific correction requirements

- **Scope:** implement [docs/architecture.md](docs/architecture.md) and [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md); generation and editing are in scope (decisions 185, 188a, 200b): one image service per model exposing Images Generations and Images Edit; FLUX.2 matches Qwen-Image-2.1 (text-to-image, mask, reference, global edit). Requirements: [tasks/REQUIREMENTS.md](tasks/REQUIREMENTS.md); cite R-IDs in every brief, plan and report. Optional prompt enhancement by the configured VLM (decision 186): generation uses the enhanced prompt if one exists, else the plain one.
- **Quality target (decision 344, replaces the leading-product bar of 185/186/191; thresholds: [REQUIREMENTS R-261](tasks/REQUIREMENTS.md)):** user intent first, measured on the pre-registered, user-judged requirement-experiment set plus the GPU-round set. The gate is the one L40S Vast run, at most 480 min all-in (decisions 505, 508; replace H200-only 430); every model with a verified pinned GGUF runs GGUF, the verified-safetensors exceptions are labelled (511); 8 GB numbers (intent >= 70% etc.) are report-only. Thresholds unchanged: intent met >= 90%, at most one false pass, automatic-judge agreement >= 85%, quality/preservation and cultural accuracy >= 80%, messy-input drop <= 10 points, zero reference text or watermark leaks, latency generation <= 30 s, edit <= 30 s, generate+edit flow <= 40 s in total, per-step hard limit 1 min (decisions 386, 461); generation, edit and generate+edit each meet the targets separately, at least 30 jobs per flow (decisions 459, 460). Nano Banana, GPT Image and Seedream are an optional reference, not a gate. The end state is fully automatic without per-job review; unverifiable results never pass. Prove shortfalls in writing (evidence, model/hardware/pipeline cause; an L40S latency shortfall is measured, never relaxed); never relax gates or pass to finish.
- **VLM** uses validated configuration (185). Qwen3.5-2B GGUF with projector is the 8 GB default. External microservices require an explicit HTTPS endpoint and an opaque project-local credential. Cloud paths are labelled, budgeted Claude Haiku 5.5 escalation (236), selectable, budgeted `claude` count verification (316, never attests alone per 309), the Haiku primary arm (412), and selectable, budgeted `gemini` (454, 456, 475, 526, off by default). Gemini route A only selects concepts. Its `edit_planner` and `edit_verifier` share a `gemini_vlm` window for planning and ordinary edit attestation. Every Gemini client uses `gemini_client_pin`. An edit, escalation, generation or reference verifier may attest only if `verification.attesting_providers` lists it (537). An unlisted provider makes no edit verification call, leaves generation candidates unverified, and is refused at load for verification escalation or reference verification. A cloud primary rewrite-check profile fails to load when projected planning, checks and enabled follow-ups exceed applicable capacity limits (672, 673).
- **Haiku primary VLM arm (decision 412):** the merged VLM call may use Haiku 5.5 only through the labelled example overlay: at most 60 calls (decisions 423, 482: a repair counts, SDK retries do not) in the one ledger window the decision is keyed on, pre-registered jobs, no local fallback, reported as its own arm and never as Qwen 2B evidence ([note](docs/note/R3-haiku-primary-arm.md)). The run-439 window is separate: 500 calls in total for the generation rerun, including the `reference_verify_primary` role (decisions 478, 491); the edit rerun, 446 and pc_r2 each need their own go with a call count.
- **SAM 3** runs through Hugging Face Transformers `Sam3Model` and `Sam3Processor`, not the original repository API disguised as a Transformers backend.
- **Editors:** implement Gemini editing and a real local adapter with explicit capability differences; the approved initial local backend is SDXL inpainting. Local editing sits behind a versioned, provider-neutral service and capability interface; orchestration never couples to SDXL-specific arguments. FLUX.2, Qwen Image Edit and later backends plug in through adapters with truthful mask, reference and canvas capabilities.
- **Before changing editor, VLM, Qwen-Image or stronger-model-simulation code, read [tasks/EDITOR_VLM_RULES.md](tasks/EDITOR_VLM_RULES.md)** (binding detail: VLM endpoint, Qwen-Image-2.1 service, model loading, simulation).
- **Semantics:** handle objects, attributes, counts, identity, relations, events, global context and negation. Do not build the core around clothing slots or exact keyword matching; reference examples are not universal standards. Missing objects need host-region or placement logic (SAM cannot segment an absent object).
- **Pixel integrity:** never paste reference assets, hide generated-region reinsertion or copy source pixels onto a candidate to conceal preservation failure. User-selected `deterministic_composite` is a narrow visible exception: retain the raw candidate, composite only within the approved support mask, bind source/mask/raw/final hashes and verify zero decoded-pixel mismatch outside it; this does not prove editor preservation. Gemini mask guides are soft, not certified hard masks.
- **Boundaries:** respect backend capability limits and reject unsupported strict requirements. Never silently substitute models, drop mandatory references/requirements, expand edit permissions or fall back to the cloud (except the labelled decision-236 escalation and a configured decision-316 count route). Scope is inference and correction, not mandatory fine-tuning. Keep the no-op, review, unsupported and failure paths. Schema validity never proves correctness.

## 11. Commit and push

- Before committing (after implementation, tests, self-review, docs): inspect the diff, confirm no secrets or model files, commit the intended changes, then push to the user's confirmed repository and branch.
- Never guess the remote, create a public repository, change visibility (except decision 270: public only while GitHub Actions must run, then private), force-push, rewrite shared history, bypass branch protection or push unrelated user changes. If destination, credentials or permission is missing, ask, record the blocker, finish local work and claim no push; never claim a commit or push without evidence. A docs-only request does not authorize publishing to an unspecified repository.
- Commit messages are English with no `Co-Authored-By:` trailer and no automatic agent or provider attribution (check hooks); never falsify the author, impersonate anyone, remove legal attribution or rewrite history for this.

## 12. Start and finish

- **Start:** read this file, [README.md](README.md), [docs/README.md](docs/README.md), [contracts/README.md](contracts/README.md) and [prompts/README.md](prompts/README.md); then inspect, clarify blockers, research and plan (sections 2-3) before implementing.
- **Finish** with a scoped report: behaviour, actual commands and tests, setup needs, changed files, open issues, quality/performance evidence, Git status. System and workspace instructions stay authoritative over these rules.

## 13. Project management and multi-agent policy

Dispatch details (models, API vs agent, effort, skills, `agy`, Claude-scarce mode) are in [tasks/PM_POLICY.md](tasks/PM_POLICY.md); follow its tier/attempt budgets and review rules (one fresh reviewer per task, decision 878, routed per decision 377: Gemini first, Sonnet when Gemini is out, Haiku reviews only Haiku work, Opus only when truly needed). Result first (decision 878): reports lead with images run and passed; no new rule, gate or hook unless the user asks; every side track has a fixed timebox, then stop and report. End every brief with [tasks/AGENT_BRIEF_FOOTER.md](tasks/AGENT_BRIEF_FOOTER.md) (decision 183).

### Role and state

- PM role, states, assignment contents (including **Configuration impact**), delegation economy and integration procedure: [tasks/PM_WORKFLOW_RULES.md](tasks/PM_WORKFLOW_RULES.md) (the PM reads it with PM_POLICY at session start).
- **Completed tasks** report work done, result, changes and reasons, problems and risks, remaining work, the **Configuration audit** and next-agent context. **Every handoff** has **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**; reconstruct a missing one before assigning dependent work.
- Keep secrets, private images and needless payloads out of snapshots and handoffs; distinguish user requirements, PM proposals, agent findings and live evidence; never promote a proposal to a requirement without the user. Never claim a model or effort not explicitly set; report an unavailable or lowered model, effort or skill.

### Workflow rules (decisions 111, 112, 113, 120, 124, 130, 336)

Bind every implementer, reviewer and the PM.

- **No redundant verification (111, 120, 124):** run each check once on the same bytes unless a repeat can find something new. After frozen-manifest verification, reviewers test the delta and their probes only. Author and PM each run Ruff/mypy once; a reviewer reruns only on concrete suspicion. Never rerun a probe promoted to a test; record it `not_run`, superseded. Worktrees never run the full suite; the Ubuntu CI of a push is the canonical one (the PM runs Actions unasked but rarely, batching fixes, 277).
- **Single-pass review (112):** (1) one pass covers correctness, edge and failure paths, security/secrets, evidence binding, configuration audit, lifecycle/cleanup, tests and docs, listing all findings and a coverage table incl. clean dimensions. (2) Prove findings with severity, file:line, exact command/input/probe, observed vs expected, impact, minimal fix and `reproduced` or full-path `reasoned` evidence; suspicions, style and nits are nonblocking. (3) Only real P0-P2 defects block, and only when the reviewer names the concrete wrong result; P3 never fails an attempt. The implementer fixes the full deduplicated list in one attempt. (4) Re-review only the delta: each listed finding fixed, no regression in the changed lines. An unchanged-code miss of the first review fails only if P0/P1 (record as review miss); otherwise residual or separate task. A miss never counts against the implementer or consumes an attempt unless it fails for another reason.
- **Bug-class discipline (130, 878):** for high-risk work the implementer itself lists the attack classes (Unicode/spelling, negation/quantity, identity/binding, concurrency/lifecycle, protocol/platform, failures) before code, no separate pre-mortem agent; the implementer states a fail-closed allowlist invariant and turns the catalogue into attempt-1 tracked tests. Findings name bug class/root cause and sibling forms probed; the implementer fixes the class and records the sweep; instance-only fixes fail self-review. Grammars, parsers, binding and validation logic get Hypothesis property tests of their invariant (`hypothesis` in `requirements-dev.txt`); the default `ci` profile is derandomized, reviewers hunt with `--hypothesis-profile=explore`; a property failure is a reproduced finding. At most two review rounds per attempt chain. Wrong-authorization/data-loss defects always block.
- **Lean delivery (113):** the implementer self-reviews its diff (section 5). **Docs once, at acceptance:** intermediate attempts record changes only in their task file; the accepted attempt, or the PM at integration, updates every affected document (section 9) once. Code comments stay correct in every attempt; no attempt leaves a document that contradicts the code. **One-page handoffs** give result, checks, audit summary, `not_run` and four labels; the task file holds full commands, mutants and audit rows.
- **Fix-round cap (336):** a capped number of fix rounds, then one user question; definition and count: [PM_WORKFLOW_RULES](tasks/PM_WORKFLOW_RULES.md).

**Implementation starts only after an explicit user command.** Requested discovery, research and documentation may proceed within their stated scope.

<!-- ORCHESTRATION:START -->
### Agent orchestration (orchestrator only; if you are an assigned agent, skip this block)
- CURRENT MODE: DELEGATE
  - DELEGATE (default): delegate to Claude/Codex/Antigravity agents following `.agents/ORCHESTRATION.md`.
  - SOLO: the orchestrator does everything itself, creates no agent and delegates nothing.
  - Only the user changes the mode. On a permanent change request, update the "CURRENT MODE" line in both CLAUDE.md and AGENTS.md.
- In DELEGATE mode: before assigning work, read `.agents/ORCHESTRATION.md` and follow it. After a compaction, or when unsure of a rule, read it again.
- WORKER LAUNCH (decision 907): workers are interactive CLI sessions in their own consoles per [docs/note/R3-interactive-cli-workers.md](docs/note/R3-interactive-cli-workers.md) (Antigravity and Claude Code; Codex only with a user go). The old print-mode route (`cli_worker.py`, `claude -p`, `agy -p`, `codex exec`) returns only when the user asks.
- Agent state: `.agents/registry.json`. Log: `.agents/log.md`.
<!-- ORCHESTRATION:END -->

<!-- AGENT-WORKER:START -->
### When you are an assigned agent (dev or QA)
- You may receive several consecutive tasks in one session. Each message starting with [NEW TASK], [QA FEEDBACK], [EVALUATE] or [RETEST] is a separate piece of work.
- Work only within the current task's scope. Do not change earlier work unless the message asks (if you must, give the reason in the report).
- Report in the format the assignment message asks for.
- Never change your own model, effort or session configuration.
- Never create sub-agents unless the assignment message asks for it.
<!-- AGENT-WORKER:END -->
