# Generative Image Correction: Agent Handoff Repository

For decision 1040, migrate full profiles with the [required generation setting](configs/README.md). See [plain-text admission and delivery labels](docs/generation-pipeline.md#original-text-after-planner-rejection-1040) and [source-bound reference edits](docs/generation-pipeline.md#editing-a-supplied-canvas-with-samples-1038). [The 30-case laptop results](docs/note/R3-flux-ref-laptop.md#laptop-outcomes-at-ee10dc31-dec-20-2026) predate this change.

R3 adds a standalone `ocr-v1` [OCR service](docs/note/R3-ocr-readers.md) (Surya, PaddleOCR-VL, VLM reader) that runs readers as lease-owned worker subprocesses in their own venvs; CPU tests verified, the 8 GB live round was O4, Linux, H200 and multi-GPU are `not_run`.

R3 adds a standalone [DINO image embedding service](docs/note/N065-dino-service.md), with configurable DINOv2/v3 artifacts, precision, topology and micro-batching. Attempt 1 is merged into the R3 batch branch with CPU/source evidence only; GPU qualification and evaluation are `not_run`; it does not select a quality winner or migrate N4 evidence.

[Semantic preservation profiles and global approval](docs/note/R3-semantic-default.md) now require explicit policy and route-diagnostic settings. Dev/H200 enable global edits behind the untargeted GL allowlist and request/deployment gates. Evidence is Windows CPU/source only; automatic plan admission remains a separate task.

[Count-verifier qualification](docs/verification.md#count-verifier-qualification-r-073-decisions-304-308-task) (R-073, decision 308) uses one `count_verification` block for generation and correction. The route table lists `vlm`, `claude`, `gemini`, `openai`, `sam`, `agreement` and `none`, with each route's restrictions. `use: attest` requires a passing report bound to the configured route and a user-confirmed labelled count set. [Route table](docs/verification.md#count-verification-routes-r-256-decisions-313-316-318-task) · [Qualification runner](scripts/README.md#count-verifier-qualification-r-073-decision-308).

[Automatic ADD placement](docs/note/R3-auto-add.md): in `review.mode: automatic` an ADD case is placed by a bounded VLM proposal (configured count cap, area/aspect ranges, zero protected overlap) and ends `completed_unverified` with a static offline review page; CPU/source evidence only.

[FLUX.2 masked edits with two references](docs/note/R3-flux-ref-laptop.md) use an opt-in laptop overlay. For a supplied canvas, see [edit planning, sample permissions and dispatch evidence](docs/generation-pipeline.md#editing-a-supplied-canvas-with-samples-1038). The original laptop study stopped all 19 submitted edits before FLUX.

FLUX.2 shared Generations and unmasked semantic/reference Edit are implemented as a CPU-tested candidate. Committed profiles explicitly disable both new operations pending GPU qualification. See [setup, protocol and ownership](docs/note/flux2-image-operations.md).

Plural existing targets use a [frozen pre-debit SAM preview](docs/note/R2-plural-support-preview.md), v3 exact candidate-set approval and a bounded interaction envelope. WP8 runs `support-preview` between `fork` and `execute`. Independent review passed. Live support-preview ran on 26 rows in `wp8-final-d` and in `wp8-final-e`; editor quality is reported by the WP8 gates.

Decision 142 adds [reviewed ledger replacement](docs/upstream-integration.md#reviewed-ledger-replacement-decision-142) through fork packet v2 and lineage v3. The application computes prompt coverage and atomicity, verifies the parent's bounded Qwen failures, and rechecks the admitted child ledger during registry resolution. Contract evidence came from CPU replay. Phase A passed both evidence checkers on October 5, 2026, in `runs/r2-final/20261005-071500/` and `runs/r2-final/20261005-140016/`. The October 6 GPU reruns produced eight reports in `runs/r2-final/20261006-031449/` and seven in `runs/r2-final/20261006-122105/`. These are historical results.

**Current deployment.** Take the evidence paths and digests from the selected profile and use the matching gates in the [GPU batch runbook](tasks/R3_GPU_BATCH_RUNBOOK.md).

The [B3 cluster launcher](scripts/README.md#b3-cluster-launcher) provides a CPU dry-run and separately confirmed six-service loopback HTTPS smoke. CPU/source evidence does not qualify GPU inference or editing quality. B3 live is not qualified on one 8 GB GPU, and no R2 live run completed a job. An earlier run failed on the correction child (fixed in `e5937a5`). Two later runs proved teardown. The first (run `20261005T220556Z`) started all six services, passed every keyed TLS boundary check, SDXL service concurrency and Images Edit qualification, then failed at the probe stage (`probe_refused`; the VLM log records `descendant_startup_model_load_refused`, reasoned as six-service VRAM co-residency). After the opt-in `lease_budget_policy: best_effort` was added (decision 150), the second run (2026-10-06, `boundary_refused`) again passed the key, TLS, plaintext-refusal and wrong-key checks for all six services and the idle-lease check for the four GPU services; the VLM model load was refused after its 30 s GPU lease wait, so job 0 ended `incomplete` and job 1 was cancelled. User decision 152 records B3 live as not qualified on one 8 GB GPU and moves the residuals to R3. See [tasks/archive/closed-20261231/R2_FINAL_GPU_PHASE_B_TASK.md](tasks/archive/closed-20261231/R2_FINAL_GPU_PHASE_B_TASK.md) (Parts 3, 4 and 4b).

For WP8 matched editor evaluation, see the [harness architecture](docs/architecture.md#wp8-matched-editor-evaluation-harness-r2-p7) and [operator commands](tests/CPU_GPU_TEST_PLAN.md#wp8-editor-comparison-operator-run). WP8 is accepted in CPU/source scope and ran live in `wp8-final-e` (report v001, delivered as a private artifact). Scoring is complete; run accounting and lifecycle are incomplete: 9 thinking-arm planner-only rows are unpaired, and in `wp8-final-e` Qwen-Image-2.1 is partial (one candidate) after a release-check stop. FLUX.2 Klein produced the only visually accepted candidates; no SDXL candidate was accepted. The reduced rerun `wp8-final-q` (decision 150: seven cases, SDXL as the base control, Qwen-Image-2.1; report v001, delivered as a second private artifact) completed scoring and lifecycle but not run accounting, and `comparison_complete` is false: Qwen C01 and C10 timed out at the correction pipeline's 300 s support deadline and stop at `candidate_outcome_not_retry_safe`, which the report allowlist does not accept yet. The primary scorer judged 0 of 11 SDXL and 3 of 11 Qwen-Image-2.1 emitted images visually acceptable. The deadline fix is on the unmerged R3 branch `r3-deadline-20261006`. See the [phase E record](tasks/archive/closed-20261231/R2_FINAL_GPU_PHASE_E_TASK.md) and the [Qwen rerun record](tasks/archive/closed-20261231/R2_QWEN_RERUN_TASK.md). Earlier runs `wp8-final`, `-b`, `-c` and `-d` are preliminary and kept as evidence.

The [requirement planner](contracts/REQUIREMENT_PLANNER.md) supports the committed v5/v15 profile setting and a standalone v6/v16 opt-in. The [acceptance note](docs/note/R3-planner-v16-binding.md) records the offline replay and live evidence limits. The [R2 binding report](tasks/archive/closed-20261231/R2_PLANNER_BINDING_TASK.md) records the historical v3/v4 extension and WP10 result.

Documentation release **0.15 (English)**. Foundation package **0.1.0**. Application wire schemas **0.5 and additive 0.6**. Runtime prompt revision **V06**. Updated **2026-09-19**.

This repository contains the task specification, system design, runtime prompts, the delivered Sprint 1 foundation, Sprint 2 Qwen vision audit, Sprint 3 SAM 3 segmentation service and Sprint 4 editor/verification/correction slice. Sprint 5 remains in quality testing after the pre-registered C06 closure produced no candidate that passed both automated and human review. Sprint 6 implements immutable knowledge/import/store contracts, managed and external embedding boundaries, exact hybrid retrieval, frozen reference bundles, schema 0.6 evidence binding, a bounded `knowledge-v1` curator API and a full React/TypeScript curator SPA. The current R1 development profile wires real index/retrieval/bundle routes to the concrete knowledge service, but no curator-approved corpus or activated benchmarked index exists: these routes fail closed when prerequisites are absent. The user-approved 400-record multi-domain corpus, bilingual retrieval benchmark, live external compatibility and D7 region/conflict review plus SPA integration are still release gates. The D7a backend now defines additive durable curation records and guarded mutations; see [the backend wire contract](docs/knowledge-platform.md#d7a-durable-curation-backend). Ignored model/runtime/run files may be created locally; credentials and private evidence are never committed.

## Start here

R3-E2E acquisition, the approved prompt registry and offline ADD human review use
the [evaluation tooling and commands](scripts/r3_e2e/README.md). CPU/source checks
remain separate from live acquisition, GPU and quality qualification.

Decision-712 edit second-reader runner: `scripts/edit712_run.py` (`plan` is the default and sends nothing; `run --live` makes labelled live Haiku calls in ledger window `c11-edit712`, capped at the profile's 135 calls). Its overlay is `configs/overlays/c11-haiku-laptop-edit.example.yaml`; see `configs/README.md`.

Gemini reference discovery now requires current hash-bound influence evidence. Checked-in routes advertise zero references until the PM runs and binds the approved D2 v4 per-slot intervention qualification (per-run nonce palette; baseline plus one single-slot change per reference, five calls, one reserved) for the same mask profile, canonical ledger instance and adapter settings. The report goes stale after almost any later commit to the hashed scope, so freeze source first. See [the bounded PM runbook](docs/editors.md#d2-reference-influence-gate-and-pm-command); this CPU candidate makes no new cloud, quality or preservation claim.

Read [AGENTS.md](AGENTS.md) or [CLAUDE.md](CLAUDE.md) first; both contain the same complete working rules. Then inspect the actual target codebase, read the [design index](docs/README.md), [contracts](contracts/README.md), and [prompt registry](prompts/README.md), and prepare the detailed [implementation plan](tasks/IMPLEMENTATION_PLAN.md). Runtime tasks use the blocking [agent task template](tasks/AGENT_TASK_TEMPLATE.md) and must reconcile their settings against the applicable [Sprint 5](tasks/archive/closed-20261231/SPRINT5_CONFIGURATION_AUDIT.md) or [Sprint 6](tasks/archive/closed-20261231/SPRINT6_CONFIGURATION_AUDIT.md) configuration audit.

Decision 114 selects a [separate two-reference experiment](docs/editors.md#d2-diagonal-two-experiment-decision-114): diagonal baseline, then only slot-2, at most two additional calls. Its schema 6 report never qualifies a route, even on a pass. The failed four-reference baseline must never be repeated; independent review and PM live execution remain pending.

All repository-authored content is English. The agent's conversational replies follow the user's current chat language, as specified in AGENTS.md and CLAUDE.md. Original multilingual inputs remain valid application data.

## Project goal

Add a correction phase after an existing prompt-enhancement and diffusion-generation service. Since R3 the repository also provides its own generation (Images Generations per model, decisions 185, 188a; see [Generation pipeline](docs/generation-pipeline.md)); correction still never replaces an upstream generator. Given the mandatory original prompt and generated image, plus an optional non-authoritative enhanced prompt, applicable references and user policy, detect unmet visual requirements, plan only the necessary changes, perform generative editing, and verify both requirement completion and preservation. Prompt content may arrive as natural language, tags, JSON, XML or another caption representation and must retain its raw evidence.

Required components:

- Qwen3.5-2B GGUF with its multimodal projector, accessed through the OpenAI Python client and a configured managed or compatible external endpoint.
- SAM 3 image concept segmentation through Hugging Face Transformers, using Sam3Model and Sam3Processor.
- Gemini editing through the Google GenAI SDK and a separate real local editor backend.
- Semantic retrieval when useful. Wire schema 0.5 retains its public fields; release 0.8 implements internal binding, identity, component, context-only, illustration, negative, verification-only and placement-guide roles without silently changing that wire schema.

The scope includes clothing details, general objects, buildings, landscapes, actions, interactions, missing objects, and whole-scene conditions. It is not a clothing-slot engine, an exact-keyword database lookup, or an asset-pasting tool.

Windows and Linux are both required project platforms. Shared contracts and service APIs remain OS-neutral; native model-service artifacts, accelerator builds and live evidence are selected and reported per platform.

The R2 D5 candidate adds dedicated Linux subreaper guardians for managed editor
compute and FLUX/Qwen HTTP qualification, with caller-death cleanup and explicit
descendant reaping proof. Windows keeps Job ownership. Linux CPU process tests and
GPU live qualification remain `not_run` locally; see [the task](tasks/archive/closed-20261231/R2_D5_LINUX_CONTAINMENT_TASK.md)
and [design evidence](docs/note/N050-linux-editor-subreaper-ownership.md).

R3 SQLite driver selection requires the approved project-local pysqlite3 0.6.1 wheel and explicit policies; [setup and qualification limits](docs/note/sqlite-driver-part1.md). Correction-job wiring remains part 2.

## Repository map

```text
image-correction-agent-repo/
  README.md
  AGENTS.md
  CLAUDE.md
  implementation-notes.md
  tasks/archive/   (closed history, moved verbatim)
  pyproject.toml
  requirements.txt
  requirements-dev.txt
  requirements-sam3-cpu-ci.txt
  requirements.lock
  src/image_correction/
    audit_plan.py
    audit_service.py
    llama_build.py
    model_artifacts.py
    qwen_client.py
    qwen_service.py
    qwen_smoke.py
    concurrency.py
    masking.py
    sam3_adapter.py
    sam3_client.py
    sam3_contracts.py
    sam3_parity.py
    sam3_process.py
    sam3_process_ownership.py
    sam3_service.py
    sam3_smoke.py
    sam3_worker.py
    sam3_worker_protocol.py
    editor_contracts.py
    edit_compiler.py
    gemini_editor.py
    local_editor.py
    editor_service.py
    editor_client.py
    editor_process.py
    editor_worker.py
    editor_smoke.py
    resource_envelope.py
    openai_embeddings.py
    openai_images_editor.py
    knowledge_contracts.py
    knowledge_import.py
    knowledge_store.py
    managed_embeddings.py
    qwen_embedding_backend.py
    knowledge_index.py
    reference_retrieval.py
    reference_bundles.py
    reference_pipeline.py
    knowledge_api.py
    knowledge_server.py
    external_openai_services.py
    correction_pipeline.py
    correction_api.py
    correction_composition.py
    support_assembly.py
    technical_verifier.py
    visual_verifier.py
    visual_composition.py
    result_gate.py
    evaluation_cases.py
    sprint4_evaluation.py
  .secrets/README.md
  docs/
    README.md
    architecture.md
    sam3-transformers.md
    masking.md
    qwen-vlm.md
    editors.md
    model-storage.md
    dependencies-and-environments.md
    gpu-execution.md
    dev-8gb.md
    note/
      README.md
      NOTE_TEMPLATE.md
      N001-baseline-source-register.md
      N002-v06-working-decisions.md
      N003-reference-knowledge-architecture.md
      N004-service-runtime-and-quality-gates.md
      N005-sprint1-dependency-verification.md
      N006-qwen35-2b-gguf-service-planning.md
      N007-sprint3-sam3-transformers-planning.md
      N008-sprint4-editor-and-correction-planning.md
  contracts/
  prompts/
    vlm/
    sam3/
    editor/
  configs/
    dev.yaml
    linux-h200.yaml
    external-qwen.example.yaml
    external-sam3.example.yaml
    external-editor.example.yaml
    artifacts/
  frontend/
  examples/
  tasks/
  tests/
  scripts/README.md
  models/README.md
  CHANGELOG.md
  HANDOFF_STATUS.md
  SOURCE_MAP.json
  MANIFEST.json
  .gitignore
  .github/workflows/cpu-ci.yml
```

## Handoff message for the coding agent

> Read README.md, AGENTS.md, and CLAUDE.md. Inspect the actual codebase, clarify ambiguous requirements before dependent work, verify library APIs, and record relevant research under docs/note/ with its index updated. Prepare the detailed implementation plan before coding. Implement the correction specification using local Qwen3.5-2B GGUF, SAM 3 through Transformers, and both Gemini/local editor backends. Use a virtual environment exclusively. Run bounded CPU tests in the agent environment and provide configurable Single-GPU/Multi-GPU smoke scripts. Keep implementation-notes.md and documentation current. Report real test evidence and push completed work only to the confirmed, authorized GitHub destination. Do not substitute mocks for live inference or silently change capability requirements.

## Three different execution environments

| Environment | Purpose | Default approach |
|---|---|---|
| Coding-agent environment | Implementation and lightweight tests | CPU-only, isolated virtual environment, small fixtures, no automatic paid calls or large downloads. |
| User's development machine | Real integration and quality checks | RTX 5070 with an 8GB VRAM limit; incompatible heavy stages do not coexist, while each active service supports bounded concurrent work. |
| Later server | Deployment validation and performance | One Linux L40S is the current R-261 target. Check [rental readiness](tasks/R3_L40S_READINESS.md) and the [operator procedure](docs/note/N079-vast-gpu-host.md#transfer-and-credentials) before provisioning. Future multi-GPU deployments select service GPUs through configuration and dynamically dispatch independent batches. |

CPU CI covers Windows and Linux. The development GPU runs on Windows. The Linux L40S gate has one 480-minute limit including provisioning, staging, model setup, evidence collection and teardown. The operator owns instance destruction.

Do not treat these as interchangeable. A CPU mock is not a SAM inference test; Gemini success does not validate the local editor; an H200 does not repair an unsupported mask interface.

## Read by task

| Task | Start with |
|---|---|
| Architecture and invariants | [Architecture](docs/architecture.md) |
| Application schemas | [Data model](contracts/DATA_MODEL.md), [AuditPlan](contracts/AUDIT_PLAN.md) |
| Mask generation and composition | [SAM 3](docs/sam3-transformers.md), [masking](docs/masking.md) |
| VLM and editor adapters | [Qwen](docs/qwen-vlm.md), [editors](docs/editors.md) |
| Configuration and model setup | [Configuration](configs/README.md), [model storage](docs/model-storage.md) |
| Deploying services on separate hosts/clusters | [Deployment guide](docs/deployment.md), [deployment containers](docs/deployment-containers.md) |
| Sprint 6 knowledge/retrieval/curator | [Knowledge platform](docs/knowledge-platform.md), [retrieval](docs/retrieval.md) |
| Isolated dependencies | [Environment policy](docs/dependencies-and-environments.md) |
| CPU/GPU execution | [Development resources](docs/dev-8gb.md), [GPU execution](docs/gpu-execution.md) |
| Research and decisions | [Note index](docs/note/README.md), [implementation notes](implementation-notes.md) |
| Acceptance and reporting | [Acceptance](tests/ACCEPTANCE.md), [CPU/GPU tests](tests/CPU_GPU_TEST_PLAN.md) |
| Progress and delivery | [Project context](tasks/PROJECT_CONTEXT.md), [plan](tasks/IMPLEMENTATION_PLAN.md), [status](tasks/STATUS.md), [decisions index](tasks/DECISIONS_INDEX.md), [PM dispatch policy](tasks/PM_POLICY.md), [archive of closed history](tasks/archive/), [Sprint 5 audit](tasks/archive/closed-20261231/SPRINT5_CONFIGURATION_AUDIT.md), [Sprint 6 audit](tasks/archive/closed-20261231/SPRINT6_CONFIGURATION_AUDIT.md), [Git delivery](tasks/archive/closed-20261231/DELIVERY_CHECKLIST.md) |

## What changed in release 0.15

Sprint 6 adds immutable typed knowledge, secure JSONL/asset-bundle import, a project-local SQLite WAL store, managed and external embedding boundaries, atomic FTS5/exact-cosine retrieval snapshots, deterministic applicability/provenance/rights gates and frozen editor/cloud/verifier reference bundles. Additive application schema 0.6 binds redacted prompt evidence and an optional bundle identity without changing schema 0.5 behavior.

The new `knowledge-v1` curator API and loopback service expose only implemented capabilities, enforce bounded concurrency/deadlines/payloads, ETags and idempotency, and require an injected authorizer for trusted-gateway deployment. The React/TypeScript/Vite curator uses a same-origin public runtime document, project-local pnpm/cache/temp/browser/build paths and no browser secrets. See [the knowledge platform guide](docs/knowledge-platform.md) and [Sprint 6 test report](tests/SPRINT6_TEST_REPORT.md).

Sprint 6 remains `TESTING`: no record is production-active until a curator approves it, and the 400-record pilot spanning Vietnamese police/army/navy uniforms, Hanoi and other landmarks, and varied foods, retrieval metric thresholds and live external embedding evidence remain open. The exact managed Qwen3-Embedding checkpoint now passes a bounded Windows/RTX 5070 semantic, microbatch and zero-after-close VRAM smoke; that four-case result is not the corpus benchmark. Sprint 5 also remains `TESTING` because the C06 SDXL candidate failed semantic preservation and the more natural Gemini candidate failed the mandatory canvas contract.

The correction gate is now language- and format-neutral: the application segments tags, JSON, XML and prose and owns every span, while Qwen quotes segment text, labels kinds and reports grammar-bound observations that the application assembles into the unchanged audit plan and verification report (`requirement_planner.audit_protocol`, `verification.protocol`). A durable-service run now reaches SAM 3, SDXL, technical and visual verification after agent review under user delegation; both live SDXL candidates were correctly rejected, so no corrected image has been accepted yet. See [N026](docs/note/N026-language-neutral-planner-observation-audit.md).

### Previous release 0.14

Sprint 5 removes implicit editor and requirement-planner activation from `RuntimeSettings`: active planner, Gemini and managed/external editor profiles must declare their complete settings, and external editor identity is bound by reviewed request/response capabilities instead of an ignored local backend field. The blocking configuration gate requires every runtime task to record configuration impact, non-default override/failure evidence and retained-literal classification. The current audit is persisted in `tasks/archive/closed-20261231/SPRINT5_CONFIGURATION_AUDIT.md`.

FLUX resource controls now expose a 6 GiB total VRAM budget with a 1 GiB reserve, a 16 GiB process-tree RAM watchdog and disabled prefetch in the development profile. The final explicit-prompt live run records 4,868 MiB peak board use, 15,450,628,096 bytes peak process-tree RSS and complete teardown. A separate private live service qualification admits two independent callers into one compatible batch and returns GPU memory to 0 MiB after shutdown; neither run establishes pixel-exact preservation or production capability.

### Previous release 0.11

Sprint 4 implements a shared editor gateway whose orchestration contract does not depend on SDXL, Gemini, or future Qwen Image Edit/FLUX.2-specific arguments. Gemini uses the exact `gemini-3.1-flash-lite-image` hosted model with a project-owned paid-call budget, an application no-resubmission policy and separate instruction-only versus soft-guide capabilities. N009 records that the pinned SDK's internal retry translation was not observed correctly and must be repaired before another live call. The local path uses the exact SDXL Inpainting 0.1 Diffusers snapshot, native white-means-edit masks, transient process ownership, compatible micro-batching and provider-neutral HTTPS transport for externally deployed services.

The correction slice now imports only context-validated, explicitly reviewed and frozen plans; assembles existing/host/placement/global support; binds references and preservation permissions; runs at most one edit; retains the raw candidate; performs deterministic technical checks and bounded Qwen/replay visual verification; and returns application-owned no-op, review, unsupported, failed, not-completed or passed-automated-check statuses. A pre-registered correction API accepts concurrent multipart requests without reconstructing trusted `SkipValidation` objects from untrusted JSON. Each execution ID is an atomic one-shot authorization: duplicate concurrent or later submissions are rejected, while distinct reviewed execution IDs may overlap.

Real Windows/RTX 5070 evidence qualifies the SDXL runtime and a two-request service micro-batch while proving transient child teardown. Qwen-first C01-C14 evaluation exposed the intended quality boundary: every case received a response, but no plan covered the full trusted semantic ledger. The Luna simulation produced valid V06 shapes, but no edit route passed the hidden semantic gate after one answer-key-blind self-review; simulation remains non-production replay evidence. A minimum two-call Gemini A/B run reached the provider concurrently but returned two generic failures without candidates. The application made no further logical calls; N009 records why the provider status and possible SDK-internal retries were not observed. Linux/H200 and physical multi-GPU evidence remain separate gates.

All offline/self-hosted GPU services must use every explicitly selected compatible GPU. Qwen supports replica-per-GPU throughput and validated llama.cpp sharding modes; SAM and SDXL dynamically dispatch across one worker per selected GPU and micro-batch within each worker. CPU tests simulate multi-device overlap, but do not certify physical multi-GPU inference.

Release commit `afce027740763d68d9672816480311abcde92fbd` passed the explicitly enforced 85% coverage gate in Actions run `34706328867`: Windows passed 1,022 tests with one platform skip at 85.08%, and Ubuntu passed 1,018 tests with five platform skips at 85.02%. Both jobs also passed install, Flake8, Ruff, strict mypy, compileall and synchronized-rule checks.

### Previous release 0.10

Sprint 3 implements SAM 3 image concept segmentation through the exact pinned `facebook/sam3` Transformers snapshot. It adds text, positive/negative box and combined prompts; original-canvas masks; conservative instance selection; host, placement, global and protected edit-support gates; shared/uncached feature parity; and a common bounded concurrency scheduler. Managed and arbitrary compatible external services use the same versioned multipart/JSON contract without shared filesystem paths or silent fallback.

Managed SAM inference now runs in transient compute children. The lightweight parent uses a Windows kill-on-close Job Object or Linux parent-death/process-group ownership, project-local offline cache/temp/JIT paths, bounded framed JSON IPC and finite terminate/kill/reap escalation. This prevents a persistent API process from retaining the roughly 3.8 GB native working set observed with logical in-process unload. Qwen was also retrofitted to two parallel llama.cpp slots and reference-counted service leases.

The final Windows/RTX 5070 SAM run passed text, positive box, text plus negative box, multi-instance, no-detection, occlusion and a compatible two-request batch. Continuous sampling observed a 3,768,426,496-byte peak child working set and 2,994 MiB peak board VRAM; all seven compute generations exited and were reaped, the parent returned to about 61 MB, and board use returned to the 0 MiB baseline. Cached/uncached masks reached minimum binary IoU 0.999703 with exact statuses, counts, boxes and BF16 scores. The Qwen concurrency gate observed 4.659 seconds of overlapping request time across two slots and stopped the server after the final lease.

### Previous release 0.9

Sprint 2 Qwen Vision Audit is implemented on top of the Sprint 1 foundation. It adds immutable Qwen/projector and official llama.cpp manifests, atomic project-local downloads, a Windows release-bundle path, a Linux source-build path, strict remote-service configuration, image-bearing OpenAI transport, full AuditPlan validation, bounded schema repair, private raw-response ownership and stop-on-idle service supervision.

The approved Windows profile uses the 25-layer full-GPU model path, GPU projector, 1,024 image tokens and server-level reasoning disabled. A real RTX 5070 image-dependence test distinguished a fox from a car, and a real minimal V06 audit returned a validated no-op. Both tests stopped the owned server and returned observed board VRAM to zero. Extended tests exposed omitted negation/missing-object obligations and repetition to truncation, so the 2-bit model is not accepted as the sole production requirement planner. The Hugging Face repository was public, so no token was read; Gemini was not called.

The public application wire schema remains 0.5 and runtime prompt IDs remain V06. Rich prompt/reference structures are internal foundation models rather than undocumented wire fields. See [CHANGELOG.md](CHANGELOG.md) and the [Sprint 1 test report](tests/SPRINT1_TEST_REPORT.md).

## Using this repository

Use Python 3.12 and the project `.venv`. Before creating/installing, set process `TEMP`, `TMP` and `PIP_CACHE_DIR` to `.tmp` and `.cache/pip` below the project root. Install `requirements-dev.txt`, then install the package with `.venv\Scripts\python.exe -m pip install --no-build-isolation -e .`; always invoke pip through the project interpreter. `requirements.lock` preserves the Sprint 2 foundation snapshot and intentionally does not absorb later CPU-CI-only pins such as NumPy. `requirements-sam3-windows-cu130.lock` records the tested extended Windows SAM runtime in the same compatible `.venv`. Ignored wheelhouses contain this machine's staged wheels and are not portable Linux evidence.

Run the read-only checks with `.venv\Scripts\python.exe -m image_correction doctor --project-root . --config configs/dev.yaml`, verify already-present artifacts with the `qwen-bootstrap`, `sam3-bootstrap`, `editor-bootstrap` and `embedding-bootstrap` commands, then run `.venv\Scripts\python.exe -m pytest`. The loopback knowledge service can be started with `.venv\Scripts\python.exe -m image_correction knowledge-serve --project-root . --config configs/dev.yaml`; startup does not load an embedding/editor model, but the development profile wires index/retrieval/bundle routes to concrete lazy embedding and store components. Without approved active records and a valid index, those operations fail closed. `editor-live-smoke-manifest` writes the hash-bound SDXL smoke request manifest, and `scripts/verify_evidence_bindings.py` and `scripts/check_evidence_composition.py` check bound evidence read-only. `sam3-live-smoke`, `qwen-concurrency-smoke`, `editor-live-smoke`, `sdxl-service-qualification`, `embedding-live-smoke` and `python -m image_correction.sam3_parity` are explicit live gates whose image/output paths must remain below `runs/`. Gemini correction qualification remains an application-injected reviewed request set, not a generic CLI. The opt-in `python -m image_correction.gemini_planner_protocol_probe` was used only for earlier approved same-ledger diagnostics and is not a correction evaluation command. The R1 Gemini planner ledger is now 12/12 exhausted; the separate image-edit ledger is 4/5. No additional planner call is authorized. Add `--download` only for an explicitly permitted acquisition and `--use-hf-token` only when authentication is actually required. Linux uses `.venv/bin/python` with `configs/linux-h200.yaml`. See [scripts](scripts/README.md) and the [dependency policy](docs/dependencies-and-environments.md).

## Remaining decisions

Actual generator response details, approved production reference records/rights, per-deployment edit permissions and production performance targets still need confirmation when they block a later operation. The managed embedding candidate is pinned, but its real Vietnamese quality benchmark remains open. Linux/H200, a quality-accepted hosted Gemini correction and physical multi-GPU validation also remain outstanding. Do not ask again about Windows 11/32 GB/RTX 5070 8 GB development hardware, the single-H200 target, the selected Qwen/SAM/SDXL/Gemini directions, provider-neutral service contracts or the requirement for both editor backends.

## Evidence boundaries

Release 0.15 retains the delivered CPU foundation and bounded Windows/RTX 5070 Qwen, SAM, SDXL, private-FLUX and managed-Qwen-embedding evidence while adding CPU/browser-verified Sprint 6 contracts. These results do not certify a reviewed corpus, corpus-level Vietnamese retrieval quality, a live external provider, Linux/H200, physical multi-GPU execution or production load/SLA. See the [Sprint 5 report](tests/SPRINT5_TEST_REPORT.md), [Sprint 6 report](tests/SPRINT6_TEST_REPORT.md), [knowledge platform guide](docs/knowledge-platform.md), [N014](docs/note/N014-sprint6-knowledge-and-embedding-sources.md), [N015](docs/note/N015-qwen3-embedding-managed-backend.md) and [HANDOFF_STATUS.md](HANDOFF_STATUS.md).

D3 CPU/source candidate (2026-10-01): managed Klein 4B distilled and Qwen-Image-2.1 have explicit offline safetensors snapshot and single-transformer component selections, documented in [N011](docs/note/N011-multi-format-editor-model-loading.md) and [editors](docs/editors.md). Commented example overrides preserve current GGUF profiles. The new layouts load only in workers. R2 P4a replaced the blanket `qualification_required` refusal with a package identity check: every FLUX.2 and Qwen-Image-2.1 report records its package identity, and each loader refuses evidence of another package. Served Images Edit still refuses a safetensors listener, and D3 live qualification is `not_run` ([N052](docs/note/N052-qwen21-references-and-package-identity.md)). Qwen ComfyUI selection is refused pending verified official provenance. Existing GGUF routes also require fresh qualification after these source changes; historical evidence is preserved. Synthetic CPU acceptance does not certify editing quality. See the [D3 task report](tasks/archive/closed-20261231/R2_D3_EDITOR_LOADER_LAYOUTS_TASK.md).


## D5 Attempt 2 lifecycle boundary

Failed launches retain ownership and cannot restore adapter health without done/reaped proof and guardian exit zero. Initial TERM/KILL escalation uses the configured absolute cleanup window. After unverified reporting the guardian stays alive and continues SIGKILL/adoption/reaping until ECHILD. Linux live execution remains not_run locally. Other Linux paths still use process groups: base FLUX qualification (`flux2_smoke`), `editor_smoke`, `sam3_process` and Qwen acquisition (`qwen21_acquisition`). D5 does not claim containment proof for those paths.

Each active VLM role selects one named backend through `vlm_role_backends` (decision 1011). Roles can share a backend. The service warns once per shared group and records it with the job. A failed role reports its failure without switching models. Planner, audit and verification retain their respective capability, budget and trust checks. See the [configuration guide](configs/README.md) and [role binding note](docs/note/R3-vlm-role-backends.md).

Text-to-image jobs (stage machine, terminals, resume policy, enhancement deadline, Gemini route, generation verifier selection) are described in [docs/generation-pipeline.md](docs/generation-pipeline.md); committed profiles keep the pipeline disabled.

Qwen-Image-2.1 also exposes an independently qualified Images Generations route and client; see [N072](docs/note/N072-qwen21-images-generations.md) for configuration and the operator GPU smoke. The shipped generation profiles remain disabled.
