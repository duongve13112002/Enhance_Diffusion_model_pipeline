# Sprint 6 Knowledge and Retrieval Platform

## Current capability boundary

Sprint 6 implements the production-oriented contracts and component boundaries for immutable reference knowledge, review, hybrid retrieval and frozen reference bundles. The current R1 development profile enables index, retrieval and bundle routes through a concrete knowledge service in addition to the curator/store/audit surface. Route availability is not data or model quality certification: without curator-approved active records and an activated qualified index, the operations fail closed. D7a adds durable asset-region and conflict records to `knowledge-v1`, with bounded curator mutations enabled in the development, standalone knowledge, external knowledge and Linux H200 profiles. Independent review and the D7b SPA integration remain release gates.

This is a truthful staged deployment, not a mock production service. The React curator follows the same-origin runtime feature document: the R1 development profile exposes the wired index/retrieval/bundle workflows, while the D7b SPA must adopt the new region/conflict wire shapes before those screens are accepted. Test fixtures may exercise every screen; they never supply production knowledge or capability evidence.

The user superseded the earlier two-domain pilot with exactly 400 non-dummy, source-bound records spanning Vietnamese police/army/navy uniform variants, landmarks in Hanoi and other places, and diverse food types. Record counts must be reported by category and lifecycle state; no per-category quota has been approved. No source record becomes `active` without curator approval. The repository does not fabricate records or rights decisions to satisfy the count target, so corpus production and the bilingual, multi-format retrieval benchmark remain release gates.

## Implemented components

| Component | Module | Implemented boundary |
|---|---|---|
| Typed knowledge graph | `knowledge_contracts.py` | Twelve record kinds, typed relations, provenance, applicability, rights/transfer policy, immutable revisions and lifecycle/review states. |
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

