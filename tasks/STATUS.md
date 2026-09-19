# Implementation Status

At handoff: Sprint 1 Foundation, Sprint 2 Qwen Vision Audit, Sprint 3 SAM 3 Segmentation and the bounded Sprint 4 editor/correction release are delivered. Sprint 5 remains `TESTING` because the reviewed C06 attempt produced no candidate that passed both deterministic and human quality gates. Sprint 6 Production Knowledge and Retrieval is also `TESTING`: its contracts, immutable store, managed/external embedding boundaries, hybrid retrieval, frozen bundles, knowledge API, curator SPA and correction bindings are implemented, while the reviewed 300–800-record corpus, retrieval benchmark and live embedding certification remain open. WeeLLM/FLUX is explicitly development-only rather than a production or Sprint 6 release capability.

| Milestone | Current status | Evidence required from implementation |
|---|---|---|
| M0: Clarification, inspection and environment | done | Repository/research/plan plus isolated Python 3.12 `.venv`, project-local cache/temp/wheelhouse and verified foundation dependency lock. |
| M1: Contracts/configuration/scheduler | done | Real typed contracts, safe parsers, reference/capability gates, artifact ownership, path/secret/resource controls, service API/state/queue and 145-pass CPU suite at 87.83% coverage. |
| M2: Qwen local | done | Local/external client, AuditPlan, manifests/bootstrap, Windows/Linux runtime paths, lifecycle, CPU/static suite, independent QA, Windows/RTX 5070 live gates and Git delivery are complete. Extended planner quality failed and CI/Linux live evidence remain explicit external gaps. |
| M3: SAM 3 Transformers | done | Contracts/runtime/services/concurrency/transient lifecycle, documentation, independent review, Windows live gates, Git delivery and Windows/Ubuntu CPU CI are complete. |
| M4: Gemini and local editing | done_with_external_limit | Both real adapters are implemented; SDXL live passes while Gemini's two logical calls failed without candidates and did not capture provider status or SDK-internal retry attempts. |
| M5: End-to-end multi-domain flow | done_with_quality_limit | Production composition/API and CPU edit path pass; real C01-C14 planner flow truthfully stops at no-op/review because no edit plan passed the semantic gate. |
| M6: Acceptance and delivery | done | Local acceptance, independent review, manifest/staging audit, Git delivery and explicitly enforced Windows/Ubuntu CI pass. |
| M7: Sprint 5 planner/editor recovery | testing | Core implementation, local-first paths and bounded live evidence exist. The FLUX GGUF key-map defect is fixed, private native-mask/microbatch and independent service-request qualification pass, and typed multi-format package preflight is CPU-verified; one reviewed end-to-end edit remains active. |
| M8: Sprint 5 configuration audit | done | Runtime choices are traced through validated schema, explicit profiles and non-default override/failure tests. Queue wait, startup, provider work, retry/fallback suppression and cleanup now share the configured admitted deadline. Any new unclassified runtime literal reopens this gate. |
| M9: Managed resource envelope and external OpenAI protocols | done_with_external_limit | S5-13/S5-14 are implemented, configuration-audited and CPU-reviewed. Option A fails below configured minima; external protocol adapters are bounded and concurrent. Physical probes and live remote providers remain `not_run`. |
| M10: Independent adversarial QA | done_with_external_limit | S5-15 systematically explored every changed contract/state surface beyond developer examples. All reproduced P0-P2 findings were repaired; live provider/hardware/performance/quality claims remain separate. |
| M11: Sprint 6 knowledge platform | testing | Versioned knowledge/store/API, rights/provenance, managed/external embedding core, hybrid retrieval, frozen bundles, curator SPA and correction bindings pass CPU/contract checks. The active reviewed corpus, quality benchmark and live managed/external embedding evidence remain release blockers. |

## 2026-09-19 Sprint 6 implementation start

- The user approved the complete Sprint 5 closure and Sprint 6 plan. Independent Sprint 6 work may proceed while the pre-registered C06 quality gate remains `TESTING`.
- FLUX/WeeLLM is a private development backend only. Its license-file/preservation limits remain documented but do not block Sprint 6; future production diffusion, VLM and embedding deployments are expected to use compatible external services such as SGLang or vLLM-Omni.
- Sprint 5 closure uses Qwen first, explicit SDXL first and at most one separately accounted Gemini image call if the SDXL candidate fails. `pixel_exact` remains unsupported and no threshold may be weakened after output review.
- Sprint 6 targets 300-800 source-bound records across controlled Vietnamese-uniform and Hanoi-landmark domains, managed Qwen3-Embedding-0.6B plus external OpenAI-compatible embeddings, exact hybrid retrieval, immutable bundles, schema 0.6 compatibility and a React/TypeScript/Vite curator SPA.
- Runtime work is blocked until its task brief copies the Sprint 6 Configuration impact. Every handoff requires the row-by-row audit and non-default/failure evidence.
- Linux/H200, physical multi-GPU, public authentication, live external providers and production SLA remain Sprint 7 evidence gates.

