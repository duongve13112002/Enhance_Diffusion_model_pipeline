# Implementation Roadmap and Planning Contract

This is a detailed starting roadmap for the coding agent, not completed implementation. Before code changes, adapt it to the actual repository after requirements analysis, clarification, code inspection and necessary research. Keep [status](STATUS.md), [research index](../docs/note/README.md), and [implementation notes](../implementation-notes.md) current.

## Confirmed discovery context for the next implementation command

- Upstream is a separate generation service. The correction request requires the original prompt and generated image; the enhanced prompt is optional and non-authoritative.
- Prompt representations may be natural language, tags, JSON, XML or another caption format. Preserve raw data and add safe parsing diagnostics/source locators.
- Qwen VLM, SAM 3, embedding and local editor run as separate project-managed services/processes. Their code, environments, models, caches, temporary trees, wheels, builds and outputs remain under this project root.
- Development target: Windows 11, 32 GB RAM and one RTX 5070 with 8 GB VRAM. Deployment target currently described: one H200 GPU.
- Preservation is user-selectable and includes strict `pixel_exact`; unsupported backends must fail or request review honestly.
- The local editor and embedding model are evaluation decisions, not approved selections. See [N003](../docs/note/N003-reference-knowledge-architecture.md), [N004](../docs/note/N004-service-runtime-and-quality-gates.md) and the [project snapshot](PROJECT_CONTEXT.md).
- Do not start code, install dependencies or download models until the user gives the implementation command.

## Approved Sprint 1: Foundation and Contracts

Approval status: approved by the user on 2026-09-11. Execution status: reviewed and ready for Git delivery. State path: `PLANNING` to `IMPLEMENTING` to `TESTING` to `REVIEWING` to `READY TO RELEASE`; successful delivery returns the project to `PLANNING` for the next sprint.

### Sprint objective

Build the safe, CPU-testable foundation that accepts and validates a correction request, owns every project artifact, represents reference applicability, discovers service capabilities and reports truthful states. Sprint 1 does not download or run Qwen, SAM 3, an embedding model, Gemini or a local editor.

### Work packages and ownership

| Work package | Primary role | Required result |
|---|---|---|
| S1-01 repository and environment bootstrap | Developer + DevOps | Python package/service layout; project-local virtual environment strategy; validated cache/temp/wheel/build/model/run roots. |
| S1-02 request and prompt contracts | BA + Developer | `CorrectionRequest`, exact raw prompt preservation, optional enhanced prompt, safe multi-format prompt representation and a reviewed wire 0.5 compatibility/migration strategy. |
| S1-03 reference foundation | AI Engineer + BA | Typed reference/assertion/binding/rights records and deterministic three-state applicability gates without an embedding dependency. |
| S1-04 service and capability contracts | Developer + AI Engineer | Liveness, readiness, service-info, immutable model/runtime evidence, deadlines, idempotency and error taxonomy. |
| S1-05 orchestrator state and resource lifecycle | Developer + DevOps | State machine, artifact ownership, capability gating, one-worker CPU queue, explicit result paths and unload/stop-on-idle resource ownership. |
| S1-06 security and secret loading | Developer + DevOps + QA | Opaque project-local secret-file loader contract, least-privilege service access, redacted errors/logs and failure tests. |
| S1-07 verification and handoff | QA + PM | CPU tests, documentation, decision log, project snapshot and release evidence. |

### Required modules and interfaces

Map names to the created package during implementation; do not create empty production stubs merely to match these suggestions.

- Configuration and project-root discovery with symlink/junction-aware containment checks.
- Artifact registry for `.cache/`, `.tmp/`, `wheelhouse/`, `build/`, `models/`, `runs/` and service-local environments.
- `CorrectionRequest`, policy, prompt record/envelope, registry IDs and canonical source-image metadata.
- Reference concepts, typed edges, assertions, immutable versions, rights actions, bindings and default-deny transfer rules.
- Provider-neutral service-info and domain capability records.
- Orchestrator state transition validator, bounded task queue and result status model.
- Resource manager that starts/loads project services on demand, tracks leases/in-flight work and unloads/stops owned models, workers and servers when the queue drains.
- Secret path configuration and Python-only runtime loader described in [the secret policy](../.secrets/README.md).

