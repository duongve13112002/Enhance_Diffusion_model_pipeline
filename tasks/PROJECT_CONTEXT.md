# Project Context Snapshot

Updated: 2026-09-13. Owner: project PM. Project state: `PLANNING` Sprint 5.

This is the compact continuity record for agents. Update it after every completed task or milestone. It does not replace requirements, research notes, plans or test evidence.

## Current objective

Build a production correction stage after an existing prompt-enhancement and image-generation service. The correction stage audits the generated image against the original request, resolves applicable references, plans minimal changes, edits through Gemini or a validated local backend and verifies correctness, naturalness and preservation.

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
- Sprint 4 implementation is explicitly authorized. Later sprint implementation still requires an explicit user command.
- The PM handles simple, bounded, low-risk work directly. Agent delegation is used only when specialization, independent QA or meaningful parallel execution justifies its context and usage cost.
- Sprint 1, Foundation and Contracts, is implemented and CPU-tested.
- Hugging Face and Gemini credentials use separate ignored files under `.secrets/`; agents never inspect their contents. Only the authorized Python bootstrap loads the Hugging Face token while acquiring a gated snapshot, and only the Gemini adapter loads the Gemini key for an approved cloud call.
- The user later supplied the billed Gemini credential and authorized a deliberately limited Sprint 4 live check. Cloud remains policy-gated per request; the file's presence never authorizes retries or unrelated calls.
- The user reconfirmed that the Gemini key is associated with paid usage. Sprint 4's generic failures cannot be attributed to free-tier availability.
- For Sprint 5, the user approved five logical Gemini image-edit calls, retained Qwen3.5-2B as the main VLM and permitted at most three sparse `gemini-3.1-flash-lite` fallback-planner calls through the same Gemini credential and crash-safe provider ledger.
- GPT-5.6 Luna may simulate VLM behavior only for answer-key-blind development/evaluation replay after the bounded Qwen sequence. It is not a production backend or project service.
- The user selected the storage-first FLUX Q4_K_M plus Qwen3-4B Q5_K_M profile and requires FLUX.2 Klein native-mask as the Sprint 5 primary local editor direction. SDXL remains an optional explicit editor-service backend, never a silent fallback.
- Project-owned models, workers, servers and CPU/RAM/VRAM allocations must unload or stop when no task is runnable or in flight. Warm residency is disabled unless the user explicitly approves a bounded profile.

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

