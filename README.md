# Generative Image Correction: Agent Handoff Repository

Documentation release **0.11 (English)**. Foundation package **0.1.0**. Application wire schema **0.5**. Runtime prompt revision **V06**. Updated **2026-09-13**.

This repository contains the task specification, system design, runtime prompts, the delivered Sprint 1 foundation, Sprint 2 Qwen vision audit, Sprint 3 SAM 3 segmentation service and Sprint 4 editor/verification/correction slice. Sprint 4 adds one provider-neutral editor contract, real Gemini Flash Lite and SDXL Inpainting adapters, managed/external editor transport, reviewed-plan support assembly, technical and visual verification, result gating, a concurrent correction API, and bounded C01-C14 evaluation. Sprint 5 is planning-only: it targets Qwen-first trusted requirements, sparse Gemini planner fallback, editor-quality recovery, a GGUF WeeLLM/FLUX.2 native-mask primary backend and optional configured SDXL. Ignored model/runtime/run files may be created locally; credentials and private evidence are never committed. Semantic embedding/retrieval remains a later milestone.

## Start here

Read [AGENTS.md](AGENTS.md) or [CLAUDE.md](CLAUDE.md) first; both contain the same complete working rules. Then inspect the actual target codebase, read the [design index](docs/README.md), [contracts](contracts/README.md), and [prompt registry](prompts/README.md), and prepare the detailed [implementation plan](tasks/IMPLEMENTATION_PLAN.md).

All repository-authored content is English. The agent's conversational replies follow the user's current chat language, as specified in AGENTS.md and CLAUDE.md. Original multilingual inputs remain valid application data.

## Project goal

Add a correction phase after an existing prompt-enhancement and diffusion-generation service. Given the mandatory original prompt and generated image, plus an optional non-authoritative enhanced prompt, applicable references and user policy, detect unmet visual requirements, plan only the necessary changes, perform generative editing, and verify both requirement completion and preservation. Prompt content may arrive as natural language, tags, JSON, XML or another caption representation and must retain its raw evidence.

Required components:

- Qwen3.5-2B GGUF with its multimodal projector, accessed through the OpenAI Python client and a configured managed or compatible external endpoint.
- SAM 3 image concept segmentation through Hugging Face Transformers, using Sam3Model and Sam3Processor.
- Gemini editing through the Google GenAI SDK and a separate real local editor backend.
- Semantic retrieval when useful. Wire schema 0.5 retains its public fields; release 0.8 implements internal binding, identity, component, context-only, illustration, negative, verification-only and placement-guide roles without silently changing that wire schema.

The scope includes clothing details, general objects, buildings, landscapes, actions, interactions, missing objects, and whole-scene conditions. It is not a clothing-slot engine, an exact-keyword database lookup, or an asset-pasting tool.

Windows and Linux are both required project platforms. Shared contracts and service APIs remain OS-neutral; native model-service artifacts, accelerator builds and live evidence are selected and reported per platform.

## Repository map

