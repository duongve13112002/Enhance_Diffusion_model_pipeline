# Generative Image Correction: Agent Handoff Repository

Documentation release **0.8 (English)**. Foundation package **0.1.0**. Application wire schema **0.5**. Runtime prompt revision **V06**. Updated **2026-09-11**.

This repository contains the task specification, system design, runtime prompts and the delivered Sprint 1 Python foundation. The foundation covers validated contracts/configuration, safe prompt parsing, reference applicability/rights, evidence-based capability gating, artifact ownership, job state, project-local paths, opaque secret loading and stop-on-idle resource ownership. It does not yet contain Qwen, SAM 3, embedding, Gemini or local-editor adapters, model weights, credentials or a successful AI inference benchmark.

## Start here

Read [AGENTS.md](AGENTS.md) or [CLAUDE.md](CLAUDE.md) first; both contain the same complete working rules. Then inspect the actual target codebase, read the [design index](docs/README.md), [contracts](contracts/README.md), and [prompt registry](prompts/README.md), and prepare the detailed [implementation plan](tasks/IMPLEMENTATION_PLAN.md).

All repository-authored content is English. The agent's conversational replies follow the user's current chat language, as specified in AGENTS.md and CLAUDE.md. Original multilingual inputs remain valid application data.

## Project goal

Add a correction phase after an existing prompt-enhancement and diffusion-generation service. Given the mandatory original prompt and generated image, plus an optional non-authoritative enhanced prompt, applicable references and user policy, detect unmet visual requirements, plan only the necessary changes, perform generative editing, and verify both requirement completion and preservation. Prompt content may arrive as natural language, tags, JSON, XML or another caption representation and must retain its raw evidence.

Required components:

- Qwen3.5-2B GGUF with its local multimodal projector, accessed through the OpenAI Python client and a configured self-hosted endpoint.
- SAM 3 image concept segmentation through Hugging Face Transformers, using Sam3Model and Sam3Processor.
- Gemini editing through the Google GenAI SDK and a separate real local editor backend.
- Semantic retrieval when useful. Wire schema 0.5 retains its public fields; release 0.8 implements internal binding, identity, component, context-only, illustration, negative, verification-only and placement-guide roles without silently changing that wire schema.

The scope includes clothing details, general objects, buildings, landscapes, actions, interactions, missing objects, and whole-scene conditions. It is not a clothing-slot engine, an exact-keyword database lookup, or an asset-pasting tool.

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
  requirements.lock
  src/image_correction/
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
  contracts/
  prompts/
    vlm/
    sam3/
    editor/
  configs/
    dev.yaml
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
```

## Handoff message for the coding agent

> Read README.md, AGENTS.md, and CLAUDE.md. Inspect the actual codebase, clarify ambiguous requirements before dependent work, verify library APIs, and record relevant research under docs/note/ with its index updated. Prepare the detailed implementation plan before coding. Implement the correction specification using local Qwen3.5-2B GGUF, SAM 3 through Transformers, and both Gemini/local editor backends. Use a virtual environment exclusively. Run bounded CPU tests in the agent environment and provide configurable Single-GPU/Multi-GPU smoke scripts. Keep implementation-notes.md and documentation current. Report real test evidence and push completed work only to the confirmed, authorized GitHub destination. Do not substitute mocks for live inference or silently change capability requirements.

## Three different execution environments

| Environment | Purpose | Default approach |
|---|---|---|
| Coding-agent environment | Implementation and lightweight tests | CPU-only, isolated virtual environment, small fixtures, no automatic paid calls or large downloads. |
| User's development machine | Real integration and quality checks | User-reported RTX 5070 with an 8GB VRAM limit; sequential ownership of heavy GPU stages. |
| Later server | Deployment validation and performance | One H200 is the current target; concurrency still requires measurement and future topology changes remain configuration-driven. |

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

## What changed in release 0.8

Sprint 1 Foundation and Contracts is implemented and reviewed. It adds the Python package, deeply immutable wire/config/reference/service models, safe multi-format prompt envelopes, project path and opaque-secret controls, deterministic capability gates, run-bound artifact ownership, a concurrency-safe bounded one-worker queue, truthful ASGI discovery/validation endpoints, and synchronous/asynchronous resource managers that stop at zero leases.

The isolated Python 3.12 environment, exact dependency manifests, generated lock, project wheelhouse evidence, CPU suite and coverage report are recorded. The real Hugging Face/Gemini secrets were not accessed, and no model, GPU or cloud provider was called.

The public application wire schema remains 0.5 and runtime prompt IDs remain V06. Rich prompt/reference structures are internal foundation models rather than undocumented wire fields. See [CHANGELOG.md](CHANGELOG.md) and the [Sprint 1 test report](tests/SPRINT1_TEST_REPORT.md).

## Using this repository

Use Python 3.12 and the project `.venv`. Before creating/installing, set process `TEMP`, `TMP` and `PIP_CACHE_DIR` to `.tmp` and `.cache/pip` below the project root. Install `requirements-dev.txt`, then install the package with `.venv\Scripts\python.exe -m pip install --no-build-isolation -e .`; always invoke pip through the project interpreter. `requirements.lock` records the tested complete environment and the ignored `wheelhouse/` contains this machine's staged wheels.

Run the read-only foundation checks with `.venv\Scripts\python.exe -m image_correction doctor --project-root . --config configs/dev.yaml`, then run `.venv\Scripts\python.exe -m pytest`. Neither command reads the configured secret values or loads a model. See the [dependency policy](docs/dependencies-and-environments.md).

## Remaining decisions

The Qwen GGUF publisher/variant, matching projector revision, llama.cpp packaging and live-download scope are the immediate Sprint 2 decision gates. Actual generator response details and output resolution, local editor checkpoint/runtime, embedding model, approved reference data and rights, edit permissions, Gemini budget and measured service concurrency still need confirmation when they block an operation. Do not ask again about Windows 11/32 GB/RTX 5070 8 GB development hardware, the single-H200 target, selected Qwen/SAM directions, project-local microservices or the requirement for both editor backends.

## Evidence boundaries

Release 0.8 validates only the implemented CPU foundation. Research evidence is documented in [N003](docs/note/N003-reference-knowledge-architecture.md), [N004](docs/note/N004-service-runtime-and-quality-gates.md) and [N005](docs/note/N005-sprint1-dependency-verification.md). No Qwen, SAM 3, embedding, editor, GPU, cloud-live, image-quality or performance result is implied. See [HANDOFF_STATUS.md](HANDOFF_STATUS.md).
