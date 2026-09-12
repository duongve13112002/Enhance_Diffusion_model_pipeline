# Implementation Roadmap and Planning Contract

This is a detailed starting roadmap for the coding agent, not completed implementation. Before code changes, adapt it to the actual repository after requirements analysis, clarification, code inspection and necessary research. Keep [status](STATUS.md), [research index](../docs/note/README.md), and [implementation notes](../implementation-notes.md) current.

## Confirmed discovery context for the next implementation command

- Upstream is a separate generation service. The correction request requires the original prompt and generated image; the enhanced prompt is optional and non-authoritative.
- Prompt representations may be natural language, tags, JSON, XML or another caption format. Preserve raw data and add safe parsing diagnostics/source locators.
- Qwen VLM, SAM 3, embedding and editor are provider-neutral service boundaries. Each stage may use a project-managed process or any explicitly configured compatible external service; localhost/self-deployment is not required. Managed artifacts remain under this project root, external infrastructure remains externally owned, and both modes use the same versioned wire contract without shared paths or silent fallback.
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
| S3-00 cross-service concurrency contract and Qwen retrofit | Architect + Developer + QA | Common bounded-concurrency evidence contract; Qwen parallel slots, shared lifecycle leases and concurrent-request tests/live gate. No service may claim compliance from queue acceptance followed by strict serialization. |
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

- Add a reusable concurrent admission/batching/worker primitive and concurrency evidence fields shared by Qwen, SAM and later embedding/editor services. Record admission limit, batch size/window, active work, queue depth, worker/device ownership, overload result and measured overlap.
- Retrofit Qwen configuration from the current hard-coded one slot/request to bounded configurable concurrency. Share one owned llama-server through reference-counted leases while requests are active, pass concurrent calls to verified llama.cpp parallel slots, and stop only after the last in-flight request completes and the queue drains.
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

- **Current status:** Sprint 2 implementation and its bounded Ubuntu mypy hotfix are delivered with green Windows/Ubuntu CI.
- **What was already done:** Every planned code package and command is implemented. Image-dependence and one minimal no-op AuditPlan passed on the RTX 5070 with measured teardown; Windows CI also passed every step.
- **What the next agent must do:** Treat the delivered Sprint 2 evidence as historical context and continue only from the current project snapshot after explicit user authorization.
- **What must not be repeated:** Do not redownload artifacts, rerun the known automatic-reasoning CUDA failure, read credentials, call Gemini, rebuild Sprint 1 or infer Linux/H200/broad semantic quality from Windows smoke evidence.

### Post-delivery CI portability hotfix

Purpose: repair the Ubuntu static-analysis failure observed in GitHub Actions run `34629159276` without changing runtime behavior. The Linux mypy environment correctly rejects direct `ctypes.windll` attribute access even though the function has an `os.name == "nt"` runtime guard.

