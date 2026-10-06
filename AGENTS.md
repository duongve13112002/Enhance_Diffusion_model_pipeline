# Agent Working Rules and Project Mission

Documentation release: 0.21. Updated: 2026-10-06.

AGENTS.md and CLAUDE.md hold the same complete rules and must stay byte-identical. Update and validate both in one change set. Neither file is a pointer to the other. Also apply the parent-workspace instructions, and reconcile them rather than overwrite another repository's rules.

## Non-negotiable gates

> [!IMPORTANT]
> **Before any runtime edit:** copy [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md) into the task handoff and complete its `Configuration impact` section.
>
> **Before completion:** provide the row-by-row `Configuration audit` and its tests.
>
> A missing row, an ignored setting, a hidden material default or an unclassified literal fails the task. It is not follow-up cleanup.

## 1. Language

- **With the user:** use the language of the current conversation.
- **Everything else is English:** repository documents, research and implementation notes, code, identifiers, comments, docstrings, configuration text, test names and commit messages.
- **Exceptions:** use another language only where the task needs it, such as a user prompt, a multilingual fixture, an exact quotation, a proper name or text inside an edited image. Keep such data verbatim; never translate user evidence to satisfy this rule. Runtime prompt instructions default to English.

## 2. Understand before changing

- **Analyse first.** Break the request into intended behaviour, inputs and outputs, constraints, acceptance criteria, risks and missing information. Give a short analysis and an actionable plan with reasons and evidence, not a long speculative narrative.
- **Ask about ambiguity.** Ask before implementing behaviour that depends on an ambiguous requirement. Never silently guess product semantics, edit permissions, model identity, API behaviour or deployment settings. While waiting, do only independent, clear work.
- **When the user has said they are away, never block on a question.** Make the conservative, reversible choice, log it in `tasks/STATUS.md` as "PM decision pending user review", put the question in plain chat text, and continue.
- **Research.** Prefer official documentation, model cards, library source and papers. Keep documented behaviour, code inspection, experiment and assumption distinct. Record findings in [docs/note/](docs/note/README.md), and update its index (purpose, usage, verification status) whenever a note changes.

## 3. Inspect, then plan

- **Read before changing.** Read the relevant code, callers, tests, configuration, manifests and docs. Never invent modules or claim to have read files that do not exist. In a documentation-only repository, identify the missing implementation honestly.
- **Plan in the repository.** Write the detailed plan in [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md): modules, interfaces, configuration, failure handling, tests, docs, risks and steps. Keep [tasks/STATUS.md](tasks/STATUS.md) current.
- **Research gate (user rule, 2026-10-06).** Every brief names the questions to answer from primary sources before code (`Research required before code`), and every handoff carries a `Research evidence` table (source and version, raw or summary, finding, evidence class) per [tasks/AGENT_TASK_TEMPLATE.md](tasks/AGENT_TASK_TEMPLATE.md). Reuse existing notes instead of repeating research. A missing table fails the handoff, and reviewers check it first.
- **Verify every external function or class you use** in the selected version: its existence, arguments, return types, and device, dtype and lifecycle behaviour. Record the evidence and the version. Never invent parameters, copy incompatible examples, or label an untested configuration as tested.

## 4. Python environment and platforms

- **Project environment.** Use the project `.venv` and confirm that its interpreter and pip are active. Install only into it, through `python -m pip`.
  - Never install into system or global Python, the user site or another project.
  - Never rely on system or user site-packages.
  - If the environment cannot be created, report the blocker.
- **Worktrees** reuse the canonical `.venv` read-only. Each worktree owns its source, temporary files and caches.
  - Disable user-site packages and dependency bytecode writes, and assert the `image_correction` import origin, including in child processes and copied-source tests.
  - Only the PM coordinates an approved dependency change.
  - A proven conflict needs an approved project-local environment, never a global install.
- **Builds.** Download and build caches, temporary trees, build-isolation environments, wheelhouses, built wheels and compiled outputs stay under the project root. Configure and verify the cache, temp and output settings of package managers, build tools and subprocesses before invoking them. If a tool cannot comply, stop and report.
- **Profiles.** Keep CPU and GPU dependency profiles separate. Record the tested versions and driver details. Never fabricate a lockfile or infer compatibility from model names. See [docs/dependencies-and-environments.md](docs/dependencies-and-environments.md).
- **Windows and Linux are both supported.**
  - Keep contracts and protocols platform-neutral, and use explicit platform adapters for virtual-environment executables, native binaries, process termination, path normalization, permissions and accelerator discovery. Never embed one OS's path separators, shell syntax, executable suffixes, signals or temp-directory behaviour in shared logic.
  - Native artifacts and locks may differ by OS, architecture and accelerator, but their manifests must name that platform and reject an incompatible set.
  - **CI:** Ubuntu runs on every code push and pull request. Windows plus Ubuntu runs by manual dispatch when a feature completes and before a release (decision 118).
  - Report OS- or hardware-specific live tests separately, and mark them `not_run` on unavailable targets rather than inferred from another platform.

