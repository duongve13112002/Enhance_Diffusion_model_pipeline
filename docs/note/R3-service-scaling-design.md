# R3 service scaling design (decision 371; also 364, 366; R-254, R-255, R-261)

Design only; nothing was run, installed or changed in `src/`. Labels: **[CI]** code inspection, **[D]** vendor documentation (section 12), **[A]** assumption or inference, **[P]** proposal. Paths are under `src/image_correction/` unless stated. Builds on [R3 service resources audit](R3-service-resources-audit.md) (per-service resource inventory, resource block, batches B0-B5); this note adds lifecycle, replication, signals, backends and cloud mapping, and does not repeat that inventory. All field names are proposals; no cloud account, spend or infrastructure files (decision 371).

## 1. Headline findings

1. **The `ocr-v1` front is the reference shape.** `GET /health` is public liveness, keyed `GET /ready` returns 503 unless the service is `serving` with no stranded reader and carries a `capacity()` body (`saturated`, `queue_depth`, `slots_busy`, `loaded`, `loading`), `GET /v1/service-info` carries `replicable` and the same capacity block, and signal routes sit outside the concurrency cap (`ocr_server.py:44-46,160,224-266`, `ocr_service.py:104-127`, commit `4db16e03` in `.tmp/worktrees/r3-ocr-readers`; read-only) [CI]. Every other service has only part of this (section 3).
2. **No service has a readiness route with capacity except OCR.** Correction has `/health/live` and `/health/ready` where ready only means "resolver configured" (`correction_api.py:338-348`); the jobs API has `/health/live` only (`correction_jobs_api.py:899`); every GPU service has a static `/health` and a service-info with static limits (`sam3_service.py:1036-1071`, `editor_service.py:1983-2045`, `vlm_gateway.py:238-264`, `embedding_server.py:320-368`, `dino_server.py:230-260`). Nothing sends `Retry-After`; busy is a bare 429 `overloaded` [CI].
3. **Stateless GPU services are replicable today; stateful ones are not, and nothing stops a second copy.** Startup `recover_interrupted` settles every non-terminal job without an owner token, so a second replica started against the same store fails the first replica's live jobs (`generation_jobs.py:689`, `correction_jobs.py:2974`, called at `correction_jobs_api.py:489` and `generation_pipeline.py:1252`). No instance lock exists [CI].
4. **Clients take one `base_url`.** Every client section has a single URL (`config.py:1075` VLM, `1564` segmentation, `2196` editor, `6918` DINO client) and no endpoint list [CI]. The only in-host dispatch is `QwenSupervisorPool.lease` (least reservations, failure cooldown; `qwen_service.py:748-805`), a good pattern to lift to the network level.
5. **Retry safety already differs per call class** and must stay per class under replication: the generation HTTP client retries 429/502/503/504 and treats every non-429 as "unknown" (`generation_http_client.py:69,617-659`); Gemini never retries an ambiguous 5xx (`gemini_editor.py:805`); third-party Images Edit forbids `transport_retries` (`openai_images_editor.py:553`); the Claude ledger counts `ambiguous` as spend (`claude_call_ledger.py:57`) [CI].
6. **Container GPU visibility conflicts with a current refusal.** ECS sets `NVIDIA_VISIBLE_DEVICES` for the container [D]; managed workers refuse it (`resource_envelope.py:29-69`) [CI]. A cloud profile needs an explicit rule (question 2).
7. **Load balancers cannot send our service key.** ALB health checks are configured by protocol, port, path and success codes only [D] (no header setting appears in the settings table; absence is my reading [A]). The keyed `/ready` is for our clients and autoscaler; the load balancer can use the public `/health` (question 1).
8. **vLLM and SGLang fit behind the gateway as attach-mode backends.** vLLM can reject at a queue limit with 503 "so the client can retry on another instance" [D]; both expose Prometheus queue gauges [D]. They are Linux/container servers and do not serve the 8 GB Windows profile [A] (section 8).
9. **Cold start is measured only for SAM 3** ([N028](N028-sam3-cold-start-deadline.md)): first request 12.5 s on a fresh `sam3-serve`, one 100 s outlier on Windows with a cold file cache, weights load about 2.5 s. Everything else is unmeasured, so scale-to-zero claims stay conditional until section 9 batch S6 measures them [CI/A].

## 2. Shared signal contract `service-signals/1` [P]

One shape for every service, taken from the OCR front; other services adopt it and keep their own service-info content. HTTP status is the contract; bodies are informative.

| Route | Auth | Success | Failure | Purpose |
|---|---|---|---|---|
| `GET /health` | public (`PUBLIC_HEALTH_PATHS`, `service_boundary.py:42`) | 200 `{"status":"ok","service","protocol_version"}` | 503 `{"status":"unavailable","reason"}` (reasons exist: `gpu_lease_stranded`, `backend_cleanup_failed`, `embedding_server.py:327-343`) | Liveness: restart me. Failed only when only a restart helps (stranded lease, failed cleanup, `failed`/`closed`). Never depends on load or on a model being loaded. Others return `"alive"` today; HTTP status is the contract, the word is aligned at adoption. |
| `GET /ready` | service key | 200 `{"ready":true, ...capacity}` | 503 `{"ready":false, ...capacity}` | Routing readiness: send me work. 503 when `state != serving` (`starting`, `draining`, `closed`, `failed`) or a reader is stranded (`ocr_service.py:100-102`). `saturated` does not make it 503 (OCR: `saturated` in the body); a saturated replica is alive and drains its queue. |
| `GET /v1/service-info` | service key (OCR/DINO today public; editor/SAM keyed) | identity, limits, `replicable`, `capacity`, `lifecycle` | | Discovery and identity; also states why `replicable` is false. |
| `GET /metrics` (optional) | service key | Prometheus text built from the same `capacity()` | | For Prometheus/KEDA; profile switch `signals.metrics_enabled`. |
| `POST /v1/drain` (optional, question 5) | service key | 202, then `/ready` is 503 `draining` | | Explicit drain before a stop, for orchestrators with a pre-stop hook. |

