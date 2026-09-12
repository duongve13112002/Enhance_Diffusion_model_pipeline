# Generative Image Correction: Agent Handoff Repository

Documentation release **0.9 (English)**. Foundation package **0.1.0**. Application wire schema **0.5**. Runtime prompt revision **V06**. Updated **2026-09-12**.

This repository contains the task specification, system design, runtime prompts, the delivered Sprint 1 foundation and the Sprint 2 Qwen vision-audit implementation. Sprint 2 adds strict AuditPlan validation, deterministic prompt rendering, OpenAI-compatible local or remote transport, pinned artifact bootstrap, owned llama.cpp lifecycle, Windows/Linux runtime paths and bounded live-smoke commands. Ignored model/runtime files may be bootstrapped locally; credentials and private run artifacts are never committed. SAM 3, embeddings, Gemini and the local editor are not implemented yet.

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
  requirements.lock
  src/image_correction/
    audit_plan.py
    audit_service.py
    llama_build.py
    model_artifacts.py
    qwen_client.py
    qwen_service.py
    qwen_smoke.py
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
  contracts/
  prompts/
    vlm/
    sam3/
    editor/
  configs/
    dev.yaml
    linux-h200.yaml
    external-qwen.example.yaml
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
| User's development machine | Real integration and quality checks | User-reported RTX 5070 with an 8GB VRAM limit; sequential ownership of heavy GPU stages. |
| Later server | Deployment validation and performance | One H200 is the current target; concurrency still requires measurement and future topology changes remain configuration-driven. |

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

## What changed in release 0.9

Sprint 2 Qwen Vision Audit is implemented on top of the Sprint 1 foundation. It adds immutable Qwen/projector and official llama.cpp manifests, atomic project-local downloads, a Windows release-bundle path, a Linux source-build path, strict remote-service configuration, image-bearing OpenAI transport, full AuditPlan validation, bounded schema repair, private raw-response ownership and stop-on-idle service supervision.

The approved Windows profile uses the 25-layer full-GPU model path, GPU projector, 1,024 image tokens and server-level reasoning disabled. A real RTX 5070 image-dependence test distinguished a fox from a car, and a real minimal V06 audit returned a validated no-op. Both tests stopped the owned server and returned observed board VRAM to zero. Extended tests exposed omitted negation/missing-object obligations and repetition to truncation, so the 2-bit model is not accepted as the sole production requirement planner. The Hugging Face repository was public, so no token was read; Gemini was not called.

The public application wire schema remains 0.5 and runtime prompt IDs remain V06. Rich prompt/reference structures are internal foundation models rather than undocumented wire fields. See [CHANGELOG.md](CHANGELOG.md) and the [Sprint 1 test report](tests/SPRINT1_TEST_REPORT.md).

## Using this repository

Use Python 3.12 and the project `.venv`. Before creating/installing, set process `TEMP`, `TMP` and `PIP_CACHE_DIR` to `.tmp` and `.cache/pip` below the project root. Install `requirements-dev.txt`, then install the package with `.venv\Scripts\python.exe -m pip install --no-build-isolation -e .`; always invoke pip through the project interpreter. `requirements.lock` records the tested complete environment and the ignored `wheelhouse/` contains this machine's staged wheels.

Run the read-only checks with `.venv\Scripts\python.exe -m image_correction doctor --project-root . --config configs/dev.yaml`, verify already-present artifacts with `.venv\Scripts\python.exe -m image_correction qwen-bootstrap --project-root . --config configs/dev.yaml`, then run `.venv\Scripts\python.exe -m pytest`. Add `--download` to the bootstrap command only for an explicitly permitted acquisition; add `--use-hf-token` only when authentication is actually required. Linux uses `.venv/bin/python` with `configs/linux-h200.yaml`. See [scripts](scripts/README.md) and the [dependency policy](docs/dependencies-and-environments.md).

## Remaining decisions

Sprint 3 SAM 3 planning is documented in [N007](docs/note/N007-sprint3-sam3-transformers-planning.md) and awaits gated-access, isolated-environment/download/live-scope, external-transport and conservative instance-selection decisions before code starts. Actual generator response details and output resolution, local editor checkpoint/runtime, embedding model, approved reference data and rights, edit permissions, Gemini budget and measured production concurrency still need confirmation when they block an operation. Linux/H200 live validation also remains outstanding. Do not ask again about Windows 11/32 GB/RTX 5070 8 GB development hardware, the single-H200 target, the selected Qwen/SAM directions, project-local microservices or the requirement for both editor backends.

## Evidence boundaries

Release 0.9 validates the CPU foundation and the bounded Windows/RTX 5070 Qwen gates described in the [Sprint 2 test report](tests/SPRINT2_TEST_REPORT.md). It does not validate complex-domain Qwen accuracy, Linux/H200 live behavior, SAM 3, embeddings, either editor, cloud editing, end-to-end correction quality or production throughput. See [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md) and [HANDOFF_STATUS.md](HANDOFF_STATUS.md).