## 2026-09-19 Sprint 5 closure result and Sprint 6 test checkpoint

- The pre-registered C06 run completed without weakening its gates. Qwen normal and repair outputs failed schema validation, and the final allowed Flash-Lite planner call returned a redacted provider failure. The planner ledger is now 3/3.
- The configured SDXL candidate retained the 1536x1024 canvas but materially replaced the house, mountains and composition, so human semantic preservation failed. One separately authorized zero-retry Gemini image call produced a natural scene-preserving twilight candidate but changed the canvas to 1264x843, so deterministic verification failed. Both raw candidates remain unmodified under ignored run storage, every owned resource was released and Sprint 5 stays `TESTING`. Image-call usage is 4/5; the last allowance is not automatically spendable.
- Sprint 6 now implements ten immutable knowledge record kinds, secure JSONL/asset-bundle validation, a project-local SQLite WAL store, rights/provenance/applicability gates, managed Qwen embedding artifacts/backend/scheduler, external OpenAI-compatible embedding transport, atomic FTS5/exact-cosine snapshots, frozen reference bundles, schema 0.6 evidence identities, a bounded `knowledge-v1` API, a loopback store-backed service command and the React curator SPA.
- Public index/retrieval/bundle, asset-region and conflict mutations remain disabled in checked-in runtime configuration until their durable production composition and data gates are present; the API fails closed instead of returning success-shaped mocks. The store/review/audit curator surface is runnable now.
- Frontend validation passes TypeScript, ESLint, 40 Vitest tests, production build and five Playwright workflows on system Chrome, including the mocked import-to-freeze path. These routes are deterministic browser contract evidence, not a live Python/API cross-stack qualification.
- The final local Python gate passes 1,784 tests with seven expected Windows platform skips at 85.10% branch-aware coverage. Flake8, Ruff check/format, strict mypy across 94 source files, compileall, `pip check`, synchronized rules and `git diff --check` pass. Independent final review reports no remaining P0/P1/P2 after admission-scheduled embedding deadlines and blocking physical lifecycle ownership were verified.
- Sprint 6 implementation commit `d48e83f6dc17ab98ca0ec08551ec44e681072edd` was pushed normally. Actions run `35456012659` passed all four jobs but is treated as false-green evidence: Ubuntu printed a pytest-cov threshold failure at 84.99% after 1,780 tests/five skips, yet pytest-cov 7.1.0 returned zero and the workflow continued. Coverage-enforcement commit `c8f68106ca2112995cfe8be1c06f6e2de356a461` made the independent gate authoritative; run `35456504075` passed Windows Python and both frontend jobs and reached 85.06% on Ubuntu before one timing-based Gemini overlap assertion failed. Barrier hotfix `bd4c966ac23c8339ecf50867eda05540df599d73` then passed all four jobs in run `35457184807`: Ubuntu 1,786/five skips/85.06%, Windows 1,790/one skip/85.11%, and both frontends 40 Vitest/five Playwright. Static, type, compile and synchronized-rule gates passed with no Node 20 or Ubuntu migration annotation. Code/CI delivery is accepted while the Sprint 6 corpus, quality and live-provider gates remain open.
- No pilot record is marked production-active. The 300–800 source-bound corpus and Vietnamese/English retrieval benchmark cannot be truthfully completed without curator review and remain Sprint 6 release gates. No managed embedding checkpoint/GPU or external embedding endpoint was invoked during CPU implementation.

## 2026-09-19 continuation checkpoint