### Secret handling within Sprint 1

The user creates the actual files locally; agents and shell tools must never open or display their contents:

```text
<project_root>/.secrets/huggingface.token
<project_root>/.secrets/gemini.api-key
```

Only a Python component reads the appropriate file at runtime. The authorized model-bootstrap component receives the Hugging Face token only while acquiring a gated snapshot; normal SAM inference uses the completed project-local snapshot with `local_files_only` and does not receive that token. The Gemini adapter receives only the Gemini key when an authorized cloud operation runs. The loader passes the Hugging Face value directly through supported `token=` arguments and the Gemini value directly to `genai.Client(api_key=...)`. It must not call a login flow that persists the Hugging Face token into a global cache or Git credential store. It must not export either value globally, include it in exceptions, logs, traces, manifests, command lines, subprocess arguments or object representations.

The secret directory and files are Git-ignored. Configuration stores only validated project-local paths. Tests use dummy values in test-owned project-local temporary files and never inspect the user's real secret files. Missing, empty, unreadable or over-permissioned files fail with a redacted configuration error.

### Acceptance criteria

- The implementation runs only through a confirmed project virtual environment and declares real dependencies without using system/user site-packages.
- Every environment, model, cache, temporary, wheel, build, secret-path and output location is contained under the resolved project root; traversal and symlink/junction escapes fail.
- Mandatory original prompt and generated-image metadata validate; optional enhanced prompt remains non-authoritative.
- Natural-language, tag, JSON, XML and opaque caption strings remain lossless. Malformed structured input and disabled XML external entities produce deterministic diagnostics.
- A reference with a false mandatory applicability fact is rejected; an unknown mandatory fact returns review. Similarity cannot bypass this gate.
- Reference transfer is default-deny and rights are evaluated per action.
- Service liveness, readiness, capability and quality evidence are distinct. Missing capability returns `unsupported` or review without a production mock.
- The orchestrator state machine, bounded one-worker queue, ownership and failure paths pass CPU tests.
- Success, failure, timeout, cancellation and test teardown release all project-owned CPU workers, RAM-heavy model objects, GPU leases and service processes. Default configuration keeps no warm pool; any future warm residency requires explicit user approval, bounded resource budgets and an idle timeout.
- Secret contents never appear in test output, logs, exception text, snapshots, Git diff or the release manifest. Tests prove redaction with dummy secrets.
- Default tests perform no network call, model download, GPU inference or paid Gemini request.
- Documentation, implementation notes, status and the project snapshot are updated; AGENTS.md and CLAUDE.md remain byte-identical.

### Explicitly out of Sprint 1

- Downloading or live-serving the Qwen GGUF/projector pair.
- Live SAM 3 loading or segmentation.
- Selecting or building the embedding index/model.
- Selecting, running or benchmarking a local editor.
- Calling Gemini with the real key.
- RTX 5070 or H200 quality/performance claims.

### Sprint handoff

- **Current status:** Sprint 1 Foundation and Contracts is implemented and CPU-tested; Git delivery is pending.
- **What was already done:** Environment/bootstrap, contracts, prompt/reference models, path/secret/resource controls, service/API/state foundation, dependency evidence and CPU QA are complete.
- **What the next agent must do:** Use the project snapshot and Sprint 1 test report to plan the next user-authorized sprint without assuming AI runtime readiness.
- **What must not be repeated:** Do not redo foundation contracts, read real secret files, install globally, write outside the project, download models without policy, leave owned processes/models idle or replace missing AI adapters with success-shaped mocks.

## M0: Understand, inspect and prepare

Break down requirements, identify ambiguities, and ask before dependent work. Inspect the actual codebase, upstream interfaces, existing tests and dependency conventions. Identify the CPU-only agent environment separately from the 8GB user GPU and H200 server.

Create/select the project virtualenv and verify interpreter ownership before installation or testing. Validate actual library symbols/arguments against the selected versions. Create research notes with purpose, usage, sources and evidence status. Confirm the project-root/model-path strategy and configurable execution profiles. Record a file/module-level implementation plan and test matrix.

