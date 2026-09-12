# Handoff Status

Documentation release: 0.10 English. Foundation package: 0.1.0. Application wire schema: 0.5. Runtime prompts: V06.

Sprint 1 Foundation, Sprint 2 Qwen Vision Audit and Sprint 3 SAM 3 Segmentation are implemented and independently reviewed. Windows Qwen/SAM live gates pass. Git delivery and Windows/Ubuntu CI observation are the remaining release steps; Linux/H200 live validation remains separate.

## Implemented scope

- Sprint 1 strict request/prompt/reference/service contracts, project paths, opaque secrets, application-owned state/artifacts and stop-on-idle resources.
- Sprint 2 AuditPlan, deterministic V06 prompts, OpenAI-compatible managed/external Qwen transport, immutable artifacts and owned llama.cpp runtime.
- Global provider-neutral managed/external service boundaries with versioned contracts, no shared-path assumption and no silent fallback.
- Shared bounded concurrency scheduler plus Qwen 2–16 parallel slots and reference-counted process leases.
- Strict SAM text/box/combined request/result contracts, original-canvas lossless masks and conservative edit-support geometry.
- Real Transformers `Sam3Model`/`Sam3Processor` adapter, cached/uncached feature paths and official instance postprocessing.
- Interoperable external HTTPS multipart client and ASGI endpoint with non-serial request dispatch, upload-phase admission and one end-to-end deadline.
- Transient process-backed managed SAM execution using bounded JSON IPC, project-local offline runtime paths, Windows Job Objects, Linux ownership guards and verified stop/kill/reap semantics.
- Construction-time response budgeting with one-mask-at-a-time conversion and explicit `resource_limited` query outcomes instead of partial candidates or oversized IPC frames.
- Explicit artifact, Qwen concurrency, SAM functional/concurrency/lifecycle and SAM parity commands.
- Commit-pinned Node 24 GitHub Actions for Windows/Ubuntu CPU/static CI.

## Current evidence

- Shared project Python 3.12.10 `.venv`; `pip check` passes. SAM uses Torch 2.14.0+cu130, TorchVision 0.29.0+cu130 and Transformers 5.17.0.
- Final CPU suite: 569 passed, 2 platform skips, 85.48% branch-aware coverage. Ruff, formatting, strict mypy across 36 source modules, Flake8 and compileall pass. CI is pending.
- Exact `facebook/sam3` revision `3c879f39826c281e95690f02c7821c4de09afae7` and 10-file Transformers manifest verified. Native `sam3.pt` is absent.
- Final SAM live gate: six semantic cases plus one two-request batch pass. Peak child RSS is 3,768,426,496 bytes; peak board VRAM is 2,994 MiB. Seven generations exited/reaped. After close: child count/RSS and scheduler work are zero, parent is approximately 61 MB and board memory returns to the 0 MiB baseline.
- Cached/uncached output parity: minimum binary-mask IoU 0.999703, with exact status/count/box/score results.
- Qwen concurrency: two parallel slots, two active leases, 4.659 seconds request overlap, 4.738 seconds concurrent wall versus 9.349 seconds summed durations, then final server stop and board memory return to zero.
- Credential contents were never exposed. Hugging Face authentication was used only through project Python for the authorized gated acquisition; final verification/inference was offline. Gemini was not called.

Full evidence: [Sprint 2 report](tests/SPRINT2_TEST_REPORT.md), [Sprint 3 report](tests/SPRINT3_TEST_REPORT.md), [N006](docs/note/N006-qwen35-2b-gguf-service-planning.md) and [N007](docs/note/N007-sprint3-sam3-transformers-planning.md).

## Known limits

- Linux/H200 source/runtime/model/performance/teardown live evidence: not run.
- External HTTPS Qwen/SAM modes: contract-tested, no remote endpoint called.
- The Qwen 2-bit model is still not accepted as the sole production requirement planner after its extended semantic failures.
- Cached/uncached timings include cold-start order and are not a performance comparison.
- Broad human-rated SAM boundary quality, embeddings, Gemini/local editing, edited-image verification and end-to-end correction remain future work.
- Windows junction and real POSIX secret-mode evidence remain platform-specific pending checks.

## Current state and handoff

- State: `READY TO RELEASE`; local implementation, independent review, tests and live evidence pass, while Git/CI delivery remains.
- **Current status:** Sprint 3 is implemented locally with process-isolated cleanup and multi-request evidence.
- **What was already done:** Exact artifacts/dependencies, contracts, managed/external services, concurrency, masks/edit support, transient lifecycle, generated fixtures and Windows live gates.
- **What the next agent must do:** Commit/push to `origin/main`, observe both CI matrix jobs, then move the project to `DONE` or report an exact CI blocker.
- **What must not be repeated:** Do not reacquire models, inspect secrets, regenerate fixtures, restore in-process heavy SAM residency, weaken concurrency/teardown gates or claim Linux/H200/editor/end-to-end evidence.

## Git delivery

Latest delivered baseline is Sprint 2 planning commit `11ea8e804e9b9753e41c3cfc80b10af748d5d39d` on `origin/main`; Actions run `34666165701` passed Windows and Ubuntu. Sprint 3 commit/push/CI identifiers are pending this delivery turn.