- Sprint 5 resumed after the usage interruption without restarting completed work.
- The provider-ledger P1 now requires one binding per recognized semantic cue and rejects bindings that absorb unrelated content around that cue. Direct and planner-service regressions cover mixed spans, duplicate event cues and `red cat carrying a sword`; valid `exactly two tails` and `no hat` spans remain accepted. The focused semantic suite passes 39 tests and independent QA reports no remaining P0/P1 finding.
- S5-12 now reserves cleanup time inside one admitted absolute deadline, bounds queue acquisition and provider work by the work cutoff, suppresses retry/fallback after that cutoff, and maps managed startup failures into redacted review evidence. Independent QA reports the deadline/cancellation findings closed.
- Added S5-13/S5-14 planning for a reusable managed-service resource envelope and separate OpenAI-compatible Chat Completions, Embeddings and Images Edit transports. Defaults proposed by the user are 1 GiB physical VRAM, 4 GiB physical RAM and an 85% total-capacity ceiling, all configurable in profiles.
- Host capacity or a requested budget below the configured minimum fails before model loading. Above-ceiling requested budgets clamp downward with structured warning evidence. The user approved this fail-closed option A on 2026-09-19.
- The user further clarified that a configured maximum RAM/VRAM fraction above 1.0 must warn and normalize to 1.0 (100%) rather than fail. Non-positive/non-finite fractions remain invalid, and insufficient detected or currently available capacity still stops startup.
- S5-13 and S5-14 task briefs copy the required configuration impact before runtime edits. Their separated resource/protocol implementations are now centrally integrated and reconciled in the authoritative configuration audit.
- User-required production QA is systematic rather than limited to a fixed example list: it inspects every changed branch/contract/state transition across boundary/property, malformed/fuzz-like, provider incompatibility, concurrency/race/cancellation, lifecycle, resource exhaustion, platform and security failure categories. Multiple accepted requests must show execution overlap or truthful unsupported capacity; a sequential queue does not pass. Residual untestable risks remain explicit.
- No cloud/provider call, model load, GPU work, credential access or dependency installation occurred during S5-13/S5-15 CPU implementation and review.
- S5-13 managed editor admission is pre-construction, aggregate-host-aware, per-device and fail-closed; above-one fractions normalize with explicit evidence; effective FLUX budgets reach the backend and RSS watchdog. S5-14 adds strict concurrent OpenAI Embeddings and Images Edit transports with ambient-SDK isolation, lifecycle-owned validation and bounded transport wait. Physical Windows/Linux GPU discovery and real providers remain later live validation, not CPU evidence.
- Independent S5-15 QA expanded beyond the authored fixture matrix, reproduced and closed resource arithmetic/probe cleanup/GPU identity plus hostile collection/response/timeout/cancellation/credential lifecycle defects, and found no remaining P0-P2 runtime defect.
- The current local CPU release command passes 1,530 tests with four expected Windows platform skips at 85.09% branch-aware coverage. Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass.
- Initial Sprint 5 delivery commit `56743dc1c10cabe1df87c5eb9bd876fea68cce42` was pushed normally. Actions run `35444105178` passed install, Flake8, Ruff and strict mypy on both operating systems, then exposed clean-host test defects: three runtime-composition tests accidentally constructed the managed Qwen pool from absent/platform-specific model paths, and one 20 ms test-only deadline raced under Windows load. Hotfix commit `5209eca01cd37445749a5af9ead06272c53df60e` injects both inert Qwen contexts and gives the isolated outer-deadline fixture a finite 0.5-second bound without changing production defaults. Enforced Actions run `35444662362` passed every Windows and Ubuntu step: Windows passed 1,533 tests/one skip at 85.05%; Ubuntu passed 1,529 tests/five skips at 85.02%.
- Documentation-evidence commit `49091186adbe24ee5e071450a9fe8beb11ed663f` triggered run `35444996563`. Ubuntu passed every step. Windows passed install/static/type gates and 1,532 tests, then the separate managed-Qwen absolute-deadline regression exhausted its 10 ms client-cleanup scheduler margin before the immediate fake transport close. S5-16 is active as a test-only stabilization; runtime defaults remain unchanged.
- The user requested removal of the announced `ubuntu-latest` migration warning. Official GitHub guidance confirms the alias begins moving to Ubuntu 26.04 on 2026-10-19 and supports pinning `ubuntu-24.04`; N013 records the decision and passing validation.
- S5-16 passes the managed-deadline regression 20 consecutive local times, the complete 1,530-test local suite at 85.09%, workflow parsing, Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check`. Commit `511e92141fe06f012746bfcadbf8f823d1c86875` passed enforced run `35445799752`: Windows 1,533 tests/one skip at 85.05%, Ubuntu 24.04 1,529 tests/five skips at 85.02%, and no migration annotation. Runtime source and production defaults are unchanged.

Documentation packaging status is reported separately in [HANDOFF_STATUS.md](../HANDOFF_STATUS.md). Do not change an implementation row to done because Markdown exists.

Each update must include status, date, changed files, actual evidence and blockers. Use clear states such as not_started, in_progress, blocked, failed or done, with separate test categories. Continue clear independent work when credentials/hardware are missing, but do not mark the blocked live test as completed.

## 2026-09-13 Sprint 5 planning update

- The user clarified that the supplied Gemini key is associated with paid usage. Free-tier availability is not the explanation for the Sprint 4 failures.
- Exact installed-source inspection found a real adapter defect: Google GenAI 2.23.0 Interactions raises a NextGen compatibility `APIError` that is distinct from the public error class currently caught by the adapter. Both historical provider failures therefore collapsed into `gemini_request_failed` and their status cannot be recovered from the redacted report.
- The installed NextGen retry bridge also translates `HttpRetryOptions(attempts=1)` to one retry. The Sprint 4 report counted logical adapter calls, not transport attempts, so zero retry is not established. No secret was read and no cloud call occurred during this diagnosis.
- The user approved a five-logical-call Gemini image-edit ceiling, retained Qwen3.5-2B as the main VLM, permitted sparse `gemini-3.1-flash-lite` fallback planning through the same credential, retained Luna as evaluation-only simulation and expanded Sprint 5 planning to WeeLLM/FLUX.2 Klein 4B.
- Official Google documentation confirms Flash-Lite accepts image input and returns structured text/JSON but cannot edit images. Rate limits are project-scoped, so its separate logical budget must share the durable Gemini accounting ledger with the image editor.
- Exact WeeLLM revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` implements real FLUX.2 layer streaming. Its approximately 2 GB VRAM/61-second figure is upstream self-report without tests or CI; unsupported `mask_image`/`strength` kwargs are silently filtered, runtime downloads are not project-local by default, deterministic lifecycle/concurrency/multi-GPU behavior is absent, and the repository has no license text despite MIT metadata.
- The user approved at most three Gemini planner fallback calls in addition to the five image-edit calls. Both ceilings use one crash-safe provider ledger; each admitted planner case receives at most one fallback call and no automatic retry.
- The user selected the GGUF FLUX Q4_K_M plus Qwen3-4B Q5_K_M profile and made FLUX.2 native-mask the primary local backend direction. SDXL remains available only through an explicit editor-service backend setting and is not a silent fallback.
- Sprint 5 therefore requires an audited native-inpaint extension around the exact supported Diffusers capability because inspected WeeLLM does not expose mask/strength. A semantic or concurrency failure blocks that workstream rather than relabeling instruction-only editing as native inpainting. See N009, N010 and the detailed implementation plan.
- Product decisions are complete. Implementation, installation, model acquisition, secret access, cloud calls and GPU execution still await an explicit user command.
- No code, dependency, model, secret or provider call was performed during this planning update.

