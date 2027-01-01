> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# S6-02c Managed Embedding HTTP Service

## Task brief

- **Task name:** S6-02c managed Qwen embedding HTTP service.
- **Responsible role:** AI Engineer/Developer.
- **Objective:** Expose the existing managed embedding scheduler through the versioned OpenAI-compatible `POST /v1/embeddings` contract without duplicating inference logic or weakening offline lifecycle guarantees.
- **Assignment-time status:** Sprint 6 was `IMPLEMENTING`; the concrete managed backend and scheduler existed, but no deployable HTTP boundary existed.
- **What was already done:** Exact Qwen artifact verification, lazy backend loading, bounded micro-batching, multi-device workers and unload-on-idle are implemented and CPU-tested.
- **Scope and affected files:** Add the managed service API settings, managed profiles, ASGI composition/server, CLI entry point, focused tests and documentation. Do not change the knowledge curator API contract or access model artifacts/secrets.
- **Expected output:** A bounded FastAPI service that validates OpenAI embedding requests, returns ordered float embeddings and OpenAI-shaped redacted errors, delegates only to `ManagedEmbeddingService`, and closes it on shutdown.
- **Acceptance criteria:** Strict model/dimension/encoding/input validation; request/response/deadline/admission bounds; concurrent requests reach the scheduler without forced serialization; no external fallback; backend remains lazy and unloads on idle; CLI runner consumes every server value; focused Pytest, Ruff, Flake8, mypy and compile checks pass without hardware/network/secrets.
- **Constraints and security cautions:** Keep all runtime paths project-local. Do not log or echo input text. Do not download/load the real checkpoint. Keep one ASGI process because the in-process scheduler owns device workers.
- **What must not be repeated:** Do not duplicate scheduler/backend inference, add credentials to the managed loopback API, silently switch providers or claim live GPU evidence.

### Configuration impact

Add required `knowledge.embedding_service` configuration with `enabled`, loopback bind/remote-bind approval, port, default query/document role, request/response byte bounds, HTTP concurrent admission, HTTP deadline/cleanup deadline, and Uvicorn backlog/keep-alive/graceful-shutdown/access-log/proxy-header/server-header controls. `KnowledgeEmbeddingSettings` remains the source of truth for model, dimensions, batch/input/concurrency/queue/inference deadlines and lifecycle. Managed profiles enable the service; the external-knowledge profile declares it disabled with explicit null operational fields. `/v1/embeddings`, object names, usage shape, error envelope and versioned `X-Image-Correction-Input-Kind` values are protocol-bound constants. One process, disabled proxy headers, float encoding, no bearer credential and no provider fallback are safety/protocol invariants.

## Completion report