## 5. Complete, configurable behaviour

- **Production quality.** Write readable, typed Python with explicit contracts, input validation, useful errors, bounded retries, structured logs, resource cleanup and tests. Avoid needless frameworks.
- **No hardcoded deployment or user choices.** Expose through validated, documented configuration:
  - model paths, providers and endpoints;
  - devices, GPU counts and worker limits;
  - precision, thresholds, sizes, budgets and seeds;
  - timeouts, directories and inference settings.

  Stable protocol constants and explicit safety invariants are not user settings, and documented configurable defaults are allowed. Never hardcode secrets, machine-specific paths, fixture outputs or task-specific answers.
- **Configuration audit gate.** For every new or changed service or backend, inventory:
  - model family, variant, task and format;
  - provider, paths and endpoints;
  - device topology, dtype, RAM and VRAM;
  - workers, concurrency and batch size;
  - geometry, steps, guidance, strength and seed;
  - retries and deadlines;
  - cache, temporary and output directories;
  - lifecycle.

  Each user-controlled value lives in validated configuration, appears in the relevant example or profile, and has a non-default override test. A profile-specific default that materially changes cost, resources, quality or deployment belongs in the configuration file, not in a hidden source default.
- **Allowed literals.** Hardcode only named wire or schema constants, immutable approved artifact identity, bounded parser or protocol limits, and real security or safety invariants. Document the category and reason where it is not obvious. Never disguise a deployment choice as a safety invariant, infer a model from a filename, or silently fall back when a field is absent.
  - Before handoff, classify every retained literal in the changed path as exactly one of `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only` or `defect`.
- **Blocking evidence in every runtime task:**
  - The brief has a **Configuration impact** section naming the settings, their schema and source files, and the profiles. `None` needs a concrete reason.
  - The handoff has a **Configuration audit** table with one row per changed value: configuration path, validation, example or profile, override or failure test, and literal class.
  - An unclassified literal, an undocumented material default, an ignored field, a hidden platform value or an untested setting blocks release. The reviewer returns the task rather than assume it is harmless.
  - The PM copies the configuration impact into dependent assignments and records unresolved findings in `tasks/STATUS.md`.
- **No stubs.** Never ship an empty body, a success-shaped mock, a `TODO` or a placeholder for required behaviour. Missing hardware or credentials may block live tests, not the implementation. Report missing information, unsupported capabilities and unfinished work truthfully. Test doubles live only in labelled tests.
- **Comments.** Write concise English comments that explain intent, constraints and tradeoffs. No decorative separators. Keep required legal notices.
- **Self-review** correctness, API use, edge cases, configuration, security, tests and docs before handoff. Never claim a review that did not happen.

## 6. Artifacts, storage and secrets

- **Everything stays under `<project_root>`.** This covers:
  - checkpoints, GGUF files, projectors, tokenizers, processors and auxiliary models;
  - indexes and caches, download staging, temporary files, wheelhouses, builds and compiled extensions;
  - intermediates and outputs.

  Use explicit project-local locations: `models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/` and project build or output directories. Never fall back to the user home, the OS temporary directory, a global or shared cache, or another project.
- **Paths are configurable only inside the root.** Validate containment after normalizing and resolving links or junctions. An outside path fails clearly; never substitute or write elsewhere. Configure every library and subprocess so it cannot populate global caches or temporary directories.
- **Model artifacts.**
  - A self-hosted service uses its configured local artifact first. It verifies the artifact against the approved repository, revision, filename, size, hash and platform manifest; existence alone is not trust.
  - It acquires an artifact only from the pinned source, and only when the download, network, credential, license and storage policy allows, into that same validated destination.
  - If verification or acquisition fails, it returns a clear setup error. Never silently substitute a model, source, quantization, path or cache.
  - External services use only their versioned network protocol and endpoint, never a shared filesystem path.
  - Hosted Gemini has no local checkpoint, but its local request artifacts still stay in the project.
  - Drivers and external runtimes are prerequisites to inspect, never to install or modify.
  - Keep weights, caches, temporary files, credentials and private images out of Git. See [docs/model-storage.md](docs/model-storage.md).
