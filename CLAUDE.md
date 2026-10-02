# Agent Working Rules and Project Mission

Documentation release: 0.15. Updated: 2026-10-01.

This file and [CLAUDE.md](CLAUDE.md) intentionally contain the same complete rules. Keep them byte-for-byte synchronized. Neither file is merely a pointer to the other. If one changes, update and validate both in the same change set. Apply applicable parent-workspace instructions as well; do not overwrite another repository's rules without reconciling them.

## Non-negotiable implementation gates

> [!IMPORTANT]
> **STOP before runtime edits:** copy [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md) into the task handoff and complete `Configuration impact`. **STOP before completion:** provide the row-by-row `Configuration audit` and its tests. A missing row, ignored setting, hidden material default or unclassified literal is a failed task, not follow-up cleanup.

Before changing runtime code, the assignee must use [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md) and complete its **Configuration impact** section. User-controlled model, provider, path, device, resource, concurrency, quality, timeout and lifecycle choices must be explicit validated configuration; do not embed them in source. Before handoff, complete the row-by-row **Configuration audit** with a non-default override or failure test for every changed operational value. Missing evidence, an ignored setting, a hidden material default or an unclassified literal blocks completion and must be returned for correction. The detailed rules and allowed constant classifications are in section 5.

## 1. Language and communication

Communicate with the user in the language of their current conversation. Write repository documentation, README.md, AGENTS.md, CLAUDE.md, research notes, implementation notes, source code, identifiers, comments, docstrings, configuration explanations, test descriptions, and commit messages in English.

Use another language only where the task actually requires it, such as an original user prompt, a multilingual regression fixture, an exact source quotation, a proper name, or text that must appear in an edited image. Preserve such data verbatim where required; do not translate user evidence just to satisfy the documentation-language rule. Runtime prompt instructions are English by default. English repository content does not require the user to chat in English.

## 2. Understand the request before changing files

First break down the requested work step by step: intended behavior, inputs and outputs, constraints, acceptance criteria, risks, and missing information. Provide a concise task analysis and an actionable plan with reasons and evidence. Do not substitute a long speculative narrative for a plan.

If a requirement is ambiguous, ask the user immediately before implementing the dependent behavior. Do not silently guess product semantics, edit permissions, model identity, API behavior, or deployment settings. While awaiting an answer, proceed only with independent work whose requirements are already clear.

Research further when needed. Prefer official documentation, model cards, library source, and original papers. Distinguish documented behavior, code inspection, experiments, and assumptions. Record project-relevant findings in [docs/note/](docs/note/README.md), and update its index whenever a note is created, revised, superseded, or invalidated. The index is the research-note manager: it explains what each note covers, why it exists, where it is used, and its verification status. It is not an extra inference agent.

## 3. Inspect the codebase, then produce a detailed plan

Once the requirements are sufficiently clear, read the relevant code, callers, tests, configuration, dependency manifests, and existing documentation carefully. When a repository or milestone begins as documentation-only, identify the missing implementation honestly; do not invent upstream modules or claim to have read files that do not exist.

Map proposed changes to the actual codebase. Inspect unfamiliar code before using or modifying it. Research unclear library behavior; ask the user if product or architectural ambiguity remains after inspection. Keep useful findings in research notes.

Before implementation, write a detailed plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md), including affected modules, interfaces, configuration changes, failure handling, tests, documentation, risks, and delivery steps. Update [tasks/STATUS.md](tasks/STATUS.md) as work proceeds.

Verify every external library function or class you rely on: confirm that it exists in the selected version, inspect accepted arguments and return types, and confirm relevant device, dtype, and lifecycle behavior. Record the evidence and selected version. Do not invent parameters, copy incompatible examples, or label a configuration as tested without running it.

## 4. Use an isolated Python environment for all implementation and tests

Python is the primary project language. Before installing any dependency or running implementation tests, create or select a project virtual environment, normally `.venv/`, and confirm that the active interpreter and pip belong to it.

Worktrees of this same project reuse the canonical project `.venv` read-only when dependencies are compatible; do not duplicate environments or install packages merely because a new worktree is created. Each worktree still owns its source, temporary files and caches. Select its source explicitly, disable user-site packages and shared dependency bytecode writes, and assert application import origins (including child processes and copied-source tests). Only PM coordinates separately approved shared dependency changes. A demonstrated dependency conflict requires an explained, approved separate project-local environment, never a global installation.

Install dependencies only inside the virtual environment. Never install into the operating-system Python, the base environment, a global user site, or another project's environment. Do not use `sudo pip`, global `pip install`, or a workaround that bypasses environment isolation. Prefer the environment's explicit interpreter path and `python -m pip`. If the environment cannot be created, report the blocker instead of installing globally.

