# Implementation Notes and Decision Log

This file must be updated continuously during implementation. It records decisions beyond the specification, necessary deviations, tradeoffs, rejected alternatives, risks and anything the user needs to know. Do not wait until final delivery to reconstruct the history.

Release 0.10 includes the Sprint 1 foundation, Sprint 2 Qwen vision audit and Sprint 3 SAM 3 segmentation implementation. Earlier proposal and corrected-failure entries remain historical decision records.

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

## 2026-09-11: Sprint 2 Qwen vision audit implemented and live-tested

**Task:** Implement the approved local/remote-compatible Qwen audit service, keep every project artifact local, stop all owned resources when idle and support Windows plus Linux globally.

**Artifact decision:** Pin the user-approved non-MTP Unsloth `Qwen3.5-2B-UD-Q2_K_XL.gguf` and same-revision `mmproj-F16.gguf` at revision `f6d5376be1edb4d416d56da11e5397a961aca8ae`. Pin official llama.cpp b10883/`91f6a6cf361385700bbe15981f0f39909df77498`. Windows uses verified CUDA 13.3 release archives; Linux uses a project-local static source build because the release does not provide the equivalent Linux CUDA bundle. Downloads are command-gated, staged, hash-checked and atomically promoted. The public model repository was downloaded anonymously, so the available Hugging Face token was not read.

**Transport/service decision:** Use `openai==3.13.0` with explicit base URL, zero automatic retries, disabled redirects/proxies, ordered in-memory data URLs and JSON-schema output. Managed-local mode is numeric loopback and owns the llama.cpp process. External mode accepts an explicitly authorized HTTPS endpoint on another backend with a lazily loaded project-local service credential; it cannot claim local runtime artifacts or fall back to a public provider.

**Validation decision:** Treat all VLM output as untrusted. AuditPlan validation binds exact source spans, registries, candidate/reference IDs, normalized geometry, dependency graphs, policy permissions, violated requirements and no-op/review/edit consistency. Raw responses remain private run-owned artifacts. One optional schema-repair call can correct only bounded structural errors and shares the request budget.

**CUDA finding:** The first full-GPU image request failed at CUDA synchronization while llama.cpp reasoning/template behavior was automatic. Capacity was ruled out as the simple explanation: CPU-model/GPU-projector, partial-model/GPU-projector and full 25/25 model plus GPU projector all passed after `--reasoning off --reasoning-budget 0`. The final full-GPU image-dependence test used about 2,328 MiB sampled board VRAM, not the 8 GB limit. The failure resembles upstream Qwen3.5 M-RoPE/image-position reports but is recorded as a supported hypothesis, not a proven identical root cause. CPU projector remains a slower fallback.

**Live evidence:** The final generated fox/car test returned the correct distinct subjects with 2.094-second startup and 3.281/0.703-second calls. A separate `A fox.` V06 audit was rerun after the last prompt change, recorded both current template hashes, and produced one validated satisfied requirement with `unchanged`. Both stopped the owned server and returned observed project GPU use to zero. See [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md) and the [Sprint 2 report](tests/SPRINT2_TEST_REPORT.md).

**CPU evidence before the CI hotfix:** 305 passed, 2 platform skips and 85.01% branch-aware coverage after independent QA repairs and final static-type cleanup. Ruff check/format, strict mypy across 22 source modules, Flake8, compileall, `pip check`, offline artifact verification and offline wheel resolution passed. The later Linux-stub issue and current 306-test evidence are recorded below.

**Extended quality finding:** Count output improved after explicit prompt constraints, but the 2-bit model still emitted an unjustified full-frame box. It omitted the negative clause in `A fox with no car.`, collapsed `A red fox standing in a green meadow.` into one entity requirement, and looped to truncation while claiming the absent car in `A fox beside a blue car.` required no edit. Transport, raw retention and cleanup failed closed, but no structural validator can detect requirements the model never emits.

**Independent QA repairs:** The final review closed fail-open reference scopes, untrusted metadata forwarding, enhanced-prompt omission, requirement status/observation inconsistencies, edit-policy gating, raw-artifact I/O redaction, Hub/Xet cache escape, exact artifact-set verification, CPU/GPU placement ambiguity, Windows child-process cleanup, supervisor handle loss, CI failure masking and fixed-port test flakiness. The current-template AuditPlan live rerun closed the final prompt-provenance blocker.

**Proposal requiring user decision:** Keep the small Qwen model as a visual observer and supply a frozen requirement ledger from a separately evaluated text stage/upstream contract, or first test a higher Qwen3.5-2B quantization against the same fixed matrix. Do not silently substitute the model or promote this proposal to an approved architecture.

**Remaining:** Production requirement-planner decision, broader human-reviewed Qwen accuracy, Linux/H200 source build/live smoke, SAM 3, embeddings, Gemini, local editor and end-to-end quality. Do not infer those results from the basic Sprint 2 smoke.

**Delivery:** Sprint 2 implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805` was pushed normally to `origin/main`. GitHub CLI 2.100.0 is installed but has no authenticated host, the repository is private to anonymous access and the in-app browser is signed out, so the Actions result is recorded as `not_observed`, not passed. The project state returned to `PLANNING` for the open planner-quality decision and later user-authorized sprints.

## 2026-09-12: Linux CI portability hotfix

**Observed failure:** After GitHub CLI authentication became available, Actions run `34629159276` showed the Windows job passing every step and Ubuntu failing only strict mypy. Linux ctypes stubs correctly rejected two direct `ctypes.windll` references in the Windows RSS sampler; runtime `os.name` branching did not narrow the platform-specific module surface for static analysis.

**Fix and evidence:** Resolve the optional Windows loader with `getattr(ctypes, "windll", None)` and fail closed when unavailable. Added a regression test for this capability boundary. Local evidence after the change is 306 passed, 2 platform skips, 85.03% coverage; Ruff check/format, strict mypy across 22 modules, Flake8, compileall and `pip check` pass. Hotfix commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` was pushed normally. Actions run `34629947969` then passed every step on Ubuntu in 48 seconds and Windows in 1 minute 9 seconds. No model, GPU, secret or cloud service was used for this hotfix.

## 2026-09-12: Proposed Sprint 3 SAM 3 segmentation service

**Task:** Produce a detailed Sprint 3 plan and identify user decisions before writing SAM code.

**Proposal:** Scope Sprint 3 to real Transformers image concept segmentation, original-canvas masks, conservative instance selection, deterministic edit-support composition, job-scoped vision-feature reuse, managed/on-demand lifecycle, optional external HTTPS transport and bounded RTX 5070 live evidence. Defer editors, embeddings, video, training and the open Qwen requirement-ledger decision.

**Artifact/dependency direction:** Prefer only the Transformers-compatible files in gated `facebook/sam3`, with planning-time revision `3c879f39826c281e95690f02c7821c4de09afae7`; exclude duplicate native `sam3.pt`. Use a dedicated project-local service environment. Transformers 5.17.0, PyTorch 2.14.0 and TorchVision 0.29.0 are current planning candidates, not tested locks. Begin with documented 1008-pixel eager SDPA inference and BF16 as the first GPU candidate; custom resolution and compilation require separate parity evidence.