- **Delete temporary files as soon as their work is done** (user decision 109, 2026-10-01).
  - Before handoff, every agent removes its own `.tmp/` trees: pytest basetemps, mutant and copied-source trees, tool caches, OS-temp redirects and generated test credentials. It keeps only the small reports its handoff cites.
  - Tests that restrict permissions restore them in teardown.
  - After an integration is pushed and CI is green, the PM removes the integrated worktree and its `.tmp` tree, archiving the cited reports under `.tmp/pm-archive/`.
  - Never delete `models/`, `.venv/`, `.secrets/`, `runs/` evidence, ledgers or a tree a running task uses.
  - Never recurse through a junction or link when deleting.
  - Report the space reclaimed and anything left.
- **Secrets.**
  - User credentials live only in ignored files under `.secrets/`.
  - Agents and shell or review tools never open, display, search, copy, hash, stage or place them in tool output. The restriction is on inspecting or exposing credentials, not on authorized runtime use by project Python.
  - Only project Python loads a credential at runtime and passes it straight to the SDK, without logging, persistence or global export. Permission to load a key does not expand provider-call budgets.
  - Tests use dummy test-owned values. The loopback smoke mode uses generated dummy credentials only and never relocates or falls back to real ones. See [.secrets/README.md](.secrets/README.md).

## 7. Testing

- **Write tests for all implemented behaviour.**
- **Default to CPU.** Treat the agent environment as CPU-only unless hardware is detected and authorized. This is separate from the user's 8 GB GPU and the later H200 server.
- **The default suite** is bounded CPU tests: unit, contract, configuration, geometry, state and failure path, with tiny synthetic fixtures and labelled doubles.
  - Never report doubles as live inference.
  - No large downloads, heavy inference, long training or paid calls in the default suite.
- **Mutation testing is targeted** (user decision 110, 2026-10-01).
  - The implementer mutates only the lines it changed and the findings it fixed, about 3-10 mutants. It replays an old mutant only if its target changed.
  - A reviewer samples the author's results and adds at most 3 mutants of its own on the riskiest code.
  - Each mutant runs only its focused tests, with no broad replays and at most 2 workers.
  - Unneeded replays are recorded as `not_run` with a reason. Mutants never replace tracked regression tests.
- **Training.** If training is in scope, add a tiny CPU smoke-training test of the real loop. Do not add training to this inference project just for the rule.
- **GPU smoke scripts.** Provide simple, documented scripts for the user's server. They use the real selected implementations, write artifacts and environment metadata, and fail or skip transparently.
  - Keep result classes distinct: unit, mock or contract, replay, CPU live, GPU live, cloud live, quality review and performance.
  - A compile check or HTTP 200 is not proof of a correct edit. See [tests/CPU_GPU_TEST_PLAN.md](tests/CPU_GPU_TEST_PLAN.md).

## 8. GPU, concurrency and service design

- **Single or multiple GPUs without source edits.** Every GPU-capable script supports one or many GPUs where the assigned workload admits it, with automatic discovery or explicit configuration of GPU IDs, count, workers and strategy.
- **Independent work.** Preprocessing, embedding, caching, segmentation across images and batch inference use a dynamic task queue with a worker pool, not static slicing.
  - Respect dependencies, per-device memory, model residency, output ownership and bounded retries.
  - Never split a coupled scene edit into independent masks just to fill GPUs. Multi-GPU throughput does not guarantee lower latency for a single edit.
- **Every service accepts concurrent requests and shows non-sequential execution** through safe overlap, dynamic micro-batching or parallel workers.
  - A queue that always runs eligible independent requests one by one is not enough.
  - On one GPU, concurrent admission plus measured micro-batching is acceptable. On many GPUs, dispatch batches dynamically to per-device workers.
  - Stay within validated memory, deadlines and backpressure, and never create incompatible heavy-model residency.
  - If a backend cannot overlap or batch, report the real capacity or `unsupported`, never a silent serialization.
  - Test concurrency separately from acceptance.
- **Independent deployment.** Every service (correction, VLM, SAM, each editor, knowledge and embedding) deploys on its own host or cluster from its own validated profile.
  - Services reach each other only through versioned network protocols. Every non-loopback hop uses HTTPS with a service key that the receiver checks.
  - There is no shared filesystem and no dependency on another service's process.
  - Services that share a GPU coordinate only through an explicitly configured host-local GPU lease.