- **Work completed:** Added the strict `embedding_service` schema/profile contract, OpenAI-compatible ASGI adapter, lazy managed composition, Uvicorn runner, `embedding-serve` CLI, focused contract/concurrency/lifecycle/config tests and operator documentation.
- **Result and evidence:** `135` focused managed/external embedding, runtime/API/CLI tests pass after the contract correction; a subsequent `71`-test knowledge runtime/API subset also passes. Focused Ruff, Flake8, strict mypy, compileall, `pip check` and `git diff --check` pass. The pinned `openai==3.13.0` response model parses the emitted payload including usage. Tests use injected CPU backends only and do not read secrets, use network/GPU/model artifacts or open a real port.
- **Important changes and reasons:** HTTP work delegates only to `ManagedEmbeddingService`; therefore existing lazy artifact verification, compatible role-aware micro-batching, selected-device workers and queue-drain unload remain authoritative. A versioned header selects query versus document semantics without changing the OpenAI body. Exact per-input tokenizer counts flow through the scheduler into the required OpenAI usage object; absent or invalid counts fail closed. The ASGI boundary buffers within configured byte limits, applies independent admission/deadlines, returns redacted OpenAI-shaped errors and keeps one process so device ownership is not duplicated.
- **Problems, risks and remaining work:** No real Qwen checkpoint/GPU/Windows-Linux socket/load benchmark was run. Query/document HTTP semantics are contract-tested through a versioned header, while actual index-service network composition remains a later deployment concern. Remote bind has no application credential and must be protected by the deployment-owned gateway. Semantic quality and live resource release remain Sprint 6/7 certification gates.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Managed service enabled/provider selection | `knowledge.embedding_service.enabled`, `knowledge.embedding.provider` | Managed provider requires enabled service; external provider requires disabled service with null resources | `dev.yaml`, `linux-h200.yaml`, `external-knowledge.example.yaml` | External composition and disabled-resource failure tests | Configurable |
| Bind host and remote approval | `knowledge.embedding_service.bind_host`, `.allow_remote_bind` | Bounded host; non-loopback requires explicit approval | Managed profiles use loopback | Non-loopback without approval fails | Configurable |
| Default query/document role | `knowledge.embedding_service.default_input_kind` | Required exact `query` or `document` when enabled; null when disabled | Managed profiles use `query`; external profile null | Non-default document profile reaches backend without instruction | Configurable |
| Port | `knowledge.embedding_service.port` | Integer 1-65535; required only when enabled and cannot collide with the curator bind | Managed profiles use 8093 | Non-default runner propagation and collision failure tests | Configurable |
| Request/response byte limits | `.max_request_bytes`, `.max_response_bytes` | Finite schema bounds plus actual streamed request and serialized response enforcement | Managed profiles use 2 MiB/4 MiB | Oversized request and 1 KiB response override tests | Configurable |
| HTTP admission | `.max_concurrent_requests` | 2-1024, cannot exceed scheduler concurrency; fail-fast boundary | Managed profiles use 4 | Scheduler-underflow failure and concurrent microbatch test | Configurable |
| Request and cleanup deadlines | `.request_timeout_seconds`, `.cleanup_timeout_seconds` | Finite positive bounds; HTTP deadline covers inference; cleanup is smaller | Managed profiles use 65s/5s | Undercut and inverted-deadline failures | Configurable |
| Server process count | `.server_workers` | Exactly one process to preserve in-process scheduler/device ownership | All profiles explicit; external null | Runner propagation and disabled-resource test | Safety-bound |
| Backlog and keep-alive | `.server_backlog`, `.keep_alive_timeout_seconds` | Finite bounded integers | Managed profiles use 128/5s | Runner propagation test | Configurable |
| Graceful shutdown | `.server_graceful_shutdown_seconds` | Must cover cleanup deadline | Managed profiles use 10s | Runner propagation plus cross-field validation | Configurable |
| Access log and server header | `.access_log_enabled`, `.server_header_enabled` | Strict booleans, required when enabled | Managed profiles true/false | Runner propagation test | Configurable |
| Proxy headers | `.proxy_headers_enabled` | Exact false; deployment gateway must not rewrite client identity implicitly | All profiles explicit | Runner propagation test | Safety-bound |
| Model, dimensions, encoding and input bounds | `knowledge.embedding.model`, `.dimensions`, `.max_batch_inputs`, `.max_input_characters`, `.max_total_characters` | Exact configured model/dimension; float only; scheduler performs bounded nonblank input validation | Managed profiles | Wrong model/dimension, unknown field, ordered batch and existing scheduler bound tests | Configurable; `float` protocol-bound |
| Per-request query/document role | `X-Image-Correction-Input-Kind` extension or configured default | Only `query-v1` and `document-v1`; response echoes effective value; incompatible roles never microbatch | Knowledge/retrieval guides | Query includes instruction, document omits it, unknown `document-v2` fails | Protocol-bound |
| OpenAI usage | Backend `ManagedEmbeddingBackendResult.token_counts` to HTTP `usage` | Exact positive per-input tokenizer counts bounded by configured max tokens; missing/invalid usage fails | Managed backend contract | Pinned OpenAI 3.13.0 `CreateEmbeddingResponse` parse, microbatch slicing and missing-usage failure tests | Protocol-bound / safety-bound |
| Queue, worker/device and idle lifecycle | Existing `knowledge.embedding` scheduler settings | Existing validated scheduler remains the only inference owner; app lifespan closes it | Managed profiles | Concurrent two-request microbatch and close/unload evidence with injected backend | Configurable / safety-bound unload |
| Endpoint and response/error object names | `POST /v1/embeddings`, OpenAI list/embedding/usage/error envelope | Named route and schema constants; no alternate route/fallback | Operator guide | Pinned SDK parse plus 404/validation behavior tests | Protocol-bound |
| Provider fallback and credentials | No managed fallback or credential field | Composition rejects external provider; no secret loader imported | External profile service disabled | External composition failure | Safety-bound |

## Handoff

- **Current status:** HTTP service implementation and scoped CPU/static verification are complete; live qualification remains open.
- **What was already done:** Managed profiles expose a versioned OpenAI-compatible route through the existing scheduler, with validated server controls, redacted errors, CLI composition and lifecycle/concurrency tests.
- **What the next agent must do:** PM should include these tests in the full suite/configuration audit and preserve the open real-checkpoint/GPU/Vietnamese-quality/Linux-H200 gates. Deployment must add gateway authentication before approving remote bind.
- **What must not be repeated:** Do not add a second inference path, implicit external fallback, multi-process device duplication, ambient cache/secret access or claim live hardware evidence from these doubles.