**Contract decision proposed:** SAM returns bounded candidates, original-size masks, boxes/scores and provenance. Trusted application logic selects by ROI/identity or returns review; confidence alone does not establish identity. Existing masks, host subregions, placements and global support remain distinct. An empty SAM response does not prove absence.

**Evidence and decisions:** [N007](docs/note/N007-sprint3-sam3-transformers-planning.md) records official API/source/model/license evidence and five user gates. No dependency, model, credential, GPU or service was used during planning.

## 2026-09-12: Sprint 3 decisions approved and implementation started

**User decisions:** Gated model access is accepted; controlled download and bounded RTX 5070 live testing are authorized; external service support and conservative candidate selection are required. Reuse the root `.venv` to avoid duplicate packages and split only on demonstrated conflict. The service must support concurrent calls rather than an eligible workload completing strictly one-by-one. Generated fixtures should cover ordinary and edge cases. All live resources stop immediately after the queue drains.

**Global service clarification:** Any stage may call an explicitly configured compatible external service and does not have to be self-deployed or localhost. Managed and external modes share versioned request/response, capability and concurrency contracts. External services cannot depend on project filesystem paths; the client cannot claim ownership of remote artifacts or silently fall back to another provider.

**Interim live evidence and correction:** The first real Windows/RTX 5070 SAM run passed six functional cases and a compatible two-request micro-batch. Scheduler workers drained and the CLI process exit returned observed board memory to the 0 MiB baseline. However, samples after logical adapter unload still showed roughly 3.85 GB process RSS, so an independent reviewer correctly rejected the initial `service_stopped` claim. Cache clearing/reference deletion cannot bound a hung CUDA call or prove native RAM release inside a persistent ASGI process. Sprint 3 therefore remains implementing while a transient child compute-process supervisor is added and revalidated.

**Final lifecycle and concurrency evidence:** Managed SAM now uses one transient supervised compute child per compatible batch. Bounded framed JSON IPC, Windows Job Object ownership, Linux parent-death/process-group guards, project-local offline runtime paths and finite graceful/terminate/kill/reap escalation replace the rejected in-process lifecycle. The final Windows run passed six semantic cases plus batch size two, measured 3,768,426,496 bytes peak child RSS and 2,994 MiB peak board VRAM, reaped seven of seven generations and returned child/GPU residency to zero. Cached/uncached masks reached 0.999703 minimum binary IoU. Qwen's two-slot live gate recorded 4.659 seconds of overlapping request time and stopped after the last lease. See [Sprint 3 evidence](tests/SPRINT3_TEST_REPORT.md).

**Release-review repairs:** Endpoint admission is acquired before reading an authenticated multipart body and held through response serialization; a single absolute deadline covers upload, parse, validation, the remaining scheduler wait and serialization. The lightweight parent uses lazy image headers, a configurable 16,777,216-pixel default cap and a bounded 256 KiB TIFF orientation parser; it never calls Pillow pixel load/copy/transpose, while full decode remains in the transient child. Worker output has a separately configured aggregate response budget no larger than its frame. The adapter converts only one mask at a time, retains only budgeted PNG data and returns a complete `resource_limited` query result instead of a partial candidate prefix. A defense-in-depth canonical JSON check prevents oversized result frames. Clean CPU CI installs exact Torch 2.14.0 CPU wheels from the dedicated official index so adapter tests are not skipped.

**Final CPU evidence:** 572 passed, 2 platform skips and 85.48% branch-aware coverage after the cross-platform typing regressions. Ruff check/format, strict mypy across 36 source modules on the native and explicit Linux targets, Flake8, compileall and `pip check` pass. Final Actions run `34691018333` passed the full Windows/Ubuntu matrix.

**Implementation interpretation:** Keep separate SAM requirements/platform wheel evidence while sharing the environment. On one GPU, admit calls concurrently and form compatible bounded micro-batches; across multiple GPUs, use dynamically assigned parallel workers. Return all candidate masks and let trusted ROI/identity logic select or review. Use reviewed queries for SAM evaluation so the known Qwen planner limitation does not contaminate segmentation evidence.

**Response-budget remediation:** A valid worst-case set of base64 PNG masks could exceed the child IPC frame despite request-frame checks. `worker_max_response_bytes` is now propagated into the transient child and the adapter. It reserves explicit `resource_limited` results, processes raw mask tensors by index, retains only response-budgeted PNG candidates and base64-encodes only a complete query result that fits canonical JSON. The final protocol check is a defense-in-depth frame guard. A limited query exposes no candidate prefix, so missing candidates are visible rather than silently dropped. CPU evidence: 136 focused adapter/worker/process/config tests and 185 SAM unit/integration tests passed; Ruff check/format and strict mypy passed for the changed source modules. No GPU, model download, secret or network operation was used for this remediation.

**CI addition:** Replace SHA-pinned Node 20 checkout/setup-python revisions with official Node 24 releases pinned by full SHA. Planning inspection identified checkout v7.0.1 commit `3d3c42e5aac5ba805825da76410c181273ba90b1` and setup-python v7.0.0 commit `5fda3b95a4ea91299a34e894583c3862153e4b97`; verify action metadata and hosted-runner compatibility before delivery.

## 2026-09-12: Sprint 3 cross-platform mypy remediation

**Observed failure:** The first Sprint 3 Windows/Ubuntu CPU matrix failed before its tests at strict mypy. The CPU profile intentionally installs Torch but not the optional Transformers SAM runtime, leaving the top-level `transformers` import unresolved. Ubuntu's platform stubs also correctly reject direct assumptions about Windows-only `ctypes.get_last_error` and `subprocess.CREATE_NO_WINDOW`; conditional runtime branches do not make those names visible to static analysis. `WindowsJob` instance fields also needed declarations outside its platform-gated constructor.

**Decision:** Add one narrow missing-import override for the top-level `transformers` module. It does not skip an installed package, so developer environments with Transformers retain its available type information. Declare `WindowsJob` ownership fields. Use capability lookups for Windows-only APIs. On a missing `get_last_error`, report the ordinary enumeration failure without fabricating an error code. On Windows, require a valid integer `CREATE_NO_WINDOW` flag and fail closed if unavailable; Linux still has zero creation flags.

**Evidence:** Focused adapter/process/ownership tests, strict mypy across 36 source modules, Ruff check/format and Flake8 passed. No model, GPU, credential, network or provider operation was used. The subsequent delivery and final green matrix are recorded below.

## 2026-09-12: Sprint 3 CI test and NumPy remediation

**Observed failure:** Cross-platform typing commit `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25` was pushed normally. Actions run `34690562687` passed mypy on both operating systems but failed tests. Ubuntu's `subprocess` module intentionally lacks the Windows-only hidden-window flag, making the regression fixture's ordinary monkeypatch assignment invalid. On Windows, the stalled-upload regression used a 0.05-second service deadline; its later valid recovery request returned 422 under full CI scheduling. Repeated isolation implicated inadequate fixture timing slack, but the status code alone is not proof of a production timeout. Both were test defects, not a reason to weaken runtime behavior.