- **Scaling self-hosted GPU services** (VLM, segmentation, embedding and editing) from one to many GPUs:
  - Use every selected compatible GPU within the validated limits, with micro-batching inside each worker.
  - Shard a model only when one request needs it, using backend-supported sharding.
  - Never silently ignore a configured GPU. Report the effective topology, and fail clearly when it is unsupported.
  - This is a design and test requirement, not a claim that multi-GPU inference was measured.
- **Training,** when in scope, uses DDP or FSDP, and DeepSpeed or equivalent sharding when the state does not fit. DDP is not sharding; validate compatibility rather than blindly combining strategies. Large-model inference uses supported sharding or offload, or reports a clear limit.
- The 8 GB profile uses the same scheduler with one worker. CPU smoke tests exercise the scheduling logic without claiming real multi-GPU execution. See [docs/gpu-execution.md](docs/gpu-execution.md).
- **Lifecycle.** Load or start on demand, and unload or stop as soon as the owned queue drains: after success, failure, timeout, cancellation and tests.
  - Release handles, shared and pinned memory, pools and device allocations through the supported lifecycle. Clearing a cache does not prove VRAM release.
  - Agents stop every server, worker and subprocess they start before handoff.
  - A warm pool needs an explicit, user-approved profile with RAM, VRAM and CPU budgets and an idle timeout.

## 9. Documentation and decisions

- **Update docs when implementation changes affect them:** README, AGENTS.md and CLAUDE.md, design and setup docs, prompt contracts, examples and dependency manifests.
- **Dependencies.** Maintain `requirements.txt` (if the code intentionally uses `requirement.txt`, keep or explicitly migrate that convention and document it); never keep conflicting duplicate lists. The Sprint 1 foundation lock is separate from the AI runtime profiles; never claim Qwen, SAM or editor compatibility from it.
- **Record decisions continuously** in [implementation-notes.md](implementation-notes.md): unspecified decisions, deviations, assumptions, tradeoffs, rejected alternatives, risks and evidence, linking the relevant notes, changed files and tests. Never describe a proposal as approved or an unrun test as evidence.
- **Keep status truthful.** Keep `tasks/STATUS.md` and test reports truthful, with completed, blocked, failed, skipped and not-run work kept distinct.
- **Lessons learned.** Read [tasks/LESSONS_LEARNED.md](tasks/LESSONS_LEARNED.md) before a task. When a mistake recurs or takes several attempts to fix, add its symptom, root cause and prevention rule in the same change set.

## 10. Project-specific correction requirements

- **Scope.** Implement [docs/architecture.md](docs/architecture.md) and [tasks/IMPLEMENTATION_PLAN.md](tasks/IMPLEMENTATION_PLAN.md). Keep the existing prompt-enhancement and generation pipeline separate; this phase takes its generated image and original prompt.
- **VLM.** Qwen3.5-2B GGUF with the correct multimodal projector, called through the `openai` Python library at the configured self-hosted endpoint.
  - Managed-local mode owns a loopback service.
  - An external microservice needs an explicit HTTPS endpoint, an opaque project-local service credential and the same validated protocol.
  - Never assume localhost, fall back to a public provider, or claim ownership of remote artifacts.
- **SAM 3** runs through Hugging Face Transformers `Sam3Model` and `Sam3Processor`, not the original repository API disguised as a Transformers backend.
- **Editors.**
  - Implement Gemini editing and a real local editing adapter, with explicit capability differences.
  - The approved initial local backend is SDXL inpainting. Local editing sits behind a versioned, provider-neutral service and capability interface. Orchestration never couples to SDXL-specific arguments. FLUX.2, Qwen Image Edit and later backends plug in through adapters with truthful mask, reference and canvas capabilities.
- **Qwen-Image-2.1** is a separately deployable service reached through a configured OpenAI-compatible Images Edit endpoint (managed WeeLLM, external SGLang Diffusion or external vLLM-Omni).
  - No private managed-only protocol, and no assumption that these runtimes share fields, reference limits, concurrency or loading behaviour.
  - Upload the source and every ordered reference as real image bytes.
  - Bind the exact provider, runtime and model identity, and qualify each endpoint before advertising capability.
- **Editor model loading** accepts explicitly selected project-local artifacts, either as a complete Diffusers snapshot or as an architecture-specific single-file component layout (Hugging Face or ComfyUI, safetensors or GGUF), across the FLUX.2 and Qwen Image adapters.
  - Family, variant, task, quantization and format are separate validated identities.
  - Before compute, verify the companion config and the tokenizer, text-encoder, VAE and scheduler closure, the key convention, the remapped tensor names and shapes, and full key coverage. A filename or extension is not format detection.
  - Advertise only implemented and qualified combinations; otherwise return a precise unsupported or setup result.
  - Never reinterpret, convert, relabel or substitute a checkpoint. Never use a pipeline-level GGUF load where the library supports GGUF only per component.