```text
image-correction-agent-repo/
  README.md
  AGENTS.md
  CLAUDE.md
  implementation-notes.md
  pyproject.toml
  requirements.txt
  requirements-dev.txt
  requirements-sam3-cpu-ci.txt
  requirements.lock
  src/image_correction/
    audit_plan.py
    audit_service.py
    llama_build.py
    model_artifacts.py
    qwen_client.py
    qwen_service.py
    qwen_smoke.py
    concurrency.py
    masking.py
    sam3_adapter.py
    sam3_client.py
    sam3_contracts.py
    sam3_parity.py
    sam3_process.py
    sam3_process_ownership.py
    sam3_service.py
    sam3_smoke.py
    sam3_worker.py
    sam3_worker_protocol.py
    editor_contracts.py
    edit_compiler.py
    gemini_editor.py
    local_editor.py
    editor_service.py
    editor_client.py
    editor_process.py
    editor_worker.py
    editor_smoke.py
    correction_pipeline.py
    correction_api.py
    correction_composition.py
    support_assembly.py
    technical_verifier.py
    visual_verifier.py
    visual_composition.py
    result_gate.py
    evaluation_cases.py
    sprint4_evaluation.py
  .secrets/README.md
  docs/
    README.md
    architecture.md
    sam3-transformers.md
    masking.md
    qwen-vlm.md
    editors.md
    model-storage.md
    dependencies-and-environments.md
    gpu-execution.md
    dev-8gb.md
    note/
      README.md
      NOTE_TEMPLATE.md
      N001-baseline-source-register.md
      N002-v06-working-decisions.md
      N003-reference-knowledge-architecture.md
      N004-service-runtime-and-quality-gates.md
      N005-sprint1-dependency-verification.md
      N006-qwen35-2b-gguf-service-planning.md
      N007-sprint3-sam3-transformers-planning.md
      N008-sprint4-editor-and-correction-planning.md
  contracts/
  prompts/
    vlm/
    sam3/
    editor/
  configs/
    dev.yaml
    linux-h200.yaml
    external-qwen.example.yaml
    external-sam3.example.yaml
    external-editor.example.yaml
    artifacts/
  examples/
  tasks/
  tests/
  scripts/README.md
  models/README.md
  CHANGELOG.md
  HANDOFF_STATUS.md
  SOURCE_MAP.json
  MANIFEST.json
  .gitignore
  .github/workflows/cpu-ci.yml
```

## Handoff message for the coding agent

> Read README.md, AGENTS.md, and CLAUDE.md. Inspect the actual codebase, clarify ambiguous requirements before dependent work, verify library APIs, and record relevant research under docs/note/ with its index updated. Prepare the detailed implementation plan before coding. Implement the correction specification using local Qwen3.5-2B GGUF, SAM 3 through Transformers, and both Gemini/local editor backends. Use a virtual environment exclusively. Run bounded CPU tests in the agent environment and provide configurable Single-GPU/Multi-GPU smoke scripts. Keep implementation-notes.md and documentation current. Report real test evidence and push completed work only to the confirmed, authorized GitHub destination. Do not substitute mocks for live inference or silently change capability requirements.

## Three different execution environments

| Environment | Purpose | Default approach |
|---|---|---|
| Coding-agent environment | Implementation and lightweight tests | CPU-only, isolated virtual environment, small fixtures, no automatic paid calls or large downloads. |
| User's development machine | Real integration and quality checks | RTX 5070 with an 8GB VRAM limit; incompatible heavy stages do not coexist, while each active service supports bounded concurrent work. |
| Later server | Deployment validation and performance | One H200 is the current target; future multi-GPU deployments select all service GPUs through configuration and dynamically dispatch independent batches across them. |

The supported operating-system matrix is Windows and Linux. CPU CI covers both; the current dev-GPU live target is Windows and the H200 deployment validation target is Linux unless later deployment details say otherwise.

Do not treat these as interchangeable. A CPU mock is not a SAM inference test; Gemini success does not validate the local editor; an H200 does not repair an unsupported mask interface.

## Read by task

| Task | Start with |
|---|---|
| Architecture and invariants | [Architecture](docs/architecture.md) |
| Application schemas | [Data model](contracts/DATA_MODEL.md), [AuditPlan](contracts/AUDIT_PLAN.md) |
| Mask generation and composition | [SAM 3](docs/sam3-transformers.md), [masking](docs/masking.md) |
| VLM and editor adapters | [Qwen](docs/qwen-vlm.md), [editors](docs/editors.md) |
| Configuration and model setup | [Configuration](configs/README.md), [model storage](docs/model-storage.md) |
| Isolated dependencies | [Environment policy](docs/dependencies-and-environments.md) |
| CPU/GPU execution | [Development resources](docs/dev-8gb.md), [GPU execution](docs/gpu-execution.md) |
| Research and decisions | [Note index](docs/note/README.md), [implementation notes](implementation-notes.md) |
| Acceptance and reporting | [Acceptance](tests/ACCEPTANCE.md), [CPU/GPU tests](tests/CPU_GPU_TEST_PLAN.md) |
| Progress and delivery | [Project context](tasks/PROJECT_CONTEXT.md), [plan](tasks/IMPLEMENTATION_PLAN.md), [status](tasks/STATUS.md), [Git delivery](tasks/DELIVERY_CHECKLIST.md) |

