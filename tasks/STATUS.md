# Implementation Status

At handoff: this repository contains English specifications, research proposals and prompts only. No correction application has been implemented in release 0.7. No earlier starter test count is inherited.

| Milestone | Current status | Evidence required from implementation |
|---|---|---|
| M0: Clarification, inspection and environment | in_progress | Repository inspection and N003/N004 research are complete; environment bootstrap, runtime pins and implementation-ready file plan await an explicit implementation command. |
| M1: Contracts/configuration/scheduler | not_started | CPU tests for real implemented logic and failure handling. |
| M2: Qwen local | not_started | Complete adapter; actual model/projector image smoke evidence when available. |
| M3: SAM 3 Transformers | not_started | Complete adapter; actual masks, coordinates, memory and cache parity. |
| M4: Gemini and local editing | not_started | Real adapters and separately reported live checks. |
| M5: End-to-end multi-domain flow | not_started | Requirement coverage, preservation, no-op and lifecycle tests. |
| M6: Acceptance and delivery | not_started | Review, documents/dependencies, CPU/GPU evidence and actual Git delivery. |

Documentation packaging status is reported separately in [HANDOFF_STATUS.md](../HANDOFF_STATUS.md). Do not change an implementation row to done because Markdown exists.

Each update must include status, date, changed files, actual evidence and blockers. Use clear states such as not_started, in_progress, blocked, failed or done, with separate test categories. Continue clear independent work when credentials/hardware are missing, but do not mark the blocked live test as completed.

## 2026-09-11 discovery update

- Changed documentation: project context snapshot, N003/N004 research notes, synchronized PM rules and related design/configuration records.
- Evidence: repository inspection plus linked official specifications, model/runtime documentation and research papers. No application code, dependency installation, model download, live inference, GPU test or cloud call occurred.
- Confirmed context: mandatory original prompt and generated image; optional enhanced prompt; arbitrary caption representations; project-local microservices; Windows 11/32 GB/RTX 5070 8 GB development target; one-H200 deployment target; user-selectable `pixel_exact`; local editor still requires evaluation.
- Open gates: exact Qwen GGUF/projector/runtime pin, isolated implementation environment, reference corpus/rights policy, embedding/editor selection and measured quality/performance.

## 2026-09-11 Sprint 1 planning update

- Project state moved from `DISCOVERY` to `PLANNING`; Sprint 1 Foundation and Contracts is user-approved but not started.
- Added opaque project-local Hugging Face/Gemini secret-file requirements. Only Python runtime code may read them; agents, shell tools, logs, tests and Git may not.
- Added mandatory stop-on-idle lifecycle for project-owned models, CPU workers, RAM/VRAM allocations, local services and agent-started subprocesses. Warm pools require explicit user approval and bounded resource configuration.
- No implementation, environment creation, secret access, dependency installation, model download or provider call occurred.