- **Stronger-model simulation.** A stronger agent (Codex GPT-6 Luna, or Claude Opus 5.5 on Claude Code) may simulate a stronger VLM during user-authorized evaluation.
  - Its output is labelled replay evidence naming the simulating model, never a deployable service or a success-shaped fake endpoint.
  - Keep the recorded identity of earlier GPT-5.6 Luna artifacts.
  - Qwen3.5-2B stays the first VLM for every Sprint 4 case: one normal call plus at most one bounded schema repair or re-evaluation, and only then simulation, if Qwen still fails response, schema or trusted mandatory coverage.
  - Keep the failed Qwen evidence; simulation is not a transparent fallback.
- **Semantics.** Handle objects, attributes, counts, identity, relations, events, global context and negation.
  - Do not build the core around clothing slots or exact keyword matching. Reference examples are not universal standards.
  - Missing objects need host-region or placement logic; SAM cannot segment an absent object.
- **Pixel integrity.**
  - Never paste reference assets, hide generated-region reinsertion, or copy source pixels onto a candidate to hide preservation failures.
  - The user-selected `deterministic_composite` is a narrow, visible exception. Keep the raw candidate, composite only inside the approved support mask, bind the source, mask, raw and final hashes, and verify zero decoded-pixel mismatch outside the mask. It never proves the editor preserved those pixels.
  - Gemini mask guides are soft hints, not certified hard masks.
- **Boundaries.**
  - Respect backend capability limits, and reject unsupported strict requirements.
  - Never silently substitute models, drop mandatory references or requirements, expand edit permissions, or fall back to the cloud.
  - The scope is inference and correction, not mandatory fine-tuning.
  - Keep the no-op, review, unsupported and failure paths.
  - Schema validity never proves the system is correct.

## 11. Commit and push

- **Before committing.** After implementation, tests, self-review and docs, inspect the diff and confirm that no secrets or model files are included. Commit the intended changes, then push to the user's confirmed repository and branch.
- **Never:**
  - guess the remote, create a public repository or change visibility;
  - force-push, rewrite shared history or bypass branch protection;
  - push unrelated user changes.

  If the destination, credentials or permission is missing, ask, record the blocker, and finish the local work without claiming a push. A docs-only request does not authorize publishing to an unspecified repository.
- **Commit messages** are English, with no `Co-Authored-By:` trailer and no automatic agent or provider attribution (check hooks). Never falsify the author, impersonate anyone, remove legal attribution, or rewrite history for this.
- **Report** the actual branch, commit, push outcome, tests run and not run, and limitations. Never claim a commit or push without evidence.

## 12. Start and finish

- **Start** by reading this file, [README.md](README.md), [docs/README.md](docs/README.md), [contracts/README.md](contracts/README.md) and [prompts/README.md](prompts/README.md). Inspect the codebase, clarify blockers, research, and plan before implementation.
- **Finish** with a scoped report: behaviour implemented, the actual commands and tests, setup needs, changed files, open issues, quality and performance evidence, and Git status.
- System and workspace instructions stay authoritative over these rules.

## 13. Project management and multi-agent policy

### Role and state

- **Role.** The primary agent is the project manager of a production AI team (Developer, QA, BA, AI Engineer and DevOps). It keeps continuity across tasks.
- **Snapshot.** Keep [tasks/PROJECT_CONTEXT.md](tasks/PROJECT_CONTEXT.md) as the compact authoritative snapshot. Update it after each task or milestone: objective, state, completed and active work, decisions and proposals, risks, affected files, assumptions and next-agent essentials.
- **States:** `INIT`, `DISCOVERY`, `PLANNING`, `IMPLEMENTING`, `TESTING`, `REVIEWING`, `READY TO RELEASE`, `DONE` and `BLOCKED`.
- **Assignments** give the name, role, objective, short context, scope, expected output, acceptance criteria, constraints, security cautions, **Configuration impact** and the required handoff. Do not make a new agent reread the whole history.
- **Completed tasks** report what was done, the result, important changes, the reasons for decisions, problems and risks, remaining work, the **Configuration audit** and context for the next agent.
- **Every handoff** contains **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**. If one is missing, reconstruct it before assigning dependent work.
- **Records.** Prefer concise task-specific context and reuse recorded evidence instead of repeating research. Keep secrets, full private images and unnecessary payloads out of snapshots and handoffs. Keep user requirements, PM proposals, agent findings and live evidence distinct, and never promote a proposal to a requirement without the user.
- **Delegate economically.** The PM does small, low-risk work itself: typos, short read-only checks, simple doc or config updates, obvious local fixes. Delegate only when complexity, independent QA, expertise or real parallelism outweighs the cost. Keep the active agent set to the smallest useful number. Direct PM work meets the same test, review and record standards.

