# Changelog

## Documentation release 0.9: Sprint 2 Qwen vision audit

Implemented strict context-bound AuditPlan validation, deterministic V06 audit/schema-repair rendering, bounded OpenAI-compatible multimodal transport, managed-local and external HTTPS Qwen deployment modes, private raw-response ownership and owned llama.cpp lifecycle.

Pinned the approved Qwen3.5-2B `UD-Q2_K_XL` GGUF and matching F16 projector to an immutable Hugging Face revision with exact sizes/hashes. Added atomic project-local bootstrap, official b10883 Windows CUDA release manifests and a same-commit Windows/Linux source-build path. Added Windows/Ubuntu CPU CI with commit-pinned actions and made dual-platform support a global project rule.

Added explicit artifact verification, two-image vision and full AuditPlan smoke commands. On the Windows/RTX 5070 host, final full-GPU tests distinguished fox/car images and validated a minimal no-op AuditPlan while sampled peak board use stayed near 2.33 GiB; both runs stopped the owned server and returned observed project GPU use to zero. No Hugging Face token or Gemini key was read, and Gemini was not called.

Closed independent security, containment, lifecycle and policy review findings. The current CPU gate passes 306 tests with 2 platform skips and 85.03% branch-aware coverage; Ruff check/format, strict mypy, Flake8, compileall, dependency integrity and offline artifact/wheel verification also pass. Extended semantic tests found omitted negation and missing-object obligations, collapsed multi-obligation prompts and a truncation loop, so this 2-bit VLM is not approved as the sole production requirement planner.

Linux/H200 live execution, broad human-reviewed Qwen accuracy, SAM 3, embeddings, Gemini/local editors and end-to-end correction remain pending and are not implied by this release.

Post-delivery CI hotfix: replace direct Windows-only `ctypes.windll` access in the RSS evidence sampler with an optional capability lookup. This closes the Ubuntu mypy failure observed in Actions run `34629159276` without changing the Windows measurement path. Follow-up run `34629947969` passed every Windows and Ubuntu step.

## Documentation release 0.8: Sprint 1 foundation

Implemented Python package 0.1.0 with wire-schema 0.5 request validation, lossless bounded prompt envelopes for natural language/tags/JSON/XML/opaque content, typed reference/provenance/rights/binding models, deterministic applicability gates and default-deny transfers.

Added strict project-root path/config validation, opaque Python-only secret loading, synchronous/asynchronous stop-on-idle resource management, bounded job state/queue primitives, provider-neutral service evidence, real FastAPI liveness/readiness/service-info/contract-validation endpoints and read-only CLI doctor/service-info commands.

Created the project Python 3.12 virtual environment, pinned runtime/development requirements, generated the actual 38-package environment lock and staged 38 Windows wheels under the ignored project wheelhouse. The CPU suite passes with coverage above the configured threshold. No AI model, GPU or cloud inference was run, and real credentials were not read.

## Documentation release 0.7: discovery, reference proposal and PM continuity

Recorded the mandatory upstream original prompt and generated image, optional non-authoritative enhanced prompt, arbitrary caption representations, Windows 11/32 GB/RTX 5070 8 GB development profile, single-H200 target and strict project-local microservice boundary.

Added a persistent project-context snapshot and synchronized PM task/state/handoff rules. Added researched proposals for typed reference graphs, faceted applicability, provenance, rights, default-deny transfer, retrieval evaluation, provider-neutral service contracts and backend capability gates. The local editor and embedding model remain evaluation decisions.

Recorded the user-approved Sprint 1 Foundation and Contracts plan, opaque project-local Hugging Face/Gemini credential files, Python-only runtime loading and mandatory stop/unload-on-idle behavior for project-owned CPU/RAM/VRAM consumers and agent-started processes.

Application wire schema stays at 0.5 and runtime prompts stay at V06. No source implementation, dependency installation, model download, live inference, GPU test or quality benchmark is claimed.

## Documentation release 0.6: English repository and working rules

The entire active documentation set, prompt instructions, example explanations and metadata are now English. Original-language application data remains an explicit permitted exception. The previous Vietnamese archive is left unchanged outside this release.

AGENTS.md and CLAUDE.md contain synchronized full rules for requirements analysis and clarification, research and indexed notes, codebase inspection, verified APIs, detailed planning, isolated virtualenv use, complete configurable implementation, bounded tests, documentation upkeep and authorized GitHub delivery without Co-Authored-By trailers in new commits.

Added an indexed research-note folder, continuous implementation-notes.md, model-storage and dependency/environment policies, CPU/GPU test plans, Single-GPU/Multi-GPU dynamic scheduling design, script deliverable documentation, Git delivery checks and a user-rule traceability matrix.

Distinguished the CPU-only coding-agent environment from the user's 8GB development GPU and later H200 server. Training-related distributed rules remain conditional; no trainer or application source was added.

Application wire schema remains 0.5. Runtime prompts become V06 because translation changes instructions and requires regression tests. Provider/API references are carried forward, not newly certified. No dependency lock, model run, editing quality or server benchmark is claimed.

## Prior release 0.5

The supplied documentation repository split the architecture, contracts, stage prompts, examples and acceptance criteria into a navigable handoff. It selected Qwen3.5-2B GGUF, SAM 3 through Transformers and Gemini/local editing. Those component choices and correction invariants remain in force.