The project virtual environment must not inherit or rely on system or user site-packages as a substitute for declared project dependencies. Every package installation, wheel build, source build, and compiled-library build must run through the project environment and place its download cache, build cache, temporary trees, build-isolation environments, wheelhouse, built wheels, and compiled outputs under the project root. Configure and verify the supported cache, temporary-directory, and build-output settings for package managers, build tools, and subprocesses before invoking them. If a required tool cannot keep these artifacts inside the project, stop and report the blocker rather than writing to an operating-system temporary directory, user-home cache, global cache, or another project.

Separate CPU and GPU dependency profiles when necessary. Record actual tested versions and relevant driver/runtime details; do not fabricate a lockfile or infer compatibility from model names. See [docs/dependencies-and-environments.md](docs/dependencies-and-environments.md).

The entire project must support both Windows and Linux. Keep application contracts and provider protocols platform-neutral. Use cross-platform Python APIs and explicit platform adapters for virtual-environment executables, native binaries, process termination, path normalization, permissions and accelerator discovery; do not embed one operating system's path separators, shell syntax, executable suffixes, signals or temporary-directory behavior into shared logic. Native runtime artifacts and dependency locks may differ by OS, architecture and accelerator, but their manifests must identify that platform explicitly and reject an incompatible artifact set. Run the CPU suite on both Windows and Linux in CI: Ubuntu on every code push and pull request, and the Windows leg (with Ubuntu) through a manual workflow dispatch whenever a feature is complete and before a release (user decision 118, 2026-10-02). Hardware- or OS-specific live tests must remain separately reported and `not_run` on unavailable targets rather than being inferred from another platform.

## 5. Implement complete, configurable behavior

Implement production-oriented behavior with readable Python, appropriate type annotations, explicit contracts, input validation, useful errors, bounded retries, structured logs, resource cleanup, and tests. Prefer maintainable components over unnecessary frameworks or excessive abstractions.

Do not hardcode deployment or user-controlled choices in application logic. Expose model paths, providers, endpoints, device selection, GPU counts, worker limits, precision, thresholds, sizes, budgets, seeds, timeouts, directories, and relevant inference settings through validated configuration and documented overrides. Stable protocol constants and explicit safety invariants are not user settings; documented configurable defaults are allowed. Never hardcode secrets, machine-specific paths, fixture outputs, or task-specific answers.

### Configuration audit gate

Treat configuration as a release contract, not a cleanup item. For every new or changed service/backend, explicitly inventory model family/variant/task/format, local and external provider choice, paths and endpoints, device/GPU topology, dtype, RAM/VRAM, worker/concurrency/batch limits, image geometry, steps/guidance/strength/seed, retries/deadlines, cache/temp/output directories and lifecycle policy. A user-controlled value must live in validated configuration, appear in the relevant example/profile and be override-tested with at least one non-default value. Profile-specific operational defaults belong in configuration files rather than hidden source-model field defaults whenever omission could materially change cost, resource use, quality or deployment behavior.

Hardcoded values are allowed only for named wire/schema constants, immutable approved artifact identity, bounded parser/protocol limits or explicit security/safety invariants. Document the category and reason where it is not obvious. Do not disguise a deployment choice as a safety invariant, infer a model from a filename, or silently fall back when a field is absent. Before handoff, audit the changed runtime path for literals and report each retained literal as exactly one of configurable, protocol-bound, artifact-bound, safety-bound, test-only or defect. A task is not complete if that audit, example configuration and override/failure tests are missing.

#### Blocking evidence required in every runtime task

- The task brief must contain a **Configuration impact** section naming affected settings, their schema/source-of-truth files and relevant profiles. `None` is valid only with a concrete reason.
- The handoff must contain a **Configuration audit** table with one row per changed operational value: value or behavior, configuration path, validation, example/profile, non-default override or failure test, and retained-literal classification.
- Any unclassified runtime literal, undocumented material default, ignored configured field, platform-specific hidden value or setting without an override/failure test is a release-blocking defect. The reviewer must return the task rather than infer that the value is harmless.
- The PM must copy the configuration impact into dependent agent assignments and record unresolved findings in `tasks/STATUS.md`; concise handoff does not permit omitting this gate.
- Use [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md) so the required fields remain visible at assignment and review time.

Do not ship a required function as an empty body, a success-shaped mock, a `TODO`, or an unimplemented placeholder. Missing credentials or hardware may block live tests, but do not justify replacing the required backend implementation with a stub. Report missing information, unsupported capabilities, and unfinished work truthfully. Test doubles belong only in explicitly labeled tests.