- Sprint 5 is fully planned but not authorized for implementation. Its scope is Gemini error/retry recovery, durable paid-call accounting, a provider-neutral Qwen-first trusted requirement-ledger service with sparse Flash-Lite fallback, Qwen observation binding, a GGUF WeeLLM/FLUX.2 native-mask primary backend, optional configured SDXL and representative real end-to-end edit evidence.
- Exact Google GenAI 2.23.0 inspection found that the Interactions NextGen `APIError` is not the public `google.genai.errors.APIError` caught by the adapter. The historical status was lost to the generic handler. The installed retry bridge also maps `attempts=1` to one retry, so prior zero-retry evidence is insufficient. No cloud request or secret inspection occurred during this diagnosis.
- Google documentation confirms `gemini-3.1-flash-lite` is a multimodal-input, text-output model with structured output support. The planned production fallback is Qwen normal, at most one Qwen repair/re-evaluation, then one admitted Flash-Lite call; failure returns review rather than chaining providers.
- WeeLLM source at revision `0a60b4d1335d4d79f11bc56d6c17d36be068dc5a` contains real FLUX.2/Qwen3 layer streaming. Its README resource figures are not reproduced evidence, its normal FLUX.2 path lacks native mask/strength and silently filters unsupported kwargs, and it supplies no production service, concurrency, multi-GPU or deterministic cleanup implementation.
- Sprint 1, Sprint 2 and Sprint 3 are delivered. Sprint 3 contracts, masks/edit support, provider-neutral managed/external SAM service, bounded upload admission/deadlines, bounded whole-query responses, lazy shared ingress validation, ASGI interoperability, Qwen concurrency, transient compute-process isolation, Windows live gates and Windows/Ubuntu CI pass.
- Sprint 4 dual-editor, verification and executable correction code is implemented and independently reviewed. Exact editor dependencies resolve in the shared `.venv`; the 18-file, 6,941,218,469-byte SDXL snapshot is verified under `models/editors/`.
- The user expanded Sprint 4 to detailed C01-C14 full-flow evaluation and authorized one GPT-5.6 Luna Codex subagent to simulate VLM audit/verification when Qwen is ineffective. Luna artifacts are non-production reviewed/replay evidence, not a deployed service.
- Qwen remains the first VLM for every evaluation case. Luna is used only after the initial Qwen call plus at most one bounded repair/re-evaluation still fails response, validation or mandatory expectation coverage; failed Qwen attempts remain visible evidence.
- Every self-hosted GPU service must scale from one to multiple configured GPUs. Independent requests use a dynamic per-device worker pool plus compatible micro-batching; coupled edits stay intact, oversized models require real supported sharding/offload, and all device workers unload on queue drain. Current single-GPU evidence never certifies the future multi-GPU deployment.
- Windows SDXL qualification and service-concurrency reports pass exact runtime, native-mask/source-canvas behavior, a two-request service micro-batch and transient child/GPU teardown. Visible face changes prevent a naturalness or pixel-exact claim.
- Qwen-first C01-C14 produced no full semantic-ledger pass. Luna v3/v4 each validated structurally, but only safe-stop C08 and C09 plans passed PM review; no edit plan was frozen. Production composition returned no-op/review without an editor call.
- The minimum two-logical-call Gemini A/B attempt overlapped at the provider and closed both clients, but both calls returned generic failures with no candidate. No further application call occurred; provider status and SDK-internal retry attempts were not observed correctly, so the run does not mint a capability.
- No model service or GPU allocation is currently running. Observed project board memory and owned heavy-process count returned to zero after every live run.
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
- Embedding model remains unselected. The local editor checkpoint/runtime is selected and technically qualified, while product-quality thresholds remain open.
- Authoritative reference corpus, rights policy, curator workflow and labelled evaluation set do not exist yet.
- Strict `pixel_exact` may be unsupported by generative editor candidates.
- Production concurrency/performance on one H200 still requires target-host measurements; the Windows 8 GB profile is measured.
- Resolved Sprint 3 P0: rejected logical in-process unload was replaced by transient supervised compute children; Windows live evidence proves exit/reaping and resource return. Linux/H200 live proof remains separate.
- Python cannot reliably zeroize immutable secret strings; minimize lifetime and prevent persistence/logging rather than claiming guaranteed memory erasure.
- The `facebook/sam3` repository remains manually gated for future clean-host acquisition; the user accepted access and the current exact snapshot is verified locally.
- SAM's Windows BF16 profile fits the 8 GB development GPU in the tested matrix, but this bounded result does not establish production capacity or Linux/H200 performance.
- External SAM HTTPS multipart/JSON transport is approved and contract-tested; no live remote endpoint has been called.
- Sprint 4 resolved gates: SDXL service baseline, project-local acquisition/RTX test, expanded Luna-assisted full-flow scope, Gemini Flash Lite default and the six-call paid ceiling are approved. Flash Image remains disabled without separate permission.
- Sprint 4 open evidence carried forward: successful Gemini image output, autonomous planner coverage, Linux/H200 and physical multi-GPU live runs. The enforced Windows/Ubuntu CPU CI gate is complete.
- Sprint 5 product decisions are resolved. The native-mask implementation remains technically high risk because inspected WeeLLM lacks that path and silently filters unsupported arguments; exact Diffusers compatibility, GGUF quality, concurrency and preservation must be proven. WeeLLM's missing repository license text must be resolved or contained before release/vendoring.

## Relevant files

- `docs/note/N003-reference-knowledge-architecture.md`
- `docs/note/N004-service-runtime-and-quality-gates.md`
- `docs/note/N005-sprint1-dependency-verification.md`
- `docs/note/N006-qwen35-2b-gguf-service-planning.md`
- `docs/note/N007-sprint3-sam3-transformers-planning.md`
- `docs/note/N008-sprint4-editor-and-correction-planning.md`
- `docs/note/N009-sprint5-recovery-planning.md`
- `docs/note/N010-sprint5-gemini-fallback-weellm-flux2.md`
- `tests/SPRINT2_TEST_REPORT.md`
- `tests/SPRINT3_TEST_REPORT.md`
- `tests/SPRINT4_TEST_REPORT.md`
- `src/image_correction/`
- `tests/SPRINT1_TEST_REPORT.md`
- `docs/architecture.md`
- `docs/retrieval.md`
- `contracts/DATA_MODEL.md`
- `tasks/IMPLEMENTATION_PLAN.md`
- `tasks/STATUS.md`
- `implementation-notes.md`

## Current task

Await the user's explicit Sprint 5 implementation command. Do not implement code, install WeeLLM, download FLUX artifacts, access secrets, call Gemini or run GPU inference before that command.

## Handoff note

- **Current status:** Sprint 1-4 are delivered with explicit quality limits; Sprint 5 product choices are complete and the project remains `PLANNING` until an explicit implementation command.
- **What was already done:** The PM diagnosed Gemini defects, researched Flash-Lite/Luna/WeeLLM boundaries, and recorded the approved three planner calls, five editor calls, GGUF profile, FLUX native-mask direction and optional SDXL selector.
- **What the next agent must do:** Wait for explicit authorization, then implement the recorded work packages and retain separate functional, quality, cloud and resource evidence.
- **What must not be repeated:** Do not reacquire existing models, inspect secrets, call Gemini, install/download WeeLLM/FLUX early, rely on application call counts as retry proof, treat upstream benchmarks as live evidence, silently drop editor controls, silently fall back to SDXL, tune Luna to hidden answers or claim quality without raw-candidate review.
