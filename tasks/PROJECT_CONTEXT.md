# Project Context Snapshot

Updated: 2026-09-23. Owner: project PM. Project state: Sprint 5 `TESTING`; Sprint 6 `TESTING`; R1 resumed in `TESTING`; Qwen-Image-2.1/pixel-exact additions queued in `PLANNING`.

This is the compact continuity record for agents. Update it after every completed task or milestone. It does not replace requirements, research notes, plans or test evidence.

## Current objective

Build a production correction stage after an existing prompt-enhancement and image-generation service. The correction stage audits the generated image against the original request, resolves applicable references, plans minimal changes, edits through Gemini or a validated local backend and verifies correctness, naturalness and preservation.

The active Sprint 6 objective is a production-oriented knowledge/reference platform: immutable source/provenance/rights records, managed and external embedding service modes, requirement-level hybrid retrieval, frozen reference bundles, a versioned knowledge API, a React curator SPA and a controlled 400-record pilot spanning Vietnamese police/army/navy uniforms, Hanoi and other landmarks, and diverse foods. The user expanded the earlier two-domain proposal; source rights and human review still gate activation.

## Immediate resume handoff

- The user explicitly resumed implementation on 2026-09-23 and requested real pipeline end-to-end testing. Deterministic R1 Python/frontend gates are green; repair the audited editor-route reachability gap before real-image C06 qualification or the separately queued Qwen-Image-2.1 and `pixel_exact` runtime work. PM owns integration and evidence review.
- New agent assignments use GPT-6 Luna for easy/medium work and GPT-6 Sol for hard work, with reasoning effort chosen and justified per task. GPT-6 Astra requires a documented unsuccessful Sol attempt on the specific task. The PM still handles small low-risk updates directly; historical GPT-5.6 outputs and already-running agents without an explicit effort override are not relabelled. See the current implementation plan and synchronized agent rules.
- The user approved a Qwen-Image-2.1 `Q4_K_M` evaluation route and managed WeeLLM microservice, with compatible external SGLang Diffusion/vLLM-Omni profiles. N016 and the implementation plan bind the proposed revisions/files, one-source-plus-nine-reference maximum, private non-commercial license boundary, concurrency/lifecycle gates and the two-strategy `pixel_exact` work. Execution is authorized but queued behind R1 closure and its own pre-edit configuration brief and validation gates.
- Work stopped at the user's explicit 2026-09-20 request and resumed on 2026-09-23. R1 deterministic commits `a903ce3`, `0840443` and `988533e` were pushed to `main`; route remediation remains uncommitted and incomplete.
- Managed Qwen3-Embedding-0.6B live qualification is complete, current and independently validated at ignored path `runs/sprint6-qwen-embedding-live/qualification-v9/embedding-live-smoke-v3.json`. Do not rerun it unless one of the implementation-hash files or its effective configuration changes.
- Runtime owners closed earlier knowledge/correction/evidence publication races and lifecycle/SQLite lineage defects. Actions run `35803745999` passed all four Windows/Ubuntu Python/frontend jobs with 85.07% coverage on both Python targets. A GPT-6 Sol/high [read-only route audit](R1_ROUTE_REACHABILITY_AUDIT_TASK.md) then confirmed the SDXL-only composition, single local editor setting, unreachable private FLUX/cloud routes and unsafe candidate progression cases. The [candidate-progression](R1_CANDIDATE_PROGRESS_TASK.md) and [named local/external route](R1_LOCAL_EDITOR_ROUTES_TASK.md) slices passed independent GPT-6 Sol/high [QA](R1_ROUTE_INTEGRATION_QA_TASK.md) with two P2 config findings and no new P0/P1 in its scope. PM [fixed](R1_PM_CONFIG_P2_TASK.md) duplicate managed IDs and endpoint aliases. Final Windows integration now passes 2,210 tests/13 expected skips/85.07% branch coverage plus full static checks; commit/push and fresh Windows/Ubuntu CI remain. The local slice deliberately rejects private FLUX; legacy SDXL qualification became stale when `max_prompt_characters` joined the config hash. Preserve fail-closed behavior and rerun bounded qualification later. Gemini/private-FLUX service integration follows. Do not claim R1/Sprint 5 done or begin Qwen runtime acquisition yet. Real-image/corpus quality gates are separate.
- Earlier P1 same-job dispatcher handoff and P2 knowledge event-loop blocking defects were repaired and passed the final deterministic Windows/Linux CI. The newly found editor-route defect is a separate release blocker; prior green tests did not exercise the approved three-route composition.
- Frontend typecheck, lint, 42 Vitest tests, build and five Playwright mocked-route workflows pass in the resumed Windows local gate. Playwright's Node installer stalled while extracting official build 1161; the archive was manually extracted under `frontend/.cache` and E2E used explicit `PLAYWRIGHT_EXECUTABLE_PATH` to the project-local binary. PM follow-up adds two automated tests rejecting empty/missing/outside executable overrides; default startup without the override remains setup-incomplete. No system Chrome or live Python/API/model flow was used. The pnpm wrapper fix in `frontend/scripts/pnpm-local.mjs` remains under the final audit.
- Remaining R1 gates are: exact SDXL -> private FLUX -> evaluation-only Gemini reachability with truthful capability/rights/cost/provenance semantics; row-by-row configuration audit; new regression/concurrency/lifecycle tests; fresh cross-platform CI; real C06 local candidate and human naturalness review. Sprint 6 additionally needs 400 source-bound records, curator activation and retrieval-quality evidence. Five local Playwright mocked workflows pass through an explicit project-local binary; the default Windows browser installer remains a setup limitation.