**Decision:** Use `raising=False` when the test creates a synthetic Windows-only subprocess attribute. Keep the test's endpoint timeout finite, but raise that isolated fixture's deadline to 0.5 seconds and retain an outer one-second bound; include the recovery response body in a failed assertion. Pin `numpy==2.5.3` in `requirements-dev.txt` so the Torch CPU adapter path initializes without its missing-NumPy warning. The workflow still installs Torch only from its dedicated CPU index, then installs development requirements through normal PyPI; no extra index is introduced. `requirements.lock` remains the separately documented Sprint 2 foundation snapshot.

**Evidence:** The stalled-upload test passed 12 consecutive local invocations. The ASGI/process focused set passed, and the complete CPU suite passed 572 tests with 2 expected platform skips at 85.48% branch-aware coverage in 25.07 seconds. Ruff check/format, Flake8, strict mypy, compileall and `pip check` passed; local NumPy reports 2.5.3. No model, GPU, credential, network or provider operation was used. A fresh matrix remains required evidence for warning-free cross-platform CI.

## 2026-09-12: Sprint 3 final delivery

**Delivery:** CI-test stabilization commit `ce576bf9484c18397e85b8cda1055f7b6c371300` was pushed normally to `origin/main`. Actions run `34691018333` passed every Windows step in 2 minutes 51 seconds and every Ubuntu step in 2 minutes 6 seconds, including isolated dependency installation, Flake8, Ruff, strict mypy, the full CPU/coverage suite, compileall and synchronized agent rules. Log inspection found neither the Node 20 deprecation warning nor Torch's missing-NumPy warning. Sprint 3 is `DONE`; Linux/H200 live inference, external live endpoints, editors, embeddings and end-to-end correction remain future work.

## 2026-09-12: Sprint 4 scope and usage-aware PM planning

**User direction:** The next sprint should deliver more product behavior than the preceding stage-focused sprints. The PM should handle simple, bounded and low-risk fixes directly instead of creating unnecessary agent context/usage; delegation remains appropriate for hard specialist work, independent QA and meaningful parallel execution.

**Proposal:** Combine both editor adapters, capability gating, deterministic and visual verification, application-owned result gating, concurrent service behavior and a one-round executable correction flow from a reviewed frozen `AuditPlan`. This creates a useful vertical slice while keeping semantic embedding/retrieval and the unresolved Qwen 2-bit completeness problem outside the sprint. Recommend Gemini 3.1 Flash Image for broad semantic editing and SDXL Inpainting 0.1 as the first native-mask managed-local development candidate, with all alternatives reachable through the same external editor contract. See [N008](docs/note/N008-sprint4-editor-and-correction-planning.md).

**Unapproved gates:** The user must decide the local backend, local artifact/RTX authorization, permission for at most three free-tier Gemini synthetic calls and whether editing requires a reviewed plan or Sprint 4 must also add a stronger planner service. No dependencies, artifacts, secrets, cloud calls, GPU work or implementation code were used for this proposal.

## 2026-09-12: Expanded Sprint 4 and Luna evaluation simulation

**User decisions:** Approve SDXL Inpainting 0.1 as a concurrent service baseline, authorize controlled project-local model/dependency acquisition and bounded RTX 5070 testing, provide a paid Gemini key while limiting calls, and expand Sprint 4 to detailed full-flow testing. Local editor orchestration must remain backend-neutral so Qwen Image Edit and FLUX.2 adapters can be added later. The user clarified that GPT-5.6 Luna means a Codex subagent simulating the VLM during the flow, not an OpenAI API integration.

**Evidence and interpretation:** Current official Google documentation shows `gemini-3.1-flash-lite-image` supports image editing at 1K only and lists a lower price than `gemini-3.1-flash-image`; neither image model has a free API tier. Official OpenAI documentation confirms GPT-5.6 Luna can accept image input, but that API fact does not turn a Codex subagent into a deployable project service. Current FLUX.2 documentation supports a backend-neutral future-adapter design. See [N008](docs/note/N008-sprint4-editor-and-correction-planning.md).

**Decision:** Use one context-preserving Luna subagent only when fixture/candidate images exist. It emits validated, prompt/image-hash-bound AuditPlan or verification artifacts for the reviewed/replay boundary and is labeled `luna_agent_simulation`. Compare it with live Qwen on the same C01-C14 matrix. Do not spawn an agent per case and do not advertise a Luna production endpoint. The remaining pre-code gate is the contradictory Gemini wording plus approval of the proposed six-call ceiling. No implementation, model acquisition, secret access or provider call occurred.

## 2026-09-12: Sprint 4 implementation authorization

**Confirmed:** `gemini-3.1-flash-lite-image` is the default paid editor because it is cheaper than Flash Image. Flash Image is disabled without separate approval. The entire Sprint has a hard ceiling of six Gemini image-edit calls, including the soft-guide A/B pair, and ambiguous failures are never retried automatically.

**State transition:** All pre-code Sprint 4 decisions are closed. M4 and the scoped M5 vertical slice moved to `in_progress`; the overall project moved from `PLANNING` to `IMPLEMENTING`. Exact dependency/artifact inspection precedes installation and acquisition, and all agents remain bound by the synchronized project rules.

**VLM priority clarification:** Qwen3.5-2B remains the preferred VLM. Each evaluation case receives one normal call and at most one bounded schema-repair/re-evaluation call. Luna simulation is invoked only if Qwen still fails to answer, validate or cover the case's mandatory expectation ledger; the report retains the Qwen failure rather than presenting Luna as a transparent fallback.

**Future multi-GPU clarification:** Although current development and deployment descriptions each name one GPU, all self-hosted services must use every eligible configured GPU in future topologies. Independent jobs are dynamically assigned to per-device workers, compatible requests may micro-batch per GPU, and coupled scene edits are not split merely for utilization. Oversized single models need supported sharding/offload rather than replicated-worker claims. CPU simulations cover multi-device scheduling; live claims remain hardware-specific.

## 2026-09-12: Sprint 4 implementation checkpoint

**Dependencies and artifacts:** The shared project `.venv` resolves Google GenAI 2.23.0, Diffusers 0.40.0, Accelerate 1.15.0 and the existing Torch 2.14.0+cu130 stack; `pip check` passes. `requirements-editor-windows-cu130.lock` records the exact Windows runtime closure. The approved SDXL Inpainting snapshot at revision `115134f363124c53c7d878647567d04daf26e41e` was acquired anonymously through project Python, verified against its immutable 18-file manifest and promoted under `models/editors/`. The selected files total 6,941,218,469 bytes. Downloads, package caches and staging remained under the project root. This acquisition did not load the model or allocate VRAM.

