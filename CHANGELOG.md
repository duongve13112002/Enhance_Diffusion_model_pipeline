# Changelog

## Documentation release 0.15: Sprint 6 knowledge platform implementation

Added immutable `knowledge-v1` contracts, secure versioned import, a project-local SQLite WAL store, append-only audit evidence, optimistic concurrency and default-deny rights/provenance/applicability enforcement. Record revisions are never updated in place; incompatible graph links, cycles, stale evidence, invalid bundles and unsafe archive/path inputs fail closed.

Implemented the pinned Qwen3-Embedding-0.6B managed backend boundary and an evidence-bound external OpenAI-compatible embedding client. Managed scheduling supports multiple admitted requests, compatible query/document micro-batches, dynamic per-device workers and unload-on-idle without silent provider fallback. Added SQLite FTS5 plus exact-cosine snapshots, atomic activation, per-requirement candidate retrieval, deterministic conflict gates and immutable `reference_bundle_v1` editor/cloud/verifier projections.

Added an additive wire schema 0.6 with redacted prompt-evidence and optional frozen-bundle identity while preserving schema 0.5 behavior. Added the bounded `knowledge-v1` curator API and store-backed loopback service with idempotency, ETags, request/response/deadline/concurrency limits, trusted-gateway injection and truthful feature disclosure.

Added the React 19/TypeScript/Vite curator application with project-local pnpm/cache/temp/browser/build paths, exact dependency lock, same-origin public runtime configuration, corpus/graph/provenance/rights/review/index/retrieval/bundle/audit workflows, unit tests and Playwright coverage. Windows/Ubuntu CI now pins Node 24 and Ubuntu 24.04 for this frontend matrix.

Final lifecycle review added admission-scheduled embedding request expiry while retaining expired queue placeholders and physical device ownership until non-killable load, inference and close operations finish. Independent review reports no remaining P0/P1/P2. The local release gate passes 1,784 Python tests/seven platform skips at 85.10% coverage, repository-wide static/type/package checks, 40 Vitest tests, the frontend build and five mocked-route Playwright workflows. CI now independently enforces `coverage report --fail-under=85` after pytest-cov so a threshold message cannot return a false-green job. The Gemini shared-budget overlap regression uses a deterministic two-caller barrier instead of scheduler-sensitive sleep timing; production behavior and configuration are unchanged. Hotfix commit `bd4c966ac23c8339ecf50867eda05540df599d73` passed all four jobs in Actions run `35457184807`, with Ubuntu at 85.06% and Windows at 85.11% coverage.

The pre-registered Sprint 5 C06 attempt is retained as negative evidence: SDXL kept the canvas but changed core composition, while Gemini preserved the scene naturally but changed canvas dimensions. Sprint 5 remains `TESTING`. Sprint 6 also remains `TESTING` until a curator-reviewed 300–800-record pilot, the required retrieval-quality thresholds and live managed/external embedding certification are complete; no draft record or CPU double is represented as production evidence.

## Documentation release 0.14: Sprint 5 configuration and recovery gates

Promoted configuration review to a blocking task and release gate. Every runtime assignment now carries `Configuration impact`; every handoff includes a row-by-row audit linking operational values to validated schema, explicit profiles and non-default override or failure tests. Added a reusable agent task template and a persisted Sprint 5 configuration audit. AGENTS.md and CLAUDE.md remain byte-identical.

Removed implicit editor activation from minimal runtime settings. Active Gemini and managed/external editor profiles must declare their complete configuration. External editor profiles no longer claim a local backend; reviewed request capabilities and response identity bind the compatible remote backend. Added effective configuration and failure coverage for Qwen readiness, CPU worker counts, shutdown deadlines, Gemini image/reference limits, editor prompt bounds, explicit seeds, FLUX RAM/VRAM budgets and process-tree enforcement.

Implemented the Qwen-first trusted requirement ledger, bounded Gemini Flash-Lite fallback planning, shared crash-safe paid-call accounting and fail-closed correction gate. The repaired Gemini image adapter completed one diagnostic and one overlapping A/B pair within the approved budget, but geometry/text limitations keep those candidates evaluation-only.

Hardened provider-authored semantic atomization so one binding cannot absorb unrelated content or duplicate another cue. Added one admitted planner deadline with a configurable cleanup reserve; queue wait, Qwen work and retry/fallback eligibility stop at the work cutoff, while managed startup failures become redacted review evidence.