## Confirmed context

- Mandatory upstream inputs: `original_prompt` and generated image.
- Optional upstream input: `enhanced_prompt`; it may help retrieval but cannot add mandatory requirements.
- Prompt representations may include natural language, tags, JSON, XML or other caption forms.
- Preservation is user-selectable and includes `pixel_exact`; strict support requires backend evidence.
- Dev target: Windows 11, 32 GB RAM, one RTX 5070 with 8 GB VRAM.
- Deployment target described so far: one H200 GPU.
- The entire project must support both Windows and Linux. Shared contracts remain OS-neutral; runtime artifacts/configuration and live evidence are platform-specific.
- Qwen target: pinned Qwen3.5-2B `UD-Q2_K_XL` GGUF and same-revision F16 projector behind official llama.cpp b10883.
- VLM, SAM, embedding and editor are separate provider-neutral service boundaries. Each may be project-managed or an explicitly configured compatible external deployment.
- Every client-side and project-managed environment, model, cache, temporary tree, wheel/build artifact and output remains under the project root. External infrastructure stays externally owned and is accessed only through the versioned protocol.
- Sprint 4 local editor decision: SDXL Inpainting 0.1 is the initial backend, delivered as a concurrent provider-neutral managed/external service. Orchestration must allow future Qwen Image Edit and FLUX.2 adapters without contract changes.
- Sprint 4 and the approved Sprint 5 plan are explicitly authorized. A later sprint still requires an explicit user command.
- The PM handles simple, bounded, low-risk work directly. Agent delegation is used only when specialization, independent QA or meaningful parallel execution justifies its context and usage cost.
- Sprint 1, Foundation and Contracts, is implemented and CPU-tested.
- Hugging Face and Gemini credentials use separate ignored files under `.secrets/`; agents never inspect their contents. Only the authorized Python bootstrap loads the Hugging Face token while acquiring a gated snapshot, and only the Gemini adapter loads the Gemini key for an approved cloud call.
- The user later supplied the billed Gemini credential and authorized a deliberately limited Sprint 4 live check. Cloud remains policy-gated per request; the file's presence never authorizes retries or unrelated calls.
- The user reconfirmed that the Gemini key is associated with paid usage. Sprint 4's generic failures cannot be attributed to free-tier availability.
- For Sprint 5, the user approved five logical Gemini image-edit calls, retained Qwen3.5-2B as the main VLM and permitted at most three sparse `gemini-3.1-flash-lite` fallback-planner calls through the same Gemini credential and crash-safe provider ledger.
- Future GPT-6 Luna simulations may provide answer-key-blind development/evaluation replay only after the bounded Qwen sequence; prior GPT-5.6 Luna replay retains its recorded identity. No Luna simulation is a production backend or project service.
- The user selected the storage-first FLUX Q4_K_M plus Qwen3-4B Q5_K_M profile and requires FLUX.2 Klein native-mask as the Sprint 5 primary local editor direction. SDXL remains an optional explicit editor-service backend, never a silent fallback.
- The user additionally selected Qwen-Image-2.1 Q4_K_M as a private evaluation editor. The development deployment is a separate WeeLLM-backed microservice using the same provider-neutral network boundary as SGLang Diffusion/vLLM-Omni. Official model evidence limits one request to ten total condition images, so the correction route is one mandatory source plus at most nine additional references, further reduced by exact runtime evidence and configured byte/pixel budgets.
- The user selected exactly 400 source-bound pilot knowledge records spanning police, army and navy uniform variants, landmarks in Hanoi and elsewhere, and varied food types. No per-category quota was approved; report category counts and review states transparently rather than inventing balance or activating unreviewed records.
- The user requires self-hosted editor loading to accept complete Diffusers snapshots or explicit Hugging Face/ComfyUI-style safetensors/GGUF components. The registry/preflight design must cover supported FLUX.2 and Qwen Image family adapters, with family, variant, task and format validated independently.
- Every self-hosted service uses a configurable project-local model path first, verifies exact pinned identity there, and downloads into that destination only under explicit setup policy. Invalid local content or failed acquisition produces a setup error without substitution. External services use endpoints/protocols and never assume shared paths.
- Project-owned models, workers, servers and CPU/RAM/VRAM allocations must unload or stop when no task is runnable or in flight. Warm residency is disabled unless the user explicitly approves a bounded profile.
- Runtime tasks are blocked from release without a `Configuration impact` brief and `Configuration audit` handoff. Every changed operational value must be present in validated schema, an explicit example/profile and a non-default override or failure test; retained literals require an allowed classification.
- Managed editor resource-envelope profile defaults are approved at 1 GiB physical VRAM, 4 GiB physical RAM and an 85% detected-capacity ceiling, all configurable. Host capacity or a requested budget below its configured minimum fails before model load; only an above-ceiling request may clamp downward with structured evidence.
- External OpenAI-compatible services use task-specific protocols: Chat Completions for VLM, Embeddings for embedding models and Images Edit for diffusion editing. External endpoints own their model/resource lifecycle and must prove requested capabilities rather than relying on a successful response alone.