**Implemented CPU boundaries:** Provider-neutral editor contracts, deterministic V06 compilation, the real Gemini Flash Lite adapter, the real Diffusers SDXL backend, managed/external editor service transport, transient per-device workers, deterministic technical verification, bounded advisory visual verification, application result gating and the one-round reviewed-plan/replay state machine are implemented. CPU tests demonstrate compatible one-device micro-batching and simulated dynamic 2/4-device dispatch; these simulations do not certify live multi-GPU inference. Native-mask and concurrency capabilities remain unadvertised until same-runtime live evidence exists.

**Evaluation fixtures:** Nine generated, non-private source/reference images cover the C01-C14 cap/version/fine-detail, lakeside structure/reflection/lighting, child activity/count, umbrella contact and crowd/instance-assignment classes. They are stored only in ignored `outputs/sprint4/fixtures/`; the committed evaluation manifest records their bounded project-local identities and expectation ledger without committing generated pixels. Prompt representation varies across natural-language, tag, JSON and XML cases.

**Current evidence and remaining gates:** The completed editor/compiler/verification/pipeline focus set passed 148 tests with one expected Windows symlink skip. The local editor focus set passed 32 tests, and its previously timing-sensitive sibling-deadline regression passed 20 repeated agent runs after bounded fixture timing repair. No Gemini request, SDXL inference, Qwen C01-C14 audit or Luna simulation has run yet. Live Windows mask polarity, quality, leakage, concurrency and complete teardown; bounded Gemini calls; Qwen-first evaluation; conditional Luna replay; full static/CPU suite; independent release review; CI and Git delivery remain required.

## 2026-09-12: Sprint 4 Windows live editor and Qwen evaluation checkpoint

**SDXL backend qualification:** The immutable v4 report at `runs/sprint4-sdxl-live/qualification-v4/` passed the real Diffusers SDXL FP16 backend on the 1,024 by 1,536 source. Empty, full, partial and exact two-item list-batch cases retained five raw candidates. Peak board use was 7,254 MiB of the reported 8,151 MiB; the child was reaped and board use returned from 0 MiB to 0 MiB. Partial cases changed the requested region more than the outside region, but visible inspection also showed semantic changes to the face. This report proves mask transport, geometry, raw output, backend batching and lifecycle only; it is not a naturalness or product-quality certificate.

**Qualification failures retained:** Earlier immutable runs document two harness defects. One placed best-effort CUDA cache cleanup before evidence persistence. The next exposed that the restricted Windows child environment omitted `PROGRAMFILES`, causing NVML initialization to fail. Evidence is now persisted before non-authoritative cache cleanup, failure codes are bounded and redacted, immutable runtime identity is captured before model load, and only the required system driver location is passed while every cache/temp/home path remains project-local.

**SDXL service concurrency:** A direct list batch is no longer accepted as service-concurrency evidence. The v2 service report at `runs/sprint4-sdxl-live/service-concurrency-v2/` records two independent caller submissions coalesced into one exact batch, pre-admission invalid-request isolation, queued-deadline sibling isolation, four admissions, three completions, zero scheduler rejections, two fully reaped transient child generations, 7,254 MiB peak board use and return to the 0 MiB baseline. Only the combination of the immutable base and service reports mints `MICRO_BATCH` capacity two; base evidence alone remains `CAPACITY_ONE`. Multi-GPU live behavior is still not run.

**Qwen-first C01-C14:** The first attempt correctly stopped before inference because ignored fixtures were outside the Qwen client's owned `runs/` input boundary. The runner now hash-verifies and stages exact copies create-only under `runs/sprint4-evaluation/inputs/` instead of widening client path permissions. The fresh live run received one response for every case, used one managed server generation with at most two concurrent calls, then stopped the server and returned board VRAM to 0 MiB. Nine outputs validated structurally but none passed the trusted semantic coverage ledger; five outputs failed through truncation or strict response validation. Only C08 selected the expected route. All fourteen cases therefore entered the user-approved Luna simulation boundary.

**Luna evidence boundary:** The first Luna input export was rejected because it included evaluation answers. The committed runner now strips requirement/status/route/applicability outcomes and exposes only upstream prompt/image/reference-role/reference-scope/selection/policy evidence plus bounded Qwen exhaustion provenance. Original Luna candidates were also rejected because they used a non-project schema. A single schema-focused repair is in progress; no Luna artifact becomes reviewed or frozen until the application validates it against the trusted context and the PM reviews its semantics.

**Remaining:** Gemini has not been called. The Gemini fixed-1K, instruction-only/soft-guide and concurrent-call evidence gates, Luna validation, selected full-flow executions, complete CPU/static review, documentation reconciliation, manifest regeneration, Git delivery and fresh Windows/Ubuntu CI remain active.

## 2026-09-12: Sprint 4 multi-GPU and Luna review checkpoint

**Multi-GPU requirement:** The user clarified that every offline/self-hosted GPU service must scale beyond the current one-GPU development and server profiles and should use all explicitly selected compatible GPUs. The synchronized working rules and `docs/gpu-execution.md` now state this as a project-wide requirement for VLM, segmentation, embedding and editing services.

**Implementation consequence:** Managed SAM and SDXL configuration now rejects a CUDA topology whose worker count does not equal the selected GPU count, and rejects a concurrency limit too small to admit every selected worker. This makes an accidentally ignored configured GPU a validation failure rather than a silent throughput loss. Qwen retains two explicit verified topology classes: one replica per selected GPU for independent-request throughput, or one backend-supported sharded server when a single model/request requires it.

**CPU evidence:** A new SAM scheduling regression uses two simulated device slots, proves that both slots execute work, observes two overlapping active batches and confirms unload after drain. This is scheduler evidence only; no multi-GPU hardware run occurred. The focused configuration/SAM/editor/Qwen service set passed 114 tests, and Ruff passed for the changed files.

**Luna review:** The single persistent GPT-5.6 Luna evaluation agent produced 14 context-valid V06 payloads after schema repair. Hidden expectation-ledger scoring found only C08 complete and route-safe; the other 13 plans omitted or misclassified at least one mandatory requirement. Those artifacts remain unreviewed, non-production evidence and are not authorized to invoke an editor. This prevents schema validity from being mistaken for semantic adequacy.

**Final Luna self-review:** One answer-key-blind semantic self-review produced another 14 context-valid v4 payloads. Hidden scoring accepted only C09; C08 regressed and no edit route passed the complete ledger. Further repair was stopped rather than tuning the VLM simulation against hidden expectations. The safe full-flow result is therefore no-op/review stopping, not an edited-output success claim.

**Safe full-flow execution:** The PM froze only the accepted C08 v3 and C09 v4 artifacts and passed the actual fixture bytes through production `ReviewedCorrectionComposer`. C08 terminated `no_op` with `reviewed_plan_no_op`; C09 terminated `needs_review` with `reviewed_plan_requires_review`. Both stopped at the plan stage with no editor result. This is positive evidence for conservative flow control, not successful edit quality.

**Gemini live attempt:** The first create-only qualification stopped before client creation because the user-created key file inherited broad Windows read principals; its report records zero calls. The exact file ACL was restricted to the current owner, SYSTEM and Administrators without opening or displaying the credential. The next run used only the minimum two logical A/B calls. Their provider intervals overlapped by 1.797 seconds and both clients closed, but both ended as `gemini_request_failed` without a candidate. No further application call was made. N009 later established that the report did not observe SDK-internal retries and the error classifier caught the wrong Interactions exception family, so zero transport retries and the provider status were not established. This remains failed cloud-live evidence and does not mint Gemini concurrency or quality capability.