## 2026-09-13 Sprint 5 implementation start

- The user explicitly authorized implementation of the approved Sprint 5 plan and requested PM-led team execution under all repository rules.
- State moved from `PLANNING` to `IMPLEMENTING`. Work is split into bounded Gemini/planner, FLUX native-mask, service/configuration QA and PM integration/review tracks with concise handoffs.
- The five Gemini image-edit and three Flash-Lite planner ceilings remain hard maximums, not targets. No cloud call occurs before the transport-retry/accounting repair and a diagnostic-first gate.
- The selected FLUX GGUF artifacts remain acquisition-gated by exact revision, size, hash, license, project-local storage and offline-runtime validation. Existing Qwen, SAM and SDXL artifacts must not be reacquired.

## 2026-09-13 Sprint 5 implementation and live checkpoint

- Implemented a source-bound trusted requirement ledger for natural language, tags, JSON and XML; Qwen-first bounded planning; sparse `gemini-3.1-flash-lite` fallback; immutable audit-ID reconciliation; and a reviewed pre-editor authority gate. Incomplete evidence returns review before SAM or editor construction.
- Implemented one project-local SQLite WAL accounting boundary with hard ceilings of five Gemini image-edit calls and three planner calls. Reservations, transport claims and settlement are atomic; ambiguous crashes remain charged and no request payload, credential or provider body is stored.
- Repaired the Gemini SDK error/retry boundary and removed an undocumented image response field. One diagnostic and one overlapping two-call A/B completed successfully, retaining three candidates and closing clients. The candidates changed 1024x1536 input geometry to 843x1264 and contained imperfect tiny badge text, so same-size, text fidelity and `pixel_exact` remain unqualified. Two image-edit calls remain.
- Implemented configurable project-local destinations for Qwen, SAM3, SDXL and all three FLUX artifact groups. Exact local allowlists are verified or atomically adopted first. Missing sets download only under explicit bootstrap policy; non-empty invalid destinations fail without overwrite. External services remain path-free.
- Acquired only the exact selected FLUX components, Q4_K_M transformer and Qwen3-4B Q5_K_M text encoder and verified them offline. Installed pinned WeeLLM/gguf dependencies only in `.venv`; the missing upstream license text keeps normal service capability disabled.
- Implemented a direct Diffusers `Flux2KleinInpaintPipeline` adapter behind the provider-neutral editor interface plus a private subprocess qualification harness. Initial probes failed because pinned WeeLLM mapped two BFL timestep weights to FLUX.1 `time_text_embed` instead of Diffusers FLUX.2 `time_guidance_embed`; those parameters remained on `meta`. The version-bound alias bridge now requires exact 169-key coverage. The final explicit-prompt 512x512 run passed coherent full/partial/empty cases and a true two-item batch under explicit 6 GiB total VRAM, 1 GiB reserve and 16 GiB process-tree RAM budgets. It sampled 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS, reaped every child and returned VRAM to 0 MiB. A fresh private service run later admitted two independent requests at the same monotonic instant, executed them as one compatible two-item batch, retained both raw candidates, closed the service, reaped its worker and returned VRAM to 0 MiB. Pixel-exact preservation and production capability remain unqualified.
- Implemented the user-confirmed S5-05C typed registry/preflight for complete Diffusers snapshots and explicit Hugging Face/ComfyUI-style safetensors/GGUF components. Family, variant, task, layout, format, quantization and key convention are independent identities; companion closure and registered key/shape metadata fail closed. Only the exact manifest-bound FLUX.2 Klein adapter is implemented and private-qualified; unimplemented FLUX.2/Qwen Image combinations remain `unsupported` with no adapter.
- A structured prompt bypassed planner cost and reached the live Qwen audit. Qwen marked a dark cap as satisfying `bright red cap`, contradicted itself in coverage notes and repeated until truncated. The gate returned `needs_review`, retained the complete ledger, started no SAM/editor work and released the Qwen process/GPU. No additional Gemini planner call was spent; the ledger remains one of three planner calls used.
- Current local evidence passes 1,530 tests with four expected Windows platform skips and 85.09% branch-aware coverage. Repository-wide Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass. Enforced Actions run `35445799752` passes the S5-16 timing and explicit Ubuntu 24.04 revision. See [the Sprint 5 test report](../tests/SPRINT5_TEST_REPORT.md).