## Completed work

- Repository inspection confirmed a documentation-only starting point with no application package, runtime dependencies or model artifacts.
- Project-local environment/artifact rules were synchronized in AGENTS.md and CLAUDE.md and delivered in commit `2d800b3601c4e44045b6d3ed63b5514689417225` on `main`.
- Reference knowledge, retrieval/QA and service-runtime research completed; see N003 and N004 in `docs/note/`.
- Sprint 1 scope, acceptance criteria, secret policy and stop-on-idle lifecycle are recorded in the implementation plan.
- Python package 0.1.0 implements wire/config/prompt/reference/service contracts, project paths, opaque secrets, resource ownership, job state/queue, ASGI validation/discovery and CLI diagnostics.
- Isolated dependency environment/lock/wheelhouse and the 145-pass CPU suite are documented in N005 and the Sprint 1 test report.
- Sprint 2 implements strict AuditPlan validation, V06 runtime rendering, local/external OpenAI-compatible Qwen transport, immutable artifact bootstrap, Windows release runtime, Linux source build, owned server lifecycle and live-smoke commands.
- Windows/RTX 5070 live gates passed for two-image dependence and a minimal validated no-op AuditPlan. Both runs stopped the service and returned observed board use to zero; see N006 and the Sprint 2 report.
- Sprint 2 implementation commit `c07bc6a48b0af875e539a235c9a1d44e23f93805` was pushed normally to `origin/main`. CI was initially `not_observed`; authenticated inspection now shows its Windows matrix job passed and Ubuntu failed strict mypy at the Windows RSS probe. The bounded fix is locally complete and awaiting its own push/rerun.
- The Linux CI hotfix and final status were delivered through `5e29a6892290acbbcf789b22245709b93e5fb8c8`; Actions run `34630223498` passed every Windows and Ubuntu step.
- Sprint 3 SAM 3 research is recorded in N007. The shared `.venv` contains the verified Windows CUDA stack; the exact Transformers snapshot is present and hash-verified under `models/`; no credential content was exposed.
- Sprint 3 implementation commit `10952a4310d4c4971da66f6fe1e9d52598cecf6f` was pushed normally. Actions run `34689874418` used the Node 24 actions and installed the CPU Torch profile, then both jobs stopped at strict mypy because the clean profile omits optional Transformers; Ubuntu also exposed Windows-only stub assumptions. The narrow fix was subsequently delivered in `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25`.
- Cross-platform typing commit `38cedcd7c45bd5c1ddb0ccaf6ed4a53b6a21eb25` was pushed normally. Actions run `34690562687` passed mypy on Windows and Ubuntu, then failed two test-only seams: Windows returned 422 in a recovery request using a 0.05-second fixture deadline, while Ubuntu could not monkeypatch a nonexistent Windows-only attribute without `raising=False`. The bounded fix was subsequently delivered in `ce576bf9484c18397e85b8cda1055f7b6c371300`.
- CI-test stabilization commit `ce576bf9484c18397e85b8cda1055f7b6c371300` was pushed normally. Actions run `34691018333` passed every Windows and Ubuntu install, lint, format, mypy, CPU/coverage, compile and synchronized-rule step. Node 24 and NumPy warning checks were clean.