Comments and docstrings must be English, concise, and useful. Do not add decorative separator comments such as repeated hyphens or equals signs. Explain intent, constraints, and tradeoffs instead of adding boilerplate narration. Required legal notices and licenses must be preserved.

Assume another reviewer, including Codex or Cursor, will inspect the changes. Self-review correctness, API usage, edge cases, configuration, security, maintainability, tests, and documentation before handoff. Do not claim that another agent has reviewed work unless it actually has.

## 6. Keep all project artifacts inside the project root

Every artifact created, downloaded, cached, built, or managed by project commands must remain under `<project_root>`. This includes checkpoints, GGUF files, multimodal projectors, tokenizers, processors, auxiliary models, embedding indexes, model and package caches, download staging, temporary files and directories, wheelhouses, built wheels, compiled libraries and extensions, build directories, runtime intermediates, and generated outputs. Use explicit project-local locations such as `<project_root>/models/`, `<project_root>/.cache/`, `<project_root>/.tmp/`, `<project_root>/.venv/`, `<project_root>/wheelhouse/`, and project-local build/output directories as appropriate. Never use a user-home directory, operating-system temporary directory, global cache, shared package cache, or another project as a fallback.

Paths remain configurable only within the project root. Resolve and validate containment after normalizing paths and resolving symlinks or junctions where supported. An explicitly supplied model, cache, temporary, wheel, build, or output path outside the project root is invalid and must fail clearly; do not silently replace it with another path or write there. If required artifacts are missing and the configured provider supports downloading, download into the validated project-local location only when download policy, network permission, access credentials, license terms, and storage permit it. Otherwise fail with precise setup instructions. Configure all relevant libraries and subprocesses so they cannot silently populate global, home-directory, or operating-system caches and temporary locations.

Every self-hosted model service must use its configured project-local model file or directory before attempting acquisition. Validate the local artifact against the exact approved repository, revision, filename, size, hash and platform manifest as applicable; a configured path is not trusted merely because it exists. If the required local artifact is absent, acquisition may use only the pinned source and allowlist and only when the explicit download, network, credential, license and storage policy permits it, writing to that same validated project-local destination. If local verification or every approved acquisition attempt fails, return a clear setup error to the user. Never silently substitute a different model, source, quantization, path or global cache. External services accept only their versioned network protocol and endpoint configuration; they never treat a filesystem path on either host as shared storage.

A hosted Gemini model has no local checkpoint to download; this exception does not permit any local request artifact, cache, temporary file, or downloaded component to escape project storage. System drivers and externally managed runtimes are prerequisites to inspect, not project artifacts to install or modify. Exclude weights, caches, temporary/build artifacts, credentials, and private image data from Git. See [docs/model-storage.md](docs/model-storage.md).

Delete temporary files as soon as their work is finished (user requirement, 2026-10-01). Project-local placement does not make scratch data permanent. Before handoff, every agent removes the temporary trees it created under `.tmp/`: pytest basetemps, mutant and copied-source suites, per-run mypy/pycache/tool caches, OS-temp redirects and generated test credentials. It keeps only the small reports its handoff cites, such as logs, manifests and review markdown. A test that restricts directory permissions must restore them in teardown so the tree stays removable. After an integration is pushed and CI is green, the PM removes the integrated worktree and its `.tmp` tree, archiving only the cited reports under `.tmp/pm-archive/`. Never delete `models/`, `.venv/`, `.secrets/`, evidence under `runs/`, a ledger, or a tree that a running task still uses. Report the space reclaimed, and anything that could not be removed.

Runtime credentials supplied by the user belong only in ignored files under `<project_root>/.secrets/`. Treat their contents as opaque: agents and shell/review tools must never open, display, search, copy, hash, stage or place them in tool output. The user should create them locally and provide only the path. Only project Python code may load the required credential at runtime and pass it directly to the appropriate SDK without logging, persistence or global export. Tests use dummy test-owned values and never access real secret files. See [.secrets/README.md](.secrets/README.md).

The restriction is on inspecting or exposing credentials, not on authorized runtime use: project Python may load and use the supplied files. Permission to load a key does not expand provider-call budgets. The separately approved loopback smoke mode uses generated dummy credentials only; it must not relocate, copy or fall back to real credentials.

## 7. Test within the available environment

Treat the coding agent's current execution environment as CPU-only unless hardware is actually detected and authorized for use. This is separate from the user's 8GB development GPU and the later H200 server.

Write tests for all implemented behavior. Run bounded CPU-friendly unit, contract, configuration, geometry, state, and failure-path tests by default. Use tiny synthetic fixtures and explicit test doubles where appropriate, but never report them as live model inference. Do not automatically download large models, run heavy inference, perform long training, or call paid services during the default test suite.

