# Handoff Status

Documentation release: 0.11 English. Foundation package: 0.1.0. Application wire schema: 0.5. Runtime prompts: V06.

Sprint 1 Foundation, Sprint 2 Qwen Vision Audit, Sprint 3 SAM 3 Segmentation and Sprint 4 Dual Editors and Executable Correction are delivered. Local acceptance, independent review and explicitly enforced Windows/Ubuntu CI pass. Linux/H200 and physical multi-GPU live validation remain separate evidence gates.

## Implemented Sprint 4 scope

- One strict provider-neutral editor request/result/capability contract shared by Gemini, managed SDXL and compatible external HTTPS services. Future Qwen Image Edit and FLUX.2 adapters can use the same orchestration boundary without changing the common wire schema.
- Deterministic edit compilation from a reviewed frozen plan, preserving requirement, reference, region, permission and preservation bindings.
- Real Gemini Flash Lite adapter with bounded request/response handling, opaque runtime credential loading, explicit soft-guide semantics, no automatic retry and a six-call sprint ceiling.
- Real Diffusers SDXL Inpainting adapter with immutable artifact identity, native-mask processing, managed transient process execution, external transport and raw-candidate retention.
- Bounded concurrent admission, compatible micro-batching, failure/deadline isolation and dynamic per-device scheduling. Every offline service must use all explicitly selected compatible GPUs; simulated multi-worker tests prove scheduler behavior but do not claim physical multi-GPU inference.
- Deterministic technical verification, bounded visual verification, mandatory-failure-dominant result gating and correct `not_applicable` handling.
- Reviewed support-to-SAM-to-editor-to-verification composition plus one-shot correction API bindings, no-op/review/unsupported/failure routes, replay invalidation and bounded failure cleanup.
- C01-C14 evaluation/replay with Qwen-first evidence, answer-key-blind Luna simulation boundary and conservative PM review.

## Current evidence

- Shared project Python 3.12.10 `.venv`; `pip check` passes. Editor runtime uses Torch 2.14.0+cu130, Transformers 5.17.0, Google GenAI 2.23.0, Diffusers 0.40.0 and Accelerate 1.15.0.
- Local suite: 1,018 passed, 3 platform skips and 85.03% branch-aware coverage. Ruff check/format, Flake8, strict mypy across 61 source modules, compileall, offline bootstraps, rule synchronization and documentation-link validation pass.
- Independent release review found no remaining P0/P1 blocker after atomic correction binding, cleanup, Qwen pool, provenance/replay and visual-status repairs.
- Exact 18-file SDXL snapshot revision `115134f363124c53c7d878647567d04daf26e41e` totals 6,941,218,469 bytes under the project root.
- Windows/RTX 5070 SDXL evidence produced five raw candidates and a real two-request service micro-batch. Peak board allocation was 7,254 MiB of 8,151 MiB; transient children were reaped and board allocation returned to zero. Visible face changes prevent naturalness or `pixel_exact` certification.
- Qwen processed all C01-C14 cases first. Nine plans were structurally valid, five failed, and none covered the complete trusted semantic ledger. Luna v3/v4 artifacts were structurally valid, but only C08 and C09 safe-stop plans passed hidden PM review; production composition returned no-op/review without an editor call.
- The minimum two-call Gemini A/B run overlapped by 1.797 seconds and closed both clients, but both calls failed without candidates. The application made no further logical calls; N009 shows that provider status and SDK-internal retry attempts were not observed correctly. The run does not mint provider capability or quality evidence.
- Every started model service, worker and GPU allocation was stopped after live work; no owned heavy process remains resident.

Full Sprint 4 evidence is in [the test report](tests/SPRINT4_TEST_REPORT.md) and [N008](docs/note/N008-sprint4-editor-and-correction-planning.md). Earlier evidence remains in the Sprint 1-3 reports.

## Known limits