## What changed in release 0.11

Sprint 4 implements a shared editor gateway whose orchestration contract does not depend on SDXL, Gemini, or future Qwen Image Edit/FLUX.2-specific arguments. Gemini uses the exact `gemini-3.1-flash-lite-image` hosted model with a project-owned paid-call budget, an application no-resubmission policy and separate instruction-only versus soft-guide capabilities. N009 records that the pinned SDK's internal retry translation was not observed correctly and must be repaired before another live call. The local path uses the exact SDXL Inpainting 0.1 Diffusers snapshot, native white-means-edit masks, transient process ownership, compatible micro-batching and provider-neutral HTTPS transport for externally deployed services.

The correction slice now imports only context-validated, explicitly reviewed and frozen plans; assembles existing/host/placement/global support; binds references and preservation permissions; runs at most one edit; retains the raw candidate; performs deterministic technical checks and bounded Qwen/replay visual verification; and returns application-owned no-op, review, unsupported, failed, not-completed or passed-automated-check statuses. A pre-registered correction API accepts concurrent multipart requests without reconstructing trusted `SkipValidation` objects from untrusted JSON. Each execution ID is an atomic one-shot authorization: duplicate concurrent or later submissions are rejected, while distinct reviewed execution IDs may overlap.

Real Windows/RTX 5070 evidence qualifies the SDXL runtime and a two-request service micro-batch while proving transient child teardown. Qwen-first C01-C14 evaluation exposed the intended quality boundary: every case received a response, but no plan covered the full trusted semantic ledger. The Luna simulation produced valid V06 shapes, but no edit route passed the hidden semantic gate after one answer-key-blind self-review; simulation remains non-production replay evidence. A minimum two-call Gemini A/B run reached the provider concurrently but returned two generic failures without candidates. The application made no further logical calls; N009 records why the provider status and possible SDK-internal retries were not observed. Linux/H200 and physical multi-GPU evidence remain separate gates.

All offline/self-hosted GPU services must use every explicitly selected compatible GPU. Qwen supports replica-per-GPU throughput and validated llama.cpp sharding modes; SAM and SDXL dynamically dispatch across one worker per selected GPU and micro-batch within each worker. CPU tests simulate multi-device overlap, but do not certify physical multi-GPU inference.

Release commit `afce027740763d68d9672816480311abcde92fbd` passed the explicitly enforced 85% coverage gate in Actions run `34706328867`: Windows passed 1,022 tests with one platform skip at 85.08%, and Ubuntu passed 1,018 tests with five platform skips at 85.02%. Both jobs also passed install, Flake8, Ruff, strict mypy, compileall and synchronized-rule checks.

### Previous release 0.10

Sprint 3 implements SAM 3 image concept segmentation through the exact pinned `facebook/sam3` Transformers snapshot. It adds text, positive/negative box and combined prompts; original-canvas masks; conservative instance selection; host, placement, global and protected edit-support gates; shared/uncached feature parity; and a common bounded concurrency scheduler. Managed and arbitrary compatible external services use the same versioned multipart/JSON contract without shared filesystem paths or silent fallback.

Managed SAM inference now runs in transient compute children. The lightweight parent uses a Windows kill-on-close Job Object or Linux parent-death/process-group ownership, project-local offline cache/temp/JIT paths, bounded framed JSON IPC and finite terminate/kill/reap escalation. This prevents a persistent API process from retaining the roughly 3.8 GB native working set observed with logical in-process unload. Qwen was also retrofitted to two parallel llama.cpp slots and reference-counted service leases.

The final Windows/RTX 5070 SAM run passed text, positive box, text plus negative box, multi-instance, no-detection, occlusion and a compatible two-request batch. Continuous sampling observed a 3,768,426,496-byte peak child working set and 2,994 MiB peak board VRAM; all seven compute generations exited and were reaped, the parent returned to about 61 MB, and board use returned to the 0 MiB baseline. Cached/uncached masks reached minimum binary IoU 0.999703 with exact statuses, counts, boxes and BF16 scores. The Qwen concurrency gate observed 4.659 seconds of overlapping request time across two slots and stopped the server after the final lease.