Affected scope: replace direct Windows-loader access in `qwen_smoke.py` with a capability-checked lookup, add a unit failure-path case for an unavailable Windows loader, run all local CPU/static gates, update status/evidence, push normally and observe both matrix jobs. Acceptance passed in hotfix commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` and Actions run `34629947969`; no model, GPU, credential file or cloud provider was needed.

## Proposed Sprint 3: SAM 3 Segmentation and Edit-Support Service

Approval status: approved by the user on 2026-09-12, including gated-model acquisition, bounded RTX 5070 live tests, external service support, concurrent request handling and conservative instance selection. Current state: `DONE`; implementation, review, Windows live gates, Git delivery and Windows/Ubuntu CPU CI pass. Research evidence: [N007](../docs/note/N007-sprint3-sam3-transformers-planning.md).

### Sprint objective

Implement a production-oriented image concept-segmentation service using Hugging Face Transformers `Sam3Model` and `Sam3Processor`. It must convert validated AuditPlan region requests into original-canvas instance masks and deterministic edit-support artifacts, preserve ambiguity/review paths, reuse image features safely within one job and release every owned CPU/RAM/VRAM/service resource immediately after work completes.

Sprint 3 establishes grounding and support geometry. It does not perform generative editing, retrieval embedding, Qwen planner replacement, edited-image verification, video tracking or training.

### Proposed technical baseline

- Model repository: gated `facebook/sam3`, planning-time revision `3c879f39826c281e95690f02c7821c4de09afae7`; reverify immediately before download and pin the complete Transformers-compatible file set.
- Weight format: `model.safetensors` plus exact config/processor/tokenizer/license files. Exclude the separate native `sam3.pt` because the required backend is Transformers and duplicate weights waste storage.
- Environment: use the existing root `.venv` while the exact dependency resolver and ABI checks pass, as requested by the user to avoid duplicate packages. Keep a separate SAM dependency profile and platform wheel evidence, but split to `services/sam3/.venv` only if a real conflict is demonstrated. All cache, temp, wheelhouse and build outputs remain under the project root.
- Candidate versions for compatibility testing: Python 3.12, Transformers 5.17.0, PyTorch 2.14.0 and TorchVision 0.29.0. Final manifests must distinguish Windows/Linux and CPU/CUDA wheels and record their actual sources/hashes.
- Initial correctness profile: 1008-pixel processor/model configuration, eager `torch.inference_mode()`, SDPA, batch size one, BF16 candidate on RTX 5070/H200, configurable FP16/FP32 fallback and no default `torch.compile` or custom-resolution optimization.
- Query surface: text concepts, positive boxes, negative boxes and documented text/box combinations. Point prompts, native predictor APIs, tracker/video APIs and generic pipeline substitution are excluded.
- Output surface: original-canvas binary instance masks, absolute/normalized XYXY boxes, scores, stable candidate/query IDs, model/processor/config provenance and lossless application-owned mask artifacts.

These are proposals, not tested pins. User approval and installed/live evidence are required before they become runtime claims.

### Work packages and agent assignments

| Work package | Primary role | Required result |
|---|---|---|
| S3-01 decision, license and immutable pins | PM + AI Engineer | User decisions recorded; gated access verified without exposing the token; model revision/files/license and exact candidate dependency sources approved. |
| S3-02 isolated service environment and bootstrap | DevOps + Developer | Dedicated project-local environment/cache/temp/wheel/build layout; platform-specific dependency manifests; gated atomic snapshot acquisition and offline verification. |
| S3-03 segmentation request/result contracts | BA + Developer | Strict image/query/candidate/mask/provenance schemas with bounded sizes, stable IDs, canonical coordinates and no model-owned paths or permissions. |
| S3-04 Transformers SAM adapter | AI Engineer + Developer | Real `Sam3Model`/`Sam3Processor` loading, dtype/device handling, text/box/combined prompts, inference mode, official postprocessing and explicit failures. |
| S3-05 geometry, instance selection and edit support | Developer + BA | Normalized-to-pixel conversion, original-canvas masks, one/all ambiguity handling, host intersection, placement/global support and protected-region conflict gates. |
| S3-06 managed/external service boundary | Developer + DevOps | Versioned local worker lifecycle and HTTPS remote client using the same protocol without shared-path assumptions or public fallback. |
| S3-07 feature reuse and scheduling | AI Engineer + Developer | Job-scoped `Sam3VisionEncoderOutput` reuse, deterministic cache keys/invalidation, concurrent admission, compatible dynamic micro-batching and one/multi-GPU worker dispatch. |
| S3-08 CPU contract/adversarial QA | QA | Network/model-free tests for contracts, geometry, masks, ambiguity, cache, policy, malformed results, timeouts, cancellation and cleanup on Windows/Linux. |
| S3-09 bounded RTX 5070 live evaluation | AI Engineer + QA | If approved: real text/box/combined/no-detection/multi-instance runs, cached parity, RAM/VRAM/timing evidence and verified teardown. |
| S3-10 documentation, review and Git delivery | PM + QA | Updated notes/config/setup/test evidence/snapshot, independent review, secret/artifact staging audit, normal push and observed dual-platform CI. |

### Planned modules and interfaces

- Extend `model_artifacts.py` or add a SAM-specific manifest adapter for exact gated Hugging Face snapshots. Bootstrap may load the project token through `SecretLoader` only when access requires it; ordinary service startup is offline-only.
- Add `sam3_contracts.py` for bounded service requests/results, query types, candidate IDs and backend provenance. Reject arbitrary file paths, URLs, dtypes, devices and output destinations from callers/model output.
- Add `geometry.py` and/or `masking.py` for canonical source-normalized XYXY to half-open pixel XYXY conversion, binary-mask validation, intersections/unions/halos and protected-region conflicts.
- Add `sam3_adapter.py` for the installed Transformers boundary. Move tensors without converting integer token/label tensors to floating point; validate structured vision features and postprocessor results explicitly.
- Add `sam3_service.py` for concurrent admission, bounded backpressure, compatible dynamic micro-batching, job-scoped features and request-scoped deadlines. The lightweight parent uses a transient process-backed compute adapter: start one child for an eligible batch/generation, use the shared model once for siblings, then stop, kill if necessary and reap it immediately after the batch/drain. A single 8 GB GPU batches compatible work rather than serially processing calls; configured multi-GPU supervisors execute independent batches in parallel. No warm idle model pool is enabled.
- Add a versioned bounded internal worker protocol and cross-platform supervisor. The parent launches the exact project `.venv` interpreter with project-local cache/temp/JIT paths and offline model settings. Windows requires an owned kill-on-close Job Object; Linux requires a parent-death/process-group guard. OOM, corrupt IPC, timeout and crash invalidate the worker generation. Preserve the owned handle until exit/reaping is proven.
- Add `sam3_client.py` for external HTTPS deployment using binary image upload plus versioned JSON metadata and bounded lossless mask payloads, zero unsafe retry and no public/provider fallback.
- Add `sam3_smoke.py` and CLI commands such as `sam3-bootstrap` and `sam3-live-smoke`; names remain provisional until implementation inspection confirms the cleanest integration.
- Extend validated configs with deployment mode, artifact revision/path, endpoint/credential path, device/GPU IDs, dtype, attention backend, resolution, thresholds, query/batch budgets, deadlines, cache policy and output root.

### Request-to-mask control flow

1. Accept only a validated source image identity/hash/size plus trusted AuditPlan region/query IDs and policy.
2. Resolve an exact offline snapshot and compatible service environment; otherwise return setup-required without starting a worker.
3. Start/load one owned SAM worker on the configured device and verify actual model/processor/runtime identity.
4. Admit concurrent calls into a bounded queue, reject overload clearly and form only compatible micro-batches by device/model/dtype/resolution/deadline without waiting past the configured batching window.
5. Convert canonical normalized boxes once into source-pixel XYXY and build processor inputs for text, boxes or their documented combination.
6. Preprocess each unchanged image once and compute structured vision features once when multiple queries can reuse them.
7. Run bounded batched inference under `torch.inference_mode()` and the configured precision/attention implementation; multi-GPU workers consume independent batches dynamically.
8. Use `post_process_instance_segmentation` with processor-derived original `(height, width)` sizes; validate masks, boxes, scores and finite bounds.
9. Return all bounded candidates. Apply trusted selection evidence for `one`, union the intended target set for `all`, or return review when identity remains ambiguous.
10. Build edit support separately: existing visible mask, host-subregion intersection, validated placement footprint or explicitly approved global support. Detect protected conflicts rather than expanding permissions.
11. Persist lossless uint8 mask/provenance artifacts under the owning run, ask the transient compute child to stop, escalate terminate/kill within a finite deadline, and retain/reap the owned process handle. A lifecycle pass requires child exit evidence and scheduler drain; `gc.collect()`, `empty_cache()` or `worker_count == 0` alone is insufficient.

### CPU/static test matrix

- Contracts: unknown fields, duplicate IDs, query/image mismatch, invalid hashes, budgets, unsupported prompt types, non-finite scores and untrusted backend metadata.
- Geometry: non-square sources, edge coordinates at 0/1, floor-left/top and ceil-right/bottom, clamp/reject behavior, empty boxes and crop mappings.
- Masks: binary values, original dimensions, box/mask agreement diagnostics, stable candidate order, empty/multiple candidates and lossless serialization.
- Selection/support: `one` ambiguity, `all` exclusions, host intersection, missing-object placement distinction, global permission, halo provenance and protected conflicts.
- Adapter: exact API arguments/return structures through test doubles, integer dtype preservation, processor original sizes, official postprocessor use and cached/uncached equivalence at the contract level.
- Lifecycle: setup failure, OOM-shaped error, timeout, cancellation, malformed output, cleanup failure/retry, job-scoped feature invalidation and zero warm residency. Lightweight real-child tests must prove graceful exit/reaping, forced termination for a hung child, clean recovery in a new generation, project-local child environment and no handle loss on cleanup failure.
- Concurrency: simultaneous submissions, bounded backpressure, compatible coalescing, incompatible-batch separation, deadline fairness, one-GPU micro-batches and simulated multi-GPU parallel workers. A test must fail if the scheduler processes an eligible concurrent workload strictly one-by-one.
- Qwen regression: two simultaneous audits retain the same service until both complete, execute through distinct llama.cpp parallel slots or measured overlap, keep raw artifacts isolated and stop exactly once after the last lease. Failure/timeout/cancellation of one request must not kill another in-flight request.
- Platform/security: Windows/Linux path/process adapters, external HTTPS validation, no remote image URL, project-root containment, redaction and no secret/model/network access in default tests.

### Live and quality gates, if authorized

- Download the gated snapshot exactly once through project Python, verify the immutable manifest and prove normal inference is offline.
- Detect/segment at least one concept with text, one positive-box target and one text-plus-negative-box case.
- Cover no detection and multiple instances; verify original-canvas shape, binary mask, finite pixel boxes, stable IDs and selection/review behavior.
- Compare uncached and reused-vision-feature results within a documented exact/tolerance policy and measure the speed/memory difference.
- Submit concurrent live calls and record overlap/batch evidence. Sequential completion without batching/overlap is not accepted as multi-concurrency support.
- Evaluate BF16 first, then FP16 only if required; never hide OOM or unsupported operators with silent CPU fallback or lower resolution.
- Record startup, preprocessing, feature, per-query and teardown timings; peak process RAM and board VRAM; Torch/CUDA/driver/GPU/model/processor identities; and service cleanup.
- Run one worker on the 8 GB RTX 5070. Multi-GPU live remains `not_run` on this machine; one H200 validation remains a later target-host gate.

### Acceptance criteria

- The exact gated artifact set, dependency versions/indexes and platform identities are recorded and reproducibly verified under the project root.
- `Sam3Model` and `Sam3Processor` are the actual backend. No native repository, SAM 2, tracker or generic-pipeline substitution is hidden behind the adapter.
- Text/box/combined inputs follow the installed processor signature. Source boxes are converted once; output masks and boxes match the original canonical canvas.
- The application receives bounded candidate instances and preserves ambiguity. No highest-score-only identity selection and no claim that empty SAM output proves absence.
- Existing, host-subregion, placement and global support remain distinct, policy-bound and provenance-rich; protected conflicts fail/review explicitly.
- Multiple concepts on an unchanged image reuse documented vision features when parity passes; caches cannot cross incompatible image/model/processor/resolution/dtype settings and cannot survive idle teardown.
- Managed and approved external deployments use the same validated protocol without shared paths, redirects, arbitrary URLs, cloud fallback or leaked credentials.
- Success and every failure path stop and reap the owned compute process and release model/features/tensors. The parent remains lightweight. Default tests may start only bounded synthetic child fixtures; they start no model, network or GPU.
- CPU/static gates pass on Windows and Ubuntu. Live RTX 5070 evidence is truthful; Linux/H200 live remains separate until actually run.
- Documentation, research/status/snapshot, dependency manifests, setup instructions, test report, release manifest and Git delivery evidence are current.

### Explicitly out of Sprint 3

- Generative editor calls, reference-conditioned diffusion, Gemini and edited-candidate verification.
- Embedding model/index selection or reference-corpus implementation.
- Fixing the Sprint 2 requirement-planner quality problem.
- SAM 3 video tracking, native predictor APIs, point prompts, fine-tuning/training or custom CUDA extensions.
- Default `torch.compile`, FlashAttention, custom model resolution or multi-GPU model sharding without separate measured approval.
- Automatic placement generation for absent objects; Sprint 3 validates/rasterizes trusted placement support but SAM cannot observe future content.

### Closed decisions and implementation gates

1. Confirmed: the user accepted the `facebook/sam3` gated terms and can download the model with the Hugging Face account associated with the project token.
2. Confirmed: reuse the root `.venv` unless exact resolution/ABI evidence demonstrates a conflict; retain a separate SAM dependency profile without duplicating the environment.
3. Authorized: controlled project-local safetensors/wheel download and bounded RTX 5070 live testing, with immediate teardown afterward.
4. Confirmed: Sprint 3 includes external service support and multiple concurrent calls. Use bounded binary image transfer plus versioned metadata/lossless masks; do not rely on shared paths.
5. Confirmed: return all bounded candidates and select using trusted ROI/identity evidence or review, never highest score alone.
6. Confirmed: generate a project-local ignored fixture matrix with the built-in image-generation tool and cover ordinary plus edge cases before service acceptance.
7. Added delivery requirement: replace the Node 20 checkout/setup-python actions with verified Node 24 releases pinned by full commit SHA and observe clean Windows/Ubuntu CI.

### Sprint 3 handoff contract

- **Current status:** `DONE`; the approved Sprint 3 scope is implemented, reviewed, delivered and green in Windows/Ubuntu CPU CI.
- **What was already done:** Sprint 1/2 and Sprint 3 are delivered. N007 records the SAM 3 evidence; shared-environment, concurrency, external-service, selection, fixture, ingress, response-budget and teardown requirements are implemented and verified.
- **What the next agent must do:** Await an explicit user command and plan the next sprint from the current project snapshot without repeating Sprint 3.
- **What must not be repeated:** Do not redesign Sprint 1/2, use native SAM APIs, install globally, download before approval, inspect credential contents, assume 8 GB fit, select ambiguous instances by score alone or claim Linux/H200 live evidence.

## Proposed Sprint 4: Dual Editors, Verification and Executable Correction Slice

Status: `DONE`; approved and delivered on 2026-09-12. Implementation, authorized live checks, local acceptance, independent review, normal Git delivery and explicitly enforced Windows/Ubuntu CI are complete. Release commit `afce027740763d68d9672816480311abcde92fbd` passed Actions run `34706328867`. SDXL service/acquisition, the Luna-assisted C01-C14 evaluation, `gemini-3.1-flash-lite-image` as the default and a hard six-call Gemini ceiling are confirmed. Flash Image requires separate permission. No automatic Gemini edit retry is allowed.

### Sprint objective

Deliver the first executable correction slice rather than another isolated model adapter. Starting from the mandatory prompt/image request and a validated, explicitly reviewed/frozen `AuditPlan`, the system must resolve edit support, compile one deterministic editor instruction, execute either Gemini or one real local native-mask editor, retain the raw candidate, run deterministic and visual verification, apply an application-owned result gate and expose the flow through library, CLI and ASGI entrypoints.

Sprint 4 intentionally combines M4 with a substantial vertical slice of M5. It supports one edit round, no-op, review, unsupported and failure outcomes; explicit user-provided reference bindings; provider-neutral managed/external services; concurrent requests; resume-safe artifacts; immediate resource teardown; and detailed C01-C14 full-flow evaluation. Delivered Qwen remains the deployable local baseline, while one GPT-5.6 Luna Codex subagent may provide labeled evaluation-time VLM artifacts when Qwen is ineffective. A Luna-assisted result is not production-autonomous evidence.

### Proposed technical baseline

- Gemini: configurable `gemini-3.1-flash-lite-image` and `gemini-3.1-flash-image` through the current official Google GenAI Interactions API, subject to installed-SDK verification. Flash Lite is the provisional cost-oriented default, supports editing but only 1K output, and requires the user's wording clarification. Source and references are labeled explicitly. A region guide is a soft hint only; no invented native-mask parameter is allowed.
- Local managed editor: user-approved `diffusers/stable-diffusion-xl-1.0-inpainting-0.1` through the exact verified Diffusers inpainting pipeline inside a transient service process. Native-mask polarity, geometry, leakage and actual 8 GB resource behavior must be live-tested before the capability is marked available.
- Local external editor: any explicit compatible HTTPS endpoint implementing the same versioned binary-image/editor metadata contract. A future Qwen Image Edit, FLUX or stable-diffusion.cpp deployment can be configured only after its exact protocol and capabilities are verified; there is no provider fallback.
- Backend extensibility: orchestration targets a common editor request/result/capability contract. SDXL, future Qwen Image Edit and FLUX.2 implementations own separate adapters, compatibility keys and lifecycle profiles; backend-specific parameters never leak into application plans.
- Multi-GPU local execution: discover or accept explicit GPU IDs, create dynamically scheduled per-device workers and form compatible micro-batches on each GPU. Independent jobs use every eligible configured GPU without static request slicing. A coupled scene remains one logical job, and an oversized single model uses only a backend-supported sharding/offload strategy or returns a capability limit. Queue drain stops and reaps workers on every device.
- Plan authority: Qwen remains first choice for every live audit/verification case. Evaluation permits the initial Qwen call plus at most one bounded schema-repair/re-evaluation call; it never loops until a convenient answer appears. Only after Qwen still fails to respond, validate or cover the fixture's mandatory expectation ledger may a Luna-produced plan drive a development full-flow replay. Editing requires a frozen plan marked with its evidence source and explicit review, and the application must not advertise an unavailable Luna runtime service.
- Verification: deterministic image/policy/preservation checks plus one bounded V06 visual verification. The same Qwen instance may provide advisory visual evidence but is not treated as an independent judge.
- Preservation: `pixel_exact` is rejected as unsupported for both proposed generative paths unless exact runtime evidence proves it without post-hoc source-pixel reinsertion. Native mask transport alone is insufficient.
- Environment: reuse the shared root `.venv` if exact dependency/ABI resolution succeeds. All dependency caches, model files, transient artifacts and outputs remain under the project root. Split only on demonstrated incompatibility.

See [N008](../docs/note/N008-sprint4-editor-and-correction-planning.md) for current official-documentation evidence and unresolved choices.

### Work packages and usage-aware ownership

Role labels identify required expertise, not an instruction to spawn one agent per row. The PM handles short low-risk documentation, configuration glue and obvious fixes directly. Specialist delegation is reserved for independent hard implementation/review work whose benefit exceeds handoff cost.

| Work package | Primary role | Required result |
|---|---|---|
| S4-00 decisions and exact API/artifact pins | PM + AI Engineer | User gates recorded; exact SDK/runtime/model revisions, licenses, artifact sizes and shared-environment compatibility verified without reading secret contents. |
| S4-00B planner comparison and Luna simulation boundary | PM + AI Engineer + QA | Qwen and one context-preserving Luna subagent inspect the same fixtures; outputs use identical V06 contracts, are provenance-labeled and feed only the reviewed/replay boundary. |
| S4-01 editor/verification contracts | Developer + BA | Strict internal `EditRequest`, `EditorCapabilities`, `EditorResult`, verification report and final result models with bounded bytes, stable IDs, hashes, image roles and truthful unsupported states. |
| S4-02 deterministic edit compiler and reference binding | PM + Developer | Render V06 from validated edits only; preserve per-requirement/reference/region assignments, forbidden transfer fields and capability-specific appendices without a second planning call. |
| S4-03 Gemini adapter | AI Engineer + Developer | Real Google GenAI request/response path, source/reference/soft-guide ordering, bounded outputs, provider-block handling, no blind retry, opaque credential loading and explicit free-tier limits. |
| S4-04 managed/external local editor | AI Engineer + Developer | Real native-mask local adapter/service, exact artifact/runtime identity, managed transient worker and compatible external HTTPS client with no shared paths or hidden fallback. |
| S4-05 concurrent scheduling and lifecycle | Developer + DevOps | Bounded concurrent admission, compatible local micro-batching or parallel device workers, cloud concurrency/rate-limit handling, cancellation isolation and zero idle owned workers/RAM/VRAM. |
| S4-06 deterministic technical verifier | Developer + QA | Decode/geometry/hash/source-reuse/reference-transmission checks, mask/support leakage metrics, policy/provenance validation and explicit not-applicable handling for global edits. |
| S4-07 visual verifier and result gate | AI Engineer + QA | Complete unique frozen-requirement and preservation checks, advisory VLM evidence, mandatory-failure dominance and truthful accept/review/reject mapping. |
| S4-08 correction orchestrator, replay, API and CLI | Developer | One-round no-op/edit/verify state machine, artifact manifests, hash-based resume invalidation, cancellation/deadline propagation, service API and bounded smoke commands. |
| S4-09 multi-domain/live QA | QA + AI Engineer | CPU adversarial suite plus approved synthetic Windows/RTX and Gemini gates; naturalness, preservation and concurrent overlap reviewed separately per backend. |
| S4-10 release review and delivery | PM + QA | Documentation/status/test report/manifest reconciliation, focused independent review only where risk warrants it, clean Git audit, normal push and observed Windows/Ubuntu CI. |

### Planned modules and interfaces

- Add `editor_contracts.py` with versioned binary-image request/result and capability records. Callers cannot supply paths, credentials, devices, model aliases, retry policy or permission escalations through model-controlled data.
- Add an `EditorBackend` protocol/registry inside the editor service. Common scheduling and transport use capability and compatibility records; separate SDXL and future Qwen/FLUX adapters own their native calls. Unknown backends or capability combinations fail closed.
- Add `edit_compiler.py` to convert the frozen plan, grounded supports, preservation goals and reference bindings into `EDIT_INSTRUCTION_V06` plus exactly one verified provider appendix.
- Add `gemini_editor.py` and an optional ASGI-facing client wrapper. Load `.secrets/gemini.api-key` only inside the Python call boundary; never export or log it. Accept no automatic retry for an ambiguous edit request.
- Add `local_editor.py`, `editor_process.py` and a bounded worker protocol for project-managed inference. The child owns the diffusion runtime and exits after compatible queue drain; Windows Job Object and Linux parent-death/process-group semantics reuse the proven SAM ownership design where applicable.
- Add `editor_client.py` and `editor_service.py` so managed and external deployments share one contract. External mode uses HTTPS, an opaque service credential, bounded multipart source/reference/mask bytes and no remote URL or filesystem path.
- Add `verification_contracts.py`, `technical_verifier.py`, `visual_verifier.py` and `result_gate.py`. Preserve raw candidate bytes before diagnostics; do not resize, align, recolor, paste references or copy source pixels into the candidate.
- Extend `orchestration.py` or add `correction_pipeline.py` for one-round execution from a reviewed frozen plan, including no-op without editor cost, plan/mask review boundaries, provider capability rejection, candidate verification and replay invalidation.
- Add an evaluation-only reviewed-plan importer/provenance model for Luna subagent artifacts. It validates exact V06 schema, prompt/image hashes and assigned reviewer state; it is not an HTTP Luna client or a production fallback.
- Extend CLI/ASGI with bounded `correct`, `editor-capabilities`, `editor-live-smoke` and `verify-replay` operations. Exact command names remain provisional until implementation inspection confirms a consistent interface.
- Extend validated configuration with editor deployment mode/endpoint/credential, exact provider/model/runtime identity, mask mode/polarity, image/reference/output budgets, deadline/concurrency/batch settings, free-tier call ceiling, artifact paths, device/GPU workers and teardown bounds.

### Correction control flow

1. Validate the existing `CorrectionRequest`, canonical image identity, policy, explicit references and a full `AuditPlan` against prompt spans and registry IDs. Record whether the proposal came from live Qwen or a Luna-agent evaluation artifact.
2. Compare/approve plan coverage in the evaluation harness, then freeze requirement, preservation, operation and reference assignments. Stop at `needs_review` unless completeness is trusted/reviewed; never let the editor repair an incomplete plan by guessing.
3. Return `unchanged` immediately for a validated no-op without starting Qwen, SAM, local editor or Gemini.
4. Ground visible regions through delivered SAM behavior; rasterize only reviewed placement/global supports under existing policy. Reject ambiguity, missing support or protected conflicts.
5. Discover the selected editor's versioned capabilities. Reject unsupported mask, reference, canvas, permission or preservation requirements before spending provider/GPU work.
6. Compile one deterministic edit instruction and transport only assigned source/reference/guide data within explicit byte/image budgets.
7. Admit independent requests concurrently. Form compatible local micro-batches or dispatch across configured device workers; let cloud calls overlap only within configured quota/rate limits. Do not hide a sequential backend behind concurrent HTTP acceptance.
8. Retain the raw candidate and response metadata under its owning run. An absent image, mismatched canvas, duplicate output or ambiguous timeout is a provider failure/review result, never source-image success.
9. Run deterministic checks first. If they do not block, run the bounded visual verifier against frozen requirements, SOURCE, CANDIDATE and assigned references.
10. Apply application-owned result gating: every mandatory requirement and preservation ID must be present exactly once, mandatory failures dominate, uncertainties remain review and no average can erase a blocker.
11. Persist the audit/mask/edit/verification/result manifests, invalidate replay on any relevant hash/revision/config change, and stop/reap every owned worker when runnable and in-flight work reaches zero.

### CPU/static and contract test matrix

- Contracts: unknown fields, duplicate IDs, invalid hashes/MIME/dimensions, path/URL injection, oversized multipart/base64, missing image blocks, capability lies and provider metadata spoofing.
- Compiler: exact operation/requirement/reference/region binding, mandatory evidence not dropped, soft versus native appendix selection, arbitrary prompt formats and prompt-injection-shaped image/reference text.
- Gemini: installed API arguments through strict doubles, image-block iteration, multiple/absent outputs, provider blocks, timeout ambiguity, no retry, quota/backpressure, concurrent overlap and credential redaction.
- Local editor: source/mask polarity, alpha/grayscale/full/empty/partial masks, image ordering, native field mapping, deterministic seed ownership, output parsing, geometry mismatch, crash/OOM/corrupt IPC and exact capability rejection.
- Verification: raw decodability, canonical geometry, unchanged-source detection, reference/guide transmission, outside-support change metrics, global-edit not-applicable rules, full unique requirement/preservation coverage and mandatory-failure dominance.
- Orchestration: no-op skips every heavy stage; reviewed-plan edit; plan/mask review; unsupported `pixel_exact`; provider failure; candidate rejection; cancellation/deadline propagation; artifact ownership; resume hit; hash/config/revision invalidation.
- VLM evaluation boundary: identical Qwen/Luna input manifest, exact prompt/image hashes, full V06 validation, planner provenance, rejection of stale or hand-edited replay, and no Luna service capability in production discovery.
- Concurrency: simultaneous endpoint uploads, bounded queue/backpressure, compatible local batch formation, simulated multi-GPU parallel dispatch, cloud overlap, failure isolation and a regression that fails if eligible work is always executed sequentially.
- Multi-GPU scaling: simulated 2- and 4-GPU dynamic assignment, uneven job durations, one device failure, no starvation, per-device compatibility, correct result ownership and full multi-device teardown. Current one-GPU live evidence cannot satisfy this gate for future hardware.
- Lifecycle/platform/security: Windows/Linux child ownership, graceful/forced reaping, zero idle workers, project-root containment, no global temp/cache, no secret/network/model access in default tests and clean recovery after failure.

### Proposed bounded live and quality gates

- Use only generated non-private fixtures for cloud tests unless the user explicitly supplies another image.
- Build a reusable ignored fixture/expectation matrix for all initial acceptance cases C01-C14. One image may cover multiple orthogonal cases only when each expected requirement, stop path and editor assignment remains independently scored.
- No-op: a valid source reaches `unchanged` with zero editor calls.
- Local attribute edit: native partial mask changes one visible attribute while measuring leakage, canvas integrity, naturalness, RAM/VRAM and teardown.
- Local absent-detail edit: host-subregion support adds a bounded detail; full/empty-mask controls establish mask execution and polarity.
- Gemini semantic edit: one relation/event or coherent scene change that is unsuitable for the local baseline; compare instruction-only and soft-guide behavior within the approved call budget.
- Protected/strict path: a protected conflict and `pixel_exact` request return review/unsupported without an editor call.
- Concurrent pair: two compatible local requests show a real batch/overlap, and two approved cloud calls overlap or return a truthful provider-capacity result rather than internal serialization.
- Verification: every edited case retains the raw candidate, complete check IDs and human-reviewed naturalness/preservation notes. Provider results are reported separately; Gemini success does not certify the local editor.
- Cleanup: every owned process exits/reaps and project board VRAM returns to the observed baseline. Later Linux/H200 live behavior remains `not_run` until executed there.

#### C01-C14 full-flow allocation

| Cases | Expected path | Planned live/editor evidence |
|---|---|---|
| C01 cap detail, C02 balcony | Edit from visible host/placement support | Local SDXL native-mask service; reference binding and leakage review. |
| C03 reflection, C04 children playing, C05 three missing children, C06 twilight, C07 umbrella contact | Coupled relation/event/count/global edits | Gemini candidate path, provisionally Flash Lite, within the fixed call cap. |
| C08 illustrative mismatch | Valid no-op | No editor or cloud call. |
| C09 negation/version ambiguity, C11 target ambiguity, C13 wrong reference version, C14 tiny symbol | Review/reject before unsafe work | No editor call; exact reason and frozen unresolved requirement required. |
| C10 many people/references/masks | Budget, assignment and concurrency stress | Local compatible batch when supported; otherwise truthful capacity result, never internal sequential disguise. |
| C12 EXIF/crop/canonical geometry | Geometry-preserving edit/replay | Local service plus technical verifier; exact source-canvas mapping evidence. |

Qwen receives every C01-C14 request first. Only cases still invalid, unanswered or semantically incomplete after the initial call plus one bounded repair/re-evaluation are sent to the single context-preserving Luna subagent with the same request manifest. The report preserves every failed Qwen attempt and separates schema validity, mandatory-requirement coverage, edit safety and final full-flow outcome. Luna may be followed up for candidate verification to preserve context, but using one model for both planning and verification is not independent judgment.

### Acceptance criteria

- Both production adapters perform real request/response work. Neither is a stub or a fallback for the other, and unavailable credentials/checkpoints block only their own live path.
- The editor service accepts the approved SDXL backend through a generic registry/capability boundary. A test-only second backend proves that adding Qwen Image Edit or FLUX.2 does not require changes to the orchestrator or common wire schema; this test double is not a claim that those models ran.
- A reviewed plan can run through support, editor, raw-candidate retention, deterministic verification, visual verification and final result gating through library and service entrypoints.
- No-op, review, unsupported, failed, not-completed and passed-automated-check paths are distinguishable with owned artifacts and reason codes.
- Source/reference/guide roles, order, transfer restrictions and requirement bindings survive compilation and transport. No reference paste or hidden source-pixel reinsertion occurs.
- Capability discovery prevents unsupported strict/mask/reference/canvas operations before inference. `pixel_exact` is not claimed from a native mask.
- All services accept concurrent calls with measured compatible batch/overlap or truthful capacity rejection. Queue acceptance alone is not evidence.
- Managed local compute unloads and reaps after queue drain on every success/failure/timeout/cancellation path; external resources are not claimed as project-owned.
- CPU/static gates pass on Windows and Ubuntu. Approved Windows/Gemini live results remain clearly separate from Linux/H200 and production SLA evidence.
- Documentation, note index, implementation notes, project snapshot, status, test report, dependency/artifact manifests and Git delivery evidence are reconciled.

### Explicitly out of Sprint 4

- A production semantic embedding model, populated reference corpus, curator UI, rights workflow or full automatic reference retrieval.
- Shipping the GPT-5.6 Luna Codex subagent as a deployable VLM service or claiming Luna-assisted full-flow evidence as production autonomy.
- Integrating/downloading Qwen Image Edit or FLUX.2 in this sprint. Their future adapters are enabled structurally, not implemented or live-certified.
- Full autonomous acceptance across all fourteen multi-domain cases, multiple edit rounds, automatic prompt rewriting, training/fine-tuning or editor ensembles.
- Claiming `pixel_exact` success, independent visual judgment, production throughput/SLA or Linux/H200 live evidence without the corresponding test.
- Downloading the roughly 57.7 GB Qwen Image Edit source snapshot as the default 8 GB development baseline.

### User decisions and remaining clarification

1. Confirmed: SDXL Inpainting 0.1 is the initial concurrent local editor service, with a backend-neutral contract that can add Qwen Image Edit or FLUX.2 later.
2. Confirmed: controlled project-local model/dependency acquisition and bounded RTX 5070 testing are authorized after exact version/license/size verification and with immediate teardown.
3. Confirmed: the user will provide a paid Gemini key; calls must remain deliberately limited and never retry automatically.
4. Confirmed: Sprint 4 includes full C01-C14 flow evaluation. One GPT-5.6 Luna Codex subagent may simulate the VLM when Qwen is ineffective, while remaining labeled non-production replay evidence.
5. Confirmed: `gemini-3.1-flash-lite-image` is the default because it is cheaper than Flash Image. Flash Image is disabled unless the user authorizes it separately.
6. Confirmed: Sprint 4 has a hard ceiling of six Gemini image-edit calls, including the instruction-only/soft-guide A/B pair, with zero automatic retries.

### Sprint 4 handoff contract

- **Current status:** `DONE`; approved implementation, bounded live checks, CPU coverage, independent review, Git delivery and enforced Windows/Ubuntu CI are complete.
- **What was already done:** The dual-editor contract/adapters, managed/external service, support/compiler, correction composition/API, technical/visual verification, replay/evaluation, concurrency and transient lifecycle are implemented. SDXL live and C01-C14 Qwen/Luna/Gemini evidence are recorded conservatively.
- **What the next agent must do:** Await an explicit user command and plan the next milestone from the authoritative project snapshot.
- **What must not be repeated:** Do not rebuild Qwen/SAM, reacquire models, inspect secrets, repeat the failed Gemini calls, tune Luna to hidden answers, infer `pixel_exact`, expose Luna simulation as a runtime service or hide sequential/local capability limits.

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
