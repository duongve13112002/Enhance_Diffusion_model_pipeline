# R3 S5: vLLM and SGLang attach-mode protocols (decisions 315, 371, 373, 408; R-254, R-255, R-261)

Source for `vlm_backend.py`. Evidence class: **code inspection** of the project's pinned research clones (vLLM `ced6857afa0ea7b2e3f0846a62e1394e90f15607` = v0.30.0, SGLang `94602c9c2b7cbdb8efd5c52802dac6a1c180089e` = v0.5.20), read with `git show` and `git grep` during S5 (2026-10-17). **Nothing was run against a live vLLM or SGLang server**: this machine has no Linux GPU host, so live qualification is `not_run`. The test bodies in `tests/support/vlm_backend_doubles.py` are shapes reconstructed from these sources, labelled doubles, never recorded traffic. The latest upstream releases at reading time were vLLM `v0.31.0` and SGLang `v0.5.21`; the project pins stay one release behind (PM answer 4) and any other reported version is refused.

## 1. Facts the adapter relies on

| # | Fact | vLLM v0.30.0 | SGLang v0.5.20 |
|---|---|---|---|
| 1 | Liveness route | `GET /health`: 200, or 503 only on `EngineDeadError` | `GET /health`: 503 while starting or exiting; may run one generation (default 20 s) |
| 2 | Version route | `GET /version` -> `{"version": VLLM_VERSION}` | `GET /server_info` -> JSON with a `"version"` key (no `/version` route is used) |
| 3 | Model list | `GET /v1/models` -> `ModelList` of `ModelCard{id, root, max_model_len, ...}` | `GET /v1/models` -> `id`, `root`, `max_model_len` |
| 4 | Load gauges | `vllm:num_requests_running`, `vllm:num_requests_waiting`, one series per engine (summed) | `sglang:num_running_reqs`, `sglang:num_queue_reqs`; `/metrics` only with `--enable-metrics` (default off) |
| 5 | `response_format` `json_schema` | supported | supported |
| 6 | Media fetch | `MediaConnector`: `data:` (base64 only), http(s), and `file` with `--allowed-local-media-path` | `load_image`: http(s), `file://`, local paths, `data:` and bare base64 |
| 7 | `--api-key` | n/a to the adapter | leaves only `/health`, `/ready`, `/metrics` open |
| 8 | Chat answer `model` | echoes the request's model name | echoes the request's model name |

Consequences:

- **Identity is declared, not proven.** `/v1/models` must list exactly `[model_alias]` (exact string equality) and the version route must report the declared release; the chat answer's `model` echo (fact 8) is only a consistency check. The weights and quantization behind the alias stay a declared expectation (`identity: declared` in service-info); checking them is the live qualification item still `not_run`.
- **Version match.** A declared `v0.30.0` accepts a reported `0.30.0` or `0.30.0+<PEP 440 local label>` (a CUDA wheel's build tag); any other string, prefix or case is another version and is refused.
- **SGLang must run without `--api-key`** (fact 7): the gateway sends no backend credential and the probe routes it needs (`/v1/models`, `/server_info`) would answer 401. The example profile says so.
- **Inline-only images** (fact 6): both servers would fetch remote or local media on a request's behalf (SSRF). The gateway's existing `data:image/(png|jpeg|webp);base64` rule (`vlm_gateway._DATA_IMAGE_URL`) already refuses every other form for every kind; S5 classifies it `safety-bound` and adds no profile key.
- **Metrics are optional.** A failed, missing or malformed scrape never changes readiness; capacity then reads from the gateway's own leases (`capacity_source: local`).
- **Error bodies** of a backend can quote the prompt or its arguments (vLLM and SGLang return validation text), so the adapter replaces every non-200 body with a fixed code and never forwards it.

## 2. Mapping into `service-signals/1`

| Reading | State | `/ready` | Chat |
|---|---|---|---|
| no poll yet | `starting` | 503 `service_starting` | 503 `service_starting` |
| fresh, all checks pass | `serving` | 200, `loaded: true` (the operator's model is resident), `slots_busy = max(local, running)` capped at capacity | forwarded |
| health, models or version route not 200 (a single version-route 404 included), unreachable, stale | `starting` | 503 `service_starting` | 503 `upstream_unavailable` |
| alias or version mismatch, or a 200 body the protocol refuses (unreadable model list or version, oversize) | `starting` with fault code `backend_identity_mismatch` (`backend.reason` names `backend_identity_mismatch`, `backend_version_mismatch` or `backend_protocol_error`) | keyed 503 `backend_identity_mismatch`, no `Retry-After`; `/metrics` `service_ready_fault`; one log line per episode (S5 fix round 1; classification rule from the S5 integration, review P3-2) | 503 `backend_identity_mismatch` |
| pool closed (drain) | `closed`, `loaded: true`; the clean drain ends `stopped_resident`, exit status 5 (no release proof) | 503 `service_closed` | refused by the drain |

An unready backend maps to `starting`, never `failed`: `failed` fails `/health`, so an orchestrator would restart a gateway whose backend, not the gateway, is wrong. A reading is trusted for `readiness_poll_interval_seconds + 2 x 4 x readiness_probe_timeout_seconds`, counted from the start of its cycle (one poll gap plus two cycles of four probes: the next reading is stamped one cycle and one gap later and stored when its own cycle ends); each probe is bounded by the probe timeout in total. The `backend` block (`kind`, `identity`, `version_declared`, `version_reported`, `ready`, `reason`, `capacity_source`, `gpu`) is merged into the keyed `/ready` and the service-info; the public `ready_public` body stays `{"ready": bool}`.

## 3. Configuration keys (names the S5 brief used -> keys that exist)

| Brief | Profile key | Note |
|---|---|---|
| kind | `vision.runtime` | `vllm` or `sglang` for `deployment_mode: attached` |
| version pin | `vision.runtime_release` + `runtime_revision` | only the researched pins; the server must report the release |
| max sequences | `vision.server_parallel_slots` | per data-parallel engine |
| context | `vision.context_size` | the server's `--max-model-len` / `--context-length` |
| quantization | `vision.weight_quantization` | declared (`none` or `fp8`) |
| parallelism | `vision.backend.parallelism.{tensor,pipeline,data}` | product must equal `len(resources.gpu_ids)`; `data` multiplies the admitted sequences |
| queue limit | `vision.backend.max_queue_requests` | `null` when the server queues without limit |
| images per prompt | `vision.backend.image_limit_per_prompt` | must be >= `service.max_images_per_request` |
| media fetch | none | `safety-bound` source rule, see section 1 |

## 4. Open items

- Live qualification of both servers on the Linux GPU host (`not_run`): the doubles prove the adapter, not the servers.
- Non-loopback attached backends (HTTPS plus a backend key) are a later task; a non-loopback `base_url` is refused.
- The FP8 27B identity is added by the Vast brief, not here.
