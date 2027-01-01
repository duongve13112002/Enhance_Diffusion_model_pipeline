# Deployment guide (R2 WP12 step 10)

Decision 1011 profiles bind every active VLM role to a named backend. Configure local model descriptors and endpoints together with `vlm_backends` and `vlm_role_backends`; cloud roles also need their existing project-local credentials and validated ledger windows. The loader rejects mismatches or an ungranted role, and logs sharing between active roles. [Role configuration and deployment limits](note/R3-vlm-role-backends.md).

This is the operator-facing deployment guide for running every project service
(correction, VLM gateway plus llama.cpp, SAM 3, each editor, knowledge and
embedding) on its own host or cluster. It consolidates the standalone-profile,
authentication, TLS, GPU-sharing, admission and container facts that WP12-A1,
WP12-A2 and WP12-C already implemented, and states plainly what is
CPU-tested versus GPU-live-qualified today.

Read [architecture.md](architecture.md) first for the module boundaries and
invariants; this guide only covers running the services, not their internal
design. Container build/run facts live in
[deployment-containers.md](deployment-containers.md); this guide links to it
rather than repeating it.

## Evidence status (read this before trusting any capability claim)

- **WP12-A0/A1/A2 (code):** `DONE`, merged to `main` (commits `241f81f`,
  `d9a50e4`, `b2b640e`, and the WeeLLM pin bump `de0fa799329d`). Every rule in
  this guide is implemented and CPU-tested (`unit`/`mock_contract` evidence).
- **WP12-B (live GPU re-qualification on the single 8 GB Windows GPU):**
  done in phases B1-B2f (2026-09-26 to 2026-09-28) and requalified for R2
  under `runs/r2-final/` (latest set `20261006-122105`).
  `configs/dev.yaml` binds those real reports; the evidence checkers pass
  (`tasks/archive/closed-20261231/R2_FINAL_REPORT_DRAFT.md`, section 6). `configs/linux-h200.yaml`
  has no Linux live evidence: its SDXL bindings are all-zero placeholders that
  fail closed until H200 evidence is bound.
- **Still `not_run` or not qualified:** a real multi-host run, Linux live,
  H200 and multi-GPU measurements, and container build and start. The B3
  loopback cluster smoke ran live twice on one 8 GB GPU and is recorded as
  not qualified there (decision 152b). Do not read any diagram, port number
  or example profile in this guide as proof that a live multi-host
  deployment has been measured.
- Label every capability below as either **implemented, CPU-tested** or
  **live-qualified (single 8 GB Windows GPU)**; a change to a hash-scoped
  source file makes the bound evidence stale until it is requalified.

## 1. Topology: which service calls which

```
operator/curator (HTTPS + key)
        |
        v
  correction service  --HTTPS+key-->  VLM gateway (vlm-serve)  --loopback-->  llama-server (Qwen3.5-2B GGUF)
        |
        |--HTTPS+key-->  SAM 3 service (sam3-serve)
        |
        |--HTTPS+key-->  editor-serve (SDXL | FLUX.2 Klein | Qwen-Image-2.1)
        |                    served endpoint: POST /v1/images/edits
        |
        '--HTTPS+key-->  knowledge service (knowledge-serve)
                                |
                                '--HTTPS+key-->  embedding service (embedding-serve)
```

- **Correction** is the only service the operator or an upstream
  prompt-enhancement/generation pipeline calls directly. It never shares a
  filesystem or in-process object with any downstream service; every hop is a
  versioned network protocol.
- **VLM.** The correction service (planner, audit, verifier) and any other
  caller reach Qwen3.5-2B only through the project's own `vlm-serve` gateway
  (`vlm_gateway.py`), which fronts a loopback-only `llama-server` process.
  `llama-server` itself is never given a non-loopback bind or an API key
  (N037): its `--api-key` check is not constant-time and its TLS support
  depends on an OpenSSL build flag the pinned release manifest does not
  declare. The gateway forwards only `POST /v1/chat/completions`
  (non-streaming) and owns the constant-time key check, TLS, bounded
  admission, byte bounds and deadlines.
- **SAM 3.** Reached at `POST /v1/segment` (existing wire) through the
  `Sam3ExternalClient`/`create_sam3_app` pair, both already versioned with
  `X-SAM3-Contract-Version`.
- **Editors (SDXL, FLUX.2 Klein, Qwen-Image-2.1).** Correction reaches every
  local editor only through its served `POST /v1/images/edits` endpoint
  (`images_edit_endpoint.py`), as an `editor.openai_images_routes` binding
  with `protocol: openai_images_edit`. This is the same OpenAI-compatible
  Images Edit protocol used for external `openai_images_edit` routes
  (managed WeeLLM, external SGLang Diffusion, external vLLM-Omni), so
  swapping a local editor for a remote one is a configuration change, not a
  code change. `POST /v1/edit` (the project-only wire) still exists on every
  `editor-serve` process, but **only** for `editor-bootstrap`,
  `*-live-smoke`, `*-live-qualification` and other qualification/smoke tools;
  a standalone correction profile (`service_profile: correction`) refuses to
  load an ordered `project_editor_v1` route at all, and a full profile that
  orders one is refused at composition, before any store opens
  (`correction_production._MANAGED_LOCAL_EDITOR_BACKENDS` /
  `_CORRECTION_ROUTE_PROTOCOLS`).
- **Knowledge and embedding.** The knowledge curator API no longer hosts a
  managed embedding model in-process (decision 364(3)); it reaches the backend
  over HTTPS as an `openai_embeddings`-protocol client to a standalone
  `embedding-serve` process on the other host. The embedding service has its own
  `embedding` section (`engine` plus `api`) and `resources` block, and
  `knowledge.embedding` is an external binding to it. The section also carries the required
  bool `preload_libraries_at_startup` (R-261): `true` imports torch, transformers and the Auto
  classes before the listener binds, so `/health` answers only after the import and the first
  request does not spend its 60 s deadline on it (measured lazy cost 11.4-56.0 s, `timing/
  import-runs.jsonl` of the demo706 scout). It loads no weights, touches no device and takes no
  GPU lease; weights still load on demand and unload on drain. A failed import exits embed-serve
  non-zero before it binds, with no lazy fallback. `false` keeps the lazy import and the 504
  risk on a cold first request. All five committed embedding profiles say `true`.
  The section also carries the required `startup_priming_timeout_seconds` (R-261,
  R3-EMBED-PRIME): a positive number runs one start-up self-test inside the listener's own
  startup, before `/health` answers: the backend loads through the normal lease and lifecycle
  path, serves one tiny embed and (idle timeout 0) unloads again, so nothing stays resident and
  the first real request no longer pays the checkpoint hash and the first forward (about 40 s of
  the ~64 s cold request measured on the 8 GB board). The number is that self-test's whole
  deadline in seconds (the service start then takes about the import time plus that load, ~2
  minutes cold; the health wait of the launcher and any supervisor must be longer). `null`
  disables it. A failure or timeout aborts the start (no lazy fallback). The committed Qwen3-VL
  profile says `180.0`, the other four `null`; a local profile that predates the key is refused
  until it names the key.