## Current work state

- Sprint 6 component implementation is integrated and has moved from `IMPLEMENTING` to `TESTING`. Immutable knowledge/store/import, managed and external embedding boundaries, hybrid retrieval/index projection, frozen bundles, schema 0.6 binding, `knowledge-v1`, the store-backed curator service and the React curator SPA are present. Public index/retrieval/bundle, asset-region and conflict mutation flags remain disabled until their durable adapters and data gates are satisfied.
- The managed embedding backend verifies the exact Qwen3-Embedding-0.6B snapshot, separates query/document instruction semantics, uses last-token pooling plus Matryoshka truncation/L2 normalization and runs behind lazy per-device workers with bounded micro-batching and unload-on-idle. Current Windows/RTX 5070 live evidence binds the exact implementation hash and passes a two-request microbatch, four bounded multilingual/multi-format semantic pairs, GPU activity, driver/runtime recording and measured RAM/VRAM release. It does not certify corpus-level Vietnamese retrieval quality, Linux/H200 or physical multi-GPU.
- The knowledge index reads one immutable store snapshot, admits only active and curator-approved records with explicit indexing rights, constructs complete source/provenance/applicability/transfer joins, embeds corpus text in document mode and atomically activates an FTS5/exact-cosine snapshot. Similarity never overrides deterministic conflicts.
- The R1 development profile now composes a concrete knowledge production service and exposes index/retrieval/bundle routes in addition to store, record/version, rights/review, graph, import and audit workflows. Missing active curated records or a qualified activated index still fail closed; route wiring is not corpus/quality evidence. The standalone frontend static public-config example remains conservatively disabled for those routes, while the actual gateway must serve the backend's same-origin runtime config. No browser secret or build-time API endpoint is accepted.
- C06 closure is complete as negative evidence. SDXL preserved canvas but failed semantic/naturalness preservation; Gemini preserved the scene more naturally but failed the required canvas. Qwen plus repair failed schema and the final planner fallback failed provider transport. Planner usage is 3/3 and image-edit usage is 4/5; every model/client/process/GPU allocation was released. Sprint 5 remains `TESTING`.
- The user-approved 400-record, multi-domain pilot has not been fabricated. No record is production-active, and the retrieval benchmark plus external endpoint live evidence remain open Sprint 6 gates. The exact managed checkpoint's bounded Windows live gate is complete but is not a substitute for those gates.
- Final local Sprint 6 verification passes 1,784 Python tests/seven platform skips at 85.10% coverage, repository static/type/package checks, 40 Vitest tests, the production frontend build and five mocked-route Playwright workflows. Independent final review found no remaining P0/P1/P2 after prompt embedding deadlines and physical worker ownership were repaired. After rejecting one false-green run and repairing one sleep-based test race with a deterministic barrier, commit `bd4c966ac23c8339ecf50867eda05540df599d73` passed all four Windows/Ubuntu Python and Node 24 jobs in Actions run `35457184807`. Code/CI delivery is complete; corpus, retrieval-quality and live-provider evidence remain the active Sprint 6 tasks.
- Sprint 5 core implementation is in `TESTING`. The FLUX backend defect is corrected; private native-mask/microbatch and independent service-request evidence pass; multi-format package preflight and the configuration audit are complete. The reviewed real end-to-end acceptance criterion remains active.
- Independent review closed the S5-11 semantic-atomization, S5-12 Qwen deadline/cancellation, S5-13 resource-envelope and S5-14 external-protocol findings. Systematic S5-15 adversarial QA found no remaining P0-P2 runtime defect in the reviewed CPU surface.
- Exact Google GenAI 2.23.0 inspection found that the Interactions NextGen `APIError` is not the public `google.genai.errors.APIError` caught by the adapter. The historical status was lost to the generic handler. The installed retry bridge also maps `attempts=1` to one retry, so prior zero-retry evidence is insufficient. No cloud request or secret inspection occurred during this diagnosis.
- The trusted ledger/Qwen-first planner/Flash-Lite fallback/reconciliation/pre-editor gate are implemented. One crash-safe SQLite ledger enforces distinct five-image-edit and three-planner ceilings.
- Qwen, SAM, SDXL and FLUX now accept configurable destinations below the project root, verify or adopt exact local allowlists first and acquire only under explicit setup policy. External profiles remain endpoint-only.
- The pinned FLUX artifacts and private WeeLLM dependencies are project-local and offline-verified. Native-mask/backend microbatch and independent service-request live evidence pass privately; normal service capability remains disabled by missing upstream license text and unresolved preservation quality.
- Sprint 1, Sprint 2 and Sprint 3 are delivered. Sprint 3 contracts, masks/edit support, provider-neutral managed/external SAM service, bounded upload admission/deadlines, bounded whole-query responses, lazy shared ingress validation, ASGI interoperability, Qwen concurrency, transient compute-process isolation, Windows live gates and Windows/Ubuntu CI pass.
- Sprint 4 dual-editor, verification and executable correction code is implemented and independently reviewed. Exact editor dependencies resolve in the shared `.venv`; the 18-file, 6,941,218,469-byte SDXL snapshot is verified under `models/editors/`.
- The user expanded Sprint 4 to detailed C01-C14 full-flow evaluation and authorized one GPT-5.6 Luna Codex subagent to simulate VLM audit/verification when Qwen is ineffective. Luna artifacts are non-production reviewed/replay evidence, not a deployed service.
- Qwen remains the first VLM for every evaluation case. Luna is used only after the initial Qwen call plus at most one bounded repair/re-evaluation still fails response, validation or mandatory expectation coverage; failed Qwen attempts remain visible evidence.
- Every self-hosted GPU service must scale from one to multiple configured GPUs. Independent requests use a dynamic per-device worker pool plus compatible micro-batching; coupled edits stay intact, oversized models require real supported sharding/offload, and all device workers unload on queue drain. Current single-GPU evidence never certifies the future multi-GPU deployment.
- Windows SDXL qualification and service-concurrency reports pass exact runtime, native-mask/source-canvas behavior, a two-request service micro-batch and transient child/GPU teardown. Visible face changes prevent a naturalness or pixel-exact claim.
- Qwen-first C01-C14 produced no full semantic-ledger pass. Luna v3/v4 each validated structurally, but only safe-stop C08 and C09 plans passed PM review; no edit plan was frozen. Production composition returned no-op/review without an editor call.
- Sprint 5 Gemini diagnostic plus concurrent A/B produced three real candidates with one transport attempt each and closed clients. Geometry changed and tiny badge text was imperfect, so the evidence is useful but does not qualify same-size, text fidelity or `pixel_exact`. Two image calls remain.
- A live structured-ledger Qwen audit returned contradictory repetitive output and truncated; the gate retained the complete ledger and returned review before SAM/editor work. The Qwen server stopped and GPU memory returned to zero.
- Initial FLUX probes failed with black/NaN output. Exact inspection found pinned WeeLLM mapped two FLUX.2 timestep matrices to a FLUX.1 runtime name, leaving the required Diffusers parameters on `meta`. The version-bound bridge now requires exact 169-key coverage. The final explicit-prompt 512x512 private run completed coherent full/partial/empty cases and one true two-item batch under explicit 6 GiB total VRAM, 1 GiB reserve and 16 GiB process-tree RAM budgets. It sampled 4,868 MiB board use and 15,450,628,096 bytes process-tree RSS, reaped every child and returned board use to zero. A separate private live service run admitted and completed two overlapping callers in one batch and again returned board use to zero. Pixel-exact preservation remains unproven; no production capability was minted.
- No model service or GPU allocation is currently running. Observed project board memory and owned heavy-process count returned to zero after every live run.
- Current local release evidence passes 1,530 tests with four expected Windows platform skips and 85.09% branch-aware coverage. Repository-wide Ruff check/format, Flake8, strict mypy across 80 source files, compileall and `pip check` pass. S5-16 stabilized a separate 10 ms Windows test margin and pinned Linux CI to Ubuntu 24.04. Commit `511e92141fe06f012746bfcadbf8f823d1c86875` passed every enforced step in Actions run `35445799752`: Windows 1,533 tests/one skip at 85.05%, Ubuntu 24.04 1,529 tests/five skips at 85.02%, with no migration annotation.
- Sprint 4 implementation commit `2004ee0bf420d644435d2520202840fb35a31962` is pushed. First Actions run `34705053989` passed install/lint/mypy on both operating systems, then exposed test-only clean-host assumptions. Local remediation removes ignored fixture dependence, gives the normal child fixture bounded cold-start slack and creates the correct platform virtualenv layout; 32 focused tests pass before rerun.
- Clean-fixture commit `c0c2592ad4069dadb914470b0b95ce5b6ee5904c` made the complete Ubuntu job green in run `34705507553`. Windows passed install/lint/mypy and 1,019 tests, with only an isolated import-safety subprocess timing out at its ten-second test bound. The local follow-up raises only that harness bound to 30 seconds; production deadlines remain unchanged.
- Import-check commit `9381416ac20a7715b39837286b66913084bdef92` passed 1,020 Windows tests at 85.01% and 1,016 Ubuntu tests, but Ubuntu's report was 84.95%. The action appeared green because pytest-cov lacked an explicit CLI failure threshold. The local hotfix adds meaningful cross-candidate/final-decision/error/identity tests and explicit `--cov-fail-under=85`; a fresh enforced matrix must pass before `DONE`.
- Coverage-enforcement commit `afce027740763d68d9672816480311abcde92fbd` passed every step in Actions run `34706328867`. The explicit threshold accepted Windows at 85.08% with 1,022 passes/one skip and Ubuntu at 85.02% with 1,018 passes/five skips. Install, Flake8, Ruff, strict mypy, compileall and rule synchronization also passed.

