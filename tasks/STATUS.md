# Implementation Status

At handoff: release 0.8 contains the implemented and CPU-tested Sprint 1 foundation. AI model/editor adapters and live correction remain unimplemented. No earlier documentation-only test count is inherited.

| Milestone | Current status | Evidence required from implementation |
|---|---|---|
| M0: Clarification, inspection and environment | done | Repository/research/plan plus isolated Python 3.12 `.venv`, project-local cache/temp/wheelhouse and verified foundation dependency lock. |
| M1: Contracts/configuration/scheduler | done | Real typed contracts, safe parsers, reference/capability gates, artifact ownership, path/secret/resource controls, service API/state/queue and 145-pass CPU suite at 87.83% coverage. |
| M2: Qwen local | planning | Sprint 2 plan and N006 research exist; artifact/runtime/live-scope decisions and implementation authorization are pending. |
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

## 2026-09-11 Sprint 1 implementation update

- Implemented package version 0.1.0 under `src/image_correction/` with strict request/config/prompt/reference/service models, ASGI endpoints, CLI diagnostics, bounded state/queue logic and project resource controls.
- Created the isolated Python 3.12.10 `.venv`; installed pinned foundation/dev dependencies only there with project-local temp/cache; generated a matching 38-package lock and 38-file ignored Windows wheelhouse.
- CPU evidence: 145 passed, 2 platform skips, 87.83% coverage, Flake8/compileall/pip-check/doctor/offline-resolution passed. See [the Sprint 1 test report](../tests/SPRINT1_TEST_REPORT.md).
- Ruff and mypy are installed but blocked by Windows Application Control (`WinError 4551`); Flake8 passed as the environment-compatible lint gate. No static-type pass is claimed.
- Real Hugging Face/Gemini secrets were not read. No model download, server process, GPU use, provider call or image inference occurred.
- Git delivery: Sprint 1 implementation commit `25f6f602d55ad6cbdef3b38a9fe198702bfc8257` was pushed normally to `origin/main`; project state returned to `PLANNING`.

## 2026-09-11 Sprint 2 planning update

- Proposed Sprint 2 as a local Qwen3.5-2B GGUF vision audit service. Implementation remains `not_started` and requires the user's decision/authorization.
- Planned typed AuditPlan validation, V06 rendering, OpenAI-compatible local client, project-owned llama.cpp supervisor, atomic artifact bootstrap, bounded repair, CPU adversarial tests and optional authorized RTX 5070 live smoke.
- Decision gates: third-party Unsloth GGUF/projector versus project-local conversion, prebuilt versus source-built llama.cpp, and whether controlled downloads/live GPU testing are included.
- Research evidence: [N006](../docs/note/N006-qwen35-2b-gguf-service-planning.md). No dependency installation, model/runtime download, secret access, server launch, GPU use or inference occurred.
