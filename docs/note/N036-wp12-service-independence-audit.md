# N036: WP12 service-independence audit (step 1, read-only)

Status: active. Author/owner: sonnet-researcher-medium (delegated by the PM). Created: 2026-09-26. Not superseded.

## Question and purpose

WP12 (`tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md`, plan section in
`tasks/archive/closed-20261231/R2_CONFIGURABLE_EDITOR_BACKENDS_TASK.md` lines 241-303) needs every project service
(correction, VLM/Qwen llama.cpp, SAM 3, each local editor via `editor-serve`, knowledge,
embedding) to become independently deployable with inbound authentication, TLS, configurable
GPU sharing and measured concurrent multi-request handling. Before any runtime edit, step 1 of
WP12 requires a read-only audit that records, per service: its serve entry point; the
configuration it needs and whether it loads the whole configuration; inbound authentication;
TLS support and how `proxy_headers_enabled` is set; how images cross the wire; its
service-info/readiness/capacity endpoints; its concurrency model and existing live evidence;
how it reaches other services; GPU selection and collision risk; and the evidence-hash file
lists that later phases (A1, A2, B, C) must treat as re-qualification triggers. This note is
that audit. CLAUDE.md section 8 (independent deployment, non-sequential execution, per-service
network protocol boundary, host-local GPU lease) is the standing rule this audit measures the
codebase against.

## Sources and evidence

All evidence is source-code inspection only, at HEAD commit `724c2c63091ba03a545b6d92c37528f7fad1969c`
(2026-09-26). `git diff --name-only HEAD` showed only `tasks/STATUS.md` as a modified tracked
file, plus two new untracked task files
(`tasks/archive/closed-20261231/R2_WP10_VLM_RUNTIME_SETTINGS_TASK.md`, `tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md`);
no `src/` file differed from HEAD at the time of this audit. Per this task's constraint, the
possibly-concurrently-edited files (`config.py`, `qwen_client.py`, `qwen_service.py` and other
WP10-adjacent files) were nonetheless read through `git show HEAD:<path>` into
`.tmp/wp12-audit/{config_head.py,qwen_client_head.py,qwen_service_head.py}` rather than the
working tree, so this note is unaffected by any uncommitted WP10 edit; that uncommitted WP10
work itself was deliberately not inspected or used as evidence. No network, GPU, or `.secrets/`
access was used. No test was run; every finding below is a citation of `file:line` in the
HEAD tree, read directly with the Read/Grep tools.

Files read in full or in relevant part: `src/image_correction/managed_service_server.py`,
`editor_service.py` (lines 960-1150), `sam3_service.py` (lines 60-130, 460-630),
`embedding_server.py` (full), `knowledge_server.py` (full), `knowledge_api.py` (route
declarations), `correction_jobs_api.py` (lines 80-170, 240-360, 520-620, 900-1000, 1100-1125),
`correction_production.py` (lines 340-560, 840-900), `qwen_service.py` (HEAD copy, lines
1-230), `qwen_client.py` (HEAD copy, lines 80-1000, 1268-1325), `editor_client.py`,
`sam3_client.py`, `cli.py` (lines 1-460, 1370-1610), `config.py` (HEAD copy: lines 195-500,
580-800, 950-1750, 2190-2620, 2480-2520), `flux2_private_http.py` (lines 90-125),
`qwen21_qualification.py` (lines 185-260), `embedding_live_smoke.py` (lines 30-70),
`editor_smoke.py` (lines 100-115).

## Findings

### Per-service summary