**Capacity block** (OCR names kept; counts are in the service's declared unit):
`state` (`starting|serving|draining|closed|failed`), `accepting`, `saturated`, `requests_limit|active|free`, `queue_limit|depth|free`, `slots_total|busy`, `loaded`, `loading`, plus [P] new: `unit` (`requests` or `images`), `replica_id` (random per process), `cold_start_seconds_last` and `cold_starts_total` (measured by the service, section 6), `retry_after_seconds`.

**`state: starting`** [P] is new and covers always-resident backends (vLLM, SGLang, a warm pool loading): process alive, `/health` 200, `/ready` 503. It is distinct from an on-demand service that is `serving` with `loaded: false` (OCR, SAM, editors, embedding, DINO today: ready, and the first request pays the load).

**Busy and refusal answers** [P]: 429 `overloaded`/`service_busy` and 503 while not ready carry `Retry-After` (integer seconds, from profile `signals.retry_after_seconds`) and a fixed error code; no input echoed. Signal routes never count against the request cap (OCR: `SIGNAL_PATHS` in the `OcrBoundary` ASGI middleware; the listener sets no uvicorn `limit_concurrency`, which counts idle keep-alive connections and would answer plain-text 503 on those routes).

**Adoption gap** (what each service lacks versus the table):

| Service | `/health` | `/ready` | capacity in service-info | `replicable` | `Retry-After` | Evidence |
|---|---|---|---|---|---|---|
| OCR `ocr-v1` (branch only) | yes | yes | yes | yes | no | `ocr_server.py:224-266` |
| Correction (`/health/live`, `/health/ready`) | live only | config-only | no | no | no | `correction_api.py:338-348` |
| Correction jobs / generation jobs API | live (jobs) / none | none | generation: `SERVICE_INFO_PATH` | no | no | `correction_jobs_api.py:899`, `generation_jobs_api.py:253` |
| VLM gateway | static | none | limits + `active_requests`, `replicas` | no | no | `vlm_gateway.py:238-264` |
| SAM 3 | static | none | limits + `active_endpoint_requests` + `concurrency` | no | no | `sam3_service.py:1036-1071` |
| Editor (SDXL/FLUX/Qwen-Image) | static | none | `capacity`, `active_endpoint_requests`, `concurrency`, `model_resident` | no | no | `editor_service.py:1983-2045` |
| Embedding | 503 on stranded | none | static limits | no | no | `embedding_server.py:320-368` |
| DINO | 503 on cleanup fault/closed | none | `lifecycle` snapshot | no | no | `dino_server.py:230-260` |
| Knowledge | 503 + SQLite identity | none | none | no | no | `knowledge_api.py:811-844` |

**Closed by S1 (2026-10-17, code inspection and CPU tests only):** all eight services now carry public `/health`, keyed `/ready`, the `signals` block (`replicable`, capacity) and `Retry-After`, with signal routes outside the cap. The table above is the pre-S1 gap. Wire and reasons: [contracts/README.md](../../contracts/README.md) (`service-signals/1`). Knowledge still has no service-info route (block through `/ready`); Drain closed by S2 (section 6); `starting` and measured cold starts remain S6.

## 3. Per-service lifecycle, resources, concurrency (item 1)

"Resources today" is the audit note's finding; the new `resources` block (decision 366) is not yet in code.

| Service | Lifecycle (start / stop) | Resource block today | Concurrency |
|---|---|---|---|
| **Correction / orchestrator** | Long-lived process; full single-host profile hosts managed-local services in process (`generation_pipeline_runtime.py:1030`); standalone `service_profile: correction` (`config.py:7149-7160`). Startup runs `recover_interrupted`. | `ExecutionSettings` pools only (`WarmBudgets.admits`, `resources.py:100`); no GPU claim in a standalone profile (decision 366(5)) | Job store plus worker pool; async job API (submit, poll) |
| **VLM gateway + llama-server** | Gateway long-lived; replicas start on an admitted request via `lease()` and stop on release or idle timer (`qwen_service.py:748-805`, `vlm_gateway.py:215-225`); an execution warm pool may keep them loaded (`qwen_service.py:302-304`) | No byte budget; sizing by `--ctx-size`, `--parallel`, `--n-gpu-layers` (`qwen_service.py:175-216`); GPU ids as `CUDAn` strings | Gateway cap `active >= max_concurrent_requests -> 429` (`vlm_gateway.py:269-271`); cap <= replicas x parallel slots (`config.py:1544`); least-reserved replica with failure cooldown |
| **SAM 3** | Lazy adapter per slot, `unload_when_idle` or approved warm pool (`sam3_service.py:363-373`); child process exit frees VRAM | `gpu_ids`, `worker_count`; no VRAM budget | Endpoint admission `acquire()` -> 429 `overloaded` (`sam3_service.py:1078`); `max_queue_size`, `max_batch_size`, `worker_count` |
| **Editors SDXL / FLUX.2 / Qwen-Image** | Same unload/warm model (`editor_service.py:751`); one compute child per GPU slot; WeeLLM models refuse the warm pool | B3: shared `resources` block (SDXL `allocator_fraction`, WeeLLM `library_budget` from `gpu_vram_budget_bytes`); pre-B3 SDXL none, WeeLLM `weellm_vram_budget_gb` (audit finding 3) | `_EndpointAdmission` 429 (`editor_service.py:198-206`); separate admission for mask-free global edit (`:1977-1981`); micro-batching windows |
| **Gemini editor/generator (cloud)** | No process state besides the ledger | Calls and spend, not VRAM | Provider limits; `GeminiCallLedger` reservations |
| **Embedding** | `embed-serve`; lease before load, release after unload (`gpu_lease.py:761-800`, audit table); `health` fails on stranded lease (`embedding_server.py:327-343`) | `device_ids`, `worker_count`, byte budgets (audit) | `max_concurrent_requests` in the boundary middleware |
| **DINO** | Own listener; `unload_when_idle` and allocated==0 proof (audit) | Bytes budget and allocator cap (the reference) | `max_concurrent_requests` and `max_queue_depth` (`dino_service.py:113-114`) |
| **Knowledge** | Long-lived; may host Qwen3 embedding in process (`knowledge_server.py:182-189`) | Via embedding path only | FastAPI routes; index builds are admin jobs (`knowledge_api.py:1577-1596`) |
| **Reranker** | No code on this branch (audit finding 8) | Planned on the block | Planned on the OCR pattern |
| **OCR `ocr-v1` + readers** (branch `r3-ocr-readers`, commit `4db16e03`) | Service-level `serving` with reader loaded on demand and stopped when the queue drains (`ocr_service.py:1-13,390`); lifespan: `begin_drain()` then `close()` (`ocr_server.py:205-212`) | `resources.worker_count`, GPU lease via `OcrSupervisor` | Admission `max_concurrent_requests`, `max_queue_depth`, image micro-batches, `worker_count` batches in flight (`ocr_service.py:104-127`) |

## 4. Replicable or not, scale-to-zero, in-host, scale-out (items 2 and 3)

**Rule [P].** Each service declares `replicable` in code (not in the profile) and `scaling.max_replicas` in the profile (integer >= 1, required). The loader refuses `max_replicas > 1` for a service whose code says `replicable: false`, and names the missing store interface in the error. A runtime guard (an exclusive instance lock under the project root) refuses a second process on the same host against the same store. A networked store driver is a separate user decision (question 1 of Step 0 answered: interfaces now, current driver only).

| Service | Replicable | Stateful part (evidence) | Interface needed before a 2nd replica | Scale to zero | In-host | Scale-out |
|---|---|---|---|---|---|---|
| Correction + jobs API | **No** | `CorrectionJobStore` SQLite (`correction_jobs.py:555,3272,3309`), `recover_interrupted` fails others' jobs (`:2974`); in-memory awaiting-selection waits restored at start | `JobStore` with owner token, heartbeat and fenced recovery; `IdempotencyStore` | Only when no non-terminal job exists; restart settles ambiguous jobs fail-closed; stop = process exit after drain | `ExecutionSettings` workers | Refuse |
| Generation jobs (in correction process) | **No** | `GenerationJobStore` SQLite + idempotency table (`generation_jobs.py:334,381,511-577`); `generation_pipeline.py:1252` | `JobStore`, `IdempotencyStore` | As above | same | Refuse |
| Knowledge | **No** (single writer) | `KnowledgeStore` SQLite, `BEGIN IMMEDIATE` (`knowledge_store.py:203,429,1066`); index build/activate (`knowledge_api.py:1577-1596`) | `KnowledgeStore` (read replicas would need a read-only mode, not designed) | Possible when no import/build runs (`/health` still needed by the client) | n/a | Refuse |
| Claude ledger (Haiku daily/USD, count route) | **No** across hosts | `ClaudeCallLedger` SQLite, `BEGIN IMMEDIATE` (`claude_call_ledger.py:149,327`); concurrent processes on one host are serialised by the DB lock (`:415`) | `BudgetLedger` (reserve / settle / ambiguous states, atomic with USD guard) | n/a (library inside the caller) | Several processes on one host share the file | Every replica of a caller multiplies the budget unless the ledger is shared: refuse |
| Gemini ledger | **No** across hosts | `GeminiCallLedger` (`gemini_call_ledger.py:87,541`) | `BudgetLedger` | n/a | same | same |
| GPU lease / ledger | **Host-local by design** | `flock`/`msvcrt` files, network filesystems refused (`gpu_lease.py:84-105,681-692`) | `GpuLedger` (decision 366 `gpu-lease/3`, per host) | n/a | The sharing mechanism itself | Not shared across hosts: one ledger per host; cloud tasks should use `share: exclusive` per GPU unless containers co-located on one host share a host directory [A] |
| VLM gateway (+ replicas) | **Yes**, one gateway per host | Pool and loopback ports are host-local (`qwen_service.py:833-844`); GPU lease host-local | none (state is the host) | Yes: replicas start per admitted request and stop on release; gateway itself stays up | `replica_device_groups()` replicated or sharded | N hosts = N gateways behind an endpoint list or load balancer |
| SAM 3 | **Yes** | none (per-request) | none | Yes (unload on drain; process exit); `starting` state not needed | `gpu_ids`, `worker_count` | Yes: each replica owns its GPUs |
| Editors (local GPU) | **Yes** | none (request/response, no job state) | none | Yes (unload on drain) | `gpu_ids`, slots | Yes; WeeLLM models exclusive per GPU |
| Gemini editor/generator route | Yes for the service, **budget caveat** | ledger above | `BudgetLedger` | n/a | n/a | Refuse `max_replicas > 1` while the ledger is local |
| Embedding, DINO | **Yes** | none | none | Yes | `device_ids`, `worker_count` | Yes |
| Reranker, OCR | **Yes** (OCR declares `replicable: true`, `ocr_server.py:246`) | none | none | Yes | `worker_count` | Yes |

**Scale to zero, what exists and what is missing.**
- Exists [CI]: unload when the owned queue drains (SAM, editors, embedding, DINO, OCR, VLM replicas), release proof by process exit or allocator==0 (DINO), approved warm pools with idle timers.
- Missing [P]: (a) a client-visible `starting` readiness (section 2); (b) measured cold start in service-info (`cold_start_seconds_last`); (c) a separately configured startup deadline outside SAM (N028 option A exists for SAM only); (d) a demand signal that survives zero replicas (section 7); (e) a rule that a service never sleeps inside the request path: scale-to-zero is a process stop by the orchestrator, not an in-service sleep (so no reliance on vLLM sleep mode or llama.cpp `--sleep-idle-seconds`, section 8).

**Scale within a host.** Resource block `device`, `gpu_ids`, `workers_per_gpu`, `gpu_vram_budget_bytes`, `gpu_reserve_bytes`, `share`, `cap` per the audit note section 4 and decision 366; this note adds only that `max_replicas` counts processes on different hosts while `workers_per_gpu x len(gpu_ids)` counts workers inside one process.

## 5. Client side: endpoint list, dispatch, retries (item 3)

**Status (S3, implemented 2026-10-17; verification status: unit and contract tests with labelled doubles, no live multi-replica run).** The sketch below was built with these differences: an entry is `{url}` only (key, CA bundle and remote approval stay section-level); `dispatch` has seven required keys (`policy`, `readings: service_signals|none`, `idempotent`, `capacity_poll_seconds`, `capacity_ttl_seconds`, `cooldown_seconds`, `max_endpoint_attempts`; `max_attempts` and its ceiling are gone); readings are lazy (no background poller); several endpoints are used only after their keyed service-info identity equals the first identified endpoint's; the editor routes and `GenerationClientSettings` keep `base_url` and the job client accepts one endpoint because their URL is hashed evidence (a multi-endpoint form needs an evidence re-binding task, the pre-mortem's class 27 in its working definition "endpoint list outgrowing its evidence binding"; the number is not in the repository). Code and rules: `client_dispatch.py`, `sdk_dispatch.py`, [contracts/README.md](../../contracts/README.md).

