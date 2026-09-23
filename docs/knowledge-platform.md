# Sprint 6 Knowledge and Retrieval Platform

## Current capability boundary

Sprint 6 implements the production-oriented contracts and component boundaries for immutable reference knowledge, review, hybrid retrieval and frozen reference bundles. The current R1 development profile enables index, retrieval and bundle routes through a concrete knowledge service in addition to the curator/store/audit surface. Route availability is not data or model quality certification: without curator-approved active records and an activated qualified index, the operations fail closed. Asset-region mutation and conflict-registry mutation remain disabled because `knowledge-v1` does not yet define durable records for those operations.

This is a truthful staged deployment, not a mock production service. The React curator follows the same-origin runtime feature document: the R1 development profile exposes the wired index/retrieval/bundle workflows, while disabled asset-region/conflict workflows stay hidden. Test fixtures may exercise every screen; they never supply production knowledge or capability evidence.

The user superseded the earlier two-domain pilot with exactly 400 non-dummy, source-bound records spanning Vietnamese police/army/navy uniform variants, landmarks in Hanoi and other places, and diverse food types. Record counts must be reported by category and lifecycle state; no per-category quota has been approved. No source record becomes `active` without curator approval. The repository does not fabricate records or rights decisions to satisfy the count target, so corpus production and the bilingual, multi-format retrieval benchmark remain release gates.

## Implemented components

| Component | Module | Implemented boundary |
|---|---|---|
| Typed knowledge graph | `knowledge_contracts.py` | Ten record kinds, typed relations, provenance, applicability, rights/transfer policy, immutable revisions and lifecycle/review states. |
| Secure import | `knowledge_import.py` | Versioned JSONL/ZIP validation, project containment, traversal/link/archive/hash limits, bounded full image decode, strict JSON/plain-text classification and no arbitrary URL fetch. PDF is rejected because the foundation dependencies do not include a qualified PDF parser. |
| Immutable store | `knowledge_store.py` | Project-local SQLite WAL, optimistic heads, idempotent mutation, immutable audit events and bounded concurrent read/write admission. |
| Managed embedding service | `managed_embeddings.py`, `qwen_embedding_backend.py`, `embedding_server.py` | Pinned Qwen3-Embedding-0.6B artifact, lazy per-device workers, compatible micro-batching, bounded concurrency, unload on queue drain and a strict OpenAI-compatible `POST /v1/embeddings` boundary. |
| External embeddings | `openai_embeddings.py` | Bounded OpenAI-compatible external client with HTTPS/opaque credential/capability evidence and no managed-resource claim or silent fallback. |
| Hybrid retrieval | `reference_retrieval.py`, `knowledge_index.py` | SQLite FTS5 plus exact cosine, atomic snapshot activation, per-requirement retrieval and deterministic applicability/provenance/version/rights gates. |
| Frozen bundle | `reference_bundles.py`, `reference_pipeline.py` | Hash-bound accepted/rejected/review evidence and distinct editor, cloud-editor and verifier projections; cloud transfer remains default-deny. |
| Curator API | `knowledge_api.py`, `knowledge_server.py` | `knowledge-v1`, ETag/idempotency, bounded middleware, public feature contract, loopback development identity and injected trusted-gateway/production-service seams. |
| Curator SPA | `frontend/` | React/TypeScript/Vite screens, strict same-origin public config, typed mapping, keyboard navigation, unit tests and Playwright flows. |
| Application schema | `contracts.py`, `reference_pipeline.py` | Schema 0.5 semantics remain unchanged; additive schema 0.6 binds prompt evidence and an optional exact frozen-bundle identity. A 0.5 request never enables retrieval implicitly. |

## Running the development knowledge service

Use the project Python 3.12 virtual environment. Configuration loading validates paths but never reads credential contents. Service startup does not load embedding/editor models; an admitted index or retrieval operation may lazily load the configured embedding provider and must release owned resources when its queue drains.

```powershell
.venv\Scripts\python.exe -m image_correction knowledge-serve --project-root . --config configs/dev.yaml
```

```bash
.venv/bin/python -m image_correction knowledge-serve --project-root . --config configs/dev.yaml
```

The development profile binds only to `127.0.0.1` and mints the explicitly configured `local-curator` identity only for numeric loopback clients. A trusted-gateway profile requires a deployment-owned `TrustedGatewayAuthorizer`; the standalone command fails startup rather than trusting identity headers. Public authentication and gateway deployment certification remain Sprint 7.

The service exposes `/runtime-config.json` from validated `knowledge.api.public_*` and capability settings. It never serves a secret or accepts a browser-built API endpoint. Uvicorn uses one asynchronous process because future in-memory snapshot activation must be coherent; request concurrency is still bounded and non-sequential through the ASGI layer and configured store admission. Multi-process or distributed snapshot coordination requires a later durable adapter rather than enabling divergent workers.

