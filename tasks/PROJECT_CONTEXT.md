# Project Context Snapshot

Updated: 2026-09-12. Owner: project PM. Project state: `PLANNING` for proposed Sprint 3.

This is the compact continuity record for agents. Update it after every completed task or milestone. It does not replace requirements, research notes, plans or test evidence.

## Current objective

Build a production correction stage after an existing prompt-enhancement and image-generation service. The correction stage audits the generated image against the original request, resolves applicable references, plans minimal changes, edits through Gemini or a validated local backend and verifies correctness, naturalness and preservation.

## Confirmed context

- Mandatory upstream inputs: `original_prompt` and generated image.
- Optional upstream input: `enhanced_prompt`; it may help retrieval but cannot add mandatory requirements.
- Prompt representations may include natural language, tags, JSON, XML or other caption forms.
- Preservation is user-selectable and includes `pixel_exact`; strict support requires backend evidence.
- Dev target: Windows 11, 32 GB RAM, one RTX 5070 with 8 GB VRAM.
- Deployment target described so far: one H200 GPU.
- The entire project must support both Windows and Linux. Shared contracts remain OS-neutral; runtime artifacts/configuration and live evidence are platform-specific.
- Qwen target: pinned Qwen3.5-2B `UD-Q2_K_XL` GGUF and same-revision F16 projector behind official llama.cpp b10883.
- VLM, SAM, embedding and local editor run as separate services/processes inside this project-managed monorepo boundary.
- Every service environment, model, cache, temporary tree, wheel/build artifact and output remains under the project root.
- The local editor is not selected; it must be evaluated before a decision.
- Further sprint implementation starts only after an explicit user command.
- Sprint 1, Foundation and Contracts, is implemented and CPU-tested.
- Hugging Face and Gemini credentials use separate ignored files under `.secrets/`; agents never inspect their contents. Only the authorized Python bootstrap loads the Hugging Face token while acquiring a gated snapshot, and only the Gemini adapter loads the Gemini key for an approved cloud call.
- The current Gemini credential is user-described as free-tier. Cloud use remains disabled by default; do not infer paid quota, retry budget or permission from the file's presence. The user will provide a billed credential only when needed.
- Project-owned models, workers, servers and CPU/RAM/VRAM allocations must unload or stop when no task is runnable or in flight. Warm residency is disabled unless the user explicitly approves a bounded profile.

## Completed work