Keep mutation testing targeted (user requirement, 2026-10-01). Mutants check that the tests for this change can fail. They are not a repeated regression suite.
- **Implementer:** write mutants only for the lines it changed and the findings it fixed, usually about 3-10. Replay an earlier mutant only when this attempt changed the code that mutant targets.
- **Reviewer:** do not rerun the author's whole runner. Check a small sample of the author's results, and add at most 3 mutants of its own, aimed at the riskiest changed code.
- **Each mutant run:** use only the focused tests that cover its target. Use no broad replays and at most 2 parallel workers.
- **Recording:** record each mutant replay that was not needed as `not_run` with its reason; that is not a gap. Mutants never substitute for tracked regression tests.

If training is actually within the assigned scope, provide a tiny CPU smoke-training test that exercises the real training control flow with bounded steps and synthetic data; do not add training to this inference project just to satisfy a general testing rule.

Provide simple, documented GPU smoke scripts for user-run server validation. They must use the actual selected implementations when live mode is chosen, write artifacts and environment metadata, and fail or skip transparently when prerequisites are missing. Distinguish unit, mock/contract, replay, CPU live, GPU live, cloud live, quality review, and performance results. A compile check or HTTP 200 is not proof of correct editing. See [tests/CPU_GPU_TEST_PLAN.md](tests/CPU_GPU_TEST_PLAN.md).

## 8. Design GPU-capable workloads for one or multiple GPUs

Every GPU-capable script must support Single-GPU and Multi-GPU operation where the assigned workload admits it, with automatic discovery and/or explicit configuration of GPU IDs, GPU count, worker count, and execution strategy. The user must not have to edit source code to change the number of GPUs.

For independent workloads such as preprocessing, embedding, caching, segmentation across images, and batch inference, prefer a dynamic task queue and worker pool instead of static dataset slicing. Workers acquire compatible tasks as resources become available. Respect task dependencies, per-device memory limits, model residency, output ownership, and bounded retries. Do not split a coupled scene-edit operation into independent masks merely to occupy more GPUs. Multi-GPU throughput does not guarantee lower latency for a single edit.

Every project service must accept multiple concurrent requests and demonstrate non-sequential execution through safe overlap, compatible dynamic micro-batching, and/or parallel workers. A bounded queue that always executes eligible independent requests one-by-one is not sufficient. On one constrained GPU, concurrent admission plus measured micro-batching is acceptable; on multiple GPUs, independent batches should be assigned dynamically to parallel device workers. Concurrency remains bounded by validated memory, deadlines and backpressure, and must not create simultaneous incompatible heavy-model residency. If a backend cannot safely overlap or batch a requested workload, expose the real capacity/unsupported result rather than silently serializing it. CPU tests and live service evidence must verify concurrency behavior separately from request acceptance. Every project service (correction, VLM, SAM, each editor, knowledge/embedding) must be deployable on its own host or cluster. It starts from its own validated profile and reaches other services only through their versioned network protocols. Every non-loopback hop uses HTTPS and a service key that the receiving service checks. A service never depends on a shared filesystem or on another service's process. Services that share one GPU on a host coordinate only through an explicitly configured host-local GPU lease.

Every offline/self-hosted GPU service, including VLM, segmentation, embedding and image editing, must scale from the current one-GPU profile to multiple configured GPUs without source edits. Use every selected compatible GPU up to validated worker, memory and queue limits: dynamically dispatch independent batches across per-device workers, retain compatible micro-batching within each worker, and use backend-supported model sharding only when one request genuinely requires it. A configured GPU must not be silently ignored; report the effective topology and fail clearly when the requested topology is unsupported. This is a design and test requirement, not a claim that multi-GPU live inference has already been measured.

For training, when training is in scope, support DDP and/or FSDP as appropriate. If the model or training state cannot fit on one GPU, use DeepSpeed or an equivalent supported sharding approach. Do not present DDP replication as model sharding. Validate compatibility rather than blindly combining strategies. Large-model inference must likewise use a supported sharding/offload strategy or report a clear capability limit; an independent worker pool does not shard one oversized model.

Use the same scheduler design with one worker for the 8GB profile. CPU-only smoke tests must exercise scheduling logic without pretending that real multi-GPU execution occurred. See [docs/gpu-execution.md](docs/gpu-execution.md).

Do not leave project-owned models, GPU allocations, CPU workers, local servers or memory-heavy processes resident when they have no runnable or in-flight task. Default to load/start on demand and unload/stop immediately when the owned queue drains, including after success, failure, timeout, cancellation and tests. Release file handles, shared/pinned memory, worker pools and device allocations through the backend's supported lifecycle; cache-clearing alone is not proof that another process released VRAM. Agents must terminate every development server, worker and subprocess they start before handoff. A warm pool is permitted only through an explicit user-approved profile with bounded RAM/VRAM/CPU budgets and an idle timeout; never enable it implicitly.

