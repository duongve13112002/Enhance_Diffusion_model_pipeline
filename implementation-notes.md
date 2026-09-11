# Implementation Notes and Decision Log

This file must be updated continuously during implementation. It records decisions beyond the specification, necessary deviations, tradeoffs, rejected alternatives, risks and anything the user needs to know. Do not wait until final delivery to reconstruct the history.

Release 0.8 includes the implemented Sprint 1 foundation. Earlier entries remain historical decision records; later AI adapters and live inference are still pending.

## 2026-09-11: English documentation and synchronized agent rules

**Context:** The user requested English repository content and complete rules in both AGENTS.md and CLAUDE.md, while conversational replies follow the user's language.

**Decision:** Translate/rewrite all active repository prose and runtime prompt instructions in English, preserve the correction requirements, and make both root rule files byte-identical. Preserve non-English data only where the task needs exact input text, names or multilingual fixtures.

**Tradeoff:** Duplicated rules are easier for different agent entrypoints to discover but can drift. Add a synchronization check. Runtime prompt wording changes, so IDs advance to V06; application wire schema remains 0.5.

**Evidence:** Latest user instructions; supplied v0.5 files. No new model/API inference. See [N002](docs/note/N002-v06-working-decisions.md).

## 2026-09-11: Separate CPU testing from GPU validation

**Context:** The user explicitly described the coding environment as CPU while earlier identifying a separate 8GB GPU and later H200 target.

**Decision:** Require bounded CPU tests and configurable user-run Single-GPU/Multi-GPU smoke deliverables. Keep live integration and quality gates pending until real evidence exists. Training rules are conditional on a future training task; the current project remains inference-only.

**Tradeoff:** Complete code and good CPU tests do not establish GPU correctness, model quality or SLA. Reports must distinguish these levels rather than hiding unavailable hardware.

## 2026-09-11: Model paths, dependency naming and Git delivery

**Decision:** Default all local model components and caches to the project, accept explicit per-model paths, and implement permitted supported downloads as setup/bootstrap. Invalid explicit paths fail. Keep a canonical runtime dependency manifest when code is implemented, respecting an existing intentional singular filename only through a documented strategy.

**Decision:** Include confirmed/authorized GitHub commit-and-push as the coding agent's delivery step, without guessing a remote or publishing in this documentation task. Exclude Co-Authored-By trailers from new commit messages without falsifying identity or removing legal notices.

**Tradeoff:** Additional path/capability/permission checks are necessary to avoid accidental global caches, hidden model changes, secret leaks and unsafe publishing. The original release 0.6 packaging did not itself prove a push; the later project-local artifact-rule change was delivered on `main` as commit `2d800b3601c4e44045b6d3ed63b5514689417225`.

## 2026-09-11: Confirmed upstream and project-local service boundary

**Context:** The user clarified that upstream provides the original prompt and generated image, with an optional enhanced prompt in an arbitrary caption representation. VLM, diffusion/editor and embedding workloads should run as separate microservices, while every project-managed artifact remains under this project root.

**Decision:** Treat the repository as a monorepo service boundary. Services may be separate processes, ports and isolated project-local environments, but no external-artifact ownership exception exists. Preserve raw prompts, keep enhanced text non-authoritative and reject paths that escape the root after normalization and link resolution.

**Tradeoff:** Service isolation improves runtime independence but adds lifecycle, capability-discovery and GPU-residency coordination. On the 8 GB development GPU, heavy services will normally need sequential leases until measurements prove safe overlap.

**Evidence:** User confirmation and [N004](docs/note/N004-service-runtime-and-quality-gates.md). No runtime was installed or executed.

## 2026-09-11: Reference architecture and quality proposal

**Context:** Reference data includes hierarchical and faceted cases such as uniform seasons/ranks/components and places/landmarks. The user requested deep research before implementation and confirmed `pixel_exact` terminology.

**Proposal:** Use typed concept/evidence/decision graphs, deterministic applicability and rights gates, requirement-level bindings and default-deny visual transfer. Add a context-only reference role so contextual evidence cannot silently become a binding visual standard. Evaluate retrieval, applicability, mandatory coverage, abstention, naturalness and preservation separately. Treat strict `pixel_exact` as a capability gate, not a similarity score.

**Tradeoff:** This design prefers review over false binding and may reduce automatic coverage until a curated, versioned, licensed knowledge base exists. The proposal is not yet an implemented wire-schema change or user approval of a specific embedding/editor backend.

**Evidence:** [N003](docs/note/N003-reference-knowledge-architecture.md) and [N004](docs/note/N004-service-runtime-and-quality-gates.md). No index, editor or quality benchmark was run.

## 2026-09-11: Approved Sprint 1, opaque credentials and stop-on-idle resources

**Context:** The user approved the Foundation and Contracts sprint plan, required Hugging Face and Gemini keys to be loaded only by Python without agent inspection, and required CPU/RAM/VRAM consumers to stop when unused.

