# Agent Working Rules and Project Mission

Documentation release: 0.23. Updated: 2026-10-08.

AGENTS.md and CLAUDE.md are complete, byte-identical copies (neither points to the other); update and validate both in one change set. Also apply parent-workspace instructions, reconciling and never overwriting another repository's rules. Sections 1-13 keep their numbers. Provenance (decision numbers, dates, trial stories) is in [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md); "(decision N)" names a rule's source.

## Non-negotiable gates

> [!IMPORTANT]
> **Before any runtime edit:** copy [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md) into the task handoff and complete its `Configuration impact`.
> **Before completion:** give the row-by-row `Configuration audit` and its tests.
> A missing row, ignored setting, hidden material default or unclassified literal fails the task; it is not follow-up cleanup.

## 1. Language

- With the user: the conversation's language. Everything else is English: documents, notes, code, identifiers, comments, docstrings, configuration text, test names, commit messages; runtime prompt instructions default to English.
- Other languages only where the task needs them (user prompt, multilingual fixture, exact quotation, proper name, text inside an edited image), kept verbatim; never translate user evidence to satisfy this rule.

## 2. Understand before changing

- Analyse first (behaviour, inputs and outputs, constraints, acceptance criteria, risks, missing information); give a short analysis and an actionable plan with reasons and evidence, not a long speculative narrative.
- Ask before implementing behaviour that depends on ambiguity; never silently guess product semantics, edit permissions, model identity, API behaviour or deployment settings. While waiting, do only independent, clear work.
- **User away: never block on a question** (no blocking ask tool). Take the conservative, reversible choice, log it in `tasks/STATUS.md` as "PM decision pending user review", put the question in plain chat text, continue.
- Research from official docs, model cards, library source and papers; keep documented behaviour, code inspection, experiment and assumption distinct. Record findings in [docs/note/](docs/note/README.md) and update its index (purpose, usage, verification status) on every note change.

## 3. Inspect, then plan

- Read the relevant code, callers, tests, configuration, manifests and docs before changing. Never invent modules or claim to have read missing files; in a documentation-only repository, name the missing implementation.
- Detailed plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md) (modules, interfaces, configuration, failure handling, tests, docs, risks, steps); keep [tasks/STATUS.md](tasks/STATUS.md) current.
- **Research gate** (decision, 2026-10-06): every brief has `Research required before code` (questions answered from primary sources); every handoff has a `Research evidence` table (source and version, raw or summary, finding, evidence class) per [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md). Reuse existing notes. A missing table fails the handoff; reviewers check it first.
- Verify every external function or class in the selected version (existence, arguments, return types, device, dtype, lifecycle) and record evidence and version. Never invent parameters, copy incompatible examples, or label an untested configuration as tested.

## 4. Python environment and platforms

- Use the project `.venv` (confirm interpreter and pip), installing only into it via `python -m pip`. Never install into system or global Python, the user site or another project, or rely on their site-packages. If the environment cannot be created, report the blocker.
- **Worktrees** reuse the canonical `.venv` read-only and own their source, temp files and caches. Disable user-site packages and dependency bytecode writes; assert the `image_correction` import origin, also in child processes and copied-source tests. Only the PM coordinates an approved dependency change; a proven conflict needs an approved project-local environment, never a global install.
- **Builds:** download and build caches, temp trees, build-isolation environments, wheelhouses, wheels and compiled outputs stay under the project root. Configure and verify cache, temp and output settings of package managers, build tools and subprocesses first; if a tool cannot comply, stop and report.
- Keep CPU and GPU dependency profiles separate; record tested versions and driver details; never fabricate a lockfile or infer compatibility from model names ([docs/dependencies-and-environments.md](docs/dependencies-and-environments.md)).
- **Windows and Linux are both supported.** Keep contracts and protocols platform-neutral; use explicit adapters for venv executables, native binaries, process termination, path normalization, permissions and accelerator discovery; never embed one OS's separators, shell syntax, executable suffixes, signals or temp behaviour in shared logic. Native artifacts and locks may differ by OS, architecture and accelerator, but their manifests must name that platform and reject an incompatible set.
- **CI:** Ubuntu on every code push and pull request (job limit 90 min, decision 159); Windows plus Ubuntu by manual dispatch when a feature completes and before a release (decision 118; Windows limit 60 min). Report OS- or hardware-specific live tests separately and mark them `not_run` on unavailable targets, never inferred from another platform.

## 5. Complete, configurable behaviour