## 9. Update documentation and record decisions continuously

Update README.md, AGENTS.md, CLAUDE.md, relevant design/setup documents, prompt contracts, examples, and dependency manifests whenever implementation changes affect them. Maintain `requirements.txt` for the implemented project; if the actual codebase intentionally uses `requirement.txt`, preserve or explicitly migrate that convention and document it. Never maintain conflicting duplicate dependency lists. Treat the tested Sprint 1 foundation lock separately from future AI runtime profiles; do not claim Qwen/SAM/editor compatibility from the foundation environment.

Continuously update [implementation-notes.md](implementation-notes.md), not only at the end. Record decisions not specified by the task, required deviations, discovered assumptions, tradeoffs, rejected alternatives, risks, evidence, consequences, and anything the user needs to know. Link relevant research notes, changed files, and tests. Do not describe a proposal as an approved requirement or an unrun test as evidence.

Research notes belong under `docs/note/`; update [its index](docs/note/README.md) with purpose and usage. Update [tasks/STATUS.md](tasks/STATUS.md) and the final test report with truthful status. Keep completed, blocked, failed, skipped, and not-run work distinct.

Read [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) before starting a task. When a mistake recurs or takes several attempts to fix, append its symptom, root cause and prevention rule there in the same change set, so later agents, developers and the PM do not repeat it.

## 10. Preserve the project-specific correction requirements

Implement the task described in [docs/architecture.md](docs/architecture.md) and [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md). Keep the existing prompt-enhancement/generation pipeline separate; this phase accepts its generated image and original prompt.

Use Qwen3.5-2B GGUF with the correct multimodal projector, called through the `openai` Python library at the configured self-hosted endpoint. Managed-local mode owns a loopback service; an external microservice may run on another backend only through an explicit HTTPS endpoint, opaque project-local service credential and the same validated protocol. Do not assume localhost, silently fall back to a public provider or claim ownership of remote artifacts. Use SAM 3 through Hugging Face Transformers with `Sam3Model` and `Sam3Processor`, not the original repository API disguised as a Transformers backend. Implement both Gemini editing and a real local editing adapter with explicit capability differences.

Keep local editing behind a versioned provider-neutral service and backend capability interface. The approved initial SDXL inpainting backend must not couple orchestration to SDXL-specific arguments; future Qwen Image Edit, FLUX.2 or other compatible backends plug in through explicit adapters and truthful mask/reference/canvas capabilities. A stronger-model agent (a Codex GPT-6 Luna subagent, or on Claude Code a Claude Opus 5.5 agent) may simulate a stronger VLM during user-authorized development evaluation, but its reviewed artifacts are replay evidence rather than a deployable runtime service. Label that evidence explicitly with the simulating model and never ship a success-shaped fake simulation endpoint. Preserve the recorded model identity of earlier GPT-5.6 Luna evaluation artifacts.

Qwen-Image-2.1 editing must be a separately deployable service reached by the correction pipeline through a configured OpenAI-compatible Images Edit network endpoint, whether the provider is managed WeeLLM, external SGLang Diffusion or external vLLM-Omni. Do not bypass that boundary with a managed-only private editor protocol or assume the three runtimes share undocumented fields, reference limits, concurrency or model-loading behavior. Upload source and every ordered reference as actual image bytes; bind exact provider/runtime/model identity and qualify each endpoint separately before advertising editing capability.

Self-hosted editor model loading must accept explicitly selected project-local artifacts in either a complete Diffusers repository/snapshot layout or an architecture-specific single-file component layout used by Hugging Face/ComfyUI, including supported safetensors and GGUF variants. This requirement applies across implemented FLUX.2 and Qwen Image family adapters, not only FLUX.2 Klein. Treat family, variant, task, quantization and format as separate validated identities. Before compute, verify the companion configuration and tokenizer/text-encoder/VAE/scheduler closure, original key convention, exact remapped tensor names and shapes, and complete required-key coverage. File extension or filename alone is not format detection. A loader may advertise only combinations implemented and qualified by its explicit adapter; otherwise return a precise unsupported/setup result. Never silently reinterpret, convert, relabel or substitute a checkpoint, and never use a Diffusers pipeline-level GGUF load where the pinned library supports GGUF only at the component/model level.

Qwen3.5-2B remains the first VLM for every Sprint 4 evaluation case. Permit only the normal call and at most one bounded schema-repair or re-evaluation before using stronger-model simulation, and only when Qwen still fails response, schema validation or the fixture's trusted mandatory-expectation coverage. Preserve the failed Qwen evidence; simulation is not a transparent fallback.

