# Implementation Test Report Template

Status of this file: reporting template, not a test result. Replace the fields below with actual evidence when tests are performed. Do not inherit a prior release's counts.

## Environment and isolation

Record date, task/commit, OS, CPU/RAM, available and requested GPUs, virtualenv path, interpreter path, dependency versions, driver/runtime, model/projector/checkpoint revisions, selected presets, permission state and effective settings. Do not log secrets.

## Test execution

| Category | Exact command and scope | Outcome | Evidence/artifacts | Limitations |
|---|---|---|---|---|
| CPU unit | Not run at handoff | not_run | None | Tests must cover implemented logic. |
| Mock/contract | Not run at handoff | not_run | None | Not live inference. |
| CPU live | Not run at handoff | not_run | None | Must be explicit and resource-bounded. |
| SAM GPU live | Not run at handoff | not_run | None | Real Transformers mask/geometry evidence. |
| Local editor live | Not run at handoff | not_run | None | Real adapter and mask semantics. |
| Gemini live | Not run at handoff | not_run | None | Separate permission/budget and privacy boundary. |
| Multi-GPU live | Not run at handoff | not_run | None | Actual devices/task distribution, not simulated workers. |
| Task quality | Not run at handoff | not_run | None | Requirements, preservation, no-op and uncertainty. |
| H200 performance | Not run at handoff | not_run | None | Real target-hardware measurement required. |

Use passed, failed, blocked, skipped or not_run accurately, with exit status, sample count and reasons. A replayed plan may use a live editor; label both stages correctly. Manual approval is not autonomous success.

## Decisions and blockers

Link related research notes and implementation-notes entries. List unresolved capability/quality failures, unavailable prerequisites, expected reproducer commands and consequences. Do not average away mandatory failures or mark unknown as pass.

## Measurements

When measured, report whole-request timing, cold/warm state, hardware, memory, calls, references, query count, edit rounds, effective configurations and per-requirement/whole-request outcomes. Report review/unknown coverage. Do not claim pixel preservation from a secretly composited output.

## Delivery

Record self-review, updated documentation/dependency files, AGENTS/CLAUDE parity, staged diff checks, commit identifier, actual GitHub branch/remote and push outcome. No push is performed by this template.

## Scoped conclusion

State separately which functional, quality and deployment gates have evidence. Identify exactly what remains untested and why. A CPU-only report can be useful without pretending to be a GPU acceptance report.