- **Protocol versions in play:** `X-SAM3-Contract-Version` (SAM), the
  OpenAI SDK's own versioning for `POST /v1/images/edits` (recorded per route
  as `protocol_revision`, for example `openai-3.13.0`), the WP10
  OpenAI-compatible chat-completions subset for the VLM gateway, and
  `openai_embeddings`/`protocol_revision` for embedding. Every downstream
  binding names its endpoint, protocol, protocol revision and model identity
  explicitly; correction verifies the identity before use and never infers a
  model from a filename or a bare URL.

## 2. Standalone service profiles

Every YAML profile declares `service_profile`. A full single-host profile
(`dev.yaml`, `linux-h200.yaml`) uses `service_profile: null` and remains the
`managed_local` single-host development mode: every service resolves and
holds the same tree, in-process. A **standalone** profile names exactly one
service kind (`sam3 | editor | vlm | knowledge | embedding | correction`) and
validates only the sections that service owns; a section owned by another
service must be `null` or disabled.

Eight tracked examples exist in [`configs/services/`](../configs/services/) and
the host-set examples in [`configs/hosts/`](../configs/hosts/):

| Example | Service | Serve command | GPU sharing |
|---|---|---|---|
| `sam3.example.yaml` | SAM 3 | `sam3-serve` | `dedicated`, GPU 0 |
| `editor-sdxl.example.yaml` | SDXL editor route `sdxl-editor` | `editor-serve --service-id sdxl-editor` | `dedicated`, GPU 1 |
| `vlm.example.yaml` | Qwen VLM gateway in front of loopback `llama-server` | `vlm-serve` | `dedicated`, GPU 2 |
| `vlm-attached-vllm.example.yaml`, `vlm-attached-sglang.example.yaml` | Qwen VLM gateway in front of an operator-started vLLM or SGLang on loopback (S5, `not_run` live) | `vlm-serve` | `dedicated` host admission, no lease taken, GPU 0 (`resident` member) |
| `embedding.example.yaml` | managed Qwen3-VL-Embedding-2B text embedding (1024-d, decision 560) | `embedding-serve` | `exclusive` (`dedicated` lease), GPU 3 |
| `embedding-mistral-multimodal.example.yaml` | managed Mistral-Multimodal-Embed-1B text and image embedding (1024-d, decision 839, selectable, not the default; live load `not_run` on this commit, L40S recheck needs its own go) | `embedding-serve` | `exclusive` (`dedicated` lease) |
| `knowledge.example.yaml` | knowledge curator API | `knowledge-serve` | none (reaches embedding over HTTPS) |
| `correction.example.yaml` | correction jobs API | `correction-serve` | none (every downstream is an HTTPS endpoint) |