## Confirmed decisions and research direction

- Confirmed: every pipeline stage may call a project-managed or arbitrary explicitly configured compatible external service. Self-deployment and localhost are optional, not required. The invariant is a shared versioned wire/capability/concurrency contract with no shared-path assumption or silent provider fallback; client-side artifacts remain project-local and remote infrastructure is not claimed as project-owned.
- Confirmed: services and all project-managed artifacts stay inside the project root; `pixel_exact` is an explicit user-selectable policy.
- Confirmed: Windows and Linux are both first-class project targets across every sprint, with CPU CI on both and no cross-platform evidence inference.
- Confirmed: Qwen services may be managed locally or called on another backend through the same explicit OpenAI-compatible contract. External mode requires HTTPS and a service credential and cannot claim locally owned artifacts.
- Proposed: use typed graph relationships plus applicability facets; do not use one generic parent/child tree.
- Proposed: separate `binding_standard`, `identity_reference`, component evidence, `context_reference`, illustration, negative, verification-only and placement-guide roles.
- Proposed: semantic retrieval proposes candidates; deterministic applicability, provenance and rights gates decide eligibility.
- Proposed: default-deny transfer so a reference exposes only approved properties to an editor.
- Proposed: do not standardize all services on vLLM. Current baseline direction is llama.cpp for Qwen GGUF, Transformers for SAM 3, evaluated TEI/vLLM for embeddings and an evaluated dedicated editor runtime.
- Confirmed for Sprint 3: gated `facebook/sam3` Transformers safetensors at immutable revision `3c879f39826c281e95690f02c7821c4de09afae7`, shared `.venv`, 1008-pixel eager SDPA, BF16 Windows GPU execution, configurable job-scoped vision-feature reuse and transient compute-process ownership.