Added exact project-local FLUX.2 Klein component/GGUF manifests and a private native-mask adapter. Exact inspection fixed two mismapped timestep matrices and requires full 169-key coverage. The final explicit-prompt Windows/RTX 5070 run completed full/partial/empty cases and one true two-item batch under explicit 6 GiB total VRAM, 1 GiB reserve and 16 GiB process-tree RAM budgets; observed peaks were 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS, followed by complete teardown. A separate live private service run admitted two independent callers into one compatible batch and also tore down cleanly. Pixel-exact preservation, WeeLLM redistribution licensing and a reviewed accepted full-flow edit remain open.

Introduced the Sprint 5 multi-format package boundary for complete Diffusers snapshots and explicit Hugging Face/ComfyUI-style components. FLUX.2 and Qwen Image family/variant/task/format combinations remain separate capability units; unsupported or unqualified combinations fail before compute and are never silently converted or promoted.

Added fail-closed managed editor resource admission with configurable physical minima, capacity fractions, aggregate host-worker accounting, common per-device VRAM limits and bounded Windows/Linux/NVIDIA probes. Added distinct concurrent OpenAI Embeddings and Images Edit transports with exact protocol identities, capability evidence, ambient-SDK isolation, bounded hostile-input handling and lifecycle-owned timeout/cancellation behavior. Independent adversarial QA covered the changed schema, resource, provider, security, concurrency, cancellation and cleanup surfaces beyond the authored fixtures.

The current local release command passes 1,530 tests with four expected Windows platform skips and 85.09% branch-aware coverage. Repository-wide Ruff check/format, Flake8, strict mypy across 80 source files, compileall, dependency integrity, diff checks and independent review pass. Test-only hotfix `5209eca01cd37445749a5af9ead06272c53df60e` passed enforced Actions run `35444662362`: Windows 1,533 tests/one skip at 85.05%, Ubuntu 1,529 tests/five skips at 85.02%, with all static/type/compile/rule-sync steps green. A later Windows-only 10 ms cleanup-margin race was stabilized without changing runtime defaults, and the Linux matrix was pinned to Ubuntu 24.04 to prevent the announced alias migration. Commit `511e92141fe06f012746bfcadbf8f823d1c86875` passed enforced run `35445799752` with the same per-OS counts and coverage and no migration annotation. Sprint 5 remains `TESTING` because the reviewed accepted end-to-end quality criterion and private FLUX license gate are not complete.

## Documentation release 0.11: Sprint 4 editors and correction slice

Implemented evidence-bound provider-neutral editor contracts, deterministic V06 instruction compilation, the real Google GenAI `gemini-3.1-flash-lite-image` adapter and the real Diffusers SDXL Inpainting 0.1 adapter. Added external HTTPS editor transport, transient process-backed managed SDXL execution, bounded batching/backpressure/deadlines, raw candidate retention and capability discovery that cannot advertise native-mask or concurrency behavior without exact live reports.

Added reviewed-plan replay import, deterministic support assembly from existing/host-subregion/placement/global geometry, reference/right/default-deny binding, technical raw-candidate verification, Qwen/reviewed-Luna visual verification, application result gating, a one-round correction state machine and a production composition root for pre-registered concurrent correction API execution. The API never reconstructs context-bound trusted plans or edit requests directly from untrusted JSON.

Expanded Qwen to future multi-GPU replica or verified llama.cpp sharding topologies with least-active leasing, isolated cold-start failures and stop-on-idle lifecycle. SAM and SDXL now validate one worker per selected CUDA device and sufficient concurrent admission, dynamically distribute independent batches across workers and retain per-worker micro-batching. CPU tests prove simulated 2/4-worker overlap and every-slot use; physical multi-GPU live inference remains not run.

Acquired and hash-verified the exact 18-file SDXL snapshot under the project root. Windows/RTX 5070 live evidence passed empty/full/partial masks, source canvas, raw output, adapter list batching and two independent service requests coalesced into one micro-batch. Peak board use was 7,254 MiB of 8,151 MiB and returned to zero after transient child reaping. Visible face changes mean the result is not a naturalness or pixel-exact certificate.

Added nine generated private C01-C14 fixtures covering natural language, tags, JSON and XML; objects, attributes, counts, relations/events, global context, negation, reference version/scope, ambiguous selection, analysis coordinates and tiny-detail abstention. A managed concurrent Qwen run produced no complete semantic-ledger pass. One persistent GPT-5.6 Luna simulation produced context-valid replays, but no edit route passed hidden PM review. Accepted C08/C09 safe flows terminated no-op/review without invoking an editor.