| Service | Serve entry point | Config it needs / whole config? | Inbound auth today | TLS / `proxy_headers_enabled` | Images over the wire | service-info / readiness | Concurrency model + live evidence | Downstream reach | GPU selection collision risk |
|---|---|---|---|---|---|---|---|---|---|
| Correction | CLI `correction-serve` -> `cli.py:1441 _correction_serve` -> `correction_production.serve_correction_jobs` (`correction_production.py:525`) | Loads the full `ResolvedRuntimeSettings` (`cli.py:1441-1447` calls `resolve_runtime_settings` on the whole config file); only `resolved.settings.correction` (`CorrectionServiceSettings`, `config.py:2515`) is used for the API boundary, but the process still resolves and holds the entire tree (editor, segmentation, vision, knowledge, etc.) | `trusted_gateway_required` + injected `RequestAuthorizer` (`correction_jobs_api.py:159,938-953`); CLI never passes one (`cli.py:1445`), so non-loopback + `trusted_gateway_required=True` fails closed at startup (`correction_production.py:371`) with no production authorizer implementation anywhere in the tree; the fallback is a fixed `development_actor_id` string, loopback-bind-only (`config.py:2568-2576`) | No TLS args in the `uvicorn.run` call (`correction_production.py:541-556`); `proxy_headers_enabled: Literal[False]` fixed (`config.py:2529`) | Job submission is bounded multipart/bytes with `max_image_bytes`/`max_metadata_bytes`/`max_request_bytes` (`config.py:2531-2534`); no filesystem path field was found in the job submission wire model | `/health/live` unauthenticated liveness (`correction_jobs_api.py:615-617`); no dedicated capacity/service-info route found beyond job status endpoints | `max_concurrent_jobs`+`max_queue_jobs` bounded admission, 429 `correction_admission_full` (`correction_jobs_api.py:648,674,719,...`); stages (`planning_timeout_seconds`, `candidate_timeout_seconds`, etc.) each have independent deadlines (`config.py:2538-2545`); existing evidence is in-process only (no cross-process/cross-host concurrency evidence found) | Talks to editor and SAM as HTTP clients: `EditorExternalClient`/`Sam3ExternalClient` built in `correction_production.py:854-902`, sending an `Authorization` header loaded from `service_api_key_file` via `SecretLoader` (`correction_production.py:845-851,869,892-895`) plus a contract-version header (`editor_client.py:335`, `sam3_client.py:208`); reaches VLM only indirectly through the planner/audit path via `qwen_client.py` | `ExecutionSettings` (`config.py:2482-2512`) has its own `gpu_ids`/`gpu_count`/`max_gpu_workers`, independent of every other service's GPU settings; nothing prevents two independently started services from selecting the same `gpu_ids` |
| VLM (Qwen3.5-2B via llama.cpp) | No `image-correction` CLI serve subcommand; `managed_local` mode owns the process lifecycle in-process via `qwen_service.py` (`QwenServerConfig.command()`, lines 142-183, launched by the owning worker, not by `cli.py`) | `VisionSettings` (`config.py:271-390`) only for outbound client config (`base_url`, `service_api_key_file`, `allow_remote_endpoint`); the llama-server subprocess itself is configured from `QwenServerConfig` fields set elsewhere, not from an ASGI `ApiSettings` class | None: `command()` (`qwen_service.py:142-183`) builds the llama-server argument list with no `--api-key` (or equivalent) flag; `validate()` (`qwen_service.py:56-136`) does not accept or require one | `validate()` hard-fails any non-loopback host: `if self.host != "127.0.0.1": raise ValueError(...)` (`qwen_service.py:65-66`) — this is a stricter block than "no TLS," it forbids remote bind outright; no `proxy_headers_enabled` concept applies (this is not our ASGI stack) | `qwen_client.py` sends image bytes as base64/multimodal content through the OpenAI-compatible chat-completions wire, not a filesystem path (consistent with N030's confirmed llama.cpp b10883 wire); not re-verified byte-for-byte in this pass | `_default_readiness_probe` polls llama.cpp's own `/health` and `/v1/models` (`qwen_service.py:209-226`); no `/v1/service-info`-style capacity report is added on top | `parallel_slots` (2-16, `qwen_service.py:42,73`) is llama.cpp's own concurrency primitive; correction-side concurrency smoke exists (`runs/qwen-concurrency-20260912*`, CLI `qwen-concurrency-smoke`, `cli.py:238-247`) but that evidence predates R2 and needs its own re-qualification pass, not WP12's | Client (`qwen_client.py`, `QwenClient`/`AsyncQwenClient`, lines 494,779) checks `expected_model=vision.model_alias` (`qwen_client.py:976`) and loads `service_api_key_file` for `external` mode (`qwen_client.py:999,1268`); protocol is the OpenAI SDK's own versioning, not a project header | `device`/`split_mode`/`tensor_split`/`main_gpu` fields exist on `QwenServerConfig` (`qwen_service.py:38-54`) but are independent of every other service's `gpu_ids`; the loopback-only bind (line 65-66) means VLM cannot even be split onto a separate host today, let alone coordinate a shared GPU |
| SAM 3 | CLI `sam3-serve` -> `cli.py:257-262` -> `managed_service_server.serve_sam3_service` (`managed_service_server.py:66-89`) | `resolve_runtime_settings` on the whole config (`cli.py` doctor/serve pattern); only `resolved.settings.segmentation` (`config.py:271`-area SAM settings block, `deployment_mode`/`service`) is consumed by `serve_sam3_service`, but the whole tree is still loaded and held | `create_sam3_app` accepts `authorization_value: str | None = None` with `hmac.compare_digest` (`sam3_service.py:472-499`), but `serve_sam3_service` calls `create_sam3_app(service)` with no `authorization_value` (`managed_service_server.py:81`) — the constant-time-comparison mechanism exists and is unused; `ManagedServiceApiSettings` (`config.py:203-244`) has no `inbound_api_key_file`-style field to source one from | No TLS args passed to `uvicorn.run` (`managed_service_server.py:291-318`); `proxy_headers_enabled: Literal[False]` fixed (`config.py:215`) | `/v1/segment` reads request bytes; `Sam3ExternalClientConfig` bounds `max_image_bytes`/`max_image_pixels`/`max_request_body_bytes` (mirrors editor client) — bytes only, no path field found | `/health` (`sam3_service.py:530`) and `/v1/service-info` (`sam3_service.py:534`, includes `segment_endpoint`, `sam3_service.py:547`) both exist; `/v1/service-info` is behind `authorize()` (which is a no-op today since `authorization_value` is never wired) | Micro-batching config: `max_batch_size`, `max_concurrent_requests`, `batch_window_seconds`, `worker_count` (`sam3_service.py:92-99,109-124`); admission via `threading.BoundedSemaphore(max_concurrent_requests)` (`sam3_service.py:159`); 429 `overloaded` on exhaustion (`sam3_service.py:572,604-605`); 503/507 for `setup_required`/`out_of_memory` (`sam3_service.py:622`); existing live evidence is single-process only (N028 cold-start note, `sam3-live-smoke` CLI) | `Sam3ExternalClient` sends `Authorization` (`sam3_client.py:211`) and `X-SAM3-Contract-Version` (`sam3_client.py:208`) headers, key sourced the same way as editor's (`correction_production.py:886-902`) | `segmentation` gpu_ids/gpu_count/max_gpu_workers block (`config.py:~616-780`) is independent of editor's and correction's; same collision risk as correction |
| Editor (SDXL / FLUX.2 Klein / Qwen-Image-2.1 via `editor-serve`) | CLI `editor-serve --service-id <id>` -> `cli.py:316-322` -> `managed_service_server.serve_editor_service` (`managed_service_server.py:92-195`) | Whole config resolved, then re-resolved scoped to the one named route (`managed_service_server.py:107-127`, `settings.model_copy` narrows `editor.local` to the selected route) before backend-specific composition (FLUX: `flux_service_from_settings`, Qwen-Image: `qwen21_service_from_settings`, SDXL: `editor_service_from_settings`) | Same unused mechanism as SAM: `create_editor_app(service, authorization_value=None)` supports `hmac.compare_digest` auth on `/v1/service-info` and `/v1/edit` (`editor_service.py:1005-1010,1026-1028,1057,1060`), but `serve_editor_service` calls `create_editor_app(service)` with no `authorization_value` (`managed_service_server.py:187`); `ManagedServiceApiSettings` has no inbound key field | No TLS args to `uvicorn.run` (`managed_service_server.py:291-318`); `proxy_headers_enabled: Literal[False]` fixed (`config.py:215`, shared with SAM) | `/v1/edit` reads a bounded multipart request (`_read_editor_multipart`, `editor_service.py:1127+`) carrying source/mask/reference bytes; no filesystem-path field in the wire model | `/health` (`editor_service.py:1022`) and `/v1/service-info` (`editor_service.py:1026`, capacity/concurrency/lifecycle snapshot, plus FLUX/Qwen-Image-only fields `server_pid`, `recent_batches`) both exist, gated by the same no-op `authorize()` | `_EndpointAdmission(max_concurrent_requests)` (`editor_service.py:1020,1061`), 429 `overloaded` on exhaustion (`editor_service.py:1062,1094-1095`); per-backend micro-batch evidence already exists and is evidence-hash-bound (see hash-scope list below); WP12-A2 adds `/v1/images/edits` alongside the existing `/v1/edit` | `EditorExternalClient` sends `Authorization` + `X-Editor-Contract-Version` (`editor_client.py:335,338`); correction is the only in-tree caller today (`correction_production.py:854-884`) | `local.gpu_ids`/`gpu_count`/`max_gpu_workers` block for the editor route (`config.py:~1017-1019`) is independent of SAM's/correction's; `managed_service_server.py` has no cross-process lock, so two `editor-serve`/`sam3-serve` processes on one host can select the same GPU today |
| Knowledge (curator API) | CLI `knowledge-serve` -> `cli.py:1376-1380 _knowledge_serve` -> `knowledge_server.serve_curator_service` (`knowledge_server.py:166-194`) | Whole config resolved; `assemble_knowledge_runtime_settings(resolved)` (`knowledge_runtime.py`) extracts the knowledge-specific runtime, `KnowledgeApiSettings` (`config.py:2268-2298`) drives the ASGI boundary | `TrustedGatewayAuthorizer` extension point (`knowledge_api.py`); `compose_curator_service` requires an injected authorizer when `trusted_gateway_required` (`knowledge_server.py:100-105`), else falls back to `DevelopmentLoopbackAuthorizer` which only recognizes loopback client IPs (`knowledge_server.py:73-87`); `cli.py:1380` passes no authorizer, so the same fail-closed-but-no-production-implementation gap as correction | No TLS args to `uvicorn.run` (`knowledge_server.py:176-194`); `proxy_headers_enabled: Literal[False]` fixed (`config.py:2285`) | Import/record routes (`/imports`, `/imports/validate`, `/assets/{id}/regions`, `knowledge_api.py:760-862`) were not fully traced for byte-vs-path semantics in this pass; flagged as **unconfirmed**, not claimed either way | No `/health` route was found; only `@app.get("/runtime-config.json")` (`knowledge_api.py:656`) at the app root, plus many `router.get/post` routes under `/knowledge-v1` (`knowledge_api.py:662-1109`); this is a real gap relative to SAM/editor's `/health` + `/v1/service-info` pair | `max_concurrent_requests` bound with 503 `service_busy` (`knowledge_api.py:395-405`) and `store_capacity_exhausted` (`knowledge_api.py:632`); no cross-process concurrency evidence found | Knowledge's own outbound reach (to the embedding service) goes through `compose_production_embedding_runtime` (`knowledge_production.py`) with a `ManagedEmbeddingBackendFactory`/`ExternalEmbeddingClientFactory`; not traced to file:line in this pass — **unconfirmed** whether it uses the same `Authorization`+contract-version pattern as editor/SAM clients | No GPU fields were found directly on `KnowledgeApiSettings`; the knowledge service's own GPU exposure, if any, is through the embedding backend it composes, not itself |
| Embedding (managed Qwen3 embedding) | CLI `embedding-serve` -> `cli.py:1392-1396 _embedding_serve` -> `embedding_server.serve_managed_embedding_service` (`embedding_server.py:310-336`) | Whole config resolved; `assemble_knowledge_runtime_settings(resolved).managed_embedding`/`managed_embedding_api` (`embedding_server.py:292-296`) is the only part consumed | **None at all**: no authorization field, no `trusted_gateway`/authorizer concept anywhere in `embedding_server.py`; `_EmbeddingBoundaryMiddleware` (`embedding_server.py:86-169`) only bounds byte size, admission count and elapsed time, never checks any credential | No TLS args to `uvicorn.run` (`embedding_server.py:319-336`); `proxy_headers_enabled: Literal[False] | None` fixed (`config.py:2213`) | `/v1/embeddings` accepts `input: str | list[str]` text only (`embedding_server.py:47-55`); no image bytes cross this wire at all (embedding is text-only) | No `/health` or `/v1/service-info` route exists in `embedding_server.py`; `/v1/embeddings` is the only route | `_EmbeddingBoundaryMiddleware` admits up to `max_concurrent_requests`, else 503 `service_busy` (`embedding_server.py:106-107`); request/response byte and deadline bounds (`embedding_server.py:100-127`); no cross-process concurrency evidence found beyond `embedding-live-smoke` (single-process) | Embedding is a downstream leaf called by knowledge's production runtime; no outbound client code was found inside `embedding_server.py` itself (it only serves) | `ManagedEmbeddingApiSettings` has `bind_host`/`allow_remote_bind` but no GPU-id field visible in this pass; embedding's device/GPU selection lives in `managed_embeddings.py`/`qwen_embedding_backend.py`, not traced to file:line here — **unconfirmed** |

### Cross-cutting findings (apply to more than one service)

1. **The inbound-key mechanism exists but is never wired for SAM and every editor.**
   `create_sam3_app` and `create_editor_app` both implement a correct constant-time
   `hmac.compare_digest` check gated by an `authorization_value` parameter
   (`sam3_service.py:489-499`, `editor_service.py:998-1010`), but the only caller of either
   function, `managed_service_server.py:81` and `:187`, never supplies that parameter. Meanwhile
   the *outbound* clients that call these same services when running in `external` mode already
   send an `Authorization` header sourced from `service_api_key_file`
   (`editor_client.py:335,338`; `sam3_client.py:208,211`; loaded in
   `correction_production.py:845-851,869,892-895`). This exactly matches the master brief's
   observation that "the clients send one" — the gap is entirely on the `managed_local` server
   side, and entirely a wiring gap (add an `inbound_api_key_file` field to
   `ManagedServiceApiSettings` and thread it into the two `create_*_app` calls), not a missing
   primitive.
2. **`proxy_headers_enabled: Literal[False]` is fixed on every ASGI service's settings class**:
   `ManagedServiceApiSettings` (SAM/editor, `config.py:215`), `ManagedEmbeddingApiSettings`
   (`config.py:2213`), `KnowledgeApiSettings` (`config.py:2285`), `CorrectionServiceSettings`
   (`config.py:2529`). No settings class anywhere in `config.py` has a TLS-mode field
   (`tls`, `ssl_cert`, `certfile`, etc. — none matched a whole-file grep), and no `uvicorn.run`
   call anywhere in the five ASGI servers passes `ssl_certfile`/`ssl_keyfile`. WP12 step 4's
   `service`/`proxy` TLS modes are both unimplemented; today only plain HTTP loopback (or an
   explicitly-approved plain-HTTP non-loopback bind, since `allow_remote_bind` does not require
   TLS) is possible.
3. **Client-side, non-loopback already requires HTTPS** (`qwen_client.py:1311-1314`,
   `validate_base_url`), which means today a `managed_local` service that sets
   `allow_remote_bind=True` cannot actually be reached correctly by its own project client from
   off-host, because the server can only speak HTTP. This is an existing latent inconsistency
   that WP12's TLS work resolves, not a new one WP12 introduces.
4. **Knowledge and correction share one real authentication primitive** — an injected
   `RequestAuthorizer`/`TrustedGatewayAuthorizer` callback plus `trusted_gateway_required` —
   but neither CLI entry point (`cli.py:1445` correction, `cli.py:1380` knowledge) ever supplies
   a production implementation; only a `DevelopmentLoopbackAuthorizer`
   (`knowledge_server.py:73-87`) or a fixed `development_actor_id` string
   (`correction_jobs_api.py:948-953`) exists, and both are loopback-only by config validation
   (`config.py:2572-2576` correction, `config.py:2306-2308` knowledge). A non-loopback bind with
   `trusted_gateway_required=True` fails closed today (good), but there is no key-file-based
   authorizer to plug in yet — WP12-A1's inbound key requirement needs a new implementation of
   `RequestAuthorizer`/`TrustedGatewayAuthorizer`, not just a config field.
5. **Embedding has no authentication primitive of any kind**, not even the unused one SAM/editor
   have. It needs the same treatment as SAM/editor (an `authorization_value`-equivalent) built
   from scratch in `embedding_server.py`.
6. **VLM (Qwen/llama.cpp) is structurally the odd one out**: it is hard-locked to
   `host == "127.0.0.1"` (`qwen_service.py:65-66`) with no ASGI layer of its own (it is the raw
   llama-server binary) and no `--api-key` argument in its launch command
   (`qwen_service.py:142-183`). Making VLM independently deployable is a different shape of work
   than SAM/editor/knowledge/embedding: it needs (a) lifting the loopback-only assertion under
   an explicit new non-loopback-approval field mirroring `allow_remote_bind`, and (b) adding
   `--api-key`/equivalent to `command()`, not just wiring an existing FastAPI dependency.
7. **GPU collision is unaddressed everywhere.** `gpu_ids`/`gpu_count`/`max_gpu_workers` exist
   independently on `segmentation` (`config.py:~616-618`), `editor.local` per route
   (`config.py:~1017-1019`), `ExecutionSettings` for correction (`config.py:2482-2512`), and
   implicitly for VLM (`QwenServerConfig.device`/`main_gpu`, `qwen_service.py:44,54`) and
   embedding (unconfirmed in this pass). No `dedicated`/`host_lease` literal, and no
   project-local lease-directory concept, exists anywhere in `config.py` (a whole-file grep for
   `host_lease`/`dedicated` as GPU-sharing terms found nothing). Two independently started
   services on one host can select the same GPU ID today with no rejection and no lease.
8. **Service-info/readiness endpoints are inconsistent across services.** SAM and editor both
   expose `/health` + `/v1/service-info` with capacity/concurrency detail. Correction exposes
   only `/health/live` (no capacity detail found). Knowledge exposes `/runtime-config.json`
   (client-runtime config, not a health/capacity probe) and no `/health`. Embedding exposes
   neither `/health` nor a service-info route — only `/v1/embeddings` itself. WP12's cluster
   smoke (step 8) will need a uniform minimum contract across all six services if it wants one
   consistent readiness check.
9. **Evidence-hash file lists (item 10) exist for the WeeLLM-backed backends and embedding, but
   not for SAM/SDXL under a distinct named constant found in this pass.** Confirmed named
   constants: `flux2_private_http.py:97-125` (`IMPLEMENTATION_FILES`, 29 files, covers
   `managed_service_server.py`, `editor_service.py`, `editor_client.py`, `editor_process.py`,
   `editor_worker.py`, `concurrency.py`, `correction_production.py`, etc.);
   `qwen21_qualification.py:191-260` (`BASE_IMPLEMENTATION_FILES`,
   `SERVICE_IMPLEMENTATION_FILES`, `HTTP_IMPLEMENTATION_FILES`, overlapping but distinct sets,
   also touching `managed_service_server.py`); `embedding_live_smoke.py:35-42`
   (`_IMPLEMENTATION_FILES`, 6 files: `embedding_live_smoke.py`, `knowledge_runtime.py`,
   `managed_embeddings.py`, `qwen_embedding_artifacts.py`, `qwen_embedding_backend.py`,
   `resource_envelope.py`). A targeted grep for an equivalent named constant in `sam3_smoke.py`
   and `editor_smoke.py` (SDXL) found none; `editor_smoke.py:109-113` has only a legacy
   hash-of-hash approval dict (`_APPROVED_BASE_IMPLEMENTATION_CORES`) for one immutable v4
   report, not a general file-list. Per the Lessons Learned entry "Changing shared service code
   stales other routes' evidence" (`tasks/LESSONS_LEARNED.md`), SDXL's service-concurrency report
   does hash `editor_service.py`/`concurrency.py`/`editor_process.py` and other shared files by
   some mechanism; this audit could not locate that mechanism's exact source in the files read,
   so it is recorded as **unconfirmed, not absent** — a later phase should grep more broadly
   (e.g. inside the report-generation code itself, not just the smoke/qualification modules)
   before assuming SDXL/SAM have no evidence-hash scope. **Every one of these lists already
   includes `managed_service_server.py`, `editor_service.py`, `editor_client.py`,
   `editor_process.py`, `editor_worker.py` and `concurrency.py`** — so any WP12-A1 edit to
   `managed_service_server.py` (the inbound-auth wiring fix) will stale the FLUX base/service/HTTP
   evidence and the Qwen-Image base/service/HTTP evidence simultaneously, exactly as WP12's
   phase ordering (all code first, one live pass in B) anticipates.

## Decision impact and tradeoffs

### Gap list by WP12 phase

**Phase A1 (service independence: profiles, inbound key auth, TLS, GPU sharing, bounded
admission — `opus-implementer-high`)**

- Add an inbound-key field to `ManagedServiceApiSettings` (e.g. `inbound_api_key_file: str | None`)
  and thread it into `serve_sam3_service`/`serve_editor_service` so `create_sam3_app`/
  `create_editor_app` finally receive a real `authorization_value` (currently `None` at
  `managed_service_server.py:81,187`). Reuse the existing `hmac.compare_digest` check already in
  both app factories; do not re-implement it.
- Give `embedding_server.py` the same authentication primitive from scratch (SAM/editor already
  have the mechanism; embedding has nothing to reuse).
- Implement a production `RequestAuthorizer`/`TrustedGatewayAuthorizer` backed by a key file for
  correction and knowledge, since today only a loopback-only development stand-in exists
  (`knowledge_server.py:73-87`, `correction_jobs_api.py:948-953`) and the CLI wires neither
  (`cli.py:1380,1445`).
- Lift VLM's hard loopback assertion (`qwen_service.py:65-66`) behind an explicit
  `allow_remote_bind`-equivalent approval, and add an API-key launch argument to
  `QwenServerConfig.command()` (`qwen_service.py:142-183`) — this is new work, not wiring, since
  llama.cpp's own CLI flag needs research/confirmation (see Validation still required).
- Add a TLS-mode field (`none | service | proxy`) to every `*ApiSettings` class and pass
  `ssl_certfile`/`ssl_keyfile` into the five `uvicorn.run` calls (`managed_service_server.py:296`,
  `embedding_server.py:319`, `knowledge_server.py:176`, `correction_production.py:541`); replace
  every fixed `proxy_headers_enabled: Literal[False]` with a validated field gated on `proxy` mode
  and an explicit trusted-proxy address list.
- Add a `gpu_sharing_mode: Literal["dedicated", "host_lease"]` concept and a project-local lease
  directory; today `gpu_ids` is set independently per service
  (`config.py:~616-618` segmentation, `~1017-1019` editor, `2482-2512` correction execution) with
  no cross-service check at all — `dedicated` collision rejection and `host_lease` contention are
  both greenfield.
- Unify the service-info/readiness contract: correction, knowledge and embedding currently lack
  the `/health` + `/v1/service-info` pair that SAM/editor already have; decide whether WP12
  requires parity or documents the asymmetry.

**Phase A2 (editor `/v1/images/edits`, WP7 executor routing, P2-B/P3-8/P3-A fixes —
`opus-implementer-high`)**

- Build `/v1/images/edits` in `editor_service.py` alongside the existing `/v1/edit`
  (`editor_service.py:1057`), reusing the same `_EndpointAdmission`/deadline/auth scaffolding once
  A1 wires `authorization_value` through.
- Any edit to `managed_service_server.py`, `editor_service.py`, `editor_process.py`,
  `editor_client.py`, `editor_worker.py` or `concurrency.py` for A1/A2 will stale the FLUX
  base/service/HTTP evidence (`flux2_private_http.py:97-125`) and the Qwen-Image
  base/service/HTTP evidence (`qwen21_qualification.py:191-260`) simultaneously — plan the single
  live re-qualification pass (phase B) to cover all affected routes, not just the one directly
  touched.

**Phase B (one live GPU re-qualification — `opus-implementer-high` with `gpu-live-run`)**

- Re-run FLUX/Qwen-Image base, service-concurrency and HTTP qualification once, after A1+A2 land,
  because both phases touch the shared files every one of the three evidence-hash lists includes.
- Confirm (or correct) the "unconfirmed, not absent" SDXL/SAM evidence-hash-scope question from
  finding 9 above before assuming SDXL/SAM evidence is unaffected by the A1 auth-wiring change —
  `managed_service_server.py` is directly edited in A1 and is very likely in scope for at least
  the SDXL service-concurrency report per the cited Lessons Learned entry, even though this audit
  could not locate the exact hashing source.
- Confirm whether embedding's device/GPU selection (unconfirmed location in this pass, likely
  `managed_embeddings.py`/`qwen_embedding_backend.py`) needs a `host_lease` hook too before the
  cluster smoke (step 8) claims full GPU-sharing coverage.