`knowledge.store` owns database/blob paths, WAL timeout, transaction size and read/write connection bounds. `knowledge.import_limits` owns JSONL, archive, member, asset, compression, image-pixel and media limits. Its allowed types are limited to UTF-8 plain text, strict JSON and fully verified single-frame PNG/JPEG/WebP images; a type without an implemented structural validator is rejected at configuration load. `knowledge.embedding` owns provider identity, exact model/revision, devices, dtype, token/memory/batch/concurrency/deadline/lifecycle values and local paths or external endpoint evidence. `knowledge.embedding_service` owns the managed HTTP bind, admission, byte/deadline and server lifecycle bounds. `knowledge.index` owns snapshot, candidate/fusion/query/SQLite values, the text projection, the lexical form with its column weights and the rights-class use map ([retrieval](retrieval.md#lexical-forms-and-rights-classes)). `knowledge.bundle` owns projection and size policy. `knowledge.api` owns curator transport, concurrent admission, scan/public bounds, gateway/dev identity and advertised capabilities.

Every checked-in profile declares these values explicitly. Managed artifacts, caches, temporary files, SQLite files, index snapshots and frontend package/browser/build files remain under the repository root and are ignored where appropriate.

### Changing the index text projection

`knowledge.index.text_projection` (required, no default) selects the string that is embedded and searched: `canonical_json_v1` (whole-payload JSON), `semantic_text_v2` (allowlist of concept labels, `depicts` values and gate-vocabulary facets, [N076](note/N076-knowledge-embedding-text.md)) or `semantic_text_v3` (v2 plus a `Description:` line per concept description). A snapshot records the form it was built with; the service never converts an index and never mixes forms. At startup an active snapshot built under another form, or a persisted manifest from before the field existed (`knowledge-production-snapshot-v1`), stops the service with a setup error that names this procedure. Supported steps:

1. Stop the knowledge service. Set `knowledge.index.text_projection` to the new form and `knowledge.index.snapshot_path` to a new file under the same project-local index directory (every sidecar, including the active pointer, state and bundle directories, is derived from that name, so the old index stays intact).
2. Start the service. It starts with no active index and refuses retrieval until one is activated.
3. `POST /index/builds` (curator identity, `Idempotency-Key`), wait for `ready` on `GET /index/status`, then `POST /index/builds/{build_id}/activate` (the `If-Match` header is required; send the `etag` field of the `GET /index/status` body).
4. Bundles frozen before the change live beside the old snapshot path and are not read through the new one. To return to the old form, restore both settings together.

Do not delete the hidden `.<snapshot>.active-manifest.json` pointer: that discards the integrity pin of the old index rather than rebuilding.

The same procedure applies to `knowledge.index.lexical_form` and `knowledge.index.rights_class_uses`: a snapshot binds both (manifest `knowledge-production-snapshot-v3`), and a changed value or an older v1/v2 manifest stops startup with this procedure named.

### Importing keyword folders (`import-infor`)

`python -m image_correction.knowledge_curator_cli --profile <curator profile> import-infor --source <folder> --rights-class <class> [--dry-run] [--report <path>]` imports one sub-folder per keyword (R3-KB-IMPORT; decisions 340, 346(2)). The source may lie anywhere inside the project and is only read.

- **Text.** In `infor_import.infor_filename` (`infor.txt`) the first line is the keyword; the rest, verbatim, is the concept `description`. There is no translation and no alias. The file is strict UTF-8 (a leading BOM is dropped), with line endings made LF and the text NFC; outer blank space is trimmed. Tabs, control, zero-width, bidi and other hidden characters refuse the file instead of being removed, as do a missing keyword or description, a mixed-script or compatibility-form keyword and the byte/length bounds.
- **Records.** Each folder gives one concept. Each image gives an asset with its rights, applicability, transfer, provenance, source (`urn:x-infor-folder:` locator) and one assertion. All are `draft` plus `pending_review`; the importer never approves or pins (decision 267). The images pass the same structural checks and SHA-256 binding as `import-folder`.
- **Rights class.** `--rights-class` must name an entry of the profile's `rights_classes` (`commercial_use_allowed`, `granted_actions` without `send_to_cloud`, `duty`, `publisher`). The written rights policy carries `license_id: rights-class:<name>`, and which uses a class permits is decided per knowledge profile ([retrieval](retrieval.md#lexical-forms-and-rights-classes)). The committed example declares `rnd_noncommercial` (decision 346(2)).
- **Dry run.** `--dry-run` writes nothing. Its report `origin.drafts` lists, per folder, the keyword, folder, image count, sorted image SHA-256s, rights class, concept id and description length.
- **Refusals.** An undeclared class, `infor_import: null`, a source outside the project or not a folder, any link or junction, and a duplicate keyword (after NFC and casefold) or identical image bytes across folders. Also refused: a folder without the info file or without images, and the `max_folders` or `max_images_per_folder` bounds. An image that changes between plan and commit fails the commit and writes nothing.
- **Description.** `ReferenceConcept.description` is optional (at most 8192 characters, no hidden characters). A concept without it keeps its earlier payload digest, which a test pins. It travels through the store, export, the `canonical_json_v1` and `semantic_text_v3` index text (not `semantic_text_v2`) and `pending` (the text view prints it; `--json` adds `descriptions`).

Every curator profile states `rights_classes` (`{}` for none) and `infor_import` (`null` disables the command); a missing key is refused. Ignored local curator profiles (`configs/**/*.local.yaml`) must add both before their next use.

## Safety and acceptance rules

- Imports fail closed on duplicate identities, stale revisions, graph cycles, incompatible links, traversal/link escape, archive expansion, hash mismatch, media/type mismatch, truncated or trailing image content, excessive decoded pixels and invalid JSON.
- Only `active` plus curator-approved records with sufficient indexing rights can enter the knowledge index. Draft/rejected/superseded/withdrawn records do not improve metrics.
- Similarity creates candidates only. A conflicting version, identity, jurisdiction, season/rank/context, negation, provenance or rights decision cannot be overridden by a high score.
- Mandatory unknown applicability yields review. Verification-only/context/negative references cannot enter editor projections. Missing `send_to_cloud` permission excludes a reference from the Gemini projection.
- Snapshot activation is atomic and existing requests keep their old immutable snapshot.
- Submitted `pending_review` records, including rights policies, cannot be revised implicitly. A later withdraw-and-revise operation would require its own explicit auditable contract.
- CPU tests prove contracts, scheduling and simulated topology only. They do not prove Vietnamese semantic quality, real model/GPU memory, Linux/H200 or physical multi-GPU behavior.

Sprint 6 may move to `DONE` only after the reviewed active corpus count, retrieval metric thresholds, live embedding lifecycle/concurrency and remaining API/SPA capabilities meet the recorded plan. Until then its correct state is `TESTING`, with completed components and open certification gates reported separately.

## D7a durable curation backend

User decision 114 approves additive `knowledge-v1` asset regions and manually registered conflicts. Existing payload models and `KnowledgeRecord` fields are unchanged. Store schema 4 migrates versions 1, 2 and 3 without rewriting record JSON, ETags, audit events or idempotency records. Schema-3 commit tokens remain unchanged; newer schemas refuse. `tests/fixtures/knowledge-legacy-golden.json` was generated with the unmodified base contracts and pins the legacy payload hash and ETag.

An `asset_region` payload contains `region_id`, `asset_id`, `asset_version_id` (the knowledge revision ID), `asset_sha256`, `label`, a `ReferenceRole` `role`, `geometry: {x0,y0,x1,y1}`, server-derived `selector`, and optional `assertion_ids`/`concept_ids`. Coordinates are finite normalized values with positive width and height. Geometry must meet the configured minimum area. The selector is `box:<x0>,<y0>,<x1>,<y1>` using the server's normalized floats. The payload stays immutable; `stale` is computed outside the record from the current asset head. Region creation pins the current asset and guards it and linked records in the write transaction. Regions use ordinary submit-review/decision routes; generic payload PUT and imports refuse them.

A `conflict` payload contains `conflict_id`, `conflict_type` (version, identity, jurisdiction, context, negation, provenance or rights), ordered unique `member_record_ids`, `member_version_ids` mapping each member to its exact knowledge revision, `summary`, optional `resolution: {winning_record_id,reason}` and optional `dismissal_reason`. Members must be ordinary records in the same domain. Status is derived outside the record: draft = open; active and approved with resolution = resolved; withdrawn and approved with dismissal reason = dismissed. The same curator may create, resolve and approve. Generic payload PUT, generic review and both import paths refuse conflicts.

All curation routes require the existing authenticated curator identity. Disabled routes are absent and answer 404 even for malformed JSON. Creates require `Idempotency-Key`; logical IDs derive from operation, actor and key. An identical replay returns the immutable first revision and its ETag; refresh `GET /records/{id}` before a subsequent mutation. Reusing a key for different content refuses with 409 `idempotency_conflict`. Mutations require `If-Match`: the asset ETag for region creation, the first ordered member's ETag for conflict creation, and the conflict ETag for resolution/dismissal. Every member pin is additionally guarded, including the unwritten winner. Supersession requires every pinned member to remain current and active; stale pins refuse with 409 `conflict_stale`, inactive members with 409 `conflict_member_not_active`. Before inserting any revision, the same write transaction validates the active approved ordinary-record graph twice with the same index link validators: before the write and as it would be after it. If the graph is valid before and invalid after, a losing record is still referenced by an active record, and the resolution refuses with 409 `conflict_loser_referenced`. If the graph is already invalid before the write (for example an asset was approved while its policy records were still draft and one was then rejected), a resolution that leaves it invalid refuses with a separate fixed 409 `active_graph_invalid`. A resolution whose post-write graph is valid is allowed even when the pre-write graph was invalid: retiring the broken record by superseding it in a conflict is the API repair path. Neither refusal discloses payloads or writes anything, and both graph checks run inside the same write transaction. An unlinked loser in an already valid graph still resolves. The three rules (valid to invalid refuses, invalid to invalid refuses, invalid to valid repairs) are **approved by user decision 115 (2026-10-02)**. No cascade is implemented. All losing revisions (approved, superseded, unchanged payload) and the approved conflict resolution otherwise commit in one transaction. Failure rolls back records, heads, audit and idempotency together. A conflict containing a draft member can only be dismissed; it cannot be resolved until every pinned member is active and current.

Approving a pending record through `POST /reviews/{id}/decisions` additionally validates that record's own typed links with the index validator (`validate_knowledge_links` with `subjects`). A link to a missing, rejected, superseded or withdrawn record, a wrong kind or a cross-domain link refuses with a fixed 409 `review_links_unresolved` and writes nothing. Links to active, draft or pending-review records are accepted: an asset and its applicability and transfer-policy records link to each other, so they can only be approved one at a time, and a stricter rule would make that workflow impossible. Consequently an approved record can still point at a draft dependency until that dependency is approved, and the index refuses to build until it is. Rejecting a record that an approved record already links to is not refused; the resulting invalid graph is repaired with the conflict route above. The decision is serialized with the other curation writes and is **approved by user decision 115 (2026-10-02)**.

Repair of a store that is already in the invalid state: enable `knowledge.api.enable_conflicts` in the profile if it is off, create a conflict that contains the broken active record and another active record of the same domain, and supersede it with that other record as the winner. A conflict needs at least two members, so import and approve a second record first when none exists. Do not edit the SQLite file by hand: records are ETag-bound and every change must be audited, so a hand edit is unsupported.

Every profile with `knowledge.api` explicitly declares all six `curation_limits`: defaults are `max_regions_per_asset: 128`, `region_min_normalized_area: 0.0001`, `max_region_links: 32`, `max_conflict_members: 32`, `max_conflict_summary_chars: 2048`, `max_conflict_payload_bytes: 65536`. Region count covers all current region identities for the asset, regardless of lifecycle. Link count is the combined assertion/concept count. Payload bytes are canonical UTF-8 payload bytes, including a decision when present. Deployment limits may tighten the protocol ceilings (4096 regions, 256 combined links, 256 conflict members, 4096 summary characters, 65536 payload bytes). Conflict bytes cannot exceed `public_max_payload_bytes`; members cannot exceed the store transaction capacity (N-1 losers plus the conflict revision). No setting has an implicit deployment default.

Curation counts/lists and bundle conflict authorization require a complete bounded scan. A store exceeding `record_scan_limit` refuses with the existing 503 `store_capacity_exhausted` envelope instead of silently omitting records. `GET /dashboard` also uses this complete scan and returns the same 503 above that bound. Ordinary record listing remains a truncated window, but region staleness is computed from each region's own asset head, even when the asset lies outside that window. Creation is serialized by an `asyncio.Lock` on the explicitly configured single-worker curator server. This is a CPU registry operation; it does not start embedding/model work.

The index filters both new kinds before active-graph link validation, including regions whose asset has been withdrawn. New bundle freezes take the full assertion scope from the selected immutable snapshot document, never from the current asset's assertion list. They refuse with 409 `open_conflict` when an open conflict touches that selected asset or any snapshot-scoped assertion. They also refuse with 409 `evidence_not_current` if the asset or any snapshot-scoped assertion is no longer active and approved, or the asset head's nested version or content hash differs from the selected candidate, or the current version or content of a snapshot-scoped assertion differs from the snapshot's copy. Conflict refusal takes precedence when both apply. An assertion added after the selected snapshot does not cause a false `open_conflict`; a changed asset version still receives the current-evidence refusal. Unrelated or closed conflicts alone do not block. Previously frozen bundles and their exact idempotent replays remain immutable. Curation records do not enter embeddings or alter the frozen bundle contract.

Before opening an existing store with schema 4, **take a consistent backup first**: save the SQLite database through a WAL-aware backup procedure and preserve the corresponding project-local blob tree. Stop older writers before migration. Schema 4 preserves old record bytes and tokens, but rollback requires restoring the pre-migration backup and compatible code; changing the schema number is not a rollback and cannot erase new curation records safely. No backup or migration of a real store was performed by this CPU task.

### D7b wire contract

All paths below have the `/knowledge-v1` prefix. Successful creates/decisions answer 200 with an `ETag` header and the existing resource envelope `{contract_version:"curator-record-resource-v1",record:<KnowledgeRecord>,etag:<quoted ETag>}`. Region resources additionally contain `stale:boolean`; conflict resources contain `status:"open"|"resolved"|"dismissed"`. List responses are `{items:[resources],nextCursor:string|null,total:number}` and accept `cursor`/`limit`.

| Route | Request body / precondition |
|---|---|
| GET `/assets/{id}/regions` | No body; curator identity. |
| POST `/assets/{id}/regions` | `{mapping_version:"curator-mapping-v1",label,role,geometry:{x0,y0,x1,y1},assertion_ids?:string[],concept_ids?:string[]}`; asset `If-Match`, `Idempotency-Key`. No client selector or pin fields. |
| GET `/conflicts` | No body; curator identity; lists open and closed records. |
| POST `/conflicts` | `{mapping_version:"curator-mapping-v1",conflict_type,member_record_ids:string[],member_version_ids:{[recordId]:versionId},summary}`; first ordered member `If-Match`, `Idempotency-Key`. |
| POST `/conflicts/{id}/supersession` | `{supersedingRecordId:string,reason:string}`; conflict `If-Match`. |
| POST `/conflicts/{id}/dismissal` | `{reason:string}`; conflict `If-Match`. |

The D7b SPA implements the kinds, mappings, client methods, region resource response, screens and tracked Vitest/Playwright fixtures. An unchanged region-create retry after an uncertain response replays its original asset ID, body, asset ETag and idempotency key without looking up the current head again. Editing any input or choosing Start a new attempt discards that tuple; success and known definitive 4xx refusals also clear it. Member-pin reads are cancelled on replacement and page exit. Its checked-in `public/runtime-config.json` remains unchanged. The PM rerun passed all six mocked browser workflows using `frontend/.tmp/d7b-playwright.config.ts` (report `.tmp/d7b/pm-e2e-rerun.md`); this is not live backend integration. This backend candidate provides CPU/unit/mock evidence only. Changing `config.py` and knowledge modules invalidates affected Images Edit, Qwen HTTP, FLUX HTTP and Gemini qualification hashes; historical evidence must not be rebound. No live qualification was run or updated.