The minimum two-call Gemini A/B live run reached the provider with 1.797 seconds of overlap, closed both clients and used zero retries, but returned no image candidates. The failed report is retained and cannot mint a capability. Future API failures are classified into bounded status categories without retaining provider response text or details.

Final CPU coverage, independent release review, Git delivery and Windows/Ubuntu CI status are recorded in [the Sprint 4 report](tests/SPRINT4_TEST_REPORT.md) and [handoff](HANDOFF_STATUS.md).

Final release commit `afce027740763d68d9672816480311abcde92fbd` passed Actions run `34706328867` with an explicit `--cov-fail-under=85` gate. Windows passed 1,022 tests/one skip at 85.08%; Ubuntu passed 1,018 tests/five skips at 85.02%. Both jobs passed install, Flake8, Ruff, strict mypy, compileall and synchronized-rule checks with Node 24 actions.

## Documentation release 0.10: Sprint 3 SAM 3 segmentation

Implemented strict SAM request/result contracts, original-canvas lossless masks, conservative instance selection and deterministic visible/host/placement/global/protected edit-support geometry. Added the real pinned Transformers `Sam3Model`/`Sam3Processor` adapter with text, positive/negative box and combined prompts, official postprocessing and configurable cached vision features.

Added one provider-neutral contract for managed and arbitrary compatible external SAM services: bounded binary multipart requests, strict JSON/mask responses, explicit HTTPS credentials, non-serial ASGI dispatch, no shared filesystem assumption and no silent provider fallback. Added a shared compatible batching/backpressure/deadline scheduler. Retrofitted Qwen with two or more llama.cpp parallel slots and reference-counted leases so one request cannot stop another.

Independent release review added bounded admission before multipart body consumption and one absolute upload-to-response deadline, preventing authenticated slow clients from bypassing concurrency and timeout limits. The lightweight parent now checks lazy image headers, a configurable 16,777,216-pixel default cap and bounded EXIF orientation without loading/copying pixels; full decode remains in the transient child. Aggregate response budgeting is enforced while candidates are constructed: masks are converted one at a time, no partial candidate prefix is returned, and an indivisible query that cannot fit reports `resource_limited` before IPC encoding.

Replaced logical in-process SAM unload after independent lifecycle review showed native RAM remained allocated. Managed inference now uses transient compute children with bounded JSON framing, project-local offline runtime paths, Windows kill-on-close Job Objects, Linux parent-death/process-group guards and finite graceful/terminate/kill/reap escalation. Tests cover hangs, OOM, crashes, corrupt IPC, recovery, cleanup-handle retention, launch/close races and real Windows child allocation/reaping.

Installed and hash-verified the exact gated `facebook/sam3` Transformers snapshot and the compatible Windows CUDA dependency profile inside the shared project `.venv`; native `sam3.pt` was excluded. Generated four non-private edge fixtures. The final Windows/RTX 5070 run passed six semantic cases and one batch-size-two concurrent case, measured a 3.77 GB peak child working set and 2,994 MiB peak board VRAM, reaped all seven generations and returned board use to zero. Cached/uncached masks reached 0.999703 minimum binary IoU. Qwen's live two-request gate observed 4.659 seconds of overlap and stopped after the final lease.

The final local CPU gate passes 572 tests with 2 platform skips and 85.48% branch-aware coverage. Ruff, formatting, strict mypy across 36 source modules on native Windows and explicit Linux targets, Flake8, compileall and dependency integrity pass. Windows/Ubuntu CI remains the delivery gate and installs a narrow Torch 2.14.0 CPU profile for real adapter tests. Updated checkout/setup-python actions to commit-pinned Node 24 releases.

The first observed matrix run confirmed the Node 24 migration but exposed clean-environment mypy gaps before tests: optional Transformers was absent, and Linux stubs rejected Windows-only API assumptions. The included narrow missing-import policy, explicit Job Object fields and capability-checked/fail-closed Windows launch paths pass native and Linux-targeted mypy. Subsequent test stabilization and the final matrix below closed the delivery gate.

Final delivery commit `ce576bf9484c18397e85b8cda1055f7b6c371300` passed Actions run `34691018333` on Windows and Ubuntu. Every install, lint, format, mypy, CPU/coverage, compile and synchronized-rule step passed, with neither the Node 20 deprecation warning nor the missing-NumPy Torch warning.

Linux/H200 live behavior, external live endpoints, embeddings, Gemini/local editing and end-to-end correction remain pending and are not implied by this release.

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