## 2026-09-13 blocking configuration-audit gate

- The user requested a stronger anti-hardcode rule after identifying hidden editor resource choices. Synchronized AGENTS.md/CLAUDE.md release 0.14 now requires `Configuration impact` in every runtime task brief and a row-by-row `Configuration audit` table in every handoff.
- The non-negotiable gate is the first rule section and uses a visible stop notice; the task template repeats it, the delivery checklist blocks commit, and Windows/Ubuntu CI verifies rule synchronization plus the required gate/template headings.
- Each changed operational value must be traceable through validated schema, an explicit example/profile and a non-default override or failure test. Retained literals must be classified as protocol-, artifact-, safety- or test-bound; unclassified literals and ignored configured fields block release.
- S5-09 inventoried model/package identity, provider/endpoints, devices, RAM/VRAM, concurrency/batching, image/inference settings, timeouts and lifecycle. The Qwen work/cleanup deadline repair, its queue/retry/fallback regressions and independent re-review close the last timeout/lifecycle row.
- The completed audit table is persisted in [SPRINT5_CONFIGURATION_AUDIT.md](SPRINT5_CONFIGURATION_AUDIT.md). It removes implicit editor selection, makes active profiles complete, binds external backend identity to capabilities and records non-default/failure evidence. Any later runtime change without a matching table row and non-default/failure test reopens M8.

## 2026-09-12 Sprint 4 planning update