- Repository inspection confirmed a documentation-only starting point with no application package, runtime dependencies or model artifacts.
- Project-local environment/artifact rules were synchronized in AGENTS.md and CLAUDE.md and delivered in commit `2d800b3601c4e44045b6d3ed63b5514689417225` on `main`.
- Reference knowledge, retrieval/QA and service-runtime research completed; see N003 and N004 in `docs/note/`.
- Sprint 1 scope, acceptance criteria, secret policy and stop-on-idle lifecycle are recorded in the implementation plan.
- Python package 0.1.0 implements wire/config/prompt/reference/service contracts, project paths, opaque secrets, resource ownership, job state/queue, ASGI validation/discovery and CLI diagnostics.
- Isolated dependency environment/lock/wheelhouse and the 145-pass CPU suite are documented in N005 and the Sprint 1 test report.
- Sprint 2 implements strict AuditPlan validation, V06 runtime rendering, local/external OpenAI-compatible Qwen transport, immutable artifact bootstrap, Windows release runtime, Linux source build, owned server lifecycle and live-smoke commands.
- Windows/RTX 5070 live gates passed for two-image dependence and a minimal validated no-op AuditPlan. Both runs stopped the service and returned observed board use to zero; see N006 and the Sprint 2 report.
- Sprint 2 implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805` was pushed normally to `origin/main`. CI was initially `not_observed`; authenticated inspection now shows its Windows matrix job passed and Ubuntu failed strict mypy at the Windows RSS probe. The bounded fix is locally complete and awaiting its own push/rerun.
- The Linux CI hotfix and final status were delivered through `5e29a6892290acbbcf789b22245709b93e5fb8c8`; Actions run `34630223498` passed every Windows and Ubuntu step.
- Sprint 3 SAM 3 planning research is recorded in N007. No SAM dependency, model artifact, token access, service process or live inference occurred.

## Current work state

- Sprint 1 and Sprint 2 implementation, independent review, Windows live gates, local validation and Git delivery are complete. Windows/Ubuntu CPU CI is green. Sprint 3 is a planning-only proposal pending gated-access, dependency/download/live-scope, service-transport and instance-selection decisions. The production requirement-planner decision and Linux/H200 live validation remain open.
- No model service or GPU allocation is currently running.

## Confirmed decisions and research direction

- Confirmed: services and all project-managed artifacts stay inside the project root; `pixel_exact` is an explicit user-selectable policy.
- Confirmed: Windows and Linux are both first-class project targets across every sprint, with CPU CI on both and no cross-platform evidence inference.
- Confirmed: Qwen services may be managed locally or called on another backend through the same explicit OpenAI-compatible contract. External mode requires HTTPS and a service credential and cannot claim locally owned artifacts.
- Proposed: use typed graph relationships plus applicability facets; do not use one generic parent/child tree.
- Proposed: separate `binding_standard`, `identity_reference`, component evidence, `context_reference`, illustration, negative, verification-only and placement-guide roles.
- Proposed: semantic retrieval proposes candidates; deterministic applicability, provenance and rights gates decide eligibility.
- Proposed: default-deny transfer so a reference exposes only approved properties to an editor.
- Proposed: do not standardize all services on vLLM. Current baseline direction is llama.cpp for Qwen GGUF, Transformers for SAM 3, evaluated TEI/vLLM for embeddings and an evaluated dedicated editor runtime.
- Proposed for Sprint 3: gated `facebook/sam3` Transformers safetensors at a reverified immutable revision, a dedicated project-local SAM service environment, 1008-pixel eager SDPA inference, BF16-first GPU evaluation and job-scoped vision-feature reuse. Candidate versions are not approved or installed.

## Open risks and decisions

- Linux/H200 llama.cpp source build and live inference are not yet run; the current Windows result cannot certify them.
- Qwen extended quality failed the production planner gate: the 2-bit model omitted negation/missing-object obligations, collapsed multi-obligation prompts and looped to truncation. A trusted requirement-ledger stage or higher-quantization evaluation requires user decision; no silent substitution is allowed.
- Embedding model and local editor checkpoint/runtime are not selected.
- Authoritative reference corpus, rights policy, curator workflow and labelled evaluation set do not exist yet.
- Strict `pixel_exact` may be unsupported by generative editor candidates.
- Service lifecycle on 8 GB VRAM and production concurrency on one H200 require measurements.
- Python cannot reliably zeroize immutable secret strings; minimize lifetime and prevent persistence/logging rather than claiming guaranteed memory erasure.
- The `facebook/sam3` repository is manually gated; implementation cannot acquire it until the user accepts the terms/contact-sharing flow on the account represented by the ignored token.
- SAM's roughly 3.44 GB safetensors plus CUDA dependencies may exceed practical 8 GB runtime or disk budgets; exact fit, dtype/operator support and teardown require measurement.
- The external SAM image/mask wire encoding and whether remote deployment belongs in Sprint 3 are not yet user-approved.

## Relevant files

- `docs/note/N003-reference-knowledge-architecture.md`
- `docs/note/N004-service-runtime-and-quality-gates.md`
- `docs/note/N005-sprint1-dependency-verification.md`
- `docs/note/N006-qwen35-2b-gguf-service-planning.md`
- `docs/note/N007-sprint3-sam3-transformers-planning.md`
- `tests/SPRINT2_TEST_REPORT.md`
- `src/image_correction/`
- `tests/SPRINT1_TEST_REPORT.md`
- `docs/architecture.md`
- `docs/retrieval.md`
- `contracts/DATA_MODEL.md`
- `tasks/IMPLEMENTATION_PLAN.md`
- `tasks/STATUS.md`
- `implementation-notes.md`

## Current task

Obtain the user's Sprint 3 decisions: gated-model acceptance, dedicated environment/version direction, controlled download and RTX 5070 live scope, external-service wire scope and conservative instance-selection policy. Do not install, download or access the project token before approval.

## Handoff note

- **Current status:** `PLANNING`; Sprint 2 is delivered and the detailed Sprint 3 SAM proposal awaits five user decisions.
- **What was already done:** Foundation, Qwen audit, Windows live smoke and green dual-platform CPU CI are complete; current SAM artifact/API/dependency evidence is indexed in N007.
- **What the next agent must do:** Record the user's Sprint 3 decisions, reverify exact pins and implement only after explicit authorization.
- **What must not be repeated:** Do not redownload Qwen artifacts, rerun risky automatic-reasoning CUDA cases, use native SAM APIs, read secrets, call Gemini, install/download SAM before approval or claim 8 GB/Linux-H200 evidence without live tests.
