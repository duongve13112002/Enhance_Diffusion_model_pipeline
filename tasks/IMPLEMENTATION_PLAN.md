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

Approval status: approved by the user on 2026-09-11. Execution status: complete and delivered. State path: `PLANNING` to `IMPLEMENTING` to `TESTING` to `REVIEWING` to `READY TO RELEASE` to `PLANNING` for the next sprint.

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

- **Current status:** Sprint 1 Foundation and Contracts is implemented, CPU-tested and delivered.
- **What was already done:** Environment/bootstrap, contracts, prompt/reference models, path/secret/resource controls, service/API/state foundation, dependency evidence and CPU QA are complete.
- **What the next agent must do:** Use the project snapshot and Sprint 1 test report to plan the next user-authorized sprint without assuming AI runtime readiness.
- **What must not be repeated:** Do not redo foundation contracts, read real secret files, install globally, write outside the project, download models without policy, leave owned processes/models idle or replace missing AI adapters with success-shaped mocks.

## Approved Sprint 2: Local Qwen Vision Audit Service

Approval status: baseline and implementation authorized by the user on 2026-09-11, including controlled project-local downloads and bounded RTX 5070 live smoke. Execution status: delivered in implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805`; project state returned to `PLANNING`. Immutable revisions/hashes, the Windows runtime, image-bearing transport, a minimal validated AuditPlan, stop-on-idle behavior and independent local QA passed; Linux/H200 live and broad human-reviewed quality remain separate gates. See [N006](../docs/note/N006-qwen35-2b-gguf-service-planning.md).

### Sprint objective

Implement a complete, production-oriented Qwen3.5-2B GGUF vision audit service and application adapter. It must render the V06 audit prompt, transmit the generated source image as real multimodal input, validate a full `AuditPlan`, expose truthful capability evidence, handle bounded structural repair, and stop all owned server/RAM/VRAM resources when idle. Sprint 2 must not implement SAM, retrieval embeddings or either editor.

### Approved baseline decisions

- Model baseline: non-MTP `unsloth/Qwen3.5-2B-GGUF`, `Qwen3.5-2B-UD-Q2_K_XL.gguf`, with `mmproj-F16.gguf` from immutable revision `f6d5376be1edb4d416d56da11e5397a961aca8ae`; local size/hash verification passed.
- Runtime baseline: official llama.cpp b10883/`91f6a6cf361385700bbe15981f0f39909df77498`, stored or built below the project root and bound only to loopback in managed mode. Windows release artifacts are verified; Linux source-build support is implemented but not live-run.
- Transport: pinned `openai` Python client using an explicit validated loopback `base_url`; Chat Completions is the compatibility baseline until the selected server proves another supported contract.
- Stage scope: implement `audit_plan` plus at most one unambiguous `schema_repair` call sharing the existing extra-call budget. Reuse-ready transport is required; edited-image verification remains a later sprint.
- Dev execution: one worker, full 25-layer GPU offload, GPU projector, reasoning disabled and 1,024 image tokens on the RTX 5070 8 GB profile. CPU/projector fallback is explicit. No simultaneous SAM/editor residency; the process terminates when the owned task ends.
- Global platform invariant: all shared project code/contracts support Windows and Linux. Sprint 2 provides platform-aware native runtime manifests, Windows and Linux configuration/smoke entrypoints and CPU CI on both operating systems; only Windows/RTX 5070 live evidence is available in the current host.

### Work packages and agent assignments

| Work package | Primary role | Required result |
|---|---|---|
| S2-01 decision closure and version pinning | PM + AI Engineer | User decisions recorded; immutable model/projector/runtime/library revisions, hashes, licenses and compatibility evidence selected. |
| S2-02 dependency and artifact profiles | DevOps + Developer | Separate pinned Qwen/client profile, project-local wheel/runtime staging, complete artifact manifest and atomic bootstrap with lock/recovery. |
| S2-03 AuditPlan domain contracts | BA + Developer | Deeply immutable typed AuditPlan models and cross-field validators for sources, IDs, dependency graphs, observation/visibility, regions, edits, policy and references. |
| S2-04 prompt rendering and input manifest | BA + AI Engineer | Deterministic V06 renderer, exact original-prompt authority, safe JSON embedding, ordered source/reference images, hashes and bounded context accounting. |
| S2-05 OpenAI-compatible Qwen client | Developer | Explicit local-only endpoint, image data transfer, model identity binding, finite timeout/output/retry budgets, raw-response ownership and redacted failures. |
| S2-06 llama.cpp service supervisor | DevOps + Developer | Project-local executable/model paths, loopback launch, readiness probe, process ownership, crash/timeout/cancel handling and stop-on-idle teardown. |
| S2-07 response validation and repair | Developer + AI Engineer | Strict JSON extraction, truncation/finish-state handling, one bounded structural repair, semantic validation and honest review/unsupported/failure outcomes. |
| S2-08 CPU contract and adversarial QA | QA | No-network fake-transport tests for prompt injection, malformed/truncated JSON, invented IDs, cycles, policy escalation, retry/idempotency and cleanup. |
| S2-09 optional live vision smoke | AI Engineer + QA | If authorized, real paired-artifact image-dependence, no-op/negation/count/relation/missing-object/ambiguity tests plus RAM/VRAM and lifecycle evidence. |
| S2-10 documentation and Git delivery | PM + QA | Research/API note, setup/smoke instructions, truthful test report, snapshot/status, manifest, review, commit and normal `origin/main` push. |

### Planned modules and interfaces

- Add `src/image_correction/audit_plan.py` for strict domain models and deterministic cross-field validation. Do not trust model-supplied paths, permissions, mandatory flags or provider settings.
- Add `src/image_correction/vlm_prompts.py` for versioned V06 template loading/rendering, prompt-template hashes, JSON-safe substitutions and context-budget accounting.
- Add `src/image_correction/qwen_client.py` for the OpenAI-compatible request/response adapter, explicit local endpoint validation, image encoding, deadlines, bounded retries and finish-state inspection.
- Add `src/image_correction/qwen_service.py` for owned llama.cpp process configuration, start/readiness/stop behavior and capability evidence.
- Add `src/image_correction/model_artifacts.py` for immutable repository/revision/file/hash manifests, download policy, staging locks, interrupted-download cleanup and atomic promotion.
- Extend configuration with separate artifact repository/revision/files, runtime executable/build identity, loopback host/port, context/output/image budgets, retry/deadline settings, GPU layers/device choice and explicit CPU fallback.
- Add platform-aware runtime selection for Windows/Linux, x86-64 architecture and CUDA/CPU variants; reject a runtime bundle selected for another operating system or accelerator.
- Extend CLI with read-only artifact/service doctor checks and explicit bootstrap/live-smoke commands. Bootstrap and smoke must never run as side effects of import, ordinary tests or the existing doctor.
- Add CPU unit/contract/integration tests plus a separately labelled user-run GPU smoke script and report.

### Control flow

1. Validate the Sprint 1 `CorrectionRequest`, prompt envelopes, policy and reference bindings.
2. Resolve a complete, hash-verified local model/projector/runtime manifest; otherwise return setup-required without starting the server.
3. Acquire the owned Qwen service lease and start llama-server on the configured loopback endpoint only.
4. Verify liveness, readiness, expected model/runtime revisions and multimodal capability evidence.
5. Render only VLM base + audit supplement + minimal schema/data; attach SOURCE and the approved reference subset with an ordered image manifest.
6. Call the local endpoint with finite deadline, output-token limit and zero automatic semantic retry.
7. Retain the raw private response under the owning run, parse strict JSON and validate AuditPlan structure plus cross-field semantics.
8. If and only if the failure is unambiguous structure and budget remains, perform one schema-repair call; otherwise return review/failure without inventing data.
9. Register redacted result/provenance artifacts, release the lease and confirm llama-server terminates when no work remains.

### Acceptance criteria

- Exact model, projector, llama.cpp and Python dependency revisions/hashes are recorded; readiness fails on a missing, mixed, changed or incomplete artifact set.
- All environments, executables, models, caches, staging, temp, logs and run outputs remain below the project root. No global installer/cache/login is used.
- The client cannot omit or redirect the local base URL, follow a redirect to another origin, submit a remote image URL, silently change model alias or retry an unknown completion unsafely.
- The source image reaches the model with the matching projector. When live smoke is authorized, the same question over materially different images produces image-dependent evidence.
- AuditPlan covers entity, attribute, count, identity, relation, event, global and negative requirements without making enhanced-only details mandatory.
- Validators reject invented source spans/IDs/references, cycles, invalid regions, edits without violated requirements, absent-object SAM queries, unauthorized placement/global/pose changes and hidden no-op edits.
- JSON extraction rejects prose/fences/multiple objects, non-finite values, oversized/truncated output and unsupported finish states. Repair occurs at most once and cannot change semantic meaning.
- Success, invalid output, server crash, timeout, cancellation and test teardown all stop the owned service and release RAM/VRAM. No warm pool is enabled.
- Default suite is CPU-bounded and network/model-free. Live model/GPU evidence is reported separately and never inferred from mocks.
- Documentation, notes, status, snapshot, synchronized AGENTS/CLAUDE validation, manifest and Git delivery evidence are current.

### Planned test matrix

| Category | Minimum cases | Evidence label |
|---|---|---|
| Contract/unit | All AuditPlan variants, valid no-op/edit/review, duplicate/unknown IDs, source-span mismatch, graph cycles, geometry/policy conflicts. | CPU unit |
| Transport | Exact URL/model/image order, base64 image payload, no redirects, timeout, connection error, retry/unknown-completion behavior, response-size bound. | CPU contract with fake transport |
| Service lifecycle | Start only on lease, readiness mismatch, crash, timeout, cancellation, concurrent requests, queue drain and forced teardown. | CPU process-double/integration |
| Bootstrap | Download disabled, anonymous/auth-required policy, expected hashes, partial/mixed revision, lock contention, interrupted staging and atomic promotion. | CPU mocked download; no model claim |
| Prompt/security | Arbitrary caption formats, multilingual spans, prompt injection in image/reference text, redacted logs/errors and context overflow without silent truncation. | CPU prompt/security regression |
| Live vision, if authorized | Two-image dependence, projector mismatch failure, no-op, attribute violation, negation, count, relation, missing object and ambiguous/occluded content. | GPU live + human review |
| Resource measurement, if authorized | Peak process RAM/VRAM, startup/shutdown, tokens/second, timeout/cancel cleanup on one RTX 5070. | Dev GPU performance observation |

### Explicitly out of Sprint 2

- SAM 3 download/inference or mask composition.
- Embedding model/index selection and reference-corpus construction.
- Gemini or local editor calls and any edited-image quality claim.
- Full `VERIFY_V06` acceptance of edited candidates.
- H200 throughput/SLA or multi-GPU live claims.
- Linux/H200 live success claims without an actual Linux/H200 run; Linux CPU CI and user-run smoke support remain required.
- Fine-tuning/training and automatic cloud fallback.

### Risks and stop conditions

- Do not download until the user accepts the artifact publisher/variant and live scope. Do not use the Hugging Face token for a public artifact unless authentication is actually required and authorized.
- Stop if the exact projector pairing, artifact license/provenance, hash, local cache containment or llama.cpp multimodal support cannot be verified.
- A 2-bit VLM may not meet audit precision. Keep quality as an explicit live gate and propose a higher quantization/model only with evidence and user approval; never substitute silently.
- Long prompts/references may exceed the measured context budget. Return review or use a validated coverage-preserving grouping strategy; never truncate obligations silently.
- The same small VLM is not independent verification. Sprint 2 validates audit capability only.

### Sprint 2 handoff contract

- **Current status:** Sprint 2 implementation was delivered; a bounded post-delivery Ubuntu mypy hotfix is `READY TO RELEASE`.
- **What was already done:** Every planned code package and command is implemented. Image-dependence and one minimal no-op AuditPlan passed on the RTX 5070 with measured teardown; Windows CI also passed every step.
- **What the next agent must do:** Push the capability-checked `ctypes.windll` fix and observe both Windows/Ubuntu jobs before closing the hotfix.
- **What must not be repeated:** Do not redownload artifacts, rerun the known automatic-reasoning CUDA failure, read credentials, call Gemini, rebuild Sprint 1 or infer Linux/H200/broad semantic quality from Windows smoke evidence.

### Post-delivery CI portability hotfix

Purpose: repair the Ubuntu static-analysis failure observed in GitHub Actions run `34629159276` without changing runtime behavior. The Linux mypy environment correctly rejects direct `ctypes.windll` attribute access even though the function has an `os.name == "nt"` runtime guard.

Affected scope: replace direct Windows-loader access in `qwen_smoke.py` with a capability-checked lookup, add a unit failure-path case for an unavailable Windows loader, run all local CPU/static gates, update status/evidence, push normally and observe both matrix jobs. Acceptance passed in hotfix commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` and Actions run `34629947969`; no model, GPU, credential file or cloud provider was needed.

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