- Proposed a broader Sprint 4 that combines Gemini, one real local native-mask editor, capability gates, deterministic and visual verification, result gating, concurrent managed/external service behavior and a one-round correction flow from a reviewed frozen plan.
- Recommended SDXL Inpainting 0.1 as the first managed-local 8 GB candidate, while retaining a provider-neutral external editor contract. This is a proposal, not an approved checkpoint or live capability.
- Recorded four implementation gates: local editor selection, local acquisition/RTX authorization, bounded free-tier Gemini authorization and reviewed-plan versus stronger-planner scope.
- Added usage-aware PM operation: small bounded low-risk work is handled directly; agents are reserved for materially useful specialization, independent QA or parallel execution.
- Evidence: repository/code/contract inspection and current official-documentation research recorded in N008. No dependency install, model download, secret access, provider call, image edit, GPU run or implementation code change occurred.
- User follow-up approved SDXL Inpainting 0.1 as a concurrent service baseline, future-proof editor adapters, project-local acquisition/RTX testing and an expanded C01-C14 full-flow matrix. A GPT-5.6 Luna Codex subagent may simulate the VLM when Qwen is ineffective; its artifacts must remain labeled non-production replay evidence.
- Current official documentation confirms Flash Lite Image supports 1K editing at a lower listed price than Flash Image, and confirms GPT-5.6 Luna accepts image input. No provider/model call occurred. Gemini model wording and the proposed six-call ceiling remain open before implementation.
- The user confirmed Flash Lite Image as the default, disabled Flash Image without separate authorization and approved a hard six-call Gemini limit with no automatic retries. Sprint 4 moved to `IMPLEMENTING`; M4 and the scoped M5 slice are now `in_progress`.
- Exact editor dependencies now resolve in the shared `.venv`; `pip check` passes and the Windows CUDA closure is recorded separately. The exact 18-file SDXL snapshot was anonymously acquired and hash-verified under the project root without loading a model or allocating VRAM.
- Editor/compiler contracts, real Gemini and SDXL adapters, concurrent managed/external local service, deterministic/visual verification, result gate and reviewed one-round pipeline/replay are implemented. Focused CPU gates pass; live editor, Qwen-first C01-C14, conditional Luna, full-suite/review/CI and delivery gates remain active.
- The exact SDXL runtime and a two-request managed-service micro-batch passed on Windows/RTX 5070 with transient child reaping and board memory return to zero. Visible face changes keep naturalness and pixel-exact preservation unqualified.
- Qwen-first C01-C14 and two Luna passes produced no semantically complete edit plan. PM-approved C08/C09 safe flows terminated no-op/review without editor execution. The minimum two-logical-call Gemini A/B run overlapped but returned no candidates; it made no further application call, while SDK-internal retry attempts were not observed, and it cannot mint capability evidence.
- All offline/self-hosted GPU services must use every explicitly selected compatible GPU. Qwen supports replicated or backend-sharded topology; SAM/editor configurations require one worker per selected GPU and enough admission to use them. CPU multi-worker tests do not certify physical multi-GPU inference.
- Full functional tests pass: 1018 passed, 3 platform skips and 85.03% branch-aware coverage. The threshold remained 85 with no coverage omit rule. Ruff check/format, Flake8, strict mypy across 61 source modules, compileall and `pip check` pass.
- Independent release review found no P0/P1 blocker after bounded concurrency, ownership, replay/provenance and verification repairs. The final formatting-only changes retained a focused 10-test pass. A subsequent full local repeat was blocked during collection by Windows Smart App Control rejecting the unchanged CUDA Torch DLL; clean CPU CI remains the final cross-platform gate.
- Sprint 4 implementation commit `2004ee0bf420d644435d2520202840fb35a31962` was pushed normally. Actions run `34705053989` passed install/lint/mypy on Windows and Ubuntu, then exposed three test-fixture defects: ignored-image dependence, an inadequate one-second process cold-start allowance and a Windows-only fake virtualenv layout. The clean-fixture/cross-platform repairs pass 32 focused tests locally; a fresh matrix rerun is pending.
- Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made every Ubuntu step green in run `34705507553`. Windows passed 1,019 tests but one isolated import-safety subprocess exceeded its test-only ten-second allowance under full load. That bounded harness allowance is now 30 seconds; production deadlines are unchanged and another matrix is pending.
- Import-check commit `9381416ac20a7715b39837286b66913084bdef92` produced 1,020 Windows passes/one skip at 85.01% and 1,016 Ubuntu passes/five skips. Ubuntu reported 84.95%, revealing that pytest-cov did not enforce the configured report threshold without an explicit CLI option. CI now passes `--cov-fail-under=85`; two meaningful platform-neutral pipeline regression groups add coverage buffer instead of lowering or omitting the gate. Fresh enforced CI remains pending.
- Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` was pushed normally. Actions run `34706328867` passed every step: Windows 1,022 tests/one skip at 85.08%, Ubuntu 1,018 tests/five skips at 85.02%, plus install, Flake8, Ruff, strict mypy, compileall and rule synchronization. Sprint 4 and M6 moved to `DONE`.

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

## 2026-09-11 Sprint 2 implementation start

- User approved the recommended non-MTP Unsloth `UD-Q2_K_XL` plus F16 projector direction, project-local pinned llama.cpp CUDA runtime, controlled downloads and bounded RTX 5070 live smoke.
- Project state moved from `PLANNING` to `IMPLEMENTING`. Exact revisions/hashes and runtime compatibility remain verification gates rather than assumed facts.
- Active work is split across AuditPlan contracts, artifact/bootstrap/configuration, client/prompt/service lifecycle, integration QA and documentation.

## 2026-09-11 Sprint 2 implementation checkpoint

- Implemented strict AuditPlan/context validation, deterministic V06 rendering, bounded OpenAI transport, external HTTPS service mode, raw-response ownership, llama.cpp lifecycle and explicit bootstrap/live-smoke commands.
- Pinned and verified the approved Qwen pair plus official llama.cpp b10883. Windows uses release manifests; Linux has a same-commit project-local CUDA source-build path. Windows/Ubuntu CPU CI is configured with commit-pinned actions.
- Final Windows full-GPU fox/car image-dependence and minimal no-op AuditPlan smokes passed. Sampled peak board use was about 2.33 GiB; both teardowns returned observed use to zero and left no server process.
- CPU gate after QA repairs: 305 passed, 2 platform skips, 85.01% coverage; Ruff check/format, strict mypy, Flake8 and compileall pass. Linux/H200 live, SAM, embeddings and editors remain not run/not started.
- State moved through `REVIEWING` to `READY TO RELEASE` after independent diff/QA review and final local validation; normal commit and push are next.
- Extended Qwen quality did not meet the production planner gate: negation/missing-object coverage was omitted, multi-obligation prompts were collapsed and one missing-object response looped to truncation. The implementation fails closed and cleans up; the next architecture/model-quality decision remains open.
- Independent final QA passed the CPU/static gates and identified prompt-hash freshness as the last live-evidence blocker. The final tracked V06 template was rerun successfully on the RTX 5070 with both template hashes recorded; teardown returned observed board GPU use to 0 MiB and left no server process. Git delivery remains the active step.

## 2026-09-12 Sprint 2 delivery

- Implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805` was pushed normally to `origin/main`; forbidden secret/model/run/cache/environment artifacts were absent from the 78-file commit.
- Project state returned to `PLANNING` for the open requirement-planner decision. The delivered small model remains usable as a bounded visual observer but is not accepted as the sole production requirement planner.
- GitHub Actions result is `not_observed`: the private repository is unavailable to anonymous API/browser access and this host has no authenticated Actions reader. Windows/Ubuntu workflow presence is verified in Git; no CI pass is claimed.