Handle objects, attributes, counts, identity, relations, events, global context, and negation. Do not build the core around clothing slots or exact keyword matching. Reference examples are not universal standards. Missing objects require host-region or placement logic; SAM cannot segment an object that is not present.

Do not paste reference assets. The baseline also disallows hidden generated-region reinsertion or copying source pixels onto a candidate to conceal preservation failures. The user-selected `deterministic_composite` strategy is a narrow, provenance-visible exception: retain the raw candidate, composite only inside the approved support mask, bind source/mask/raw/final hashes, and verify zero decoded-pixel mismatch outside the mask. Never treat that composite as evidence that the editor itself preserved those pixels. Gemini mask guides are soft hints, not certified native hard masks. Preserve backend capability boundaries and reject unsupported strict requirements. Do not silently substitute models, drop mandatory references or requirements, expand edit permissions, or use cloud fallback.

The current scope is inference and correction, not mandatory fine-tuning. Retain no-op, review, unsupported, and failure paths. Never claim the entire system is correct merely because schemas validate.

## 11. Commit and push completed, reviewed work

After implementation, appropriate tests, self-review, and documentation updates, inspect the diff, ensure secrets and model files are excluded, and commit the intended changes. Then push to the user's confirmed GitHub repository and branch using the available authorized credentials.

Do not guess the remote, create a public repository, change visibility, force-push, rewrite shared history, bypass branch protection, or push unrelated user changes. If the destination, credentials, or permission is missing, ask the user and record the exact blocker; finish independent local work without inventing a successful push. A documentation-editing request alone is not authorization to publish to an unspecified repository.

Commit messages must be English and must not include a `Co-Authored-By:` trailer or automatic agent/provider attribution. Inspect hooks or tooling that might append it to new commits. Do not falsify the Git author, impersonate another contributor, remove required legal attribution, or rewrite existing history for this purpose.

Report the actual branch, commit identifier, and push outcome, plus tests run, tests not run, and remaining limitations. Never claim that code was committed or pushed without evidence.

## 12. Start and finish checkpoints

Start by reading this file, [README.md](README.md), [docs/README.md](docs/README.md), [contracts/README.md](contracts/README.md), and [prompts/README.md](prompts/README.md). Inspect the target codebase, clarify blockers, research as needed, and prepare the detailed plan before implementation.

Finish only with a scoped report of implemented behavior, actual commands and tests, configuration/setup needs, changed files, unresolved issues, quality/performance evidence, and Git delivery status. Keep these rules synchronized in AGENTS.md and CLAUDE.md. Applicable system and workspace instructions remain authoritative; these project rules do not override them.

## 13. Operate as a stateful production project manager

The primary agent acts as project manager for a production AI team and preserves continuity across Developer, QA, BA, AI Engineer and DevOps work. The project is not a collection of disconnected tasks. Maintain [tasks/PROJECT_CONTEXT.md](tasks/PROJECT_CONTEXT.md) as the compact authoritative snapshot and update it after each completed task or milestone with the objective, state, completed and active work, important decisions or proposals, open risks, affected files, assumptions and the next-agent essentials.

Use the project states `INIT`, `DISCOVERY`, `PLANNING`, `IMPLEMENTING`, `TESTING`, `REVIEWING`, `READY TO RELEASE`, `DONE` and `BLOCKED`. A task assignment must identify its name, responsible role, objective, concise context, scope, expected output, acceptance criteria, constraints, security cautions, **Configuration impact** and required handoff. Do not make a new agent reread the complete history when the snapshot and task-specific sources are sufficient.

Every completed delegated task must report what was done, the result, important changes, decision reasons, problems or risks, remaining work, the required **Configuration audit**, and concise context for the next agent. Every cross-agent handoff must explicitly contain: **Current status**, **What was already done**, **What the next agent must do**, and **What must not be repeated**. If a report omits these, obtain or reconstruct the summary before assigning dependent work.

Prefer concise task-specific context and reuse recorded evidence instead of repeating research. Keep secrets, full private images and unnecessary request payloads out of snapshots and handoffs. Distinguish user-confirmed requirements, PM proposals, agent findings and live-tested evidence. Do not promote a proposal to an approved requirement without the user's decision.

Use delegation economically. The primary PM should complete small, bounded and low-risk work directly when it does not need specialist investigation, independent review or meaningful parallel execution. Do not create an agent handoff for a typo, a short read-only inspection, a straightforward documentation/configuration update or an obvious local fix merely to satisfy role labels. Delegate only when task complexity, independent QA, specialized expertise or real parallelism is likely to outweigh the context and usage cost, and keep the active agent set to the smallest useful number. Direct PM work remains subject to the same tests, review, state updates and handoff evidence as delegated work.