**Final concurrency-test remediation:** A full coverage run exposed a real Windows sampling race, not merely a pytest warning. Concurrent monitors each created a new local `ctypes.Structure` class and reassigned the shared `GetProcessMemoryInfo.argtypes`, allowing one call to validate a pointer against another call's class identity. The structure now has one stable module-level identity. An eight-thread regression plus the formerly timing-sensitive scheduler failure test and SAM leaking-worker path passed ten repeated rounds (30 tests) with unhandled-thread warnings promoted to errors. The scheduler fixture also gained synchronized caller release and a bounded coalescing window to test its intended two-item failure propagation deterministically.

**Independent release-review repairs:** Qwen replica-pool reservations now cover the complete supervisor lease and selection never probes a supervisor lock while holding the pool lock, allowing cold per-GPU replicas to start concurrently. No-op support assembly verifies source provenance before returning without decoding. Replay keys include the job ID; evaluation replay imports compare trusted evidence-source, planner-provider/model and reviewer expectations instead of accepting artifact self-claims. Visual verification preserves reviewed `not_applicable` requirements. Correction API bindings are atomic one-shot execution authorizations: concurrent duplicates cannot start the same physical edit twice, and edit-runner failure invokes bounded cleanup before returning a redacted error. These are CPU/contract protections; they do not expand any live model, cloud or physical multi-GPU capability claim.

**Final local acceptance:** The complete suite passed 1,018 tests with three expected platform skips and 85.03% branch-aware coverage. Ruff check/format, Flake8, strict mypy across 61 source modules, compileall, `pip check`, offline bootstraps, rule synchronization and link validation pass. The independent reviewer reported no remaining P0/P1 blocker. A final formatting-only cleanup retained a focused 10-test pass; a subsequent attempt to repeat the complete local suite stopped during collection when Windows Smart App Control blocked the unchanged CUDA Torch DLL, so fresh clean Windows/Ubuntu CPU CI remains the delivery gate rather than misreporting that host-policy block as a test failure.

## 2026-09-12: Sprint 4 first CI remediation

**Observed failure:** Implementation commit `2004ee0bf420d644435d2520202840fb35a31962` was pushed normally. Actions run `34705053989` passed dependency installation, Flake8, Ruff and strict mypy on Windows and Ubuntu, then failed the CPU suite. Four strict-live evaluation tests depended on ignored development images that cannot exist in a clean checkout. The transient editor fixture allowed only one second for Python child cold start. Three Linux-only failures came from a test helper that created only `.venv/Scripts/python.exe`; one worker result was consequently a bounded setup failure rather than the expected fake result. These are test defects and do not justify weakening production path containment, deadlines or platform validation.

**Decision and evidence:** Strict-live tests now generate one deterministic PNG and complete hash/header metadata for every source/reference asset below their isolated test project. The normal transient child fixture has five seconds for cold start while the explicit hang case retains its 0.3-second deadline. The fake virtualenv helper chooses `Scripts/python.exe` on Windows and `bin/python` elsewhere. The focused evaluation/process/platform set passes 32 tests locally; Ruff, format, Flake8 and strict mypy remain clean. A fresh Windows/Ubuntu matrix is required before release completion.

**Second run:** Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made every Ubuntu step green in run `34705507553`: 1,016 tests passed, five platform skips retained coverage, and compile/rule-sync completed. Windows passed install/lint/mypy and 1,019 tests with one platform skip, but a separate subprocess used only ten seconds to import the lightweight SAM service and prove Torch/Transformers were absent; under the full runner load it timed out before its assertion. Raise only that finite test-harness allowance to 30 seconds. This does not change a production request, shutdown or kill deadline.

**Coverage-enforcement finding:** Import-check commit `9381416ac20a7715b39837286b66913084bdef92` made the action appear green: Windows passed 1,020 tests with one skip at 85.01%, while Ubuntu passed 1,016 with five platform skips but its coverage report was 84.95%. Pytest-cov did not convert the configured report threshold into a failing exit without the explicit command option. Treat the Ubuntu result as false-green. Add `--cov-fail-under=85` to the workflow and add platform-neutral regressions for cross-candidate technical evidence, final decisions without technical evidence, redacted preflight/compiler/editor failures, invalid editor outputs and response-identity mismatches. This adds meaningful coverage buffer without lowering the threshold or excluding source. The focused pipeline set passes 31 tests and reports 95% for `correction_pipeline.py`; fresh CI is the authoritative aggregate gate.

## 2026-09-12: Sprint 4 final delivery

**Delivery:** Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` was pushed normally to `origin/main`. Actions run `34706328867` passed all enforced Windows and Ubuntu steps. Windows passed 1,022 tests with one platform skip at 85.08%; Ubuntu passed 1,018 tests with five platform skips at 85.02%. Both jobs also passed dependency integrity, Flake8, Ruff, strict mypy, compileall and synchronized AGENTS/CLAUDE checks. Node 24 actions ran without the deprecated Node 20 warning. Sprint 4 moved to `DONE`; Linux/H200, physical multi-GPU, successful Gemini output, autonomous C01-C14 edit quality and embeddings remain separate future evidence or milestone work.

## 2026-09-13: Sprint 5 recovery planning and Gemini diagnosis

**User clarification:** The supplied Gemini credential is associated with paid usage. Free-tier availability is not an explanation for the two failed Sprint 4 calls.

**Verified diagnosis:** At commit `150470b50aa7bb1c3f44761ef612a4125564cb32`, `gemini_editor.py` catches `google.genai.errors.APIError`. Exact installed-source inspection of Google GenAI 2.23.0 shows that the Interactions bridge raises a distinct NextGen compatibility `APIError`; it is not a subclass of the public type. The historical failures therefore fell through to `gemini_request_failed`, and their provider status cannot be reconstructed from the deliberately redacted report. The same bridge maps configured `HttpRetryOptions(attempts=1)` to `max_retries=1`, so the logical two-call report is not transport-level proof of zero retries. Offline request-model inspection found no separate defect in the current text/image blocks, 1K inline JPEG response format or minimal thinking fields. No credential was read and no cloud request occurred during the diagnosis. See [N009](docs/note/N009-sprint5-recovery-planning.md).

**Initial Sprint 5 proposal:** Repair the Gemini error/retry boundary and add durable call accounting; introduce a provider-neutral trusted requirement-ledger service before Qwen observation; bind Qwen evidence to pre-existing mandatory IDs; qualify SDXL only with tight operation-specific support and preservation evidence; and execute representative real edits through the existing final gate. The next section records the user's decisions and the expanded Flash-Lite/WeeLLM direction; it supersedes this paragraph's original open choices.

**Delivery boundary:** Sprint 5 should produce at least one real quality-reviewed accepted edit. Full reference-corpus retrieval/C01-C14 autonomy remains Sprint 6, while Linux/H200, physical multi-GPU, production load/security and SLA certification remain Sprint 7.

## 2026-09-13: Sprint 5 Qwen-first fallback and WeeLLM/FLUX.2 planning

**User decisions:** Qwen3.5-2B remains the main VLM. The user approved five logical Gemini image-edit calls, allowed sparse `gemini-3.1-flash-lite` planning with the same Gemini credential after bounded Qwen failure, retained GPT-5.6 Luna as a VLM simulation option and asked Sprint 5 to integrate WeeLLM/FLUX.2 Klein 4B. Implementation was explicitly deferred while research and planning are reviewed.

**Provider boundary:** Flash-Lite accepts image input and schema-constrained text output but cannot edit images. Production order is Qwen normal, at most one bounded Qwen repair/re-evaluation, then one explicitly admitted Flash-Lite fallback. Luna remains answer-key-blind evaluation replay rather than a deployable provider. Google quotas are project-scoped, so planner and editor roles use distinct logical ceilings within one durable accounting ledger.

**WeeLLM finding:** Exact revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` contains a real FLUX.2 layer-streaming implementation. Its 2 GB VRAM, 2.3 GB RAM and roughly 61-second RTX 3050 row is upstream self-report without a test suite, CI or raw benchmark artifact. The ordinary FLUX.2 path does not accept native mask/strength, while the WeeLLM wrapper silently filters unsupported kwargs. Its download helpers are not project-local by default, its mutable pipeline and non-waiting executor cleanup are not a production concurrency/lifecycle design, and the repository lacks a license text despite MIT metadata.

