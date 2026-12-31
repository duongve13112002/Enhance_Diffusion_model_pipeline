> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SCALE-DESIGN (decision 371; also 364, 366; R-254, R-255, R-261)

Design note for scalable microservices: scale to zero, in-host scaling, scale-out replicas, autoscaler signals, vLLM/SGLang backends, AWS mapping (design only). Role: researcher and note author (Sonnet 5.5). Documentation only. Brief: `.tmp/pm-state/briefs/scale-design.full.md` (PM main checkout). Writes only: `docs/note/R3-service-scaling-design.md`, one row in `docs/note/README.md`, this file.

**Configuration impact:** None. Documentation only; every field name in the note is a proposal and no source, test, config or profile changes.

## Step 0 (decision 336; awaiting PM approval)

### 1. Unknowns and failure modes

- **Overlap with `docs/note/R3-service-resources-audit.md`** (already has per-service inventory, resource block, B0-B5). Failure mode: restating it. Plan: link it, add only the lifecycle/state/replication/signal columns it lacks, and give new batches that extend B0-B5 rather than replace them.
- **Service surface differs by service.** Code scan shows health/service-info routes in `api.py`, `dino_server.py`, `editor_service.py`, `embedding_server.py`, `knowledge_api.py`, `qwen_service.py`, `sam3_service.py`, `vlm_gateway.py`; queue depth, `Retry-After`, draining and idempotency terms appear in `correction_jobs*.py`, `generation_jobs*.py`, `editor_service.py`, `dino_service.py`. I have not yet read these, so "what exists" is unverified until step 2 below.
- **Stateful parts to locate with file:line:** correction store and job ledger (`correction_jobs.py`, `generation_jobs.py`, SQLite driver), knowledge store, `gpu_lease.py` (host-local OS lock, cannot span hosts), Haiku daily/USD counters, editor/VLM replica pools inside correction.
- **Paid-call retries:** must read the Gemini, Claude (Haiku) and count-route clients to state exactly which calls are ambiguous-after-send.
- **Vendor docs drift:** vLLM, SGLang, llama.cpp, AWS, KEDA pages change; every claim gets URL, version and fetch date. If a page cannot be fetched or a version is not shown, the claim is labelled `[A]`, not guessed. Installed/pinned llama.cpp (b10883) flags are not verifiable without running it (not allowed): `[A]`.
- **Windows 8 GB dev machine:** vLLM and SGLang are not native on Windows (the PaddleOCR note says Docker only); the note must keep them as optional Linux/H200/AWS backends and not claim 8 GB support.
- **Rule conflicts:** CLAUDE.md section 6 (everything under the project root, no OS cache) vs container/cloud images; section 8 (no shared filesystem, HTTPS and service keys) vs load-balancer TLS termination. The note states both as constraints on the AWS mapping, with no spend or infrastructure files (decision 371).
- **Hooks/CI:** `doc_budgets.json` limits live-doc size in characters; I will check the budget for `docs/note/` and the note index row before writing and keep the note lean.

### 2. Questions (ranked, with proposed answers)

1. **Replica model for stateful services:** an external-store interface (`JobStore`, `KnowledgeStore`, `BudgetLedger`, `GpuLedger`) with the current SQLite/file driver as the only implementation and a hard refusal of `replicas > 1` until a networked driver exists? Proposed: yes; the note names the interfaces, no driver is designed.
2. **Client dispatch:** support an endpoint list with client-side capacity/health dispatch (matches 364/366 in-host dispatch) as the primary mode, and treat one load-balanced URL as the same list with one entry? Proposed: yes.
3. **Autoscaler signal shape:** one new versioned `GET /v1/capacity` (queue depth, in-flight, slots, draining flag, optional Prometheus text at `/metrics`) plus `/v1/health` (liveness) and `/v1/ready` (readiness) per service, extending the existing `/v1/service-info`? Proposed: yes; the note drafts the JSON, the batch plan implements it.
4. **vLLM/SGLang scope:** design as optional `backend: llama_cpp | vllm | sglang` for the VLM gateway first, and for embedding/reranker/OCR recognition where their servers apply; not for diffusion editors (they use diffusers/WeeLLM)? Proposed: yes.
5. **Scale-to-zero on AWS:** document what an external autoscaler (KEDA on EKS, ECS service autoscaling) can and cannot do for GPU services (cold start = model load, minutes), and require a client-visible `starting` readiness state, not an in-service sleep? Proposed: yes.

### 3. Plan and finish checks

Steps (two task-file lines each under `## Steps` after approval):

1. Read repo evidence: audit note, `docs/gpu-execution.md`, `contracts/README.md`, service-info and health routes, job stores, lease, budget counters, retry code (Grep/Read only, cite file:line).
2. Fetch primary docs (WebFetch/WebSearch, docs only): vLLM serving/engine args/health/metrics/multimodal/parallelism; SGLang server args/health/metrics; llama.cpp server health and slots; AWS ALB target-group health checks, ECS and EKS GPU scheduling, KEDA scale-to-zero. Record URL, version, fetch date.
3. Write `docs/note/R3-service-scaling-design.md` with items 1-7 for correction, VLM gateway/llama-server, SAM 3, editors (SDXL, FLUX.2, Qwen-Image, Gemini), knowledge, embedding, DINO, reranker, OCR (`ocr-v1` readers); research evidence table; batch plan with ordering, acceptance checks and configuration-audit keys; at most 5 ranked open questions with defaults.
4. Add the index row in `docs/note/README.md`; check `doc_budgets.json` and link validity.
5. Remove my scratch under `.tmp/r3-scale-design/`; verify with `git status` that only the three allowed files changed.