### Previous release 0.9

Sprint 2 Qwen Vision Audit is implemented on top of the Sprint 1 foundation. It adds immutable Qwen/projector and official llama.cpp manifests, atomic project-local downloads, a Windows release-bundle path, a Linux source-build path, strict remote-service configuration, image-bearing OpenAI transport, full AuditPlan validation, bounded schema repair, private raw-response ownership and stop-on-idle service supervision.

The approved Windows profile uses the 25-layer full-GPU model path, GPU projector, 1,024 image tokens and server-level reasoning disabled. A real RTX 5070 image-dependence test distinguished a fox from a car, and a real minimal V06 audit returned a validated no-op. Both tests stopped the owned server and returned observed board VRAM to zero. Extended tests exposed omitted negation/missing-object obligations and repetition to truncation, so the 2-bit model is not accepted as the sole production requirement planner. The Hugging Face repository was public, so no token was read; Gemini was not called.

The public application wire schema remains 0.5 and runtime prompt IDs remain V06. Rich prompt/reference structures are internal foundation models rather than undocumented wire fields. See [CHANGELOG.md](CHANGELOG.md) and the [Sprint 1 test report](tests/SPRINT1_TEST_REPORT.md).

## Using this repository

Use Python 3.12 and the project `.venv`. Before creating/installing, set process `TEMP`, `TMP` and `PIP_CACHE_DIR` to `.tmp` and `.cache/pip` below the project root. Install `requirements-dev.txt`, then install the package with `.venv\Scripts\python.exe -m pip install --no-build-isolation -e .`; always invoke pip through the project interpreter. `requirements.lock` preserves the Sprint 2 foundation snapshot and intentionally does not absorb later CPU-CI-only pins such as NumPy. `requirements-sam3-windows-cu130.lock` records the tested extended Windows SAM runtime in the same compatible `.venv`. Ignored wheelhouses contain this machine's staged wheels and are not portable Linux evidence.

Run the read-only checks with `.venv\Scripts\python.exe -m image_correction doctor --project-root . --config configs/dev.yaml`, verify already-present artifacts with the `qwen-bootstrap`, `sam3-bootstrap` and `editor-bootstrap` commands, then run `.venv\Scripts\python.exe -m pytest`. `sam3-live-smoke`, `qwen-concurrency-smoke`, `editor-live-smoke` and `python -m image_correction.sam3_parity` are explicit live gates whose image/output paths must remain below `runs/`. Gemini qualification is an application-injected reviewed request set rather than a generic CLI that could spend calls accidentally. Add `--download` only for an explicitly permitted acquisition and `--use-hf-token` only when authentication is actually required. Linux uses `.venv/bin/python` with `configs/linux-h200.yaml`. See [scripts](scripts/README.md) and the [dependency policy](docs/dependencies-and-environments.md).

## Remaining decisions

Actual generator response details, embedding model, approved production reference data and rights, per-deployment edit permissions and production performance targets still need confirmation when they block a later operation. Linux/H200, successful hosted Gemini output and physical multi-GPU validation also remain outstanding. Do not ask again about Windows 11/32 GB/RTX 5070 8 GB development hardware, the single-H200 target, the selected Qwen/SAM/SDXL/Gemini directions, provider-neutral service contracts or the requirement for both editor backends.

## Evidence boundaries

Release 0.11 validates the CPU foundation, bounded Windows/RTX 5070 Qwen and SAM gates, the SDXL runtime/micro-batch/lifecycle gates, and the current correction-contract suite. It also preserves failed Gemini and planner-quality evidence. It does not validate complex-domain Qwen accuracy, Linux/H200 live behavior, embeddings, successful hosted Gemini output, physical multi-GPU execution, autonomous end-to-end correction quality or production throughput. See [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md), [N007](docs/note/N007-sprint3-sam3-transformers-planning.md), [N008](docs/note/N008-sprint4-editor-and-correction-planning.md) and [HANDOFF_STATUS.md](HANDOFF_STATUS.md).
