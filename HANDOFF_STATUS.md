# Handoff Status

Documentation release: 0.15 English. Foundation package: 0.1.0. Application wire schemas: 0.5 and additive 0.6. Runtime prompts: V06.

Sprint 1 Foundation, Sprint 2 Qwen Vision Audit, Sprint 3 SAM 3 Segmentation and Sprint 4 Dual Editors and Executable Correction are delivered. Sprint 5 Planner and Editor Recovery remains `TESTING`: C06 produced no candidate that passed both deterministic and human review. Sprint 6 Production Knowledge and Retrieval is also `TESTING`: the platform components are implemented, while the curator-reviewed pilot corpus, retrieval benchmark and live embedding certification remain open. Linux/H200 and physical multi-GPU validation remain Sprint 7 evidence gates.

## 2026-09-25 next work

The approved next milestone is [tasks/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md](tasks/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md), WP0-WP11. It covers configurable editor backends with FLUX.2 Klein as default, Qwen-Image-2.1, configurable SAM and editor worker startup deadlines, provider-aware VLM settings with test-only vLLM/SGLang mocks, the transparent `deterministic_composite` strategy (WP11), a Gemini VLM diagnostic and a three-editor full-flow comparison. Delegation on Claude Code follows the host policy in CLAUDE.md section 13 and the agent definitions in `.claude/agents/`. Start from [tasks/PROJECT_CONTEXT.md](tasks/PROJECT_CONTEXT.md). Implementation waits for the user's explicit command. The "Current state and handoff" section near the end of this file predates R2 and is historical.

## Sprint 6 implemented scope

- Ten immutable `knowledge-v1` record kinds, version chains, typed graph relationships, applicability, provenance, rights/transfer policy, secure JSONL/asset-bundle import and a project-local SQLite WAL store with append-only audit evidence.
- Exact Qwen3-Embedding-0.6B managed artifact/backend/scheduler boundary plus a separate evidence-bound HTTPS OpenAI-compatible external embedding client. Managed CPU tests cover query/document separation, micro-batching, multi-worker dispatch, overload/cancellation and unload-on-idle; they are not live checkpoint/GPU evidence.
- SQLite FTS5 plus exact cosine snapshots, document-mode corpus embedding, atomic activation, per-requirement retrieval, deterministic hard gates and immutable `reference_bundle_v1` editor/cloud/verifier projections.
- Additive correction schema 0.6 with prompt-evidence and optional frozen-bundle identity; schema 0.5 remains behaviorally unchanged and never enables retrieval implicitly.
- Bounded `knowledge-v1` curator API, store-backed loopback service, ETags, idempotency, trusted-gateway injection and truthful public feature flags.
- React/TypeScript/Vite curator with same-origin public configuration, no browser secret, project-local pnpm/cache/temp/browser/build paths and Windows/Ubuntu Node 24 CI.

Final local Sprint 6 gates pass 1,784 Python tests with seven expected Windows platform skips at 85.10% branch-aware coverage, all repository static/type/package checks, 40 Vitest tests, the production frontend build and five mocked-route Playwright workflows. Independent final review found no remaining P0/P1/P2. The explicit coverage gate proved effective in Actions run `35456504075`; its only Ubuntu failure was a sleep-based test race replaced by a two-caller barrier and verified in 30 focused repetitions plus the full local suite. Commit `bd4c966ac23c8339ecf50867eda05540df599d73` then passed all four jobs in run `35457184807`, including Ubuntu 85.06% and Windows 85.11% coverage. These results are component evidence, not the missing corpus, retrieval-quality or live-provider certification.

The checked-in development profile enables the durable store/review/audit workflows. Retrieval/bundle, asset-region and conflict mutations remain disabled until their production adapters and data gates exist. The planned 300–800 records were not fabricated or marked active; a human curator must review their sources, currentness and rights before activation.

## Implemented editor and correction scope

