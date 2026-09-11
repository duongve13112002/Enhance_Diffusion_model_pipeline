# Generative Image Correction: Agent Handoff Repository

Documentation release **0.7 (English)**. Application wire schema **0.5**. Runtime prompt revision **V06**. Updated **2026-09-11**.

This repository contains the task specification, system design, runtime prompts, contracts, and acceptance requirements for a coding agent. It is not an implemented Python package and contains no model weights, credentials, application source, or successful inference benchmark.

## Start here

Read [AGENTS.md](AGENTS.md) or [CLAUDE.md](CLAUDE.md) first; both contain the same complete working rules. Then inspect the actual target codebase, read the [design index](docs/README.md), [contracts](contracts/README.md), and [prompt registry](prompts/README.md), and prepare the detailed [implementation plan](tasks/IMPLEMENTATION_PLAN.md).

All repository-authored content is English. The agent's conversational replies follow the user's current chat language, as specified in AGENTS.md and CLAUDE.md. Original multilingual inputs remain valid application data.

## Project goal

Add a correction phase after an existing prompt-enhancement and diffusion-generation service. Given the mandatory original prompt and generated image, plus an optional non-authoritative enhanced prompt, applicable references and user policy, detect unmet visual requirements, plan only the necessary changes, perform generative editing, and verify both requirement completion and preservation. Prompt content may arrive as natural language, tags, JSON, XML or another caption representation and must retain its raw evidence.

Required components:

- Qwen3.5-2B GGUF with its local multimodal projector, accessed through the OpenAI Python client and a configured self-hosted endpoint.
- SAM 3 image concept segmentation through Hugging Face Transformers, using Sam3Model and Sam3Processor.
- Gemini editing through the Google GenAI SDK and a separate real local editor backend.
- Semantic retrieval when useful. Wire schema 0.5 retains binding, identity and illustration roles; release 0.7 proposes explicit component, context-only, negative, verification-only and placement-guide roles for a future reviewed schema.

The scope includes clothing details, general objects, buildings, landscapes, actions, interactions, missing objects, and whole-scene conditions. It is not a clothing-slot engine, an exact-keyword database lookup, or an asset-pasting tool.

## Repository map

```text
image-correction-agent-repo/
  README.md
  AGENTS.md
  CLAUDE.md
  implementation-notes.md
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
  contracts/
  prompts/
    vlm/
    sam3/
    editor/
  configs/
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
| Later server | Deployment validation and performance | H200 configuration and concurrency to be confirmed; Single-GPU/Multi-GPU entrypoints use configuration rather than source edits. |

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

## What changed in release 0.7

Release 0.7 records the confirmed upstream input contract, strict project-local microservice boundary, persistent PM snapshot/handoff process and deep-research proposals for reference knowledge, retrieval evaluation and runtime capability gates. AGENTS.md and CLAUDE.md remain synchronized.

Sprint 1 Foundation and Contracts is user-approved but not started. Its plan includes opaque Python-loaded Hugging Face/Gemini credential files and mandatory stop/unload-on-idle lifecycle behavior for project-owned CPU/RAM/VRAM consumers.

The application wire schema remains 0.5 and runtime prompt IDs remain V06. Expanded reference-role and prompt-envelope fields are proposals that require an explicit future schema migration and tests. No earlier test count is inherited. See [CHANGELOG.md](CHANGELOG.md).

## Using this repository

For an existing project, integrate these documents without blindly replacing its root instructions. Resolve applicable parent rules and map modules to the real source tree. For a new project, the coding agent may create source only after an implementation task is assigned. Git delivery status is recorded with evidence in [HANDOFF_STATUS.md](HANDOFF_STATUS.md).

No runtime requirements file is fabricated in this documentation-only handoff. The implementation task must create and maintain the actual dependency manifest after API/environment checks. See [dependency policy](docs/dependencies-and-environments.md).

## Remaining decisions

Actual generator response details and output resolution, local editor checkpoint/runtime, embedding model, approved reference data and rights, edit permissions, Gemini budget and measured service concurrency still need confirmation when they block an operation. Do not ask again about Windows 11/32 GB/RTX 5070 8 GB development hardware, the single-H200 target, selected Qwen/SAM directions, project-local microservices or the requirement for both editor backends.

## Evidence boundaries

Release 0.7 adds a researched reference-knowledge proposal, project-local microservice proposal and persistent PM context. Research evidence is documented in [N003](docs/note/N003-reference-knowledge-architecture.md) and [N004](docs/note/N004-service-runtime-and-quality-gates.md); it does not replace exact-version implementation checks. [HANDOFF_STATUS.md](HANDOFF_STATUS.md) reports documentation checks only; inference and quality tests have not been run.