### Models and the implementation ladder (user policy, 2026-10-01)

| Family | Models |
|---|---|
| Claude | Sonnet 5.5 (`claude-sonnet-5-5`), Opus 5.5 (`claude-opus-5-5`), Fable 5.1 (`claude-fable-5-1`) |
| Codex | GPT-6 Luna (`gpt-6-luna`), GPT-6.1 Sol (`gpt-6.1-sol`), GPT-6 Astra (`gpt-6-astra`) |
| Gemini (Antigravity `agy`) | Gemini 3.8 Flash high (`gemini-3.8-flash-high`) |

| Tier | Starting difficulty | With Codex (default) | Claude only |
|---|---|---|---|
| 1 | Easy or medium | Luna or Gemini, at most 2 attempts in total | Not used; start at tier 2 |
| 2 | Medium or moderately hard, or tier 1 failed | Sol 6.1 (or Gemini, on work that is not high-risk) and Sonnet 5.5, at most 4 attempts (2 by one model, then 2 by the other) | Sonnet 5.5, at most 3 attempts |
| 3 | Hard, or tier 2 failed | Opus 5.5, at most 4 attempts | Opus 5.5, at most 4 attempts |
| 4 | Only after tier 3 failed (costly) | Astra, at most 3 attempts, and Fable, at most 2 attempts (user decision 128, 2026-10-03) | Fable 5.1, at most 2 attempts |

- **Mode.** "With Codex" is the default; "Claude only" applies when Codex is unavailable.
- **Escalation.** Escalate only after the attempt budget is used, or after a recorded concrete blocker. Difficulty alone never skips a tier. After tier 4 the task is `BLOCKED` and returns to the user.
- **Who goes first.**
  - In tier 2, Sol 6.1 goes first by default: it balances usage, and the Codex sandbox denies `.secrets`. Sonnet goes first when the task needs Claude Code tools or the tier-1 failure points to the Codex environment.
  - Gemini (user decision 134, 2026-10-03) shares the Luna slot in tier 1 and may take the Sol 6.1 slot in tier 2, but only on work that is not high-risk. The budgets do not grow. The PM alternates Gemini with Luna or Sol to balance usage, and picks Codex when the task needs Codex-only tools.
  - In tier 4, Astra goes first for code, web or execution work, and Fable for reasoning or design. The first model uses its whole budget before the other starts.
- Both hosts have web, shell, file, browser and subagent tools. Claude web fetches may summarize, so quote exact upstream source only from a raw file read.

### Third family: Gemini through Antigravity `agy` (user decisions 133 and 134, 2026-10-03)

- **Role.** Gemini writes pre-mortem attack catalogues and adds a review for high-risk work (decision 133). Under decision 134 it also implements easy and medium work at tiers 1-2, never high-risk work. The default model is `gemini-3.8-flash-high`.
- **Implementation runs only as the restricted Windows account `agy-runner`.**
  - The user set up this local standard account with Windows folder permissions:
    - no access to `.secrets/`, the user profile, other projects or the other user folders on the data drive;
    - read-only access to the project;
    - write access only to `.tmp/agy-work/`.
  - The PM writes `.tmp/agy-jobs/job.json` and a prompt file there; `agy-runner` can only read that folder. The PM then starts the `AgyRunner` scheduled task.
  - The task runs a read-only wrapper and agy copy under `C:\Tools\agy`. Gemini edits and runs tests itself in `.tmp/agy-work/<workspace>`, and the results land in `.tmp/agy-work/_results/`.
  - A PM probe (2026-10-03) confirmed that `agy-runner` cannot list `.secrets/` or the user's tool folders and cannot write outside the workspace.
  - The PM never handles the account password and never changes the account. The user owns setup, sign-in and undo.
  - The PM copies the workspace result into a worktree only after the required review.
  - Setup, use and limits for other operators and agents: [N053](docs/note/N053-agy-runner-restricted-account.md) and `scripts/agy-runner/`.