## 2026-09-12 Linux CI portability hotfix start

- Authenticated GitHub Actions inspection superseded the earlier `not_observed` status: run `34629159276` passed every Windows step, while Ubuntu failed only strict mypy before tests at two direct `ctypes.windll` references in `qwen_smoke.py`.
- Root cause: the Linux ctypes type surface intentionally has no `windll` attribute; an `os.name` runtime guard does not narrow platform-specific module stubs for mypy.
- State moved to `IMPLEMENTING` for a bounded capability-lookup fix, unit regression, full local gates, normal push and observed Windows/Ubuntu rerun. No model download, GPU inference, secret access or cloud call is required.
- The capability-checked loader fix and regression test are complete. Local gate: 306 passed, 2 platform skips, 85.03% coverage; Ruff check/format, strict mypy, Flake8, compileall and `pip check` pass. State moved to `READY TO RELEASE` for normal push and observed matrix rerun.
- Hotfix commit `0f1179a95de00a5ee9024d2f2a43c3f77fa3ad79` was pushed normally. Actions run `34629947969` passed every step on Ubuntu in 48 seconds and Windows in 1 minute 9 seconds. State returned to `PLANNING`; the Linux/H200 live and production planner-quality decisions remain open.

## 2026-09-12 Sprint 3 planning update

- User requested a Sprint 3 plan and explicit questions before coding. State remains `PLANNING`; no implementation is authorized yet.
- Official Transformers 5.17.0 documentation/source and public model metadata confirm `Sam3Model`, `Sam3Processor`, text/positive-negative box inputs, original-size instance postprocessing and structured vision-feature reuse. Planning-time `facebook/sam3` revision is `3c879f39826c281e95690f02c7821c4de09afae7`; it is manually gated and must be reverified before acquisition.
- Proposed a dedicated project-local SAM service environment, Transformers-compatible safetensors-only snapshot, 1008-pixel eager SDPA baseline, BF16-first evaluation, managed/optional external service contract, conservative candidate selection and immediate teardown.
- Pending decisions: gated-license/account acceptance; candidate environment/version direction; controlled multi-gigabyte download and RTX 5070 smoke; external HTTPS binary/mask transport scope; all-candidates-plus-review selection policy.
- No dependency installation, model download, credential access, GPU use, service launch or cloud call occurred. Evidence and risks are in [N007](../docs/note/N007-sprint3-sam3-transformers-planning.md).

## 2026-09-12 Sprint 3 implementation start

- User confirmed gated `facebook/sam3` access and authorized controlled model/wheel acquisition plus bounded RTX 5070 live tests with immediate teardown.
- Reuse the root `.venv` unless exact dependency/ABI evidence proves a conflict; keep SAM-specific requirement and platform wheel manifests to avoid hidden drift without duplicating packages.
- External SAM support is in scope. Multiple calls must be handled concurrently: compatible dynamic micro-batching on one GPU and configurable parallel workers across multiple GPUs, with bounded queue/backpressure/deadlines.
- Conservative all-candidate output plus trusted ROI/identity selection/review is approved. Generate ignored ordinary and edge-case image fixtures with the built-in image-generation tool.
- Fix the GitHub Actions Node 20 warning using verified Node 24 action releases pinned to full SHAs and observe Windows/Ubuntu CI.
- Project state moved from `PLANNING` to `IMPLEMENTING`. No implementation package/model/token/GPU action had occurred at this checkpoint.

## 2026-09-12 Sprint 3 functional gate and lifecycle remediation

- Installed the verified SAM dependency profile into the shared project `.venv` with project-local wheel/cache/temp storage. Hash-verified the exact gated `facebook/sam3` Transformers snapshot without exposing credential contents; ordinary bootstrap verification is offline and did not reload a token.
- Implemented strict SAM contracts, mask/edit-support geometry, real Transformers adapter, managed/external service boundary, ASGI multipart interoperability, bounded micro-batching and the Qwen shared-lease/parallel-slot retrofit.
- Generated four ignored non-private fixtures. The first Windows/RTX 5070 live run passed text, positive box, text plus negative box, multi-instance, no-detection, occlusion and compatible two-request batch-size-two cases; the CLI process exited and observed board memory returned to its 0 MiB baseline.
- Independent lifecycle review rejected `worker_count == 0` as sufficient release evidence: in-process RSS remained approximately 3.85 GB after logical close and a stuck CUDA call cannot be forcibly stopped in-process. A transient cross-platform compute child/supervisor is now the P0 release blocker; Sprint remains `IMPLEMENTING`.