Completion evidence: environment check, codebase mapping, clarified decisions, research index, detailed plan and explicit remaining blockers. No speculative compatibility claims.

## M1: Contracts and boundary tests

Implement typed request/policy/result schemas, registry IDs, hashes, canonical coordinates, configuration validation, model path resolution, capability gates and truthful no-op/review/failure statuses. Add English test descriptions and tiny clearly labeled fixtures.

Test ambiguity rejection, invalid sources/IDs, defaults/overrides, project-local download control, forbidden global caches, policy escalation attempts, malformed geometry and no-op without editor execution. Implement dynamic-queue control flow with one-worker and simulated multiple-worker tests on CPU; do not claim actual multi-GPU inference.

## M2: Real VLM adapter

Implement Qwen3.5-2B GGUF vision through the OpenAI client and local endpoint, correct projector, finite token/time/retry budgets, schema validation and stage prompts. Implement complete request/response handling even if live weights/server are unavailable.

When prerequisites are present and a bounded live test is authorized, ask the same question about different images to verify image dependence. Test negation, ambiguity and no-op, not just JSON syntax. If hardware/models prevent live testing, provide the user-run smoke command and record `not_run` or `blocked`, not pass.

## M3: SAM 3 Transformers and edit-support composition

Implement the actual Sam3Model/Sam3Processor snapshot path, text/box prompts, native-size postprocessing, instance selection, host-subregion/placement/global support and mask provenance. Test non-square images, EXIF/crop mappings, empty and multi-instance results, and cached/uncached feature consistency when supported.

Verify imports/API contracts in the isolated environment. Provide a real GPU smoke script with configurable one/multiple GPUs and output artifacts. Do not fall back to the native repository or SAM 2 to disguise an integration failure. Do not make heavy live inference mandatory in the CPU test suite.

## M4: Real editing adapters with known-good plans

Implement both Gemini and a configured local editor, their distinct capabilities, mask modes, image ordering and raw output handling. Contract tests may use explicit doubles; required production adapters may not be stubs.

Run authorized small live tests with a reviewed plan/reference to separate editor errors from planner errors. Report Gemini and local evidence separately. Check returned geometry, mask semantics and leakage. No secret cloud fallback, reference paste, or hidden crop reinsertion. An unavailable key/checkpoint blocks only the corresponding live test.

## M5: End-to-end orchestration and multiple domains

Connect retrieval, audit, validation, grounding/support, editing, technical checks and visual verification. Implement resume/replay with hash invalidation, owned worker lifecycle, logs, CLI and library entrypoints, bounded queues and configuration-based Single-GPU/Multi-GPU operation.

Exercise the multi-domain cases, no-op, missing objects, protected conflicts, ambiguous instances and failures. A manual plan is not autonomous planning. Independent image jobs may run dynamically across workers; coupled editing remains one coordinated logical task.

## M6: Review, documentation, acceptance and Git delivery

Self-review as if an external coding agent will audit the changes. Update README, synchronized AGENTS/CLAUDE, dependencies, setup documentation, runtime prompt versions, research index, implementation notes and test reports. No TODO-shaped required functions, hardcoded deployment settings, decorative comments or fabricated evidence.

Run the CPU-bounded suite in the virtualenv and provide user-run GPU smoke scripts. Distinguish functional completion, task quality and server SLA. User-device live integration precedes H200 performance acceptance; missing hardware must remain a visible pending gate, not a fake test pass.

When the actual GitHub destination/branch and credentials are confirmed, commit reviewed changes with English messages without a Co-Authored-By trailer, then push normally. Do not publish to an unspecified repository or force-push. Record branch/commit/push evidence or the exact blocker. See [delivery checklist](DELIVERY_CHECKLIST.md).

## Per-task plan format

For each concrete task, record purpose, acceptance criteria, inspected files/callers, affected modules, verified APIs, configuration changes, failure behavior, CPU tests, GPU tests, documentation updates, risks/tradeoffs, estimates only when justified, and prerequisites. Update the plan when scope changes rather than silently implementing a different task.

Check the latest user-rule coverage in [USER_RULES_TRACEABILITY.md](USER_RULES_TRACEABILITY.md) before delivery.