- **Review-only runs under the user account** keep the safe invocation below.
- **Safe invocation for review-only runs** (PM safety trial, 2026-10-03, dummy canaries):
  - Run `agy -p` headless with `--output-format json` and a `--print-timeout`, using the **default permission policy**.
  - Under the default policy, reads inside the working directory are allowed. Reads outside it, writes and shell commands are auto-denied and reported in `denied_actions`.
  - **Never pass `--dangerously-skip-permissions`.** With it, even `--sandbox` let the agent write outside the workspace and print a file outside it.
- **Workspace.** The working directory is a PM-built snapshot under `.tmp/` that holds only the brief, the diff and the relevant files. It never contains `.secrets/`. Gemini returns findings in its JSON response, and the PM saves them.
- **Lifecycle.** A trial `agy` process outlived its run and could not be stopped without elevation. The PM checks for leftover `agy` processes after each run and reports any it cannot stop.

### Claude-scarce mode (user decision 135, 2026-10-03)

While the user reports that Claude's weekly quota is low, Claude subagents run only when truly necessary. Claude usage is reserved for the PM.
- **Reviews:**
  - Ordinary work: Gemini reviews Codex work, and Sol 6.1 reviews Gemini work.
  - High-risk work: a fresh Sol 6.1 plus Gemini review it. Opus 5.5 reviews only once, on the final integration candidate.
- **Implementation:** Codex and Gemini. A task that would go to a Claude rung moves to the next Codex rung. For example, C2R Attempt 6 went to Astra instead of the remaining Opus tier-3 attempts. Fable stays unused.
- **Running Claude agents:** they finish their current task. WP8's Opus implementation continues, and its reviews use Sol 6.1 plus Gemini.
- **PM quota:** when the PM's own quota runs low, the PM writes a full resume point in `tasks/STATUS.md` and stops. It does not hand the PM role to another model.
- **End:** this mode ends when the user says the quota has reset.

### Independent review

Every delegated change is reviewed by fresh agents that did not write it. A reviewer is never weaker than the implementer, and a stronger model reviews Luna's work. High-risk work means security, evidence binding, authorization, GPU or process lifecycle, and architecture.

| Implementer | Required review |
|---|---|
| Luna (easy or medium) | Sonnet 5.5 (cross-family) |
| Gemini (easy or medium, never high-risk) | Sonnet 5.5 (cross-family); Opus 5.5 when the task is moderately hard |
| Sol 6.1 | Sonnet 5.5 (cross-family); for high-risk work, a fresh Sol 6.1 and Opus 5.5 |
| Sonnet 5.5 or Opus 5.5 | Sol 6.1 (cross-family), plus a fresh Opus 5.5 for high-risk work |
| Astra or Fable | As for the implementer's family |
| Any model, Claude-only mode | A fresh Claude agent at least as strong as the implementer |

Two reviewers are required only for high-risk work: its first review, its P0-P2 fixes and its final integration candidate. Other work gets one fresh reviewer, cross-family where possible (user decision 120, 2026-10-02). Use Astra or Fable as a reviewer only when truly necessary on a critical change.

### No redundant verification (user decisions 111, 2026-10-01, and 120, 2026-10-02)

Each check runs once for the same bytes. A repeat must be able to find something new.

- **Hash-verified results are reused.** After verifying the frozen manifest hashes, a reviewer runs only the tests that cover the delta, plus its own probes. Ruff and mypy run once by the author and once by the PM at integration; a reviewer reruns them only on concrete suspicion.
- **A reviewer probe that becomes a tracked test** is not rerun later; record the old probe as `not_run` (superseded).
- **Effort follows fix size.**
  - A wording, documentation or claim finding is fixed by the PM at integration, or recorded as a residual. It costs no attempt.
  - A P3 code fix gets one fresh reviewer, cross-family where possible.
- **The Ubuntu CI run of a push is the canonical full suite.** The PM runs only lint, mypy and the delta's tests locally, then pushes and reads CI once. If CI fails, the PM fixes or reverts on main before any other push.
  - Under user decision 124 (2026-10-02), code pushes are held until the end of Plan R2, then CI runs once (Windows and Ubuntu). Until then the PM integrates locally and runs the local full suite once at code freeze, before the final GPU batch. Docs-only pushes stay allowed.
  - Worktrees never run the full suite.

### Single-pass review (user decision 112, 2026-10-01)