**Attached VLM backend (S5).** With `vision.deployment_mode: attached` the operator
starts vLLM v0.30.0 or SGLang v0.5.20 (launch flags in the example's header) on
the same host's loopback, and `vlm-serve` only polls it: `/health`, `/v1/models`
(exactly the configured alias), the version route and an optional `/metrics`
scrape, then forwards inline-image chats. The gateway takes no GPU lease and
releases nothing; a drain stops the poller and never touches the server, and it
ends `stopped_resident` (exit status 5, never `closed`, never `failed`) because no
release is proven: the operator's model keeps its VRAM and the counters report
`loaded: true` and `release_proof_none`; only exit status 0 is a proven release,
and a failed close still exits 4. The
server's declared GPU bytes are admitted by the host file as a `resident`
member. While the server is unreachable, unhealthy or not yet polled, `/ready` is
503 `service_starting` with `Retry-After` (never `failed`: restarting the
gateway would not help); swapped to another alias or version, or answering a
200 the protocol refuses (a model list or version that is not readable), the keyed
`/ready` reason is `backend_identity_mismatch` without `Retry-After`, the keyed
`/metrics` carries `service_ready_fault` and the log names the reason once per
episode. A route that merely does not answer (a 404 or 5xx from the version
route included) is an outage, not a mismatch: `service_starting` with
`Retry-After`, no fault code and no log line. Chats get 503
`service_starting`, `upstream_unavailable` or `backend_identity_mismatch`; a
client of the S3 dispatch waits out the advice of the first two (never past its
deadline) and excludes the endpoint for the rest of the call on the third.
The two readiness timeouts have no ceiling, but their derived freshness window
(`readiness_poll_interval_seconds` + 2 x 4 x `readiness_probe_timeout_seconds`)
must be finite or the profile is refused.
See [configs/README.md](../configs/README.md#standalone-service-profiles-r2-wp12-a1)
and the [protocol note](note/R3-s5-backend-protocols.md).

Every serve command loads its profile with `load_service_settings` (`cli.py`),
which refuses a profile of another kind. A full profile still starts any
serve command, for local development.

These examples are templates: the `*.internal.example` hostnames, the
`.secrets/` key and certificate files, and the evidence paths must be
replaced by the operator before a real deployment (see the open items in
section 9). `configs/hosts/gpu-host.example.yaml` declares one host's full
GPU service set (SAM 3, the SDXL editor, VLM and embedding on GPUs 0-3), used
by `dedicated` GPU-sharing validation.

**Correction's downstream identity binding.** Correction never trusts a bare
URL. Each downstream binding (`vision`, `segmentation`,
`editor.openai_images_routes.<route>`, `knowledge.embedding`) names, and the
loader validates:
- the endpoint (`base_url`, plus `tls_ca_bundle_file` for outbound trust);
- the protocol and its revision (`protocol`, `protocol_revision` /
  `runtime_release`+`runtime_revision`, `model_variant` where applicable);
- the model identity (`model_alias`, `model`, `model_variant`, or the pinned
  `artifact_repository`/`artifact_revision` pair);
- the key file (`service_api_key_file`), loaded only by project Python code
  and never logged.

Configuration reference: [`configs/README.md`, "Standalone service
profiles"](../configs/README.md#standalone-service-profiles-r2-wp12-a1) and
["Served Images Edit and the correction
switch"](../configs/README.md#served-images-edit-and-the-correction-switch-r2-wp12-a2).

## 3. Inbound key files

A non-loopback bind on any listener (SAM 3, editor, the VLM gateway,
knowledge, embedding, correction) requires `inbound_api_key_file`, a direct
child of `.secrets/`, loaded only by project Python code through
`SecretLoader` (`service_boundary.load_inbound_security`). Rules, enforced at
load time and at request time:

- **At least 32 characters**, in the RFC 6750 `b64token` grammar
  (`A-Z a-z 0-9 - . _ ~ + /`, optional `=` padding). A shorter or
  malformed key fails to load (`ServiceBoundaryError`), not at request time.
- **Constant-time comparison.** `InboundKeyMiddleware` compares the whole
  `Authorization` header value with `hmac.compare_digest` against the loaded
  key (either `Bearer <key>` for the Bearer-style services, or the raw key
  for SAM 3 and the editor's legacy header convention). Exactly one
  `Authorization` header must be present.
- **A fixed 401 with no detail.** A missing, wrong or malformed key returns
  the same JSON body (`{"error": {"code": "unauthorized"}}`) with
  `WWW-Authenticate: Bearer`; the key is never included in any log or error
  message. A WebSocket connection with a bad or missing key is closed with
  code 1008.
- **A non-loopback bind requires both a key and TLS** (`tls.mode: service`;
  `proxy` mode also requires a key but keeps the listener on loopback behind
  a same-host proxy). Loopback without a key stays allowed, for local
  development.
- **One owner per key file.** Every profile enforces (load-time checks,
  `configs/README.md`): no key file is shared between two different listener
  sections in one profile; no outbound `service_api_key_file` equals another
  listener's inbound key or the Gemini provider key; and within one
  `editor-serve --service-id` process, the runner's own key may repeat across
  its `local`/`local_services` entries, but two different `--service-id`
  processes must never share a key.
- **`GET`/`HEAD /health` (and correction's `/health/live`) stay public**, so
  liveness probes need no credential. `GET /ready`, `GET /metrics` and
  `GET /v1/service-info` need the service key, unless the profile sets
  `signals.ready_public: true` (a load-balancer profile; `/ready` then answers
  only `{"ready": bool}`).

Key-to-actor mapping: knowledge and correction map one inbound key to exactly
one `gateway_actor_id` through `GatewayKeyActorAuthorizer` /
`gateway_key_request_authorizer`; a `gateway_actor_id` requires both a key
file and `trusted_gateway_required: true`.

Code: [`service_boundary.py`](../src/image_correction/service_boundary.py).
Research: [N037](note/N037-wp12-service-boundary-libraries.md).

## 4. TLS modes

`tls.mode` is one of:

- **`none`** — plain HTTP. Only valid for a loopback bind.
- **`service`** — the listener terminates TLS itself. `tls.certificate_file`
  and `tls.private_key_file` are separate direct children of `.secrets/`,
  validated for existence, size (at most 1 MiB) and readability, and
  preflighted with `ssl.SSLContext(PROTOCOL_TLS_SERVER).load_cert_chain`
  before uvicorn binds. An encrypted private key is refused at once with a
  redacted "certificate or key is invalid" error; the preflight never waits
  for a passphrase. A non-loopback bind requires `tls.mode: service` (or
  `proxy`) plus a key.
- **`proxy`** — the listener stays on loopback behind a **same-host, trusted
  proxy only**. `tls.trusted_proxy_addresses` is an explicit, non-empty list
  of loopback IPs or CIDRs; uvicorn's own environment-driven `proxy_headers`
  support is **always disabled** (`proxy_headers=False` on every runner,
  because its `FORWARDED_ALLOW_IPS` environment fallback is hidden
  configuration, N037). Instead, `tls.mode: proxy` wraps the app in uvicorn's
  `ProxyHeadersMiddleware` with the explicit trusted-proxy list, so
  `X-Forwarded-For`/`X-Forwarded-Proto` are honoured only from a listed
  proxy and ignored from any other client. `proxy_headers_enabled` must be
  `true` exactly in this mode.

**Outbound trust.** Every outbound binding (`vision`, `segmentation`,
`editor.local*`, each `editor.services`/`editor.openai_images*` route,
`knowledge.embedding`) declares `tls_ca_bundle_file`, with verification
always on (`ssl.create_default_context`, hostname and certificate checks
never disabled, `trust_env=False` everywhere so no ambient environment
variable can redirect trust):

- `null` for plain HTTP, or for a public HTTPS endpoint that should use
  httpx's default trust store (certifi).
- Required (non-null) for an HTTPS endpoint on a loopback host
  (`127.0.0.1`, `::1`, `localhost`), because no public CA certifies a
  loopback address.
- A project-relative `.pem`/`.crt` file **outside** `.secrets/` (public trust
  material, at most 4 MiB), preflighted the same way.

In `loopback_test_security` mode, a CA is refused if its lexically normalized
path or its fully resolved path lies under another run's `.tmp/<run>/.secrets`,
the active run's private credential root, or the project's `.secrets`. The active
and project private roots also exclude their resolved junction targets. Other-run
private roots are recognized by their `.tmp/<run>/.secrets` spelling; a public
alias of another run's junction-backed private root remains allowed (PM residual
decision pending user review). The runner never creates such junctions. This is a
location-only rule and does not establish certificate provenance.

Code: [`outbound_tls.py`](../src/image_correction/outbound_tls.py). Research:
[N037](note/N037-wp12-service-boundary-libraries.md).

## 5. GPU sharing

Every managed GPU section (`segmentation`, each managed editor route,
managed `vision`, managed `knowledge.embedding` on CUDA) declares a required
`gpu_sharing` block (`null` only for CPU and external providers):

- **`mode: dedicated`** — the service takes an all-or-nothing, non-waiting
  OS-level lock on its configured CUDA index(es) and never waits; a
  contending holder is `GpuLeaseConflictError`, mapped to
  **HTTP 503 `gpu_lease_conflict`**. `dedicated` is allowed only in a
  standalone profile and requires `host_service_set` (a
  `configs/hosts/*.yaml` file): validation rejects a GPU claimed by another
  member, a non-member server, or a mismatched lease directory or host set.
- **`mode: host_lease`** — the service waits up to the configured
  `lease_timeout_seconds` (finite, above 0 and below the service's own
  request/startup deadline; no source ceiling, decision 315) for its GPU(s). On timeout, each service reports
  busy in its own existing shape: SAM 3, the editor and the VLM gateway
  return **429 `overloaded`**; embedding returns **503
  `managed_embedding_backend_unavailable`**, which may carry the optional
  `error.cause` ([gpu-execution.md](gpu-execution.md)). Development-profile timeouts:
  SAM 60 s, editors 120 s, VLM 60 s, embedding 30 s.
- **Lease mechanics** (both modes): one exclusive OS file lock per CUDA index
  under `<lease_directory>/gpu-<index>.lock` (Windows `msvcrt.locking`,
  Linux `fcntl.flock`), in a project-local directory under `.tmp/`
  (`./.tmp/gpu-leases` in every tracked example; the compose file mounts this
  as a shared volume). The operating system releases the lock when the
  holding process exits or is killed, so a crashed holder never strands the
  GPU (a bounded wait absorbs the OS's release delay). Lease state is
  reported in `/v1/service-info`. The lease directory must be on a local
  filesystem; a network or cluster filesystem is refused.
- **`resources.share: budgeted`** (DINO and OCR only, B2) — members co-reside
  on one GPU under the `gpu-lease/3` byte ledger while their
  `workers_per_gpu x (budget + reserve)` needs fit the GPU total declared in the
  `host-resources/1` host file; a full GPU waits like `host_lease`. Details:
  [`gpu-execution.md`, "Budgeted co-residency"](gpu-execution.md#sharing-gpus-between-independent-services-r2-wp12-a1).
- **The H200 default (user decision 41):** `configs/linux-h200.yaml` uses
  `host_lease` for every GPU service (SAM 60 s, editor 120 s, VLM 60 s,
  embedding 30 s), until the real server topology is known. Switching a host
  to `dedicated` with a host set is a configuration change only.
- **Qwen3-VL-Embedding-2B beside other GPU services (T-VL-EMBED review A F-2).**
  The service peaks near 5.9 GB allocated at 1024 wide (declared as a 6 GiB
  budget plus a 1 GiB reserve, 7 GiB) and, with the `allocator_zero` release
  proof, is modelled as keeping its 1 GiB CUDA context resident while idle. On the measured 8 GB board the host-set
  admission therefore refuses it beside DINO (`idle members' resident bytes
  exceed ...`) and admits it beside the OCR readers or on a larger board; an
  `exclusive` share refuses any other member and a profile that names the host
  file without being listed is refused (`tests/unit/test_host_service_set_b2.py`).
  `embedding-qwen3-vl.example.yaml` declares `host_service_set: null` because the
  8 GB example host cannot hold it beside DINO; the runtime lease directory still
  serialises the in-repo GPU services. Order on a single 8 GB GPU: the external
  VLM (llama.cpp) and the FLUX editor are not in the host file, so the admission
  cannot see them and they must be stopped (or the embedding service must not run)
  while the other holds the GPU; start order is VLM or editor first, embedding on
  demand after the owner's queue drains. The retained 1 GiB reserve is an
  unmeasured proposal until the GPU run reads the real post-unload residency.

Code: [`gpu_lease.py`](../src/image_correction/gpu_lease.py),
[`gpu_ledger.py`](../src/image_correction/gpu_ledger.py),
[`host_service_set.py`](../src/image_correction/host_service_set.py). Docs:
[`gpu-execution.md`, "Sharing GPUs between independent
services"](gpu-execution.md#sharing-gpus-between-independent-services-r2-wp12-a1).

## 6. Admission, backpressure and health

Every service has bounded admission with a documented status for a full
queue, and per-request deadlines:

| Service | Admission bound | Full queue / busy | Past deadline |
|---|---|---|---|
| SAM 3 | `max_concurrent_requests` + bounded queue | 429 `overloaded` | 504 `deadline_exceeded` (also `out_of_memory` → 507, `setup_required` → 503) |
| Editor (`/v1/edit` and `/v1/images/edits`) | `max_concurrent_requests` (`_EndpointAdmission`) | 429 `overloaded` | 504 `startup_timed_out` / `deadline_exceeded` (also `out_of_memory` → 507, `setup_required` → 503) |
| VLM gateway | `vision.service.max_concurrent_requests` (≤ replicas × `server_parallel_slots`) | 429 `overloaded`; separately, uvicorn's `limit_concurrency` (`max_open_connections`) answers 503 `text/plain` before authentication | upstream timeout → 502/503 mapped codes |
| Generation, correction | `max_concurrent_jobs` running; waiting jobs have no count limit, only `queue.disk_budget_bytes` and `queue.min_free_bytes` ([`job-queue/1`](../contracts/README.md#waiting-queue-job-queue1)) | 202 and a place in line; 429 `queue_storage_budget`, 413 `queue_request_exceeds_budget`, 507 `queue_disk_reserve`, 503 `queue_store_busy` | `queue.max_wait_seconds` while waiting; then per-stage deadlines (`planning_timeout_seconds`, `candidate_timeout_seconds`, ...) |
| Knowledge | `max_concurrent_requests` | 503 `service_busy` (also `store_capacity_exhausted`) | existing per-route deadlines |
| Embedding | `max_concurrent_requests` | 503 `service_busy` | existing deadlines |

**Signals and the connection guard (R3-SERVICE-RESOURCES S1).** The in-application
cap above is the only cap on SAM 3, the editor, DINO, embedding, correction,
knowledge and OCR: their uvicorn `limit_concurrency` is gone, because it counts
every open connection (health and readiness pollers included) and answers a
plain-text 503. `GET /health`, keyed `GET /ready` and `GET /v1/service-info` are
never counted against a cap and are answered while it is full; a full cap is
`/ready` 200 with `"saturated": true`. Refusals carry
`Retry-After: <signals.retry_after_seconds>` (every 429 except
`resource_limited`; a 503 only for a transient code or a `/ready` that is
`service_starting` or `service_draining`, never for a state that needs a restart).
**The VLM gateway keeps its `max_open_connections` guard, so pollers count against
it; at that count `/ready` and `/health` get uvicorn's plain-text 503 (no JSON, no
`Retry-After`), which is "unknown", not "saturated". Size it for the expected
number of pollers.** Wire and reasons: [contracts/README.md](../contracts/README.md)
(`service-signals/1`).

**Stopping a service (R3-SERVICE-RESOURCES S2).** Send SIGTERM (Linux), Ctrl+C or
`CTRL_BREAK_EVENT` (Windows), or call keyed `POST /v1/drain` from a pre-stop hook;
each ends the process after a drain. The listener stays open while draining: `/ready`
answers 503 `service_draining`, new work gets 503 with `Retry-After`, in-flight work
finishes until `scaling.drain_deadline_seconds` and is then cancelled; the service
then unloads and releases its leases. Exit status `0` means the release was proved;
`4` means the close failed or its proof was missing, so check the GPU before
restarting. Set the orchestrator's stop timeout (ECS `stopTimeout`, Kubernetes
`terminationGracePeriodSeconds`) above the drain deadline plus the unload time
(ECS on Fargate documents a 120 s `stopTimeout` maximum, so a profile with a longer
deadline, such as correction at 1400 s, cannot drain fully there);
SIGKILL before then skips the close, and correction then settles its jobs at the next
start (`recover_interrupted`). Closing the Windows console window is not a graceful
stop (Windows allows about 5 s).

CPU tests show non-sequential execution with explicit test doubles (two
in-flight VLM gateway requests admitted while a third gets 429; parallel SAM
slots and overlapping editor workers on distinct simulated GPUs; parallel
leases on distinct GPUs and serialization on one shared GPU). **This is
simulated-worker evidence, not measured live multi-request overlap** — the
real overlap, queueing and latency measurement is WP12-B step 8 (the
loopback cluster smoke), which has not run.

Knowledge health returns `status` (`alive`, or `degraded` when an operator accepted SQLite risk), `service: knowledge-curator`, `protocol_version: v1`, and `sqlite`: `driver`, `module_version`, `distribution_version`, `sqlite_version`, `sqlite_source_id`, `minimum_version`, `wal_reset_fixed`, `accepted_risk`. This public engine provenance was measured at setup; health opens no database file or connection and exposes no database-instance identity. Keep accepted-risk text free of private information. A SQLite driver setup error stops the store and app from being created. The defensive health failure response uses 503 with `status: unhealthy` and `reason: sqlite_runtime_unavailable` if setup identity becomes unavailable. Detected database rollback remains a data-request refusal; health must not turn it into a restart signal. Existing GPU-cleanup liveness failures still return 503.

**`/health` and service-info.** `GET`/`HEAD /health` is public on every
service (correction also exposes `/health/live`). Capacity/service detail is
exposed inconsistently by design/history: SAM 3 and the editor expose
`GET /v1/service-info` (capacity, concurrency, lease state, the editor's last
completed batches with each caller's admission time as `recent_batches` for every
backend since WP12-B1, and for FLUX/Qwen additionally `server_pid`); the VLM gateway exposes
`GET /v1/service-info` and `GET /v1/models`; knowledge exposes
`GET /health` and `GET /runtime-config.json` (client-runtime config, not a
capacity probe); embedding exposes `GET /health` (added in WP12-A1), `GET
/v1/service-info` (S1) and `POST /v1/embeddings` itself. Since S1 every served
service also carries the uniform `service-signals/1` set (keyed `/ready`, the
`signals` capacity block, `replicable`); the existing per-service `capacity` keys
are unchanged. Knowledge has no service-info route and reports the block through
`/ready` only.

## 7. Scaling from one GPU to several

- **Within one host:** add more `configs/hosts/*.yaml` members and start
  more `editor-serve --service-id <id>` / `sam3-serve` / `vlm-serve` /
  `embedding-serve` processes, each with its own standalone profile and its
  own `gpu_ids`/`gpu_sharing` (for DINO, OCR and embedding: `resources.gpu_ids`
  and `gpu_lease`; each GPU is charged `workers_per_gpu x (budget + reserve)`).
  `dedicated` mode statically rejects two
  members claiming the same GPU; `host_lease` serializes contenders on the
  same GPU behind a bounded wait; `budgeted` admits contenders together while
  their budgets fit.
- **Across hosts:** every hop between services is already an HTTPS endpoint
  plus a key plus an explicit protocol/model identity, so a downstream
  service (SAM 3, an editor, the VLM gateway, embedding) can move to another
  host or cluster by editing only the calling service's binding — no code
  change, no shared filesystem, no shared in-process object.
- **What is measured today:** CPU-simulated non-sequential admission per
  service (section 6), and GPU-lease contention/all-or-nothing/crash-release
  with a real killed child process (WP12-A1, 50/50 fresh-process repetitions).
- **What is not yet measured:** real multi-request throughput/latency/VRAM
  on a live GPU (`gpu_live` evidence for the served Images Edit endpoints),
  and a real multi-host run. Both are explicitly `not_run` and scoped to
  WP12-B (which is currently `BLOCKED`) and beyond.
- **Editor image reuse:** one `editor` container image serves whichever
  backend (SDXL, FLUX.2 Klein, Qwen-Image-2.1) its mounted profile and
  `--service-id` select — adding a new editor instance is a new
  `configs/services/editor-<backend>.example.yaml` profile plus a new
  compose service block, never a new Dockerfile
  ([deployment-containers.md](deployment-containers.md#adding-another-editor-backend-to-compose)).

## 8. Docker and compose

Per-service Dockerfiles and an example compose file exist under
[`deploy/`](../deploy/README.md); see
[deployment-containers.md](deployment-containers.md) for the full build/run
reference (base-image pins, dependency-install order, the VLM/llama.cpp
Linux capability limit, and the compose network-identity gap) — it is not
repeated here. In short:

- Six Dockerfiles under `deploy/docker/`, each on a digest-pinned base
  (`python:3.12-slim` for correction/knowledge, `nvidia/cuda:13.0.3-runtime-
  ubuntu24.04` for SAM 3/editor/embedding/VLM, covering Hopper/H200 and
  Blackwell), each running as one non-root user, installing only from the
  project's pinned requirement files.
- `deploy/compose.example.yaml` starts one container per service from its
  standalone example profile, mounts `models/` and `.secrets/` read-only,
  gives each GPU service a `.tmp/gpu-leases` shared volume, and reserves the
  GPU device matching that profile's `resources.gpu_ids` (every GPU service
  since B3).
- `tests/unit/test_wp12c_docker_compose.py` statically enforces every rule
  above.
- **The image build and container start are `not_run`** (user decision 23);
  nothing in this guide or in WP12-C constitutes a live container-runtime
  test.

## 9. Open items (do not treat as resolved)

- **Compose placeholder hostnames.** The mounted example profiles use
  `*.internal.example` hostnames for inter-service `base_url` fields; the
  example compose file does not rewrite these to Docker Compose service DNS
  names (for example `https://editor-sdxl:8100/v1`), and no matching TLS
  certificate SANs are generated. An operator running the example compose
  file as-is must first replace these hostnames (or add DNS/hosts entries)
  and issue certificates whose SANs match, on every profile that names
  another compose service. See
  [deployment-containers.md, "Compose network-identity gap"](deployment-containers.md#compose-network-identity-gap).
- **The Linux llama.cpp pin.** The only pinned llama.cpp artifact manifest
  in this repository is `configs/artifacts/llama-b10883-windows-x86_64-cuda13.json`
  (Windows). No Linux llama.cpp b10883 CUDA build is pinned by hash anywhere
  in the project. `deploy/docker/vlm.Dockerfile` therefore ships only the
  project's own `vlm-serve` gateway (no Torch, no `llama-server` binary) on
  the CUDA runtime base; it can run the gateway only in `external` vision
  mode against a VLM served from elsewhere until an operator separately
  verifies and pins a Linux llama.cpp release (a new
  `configs/artifacts/*.json` manifest plus a `linux` runtime profile). This
  is a documented capability limit, not a placeholder.
- **The `cu130` wheel index.** `https://download.pytorch.org/whl/cu130` was
  resolved by naming convention only (N040); it was not re-queried against a
  real `pip install` in WP12-C, because the image build is `not_run`. The
  first real image build should record the actually resolved wheel
  filenames/hashes.
- **WP12-B is `BLOCKED`.** Another project's `llama-server` process holds
  about 2.3 GB of the shared 8 GB development GPU. The PM does not stop
  another project's process; the user must stop it or approve stopping it
  before WP12-B (live re-qualification of every served Images Edit endpoint,
  the FLUX three-reference 1536x1024 route, the Qwen-Image 2048x2048/1536x1024
  attempt, the P2-A batch-window sizing, and the loopback cluster smoke) can
  run. Until then, `configs/dev.yaml` and `configs/linux-h200.yaml` bind
  their Images Edit routes to all-zero-digest placeholder evidence, so
  durable correction fails closed by design.
- **vLLM/SGLang external identity checks against a live server** (the
  pinned safetensors identity, FP8 mapping for `Qwen/Qwen3.5-2B`) are
  declared launch/identity expectations, checked against the server only
  where it reports them; no live vLLM or SGLang server has ever been run
  against this project (N038).
- **Ignored local evaluation profiles and the R1 example profiles** still
  order the managed `project_editor_v1` protocol and so cannot compose
  durable correction until migrated to `openai_images_edit` routes (PM
  decision pending user review, WP12-A2 handoff).

## 10. B3 loopback test credentials (CPU boundary only)

Each standalone service example declares `loopback_test_security: null` for normal
deployment. A B3 driver may create one unique owned directory first, then set this
block in each test profile (with its own run ID):

```yaml
loopback_test_security:
  mode: temporary_credentials_v1
  credential_project_root: .tmp/b3-example-run
```

The directory must already exist as a real direct child of the canonical project
`.tmp`. Logical `./.secrets/<filename>` listener and downstream service references
then resolve under `.tmp/b3-example-run/.secrets/`; model, cache, output and project
roots stay canonical. Put only generated dummy keys and certificate/private-key
material there. The B3 driver owns creation and removal of that exact run directory.
The mode refuses a full profile, aliases, links, missing roots, non-loopback binds
or destinations, proxy or plaintext listeners, downstream HTTP, missing service
keys/CA bundles, cloud providers and model acquisition. `model_setup.hf_token_file`
must be `null`; a token-requesting bootstrap fails before a read. Public CA bundles
remain on the normal `tls/` path and peer/hostname verification stays enabled.
The validator and outbound TLS resolver reject CA paths spelled under, or resolving
through a junction or symlink into, either the canonical or active run `.secrets/`.
The TLS/key-aware Images Edit qualifier uses the same CLI and existing route settings.
In an editor service profile, add the selected `openai_images_edit` service route and
its `editor.openai_images_routes.<route-id>` binding from the matching full profile.
Set the binding and managed listener `base_url` to the same literal-loopback HTTPS URL;
set `allow_remote_endpoint: false`, binding `service_api_key_file` to a logical
`.secrets/<dummy-key>` and binding `tls_ca_bundle_file` to the generated public CA bundle.
The listener must have `bind_host: 127.0.0.1` (or `::1`), `allow_remote_bind: false`,
`proxy_headers_enabled: false`, `tls.mode: service` and an explicit inbound dummy key.
The qualifier presents the key as a Bearer token for Images Edit and as the raw
Authorization value for the project-editor service-info endpoint,
verifies the CA and hostname, disables redirects/environment proxies, and owns teardown.
It uses only the selected run's credentials and never falls back to normal credentials.

Test mode emits `images_edit_served_qualification_v10_loopback_tls_v1` (micro-batch)
or `images_edit_capacity_one_qualification_v7_loopback_tls_v1` (capacity-one); R2 P4a,
R3-MULTIREF-SIZE and R3-Q2-EDITOR moved both one version up with the normal v9/v6 schemas,
which record the listener's editor package identity and the route's `reference_size_policy`
(v9 also requires the `reference_mixed_sizes` case of a `per_reference` route). Their
`loopback_test_security` object uses `images_edit_loopback_security_v1` and separate
`producer` and `consumer` records. Each records the mode, service ID, exact normalized
endpoint URL, sorted SHA-256 fingerprints of the complete trusted DER CA certificate
set, and SHA-256 of the loaded service token. The unique DER certificates the bundle spells
out must equal the unique trust anchors the verifying context loaded: a repeated valid CA is
the same trust set and is accepted, while an omitted anchor (a self-signed CA:FALSE entry), an
added certificate or a malformed or unbalanced PEM block is refused. Both role CA
fields come from the qualifier binding's configured outbound trust bundle, not from the
listener's certificate chain. The producer's configured chain/key is preflighted and the
live verified HTTPS handshake proves that the selected trust accepts the served chain.
No private TLS key or credential root is
an identity field. The producer's inbound key and qualifier's outbound key must match.
The correction consumer re-loads its own configured key/CA and compares every identity
field in both roles. In B3, `correction-serve` preflights every declared Images Edit route,
including external bindings and diagnostic capacity-one routes. It requires the evidence's
hash-bound sibling served report, strictly validates the recorded producer listener and
compares its service ID, URL, source/runtime, served configuration and budget. The service
ID is authorized by that hash-bound listener record; the consumer route/endpoint, trust
and key are independently configured. No producer credential/TLS private file is loaded
on the correction host. A missing report or normal-mode report is refused before route
execution. This does not make capacity-one routes eligible for ordered correction candidates.
Separate run IDs, CA paths, credential filenames and machine paths
do not prevent a match; other settings, runtime/source hashes and report bytes still must match.
Only security filenames are omitted from test-mode binding/listener settings comparisons.
SDK error codes are allowlisted; any other value becomes `unrecognized_error_code` before
exceptions or failure records retain it. B3 failure records carry the v9/v6 TLS schema.
The qualifier treats the listener's answer as untrusted text that may echo the key it
received, and it sanitises that answer at the data boundary instead of policing third-party
logging. Both of its HTTP clients (the SDK client and the service-info client) run over one
boundary transport that reduces the response head before any library or logger sees it: only
`content-type`, `content-length` and `content-encoding` are forwarded, each by a strict
grammar; `x-request-id` is kept only when it is a plain identifier (`[A-Za-z0-9._-]{1,128}`)
that carries the key in no known spelling, otherwise it becomes `unrecognized-request-id`;
the reason phrase is dropped; a redirect, a malformed response head and (for service-info)
any non-2xx status are fixed refusals raised without a credential-bearing cause or context;
and for the SDK an error status reaches the client as a fixed body whose only variable part
is an allowlisted error code (anything else is `unrecognized_error_code`). The boundary also
reads the whole response body itself (Attempt 5): an error body at most 64 KiB, a success
body at most the binding's `max_response_bytes` (the SDK, the same whole-response budget the
correction adapter applies) or the 4 MiB service-info protocol bound. Both clients ask for
`Accept-Encoding: identity`, and a success body is forwarded only when it is identity-encoded,
strict UTF-8 without NUL bytes and carries no spelling of the key. An illegal chunk, a
truncated, stalled or oversized body, an invalid encoding and a reflected key are fixed
refusals (`TransportError`/`ReadTimeout` with module text only), raised after the failing
handler has finished, so a parser error that quotes the endpoint's bytes is never a cause or
context. Keyed (B3) requests use an owned HTTP/1.1 transport (`socket`, `ssl` with the
binding's verifying CA context, and the pure `h11` parser, pinned in `requirements.txt`): one
verified connection per request, no proxy, no pool and no library logger below the boundary.
Four further rules apply. A keyed success body must be one JSON document, and every decoded
key and string value is scanned too, so a `\uXXXX` or `\/` escape of the key is refused
before any client parses it. A success `Content-Type` may name no charset or `utf-8` only.
One keyed exchange has one total deadline: the binding's `request_timeout_seconds` for an
edit and the read's own timeout (the runner's teardown budget) for service-info. It bounds
connect, the TLS handshake, every write, the head and every body read, so a listener that
drips bytes inside each phase timeout still fails at that deadline; at most 8 interim (1xx)
responses are accepted. The connection is closed on every exit, including cancellation.
The keyless normal-mode clients keep the pool libraries. The qualifier
persists no raw `service-info` document: `project_service_info` rebuilds it from exact key
sets and typed values (booleans, bounded numbers, fixed sets, identifiers of a fixed grammar
and validated project models), drops free-text fields, refuses unknown keys with a fixed
message that names only the field, and refuses a document that carries the key as a literal,
reversed, percent-encoded, hex or base64 copy. The report fields derived from service-info
(`served`, `scheduler_after`, `lifecycle_after`) are re-typed from those projections, and the
report and the failure record are scanned for every key spelling before they are written.
Service-info batch `outcome` values pass a fixed allowlist; anything else is recorded as
`unrecognized_batch_outcome`.
What is and is not enforced: the project no longer touches process-wide logging (no record
factory, no logger level, no hook), so it cannot change an operator's logging; the loggers
above the transport (`openai`, `httpx`, the qualifier's own) receive only the sanitised head
and exceptions. The pool libraries (`httpcore`/`httpcore2`) log a raw response head at DEBUG
below any wrapper, and their loggers are process-wide state another thread may enable at any
moment, so no check made before a request can protect it. Keyed requests therefore never pass
through them: the owned transport emits no log record at all, which holds for the whole keyed
operation whatever the logging configuration is or becomes (tested by enabling DEBUG between
the check and the request and for the entire run). As a conservative operator policy that
the PM kept pending user review, a keyed run still refuses to send a request, and the runner
refuses to start, while any such logger would emit DEBUG records (a read-only check; a root
logger at DEBUG also trips it, so an operator should leave those loggers above DEBUG during a
B3 run and may raise `openai` or `httpx` alone); confidentiality no longer depends on it.
Nothing here protects a record created by code outside the qualifier's own clients, and the
caller's own frames and request objects necessarily hold the key it sends.
The qualifier also writes `loopback_test_security_schema` into the capability evidence it
publishes in B3 mode (normal evidence omits the key, so its bytes are unchanged). Evidence
never crosses modes in either direction: a normal external runtime refuses marked evidence
and a B3 consumer refuses unmarked evidence, decided from the digest-bound evidence itself,
not from a sibling report a normal external profile may not have.
Port preflight and teardown probe the configured loopback bind address, including `::1`.
The unsalted service-token fingerprint is limited to high-entropy generated B3 dummy
keys; reuse outside B3 would require a separately reviewed, domain-labeled HMAC scheme.

Normal mode keeps its v6/v3 report schemas, anonymous transport and hash formulas. Modes
never accept each other's reports. Old report bytes/hashes must remain untouched; the
changed qualifier/validator source stales existing implementation-bound served evidence
and every dependent capability binding/authorization. Requalify after integration; do
not bypass source checks to retain an obsolete report. See [N049](note/N049-b3-loopback-qualifier-design-input.md).
This mode proves a local test boundary only; it does not qualify GPU models or
public authentication. The [B3 launcher](../scripts/README.md#b3-cluster-launcher)
now supplies a CPU dry-run and an explicitly confirmed six-service driver. Idle
checks require lease mode/empty holders. Active sampling refuses only IDs outside
the configured set; exact equality establishes observation once. Subsets/empty
samples preserve prior observation, or remain `not_observed` and incomplete.
Fresh service and keyed editor evidence are explicit; embedding endpoint evidence
is exercised before knowledge starts. Configured bounded SAM segmentation and
real editor probes run during sampling only after `--confirm-live`; correction
jobs still pause for plan review. Windows Jobs/Linux guardians and a graceful
mailbox bound owned teardown. CPU evidence uses labelled doubles, dummy TLS and
a tiny owned Windows child. GPU live, native Linux, image quality and independent
review remain separate gates.

B3 owned startup logs are retained at `runs/<run-id>/vlm.log`, `sam3.log`, `editor.log`, `embedding.log`, `knowledge.log` and `correction.log`. The keyed qualifier keeps `editor-serve.log` under its configured output directory (micro-batch and capacity-one modes). These event-only logs discard arbitrary stdout and stderr. Known failures emit `startup_phase_<phase>`, where phase is `configuration`, `identity`, `credentials`, `bind` or `model_load`; unclassified setup failures remain generic. VLM descendant refusal emits `descendant_startup_<phase>_refused` through the same process-local safe channel even when the gateway catches the error and returns 503. The descendant's raw streams stay discarded and its supervisor retains cleanup ownership.

Diagnostic records, all codes and numbers. The two log records are written only by processes under owned capture, into the same log (`runs/<run-id>/<service>.log`, or the `--log` file of `owned_service_diagnostics`):

- `concept_stage_warning at=<UTC> stage= failure= exception= code=` (knowledge): the cause behind `embedder_failed`. A class or code outside its closed set reads `unlisted`; at most 32 per process, then `limit_reached`. A warning glued to unterminated child output is discarded, and the HTTP status of an embedding transport failure is not recorded.
- `editor_timeline at=<UTC> event= monotonic_ms= slot= generation= cold= new_lease= exit_code=` (the editor's host): lease wait, acquired or failed, spawn, reuse, ready, timeouts and exit; a line holds only its event's fields and no job id. At most 256 per process, then `limit_reached`. Writes are synchronous under one process lock, so a stalled log disk still delays the writing thread (the ready signal is sent first).
- `GET /v1/correction/jobs/{id}/details?version=2&diagnostics=1` adds `planning.first_stop_reasons` for a job with a plan-less dispatch: `null` when its record does not re-verify, no key without such a dispatch. An older client that sends `diagnostics=1` rejects this part, so deploy both sides together. The in-process edit path (`edit_e2e_service`) projects no codes.

The launcher reports `owned_child_credentials_refused` only for credential/context/key/TLS/CA preflight failures, and `owned_child_setup_refused` for other owned startup failures. Report version `b3-cluster-smoke-v1` retains additive optional fields: `lease_budget_policy`, `lease_budget_evaluated`, `lease_budget`, `lease_budget_uncovered_pairs`, timeout service identities, before/after timeout counters and `cleanup_completed` (an explicit owner-handle/resource cleanup proof; absent in historical reports). A stored report without the budget fields reads as `not_recorded`, never as guaranteed; its immutable bytes stay unchanged. New reports use `guaranteed` only after successful pre-scratch evaluation of the guaranteed policy, `not_guaranteed` for evaluated best-effort runs (even with no gaps), and `not_evaluated` for unreached/refused evaluation. The ordered directed gap list contains only fixed waiter/holder identities, sorted common GPU IDs and allowlisted kinds (`hold_unbounded`, `queue_unbounded`, `non_finite`, `own_deadline`, `pair_hold`, `multi_hold`); finite own-deadline violations name the waiter in legacy `lease_budget_services`, while other coverage refusals keep the first pair. Budgets and overlays use one validated preflight profile snapshot, without re-reading source profiles after evaluation. No NaN/infinity, response text or causal holder attribution is retained. A `lease_wait_timed_out` reason requires an observed rise in the waiter's `service-info.gpu_lease.timeouts_total`; replicas of the VLM's shared manager are deduplicated. An ambiguous 429/503 stays failed. `jobs_refused`, invalid responses and boundary failures retain their original reasons even when counters rise. A plausible deadline or probe refusal is relabelled only with the same exception's own probe waiter-path counter rise; an unrelated aggregate rise cannot override it. Refused live runs keep the declared runtime evidence category; unreached real runtime factories use `gpu_live`, never `cpu_dry_run`. A best-effort `boundary_observed` additionally requires every final counter observed and zero; timeout `incomplete` additionally requires all ownership, authentication, port-release, GPU-return and scratch-removal proofs, otherwise it is failed. Probe timeout observations are local evidence, not a cluster cleanup verdict. Strict downstream consumers must accept the additive fields and reason values. The Windows credential ACL is read in-process through stdlib `ctypes` Win32 calls (no child process, environment, PATH or timeout; [note](note/R3-secrets-dacl.md)), and `SecretLoader.load` checks the file it holds open and reads from that same handle. The Windows ACL provision (write) steps, the B3 credential files and the curator PIN file, replace the DACL in-process through the same `ctypes` layer: a protected DACL with one full-control entry for the process user, written to an opened regular file (a directory, reparse point or multi-linked file is refused), read back and refused on any other result, with no child process, environment, PATH or timeout ([note](note/R3-secrets-dacl.md)). These CPU controls do not qualify a live endpoint or model.

## 11. Troubleshooting

| Symptom | Real cause | Status / error code | Where to look |
|---|---|---|---|
| `401 {"error":{"code":"unauthorized"}}` | Missing, wrong or malformed `Authorization` header, or more than one such header | 401, `WWW-Authenticate: Bearer` | Check the key file named by `inbound_api_key_file` on the listener you called; the key is never printed in any error or log. |
| Listener refuses to start: "inbound API key does not meet the length policy and token grammar" | Key file content is shorter than 32 characters or outside the RFC 6750 `b64token` alphabet | load-time `ServiceBoundaryError` | Regenerate the key file; do not pad with disallowed characters. |
| Listener refuses to start: "service TLS certificate or key is invalid" | Certificate/key pair mismatch, corrupt PEM, or an **encrypted** private key (passphrase-protected keys are refused, never prompted for) | load-time `ServiceBoundaryError` | Re-issue an unencrypted key pair under `.secrets/`; re-run the `load_cert_chain` preflight (any serve command) to confirm. |
| Listener refuses to start: "trusted proxies are configured only in proxy TLS mode" | `tls.trusted_proxy_addresses` set while `tls.mode` is not `proxy`, or `proxy` mode with an empty list | load-time `ServiceBoundaryError` | Set `tls.mode: proxy` and a non-empty loopback proxy list, or clear the list under `service`/`none`. |
| `429 {"error":{"code":"overloaded"}}` (SAM 3, editor, VLM gateway) | Admitted concurrent requests reached `max_concurrent_requests` | 429 | Raise the configured limit (and re-qualify concurrency), add another worker/replica, or apply client-side backpressure. |
| 429 `queue_storage_budget`, 413 `queue_request_exceeds_budget`, 507 `queue_disk_reserve` or 503 `queue_store_busy` (generation, correction) | Waiting inputs fill the queue's bytes, one request is larger than all of them, the disk reserve is reached, or the job store stayed locked | The body names `setting`, `limit` and `usage` ([contract](../contracts/README.md#waiting-queue-job-queue1)) | Change the named setting, free disk space, or retry. No job was accepted. |
| `503 {"error":"correction_service_closing"}` | The correction service is shutting down | 503 | Retry after the restart. Accepted jobs stay in line. |
| `422 {"error":"correction_prompt_budget_exceeded"}` | `original_prompt` or `enhanced_prompt` is longer than the profile's `correction.service.max_prompt_characters` (decision 731) | 422 on `/v1/correction/jobs` and `/v1/correction/edit-jobs`, refused before any durable write | Shorten the prompt, or raise `max_prompt_characters` in the profile (it must keep `8 * limit <= max_metadata_bytes` and stay at or above the generation admission limit). |
| `503 {"error":{"code":"service_busy"}}` (knowledge, embedding) | `max_concurrent_requests` exhausted | 503 | Raise the limit, or reduce submission rate. |
| `503 text/plain "Service Unavailable"` from the VLM gateway (no JSON body) | uvicorn's own `limit_concurrency` (`max_open_connections`) guard tripped **before** authentication — it counts every open connection, including unauthenticated and idle keep-alive ones | 503, `Connection: close` | Put a remote gateway bind behind a reverse proxy or network ACL that limits who can open a connection; raising `max_open_connections` only delays this, it does not authenticate the caller. |
| `503 {"error":{"code":"gpu_lease_conflict"}}` | `dedicated` GPU sharing: another host-set member already holds that GPU | 503 | Confirm the host set (`configs/hosts/*.yaml`) actually reflects one process per GPU; switch to `host_lease` if serialized sharing is acceptable. |
| Editor/SAM/VLM request eventually returns 429 `overloaded` after a long wait, or 503 `managed_embedding_backend_unavailable` (embedding; the body may add `error.cause`, e.g. `gpu_lease_timeout`) | `host_lease` GPU-sharing wait exceeded `lease_timeout_seconds` | 429 (SAM/editor/VLM) or 503 (embedding); the knowledge API answers 503 with the specific code (504 for a timeout) instead of 500 `internal_error` | Another service on the same host is holding the GPU past this service's lease timeout; check for a long-running job elsewhere, or raise the timeout (staying below the service's own deadline). |
| `504 {"error":{"code":"deadline_exceeded"}}` / `startup_timed_out` | Request or worker-startup deadline exceeded (SAM 3, editor) | 504 | Check `request_deadline_seconds` / `worker_startup_timeout_seconds`; a cold-start VLM/editor worker can legitimately need more time on first use (N028). |
| `507 {"error":{"code":"out_of_memory"}}` | The backend ran out of device/host memory for the requested geometry or batch | 507 | Reduce geometry/batch size, or (WeeLLM-backed FLUX/Qwen-Image routes) lower `resources.gpu_vram_budget_bytes`/`resources.ram_budget_bytes` (B3; WeeLLM receives them in GiB); Diffusers CPU offload cannot be combined with WeeLLM streaming and is refused at load on those routes. |
| `400` from `/v1/images/edits` with a code like `mask_invalid`, `mask_required`, `image_not_single_frame`, `invalid_multipart`; or `422` with `prompt_too_long` / `prompt_reserved_token` | A deterministic refusal: the endpoint rejects bad input (bad mask encoding, missing mask on a masked route, animated PNG/WebP source or reference, malformed multipart) with 400 (413 for oversized parts), and the editor backend rejects an over-length or template-control-token prompt with 422 | 400 / 413 (endpoint input checks), 422 (backend prompt checks) | These are advanceable, precise refusals, not backend failures; see [`docs/editors.md`, "Served Images Edit"](editors.md#served-images-edit) for the exact rule each code checks. |
| Correction composition fails to load / refuses every ordered route | An ordered route uses the managed `project_editor_v1` protocol, which correction refuses before any store opens (user decision 9) | load-time / composition-time refusal | Point `correction.candidate_policy.ordered_service_ids` at an `openai_images_edit` route (`editor.openai_images_routes.<route>`), not a `services.<id>` project route. |
| Correction composition fails to load with an all-zero evidence digest mismatch | The bound Images Edit route's `capability_evidence_sha256` is the WP12-B placeholder (all zeros), because no live qualification has run yet | fail-closed by design | This is expected until WP12-B (currently `BLOCKED`) binds real evidence; do not silently substitute a different digest or route. |
| VLM gateway rejects a request with `image_type_mismatch` / `invalid_image` / `image_count_exceeded` | The declared image MIME type does not match the decoded bytes, the image is undecodable/oversized, or too many images were sent | 400 | Check `max_images_per_request`, `max_image_pixels` on `vision.service`, and that each `image_url` is a `data:image/{png,jpeg,webp};base64,` inline image. |
| `docker build`/`docker compose up` behavior is unknown | The image build and container start are `not_run` in this project as of this writing (user decision 23) | not applicable | Treat every Dockerfile/compose claim as statically validated only (`tests/unit/test_wp12c_docker_compose.py`), never as a proven runtime result. |

## Related documents

- [architecture.md](architecture.md) — module boundaries and invariants.
- [gpu-execution.md](gpu-execution.md) — GPU sharing modes in full, including
  `dedicated`/`host_lease` validation rules.
- [deployment-containers.md](deployment-containers.md) — Dockerfile/compose
  build and run facts.
- [configs/README.md](../configs/README.md) — the full standalone-profile,
  key, TLS and GPU-sharing field reference, and the served Images Edit /
  correction-switch reference.
- [editors.md](editors.md) — the served Images Edit wire contract, capability
  table and switching recipe.
- [note/N036-wp12-service-independence-audit.md](note/N036-wp12-service-independence-audit.md),
  [note/N037-wp12-service-boundary-libraries.md](note/N037-wp12-service-boundary-libraries.md),
  [note/N039-wp12-a2-served-images-edit-and-composite-transforms.md](note/N039-wp12-a2-served-images-edit-and-composite-transforms.md),
  [note/N040-wp12c-docker-base-image-digests.md](note/N040-wp12c-docker-base-image-digests.md)
  — the research this guide is built from.
- [tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md](../tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md)
  — the full WP12 phase reports, configuration audits and PM decisions
  pending user review.