**Phase C (Dockerfiles, compose, static validation — `sonnet-implementer-medium`)**

- No blocking finding from this audit; compose mounts (models read-only, caches/temp/secrets from
  project-local paths) are orthogonal to the auth/TLS/GPU gaps above and can proceed once A1's
  config shape (new TLS/key/GPU-sharing fields) is stable, so compose's example env vars name the
  right settings.

### Items this audit could not confirm (flag explicitly, do not treat as resolved)

- Knowledge's `/imports`, `/imports/validate` and `/assets/{id}/regions` byte-vs-path semantics
  (`knowledge_api.py:760-862`).
- Knowledge's outbound reach to the embedding service (protocol, identity check, key file) inside
  `knowledge_production.py`/`compose_production_embedding_runtime`.
- Embedding's own GPU/device selection code path (`managed_embeddings.py`/
  `qwen_embedding_backend.py`) and whether it independently sets `CUDA_VISIBLE_DEVICES` or similar.
- The exact source of SDXL/SAM's evidence-hash scope (finding 9); the Lessons Learned entry proves
  it exists in some form, but this pass did not locate the constant.
- Whether llama.cpp b10883 (the pinned VLM runtime, per N030) actually supports an `--api-key`
  flag or equivalent — this audit inspected only this project's `qwen_service.py` command
  builder, not llama.cpp's own source, so "VLM has no key flag today" is a fact about this
  project's launch command, not a claim about llama.cpp's capability.