- First Sprint 4 Actions run `34705053989` exposed test-only clean-host assumptions. Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made every Ubuntu step green in rerun `34705507553`; Windows passed 1,019 tests but one isolated import-safety subprocess exceeded its ten-second test allowance under full load. Its finite test-only allowance is now 30 seconds; production deadlines are unchanged and another matrix is pending.
- Import-check commit `9381416ac20a7715b39837286b66913084bdef92` passed 1,020 Windows tests at 85.01% and 1,016 Ubuntu tests, but Ubuntu reported only 84.95%. The job was false-green because the workflow did not pass pytest-cov an explicit threshold. The subsequent fix enforces `--cov-fail-under=85` and adds meaningful platform-neutral pipeline evidence/error tests for coverage buffer; no threshold reduction or source omission is used.
- Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` passed Actions run `34706328867`: Windows 1,022 tests/one skip at 85.08%, Ubuntu 1,018 tests/five skips at 85.02%, and all install/static/compile/rule-sync steps.
- A post-format local full-suite repeat was blocked at collection by Windows Smart App Control rejecting the unchanged CUDA Torch DLL; the formatting-only changes retained a focused 10-test pass. This host-policy event is separate from the earlier complete pass.
- Linux/H200 local-editor, Qwen, SAM, lifecycle and performance live evidence is not run.
- Physical multi-GPU inference is not run; current evidence covers validated topology rules and simulated dynamic scheduling only.
- External HTTPS modes are contract-tested without a live remote deployment.
- Gemini image output and autonomous C01-C14 correction quality did not pass. The embedding/retrieval service is outside Sprint 4.
- The correction API has no built-in authentication and must remain behind an authenticated internal gateway. Direct use of the immutable SDXL adapter core bypasses the service ingress pixel budget; production callers must use the guarded service boundary.
- Generative candidates do not support a `pixel_exact` claim without separate exact evidence.

## Sprint 5 planning checkpoint

Sprint 5 planning is recorded in [N009](docs/note/N009-sprint5-recovery-planning.md), [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md) and the [implementation plan](tasks/IMPLEMENTATION_PLAN.md). Qwen remains the main VLM; the user approved five Gemini image-edit calls, at most three sparse Flash-Lite planner calls, the GGUF FLUX Q4_K_M plus Qwen3-4B Q5_K_M profile, FLUX.2 native-mask as the primary local backend and SDXL as an optional explicit service setting. Product decisions are complete. No Sprint 5 code, install, model download or provider call has occurred.

## Current state and handoff

- State: Sprint 1-4 are `DONE`; Sprint 5 is `PLANNING`.
- **Current status:** Sprint 4 implementation, authorized live checks, local acceptance, independent review, Git delivery and enforced Windows/Ubuntu CI are complete. Sprint 5 remains planning-only.
- **What was already done:** Sprint 4 dual editors/concurrent services and correction evidence are delivered; Sprint 5 research and the approved Qwen/Gemini budgets, GGUF artifacts, FLUX native-mask primary direction and optional SDXL selector are recorded.
- **What the next agent must do:** await an explicit Sprint 5 implementation command, then execute the recorded work packages.
- **What must not be repeated:** do not reacquire existing models, inspect secrets, call Gemini, install/download WeeLLM/FLUX, treat upstream resource claims as local evidence, tune Luna to hidden answers, represent Luna as production, restore idle heavy residency or claim Linux/H200/physical multi-GPU/product-quality evidence.

## Git delivery

Sprint 4 implementation commit `2004ee0bf420d644435d2520202840fb35a31962`, clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c`, import-check commit `9381416ac20a7715b39837286b66913084bdef92` and final release commit `afce027740763d68d9672816480311abcde92fbd` were pushed normally to `origin/main`. Runs [`34705053989`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34705053989), [`34705507553`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34705507553), [`34705819900`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34705819900) and final enforced run [`34706328867`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34706328867) preserve the complete remediation and delivery history.