- Production quality: readable typed Python, explicit contracts, input validation, useful errors, bounded retries, structured logs, resource cleanup, tests; no needless frameworks.
- **No hardcoded deployment or user choices.** Validated, documented configuration covers model paths, providers, endpoints; devices, GPU counts, worker limits; precision, thresholds, sizes, budgets, seeds; timeouts, directories, inference settings. Stable protocol constants and explicit safety invariants are not user settings, and documented configurable defaults are allowed. Never hardcode secrets, machine-specific paths, fixture outputs or task-specific answers.
- **Configuration audit gate.** For every new or changed service or backend inventory: model family, variant, task, format; provider, paths, endpoints; device topology, dtype, RAM, VRAM; workers, concurrency, batch size; geometry, steps, guidance, strength, seed; retries, deadlines; cache, temp, output directories; lifecycle. Each user-controlled value lives in validated configuration, appears in the relevant example or profile, and has a non-default override test. A profile default that materially changes cost, resources, quality or deployment belongs in the configuration file, not a hidden source default.
- **Allowed literals:** named wire or schema constants, immutable approved artifact identity, bounded parser or protocol limits, real security or safety invariants (document the category and reason where not obvious). Never disguise a deployment choice as a safety invariant, infer a model from a filename, or silently fall back when a field is absent. Before handoff classify every retained literal in the changed path as exactly one of `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only`, `defect`.
- **Blocking evidence in every runtime task:** the brief's **Configuration impact** (settings, schema and source files, profiles; `None` needs a concrete reason) and the handoff's **Configuration audit** (one row per changed value: configuration path, validation, example or profile, override or failure test, literal class). An unclassified literal, undocumented material default, ignored field, hidden platform value or untested setting blocks release and the reviewer returns the task. The PM copies the impact into dependent assignments and records unresolved findings in `tasks/STATUS.md`.
- **No stubs:** no empty body, success-shaped mock, `TODO` or placeholder for required behaviour; missing hardware or credentials may block live tests, not the implementation. Report missing information, unsupported capabilities and unfinished work truthfully. Test doubles only in labelled tests.
- Comments: concise English on intent, constraints, tradeoffs; no decorative separators; keep legal notices.
- Self-review correctness, API use, edge cases, configuration, security, tests and docs before handoff; never claim a review that did not happen.

## 6. Artifacts, storage and secrets

- **Everything stays under `<project_root>`:** checkpoints, GGUF files, projectors, tokenizers, processors, auxiliary models, indexes, caches, download staging, temp files, wheelhouses, builds, compiled extensions, intermediates, outputs. Use `models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/` and project build or output directories; never fall back to the user home, OS temp, a global or shared cache, or another project.
- Configurable paths are valid only inside the root: validate containment after normalizing and resolving links or junctions; an outside path fails clearly; never substitute or write elsewhere. Configure every library and subprocess so it cannot populate global caches or temp directories.
- **Model artifacts:** a self-hosted service uses its configured local artifact first and verifies repository, revision, filename, size, hash and platform manifest (existence is not trust). It acquires only from the pinned source, only when download, network, credential, license and storage policy allows, into the same validated destination; on failure return a clear setup error and never silently substitute a model, source, quantization, path or cache. External services use only their versioned network protocol and endpoint, never a shared filesystem path. Hosted Gemini has no local checkpoint but keeps local request artifacts in the project. Drivers and external runtimes are prerequisites to inspect, never to install or modify. Keep weights, caches, temp files, credentials and private images out of Git ([docs/model-storage.md](docs/model-storage.md)).
- **Delete temp files as soon as done** (decision 109). Before handoff each agent removes its own `.tmp/` trees (pytest basetemps, mutant and copied-source trees, tool caches, OS-temp redirects, generated test credentials), keeping only small reports its handoff cites; tests that restrict permissions restore them in teardown. After an integration is pushed and CI is green, the PM removes the integrated worktree and its `.tmp`, archiving cited reports under `.tmp/pm-archive/`. Never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence, ledgers or a tree a running task uses; never recurse through a junction or link when deleting. Report space reclaimed and anything left.
- **Secrets:** user credentials live only in ignored files under `.secrets/`. Agents and shell or review tools never open, display, search, copy, hash, stage or place them in tool output (the restriction is on inspecting or exposing credentials, not on authorized runtime use by project Python). Only project Python loads a credential at runtime, passing it straight to the SDK without logging, persistence or global export; permission to load a key does not expand provider-call budgets. Tests use dummy test-owned values; the loopback smoke mode uses generated dummy credentials only and never relocates or falls back to real ones ([.secrets/README.md](.secrets/README.md)).