**Finish line (checkable):** (a) note has sections for items 1-7 and a service-by-service table where every row cites at least one `file:line` or states `no code`; (b) research evidence table has URL, version and fetch date for each of vLLM, SGLang, llama.cpp, AWS and KEDA, and every claim carries a code-inspection, documented or assumption label; (c) batch plan lists ordering, acceptance checks and audit keys per batch; (d) at most 5 open questions with defaults; (e) index row added; (f) `git status` shows only the three allowed paths; (g) no processes started, no network beyond documentation reads.

`not_run` (planned): all tests, lint, mutants and any live probe, because the task is documentation only and starts no server, GPU or model.

## PM approval (Step 0)

Q1-Q5 yes. Q3: align names with what services already expose (the `ocr-v1` front, commit `4db16e03`, `ocr_server.py:224-266`, `ocr_service.py:104-127`) and propose one shared shape the other services adopt.

## Steps

1. Evidence read (code): OCR front `/health` public (`PUBLIC_HEALTH_PATHS` `service_boundary.py:42`), keyed `/ready` 503 when not serving or stranded + `capacity()` body, `/v1/service-info` with `replicable`, signal routes outside the cap (`ocr_server.py:44-46,160`). Other services: correction `/health/live`+`/health/ready` (`correction_api.py:338-348`, ready = resolver configured only), jobs API `/health/live` only (`correction_jobs_api.py:899`), editor `/health` + keyed `/v1/service-info` (`editor_service.py:1983-2045`), SAM `/health` + keyed service-info (`sam3_service.py:1036-1071`), VLM gateway `/health` + `/v1/models` + service-info (`vlm_gateway.py:238-264`), embedding `/health` (503 on stranded lease) (`embedding_server.py:320-368`), DINO `/health` + service-info (`dino_server.py:230-260`), knowledge `/health` (`knowledge_api.py:811-844`). No `Retry-After` anywhere; 429 `overloaded` on SAM/editor/VLM.
2. Evidence read (state): SQLite stores `CorrectionJobStore` (`correction_jobs.py:555`), `GenerationJobStore` (`generation_jobs.py:381`), `KnowledgeStore` (`knowledge_store.py:203`), `ClaudeCallLedger` (`claude_call_ledger.py:149`), `GeminiCallLedger` (`gemini_call_ledger.py:87`); startup `recover_interrupted` ends every non-terminal job without an owner token (`generation_jobs.py:689`, `correction_jobs.py:2974`, `correction_jobs_api.py:489`, `generation_pipeline.py:1252`) = a second replica would fail the first one's live jobs. GPU lease `flock`/`msvcrt` host-local, network filesystems refused (`gpu_lease.py:84-105,681-692`). Generation idempotency table (`generation_jobs.py:334,511-577`); HTTP client retries 429/502/503/504 and treats non-429 as unknown (`generation_http_client.py:69,617-659`); Gemini never retries ambiguous 5xx (`gemini_editor.py:805`), third-party Images Edit forbids `transport_retries` (`openai_images_editor.py:553`); Claude ledger counts `ambiguous` as spend (`claude_call_ledger.py:57`).
3. Evidence read (VLM): llama-server command (`qwen_service.py:175-216`), readiness probe `/health` status ok + `/v1/models` alias (`qwen_service.py:242-266`), on-demand lease start/stop, least-reserved replica pick with failure cooldown (`qwen_service.py:702-805`), gateway admission cap `max_concurrent_requests <= replicas*parallel_slots` (`config.py:1544`).
4. Docs fetched 2026-10-15 (see note section 9): vLLM latest docs (serve args, metrics, multimodal, parallelism), SGLang docs.sglang.io (server args, native API, production metrics, vision), llama.cpp master server README, AWS ALB health checks and target-group attributes, ECS GPU / service auto scaling / task lifecycle, K8s GPU scheduling and probes, KEDA 2.21 scaling and Prometheus scaler. Gaps: vLLM `/health` semantics and data-parallel deployment page not read; SGLang `/health` status codes not documented on the page read; EKS-specific GPU docs not read (K8s upstream used); k8s probe page truncated at 100000 of 114789 chars.
5. Wrote `docs/note/R3-service-scaling-design.md` (12 sections: findings, `service-signals/1`, per-service lifecycle, replicability and stores, client dispatch and retry classes, autoscaler signals and drain, scale-to-zero vs R-261, vLLM/SGLang/llama.cpp, AWS, batches S0-S6, 5 questions, research table); added the index row in `docs/note/README.md`.
6. Checks: `not_run` for tests, lint, mutants and live probes (documentation only). No scratch created, no process started, no network beyond documentation reads. Unverified and labelled `[A]` in the note: uvicorn SIGTERM order, vLLM/SGLang `/health` status codes, llama.cpp b10883 flags, KEDA `minReplicaCount`, ALB header support. Other-service cold starts unmeasured (only SAM, N028).

## AUTO PROGRESS 2026-10-15T16:17:32+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-scale-design):
  - `## r3-scale-design-20261015`
  - `?? docs/note/R3-service-scaling-design.md`
  - `?? tasks/R3_SCALE_DESIGN_TASK.md`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-scale-design/docs/note/R3-service-scaling-design.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-scale-design/tasks/R3_SCALE_DESIGN_TASK.md`
- last assistant text: Status: research reading is done. I'm saving my findings to the task file as the hook asks, then I'll write the note.