- One strict provider-neutral editor request/result/capability contract shared by Gemini, managed SDXL, the private-evaluation FLUX.2 adapter and compatible external HTTPS services. Future Qwen Image Edit and additional FLUX.2 adapters can use the same orchestration boundary only after their exact capability/package gates pass.
- Deterministic edit compilation from a reviewed frozen plan, preserving requirement, reference, region, permission and preservation bindings.
- Real Gemini Flash Lite adapter with bounded request/response handling, opaque runtime credential loading, explicit soft-guide semantics, no automatic retry and a configurable ceiling no higher than five Sprint 5 image calls.
- Real Diffusers SDXL Inpainting adapter with immutable artifact identity, native-mask processing, managed transient process execution, external transport and raw-candidate retention.
- Bounded concurrent admission, compatible micro-batching, failure/deadline isolation and dynamic per-device scheduling. Every offline service must use all explicitly selected compatible GPUs; simulated multi-worker tests prove scheduler behavior but do not claim physical multi-GPU inference.
- Deterministic technical verification, bounded visual verification, mandatory-failure-dominant result gating and correct `not_applicable` handling.
- Reviewed support-to-SAM-to-editor-to-verification composition plus one-shot correction API bindings, no-op/review/unsupported/failure routes, replay invalidation and bounded failure cleanup.
- C01-C14 evaluation/replay with Qwen-first evidence, answer-key-blind Luna simulation boundary and conservative PM review.

## Current evidence

- Shared project Python 3.12.10 `.venv`; `pip check` passes. Editor runtime uses Torch 2.14.0+cu130, Transformers 5.17.0, Google GenAI 2.23.0, Diffusers 0.40.0 and Accelerate 1.15.0.
- The current Sprint 5 local suite and static/type/package results are recorded in [the Sprint 5 test report](tests/SPRINT5_TEST_REPORT.md). The branch-aware threshold remains 85% with no source omission.
- Independent Sprint 5 review confirms the planner/configuration, semantic-ledger, deadline, managed-resource and external-protocol repairs. Systematic S5-15 review expanded beyond authored fixtures and found no remaining P0-P2 runtime defect. The current CPU release command passes 1,530 tests with four expected Windows skips at 85.09% branch-aware coverage; repository-wide static/type/package checks pass.
- Exact 18-file SDXL snapshot revision `115134f363124c53c7d878647567d04daf26e41e` totals 6,941,218,469 bytes under the project root.
- Windows/RTX 5070 SDXL evidence produced five raw candidates and a real two-request service micro-batch. Peak board allocation was 7,254 MiB of 8,151 MiB; transient children were reaped and board allocation returned to zero. Visible face changes prevent naturalness or `pixel_exact` certification.
- Qwen processed all C01-C14 cases first. Nine plans were structurally valid, five failed, and none covered the complete trusted semantic ledger. Luna v3/v4 artifacts were structurally valid, but only C08 and C09 safe-stop plans passed hidden PM review; production composition returned no-op/review without an editor call.
- Sprint 5 Gemini repair produced one diagnostic candidate and two candidates from an overlapping A/B pair, with one transport attempt per logical reservation and complete client teardown. Output geometry and small-text fidelity remain insufficient for provider quality or `pixel_exact` certification.
- Every started model service, worker and GPU allocation was stopped after live work; no owned heavy process remains resident.

Full Sprint 5 evidence is in [the current test report](tests/SPRINT5_TEST_REPORT.md), with Sprint 4 evidence retained in [its report](tests/SPRINT4_TEST_REPORT.md) and [N008](docs/note/N008-sprint4-editor-and-correction-planning.md). Earlier evidence remains in the Sprint 1-3 reports.

## Known limits