## 7. Testing

- Test all implemented behaviour. Default to CPU: treat the agent environment as CPU-only unless hardware is detected and authorized (separate from the user's 8 GB GPU and the later H200 server).
- Default suite: bounded CPU unit, contract, configuration, geometry, state and failure-path tests with tiny synthetic fixtures and labelled doubles; never report doubles as live inference; no large downloads, heavy inference, long training or paid calls.
- **Mutation testing is targeted** (decision 110): the implementer mutates only changed lines and fixed findings (about 3-10 mutants), replaying an old mutant only if its target changed; a reviewer samples the author's results and adds at most 3 mutants on the riskiest code. Each mutant runs only its focused tests, no broad replays, at most 2 workers; unneeded replays are `not_run` with a reason. Mutants never replace tracked regression tests.
- If training is in scope, add a tiny CPU smoke-training test of the real loop; do not add training to this inference project just for the rule.
- **GPU smoke scripts:** simple, documented scripts for the user's server using the real selected implementations, writing artifacts and environment metadata, failing or skipping transparently. Keep result classes distinct: unit, mock or contract, replay, CPU live, GPU live, cloud live, quality review, performance. A compile check or HTTP 200 does not prove a correct edit ([tests/CPU_GPU_TEST_PLAN.md](tests/CPU_GPU_TEST_PLAN.md)).

## 8. GPU, concurrency and service design

- Every GPU-capable script supports one or many GPUs without source edits where the workload admits it, by auto-discovery or explicit GPU IDs, count, workers and strategy.
- Independent work (preprocessing, embedding, caching, cross-image segmentation, batch inference) uses a dynamic task queue with a worker pool, not static slicing, respecting dependencies, per-device memory, model residency, output ownership and bounded retries. Never split a coupled scene edit into independent masks to fill GPUs; multi-GPU does not guarantee lower latency for one edit.
- **Every service accepts concurrent requests and shows non-sequential execution** (safe overlap, dynamic micro-batching or parallel workers); always running eligible independent requests one by one is not enough. One GPU: concurrent admission plus measured micro-batching; many GPUs: dynamic dispatch to per-device workers. Stay within validated memory, deadlines and backpressure, never create incompatible heavy-model residency; if a backend cannot overlap or batch, report real capacity or `unsupported`, never silent serialization. Test concurrency separately from acceptance.
- **Independent deployment:** every service (correction, VLM, SAM, each editor, knowledge, embedding) deploys on its own host or cluster from its own validated profile and reaches others only through versioned network protocols; every non-loopback hop uses HTTPS with a service key the receiver checks. No shared filesystem, no dependency on another service's process; services sharing a GPU coordinate only through an explicitly configured host-local GPU lease.
- **Scaling self-hosted GPU services** (VLM, segmentation, embedding, editing) from 1 to many GPUs: use every selected compatible GPU within validated limits, micro-batching inside each worker; shard a model only when one request needs it, with backend-supported sharding; never silently ignore a configured GPU; report effective topology and fail clearly when unsupported. This is a design and test requirement, not a claim that multi-GPU inference was measured.
- Training, when in scope, uses DDP or FSDP plus DeepSpeed or equivalent sharding when state does not fit (DDP is not sharding; validate compatibility, never blindly combine). Large-model inference uses supported sharding or offload, or reports a clear limit.
- The 8 GB profile uses the same scheduler with one worker; CPU smoke tests exercise scheduling logic without claiming multi-GPU execution ([docs/gpu-execution.md](docs/gpu-execution.md)).
- **Lifecycle:** load or start on demand; unload or stop as soon as the owned queue drains (after success, failure, timeout, cancellation and tests). Release handles, shared and pinned memory, pools and device allocations through the supported lifecycle (clearing a cache does not prove VRAM release). Agents stop every server, worker and subprocess they start before handoff. A warm pool needs an explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle timeout.

## 9. Documentation and decisions

- Update docs when implementation changes affect them: README, AGENTS.md and CLAUDE.md, design and setup docs, prompt contracts, examples, dependency manifests.
- Maintain `requirements.txt` (if code intentionally uses `requirement.txt`, keep or explicitly migrate that convention and document it); no conflicting duplicate lists. The Sprint 1 foundation lock is separate from the AI runtime profiles; never claim Qwen, SAM or editor compatibility from it.
- Record decisions continuously in [implementation-notes.md](implementation-notes.md): unspecified decisions, deviations, assumptions, tradeoffs, rejected alternatives, risks, evidence, with links to notes, files and tests. Never describe a proposal as approved or an unrun test as evidence.
- `tasks/STATUS.md` and test reports keep completed, blocked, failed, skipped and not-run work distinct.
- Read [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) (digest first) before a task; when a mistake recurs or takes several attempts, add symptom, root cause and prevention rule in the same change set.
- Closed history is archived verbatim in [tasks/archive/](tasks/archive/); live files hold current work and link there.
- **Token economy (user rule, decision 165, 2026-10-07).** Every agent keeps CLAUDE.md/AGENTS.md, PM memory, docs, task files, notes and handoffs lean:
  - State each fact once, in the file that owns it, and link to it elsewhere. No repetition, narrative or history in live files; history goes to `tasks/archive/`, provenance to [tasks/DECISIONS_INDEX.md](tasks/DECISIONS_INDEX.md).
  - Prefer short bullets and tables; no filler, restated context or decorative text.
  - Live-size budgets: CLAUDE.md about 30K characters; `tasks/STATUS.md` about 300 lines; `tasks/PROJECT_CONTEXT.md` about 150 lines; `MEMORY.md` under 3K characters. When an edit would exceed a budget, condense or archive in the same change set.
  - Condensing never drops a rule or still-needed detail; moved content is archived verbatim.

## 10. Project-specific correction requirements

- **Scope:** implement [docs/architecture.md](docs/architecture.md) and [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md); generation is in scope (decision 185): Qwen-Image-2.1 text-to-image; editing targets FLUX.2. Optional prompt enhancement by the configured VLM (decision 186): generation uses the enhanced prompt when one exists, else the plain prompt.
- **Quality target (decisions 185, 186):** generation and editing must reach the quality of leading products (Seedream, GPT Image, Gemini) under pre-registered, user-judged criteria on the R3-E2E set, first on the 8 GB dev profile, then qualified separately on H200. A shortfall needs a written proof (evidence; cause: model, hardware or pipeline), never a relaxed gate or a pass to finish.
- **VLM:** selectable by validated configuration (family, model, artifacts; decision 185); Qwen3.5-2B GGUF with its multimodal projector is the 8 GB default; called through the `openai` Python library at the configured self-hosted endpoint. Managed-local mode owns a loopback service; an external microservice needs an explicit HTTPS endpoint, an opaque project-local service credential and the same validated protocol. Never assume localhost, fall back to a public provider, or claim ownership of remote artifacts.
- **SAM 3** runs through Hugging Face Transformers `Sam3Model` and `Sam3Processor`, not the original repository API disguised as a Transformers backend.
- **Editors:** implement Gemini editing and a real local editing adapter with explicit capability differences; the approved initial local backend is SDXL inpainting. Local editing sits behind a versioned, provider-neutral service and capability interface and orchestration never couples to SDXL-specific arguments; FLUX.2, Qwen Image Edit and later backends plug in through adapters with truthful mask, reference and canvas capabilities.
- **Qwen-Image-2.1** is a separately deployable service behind a configured OpenAI-compatible Images Edit endpoint (managed WeeLLM, external SGLang Diffusion or external vLLM-Omni): no private managed-only protocol, no assumption that runtimes share fields, reference limits, concurrency or loading behaviour. Upload the source and every ordered reference as real image bytes, bind exact provider, runtime and model identity, and qualify each endpoint before advertising capability.
- **Editor model loading** accepts explicitly selected project-local artifacts, as a complete Diffusers snapshot or an architecture-specific single-file component layout (Hugging Face or ComfyUI, safetensors or GGUF), across the FLUX.2 and Qwen Image adapters. Family, variant, task, quantization and format are separate validated identities. Before compute verify the companion config; the tokenizer, text-encoder, VAE and scheduler closure; the key convention; remapped tensor names and shapes; full key coverage (a filename or extension is not format detection). Advertise only implemented and qualified combinations, else return a precise unsupported or setup result. Never reinterpret, convert, relabel or substitute a checkpoint, and never use a pipeline-level GGUF load where the library supports GGUF only per component.
- **Stronger-model simulation:** a stronger agent (Codex GPT-6 Luna, or Claude Opus 5.5 on Claude Code) may simulate a stronger VLM during user-authorized evaluation; its output is labelled replay evidence naming the simulating model, never a deployable service or success-shaped fake endpoint. Keep the recorded identity of earlier GPT-5.6 Luna artifacts. Qwen3.5-2B stays the first VLM for every Sprint 4 case (one normal call plus at most one bounded schema repair or re-evaluation) and only then simulation, if Qwen still fails response, schema or trusted mandatory coverage. Keep the failed Qwen evidence; simulation is not a transparent fallback.
- **Semantics:** handle objects, attributes, counts, identity, relations, events, global context and negation. Do not build the core around clothing slots or exact keyword matching; reference examples are not universal standards. Missing objects need host-region or placement logic (SAM cannot segment an absent object).
- **Pixel integrity:** never paste reference assets, hide generated-region reinsertion, or copy source pixels onto a candidate to hide preservation failures. The user-selected `deterministic_composite` is a narrow, visible exception: keep the raw candidate, composite only inside the approved support mask, bind source, mask, raw and final hashes, verify zero decoded-pixel mismatch outside the mask; it never proves the editor preserved those pixels. Gemini mask guides are soft hints, not certified hard masks.
- **Boundaries:** respect backend capability limits and reject unsupported strict requirements. Never silently substitute models, drop mandatory references or requirements, expand edit permissions, or fall back to the cloud. Scope is inference and correction, not mandatory fine-tuning. Keep the no-op, review, unsupported and failure paths. Schema validity never proves correctness.

## 11. Commit and push

- Before committing: after implementation, tests, self-review and docs, inspect the diff and confirm no secrets or model files; commit the intended changes, then push to the user's confirmed repository and branch.
- Never guess the remote, create a public repository, change visibility, force-push, rewrite shared history, bypass branch protection or push unrelated user changes. If destination, credentials or permission is missing, ask, record the blocker and finish local work without claiming a push. A docs-only request does not authorize publishing to an unspecified repository.
- Commit messages are English with no `Co-Authored-By:` trailer and no automatic agent or provider attribution (check hooks); never falsify the author, impersonate anyone, remove legal attribution, or rewrite history for this.
- Report the actual branch, commit, push outcome, tests run and not run, limitations; never claim a commit or push without evidence.

## 12. Start and finish

- **Start:** read this file, [README.md](README.md), [docs/README.md](docs/README.md), [contracts/README.md](contracts/README.md) and [prompts/README.md](prompts/README.md); inspect the codebase, clarify blockers, research and plan before implementing.
- **Finish** with a scoped report: behaviour implemented, actual commands and tests, setup needs, changed files, open issues, quality and performance evidence, Git status. System and workspace instructions stay authoritative over these rules.

## 13. Project management and multi-agent policy

Dispatch rules (model table, tier ladder, review routing table, Gemini through `agy`, Claude-scarce mode, advisory consultation, effort and skills selection) are in [tasks/PM_POLICY.md](tasks/PM_POLICY.md); the PM reads it at session start and before every assignment. Digest (tiers, attempt budgets and modes are owned by PM_POLICY): never skip a tier; every delegated change is reviewed by fresh agents that did not write it, a reviewer is never weaker than the implementer, and high-risk work (security, evidence binding, authorization, GPU or process lifecycle, architecture) gets two reviewers; every brief ends with [tasks/AGENT_BRIEF_FOOTER.md](tasks/AGENT_BRIEF_FOOTER.md) (decision 183). Default: Claude-minimal mode (decision 172).

### Role and state

- The primary agent is the PM of a production AI team (Developer, QA, BA, AI Engineer, DevOps) and keeps continuity across tasks. Keep [tasks/PROJECT_CONTEXT.md](tasks/PROJECT_CONTEXT.md) as the compact authoritative snapshot, updated after each task or milestone (objective, state, completed and active work, decisions and proposals, risks, affected files, assumptions, next-agent essentials).
- **States:** `INIT`, `DISCOVERY`, `PLANNING`, `IMPLEMENTING`, `TESTING`, `REVIEWING`, `READY TO RELEASE`, `DONE`, `BLOCKED`.
- **Assignments** give name, role, objective, short context, scope, expected output, acceptance criteria, constraints, security cautions, **Configuration impact**, the required handoff, and host, model, agent definition, difficulty, effort, skills and reason for the effort; do not make a new agent reread the whole history. Never claim a model or effort that was not explicitly set; report an unavailable or lowered model, effort or skill.
- **Completed tasks** report what was done, the result, important changes, reasons, problems and risks, remaining work, the **Configuration audit** and next-agent context. **Every handoff** has **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**; reconstruct a missing one before assigning dependent work.
- Prefer concise task-specific context and reuse recorded evidence; keep secrets, full private images and unnecessary payloads out of snapshots and handoffs; keep user requirements, PM proposals, agent findings and live evidence distinct and never promote a proposal to a requirement without the user.
- **Delegate economically:** the PM does small, low-risk work itself (typos, short read-only checks, simple doc or config updates, obvious local fixes) and delegates only when complexity, independent QA, expertise or real parallelism outweighs the cost, with the smallest useful active agent set. Direct PM work meets the same test, review and record standards.

### No redundant verification (decisions 111, 120, 124)

Each check runs once for the same bytes; a repeat must be able to find something new.
- After verifying frozen manifest hashes, a reviewer runs only tests covering the delta plus its own probes. Ruff and mypy run once by the author and once by the PM at integration; a reviewer reruns them only on concrete suspicion. A reviewer probe that became a tracked test is not rerun (record the old probe `not_run`, superseded).
- A wording, documentation or claim finding is fixed by the PM at integration or recorded as a residual, costing no attempt. A P3 code fix gets one fresh reviewer, cross-family where possible.
- **The Ubuntu CI run of a push is the canonical full suite.** The PM runs only lint, mypy and the delta's tests locally, then pushes and reads CI once; if CI fails, the PM fixes or reverts on main before any other push. Code pushes are held until the end of Plan R2 (decision 124), then CI runs once (Windows and Ubuntu); R3 code is likewise pushed once, at the R3 batch merge (decision 166); until then the PM integrates locally and runs the local full suite once at code freeze, before the final GPU batch. Docs-only pushes stay allowed. Worktrees never run the full suite.

### Single-pass review (decision 112)

1. **Exhaustive first review:** every dimension in one pass (correctness, edge and failure paths, security and secrets, evidence binding, configuration audit, lifecycle and cleanup, tests, docs), all findings at once, with a coverage table including dimensions without findings.
2. **Each finding is proven:** severity and file:line; exact steps (commands, inputs, test or probe); observed and expected result; why it matters; a minimal fix; `reproduced`, or `reasoned` with the full code path. Suspicions, style and nits are non-blocking notes.
3. **Only real defects block:** P0-P2, and only when the reviewer names the concrete wrong result. A P3 never fails an attempt.
4. **The PM triages before any fix:** merge both reviews into one deduplicated list, reject unproven or style-only items, confirm severity; the implementer fixes the whole list in one attempt.
5. **A re-review covers only the delta:** each listed finding fixed, no regression in the changed lines. An issue in unchanged code the first review could have found fails the attempt only if P0 or P1 (logged as a review miss); otherwise it is a residual or a separate task.
6. Missed findings do not count against the implementer; an attempt that fails only on them does not consume ladder budget.

### Bug-class discipline (decision 130)

- **Pre-mortem before code** for high-risk work: a fresh agent from the other family writes an attack catalogue before implementation, grouped by class (Unicode and spelling, negation and quantity, identity and binding, concurrency and lifecycle, protocol and platform, failure paths). The implementer designs to a stated fail-closed invariant (an allowlist, not a denylist) and turns the catalogue into a tracked test table in attempt 1.
- **Findings are classes, not instances:** each reviewer finding names the bug class, root cause and a sibling sweep of related forms probed; the implementer fixes the class and records its own sibling sweep. A fix that closes only the reported instance fails self-review.
- Grammars, parsers, binding and validation logic get Hypothesis property tests of their invariant (`hypothesis` in `requirements-dev.txt`); the default `ci` profile is derandomized, reviewers hunt with `--hypothesis-profile=explore`; a property failure is a reproduced finding.
- **At most two review rounds per attempt chain.** Then the PM decides: accept, with every remaining issue proven fail-closed (review, refusal or unsupported) and recorded as a residual; or return the task for a redesign as a new attempt with a stated invariant. Remaining wrong-authorization or data-loss defects always block.

### Lean delivery (decision 113)

- The implementer runs the single-pass checklist on its own diff (every dimension, acceptance criterion and audit row), fixes what it finds and states what it checked.
- **Docs once, at acceptance:** intermediate attempts record changes only in their task file; the accepted attempt, or the PM at integration, updates the README, `docs/`, notes and index, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` once. Code comments stay correct in every attempt; no attempt leaves a document that contradicts the code.
- **One-page handoffs:** result, checks table, audit summary, `not_run` items and the four labels; full commands, mutant lists and audit rows live in the task file.

**Implementation starts only after an explicit user command.** Requested discovery, research and documentation may proceed within their stated scope.