When multi-agent model selection is available, route delegated work by the user-approved policy below (2026-10-01). It optimizes usage on both hosts without lowering the quality gates. Use exact model IDs:

| Family | Model and ID |
|---|---|
| Claude | Sonnet 5.5 (`claude-sonnet-5-5`), Opus 5.5 (`claude-opus-5-5`), Fable 5.1 (`claude-fable-5-1`) |
| Codex | GPT-6 Luna (`gpt-6-luna`), GPT-6.1 Sol (`gpt-6.1-sol`), GPT-6 Astra (`gpt-6-astra`) |

**Implementation ladder.** Task difficulty selects the starting tier. Escalate only after the current tier has used its attempt budget, or after a concrete unresolved blocker or failed approach is recorded in the task handoff. Difficulty alone never justifies skipping a tier during a task. Mode "with Codex" is the default; "Claude only" applies when Codex is unavailable.

| Tier | Starting difficulty | With Codex | Claude only |
|---|---|---|---|
| 1 | Easy or medium | Luna, at most 2 attempts | Not used; start at tier 2 |
| 2 | Medium or moderately hard, or tier 1 failed | Sol 6.1 and Sonnet 5.5, at most 4 attempts: 2 by one model, then 2 by the other | Sonnet 5.5, at most 3 attempts |
| 3 | Hard, or tier 2 failed | Opus 5.5, at most 4 attempts | Opus 5.5, at most 4 attempts |
| 4 | Only after tier 3 failed (very costly) | Astra and Fable, at most 2 attempts: 1 by one model, then 1 by the other | Fable 5.1, at most 2 attempts |

After tier 4 the task is `BLOCKED` and returns to the user. In tier 2, Sol 6.1 goes first by default; this balances usage across the two hosts, and the Codex sandbox denies `.secrets` at the ACL level. Sonnet 5.5 goes first when the task needs Claude Code-specific tools, or when the tier-1 failure points to the Codex environment. In tier 4, Astra goes first for code-heavy, web-search or execution work; Fable goes first for reasoning or design. Both hosts provide web search, shell, file, browser and subagent tools, so choose by usage balance and these rules, not by an assumed capability gap. Claude web fetches can return a summarized page; quote exact upstream source only from a raw file read.

**Independent review.** Every delegated change is reviewed by fresh agents that did not write it. A reviewer is never weaker than the implementer, and a stronger model reviews Luna's work. High-risk work covers security, evidence binding, authorization, GPU or process lifecycle, and architecture.

| Implementer | Required review |
|---|---|
| Luna, easy task | Sonnet 5.5 (cross-family) |
| Luna, medium task | Sonnet 5.5 (cross-family) |
| Sol 6.1 | Sonnet 5.5 (cross-family); for high-risk work a fresh Sol 6.1 and Opus 5.5 |
| Sonnet 5.5 or Opus 5.5 | Sol 6.1 (cross-family), plus a fresh Opus 5.5 for high-risk work |
| Astra or Fable | As for the implementer's family above |
| Any model, Claude-only mode | A fresh Claude agent at least as strong as the implementer |

Use Astra or Fable as a reviewer only when it is truly necessary and the change is critical.

**No redundant verification** (user requirement, 2026-10-01). Each check runs once for the same bytes. A repeat must be able to find something new.
- **Hash-verified results are reused.** Once a reviewer has verified the frozen manifest hashes, it does not rerun the author's whole focused suite. It runs only the test files that cover the delta, plus its own probes. Ruff and mypy run once by the author and once by the PM at integration. A reviewer reruns them only on concrete suspicion.
- **Fixed probes become tracked regressions.** Once a reviewer probe is converted into a tracked test, later attempts and reviews do not rerun the old probe suites. They rely on the tracked test and record the probes as `not_run` (superseded).
- **The fix size sets the effort.**
  - A finding that only touches wording, documentation or a claim is fixed directly by the PM at integration, or recorded as a residual. It does not consume an implementer attempt or a ladder escalation.
  - A P3 code fix gets one fresh reviewer, cross-family where possible.
  - Two reviewers are required only for high-risk work (its first review, its P0-P2 fixes and its final integration candidate). Other work gets one fresh reviewer that is at least as strong as the implementer, cross-family where possible (user decision 120, 2026-10-02).
- **The Ubuntu CI run of each push is the canonical full suite** (user decision 120, 2026-10-02). The PM runs only lint, mypy and the test files that cover the integrated delta locally, then pushes and reads CI once. If CI fails, the PM fixes or reverts on main before any other push. Under user decision 124 (2026-10-02), code pushes are held until the end of Plan R2 and then run CI once (Windows and Ubuntu). Until then the PM integrates locally with lint, mypy and the delta's tests, and runs the local full suite once at code freeze, before the final GPU batch. Docs-only pushes stay allowed. Worktrees never run the full suite.

