# Sprint 5 Test Report

Date: 2026-09-19. Status: `TESTING`; implementation and bounded Windows evidence pass, while the reviewed end-to-end quality gate and production FLUX license gate remain open.

## Scope and environment

This report covers the Sprint 5 trusted requirement ledger, Qwen-first planning with bounded Gemini fallback, shared Gemini call accounting, pre-editor authority gate, local-first artifact paths, explicit editor configuration, FLUX.2 Klein native-mask private adapter, typed editor package preflight, managed RAM/VRAM admission, OpenAI Embeddings and Images Edit transports, concurrency and lifecycle behavior. It does not certify every FLUX.2/Qwen Image variant, any live external OpenAI-compatible provider, Linux/H200 live inference, physical multi-GPU execution or an accepted automatic correction.

- Windows 11, Python 3.12.10 and the project-owned `.venv`.
- NVIDIA GeForce RTX 5070 Laptop GPU, 8,151 MiB board memory, driver 616.92.
- Torch 2.14.0+cu130, Transformers 5.17.0, Diffusers 0.40.0, Accelerate 1.15.0, Google GenAI 2.23.0, GGUF 0.19.0 and private-evaluation WeeLLM 0.1.0 at the pinned source revision.
- All model, cache, temporary and run artifacts stayed under the project root. Credential contents were not inspected or recorded.

## Test execution

| Category | Exact command or scope | Outcome | Evidence and limitations |
|---|---|---|---|
| CPU unit/integration | `.venv\Scripts\python.exe -m pytest -q --cov=image_correction --cov-report=term-missing --cov-fail-under=85` | passed: 1,530; skipped: 4; coverage: 85.09% | Branch-aware threshold remained 85% through `pyproject.toml`; no source module was omitted. Windows skips cover unavailable symlink creation and non-portable POSIX mode checks. |
| Static/type/package | Ruff check and format, Flake8, strict mypy, compileall, `pip check`, `git diff --check` | passed | Strict mypy checked 80 source files; project environment reports no broken requirements. |
| Configuration audit | Persisted S5-09/S5-13/S5-14 table plus independent read-only review | passed | No residual audited runtime hardcode, ignored setting or unclassified material literal. A new operational value without a table row and non-default/failure test reopens the gate. |
| Semantic/deadline repair | Focused requirement-ledger/planner/provider tests and independent adversarial review | passed | Provider bindings cannot absorb unrelated content or duplicate one cue; queue, provider work, retry and fallback respect the work cutoff while cleanup retains a bounded reserve. |
| Managed resource envelope | Injected Windows/Linux host probes, bounded NVIDIA subprocesses, aggregate worker admission, exact boundaries and cleanup failures | passed, CPU evidence | Option A fails below configured minima; above-one fractions normalize to 1.0 with warning evidence; effective budgets propagate before artifact/backend construction. Physical probes remain `not_run`. |
| OpenAI Embeddings/Images Edit | Sync/async schemas, hostile collections/responses, ambient SDK isolation, overlap, overload, timeout/cancellation/close ownership and response bounds | passed, contract evidence | Focused resource/OpenAI safety suite passes 138 cases. No external endpoint or real credential was used; the configured deadline is a provider-transport wait bound, not total validation wall time. |
| Independent adversarial QA | Changed branch/contract/state matrix beyond developer fixtures | passed | No P0-P2 runtime finding remains after repair. Residual provider, hardware, performance, security-load and quality claims stay `not_run`. |
| Sprint 5 delivery CI | Actions runs `35444105178` and `35444662362`, Windows and Ubuntu | passed after test-only remediation | The first run exposed incomplete inert-context injection and a scheduler-sensitive 20 ms test deadline after static/type gates passed. Hotfix `5209eca01cd37445749a5af9ead06272c53df60e` changed no production default. The enforced rerun passed every step: Windows 1,533 passed/one skipped at 85.05%; Ubuntu 1,529 passed/five skipped at 85.02%. |
| S5-16 CI stabilization | Actions runs `35444996563` and `35445799752`, focused repetition and explicit runner review | passed | The diagnostic run's Windows job passed 1,532 tests before a separate managed-Qwen fixture exhausted a 10 ms client-close margin. Test-only margins now preserve 210 ms for immediate client close, pass 20 consecutive focused runs and change no runtime default. The enforced rerun passed Windows 1,533/one skip at 85.05% and Ubuntu 24.04 1,529/five skips at 85.02%; the migration annotation was absent. |
| FLUX backend GPU live | Five-case private qualification: full, partial, empty and two compatible batch members | passed, private only | `runs/sprint5-flux-private-v13/flux2-private-qualification.json`, SHA-256 `a08803a3b637c4f41739fbb1b23641e44b2cb924b3aa80e78fb4c91d17cce2c4`. |
| FLUX service GPU live | Two independent callers through the actual managed editor service | passed, private only | `runs/sprint5-flux-service-concurrency-v2/flux2-private-service-concurrency.json`, SHA-256 `c9428c5cc8b658b478e76e3cdac115b83f92e64b1ff098bb73718a45ef332fe9`. |
| Gemini image live | Earlier diagnostic/overlapping A/B plus one separately authorized C06 call | passed transport/candidate production; C06 acceptance failed | Four of five allowed image calls are used. The C06 raw output was visually natural and semantically close, but its 1264x843 canvas violated the mandatory 1536x1024 contract. No automatic retry occurred. |
| Qwen requirement live | Structured-ledger case | failed safely | Contradictory/repetitive truncated audit returned `needs_review`; no SAM/editor started and resources returned. |
| C06 reviewed real-edit closure | Qwen normal/repair, final Flash-Lite planner attempt, SDXL first, then one separately authorized Gemini image call | not passed | Planner usage is 3/3. SDXL retained the exact canvas but replaced the house, mountains and composition; Gemini preserved the scene naturally but returned the wrong canvas. Both raw candidates and provenance were retained without source-pixel reinsertion. |
| Reviewed end-to-end quality | Automatic edit through final result gate | not passed | No reviewed real edit satisfies both automated verification and human naturalness/preservation criteria. Sprint 5 remains `TESTING`; thresholds were not lowered. |
| Linux/H200 and physical multi-GPU live | Target hardware execution | not run | Current Windows single-GPU evidence cannot certify these environments. |