## 2026-09-12 Sprint 3 local acceptance

- Replaced the rejected logical-unload path with transient process-backed compute. Windows Job Object tests cover ownership/enumeration/kill-on-close and actual child allocation; Linux parent-death/process-group support remains a CI/live-separated claim.
- Final process-isolated SAM smoke passed six semantic cases and a two-request micro-batch. Seven of seven generations exited/reaped; after close parent RSS was approximately 61 MB, child RSS/process count and scheduler work were zero, and board memory returned to the 0 MiB baseline.
- Cached/uncached mask parity passed at minimum binary IoU 0.999703. Qwen two-slot concurrency passed with 4.659 seconds request overlap and final shared-server stop.
- Final release review repairs bound multipart admission and one absolute upload-to-inference deadline. Aggregate response budgeting now prevents whole-collection mask conversion, partial candidate prefixes and oversized result frames by returning explicit `resource_limited` query outcomes.
- Final local CPU suite passed 572 tests with 2 platform skips and 85.48% coverage after the typing regressions. Ruff/format, strict mypy across 36 source modules on native Windows and explicit Linux targets, Flake8, compileall and `pip check` passed. Final Actions run `34691018333` passed the full Windows/Ubuntu matrix.
- Project state moved to `REVIEWING` for documentation, manifest, Git delivery and dual-platform CI observation.
- Independent final review found no remaining implementation or release-integrity blocker after the ingress and response-budget repairs. Documentation and the release manifest were reconciled; state moved to `READY TO RELEASE` for normal commit/push and observed Windows/Ubuntu CI.

## 2026-09-12 Sprint 3 CI typing remediation

- The first observed Sprint 3 matrix run failed before tests at strict mypy. Windows and Ubuntu intentionally omit the optional Transformers SAM runtime from the CPU profile, so `sam3_adapter.py` could not resolve `transformers`; Ubuntu also exposed platform-specific stub gaps for `WindowsJob` attributes, `ctypes.get_last_error`, and `subprocess.CREATE_NO_WINDOW`.
- The narrow mypy override now permits only a missing top-level `transformers` import in that optional profile; an installed package remains available for type checking. Windows Job Object fields are declared explicitly. Windows-only capability lookups replace Linux-invisible stub references: a missing `get_last_error` reports generic enumeration failure, while a missing/invalid hidden-window launch flag fails closed rather than creating a visible managed child.
- Focused CPU/static evidence after the fix: adapter/process/ownership tests, strict mypy across 36 source modules, Ruff check/format and Flake8 passed. Subsequent test stabilization and final green run `34691018333` completed delivery.

## 2026-09-12 Sprint 3 CI test remediation

- Actions run `34690562687` passed strict mypy on Windows and Ubuntu, but its tests failed before completion. Ubuntu exposed a test-only portability issue: its `subprocess` module lacks `CREATE_NO_WINDOW`, so the non-integer capability fixture must create that attribute with `raising=False`. Windows exposed a timing-sensitive recovery assertion after a deliberately stalled upload: the 0.05-second endpoint deadline left too little scheduler/serialization time for the subsequent valid request, which returned 422.
- The preceding cross-platform typing fix was delivered normally in commit `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25`; run `34690562687` is its observed matrix result.
- The capability regression now creates the synthetic Windows flag portably. The stalled-upload test retains a finite endpoint timeout but uses 0.5 seconds with a one-second outer test bound, preserving production configuration while making its recovery check CI-robust. Its recovery assertion now displays the response body on failure. Twelve consecutive local stalled-upload runs passed.
- CI also reported the non-fatal Torch CPU warning `Failed to initialize NumPy: No module named numpy`. `numpy==2.5.3` is now an exact `requirements-dev.txt` test dependency, installed from normal PyPI after the separately scoped Torch CPU index. `requirements.lock` remains the documented Sprint 2 foundation snapshot and is not modified by this later CI-only pin.
- Local final evidence: 572 passed and 2 expected platform skips at 85.48% branch-aware coverage in 25.07 seconds; focused ASGI/process checks passed; Ruff check/format, Flake8, strict mypy, compileall and `pip check` passed. The release owner must commit, push and observe a new matrix before recording CI success.
- CI-test stabilization commit `ce576bf9484c18397e85b8cda1055f7b6c371300` was pushed normally. Actions run `34691018333` passed every Windows and Ubuntu step; Node 24 ran without the prior deprecation warning and Torch emitted no missing-NumPy warning. Sprint 3 moved to `DONE`; the overall project returned to `PLANNING` for the next explicit user command.