**Initial plan change:** Sprint 5 gained a disabled experimental FLUX adapter behind the delivered editor contract. It must pin source/artifact revisions, reject unsupported controls, prohibit runtime downloads, run in transient per-device children and retain raw candidates. Capacity one is allowed only during correctness qualification; without actual safe overlap or compatible batching, the provider remains disabled/unsupported and cannot be called a compliant project service. The next decision entry supersedes the original optional/no-native-mask boundary. See [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md).

**Activity boundary:** Three research agents covered Gemini, Luna and WeeLLM independently. No code, dependency installation, model download, secret inspection, API call or GPU run occurred. The project remains `PLANNING`.

## 2026-09-13: Sprint 5 planning decisions completed

**Approved limits and artifacts:** The user approved at most three `gemini-3.1-flash-lite` planner fallback calls in addition to five Gemini image-edit calls. Both limits use one crash-safe provider ledger, each admitted planner case receives at most one fallback call, and automatic retries remain prohibited. The selected local artifact profile is FLUX Q4_K_M plus Qwen3-4B Q5_K_M, with only the required VAE, tokenizer, scheduler and configuration components acquired into project-local storage after implementation authorization.

**Editor decision:** FLUX.2 Klein native-mask is now the primary local backend requirement. SDXL Inpainting remains an optional backend selected explicitly through service configuration and is never a silent fallback. One service instance loads only the configured backend so incompatible heavy models do not remain resident together.

**Technical consequence:** The inspected WeeLLM revision does not expose native mask or strength and silently filters unsupported kwargs. Sprint 5 must therefore add an audited adapter/extension around the exact source-verified Diffusers native-inpaint capability, with strict mask polarity, geometry, strength, preservation, concurrency and teardown gates. If those semantics cannot be implemented truthfully, the workstream is blocked rather than relabeled as instruction-only editing.

**Start gate:** Product decisions are complete. This update changes documentation only; code, dependencies, artifacts, secrets, provider calls and GPU execution still require a separate explicit user command.

## 2026-09-13: Sprint 5 implementation authorized

**Authorization:** The user explicitly directed the PM and team to implement the approved Sprint 5 plan under the repository rules. Project state moved to `IMPLEMENTING`.

**Execution split:** Hard Gemini transport/accounting and Qwen-first planner work, hard WeeLLM/FLUX native-mask work, and bounded service/configuration QA are delegated separately. The PM owns integration, small fixes, context/state maintenance, final review and delivery. Each delegated result must use the required four-part handoff and must not expose secrets or repeat completed Sprint 1-4 work.

**Safety gates retained:** Authorization to implement does not turn call ceilings into spend targets or permit unverified downloads. Gemini remains diagnostic-first after zero-retry/accounting repair. FLUX acquisition requires an exact project-local allowlist with revision, size, hash and license evidence; existing Qwen, SAM and SDXL artifacts are not reacquired.

## 2026-09-13: Sprint 5 local-first model paths and live qualification

- User-approved rule: every self-hosted service accepts a configurable model file/directory under the project root, checks that local destination first, and uses only the pinned acquisition source when missing and explicitly permitted. Invalid local content and acquisition failures are setup errors; another model/path/cache is never substituted. `AGENTS.md` and `CLAUDE.md` release 0.12 contain the synchronized rule.
- The trusted requirement ledger, Qwen-first planner, one bounded Qwen repair/re-evaluation, sparse Flash-Lite planner fallback, deterministic audit reconciliation and reviewed pre-editor gate are implemented. Failed/incomplete ledger attempts remain visible evidence and cannot reach SAM/editor work.
- One project-local SQLite WAL ledger owns the five image-edit and three planner call ceilings. Reservations, transport claims and settlement are atomic; ambiguous calls remain charged. The Gemini bridge now uses one total attempt and retains no provider body, prompt or secret.
- Qwen GGUF/projector, SAM3, SDXL and the three FLUX groups accept configurable project-local destinations. Manifest relocation changes only destinations, not repository/revision/file/size/hash identity. Exact unmarked local allowlists may be adopted atomically. External profiles intentionally contain no local model paths.
- The Sprint 5 diagnostic plus overlapping A/B used three of five Gemini image-edit calls. One earlier fallback-planner case used one of three planner calls and failed; no automatic retry occurred. The three Gemini candidates are retained under `runs/sprint5-gemini-live/`. Visual review found natural badge edits but different output geometry and imperfect small text, so same-size, text fidelity and `pixel_exact` remain unqualified.
- The exact FLUX Q4_K_M, Qwen3-4B Q5_K_M and component allowlists were downloaded once through the authorized Python bootstrap, verified offline and retained under `models/`. Duplicate download cache directories were removed after verified promotion. Pinned WeeLLM/gguf packages were installed only in `.venv` with project-local cache/temp settings. Missing upstream WeeLLM license text restricts this to private evaluation.
- Two private FLUX runs loaded the model at 256x384 and 128x192. In both, the empty mask produced a black candidate and Diffusers reported NaN-to-uint8 conversion; the next full-mask call failed with the redacted `runtime_failed` code. Both subprocesses were reaped and observed board memory returned to 0 MiB. Review traced a high-confidence repeated-call defect to WeeLLM text-encoder eviction and a separate unresolved non-finite first-call path. This blocks native-mask correctness, repeated-call readiness, concurrency and production capability.
- A structured `entity:police officer, attribute:bright red cap` case built a complete ledger without spending a planner call, then reached Qwen audit. Qwen marked the visibly dark cap satisfied while describing a mismatch, repeated its note until JSON truncation and returned `needs_review`. The gate retained the ledger, started no SAM/editor work and stopped the owned server with GPU memory back at zero.
- Sprint 5 remains in `TESTING`: code/contract work is substantial, but its stated success criterion requires one reviewed real edit through the final gate. Gemini adapter candidates alone and safe Qwen/FLUX stops do not satisfy that criterion.