## Open risks and decisions

- Linux/H200 llama.cpp source build and live inference are not yet run; the current Windows result cannot certify them.
- Qwen extended quality failed the production planner gate: the 2-bit model omitted negation/missing-object obligations, collapsed multi-obligation prompts and looped to truncation. A trusted requirement-ledger stage or higher-quantization evaluation requires user decision; no silent substitution is allowed.
- The managed embedding candidate is pinned to `Qwen/Qwen3-Embedding-0.6B@97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`; its bounded Windows GPU qualification passed, while corpus-level Vietnamese retrieval quality, external-provider interoperability and target-server evidence remain unqualified.
- The knowledge contracts, curator workflow and rights/provenance enforcement exist. The authoritative 400-record, multi-domain reviewed corpus and labelled retrieval evaluation set do not yet exist.
- Strict `pixel_exact` may be unsupported by generative editor candidates.
- Production concurrency/performance on one H200 still requires target-host measurements; the Windows 8 GB profile is measured.
- Resolved Sprint 3 P0: rejected logical in-process unload was replaced by transient supervised compute children; Windows live evidence proves exit/reaping and resource return. Linux/H200 live proof remains separate.
- Python cannot reliably zeroize immutable secret strings; minimize lifetime and prevent persistence/logging rather than claiming guaranteed memory erasure.
- The `facebook/sam3` repository remains manually gated for future clean-host acquisition; the user accepted access and the current exact snapshot is verified locally.
- SAM's Windows BF16 profile fits the 8 GB development GPU in the tested matrix, but this bounded result does not establish production capacity or Linux/H200 performance.
- External SAM HTTPS multipart/JSON transport is approved and contract-tested; no live remote endpoint has been called.
- Sprint 4 resolved gates: SDXL service baseline, project-local acquisition/RTX test, expanded Luna-assisted full-flow scope, Gemini Flash Lite default and the six-call paid ceiling are approved. Flash Image remains disabled without separate permission.
- Sprint 4 open evidence carried forward: successful Gemini image output, autonomous planner coverage, Linux/H200 and physical multi-GPU live runs. The enforced Windows/Ubuntu CPU CI gate is complete.
- Sprint 5 product decisions are resolved. The audited FLUX native-inpaint path and exact GGUF compatibility bridge pass private backend and independent service-request qualification, and the typed multi-format FLUX.2/Qwen Image registry/preflight is implemented with only the exact Klein package adapter enabled. Preservation limits and WeeLLM's missing repository license text remain release risks.
- Current Sprint 5 release blockers are concrete: no reviewed real edit has passed the final gate; Qwen3.5-2B audit quality remains insufficient on the live structured case; WeeLLM licensing is unresolved; Linux/H200 and physical multi-GPU live tests are not run.
- S5-13 resource-envelope and S5-14 OpenAI-compatible embedding/editor transports are implemented, configuration-audited and independently CPU-reviewed. Managed CUDA visibility remapping fails closed until explicit physical/logical identity mapping exists. No remote provider was called, so compatibility and external resource ownership remain unclaimed.