## PM addendum: SDXL and SAM 3 evidence-hash scope (2026-09-26)

This resolves finding 9's "unconfirmed" item. It is code inspection by the PM at HEAD `724c2c6`.

- **SDXL service concurrency:** evidence is bound by `_service_implementation_sha256()` (`editor_concurrency_smoke.py:932-949`), which hashes these files:
  - `concurrency.py`, `editor_concurrency_smoke.py`;
  - `editor_contracts.py`, `editor_process.py`, `editor_service.py`;
  - `editor_worker.py`, `editor_worker_protocol.py`;
  - `local_editor.py`.
  Any WP12-A1 or A2 edit to these files stales the SDXL service evidence, so phase B must re-run it.
- **SDXL base smoke:** bound by `_implementation_sha256()` (`editor_smoke.py:1268-1272`), which hashes `editor_smoke.py` and `local_editor.py`.
- **SAM 3:** `sam3_smoke.py` and `sam3_parity.py` carry no implementation-hash constant; they hash only fixtures. SAM 3 live evidence is therefore not staled by code hashing, but phase B still re-runs the SAM 3 service smoke after the A1 authentication and TLS changes, as behavioural evidence.

## Validation still required

This is a code-inspection-only note; no test was run and none is required for a step-1 audit. The
implementing phases (A0-A2) need: unit tests for the new `authorization_value` wiring (missing
key / wrong key / correct key, per WP12 step 3 acceptance), unit tests for the TLS mode field
validation, unit tests for `dedicated`/`host_lease` GPU-sharing rejection and contention, and a
CPU-only test double for VLM's lifted loopback assertion. Live GPU evidence is explicitly deferred
to phase B per the master brief's phase ordering ("most WP12 code lives in evidence-hashed service
files... every code phase lands first, then a single live phase"). No credentials, hardware or
network access were used or are required for this note.

## Index update

Added as row N036 in `docs/note/README.md` with purpose, usage (WP12-A1/A2/B/C) and evidence
status (code inspection only, HEAD `724c2c6`, uncommitted WP10 work ignored).