- First Sprint 4 Actions run `34705053989` exposed test-only clean-host assumptions. Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made every Ubuntu step green in rerun `34705507553`; Windows passed 1,019 tests but one isolated import-safety subprocess exceeded its ten-second test allowance under full load. Its finite test-only allowance is now 30 seconds; production deadlines are unchanged and another matrix is pending.
- Import-check commit `9381416ac20a7715b39837286b66913084bdef92` passed 1,020 Windows tests at 85.01% and 1,016 Ubuntu tests, but Ubuntu reported only 84.95%. The job was false-green because the workflow did not pass pytest-cov an explicit threshold. The subsequent fix enforces `--cov-fail-under=85` and adds meaningful platform-neutral pipeline evidence/error tests for coverage buffer; no threshold reduction or source omission is used.
- Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` passed Actions run `34706328867`: Windows 1,022 tests/one skip at 85.08%, Ubuntu 1,018 tests/five skips at 85.02%, and all install/static/compile/rule-sync steps.
- Initial Sprint 5 delivery commit `56743dc1c10cabe1df87c5eb9bd876fea68cce42` reached Actions run `35444105178`. Both operating systems passed install, Flake8, Ruff and strict mypy, then clean-host CPU tests exposed incomplete inert Qwen test-context injection; Windows also reproduced a scheduler-sensitive 20 ms deadline fixture. Test-only hotfix `5209eca01cd37445749a5af9ead06272c53df60e` closed both seams without changing production defaults. Enforced run `35444662362` passed every step. A later docs-only run exposed a separate 10 ms managed-client cleanup margin; commit `511e92141fe06f012746bfcadbf8f823d1c86875` stabilized only that fixture and pinned Linux to Ubuntu 24.04. Enforced run `35445799752` passed Windows 1,533 tests/one skip at 85.05% and Ubuntu 24.04 1,529 tests/five skips at 85.02%, with no Ubuntu migration annotation.
- A post-format local full-suite repeat was blocked at collection by Windows Smart App Control rejecting the unchanged CUDA Torch DLL; the formatting-only changes retained a focused 10-test pass. This host-policy event is separate from the earlier complete pass.
- Linux/H200 local-editor, Qwen, SAM, lifecycle and performance live evidence is not run.
- Physical multi-GPU inference is not run; current evidence covers validated topology rules and simulated dynamic scheduling only.
- External HTTPS modes, including OpenAI Embeddings and Images Edit, are contract-tested without a live remote deployment. Their provider-transport timeout does not include bounded off-loop local validation.
- Gemini image output and autonomous C01-C14 correction quality did not pass. The embedding/retrieval service is outside Sprint 4.
- The correction API has no built-in authentication and must remain behind an authenticated internal gateway. Direct use of the immutable SDXL adapter core bypasses the service ingress pixel budget; production callers must use the guarded service boundary.
- Generative candidates do not support a `pixel_exact` claim without separate exact evidence.

## Sprint 5 implementation checkpoint

Sprint 5 implementation is recorded in [N009](docs/note/N009-sprint5-recovery-planning.md), [N010](docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md), [N011](docs/note/N011-multi-format-editor-model-loading.md), the [implementation plan](tasks/IMPLEMENTATION_PLAN.md) and the blocking [configuration audit](tasks/SPRINT5_CONFIGURATION_AUDIT.md). Qwen remains the main VLM; the planner budget is exhausted at three calls and four of five Gemini image-edit calls were used. The trusted requirement ledger, pre-editor gate, shared call accounting, local-first artifact paths, explicit editor profiles, typed package preflight and private FLUX.2 native-mask adapter are implemented. Private Windows/RTX 5070 FLUX backend and two-request service microbatch evidence pass with complete teardown, but the WeeLLM license ambiguity prevents production enablement.

## Current state and handoff

- State: Sprint 1-4 are `DONE`; Sprint 5 and Sprint 6 are `TESTING`.
- **Current status:** Sprint 5 C06 closure completed with two rejected raw candidates and complete teardown. Sprint 6 component implementation, local/static/frontend gates and independent review are complete; Git delivery and CI observation are active, while corpus/benchmark/live embedding gates remain open.
- **What was already done:** Sprint 5 preserves the failed Qwen/planner/SDXL/Gemini evidence and call budgets. Sprint 6 implements immutable knowledge/import/store/audit, managed/external embedding boundaries, hybrid retrieval/index projection, frozen bundles, schema 0.6 correction binding, the curator API/service and the full SPA without enabling unavailable public capabilities.
- **What the next agent must do:** preserve the configuration audit, observe Windows/Ubuntu CI, then coordinate production corpus curation and quality/live certification. Real external provider, Linux/H200 and physical multi-GPU qualification remain Sprint 7 work.
- **What must not be repeated:** do not rerun C06 or spend the remaining Gemini image call automatically, fabricate or auto-approve corpus records, use draft data to improve metrics, enable unavailable routes, reacquire models, inspect secrets, represent Luna/private FLUX/CPU doubles as production or claim unmeasured hardware/product quality.

## Git delivery

Sprint 4 implementation commit `2004ee0bf420d644435d2520202840fb35a31962`, clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c`, import-check commit `9381416ac20a7715b39837286b66913084bdef92` and final release commit `afce027740763d68d9672816480311abcde92fbd` were pushed normally to `origin/main`. Runs [`34705053989`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34705053989), [`34705507553`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34705507553), [`34705819900`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34705819900) and final enforced run [`34706328867`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/34706328867) preserve the Sprint 4 history. Sprint 5 implementation commit `56743dc1c10cabe1df87c5eb9bd876fea68cce42`, clean-host hotfix `5209eca01cd37445749a5af9ead06272c53df60e` and runner/timing stabilization `511e92141fe06f012746bfcadbf8f823d1c86875` were also pushed normally. Runs [`35444105178`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35444105178), [`35444662362`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35444662362), [`35444996563`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35444996563) and final passing run [`35445799752`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35445799752) retain the remediation evidence.