## 2026-09-13: FLUX.2 GGUF correction and multi-format package scope

**Root cause and correction:** Exact GGUF metadata comparison found 169 source and 169 required Diffusers transformer entries with two name mismatches. Pinned WeeLLM maps BFL `time_in` to FLUX.1 `time_text_embed`; Diffusers FLUX.2 requires `time_guidance_embed`. The two timestep matrices were never placed from `meta`, causing arbitrary mosaic output and non-finite transformer failures. The project adapter now loads those exact aliases and rejects any remaining missing or extra key before compute. It also retains the one-shot child lifecycle because the pinned text encoder is not safely reusable after eviction.

**Live evidence:** The final explicit-prompt 512x512 private run completed full, partial, empty and one true two-item batch. With the explicit 6 GiB total VRAM budget, 1 GiB reserve, 16 GiB process-tree RAM limit and disabled prefetch it sampled 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS. All children were reaped and board use returned to 0 MiB. Empty-mask and partial outside-mask changes keep `pixel_exact` unsupported. A separate private service run proved two independent submissions coalesced into one batch and completed teardown; the missing WeeLLM license still blocks production.

**Resource-control correction:** Earlier monitoring sampled only the small virtual-environment launcher and understated RAM use. The process adapter and live harness now sum the owned process tree and enforce the configured RAM budget. Windows Job commit-memory limits were tested and rejected after they caused false CUDA allocation failures while board memory remained available; bounded process-tree RSS monitoring and forced teardown are the supported mechanism.

**User-confirmed scope addition:** Sprint 5 now includes a typed package registry/preflight for complete Diffusers snapshots and explicit Hugging Face/ComfyUI-style safetensors/GGUF components across supported FLUX.2 and Qwen Image adapters. Family, variant, task and format remain separate identities. Every concrete adapter requires its companion closure and exact key/name/shape coverage; unsupported combinations fail explicitly. Bulk acquisition/live qualification of every large variant is not implied. See [N011](docs/note/N011-multi-format-editor-model-loading.md).

**S5-05C implementation:** `editor_model_packages.py` now provides the typed package identity, explicit adapter registry and fail-closed preflight. Complete Diffusers snapshots and architecture-specific safetensors/GGUF components remain distinct layouts; immutable artifact identity, required companion closure and registered tensor key/shape metadata are checked without filename inference. The exact FLUX.2 Klein 4B distilled GGUF package is bound to its three approved manifests and private-only adapter. Other FLUX.2/Qwen Image identities remain explicit schema-only unsupported entries and cannot reach compute. Managed FLUX configuration declares the package identity fields; SDXL and external profiles declare them null.

## 2026-09-13: configuration audit promoted to a blocking agent gate

**User correction:** The user observed that operational editor settings had been hidden or hardcoded despite the existing general rule. A prose prohibition was not sufficient to make omissions visible during task assignment and handoff.

**Decision:** AGENTS.md and CLAUDE.md release 0.14 require a `Configuration impact` section before runtime implementation and a row-by-row `Configuration audit` table before handoff. Each changed operational value must identify its validated configuration path, example/profile, non-default override or failure test and retained-literal classification. An ignored configured field, hidden material default, platform-specific hidden value or unclassified runtime literal is release-blocking.

**Sprint consequence:** S5-09 audits the active code rather than treating the rule change as documentation-only. Findings are fixed in source/config/tests or retained as explicit blockers in status; the PM must include the same configuration impact in dependent agent assignments.

## 2026-09-13: configuration gate and private FLUX service overlap verified

**Configuration audit outcome:** Active editor and requirement-planner profiles now require every field explicitly; neither subsystem is silently activated. External backend identity is capability/request-bound, and Qwen external mode rejects managed-only values. Non-default/failure tests cover readiness, workers, Gemini limits, prompts, seed, shutdown and FLUX memory budgets. `tasks/SPRINT5_CONFIGURATION_AUDIT.md` is the persisted evidence table. Independent review found the planner material-default gap and it was repaired with optional absence plus complete active profiles. A subsequent PM formatting review found one private-qualification prompt embedded in source; the CLI/function now requires it as explicit bounded request input, with no fallback text.

**Agent-rule enforcement:** The synchronized rule files now open with a visible non-negotiable stop gate, every runtime assignment and handoff uses `tasks/AGENT_TASK_TEMPLATE.md`, and the delivery checklist rejects missing configuration evidence. Dual-platform CI verifies byte equality and the presence of the gate and template headings so a later documentation edit cannot silently remove the enforcement path. This mechanical check complements review; it cannot prove that runtime code actually consumes a field, so non-default behavior tests remain mandatory.

**Cancellation ownership repair:** Independent release review demonstrated that cancelling `asyncio.to_thread` did not stop the underlying Qwen lease or auditor thread. Blocking owned calls now use a shared non-abandonable thread bridge: cancellation is delayed until the bounded synchronous call exits, so Qwen client contexts release their leases and audit work finishes before the public coroutine reports cancellation or planner timeout. Tests prove direct cancellation waits for context exit, planner deadline returns only after Qwen lease exit and gate cancellation waits for auditor completion. This may extend the apparent planner timeout up to the already bounded inner transport timeout; it prevents a false terminal response while owned work is still resident.

**Private live evidence:** The stale prior FLUX report was rejected after implementation changes, so qualification was rerun rather than bypassing its implementation hash. The refreshed five-case native-mask/backend run passed, then two independent caller threads entered the actual managed editor service at the same monotonic instant and were coalesced into one two-item batch. Both raw candidates were retained, scheduler counters were admitted/completed 2/2 with zero rejection, the worker was reaped, the service closed and GPU memory returned to 0 MiB. The run used no cloud or credential. This remains private evaluation evidence and cannot enable production while the WeeLLM license ambiguity remains.

## 2026-09-19: Resource-envelope and OpenAI-compatible service expansion

**User requirement:** Resume Sprint 5, add configurable lower and upper RAM/VRAM boundaries for the managed diffusion editor, stop before model loading when the host is below the physical minimum, and default the upper capacity fraction to 85%. The proposed physical defaults are 1 GiB VRAM and 4 GiB RAM. VLM, embedding and diffusion editor deployments should also interoperate with compatible remote services such as vLLM/vLLM-Omni or SGLang through OpenAI-shaped APIs.

**Research result and plan:** OpenAI compatibility is task-specific rather than one universal payload: Chat Completions for VLM, Embeddings for embedding services and Images Edit for diffusion editing. Official vLLM-Omni documentation warns that unsupported diffusion parameters can be ignored, so a valid HTTP/image response cannot advertise native-mask or reference capability. The project will retain its richer native editor protocol and add explicit external protocol profiles plus capability probes. External services own their models/resources/lifecycle; this project owns only bounded transport and project-local request/output artifacts. See [N012](docs/note/N012-resource-envelope-and-openai-compatible-services.md).