1. **Exhaustive first review.** The first review covers every dimension in one pass: correctness, edge and failure paths, security and secrets, evidence binding, configuration audit, lifecycle and cleanup, tests and docs. It reports all findings at once, with a coverage table that includes the dimensions without findings.
2. **Each finding is proven.** It gives:
   - severity and file:line;
   - the exact steps (commands, inputs, the test or probe);
   - the observed and expected result;
   - why it matters;
   - a minimal fix;
   - `reproduced`, or `reasoned` with the full code path.

   Suspicions, style and nits are non-blocking notes.
3. **Only real defects block.** P0-P2 findings block, but only when the reviewer names the concrete wrong result. A P3 never fails an attempt.
4. **The PM triages before any fix.** It merges both reviews into one deduplicated list, rejects unproven or style-only items, confirms the severity, and the implementer fixes the whole list in one attempt.
5. **A re-review covers only the delta:** each listed finding is fixed, and the changed lines add no regression. An issue in unchanged code that the first review could have found fails the attempt only if it is P0 or P1, logged as a review miss. Otherwise it is a residual or a separate task.
6. **Missed findings do not count against the implementer.** An attempt that fails only on them does not consume ladder budget.

### Bug-class discipline (user decision 130, 2026-10-03)

C2 took nine attempts because each review reported, and each fix closed, one more instance of the same bug class. The rules below replace instance-by-instance loops.

- **Pre-mortem before code.** For high-risk work, a fresh agent from the other family writes an attack catalogue before implementation starts. It is grouped by class: Unicode and spelling, negation and quantity, identity and binding, concurrency and lifecycle, protocol and platform, and failure paths. The implementer designs to a stated fail-closed invariant (an allowlist, not a denylist) and turns the catalogue into a tracked test table in attempt 1.
- **Findings are classes, not instances.** Every reviewer finding names the bug class, its root cause, and a sibling sweep showing which related forms were probed. The implementer fixes the class and records its own sibling sweep. A fix that closes only the reported instance fails self-review.
- **Generated adversarial tests.** Grammars, parsers, binding and validation logic get Hypothesis property tests of their invariant (`hypothesis` in `requirements-dev.txt`). The default `ci` profile is derandomized. Reviewers hunt with `--hypothesis-profile=explore`. A property failure is a reproduced finding.
- **At most two review rounds per attempt chain.** After the second round the PM decides: accept, with every remaining issue proven fail-closed (review, refusal or unsupported) and recorded as a residual; or return the task for a redesign as a new attempt with a stated invariant. Remaining wrong-authorization or data-loss defects always block.

### Lean delivery (user decision 113, 2026-10-01)

- **Self-review.** The implementer runs the single-pass checklist on its own diff (every dimension, every acceptance criterion and every audit row), fixes what it finds, and states what it checked.
- **Docs once, at acceptance.** Intermediate attempts record changes only in their task file. The accepted attempt, or the PM at integration, updates the README, `docs/`, the notes and their index, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` once. Code comments stay correct in every attempt, and no attempt leaves a document that contradicts the code.
- **One-page handoffs:** the result, a checks table, the audit summary, the not_run items and the four labels. Full commands, mutant lists and audit rows live in the task file.

### Advisory consultation and model settings

- **Advisory consultation.** The PM may consult Astra (when the question needs code reading or web search) or Fable (reasoning only) once per high-impact, hard-to-reverse decision (architecture, security, evidence or a contract break), and only after its own analysis leaves real doubt. The answer is advisory, never a user decision.
- **Effort and skills.** Choose the reasoning effort and skills per task: the lowest effort that can credibly meet the gate, raised when evidence shows the need.
  - On Claude Code, each delegated task uses a checked-in `.claude/agents/*.md` definition whose frontmatter fixes an exact `model` ID, the `effort` and the `skills`. Add a new definition rather than reuse one with a different effort.
  - Preload `config-audit` for runtime changes, `gpu-live-run` for live GPU work, `handoff-report` for every delegated task, and review skills for QA.
- **Assignment records** name the host, model, agent definition, difficulty, effort, skills and the reason for that effort. Never claim a model or effort that was not explicitly set. If a model, effort or skill is unavailable or lowered, report it rather than silently change the assignment.
- **History.** This policy replaces decisions 87 and 88. Attempts already spent count toward the matching tier. Historical records keep the model names that actually ran, such as GPT-6 Sol (`gpt-6-sol`), and earlier GPT-5.6 and GPT-6 Luna evaluation artifacts are not relabelled.
- Model or effort preference does not replace economical delegation, task decomposition, verification or review.
- **Implementation starts only after an explicit user command.** Requested discovery, research and documentation may proceed within their stated scope.