## Running managed embeddings

The managed profile exposes the same configured scheduler used by local retrieval. Startup composes the service without loading the checkpoint; the first admitted request performs the exact offline artifact and resource checks. Queue drain unloads workers immediately after every physical inference operation has exited.

```powershell
.venv\Scripts\python.exe -m image_correction embedding-serve --project-root . --config configs/dev.yaml
```

```bash
.venv/bin/python -m image_correction embedding-serve --project-root . --config configs/linux-h200.yaml
```

Only `float` encoding and the configured model/dimension are accepted. A standard request uses the configured `knowledge.embedding_service.default_input_kind`. Clients that need an explicit role send `X-Image-Correction-Input-Kind: query-v1` or `document-v1`; any other version or value fails closed. This versioned header leaves the OpenAI JSON body unchanged while preserving Qwen's required query-instruction versus raw-document behavior. The response echoes the effective header and includes exact tokenizer-derived `usage.prompt_tokens` and `usage.total_tokens`; missing backend usage is an error rather than a fabricated counter. Index construction may call the same scheduler internally with the document role or use `document-v1` across HTTP. The standalone managed service has no secret and defaults to loopback. Remote deployment requires the explicit remote-bind approval and deployment-owned network authentication in front of the service. No managed-to-external provider fallback exists.

`knowledge.embedding.request_timeout_seconds` is an absolute caller deadline from admission through queue wait, batch window, lazy backend startup and inference. It does not terminate physical Transformers work already running in a Python worker thread because Python cannot do that safely. After a timeout or close deadline, the request future fails promptly, expired work never starts inference, and the owning device worker retains the backend through any already-started load, inference and release thread; only then may the device slot be reused. `close_timeout_seconds` and `backend_close_timeout_seconds` bound their callers, while physical resource reclamation still depends on the in-flight operation returning. A deployment requiring a hard physical inference kill deadline must use a later process-isolated worker boundary.

For the curator API, `knowledge.api.cleanup_timeout_seconds` is a cleanup grace period. When a synchronous store operation outlives it, the response remains discarded and admission capacity stays occupied until the thread actually exits; the middleware does not claim to cancel Python thread work. This prevents overlapping mutation ownership at the cost of capacity remaining unavailable if a dependency never returns.

## Configuration

`knowledge.store` owns database/blob paths, WAL timeout, transaction size and read/write connection bounds. `knowledge.import_limits` owns JSONL, archive, member, asset, compression, image-pixel and media limits. Its allowed types are limited to UTF-8 plain text, strict JSON and fully verified single-frame PNG/JPEG/WebP images; a type without an implemented structural validator is rejected at configuration load. `knowledge.embedding` owns provider identity, exact model/revision, devices, dtype, token/memory/batch/concurrency/deadline/lifecycle values and local paths or external endpoint evidence. `knowledge.embedding_service` owns the managed HTTP bind, admission, byte/deadline and server lifecycle bounds. `knowledge.index` owns snapshot, candidate/fusion/query/SQLite values. `knowledge.bundle` owns projection and size policy. `knowledge.api` owns curator transport, concurrent admission, scan/public bounds, gateway/dev identity and advertised capabilities.

Every checked-in profile declares these values explicitly. Managed artifacts, caches, temporary files, SQLite files, index snapshots and frontend package/browser/build files remain under the repository root and are ignored where appropriate.

## Safety and acceptance rules

- Imports fail closed on duplicate identities, stale revisions, graph cycles, incompatible links, traversal/link escape, archive expansion, hash mismatch, media/type mismatch, truncated or trailing image content, excessive decoded pixels and invalid JSON.
- Only `active` plus curator-approved records with sufficient indexing rights can enter the knowledge index. Draft/rejected/superseded/withdrawn records do not improve metrics.
- Similarity creates candidates only. A conflicting version, identity, jurisdiction, season/rank/context, negation, provenance or rights decision cannot be overridden by a high score.
- Mandatory unknown applicability yields review. Verification-only/context/negative references cannot enter editor projections. Missing `send_to_cloud` permission excludes a reference from the Gemini projection.
- Snapshot activation is atomic and existing requests keep their old immutable snapshot.
- Submitted `pending_review` records, including rights policies, cannot be revised implicitly. A later withdraw-and-revise operation would require its own explicit auditable contract.
- CPU tests prove contracts, scheduling and simulated topology only. They do not prove Vietnamese semantic quality, real model/GPU memory, Linux/H200 or physical multi-GPU behavior.

Sprint 6 may move to `DONE` only after the reviewed active corpus count, retrieval metric thresholds, live embedding lifecycle/concurrency and remaining API/SPA capabilities meet the recorded plan. Until then its correct state is `TESTING`, with completed components and open certification gates reported separately.