**Decision:** Record Sprint 1 as approved but not started. Use separate ignored `.secrets/huggingface.token` and `.secrets/gemini.api-key` files, component-scoped Python loading and direct SDK arguments without global login/export or logging. The bootstrap process uses the Hugging Face token only to acquire a gated project-local snapshot; normal SAM inference is local-only. Default every project-owned model service/worker to load on demand and unload/stop when its queue drains, including every error and teardown path. A warm pool requires explicit later approval and bounded resources.

**Tradeoff:** Direct file loading honors the user's opacity requirement but Python strings cannot be guaranteed to be zeroized; the design minimizes lifetime and prevents persistence/exposure instead. Stop-on-idle reduces resource waste and 8 GB contention but adds cold-start latency.

**Evidence:** User approval; official [Hugging Face token guidance](https://huggingface.co/docs/hub/en/security-tokens), [Hugging Face authentication API](https://huggingface.co/docs/huggingface_hub/main/package_reference/authentication) and [Gemini API-key documentation](https://ai.google.dev/gemini-api/docs/api-key). No credential was received or read and no SDK call was made.

## 2026-09-11: Sprint 1 foundation implemented and reviewed

**Task:** Implement the user-approved Foundation and Contracts sprint without accessing real secrets or running AI models/providers.

**Decision:** Retain public wire schema 0.5 and implement richer prompts/references as internal models. Use Pydantic strict models, defused XML, bounded YAML/JSON inputs, project-root path resolution, opaque service-scoped secret loading, deterministic reference gates, FastAPI/HTTPX ASGI contracts, an application-owned state/queue, and canonical sync/async stop-on-idle resource managers. Return HTTP 503 for unconfigured readiness and a prompt-redacted request-validation receipt.

**Dependency evidence:** Python 3.12.10; pinned direct manifests and a generated 38-package lock in `.venv`; project-local cache/temp/wheelhouse. Exact installed APIs/signatures and limitations are in [N005](docs/note/N005-sprint1-dependency-verification.md).

**QA evidence:** 145 passed, 2 platform skips, 87.83% coverage, Flake8/compileall/pip check/CLI doctor/offline wheel resolution passed. Ruff and mypy are blocked by Windows Application Control and are not reported as passed. See [the test report](tests/SPRINT1_TEST_REPORT.md).

**Security/resource evidence:** No real credential content was read. No model, GPU, network provider or long-lived server was used. Secret handling fails closed on unsafe POSIX modes and Windows DACL metadata; Windows decisions use an explicit owner/trustee allowlist and redacted subprocess failures. Resource tests cover success, error, timeout, cancellation, delayed cleanup and cleanup-failure retry; warm residency remains rejected.

**Gemini budget:** The user identified the current ignored Gemini credential as free-tier and will provide a billed credential only when needed. Its presence does not authorize a call or imply available quota; `allow_cloud` remains false in the development profile.

**Remaining:** Windows junction and POSIX permission validation on capable hosts; Ruff/mypy on an allowed host; all Qwen/SAM/embedding/editor/live-quality work belongs to later authorized sprints.

**Delivery:** Sprint 1 implementation commit `25f6f602d55ad6cbdef3b38a9fe198702bfc8257` was pushed normally to `origin/main`. The project state returned to `PLANNING`; no later AI-integration sprint is implied or authorized by this delivery.

## 2026-09-11: Proposed Sprint 2 Qwen vision audit service

**Task:** Produce a clear Sprint 2 plan and identify user decisions before coding.

**Proposal:** Scope Sprint 2 to the local Qwen audit path: full AuditPlan contracts/validators, V06 rendering, an explicit-local OpenAI-compatible client, a project-owned llama.cpp supervisor, artifact bootstrap/manifest controls, bounded schema repair, CPU adversarial tests and optional authorized RTX 5070 live smoke. Defer SAM, retrieval embeddings, editors and edited-image verification.

**Artifact/runtime direction:** Prefer the non-MTP third-party Unsloth `UD-Q2_K_XL` 2-bit GGUF with its same-revision F16 projector, served by a pinned official project-local llama.cpp CUDA build. This is not approved or live-tested. Exact revisions/hashes and API versions must be reverified immediately before implementation.

**Why:** llama.cpp directly matches the required GGUF/projector topology and exposes an OpenAI-compatible multimodal endpoint. The larger inspected 2-bit candidate is a reasonable first quality test within the user's quantization constraint, while F16 avoids the F32 projector's larger footprint. Quality and 8 GB fit remain experiments, not conclusions.

**Security/lifecycle:** Do not use global installation or implicit `-hf` caching. Normal inference is local-only from a verified artifact set. Do not read the Hugging Face token for a public anonymous download. Bind to loopback, disallow redirects/remote image URLs and stop the owned server when idle.

**Evidence and unresolved decisions:** See [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md). User approval is needed for the third-party artifacts, prebuilt versus source-built llama.cpp and controlled download/live GPU scope. No dependency installation, model/runtime download, secret access or inference occurred during planning.

## Entry format for future work

For each meaningful decision, record date, task, question, specification requirement, chosen action, why it was necessary, alternatives, tradeoffs, risks, affected files, research links, tests actually run, unresolved questions and user approval where needed. Use precise states such as proposed, approved, implemented, tested, blocked or superseded. A template heading is not evidence of completed work.