**Single-pass review** (user requirement, 2026-10-01). Review loops are expensive. A failed attempt usually means the first review missed something, not that the implementer was careless. So the review must find everything in one pass, and every finding must be proven.

1. **The first review is exhaustive.**
   - The first review of a candidate covers every dimension in one pass: correctness, edge and failure paths, security and secrets, evidence binding, configuration audit, lifecycle and cleanup, tests and docs.
   - It reports all findings at once.
   - Its report includes a coverage table that lists what was checked and how, including the dimensions with no finding.
2. **Each finding is proven and reasoned step by step.** It lists:
   - severity and file:line;
   - the exact steps taken: commands, inputs, and the test or probe run;
   - the observed and the expected result;
   - why it matters;
   - a minimal fix;
   - its status: `reproduced` or `reasoned`. A `reasoned` finding shows the full code path.
   An unproven suspicion, a style preference or a nit is reported as a non-blocking note, never as a finding.
3. **Only real defects block.**
   - P0-P2 findings block.
   - A P3 never fails an attempt; it follows the effort rules above.
   - A finding blocks only if the reviewer can name the concrete wrong result it causes.
4. **The PM triages before any fix.**
   - The PM merges both reviewers' findings into one deduplicated fix list.
   - It rejects findings that lack the proof in point 2, and items that are style-only.
   - It confirms the severity.
   - The implementer then fixes the whole list in one attempt.
5. **A re-review covers only the delta.** A re-review checks two things only:
   - that each listed finding is fixed;
   - that the changed lines introduce no regression.
   An issue in unchanged code that the first review could have found does not fail the attempt. The exception is a P0/P1, which still blocks; it is logged as a review miss. Otherwise it is recorded as a residual or queued as a separate task.
6. **Missed findings do not count against the implementer.** An attempt that fails only on such missed findings does not consume the implementer's ladder budget.

**Lean delivery** (user requirement, 2026-10-01). Each attempt should land complete and reach review only once.
- **Implementer self-review.** Before handoff, the implementer runs the single-pass review checklist on its own diff: every dimension, every acceptance criterion and every Configuration audit row. It fixes what it finds, and states in the handoff what it checked.
- **Docs once, at acceptance.** An intermediate attempt records its changes only in its task file. The accepted attempt updates the repository documentation once, or the PM does it at integration. That documentation covers README, `docs/`, research notes and their index, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md`. Code comments and docstrings stay correct in every attempt, and no attempt may leave a document that contradicts the code it changes.
- **Short handoffs.** The final handoff message is about one page:
  - the result;
  - a table of checks;
  - the Configuration audit summary;
  - not_run items;
  - the four required labels.
  Full commands, mutant lists and audit rows live in the task file.

**Advisory consultation.** The PM may consult Astra or Fable only on a high-impact, hard-to-reverse decision or plan (architecture, security, evidence, contract break), and only after its own analysis still leaves real doubt. Make one consultation per decision: Astra when the question needs code reading or web search, Fable when it needs reasoning only. Record the answer as advisory input, never as a user decision.

This policy replaces the earlier per-task ladders (decisions 87 and 88). Attempts already spent on an in-flight task count toward the matching tier. Historical records keep the model names that actually ran, for example GPT-6 Sol (`gpt-6-sol`). Select reasoning effort and preloaded skills separately for each task based on uncertainty, risk and required depth; use the lowest effort that can credibly meet its acceptance gate and increase it when evidence shows that more analysis is needed. On Claude Code the delegation tool selects only the model per call, so every delegated task uses a checked-in `.claude/agents/*.md` definition whose frontmatter fixes `model` (an exact model ID, not a host alias that can silently change), `effort` and `skills`; add a new definition instead of reusing one with a different effort. Preload the project skills a task needs (`config-audit` for runtime changes, `gpu-live-run` for live GPU work, `handoff-report` for every delegated task) and review skills for independent QA. Record the host, model, agent definition, task difficulty, reasoning effort, skills and the reason for that effort in each new assignment. Do not retroactively claim a specific model or effort for historical or already-running agents when it was not explicitly set. If a requested model, effort or skill is unavailable, or the host lowers the effort, report that constraint rather than silently changing the assignment. This policy applies to future work and does not relabel historical agent results, including earlier GPT-5.6 and GPT-6 Luna evaluation artifacts. Model or effort preference does not replace economical delegation, task decomposition, verification or review. Start implementation only after an explicit user command; requested discovery, research and documentation may proceed within their stated scope.