## Relevant files

- `docs/note/N003-reference-knowledge-architecture.md`
- `docs/note/N004-service-runtime-and-quality-gates.md`
- `docs/note/N005-sprint1-dependency-verification.md`
- `docs/note/N006-qwen35-2b-gguf-service-planning.md`
- `docs/note/N007-sprint3-sam3-transformers-planning.md`
- `docs/note/N008-sprint4-editor-and-correction-planning.md`
- `docs/note/N009-sprint5-recovery-planning.md`
- `docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md`
- `docs/note/N014-sprint6-knowledge-and-embedding-sources.md`
- `docs/note/N015-qwen3-embedding-managed-backend.md`
- `docs/note/N016-qwen-image-2-1-weellm-service-planning.md`
- `tasks/QWEN21_EDITOR_TASK.md`
- `tasks/PIXEL_EXACT_TASK.md`
- `tasks/REAL_FLOW_E2E_TASK.md`
- `tasks/R1_KNOWLEDGE_COVERAGE_TASK.md`
- `tasks/R1_FINAL_REVIEW_TASK.md`
- `tasks/R1_KNOWLEDGE_EVENT_LOOP_TASK.md`
- `tests/SPRINT2_TEST_REPORT.md`
- `tests/SPRINT3_TEST_REPORT.md`
- `tests/SPRINT4_TEST_REPORT.md`
- `tests/SPRINT5_TEST_REPORT.md`
- `tests/SPRINT6_TEST_REPORT.md`
- `src/image_correction/`
- `tests/SPRINT1_TEST_REPORT.md`
- `docs/architecture.md`
- `docs/retrieval.md`
- `contracts/DATA_MODEL.md`
- `tasks/IMPLEMENTATION_PLAN.md`
- `tasks/STATUS.md`
- `tasks/SPRINT5_CONFIGURATION_AUDIT.md`
- `tasks/SPRINT6_CONFIGURATION_AUDIT.md`
- `docs/knowledge-platform.md`
- `frontend/`
- `implementation-notes.md`