**Profile [P]** (every client section that has `base_url` today, `config.py:1075,1564,2196,6918`, plus the generation HTTP client):

```yaml
endpoints:                       # one entry = today's base_url; a load-balanced URL is a one-entry list
  - {url: "https://vlm-a.internal:8443/v1", service_key_file: ".secrets/vlm.key", ca_file: "..."}
dispatch:
  policy: least_loaded           # least_loaded | ordered
  capacity_poll_seconds: 2       # all values illustrative, profile-owned
  capacity_ttl_seconds: 6
  cooldown_seconds: 10
  max_endpoint_attempts: 2
```

`base_url` stays accepted only as a documented migration alias with a refusal if both are set (no silent fallback).

**Dispatch** [P], lifted from `QwenSupervisorPool.lease` (`qwen_service.py:764-775`):
1. Candidates = endpoints whose last `/ready` reading is fresh (`capacity_ttl_seconds`), `accepting` and not `saturated`.
2. Choose the largest `requests_free / requests_limit` (queue free as tiebreak, then fewest local in-flight); a stale reading counts as unknown and is used only when no fresh candidate exists.
3. A 429/503 marks that endpoint saturated for `Retry-After` (or `cooldown_seconds`); a connect failure starts a cooldown (the pool's `failure_cooldown`).
4. With a single load-balanced URL the client cannot see replicas; it still honours `Retry-After` and the retry classes below.

**Retry classes** [P] (extend, never loosen, the existing rules):

| Class | Examples | Rule across replicas |
|---|---|---|
| **Pure compute, no spend** | embedding, DINO, OCR, reranker, SAM, VLM chat, editor `/v1/edit` | May go to another endpoint after connect failure, 429, or 503 *before* a response started; at most `max_endpoint_attempts`. After a started-then-lost response (502/504, read timeout, reset), a re-send only if the profile marks the call `idempotent` (seeded and deterministic), bounded by `max_endpoint_attempts` alone (no source cap, decision 315; as built in S3 polish round 1), preferring an endpoint that was not ambiguous for the call and going back to one only when every endpoint was; otherwise surface `unknown_outcome`. In the VLM, embedding, SAM 3 and DINO clients a connect error or connect timeout (`httpx` or `httpx2` class, directly or as the SDK error's `__cause__`) is `not_sent`; the generation job client keeps every transport error `ambiguous`. |
| **Job submission** | `POST /v1/generation/jobs`, `/v1/correction/jobs` | Always send `Idempotency-Key` (`generation_http_client.py:514-525`); retry only to an endpoint backed by the same store, i.e. the same endpoint while stores are local. |
| **Paid or irreversible** | Gemini, Claude Haiku/count route, third-party Images Edit | **Never re-send an ambiguous call**, on any endpoint. Allowed: re-send when the status proves nothing was done (explicit 429 rate limit before dispatch, `gemini_editor.py:805`). The ledger reserves before dispatch and keeps `ambiguous` as spend (`claude_call_ledger.py:46-57`). `transport_retries: 0` stays forced for third-party Images Edit (`openai_images_editor.py:553`). A second endpoint does not change this. |

The client's existing `unknown` tracking (`generation_http_client.py:617-659`) is the model: after any ambiguous attempt, a later 4xx is not trusted as a refusal.

## 6. Signals for an external autoscaler (item 4)

| Need | Signal | Source |
|---|---|---|
| Restart a dead replica | `/health` 503 or timeout | section 2 |
| Route traffic / keep out of rotation | `/ready` 200 vs 503 | section 2 |
| Scale out | `queue_depth`, `queue_free == 0` or `saturated` for N seconds, `requests_free`, `slots_busy / slots_total` | capacity block; `/metrics` names [P]: `service_queue_depth`, `service_requests_active`, `service_requests_limit`, `service_slots_busy`, `service_slots_total`, `service_saturated` (0/1), `service_ready` (0/1), `service_cold_start_seconds` |
| Scale in | Idle: `requests_active == 0`, `queue_depth == 0`, `loaded == false` for the profile idle period | same |
| Scale from zero | Demand seen by an always-on component, not by the absent service (section 7) | caller-side metric `service_demand_waiting{service}`, built in S6 [C]: published by the correction process from the S3 dispatch runs (`service_demand.py`); the orchestrator that reads it is outside this project |
| Safe stop | `draining` readiness, in-flight finished, exit code 0 within the stop deadline | below |

**Drain on stop** [P]. Required order: (1) stop reporting ready (`/ready` 503 `draining`); (2) refuse new work with 503 and `Retry-After`; (3) finish or cancel owned work inside `scaling.drain_deadline_seconds`; (4) unload models, release leases with the existing release proof; (5) exit. OCR does steps 1-4 in the lifespan shutdown (`ocr_server.py:205-212`, `ocr_service.py:142-145,390`). Closed by S2 [C] (installed uvicorn 0.52.4, `uvicorn/server.py`): stock `handle_exit` sets `should_exit` at once, `shutdown` closes the listener before the lifespan shutdown, and a second Ctrl+C sets `force_exit`, which skips the lifespan shutdown (D4). `service_drain.DrainingServer` therefore holds `should_exit` until `DrainController` has drained and closed the service with the listener open (`/ready` 503 `draining`, new work 503 `service_draining` with `Retry-After`), ignores `force_exit` (D4) and exits with status 4 when the close or its release proof fails (D5). SIGTERM, SIGINT, Windows `CTRL_BREAK` and keyed `POST /v1/drain` (outside the cap, idempotent; it ends the process too) all start the same drain; `scaling.drain_deadline_seconds` is counted from the trigger, is refused when shorter than the longest served request or job-step timeout, and must be shorter than the orchestrator's stop timeout (section 9). Wire: [contracts/README.md](../../contracts/README.md); tests: `tests/unit/test_service_drain.py`.

**Measured cold start** (built in S6 [C]; live figures `not_run`). Each service records the wall time of its first admitted request of a cold period (the opener, 2xx, with a counted model load in between; `service_cold_start.py`), exposes `cold_start_seconds_last` and a count, and `cold_start_harness.py` measures start, first request and drain per service; the GPU rounds report them per hardware profile. N028 is the only existing measurement (first request 12.5 s; one 100 s outlier from cold file cache and antivirus on Windows; model load about 2.5 s); no figure is assumed for other services.

## 7. Scale to zero versus latency (R-261)

R-261 requires H200 full-flow latency <= 1 min. A scale-to-zero replica adds a cold start (process start, imports, weight load, GPU lease) to the first request. Therefore: a latency-gated profile keeps `min_replicas >= 1` (a warm pool needs an explicit user-approved profile, CLAUDE.md section 8); batch and evaluation profiles may use zero. The demand signal for scale-from-zero must come from the caller (the correction orchestrator or an edge queue), which knows a request is waiting; an absent service cannot report its own queue. Each service whose client sees `starting` or connection refused during scale-up surfaces a fixed `service_starting` code with `Retry-After`, so callers wait inside their own deadline instead of failing.

## 8. vLLM and SGLang as backends (item 5)

Scope [P]: optional `backend.kind: llama_cpp | vllm | sglang` for the VLM gateway first; the same adapter shape serves embedding/reranker/OCR-VLM readers where those servers apply. Not for diffusion editors (diffusers/WeeLLM). Attach mode first: the gateway talks to a server the operator (or container) started, as Surya does with `SURYA_INFERENCE_URL` (audit section 3); supervised start stays llama.cpp only (existing `QwenServerSupervisor`).

| Aspect | llama.cpp `llama-server` (current) | vLLM | SGLang |
|---|---|---|---|
| Health | `GET /health`: 503 "Loading model" until loaded, then 200 `{"status":"ok"}`; public, skips the key [D]. Repo probe: `/health` ok + `/v1/models` alias (`qwen_service.py:242-266`) [CI] | `GET /health`, also `/ping`, `/version`, `/v1/models` [D]; status-code semantics not read [A] | `GET /health`; `GET /health_generate` generates one token [D]; status codes not documented on the page read [A] |
| Capacity / queue | `GET /slots` (default on, `--no-slots`; `?fail_on_no_slot=1` returns 503 when no slot) [D]; repo never reads it [CI] | `vllm:num_requests_running`, `vllm:num_requests_waiting`, `vllm:kv_cache_usage_perc`, `vllm:admission_rejections_total` [D]; `--max-num-queued-reqs` / `--max-num-queued-tokens` reject with 503 "so the client can retry on another instance" [D] | `sglang:num_running_reqs`, `sglang:num_queue_reqs`, `sglang:token_usage` [D] |
| Metrics | `GET /metrics` only with `--metrics` [D]; repo command has no `--metrics` (`qwen_service.py:175-216`) [CI] | `GET /metrics`, prefix `vllm:` [D] | `--enable-metrics` (default False), `GET /metrics` [D] |
| Concurrency | `--parallel` (slots; default auto), continuous batching on by default [D] | `--max-num-seqs`, `--max-num-batched-tokens`, `--max-num-active-seqs` [D] | `--max-running-requests`, `--max-total-tokens`, `--chunked-prefill-size` [D] |
| Parallelism | `--device`, `--split-mode`, `--tensor-split`, `--main-gpu` (repo uses them, `qwen_service.py:207-214`) | `--tensor-parallel-size`, `--pipeline-parallel-size`, `--data-parallel-size` (defaults 1), `--api-server-count` [D] | `--tp-size` (default 1); data parallel via `--dp` and `sglang_router.launch_server` [D] |
| Memory | `-ngl`, `--ctx-size`, `--fit` (default on), `--fit-target` [D]; no hard VRAM cap (audit section 3) | `--gpu-memory-utilization` default 0.92, per instance [D] | `--mem-fraction-static` (auto, fallback 0.88) [D] |
| Context | `--ctx-size` [D]; shared among slots [A] | `--max-model-len` (derived from the model if unset) [D] | `--context-length` (from `config.json` if unset) [D] |
| Quantization | GGUF file | `--quantization` (else from model config) [D] | `--quantization` (e.g. fp8, awq) [D] |
| Vision input | `image_url.url`: remote URL, base64, or `file://` path with `--media-path` [D] | `image_url` parts, multiple images, `uuid` optional, `--limit-mm-per-prompt`; `image_url.detail` not supported; remote fetch timeout 5 s (`VLLM_IMAGE_FETCH_TIMEOUT`); `--allowed-local-media-path` and `--allowed-media-domains` exist [D] | `image_url` (URL example shown; base64 not shown on the page read, not claimed) [D] |
| Auth | `--api-key` / `--api-key-file`; `/health` public [D] | `--api-key` covers only `/v1`, `/v2`, `/inference`; other endpoints on the server are not authenticated (so `/metrics`, `/health` are open unless fronted; page does not name them) [D/A] | `--api-key`, `--admin-api-key` [D] |
| Idle / sleep | `--sleep-idle-seconds` (default -1); `/health`, `/props`, `/metrics` do not wake it; frees model and KV cache from RAM, VRAM not stated [D] | `--enable-sleep-mode` (default off, CUDA/ROCm); `/sleep` and `/wake_up` only in development mode, described as a denial-of-service risk [D] | not read |
| Platform | Windows and Linux (current 8 GB profile) | Linux/container; not native on Windows [A, consistent with the PaddleOCR note in the audit] | Linux/container [A] |

**Profile values that become required** [P] (bytes and counts, no source ceilings; decision 315): `backend.kind`; `backend.version_pin` (image digest or version string, part of the service identity digest); `backend.parallelism {tensor, pipeline, data}`; `backend.memory_fraction` (derived from `gpu_vram_budget_bytes / gpu_total`, never set independently; vLLM `0.92` and SGLang `0.88` are engine defaults, not ours); `backend.max_concurrent_sequences` (maps to `--parallel`, `--max-num-seqs`, `--max-running-requests`); `backend.max_queue_requests` (vLLM `--max-num-queued-reqs`; llama.cpp and SGLang need the gateway cap); `backend.context_tokens`; `backend.quantization`; `backend.image_limit_per_prompt`; `backend.media_fetch: inline_only`. `cap` for these backends is `library_budget` (fraction) plus the `watcher` option from decision 366(4); `none` is no longer the honest answer for vLLM/SGLang.

**What our gateway must check** [P]:
1. **Identity:** `/v1/models` contains the configured alias (`--served-model-name` / `--alias`), and the profile's declared artifact digest and backend version are included in the identity digest. In attach mode the weights are declared, not verified; the service-info says `identity: declared`. A backend change invalidates qualified evidence (no silent substitution, CLAUDE.md section 6).
2. **Readiness mapping:** `starting` until backend `/health` is 200 and the alias is listed; then `serving`. Optional capacity probe: `/slots` (llama.cpp) or `/metrics` gauges; failure of the probe degrades to local counts, never to "ready".
3. **Inline-only images:** the gateway forwards base64 data and rejects remote URLs and file paths, so vLLM `--allowed-local-media-path`, `--allowed-media-domains` and llama.cpp `--media-path` stay unset (vLLM calls local media access a security risk [D]).
4. **Unsupported parameters** are refused rather than dropped (for example vLLM `image_url.detail`); reasoning/thinking controls are backend-specific (`--reasoning`, `--reasoning-budget` at `qwen_service.py:202-205`) and live in the adapter, not in orchestration.
5. **Capacity unit:** the gateway cap stays `<= replicas x concurrent sequences` (`config.py:1544`); with a data-parallel vLLM or SGLang router one URL fronts several engines, so `replicas` becomes a declared profile value.
6. **Network exposure:** the backend binds loopback or a private interface; the service key stays at the gateway because vLLM's key does not cover every route [D]. Do not enable vLLM sleep or dev endpoints.
7. **Qualification:** a vision-capable response (a 1-pixel and a real image) is a live GPU qualification item, `not_run` here. Scores and judge agreement are not assumed equal across backends: sampling and template differences require a re-run of the judge gate before a backend is accepted for judging.

## 9. AWS mapping (item 6; design only)

| Our signal | AWS / Kubernetes construct | Documented behaviour |
|---|---|---|
| `/health` | ALB target group `HealthCheckPath`, success `Matcher` (default 200, range 200-499), interval 5-300 s (default 30), timeout 2-120 s (default 5), healthy threshold 2-10 (default 5), unhealthy 2-10 (default 2) [D]; Kubernetes `livenessProbe` / `startupProbe` [D] | A target must pass one check to be healthy; if all targets are unhealthy the ALB fails open and routes to all [D]. So a loading service must still reject cleanly with our `service_starting` code rather than rely on the ALB. |
| `/ready` (keyed) | Kubernetes `readinessProbe` (`httpGet` accepts 200-399 and `httpHeaders`) [D]; a secret in a manifest header is not appropriate, so use an `exec` probe reading the key file [A], or the optional public body-less readiness (question 1) | ALB cannot send our key; ALB uses `/health` |
| Drain | ALB deregistration delay (default 300 s; target `draining`) [D]; ECS `DEACTIVATING` deregisters, then `STOPPING` sends SIGTERM and SIGKILL after `StopTimeout` [D]; Kubernetes preStop + grace period [A] | Our `drain_deadline_seconds` < stop timeout < deregistration delay chain |
| Capacity -> scale out/in | ECS: Application Auto Scaling target tracking or step scaling on custom CloudWatch metrics, minimum capacity 0 allowed, scale-from-zero waits for one data point [D]; the docs also describe a backlog-per-task custom metric for queue workers [D, page listing]; EKS: KEDA `prometheus` trigger with `query`, `threshold`, `activationThreshold` (default 0); KEDA handles 0<->1, the HPA handles 1<->N [D]; `minReplicaCount: 0` is in the ScaledObject reference, not on the pages read [A] | The capacity gauges of section 6 are the metric source; ECS needs a publisher (sidecar or scheduled poller of `/ready`) because ECS publishes only CPU and memory itself [D] |
| GPU placement | ECS: EC2 GPU container instances (p3, p4d, p5, g4, g5, g6, g6e, g6f), GPU-optimised AMI, GPUs reserved per container in the task definition, `ECS_ENABLE_GPU_SUPPORT`, NVIDIA runtime; no GPU on Windows containers; `NVIDIA_VISIBLE_DEVICES` set by ECS [D]. Kubernetes: vendor device plugin, `nvidia.com/gpu` in `limits`, node labels/selectors [D] | One service per GPU task keeps `share: exclusive`; co-resident `budgeted` sharing needs containers on one host sharing a lease directory [A] and is out of scope for the cloud profile |
| Weights and caches | Under the project root inside the image or an attached volume; no OS temp or global cache (CLAUDE.md section 6) | Image size and EBS/EFS choices are outside this note |
| Stateful services | Single task (`desiredCount` 1), persistent local volume for SQLite; never behind a scale-out policy | Replace by a networked store only after a user decision |
| TLS and keys | In-VPC hops use HTTPS with receiver-checked service keys (CLAUDE.md section 8); an ALB terminating TLS is a second hop and needs its own HTTPS to the target [A] | Keys stay required |

Scale-from-zero flow [P]: the caller (always-on orchestrator) records `service_demand_waiting`; the autoscaler (KEDA Prometheus trigger, or an ECS scaling policy on the published metric) activates 0 -> 1; the task starts, `/health` becomes 200, `/ready` 200 (`starting` -> `serving`), the caller's dispatcher sees it and sends work; idle period then returns it to 0 after `drain`. Cold start is the sum of instance provisioning (when no GPU node is warm), image pull, process start and model load; none of these is measured here.

## 10. Batch plan for R3-SERVICE-RESOURCES (item 7)

Extends the audit note's B0-B5 (which stay as written); each batch migrates the committed profiles in the same change, with a non-default override test and a refusal test per new key, no fallback to old keys. Runs after R3-CONFIG-EFFECT-FOLLOWUP Batches 4-5 (decision 364(4)). Ordering: S0 with B0; S1 after S0; S2 after S1; S3 after S1; S4 parallel to S1-S3; S5 after B3 and S1; S6 last.

| Batch | Scope | Acceptance checks | Configuration-audit keys added |
|---|---|---|---|
| **S0** (with B0) | `service-signals/1` models (state enum, capacity block, `replicable`), pure dispatch-choice function, retry-class enum; Hypothesis property tests (never picks a non-accepting or stale endpoint; paid class never re-sends after ambiguous) | Contract tests of the wire shape against the OCR front; property tests; bug-class pre-mortem (concurrency, lifecycle, retries) | none runtime (types only) |
| **S1** | Adopt `/health`, keyed `/ready`, capacity block, `replicable`, `Retry-After` and signal routes outside the cap in DINO, embedding, SAM 3, editor, VLM gateway, correction (`replicable:false`), knowledge (`replicable:false`) | Per service: saturated -> `/ready` still answers; draining/failed/closed -> 503; signal path not counted; ambient 429 carries `Retry-After`; wire contract `contracts/README.md` updated | `signals.retry_after_seconds`, `signals.metrics_enabled`, `signals.ready_public` |
| **S2** | Drain: `begin_drain` on every service, optional `POST /v1/drain`, SIGTERM order verified against the installed uvicorn (closes the section 6 caveat), drain deadline | In-flight request finishes after drain starts; new request refused with 503; `/ready` 503 `draining` while listener is open; drain deadline refusal test; CPU-only | `scaling.drain_deadline_seconds` (and an `unload` proof requirement) |
| **S3** | Client `endpoints` list + `dispatch` + retry classes in the VLM, DINO, embedding and SAM 3 clients and the generation job client (one endpoint); the editor routes and the Images Generations client keep `base_url` and refuse the list by name (evidence re-binding task first); `base_url` migration alias refused when both set | Dispatcher picks least-loaded with fake endpoints (labelled doubles); stale reading handling; paid class never re-sent (pool-level test; Gemini, Claude and third-party Images Edit are not pooled, so there is no dispatch loop to extend); `Idempotency-Key` unchanged | `endpoints[]`, `dispatch.policy`, `dispatch.capacity_poll_seconds`, `dispatch.capacity_ttl_seconds`, `dispatch.cooldown_seconds`, `dispatch.max_endpoint_attempts`, per-call `retry_class` |
| **S4** | Store interfaces `JobStore`, `IdempotencyStore`, `KnowledgeStore`, `BudgetLedger`, `GpuLedger` (Protocols over the current SQLite/file code, no behaviour change); `replicable` declared in code; `scaling.max_replicas` refusal naming the store; exclusive instance lock against a second process on the same store; owner token field planned for `recover_interrupted` | `max_replicas: 2` refused with the store name for each stateful service; second process against the same SQLite refused; existing store tests unchanged | `scaling.max_replicas` |
| **S5** (after B3) | `BackendAdapter` for the VLM gateway: `llama_cpp` (existing), `vllm`, `sglang` attach mode; readiness/capacity mapping; inline-only image policy; backend version in identity digest | Adapter unit tests with recorded response fixtures (labelled doubles, never live evidence); refusal tests for unsupported parameters and remote media; live vLLM/SGLang vision qualification `not_run` without a Linux GPU host | `backend.kind`, `backend.version_pin`, `backend.parallelism`, `backend.memory_fraction` (derived), `backend.max_concurrent_sequences`, `backend.max_queue_requests`, `backend.context_tokens`, `backend.quantization`, `backend.image_limit_per_prompt`, `backend.media_fetch` |
| **S6** | Cold-start measurement fields and a measurement harness per service; scale-to-zero evidence on the 8 GB profile and on the H200; demand-signal publication from the orchestrator (`service_demand_waiting`) | Reports `cold_start_seconds_last` per service and hardware; latency-gated profile keeps `min_replicas >= 1`; GPU parts `not_run` where hardware is unavailable | `scaling.workload_class`, `scaling.min_replicas`, `scaling.idle_period_seconds` |

S6 status (decisions 371, 418): built and CPU-tested on the batch branch: recorder, harness, probes, the three scaling keys (all 50 committed profiles `latency_gated` / 1 / 300, every value user-selectable with override and refusal tests) and the `service_demand_waiting` gauge. Live cold-start and scale-to-zero measurements on the 8 GB profile and the H200 are `not_run`; `min_replicas` counts service processes, never resident weights, and for an attached VLM the resident backend is outside it.

## 11. Open questions for the user (ranked, with defaults)

1. **Public readiness for cloud load balancers?** ALB checks cannot send the service key; Kubernetes can. Default: keep `/ready` keyed and use public `/health` for the ALB; add the required boolean `signals.ready_public` (body-less `{"ready"}`, 200/503, no capacity) that is `false` in every committed profile and may be `true` only in a profile written for a load balancer.
2. **Container GPU visibility.** ECS sets `NVIDIA_VISIBLE_DEVICES`; managed workers refuse it today (`resource_envelope.py:29-69`). Default: add a declared `runtime: container` profile value under which the platform-set variable is accepted, `gpu_ids` are the container-visible indices checked against `nvidia-smi`, and the ambient-variable refusal stays everywhere else.
3. **Scale to zero versus the 1-minute H200 target (R-261).** Default: latency-gated profiles keep `min_replicas >= 1` (warm, explicit approval); only batch and evaluation profiles may scale to zero, until S6 measures cold starts.
4. **vLLM/SGLang run mode.** Default: attach to a server the operator or container starts (S5), supervised start for llama.cpp only; identity is declared, not verified, and is shown as such.
5. **Drain trigger.** Default: implement both SIGTERM-driven drain and the explicit keyed `POST /v1/drain`, with the drain deadline required to be shorter than the orchestrator's stop timeout.

## 12. Research evidence

Fetched 2026-10-15 with the documentation-reading tool (summarising fetcher; wording below comes from its output). "latest" pages are developer-preview docs and show no release number unless stated; pin versions at S5.

| Question | Source (URL) | Version / date | Finding used | Label |
|---|---|---|---|---|
| vLLM endpoints, API list, key coverage | `https://docs.vllm.ai/en/latest/serving/online_serving/` and `.../openai_compatible_server/` | latest preview; page footers 2026-10-08 | `/health`, `/metrics`, `/v1/models`, `/ping`, `/version`; `--api-key` covers only `/v1`, `/v2`, `/inference`; `image_url.detail` unsupported; sleep endpoints dev-only | D |
| vLLM engine args | `https://docs.vllm.ai/en/latest/cli/serve/` (first 100000 of 127863 characters) | latest preview, no date | TP/PP/DP defaults 1, `--gpu-memory-utilization` 0.92, queue limits with 503, media path/domain flags, `--enable-sleep-mode` | D |
| vLLM metrics | `https://docs.vllm.ai/en/latest/design/metrics/` | latest preview; footer 2026-10-12 | `vllm:num_requests_running/waiting`, `vllm:kv_cache_usage_perc`, `vllm:admission_rejections_total`; no defined autoscaling set | D |
| vLLM multimodal | `https://docs.vllm.ai/en/latest/features/multimodal_inputs/` | 2026-10-09 | `image_url` parts, `--limit-mm-per-prompt`, 5 s remote fetch timeout; base64 not shown for online images | D |
| vLLM parallelism | `https://docs.vllm.ai/en/latest/serving/parallelism_scaling/` | 2026-10-15 | TP/PP guidance; data-parallel deployment page not read | D (gap) |
| SGLang server args | `https://docs.sglang.io/advanced_features/server_arguments.html` (first 100000 of 305400 characters) | no version shown | `--tp-size`, `--mem-fraction-static`, `--max-running-requests`, `--context-length`, `--quantization`, `--api-key`, `--enable-metrics`, ports | D |
| SGLang native API | `https://docs.sglang.io/basic_usage/native_api.html` | no version shown | `/health`, `/health_generate`, `/server_info`, `/get_model_info`; no status codes documented | D (gap) |
| SGLang metrics | `https://docs.sglang.io/references/production_metrics.html` | no version shown | `sglang:num_running_reqs`, `num_queue_reqs`, `token_usage` | D |
| SGLang vision | `https://docs.sglang.io/basic_usage/openai_api_vision.html` | no version shown | `image_url` URL example, Qwen2.5-VL launch | D |
| llama.cpp server | `https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md` (first 100000 of 117142 characters, then the sleeping section) | master, fetch date; pinned build b10883 not checked | `/health` 503/200, `/slots`, `/metrics` with `--metrics`, `--parallel`, `--sleep-idle-seconds`, `--fit`, image input forms | D; b10883 flags `[A]` |
| ALB health checks | `https://docs.aws.amazon.com/elasticloadbalancing/latest/application/target-group-health-checks.html` | current AWS docs | settings, ranges, defaults; fail-open; no header setting listed | D |
| ALB target group attributes | `https://docs.aws.amazon.com/elasticloadbalancing/latest/application/edit-target-group-attributes.html` | current AWS docs | deregistration delay 300 s default, routing algorithms, slow start | D |
| ECS GPU | `https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-gpu.html` | current AWS docs | EC2 GPU instance types, GPU AMI, `NVIDIA_VISIBLE_DEVICES`, no Windows containers | D |
| ECS auto scaling | `https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-auto-scaling.html` | current AWS docs | target tracking, step, scheduled, queue backlog; minimum capacity 0 | D |
| ECS task lifecycle | `https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-lifecycle-explanation.html` | current AWS docs | deregistration in `DEACTIVATING`, SIGTERM then SIGKILL after `StopTimeout` | D |
| Kubernetes GPUs | `https://kubernetes.io/docs/tasks/manage-gpus/scheduling-gpus/` | page modified 2024-09-20 (stable since v1.26) | device plugin, GPU in `limits` only | D |
| Kubernetes probes | `https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/` (first 100000 of 114789 characters) | no version stated | `httpGet` 200-399, `httpHeaders` | D (readiness/startup text not read) |
| KEDA | `https://keda.sh/docs/latest/concepts/scaling-deployments/`, `.../scalers/prometheus/` | KEDA 2.21 | activation 0<->1 by KEDA, 1<->N by HPA; Prometheus trigger fields | D; `minReplicaCount`/`cooldownPeriod` not on pages read |
| Repo evidence | files cited inline; `docs/gpu-execution.md` not re-read | worktree `r3-scale-design`, OCR commit `4db16e03` | sections 1-6 | CI |
| EKS-specific GPU docs, ECS `healthCheckGracePeriod`, uvicorn shutdown order, vLLM `/health` code semantics | not read | - | marked `[A]` where used | assumption |
