# Generative Image Correction: Agent Handoff Repository

Documentation release **0.6 (English)**. Application wire schema **0.5**. Runtime prompt revision **V06**. Updated **2026-09-11**.

This repository contains the task specification, system design, runtime prompts, contracts, and acceptance requirements for a coding agent. It is not an implemented Python package and contains no model weights, credentials, application source, or successful inference benchmark.

## Start here

Read [AGENTS.md](AGENTS.md) or [CLAUDE.md](CLAUDE.md) first; both contain the same complete working rules. Then inspect the actual target codebase, read the [design index](docs/README.md), [contracts](contracts/README.md), and [prompt registry](prompts/README.md), and prepare the detailed [implementation plan](tasks/IMPLEMENTATION_PLAN.md).

All repository-authored content is English. The agent's conversational replies follow the user's current chat language, as specified in AGENTS.md and CLAUDE.md. Original multilingual inputs remain valid application data.

## Project goal

Add a correction phase after an existing prompt-enhancement and diffusion-generation pipeline. Given the original prompt, generated image, applicable references, and user policy, detect unmet visual requirements, plan only the necessary changes, perform generative editing, and verify both requirement completion and preservation.

Required components:

- Qwen3.5-2B GGUF with its local multimodal projector, accessed through the OpenAI Python client and a configured self-hosted endpoint.
- SAM 3 image concept segmentation through Hugging Face Transformers, using Sam3Model and Sam3Processor.
- Gemini editing through the Google GenAI SDK and a separate real local editor backend.
- Semantic retrieval when useful, with a distinction between binding standards, identity references, and illustrative examples.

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
| Progress and delivery | [Plan](tasks/IMPLEMENTATION_PLAN.md), [status](tasks/STATUS.md), [Git delivery](tasks/DELIVERY_CHECKLIST.md) |

## What changed in release 0.6

All active documentation and runtime prompt instructions are English. AGENTS.md and CLAUDE.md now carry synchronized operational rules. Research-note management, continuous decision logging, environment isolation, project-local models/caches, CPU-bounded testing, and configurable multi-GPU execution are explicit requirements.

The existing correction architecture and wire field names are retained. Runtime prompt wording has changed, so prompt IDs are V06 and require new regression tests. No v0.4 or v0.5 test count is inherited. See [CHANGELOG.md](CHANGELOG.md).

## Using this repository

For an existing project, integrate these documents without blindly replacing its root instructions. Resolve applicable parent rules and map modules to the real source tree. For a new project, the coding agent may create source only after an implementation task is assigned. This ZIP has no .git directory and makes no claim of a GitHub push.

No runtime requirements file is fabricated in this documentation-only handoff. The implementation task must create and maintain the actual dependency manifest after API/environment checks. See [dependency policy](docs/dependencies-and-environments.md).

## Remaining decisions

System RAM and OS, actual generator and output resolution, local editor checkpoint/runtime, approved reference data, edit permissions, Gemini budget, GitHub destination/branch, and H200/concurrency details still need confirmation when they block an operation. Do not ask again about already selected Qwen, SAM 3 Transformers, or the requirement for both editor backends.

## Evidence boundaries

This release translates and revises the supplied documentation. External API references are carried forward from the earlier specification, not newly validated by this packaging task. Agents must recheck the exact versions they implement. [HANDOFF_STATUS.md](HANDOFF_STATUS.md) reports packaging checks only; inference and quality tests have not been run for this release.