## Current task

Close the resumed R1 production-reachability remediation. Then implement the separately reviewed Qwen-Image-2.1/WeeLLM and `pixel_exact` additions without mixing them into the R1 baseline. Sprint 5 and Sprint 6 remain `TESTING` until their original acceptance gates pass.

## Handoff note

- **Current status:** Sprint 1-4 are delivered. Sprint 5 and Sprint 6 are `TESTING`; R1 has resumed in `TESTING`; Qwen-Image-2.1 and `pixel_exact` additions are approved and queued in `PLANNING`.
- **What was already done:** Component adapters, knowledge contracts/store/index/bundles, correction gates and negative C06 evidence exist. The reachability audit identified missing production composition, durable jobs/candidate coordination, service commands, concrete knowledge injection and ignored/duplicated configuration.
- **What the next agent must do:** Close R1's Python/coverage/configuration and frontend E2E gates; PM reviews and delivers that baseline, then issues Qwen/pixel-exact configuration-impact briefs before runtime edits or acquisition.
- **What must not be repeated:** Do not inspect secrets, start/download Qwen-Image-2.1 early, claim 15 references, spend cloud calls before gates are ready, rerun completed stages after review rejection, claim mocks as live evidence, activate unreviewed corpus records, or mark either sprint complete from component-only success.