## FLUX resource and concurrency measurements

- Explicit profile: 6 GiB total VRAM budget, 1 GiB reserve, 16 GiB process-tree RAM limit, prefetch disabled and cache-to-RAM disabled.
- Backend report: peak board use 4,868 MiB; peak process-tree RSS 15,450,628,096 bytes; five cases; compatible two-item backend batch observed; every transient child reaped; resource return true.
- Service report: two independent caller intervals overlap; scheduler admitted/completed 2/2 with zero rejection; one two-item batch observed; both raw candidates retained; service closed; worker count after shutdown zero; model residency false; resource return true.
- Post-run observation: no project Python/llama worker remained and board use returned to 0 MiB.
- Empty/partial candidates change unmasked pixels. The results do not claim `pixel_exact` preservation or production quality.

## Configuration and package evidence

- Active Gemini/local editor profiles declare every field explicitly; no editor is selected when its section is absent.
- External editor backend identity is request/capability-bound and external profiles cannot claim local artifacts or execution settings.
- Non-default/failure tests cover readiness timing, CPU workers, shutdown bounds, Gemini image limits, prompt limits, request seed, FLUX VRAM/RAM/prefetch controls and explicit qualification prompt input.
- Managed profiles expose physical RAM/VRAM minima, maximum fractions and probe timeout; aggregate host memory and smallest selected-device VRAM are derived before construction. Ambiguous CUDA visibility remapping fails closed until an explicit physical/logical mapping exists.
- Embeddings and Images Edit profiles explicitly bind protocol revision, route, endpoint, model, credential path, limits, concurrency, provider-transport timeout and capability evidence. Ambient OpenAI SDK configuration and unsupported extension fields fail closed.
- The package registry distinguishes family, variant, task, layout, format, quantization and key convention. Only the exact pinned FLUX.2 Klein 4B distilled native-mask GGUF package binds a private adapter. Other registered FLUX.2/Qwen Image combinations return `unsupported`.
- Complete Diffusers and architecture-component layouts have CPU contract/preflight evidence; additional real adapters and large artifacts were not acquired or qualified.

## Open blockers and scoped conclusion

- WeeLLM's pinned repository revision lacks license text, so private FLUX evidence cannot enable or redistribute a production capability.
- Qwen3.5-2B remains the primary VLM but did not satisfy the trusted mandatory ledger on the live structured case.
- No reviewed automatic edit has passed the complete correction, preservation and result gate. Sprint 5 therefore remains `TESTING`, not `DONE`.
- The pre-registered C06 attempt is negative evidence, not a release pass: SDXL passed deterministic canvas checks but failed human semantic preservation; Gemini passed the visual naturalness review but failed the mandatory canvas check. Planner allowance is exhausted and one image-edit call remains unused.
- Gemini geometry/text fidelity and FLUX unmasked-pixel preservation remain insufficient for a `pixel_exact` claim.
- Linux/H200, physical multi-GPU, external live endpoints and production load/security/SLA tests remain not run. Container GPU visibility remapping is intentionally unsupported until explicit identity mapping exists.

## Handoff

- **Current status:** Configuration, semantic/deadline, package, managed resource, external protocol, CPU coverage, independent adversarial QA and private FLUX service-concurrency gates pass; product-quality and production-license gates remain open.
- **What was already done:** Runtime mappings, local-first acquisition, exact GGUF key bridge, private live backend/service qualification, resource/protocol hardening, post-repair full CPU verification and independent review.
- **What the next agent must do:** Preserve the audit and call budgets, then obtain one reviewed accepted end-to-end result or explicitly revise the Sprint criterion.
- **What must not be repeated:** Do not bypass stale-report hashes, spend remaining Gemini calls without a declared case, represent private FLUX/Luna as production, reacquire verified models or infer Linux/multi-GPU/pixel-exact evidence.