**Approved lower-bound policy:** The user selected option A. A host or requested budget below its configured physical minimum fails readiness before model load and is never increased implicitly. A requested budget above the configured detected-capacity fraction may clamp downward with structured warning evidence; insufficient currently available capacity remains a readiness failure. S5-13 and S5-14 moved to `IMPLEMENTING` with separate configuration-impact task briefs.

**Maximum-fraction clarification:** The 0.85 RAM/VRAM fractions are profile defaults, not hard maxima. If a user configures either maximum fraction above 1.0, admission emits structured warning evidence and normalizes it to 1.0 (100%). Non-positive or non-finite fractions remain invalid. This normalization does not override the physical-minimum or currently-available-capacity failure gates.

**S5-13 implementation:** The managed editor now discovers host RAM through bounded injectable Windows/Linux adapters and per-device NVIDIA memory through a finite-timeout, no-shell prerequisite probe. Admission happens before artifact verification and registry/model construction. It rejects missing/asymmetric devices, physical or requested values below configured minimums, capacity-fraction ceilings that cannot retain the minimum, and insufficient current availability. Above-ceiling FLUX requests clamp down with immutable redacted evidence; fractions above 1.0 normalize to 1.0 with separate warning codes. The smallest per-device effective VRAM budget and effective host budget feed the FLUX adapter and process-tree watchdog. CPU mode skips GPU discovery and external profiles perform no local resource probe. CPU tests use injected inventories only; no model, GPU, network, provider or secret was used. A startup snapshot cannot reserve capacity or eliminate post-probe TOCTOU pressure, so child allocation failures and teardown remain required runtime defenses.

**Post-repair verification:** The semantic validator now requires each provider binding to own exactly one matching cue without absorbing unrelated content; valid bounded count/negative target spans remain supported. The Qwen planner reserves cleanup inside one admitted deadline and bounds queue wait, provider work and retry/fallback dispatch by the work cutoff. Independent QA found no remaining P0/P1 issue in either repair. The later full Sprint 5 release command passes 1,530 tests with four expected Windows platform skips at 85.09% coverage. Repository-wide Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass. The authoritative category breakdown is in `tests/SPRINT5_TEST_REPORT.md`.

## 2026-09-19: Systematic resource and external-protocol QA complete

**Scope:** S5-13 implements managed editor startup admission and effective RAM/VRAM budgets. S5-14 implements separate OpenAI Embeddings and Images Edit adapters. S5-15 independently reviews the integrated changed surface rather than treating the initial edge-case examples as a closed list.

**Decisions:** Managed host RAM is one aggregate budget divided across model workers; VRAM remains a per-device budget derived from the smallest selected device. Ambiguous CUDA visibility remapping fails closed until the project has an explicit physical/logical identity contract. NVIDIA inventory output is captured with a hard byte ceiling and every acquisition, read, wait, timeout and cleanup failure kills/reaps the owned process and suppresses raw exception chains. External OpenAI transports eagerly load the selected opaque credential once at construction, reject ambient SDK configuration, admit before expensive validation and keep cancelled or timeout-suppressing work owned until it exits. The configured request timeout is a provider-transport wait bound; bounded local validation is off-loop and lifecycle-owned but is not part of that deadline.

**Adversarial evidence:** Review expanded through exact and one-unit resource boundaries, non-finite values, huge/malformed probe data, aggregate worker overcommit, asymmetric GPUs, hostile finite/infinite collection implementations, unexpected response accessors, ambient environment leakage, overload, true overlap, transport timeout, cancellation suppression, close races and one-shot validation-thread exit. Every reproduced P0-P2 defect was repaired and rechecked. The focused resource/OpenAI safety suite passes 138 cases and the full branch-aware CPU suite passes 1,530 tests with four expected Windows platform skips at 85.09% coverage; static/type/package gates pass across 80 source files. No network, credential, model or GPU was used.

**Residual boundary:** Real vLLM/vLLM-Omni/SGLang compatibility, Linux/H200 probes, physical multi-GPU identity/capacity, production load/security/SLA and edit quality remain `not_run`. The QA claim is systematic coverage of changed contracts and state transitions, not mathematical proof of every imaginable input.

## 2026-09-19: Sprint 5 clean-host CI remediation

**Observed failure:** Delivery commit `56743dc1c10cabe1df87c5eb9bd876fea68cce42` triggered Actions run `35444105178`. Both Windows and Ubuntu passed installation, Flake8, Ruff and strict mypy. Ubuntu then exposed three runtime-composition tests that injected only the synchronous Qwen context, causing the asynchronous planner path to construct a platform-specific managed pool. Windows exposed the same clean-checkout artifact dependency plus a 20 ms deadline fixture that could reach its work cutoff before the intended outer-timeout branch.

**Correction and delivery evidence:** Runtime-composition tests now inject both inert client contexts whenever managed construction is outside their scope, so they neither require ignored model artifacts nor depend on the host OS. The outer-timeout regression retains the same production assertion but uses a finite 0.5-second test deadline with a 0.1-second cleanup reserve, avoiding scheduler-load races without changing runtime defaults. Six consecutive timeout reproductions, the 15-case runtime file, the full 1,530-test Windows suite and every local static/type/package gate pass. Hotfix commit `5209eca01cd37445749a5af9ead06272c53df60e` was pushed normally. Enforced Actions run `35444662362` passed install, Flake8, Ruff, strict mypy, CPU coverage, compileall and synchronized-rule checks on both operating systems: Windows passed 1,533 tests/one skip at 85.05%, and Ubuntu passed 1,529 tests/five skips at 85.02%.

**Follow-up runner and timing stabilization:** Documentation-evidence commit `49091186adbe24ee5e071450a9fe8beb11ed663f` left runtime code unchanged. Run `35444996563` passed Ubuntu completely, while Windows passed 1,532 tests before the managed-Qwen absolute-deadline fixture exhausted its 10 ms client-close margin under hosted-runner scheduling. S5-16 increases only the test-owned timing envelope while preserving the close/release/deadline assertions. GitHub also announced that `ubuntu-latest` will migrate to Ubuntu 26.04 beginning 2026-10-19; N013 records the official evidence and the workflow now pins `ubuntu-24.04`. Commit `511e92141fe06f012746bfcadbf8f823d1c86875` passed enforced run `35445799752`: Windows passed 1,533 tests/one skip at 85.05%, Ubuntu 24.04 passed 1,529 tests/five skips at 85.02%, every static/type/compile/rule check passed and the migration annotation was absent. No production timeout, provider, dependency or runtime behavior changed.

## Entry format for future work

For each meaningful decision, record date, task, question, specification requirement, chosen action, why it was necessary, alternatives, tradeoffs, risks, affected files, research links, tests actually run, unresolved questions and user approval where needed. Use precise states such as proposed, approved, implemented, tested, blocked or superseded. A template heading is not evidence of completed work.
