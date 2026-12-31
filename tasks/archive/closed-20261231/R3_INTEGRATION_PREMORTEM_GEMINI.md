> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Pre-Mortem Report: R3 Integration (A2 Automatic-Bundle & Digest V2 $\times$ R3-D Depth Policy)

**Analyst Role & Stance:** Fresh Cross-Family Pre-Mortem Analyst (Gemini 3.8 Flash high).  
**Target Step:** R3-INT Step 5 — Semantic union of the accepted A2 automatic-bundle route and threshold digest v2 (DV2, commit `4ce6bf8`) into the baseline containing the accepted R3-D bounded JSON depth policy (`json_depth.py`, commit `fe8cda8`).  
**Core Invariant Under Threat:** Step 5 of [TASK_AND_REPORT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/TASK_AND_REPORT.md#L20): *(a) every A2 T1–T7 current-rights, digest-v2, and snapshot check survives unchanged in behaviour; (b) every byte-or-text to container parse in these modules, including A2's snapshot helpers that call `json.loads`, goes through the R3-D bounded parser (`json_depth.py`) with the matching family limit; no new unbounded site.*

---

## 1. Attack Catalogue for the Coming Union

### 1.1 Identity and Binding

#### ATK-ID-01: Reversion of `_freeze_bundle_serialized` to Head Drops A2 T1 Current Rights & Transfer Gating
- **Concrete Input or State:** Curator freeze request (`POST /knowledge-v1/bundles`) referencing candidate records where a rights policy head or transfer policy head in `KnowledgeStore` was modified, revoked, or narrowed after snapshot activation, or where an open DRAFT conflict exists on a referenced rights record.
- **Target Hunk / Parse Site:** [knowledge_production.py:928-1021](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L928-L1021) (Conflict Hunk 2 in `_freeze_bundle_serialized`).
- **Wrong Union Failure Mode:** A naive choice of the `HEAD` side retains the obsolete inlined loop (lines 929–1011) that checks only asset and assertion heads. This completely drops `_require_current_selection`, ignoring rights records, transfer policies, and rights expiry horizons. Revoked or narrowed rights will successfully freeze into durable curator bundles.
- **Fail-Closed Expected Result:** HTTP `409` (`open_conflict` if a draft conflict touches the rights record, or `evidence_not_current` if the head is non-ACTIVE, non-APPROVED, or payload-mismatched).
- **Test Idea:** In a test fixture, activate a snapshot, then update the store's rights policy head to revoke `USE_AS_EDITOR_INPUT`. Call curator freeze; verify HTTP `409 evidence_not_current` and verify mutant deleting `_require_current_selection` is killed.

#### ATK-ID-02: Dropping `bind_identity` on `create_embeddings` Breaks Managed DV2 Attestation
- **Concrete Input or State:** `POST /v1/embeddings` carrying header `X-Image-Correction-Embedding-Identity: 0.2` sent to the managed embedding server.
- **Target Hunk / Parse Site:** [embedding_server.py:364-377](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__embedding_server.py#L364-L377) and [embedding_server.py:378-397](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__embedding_server.py#L378-L397).
- **Wrong Union Failure Mode:** Taking `HEAD`'s signature (`http_request: Request`) without re-introducing `bind_identity: Annotated[str | None, Header(alias=EMBEDDING_IDENTITY_REQUEST_HEADER, max_length=32)] = None` drops identity negotiation. The server never echoes `X-Image-Correction-Embedding-Identity-SHA256`, causing downstream auto-bundle freezes to fail with `409 embedding_identity_mismatch`.
- **Fail-Closed Expected Result:** When `bind_identity` is present and valid (`"0.2"`), response headers must include `X-Image-Correction-Embedding-Identity-SHA256` matching `served_identity.sha256()`. If unsupported or malformed, return HTTP `400 embedding_identity_unsupported`.
- **Test Idea:** Send `POST /v1/embeddings` with `X-Image-Correction-Embedding-Identity: 0.2`; assert response headers contain the exact lowercase 64-hex SHA-256 digest of `served_identity`.

#### ATK-ID-03: Stored Threshold Set Tampering Bypasses Bounded Validation
- **Concrete Input or State:** A stored `AutoReferenceBundle` on disk whose `threshold_set` contains nested containers exceeding depth 64 or tampered embedding identity fields.
- **Target Hunk / Parse Site:** [knowledge_production.py:1756-1763](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1756-L1763) (`_load_auto_bundle`).
- **Wrong Union Failure Mode:** If `_load_auto_bundle` reads stored bundles using an unbounded model loader or fails to enforce `MAX_STORED_JSON_DEPTH = 64`, a compromised bundle file with excessive depth causes parser recursion or uncaught exceptions escaping as HTTP `500` with the wrong error code.
- **Fail-Closed Expected Result:** Stored artifact read fails validation and returns HTTP `500` `auto_bundle_invalid`.
- **Test Idea:** Construct a synthetic bundle on disk with valid sidecar SHA-256 but depth 65 in `threshold_set`; call `GET /knowledge-v1/auto-bundles/{id}`; assert HTTP `500 auto_bundle_invalid` without recursive parser invocation.

#### ATK-ID-04: Active Index Snapshot Identity Drift During Scoring
- **Concrete Input or State:** Managed or external embedding service changes its reported model revision, dimensions, or prompt prefix between initial check and keyword scoring.
- **Target Hunk / Parse Site:** [knowledge_production.py:1427-1441](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1427-L1441) (`_freeze_auto_bundle_active`).
- **Wrong Union Failure Mode:** Dropping the pre- and post-scoring `_require_embedding_identity()` check allows vectors computed under an unvetted model revision to be evaluated against the snapshot's vectors.
- **Fail-Closed Expected Result:** HTTP `409 embedding_identity_mismatch` ("Embedding identity changed during scoring.").
- **Test Idea:** Mock embedding client to return valid vectors but alter `service_info` on the second call; assert `freeze_auto_bundle` raises `409 embedding_identity_mismatch` and writes zero bundle files.

---

### 1.2 Negation and Quantity

#### ATK-NEG-01: Multiplicity Clamp Bypassed Due to Parsing Error in Unselected Extras
- **Concrete Input or State:** Multi-keyword query where keyword 1 matches top candidate $A$ (identity key $X$) and candidate $B$ (distinct identity key $Y$). Candidate $B$'s `searchable_text` in the snapshot document is over-deep (depth 65) or malformed.
- **Target Hunk / Parse Site:** [knowledge_production.py:1496-1509](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1496-L1509) and [knowledge_production.py:2660-2678](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2660-L2678) (`_snapshot_selection`).
- **Wrong Union Failure Mode:** Under decision D7 / multiplicity policy v2, clamped extras with distinct identities must never be fetched or evaluated. If the union evaluates `_snapshot_selection` on all candidates before clamping, an over-deep or malformed document in candidate $B$ will reject the entire request with `422` or `409`, violating the clamp invariant.
- **Fail-Closed Expected Result:** Candidate $B$ is discarded unfetched by `MULTIPLICITY_POLICY`; only candidate $A$ is passed to `_snapshot_selection`. The bundle freezes successfully with top-1.
- **Test Idea:** Inject a retrieval candidate list where candidate 1 has identity $X$ and candidate 2 has identity $Y$ with depth-70 `searchable_text`; assert freeze succeeds, producing a clamped top-1 bundle with zero errors.

#### ATK-NEG-02: Negative Roles Leaking Into Editor Projections via Error Masking
- **Concrete Input or State:** A high-cosine candidate with role `NEGATIVE_EXAMPLE` or `VERIFICATION_ONLY` possesses invalid/over-deep metadata.
- **Target Hunk / Parse Site:** [knowledge_production.py:1472-1480](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1472-L1480) and `knowledge_auto_bundles.py` projection logic.
- **Wrong Union Failure Mode:** Conflating bundle membership with editor projection membership. If role filtering is bypassed or fails open, negative reference examples reach editor models.
- **Fail-Closed Expected Result:** Negative and verification roles must be completely excluded from `editor_projections` (`EDITOR_INPUT_ROLES` only), even if present in the raw bundle.
- **Test Idea:** Include a candidate with `role="negative_example"` above threshold; verify candidate appears in `bundle.keywords[].entries` but is strictly absent from the editor projection.

#### ATK-NEG-03: Keyword Batch Limit Circumvention via Request Depth Masking
- **Concrete Input or State:** Request containing $257$ keywords ($> \text{max\_keywords} = 256$) wrapped inside depth-33 JSON nesting.
- **Target Hunk / Parse Site:** [knowledge_api.py:1697-1702](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_api.py#L1697-L1702) and [knowledge_production.py:1141-1145](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1141-L1145).
- **Wrong Union Failure Mode:** If depth is not rejected before framework deserialization, memory amplification occurs before `max_keywords` validation.
- **Fail-Closed Expected Result:** Fast-path depth rejection at byte-stream admission (`MAX_REQUEST_JSON_DEPTH = 32`) returning HTTP `422 invalid_request` before parsing all 257 keyword objects.
- **Test Idea:** Send a 257-keyword JSON body nested 33 levels deep; assert immediate HTTP `422` with zero downstream keyword normalizations.

---

### 1.3 Unicode and Spelling

#### ATK-UNI-01: Ingress Default-Ignorable & Blank Symbol Normalization Bypass
- **Concrete Input or State:** Query keyword containing variation selectors (VS16 `\uFE0F`), Braille blank (`\u2800`), Hangul fillers (`\u115F`, `\u1160`), or Combining Grapheme Joiner (`\u034F`).
- **Target Hunk / Parse Site:** [knowledge_production.py:1141-1147](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1141-L1147) (`normalize_auto_bundle_request`).
- **Wrong Union Failure Mode:** If normalization v2 (`nfc-blank-space-drop-ignorable-casefold-v2`) is lost or applied after the length/token limit check, visually identical keywords generate conflicting `request_sha256` digests or bypass the query character bound.
- **Fail-Closed Expected Result:** Normalization collapses blanks to ASCII spaces, removes default ignorables, enforces fixpoint stability, and computes an identical `request_sha256`.
- **Test Idea:** Submit two requests differing only by `\uFE0F` and `\u2800`; assert both yield bit-identical `request_sha256` and return the same idempotent bundle.

#### ATK-UNI-02: Non-UTF-8 Encoding in Request Body to `POST /knowledge-v1/auto-bundles`
- **Concrete Input or State:** Request body encoded in UTF-16-LE or containing lone surrogates (`\uD800`).
- **Target Hunk / Parse Site:** [knowledge_api.py:1697-1702](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_api.py#L1697-L1702) (`create_auto_bundle`).
- **Wrong Union Failure Mode:** If `create_auto_bundle` relies on FastAPI's default body parameter (`body: AutoBundleRequest`), Pydantic/jiter may accept non-UTF-8 bytes or crash with an unhandled exception yielding an uncaught HTTP `500`.
- **Fail-Closed Expected Result:** Must use `validate_json_bounded(..., utf8_only=True)`; non-UTF-8 or surrogate-laden input raises `JsonEncodingError`, mapped cleanly to HTTP `422 invalid_request`.
- **Test Idea:** Send UTF-16 encoded payload with `Content-Type: application/json` to `POST /knowledge-v1/auto-bundles`; assert HTTP `422`, never `500`.

#### ATK-UNI-03: Mixed-Script Homoglyph Evasion of Normalization Depth
- **Concrete Input or State:** Keyword mixing Cyrillic and Latin homoglyphs (e.g. Cyrillic `а` in `pаypal`).
- **Target Hunk / Parse Site:** `knowledge_unicode.py:letter_script_family` called via `normalize_auto_bundle_request`.
- **Wrong Union Failure Mode:** Reverting to naive `unicodedata.name` script detection accepts mixed-script keywords or rejects valid single-script terms like "コーヒー".
- **Fail-Closed Expected Result:** HTTP `422` with error code `keyword_mixed_script`.
- **Test Idea:** Submit keyword with mixed Cyrillic/Latin letters; assert HTTP `422` refusal.

---

### 1.4 Concurrency and Lifecycle

#### ATK-CON-01: Race Condition on Idempotency Key Lock During Multi-Keyword Freeze
- **Concrete Input or State:** Two concurrent identical requests with `(principal_id, job_id, ledger_sha256, destination)`.
- **Target Hunk / Parse Site:** [knowledge_production.py:1174-1234](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1174-L1234) (`_auto_bundle_key_lock`).
- **Wrong Union Failure Mode:** Dropping `_auto_bundle_key_lock` allows both requests to execute keyword resolution concurrently. One request reads the incomplete `.json` bundle file while the other is in the middle of writing, triggering a corrupt read and a false HTTP `500 auto_bundle_invalid` or `409 idempotency_conflict`.
- **Fail-Closed Expected Result:** Both requests serialize on `_auto_bundle_key_lock`. The second request detects the existing operation record and returns the identical frozen bundle.
- **Test Idea:** Fire two concurrent identical freeze requests via `asyncio.gather`; assert both return HTTP `200` with identical `bundle_sha256` and exactly one bundle is written to disk.

#### ATK-CON-02: Cancellation / Close During In-Flight Bounded JSON Parse
- **Concrete Input or State:** Service `close()` is called while an auto-bundle request is executing `_resolve_auto_keywords` and decoding snapshot records.
- **Target Hunk / Parse Site:** [knowledge_production.py:1700-1716](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1700-L1716) (`_admitted_request`) and [knowledge_production.py:1867-1948](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1867-L1948) (`_run_close`).
- **Wrong Union Failure Mode:** Omitting registration of `asyncio.current_task()` in `self._retrieval_tasks` leaves parsing threads orphaned, leaking file handles and GPU lease state.
- **Fail-Closed Expected Result:** All in-flight parsing and retrieval tasks are cancelled and awaited during `close()`. Zero partial bundle files are left on disk. New requests receive HTTP `503 production_service_closed`.
- **Test Idea:** Start a slow freeze operation; invoke `service.close()`; assert close completes within timeout and directory remains free of temporary or partial `.tmp` files.

#### ATK-CON-03: Snapshot Switching Mid-Request
- **Concrete Input or State:** Background activation of a new snapshot while a multi-keyword freeze is resolving keywords 1 and 2.
- **Target Hunk / Parse Site:** [knowledge_production.py:1421-1424](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1421-L1424) and [knowledge_production.py:1601-1605](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1601-L1605).
- **Wrong Union Failure Mode:** Re-evaluating `self._active` dynamically during keyword iteration causes keyword 1 to run against snapshot A and keyword 2 against snapshot B, creating a corrupt Frankenstein bundle.
- **Fail-Closed Expected Result:** All keywords run against the immutable `active` snapshot captured at admission. If retriever snapshot ID mismatches, raise HTTP `500 retrieval_failed`.
- **Test Idea:** Activate index snapshot B while resolving keyword 2; verify resulting bundle binds snapshot A's ID across all keywords.

---

### 1.5 Protocol and Platform

#### ATK-PRO-01: Path Traversal via Blob Route Identifier
- **Concrete Input or State:** `GET /knowledge-v1/auto-bundles/{id}/blobs/..%2F..%2Fetc%2Fpasswd` or `blob_id = "0000.../../../secret"`.
- **Target Hunk / Parse Site:** [knowledge_api.py:1714-1734](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_api.py#L1714-L1734) and [knowledge_store.py:298-338](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_store.py#L298-L338) (`read_blob`).
- **Wrong Union Failure Mode:** If `read_blob` fails to validate `_BLOB_SHA256` pattern (`^[0-9a-f]{64}$`) or resolves paths outside `blob_root`, arbitrary file disclosure occurs.
- **Fail-Closed Expected Result:** Regex check in `knowledge_api.py` raises HTTP `404 blob_not_found`. In store, `_BLOB_SHA256.fullmatch` failure raises `KnowledgeBlobUnavailableError`.
- **Test Idea:** Request blob with path traversal separators (`/`, `\`, `..`); assert immediate HTTP `404` without filesystem stat.

#### ATK-PRO-02: Oversized Raster Image or Decompression Bomb in Blob Serving
- **Concrete Input or State:** A stored blob matching its SHA-256 but having dimensions $10000 \times 10000$ (exceeding `max_image_pixels = 67_108_864`) or raising Pillow decompression bomb warnings.
- **Target Hunk / Parse Site:** [knowledge_production.py:1658-1675](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1658-L1675) and [knowledge_production.py:1339-1345](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1339-L1345).
- **Wrong Union Failure Mode:** Missing `KnowledgeImagePixelBoundError` handling lets Pillow bombs escape as unhandled exceptions (HTTP `500`) or causes node denial-of-service.
- **Fail-Closed Expected Result:** At freeze time, candidate is dropped with verdict `blob_exceeds_pixel_bound`. At serving time, blob route returns HTTP `409 blob_unavailable`.
- **Test Idea:** Serve synthetic 1-byte bomb payload; assert HTTP `409 blob_unavailable`, never `500`.

#### ATK-PRO-03: Platform CRLF and Non-Canonical Serialization Drift
- **Concrete Input or State:** Stored bundles serialized on Windows with CRLF line endings or un-sorted set elements.
- **Target Hunk / Parse Site:** [knowledge_api.py:1664-1677](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_api.py#L1664-L1677) (`_canonical_bundle_response`).
- **Wrong Union Failure Mode:** If `_canonical_bundle_response` uses standard Pydantic `.model_dump_json()`, `frozenset` elements serialize in Python hash-seed order, creating different byte streams on each process restart and breaking the client's `bundle_sha256` verification.
- **Fail-Closed Expected Result:** Must serve `canonical_json_bytes(bundle.model_dump(mode="python"))`, guaranteeing sorted keys, sorted set members, and zero trailing CRLF.
- **Test Idea:** Verify byte-identical response across multiple runs with differing `PYTHONHASHSEED`.

---

### 1.6 Failure Paths

#### ATK-FAIL-01: Stored Bundle Read Error Masked as 422 Instead of 500
- **Concrete Input or State:** Stored auto-bundle JSON on disk has depth 65 (over `MAX_STORED_JSON_DEPTH = 64`) or is malformed.
- **Target Hunk / Parse Site:** [knowledge_production.py:1756-1768](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1756-L1768) (`_load_auto_bundle`) and [knowledge_api.py:763-766](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_api.py#L763-L766).
- **Wrong Union Failure Mode:** `_read_model` raises `KnowledgeStoredJsonError` on depth or encoding failure. `_load_auto_bundle` catches `(OSError, ValueError)`. Since `KnowledgeStoredJsonError` inherits from `KnowledgeStoreError(RuntimeError)` and NOT `ValueError`, the error escapes unhandled to `knowledge_api.py:stored_json_error`, which returns HTTP `422 invalid_request`! This violates the MIG-01 contract where a corrupt/v1 stored bundle must return HTTP `500 auto_bundle_invalid`.
- **Fail-Closed Expected Result:** `_load_auto_bundle` must catch `KnowledgeStoredJsonError` and raise `KnowledgeApiError(500, "auto_bundle_invalid", ...)`.
- **Test Idea:** Create a bundle file with 65 nested brackets; call `GET /knowledge-v1/auto-bundles/{id}`; assert response is HTTP `500 auto_bundle_invalid`, NOT `422 invalid_request`.

#### ATK-FAIL-02: Depth Refusal Masking Rights Revocation (or Reverse)
- **Concrete Input or State:** Snapshot candidate document has depth 65 AND its current rights head in the store is revoked/expired.
- **Target Hunk / Parse Site:** [knowledge_production.py:928-1021](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L928-L1021) and [knowledge_production.py:2660-2678](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2660-L2678).
- **Wrong Union Failure Mode:** If `_snapshot_selection` parses `searchable_text` before verifying rights heads, an over-deep record raises `JsonDepthError` (mapped to `422` or `409`), masking the fact that authorization was revoked. Alternatively, if rights are checked first against corrupt snapshot data, garbage payloads are compared.
- **Fail-Closed Expected Result:** Both fail closed. Parse boundaries must consistently map stored artifact corruption to un-retryable integrity errors (`422` or `500`), while revoked rights yield `409 evidence_not_current`.
- **Test Idea:** Assert deterministic error precedence: corrupt stored bytes refuse before rights validation; revoked rights on valid bytes refuse with `409`.

#### ATK-FAIL-03: Embedding Service Failure Inducing Silent Degradation
- **Concrete Input or State:** Embedding service raises `ManagedEmbeddingError` or timeout during `_embed_identity_bound`.
- **Target Hunk / Parse Site:** [knowledge_production.py:1442-1445](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1442-L1445) and [knowledge_production.py:1593-1600](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1593-L1600).
- **Wrong Union Failure Mode:** Silently falling back to lexical-only BM25 retrieval without dense vector scoring.
- **Fail-Closed Expected Result:** Immediate fail-closed with HTTP `504 retrieval_timeout` or `503/500 retrieval_failed`; no bundle written.
- **Test Idea:** Mock embedding call to timeout; assert HTTP `504` and verify no lexical fallback occurs.

#### ATK-FAIL-04: Dropping `KnowledgeBlobUnavailableError` / `KnowledgeBlobTooLargeError` Classes
- **Concrete Input or State:** A blob read fails in `_auto_blob_verifier`.
- **Target Hunk / Parse Site:** [knowledge_store.py:66-76](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_store.py#L66-L76) and [knowledge_production.py:109-117](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L109-L117).
- **Wrong Union Failure Mode:** If `HEAD`'s error classes are kept and `KnowledgeBlobUnavailableError` is dropped, `_auto_blob_verifier` crashes with `NameError` on oversized blobs instead of cleanly dropping the candidate with `blob_exceeds_byte_bound`.
- **Fail-Closed Expected Result:** Both error classes exist; oversized blobs become size verdicts; missing/corrupted blobs fail closed with HTTP `409`.
- **Test Idea:** Attempt reading a blob larger than `max_blob_bytes`; assert `KnowledgeBlobTooLargeError` is raised and caught, resulting in a dropped candidate rather than service crash.

---

### 1.7 Parser Depth and Size

#### ATK-DEPTH-01: Unbounded FastAPI Body Model on `create_auto_bundle`
- **Concrete Input or State:** HTTP request to `POST /knowledge-v1/auto-bundles` with body depth 33 (e.g. nested lists in `facets` or extra wrappers).
- **Target Hunk / Parse Site:** [knowledge_api.py:1697-1702](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_api.py#L1697-L1702) (`create_auto_bundle`).
- **Wrong Union Failure Mode:** DV2 left `body: AutoBundleRequest` in the route parameter signature. This uses FastAPI/Pydantic's default un-bounded parser (`LIBRARY-INTERNAL`), completely bypassing `MAX_REQUEST_JSON_DEPTH = 32`!
- **Fail-Closed Expected Result:** The route must read via `request.stream()` bounded by `max_request_bytes` and parse via `validate_json_bounded(AutoBundleRequest, data, max_depth=MAX_REQUEST_JSON_DEPTH)`. Depth 33 input must be rejected with HTTP `422 invalid_request` before recursive parsing.
- **Test Idea:** Patch `AutoBundleRequest.model_validate_json` to raise an assertion if called; send depth-33 payload to `POST /knowledge-v1/auto-bundles`; assert HTTP `422` returned and patch never triggers.

#### ATK-DEPTH-02: Unbounded `json.loads` in `_snapshot_selection`
- **Concrete Input or State:** Retrieval record whose `document.searchable_text` contains depth 65.
- **Target Hunk / Parse Site:** [knowledge_production.py:2669](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2669) (`snapshot_document = json.loads(document.searchable_text)`).
- **Wrong Union Failure Mode:** DV2 calls raw `json.loads` on `document.searchable_text`. An over-deep record bypasses the R3-D depth policy entirely during auto freeze and curator freeze.
- **Fail-Closed Expected Result:** Must call `loads_bounded(document.searchable_text, max_depth=MAX_STORED_JSON_DEPTH)`. Depth 65 raises `JsonDepthError`, resulting in `422` or `409 evidence_not_current`.
- **Test Idea:** Provide candidate with depth-65 `searchable_text` to `_snapshot_selection`; assert `loads_bounded` intercepts and raises `JsonDepthError`.

#### ATK-DEPTH-03: Unbounded Parsing in `snapshot_authorization`
- **Concrete Input or State:** Candidate record passed to `snapshot_authorization(document)` with depth 65 in `document.searchable_text`.
- **Target Hunk / Parse Site:** `knowledge_auto_bundles.py:snapshot_authorization` invoked from [knowledge_production.py:2680](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2680).
- **Wrong Union Failure Mode:** `snapshot_authorization` parsing `searchable_text` with raw `json.loads`, introducing an unmonitored parse site in the capability inventory.
- **Fail-Closed Expected Result:** Bound with `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)`.
- **Test Idea:** Pass depth-65 record to `snapshot_authorization`; assert `JsonDepthError` is raised.

#### ATK-DEPTH-04: Loss of Bounded Request Parsing in `embedding_server.py:create_embeddings`
- **Concrete Input or State:** `POST /v1/embeddings` carrying JSON request body nested 33 levels deep.
- **Target Hunk / Parse Site:** [embedding_server.py:364-397](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__embedding_server.py#L364-L397).
- **Wrong Union Failure Mode:** Choosing DV2's `request: EmbeddingHttpRequest` parameter drops HEAD's `validate_json_bounded(EmbeddingHttpRequest, bytes(request_body), max_depth=MAX_REQUEST_JSON_DEPTH)`. Over-deep payloads reach Pydantic/jiter directly.
- **Fail-Closed Expected Result:** Return HTTP `422 invalid_request` on `JsonDepthError`, HTTP `400 invalid_request` on `ValueError`, and HTTP `413 request_too_large` on oversized body.
- **Test Idea:** Post depth-33 body to `/v1/embeddings`; assert HTTP `422` returned before embedding backend is called.

#### ATK-DEPTH-05: Unbounded Snapshot Manifest Ingestion
- **Concrete Input or State:** Snapshot manifest file (`.active-manifest.json` or candidate manifest) containing depth 65 in `evidence` or `records`.
- **Target Hunk / Parse Site:** [knowledge_production.py:2330-2335](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2330-L2335) (`_read_snapshot_manifest`).
- **Wrong Union Failure Mode:** Bypassing `validate_json_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)` in `_read_model`.
- **Fail-Closed Expected Result:** Raises `KnowledgeStoredJsonError`, preventing corrupt or over-deep snapshot activation.
- **Test Idea:** Tamper with manifest to insert depth 65; assert `_load_active_snapshot` raises `KnowledgeStoredJsonError`.

---

## 2. Parse Sites on the DV2 Side & Required Family Limits

Every parse site that converts external bytes or text into containers across the incoming modules must be registered in the capability inventory and strictly bounded.

| File & Approximate Line | Function / Context | Input Object & Source | Target Container Type | Required Family Limit Constant | Value | Correct Parser API |
|---|---|---|---|---|---|---|
| [knowledge_api.py:1697](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_api.py#L1697) | `create_auto_bundle` | Network HTTP body (`POST /knowledge-v1/auto-bundles`) | `AutoBundleRequest` | `MAX_REQUEST_JSON_DEPTH` | 32 | `validate_json_bounded` (via streamed body read) |
| [embedding_server.py:365](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__embedding_server.py#L365) | `create_embeddings` | Network HTTP body (`POST /v1/embeddings`) | `EmbeddingHttpRequest` | `MAX_REQUEST_JSON_DEPTH` | 32 | `validate_json_bounded` (via streamed body read) |
| [knowledge_production.py:2669](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2669) | `_snapshot_selection` | `document.searchable_text` (stored SQLite record text) | `dict[str, Any]` | `MAX_STORED_JSON_DEPTH` | 64 | `loads_bounded` |
| `knowledge_auto_bundles.py` | `snapshot_authorization` | `document.searchable_text` (stored SQLite record text) | `dict[str, Any]` | `MAX_STORED_JSON_DEPTH` | 64 | `loads_bounded` |
| [knowledge_production.py:1757](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1757) | `_load_auto_bundle` | Stored file (`<bundle_id>.json`) | `AutoReferenceBundle` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` (via `_read_model`) |
| [knowledge_production.py:1744](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1744) | `_load_auto_bundle` sidecar | Stored file (`<bundle_id>.file.json`) | `_AutoBundleFile` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` (via `_read_model`) |
| [knowledge_production.py:1178](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1178) | `freeze_auto_bundle` | Stored operation file (`<key>.json`) | `_AutoBundleOperation` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` (via `_read_model`) |
| [knowledge_production.py:2330](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2330) | `_read_snapshot_manifest` | Stored manifest file (`<manifest>.json`) | `_PersistedSnapshot` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` (via `_read_model`) |
| [knowledge_production.py:2272](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2272) | `_load_active_snapshot` | Stored pointer file (`active-manifest.json`) | `_ActiveSnapshotPointer` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` (via `_read_model`) |
| [knowledge_production.py:2250](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L2250) | `_load_state` | Stored state file (`production-state.json`) | `_ProductionState` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` (via `_read_model`) |
| [knowledge_store.py:1235](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_store.py#L1235) | `_load_idempotent_result` | SQLite text column (`version_ids_json`, `audit_event_ids_json`) | `list[str]` | `MAX_STORED_JSON_DEPTH` | 64 | `loads_bounded` |
| [knowledge_store.py:1497](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_store.py#L1497) | `_verified_record` | SQLite text column (`record_json`) | `KnowledgeRecord` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` |
| [knowledge_store.py:585](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_store.py#L585) | `list_audit_events` | SQLite text column (`event_json`) | `KnowledgeAuditEvent` | `MAX_STORED_JSON_DEPTH` | 64 | `validate_json_bounded` |
| `openai_embeddings.py` | External `/v1/service-info` | External network HTTP response | `EmbeddingRunIdentity` | `MAX_REQUEST_JSON_DEPTH` | 32 | `validate_json_bounded` (under byte cap) |

---

## 3. Rights & Digest Checks on the DV2 Side at Risk of Omission

A careless conflict resolution that defaults to `HEAD` or mishandles the semantic union will silently drop these critical security checks:

1. **`_require_current_selection` in `_freeze_bundle_serialized` ([knowledge_production.py:928-1021](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L928-L1021)):**
   - **Check:** Asserts that every candidate's `rights_head` and `transfer_head` are `ACTIVE`, `APPROVED`, and byte-identical in canonical payload hash to the snapshot document (`_policy_head_current`).
   - **Risk:** Reverting to `HEAD` drops this entire check, allowing curator bundles to freeze references whose rights or transfer authorizations were revoked after indexing.
2. **Rights Horizon Evaluation at Freeze Time ([knowledge_production.py:1017-1020](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1017-L1020), [knowledge_production.py:1510-1515](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1510-L1515)):**
   - **Check:** Asserts that rights expiration is strictly greater than `evaluated_at` (curator freeze) or `evaluated_at + min_rights_validity_seconds` (auto freeze).
   - **Risk:** Dropped if `_require_current_selection` is replaced by `HEAD`'s obsolete inline check.
3. **Blob Route Entry Authorization Recheck ([knowledge_production.py:1327-1329](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1327-L1329), [knowledge_production.py:1360-1405](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1360-L1405)):**
   - **Check:** `_require_entry_authorization_current` verifies the asset, rights, and transfer policy heads in one SQLite WAL read snapshot, plus `may_send_to_cloud` for cloud bundles.
   - **Risk:** Dropped if blob route serving only checks the asset head instead of the full authorization tuple.
4. **Per-Batch Embedding Identity Attestation ([embedding_server.py:370-373](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__embedding_server.py#L370-L373), [knowledge_production.py:1800-1815](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1800-L1815)):**
   - **Check:** Opt-in header `X-Image-Correction-Embedding-Identity: 0.2` triggers response header `X-Image-Correction-Embedding-Identity-SHA256`. Client verifies batch result identity SHA matches exact 10-field run identity.
   - **Risk:** Dropped if `embedding_server.py` takes `HEAD`'s signature omitting `bind_identity`.
5. **D2 Destination-Aware Operation Key ([knowledge_production.py:1165-1172](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1165-L1172)):**
   - **Check:** Operation key includes `destination` (`local` vs `cloud`), preventing collision and enforcing HTTP `410 bundle_expired` on expired replays without refreezing.
   - **Risk:** Dropping `destination` from `operation_key` resurrects D2 collision bugs.
6. **Open Conflict Gating ([knowledge_production.py:1078-1082](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1078-L1082)):**
   - **Check:** Re-checks for open DRAFT conflicts touching any referenced asset, assertion, rights policy, or transfer policy.
   - **Risk:** Dropped if the union fails to include `rights_policy_id` and `transfer_policy_id` in `touched_ids`.
7. **Threshold Set Digest V2 Ten-Field Coupling ([knowledge_production.py:1520-1541](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-a2-depth/files/src__image_correction__knowledge_production.py#L1520-L1541)):**
   - **Check:** Canonical SHA-256 over all ten identity fields (family, model, revision, dtype, max_length_tokens, dimensions, modalities, prompt_template_id, query_prompt_sha256, document_prompt_sha256).
   - **Risk:** Dropping the ten-field nested structure or falling back to v1 instruction-only hash.

---

## 4. Stated Fail-Closed Invariant (Allowlist Form)

The implementer must design and verify against this allowlist invariant:

```
INVARIANT (Allowlist Form):
1. Ingress and Storage Parse Boundaries:
   Outside the explicitly closed parser allowlist consisting exclusively of:
     - validate_json_bounded(model, bytes, max_depth=MAX_REQUEST_JSON_DEPTH, utf8_only=True) for network request bodies (limit 32);
     - loads_bounded(text_or_bytes, max_depth=MAX_STORED_JSON_DEPTH) for stored/persisted JSON strings (limit 64);
     - validate_json_bounded(model, bytes, max_depth=MAX_STORED_JSON_DEPTH, utf8_only=True) for stored artifact files and SQLite record models (limit 64);
   no text or bytes may be converted into containers. All raw calls to json.loads, json.load,
   and un-bounded FastAPI/Pydantic request body parsing are prohibited. Any input violating
   depth or encoding bounds must fail closed immediately with a constant, payload-free error
   (HTTP 422 for request admission, KnowledgeStoredJsonError / HTTP 500 auto_bundle_invalid
   for stored artifacts), before invoking recursive tokenization.

2. Authorization and Rights Currency:
   Outside the explicitly verified authorization allowlist consisting exclusively of:
     - Reference records whose current asset, assertion, rights policy, and transfer policy heads
       in the SQLite store are ACTIVE, APPROVED, payload-hash identical to the snapshot document,
       free of open draft conflicts, and unexpired beyond the mandated horizon;
   no candidate reference may be frozen into a bundle or served via the blob route. Any deviation
   must fail closed immediately with HTTP 409 (open_conflict or evidence_not_current).

3. Embedding Identity Attestation:
   Outside the explicitly verified 10-field EmbeddingRunIdentity allowlist matching the active
   index snapshot and echoed via X-Image-Correction-Embedding-Identity-SHA256 per batch, no
   automatic bundle may be frozen. Missing, drifting, or malformed identity evidence must fail
   closed with sanitized HTTP 502 or 409, writing zero durable artifacts.
```

---

## 5. Handoff

### Current status
- **PRE-MORTEM COMPLETE; READY FOR IMPLEMENTER.**
- Full attack catalogue produced across all 7 requested classes.
- Exhaustive inventory of DV2 parse sites and mandatory family limits completed.
- Inventory of DV2 rights and digest checks at risk of omission documented.
- Fail-closed allowlist invariant stated for the implementer.
- No files were modified; merge conflicts remain untouched for the integration step.

### What was already done
- Analyzed integration brief `TASK_AND_REPORT.md` (Step 5 invariant).
- Analyzed accepted R3-A2 task brief (`tasks__R3_A2_TASK.md`), triage T1–T7, and decisions D1–D20.
- Analyzed accepted R3-A2-DV2 task brief (`tasks__R3_A2_DIGEST_V2_TASK.md`), schema 0.2, and 10-field identity requirements.
- Analyzed R3-D depth policy task brief (`tasks__R3_DEPTH_POLICY_TASK.md`) and verified `json_depth.py` contracts.
- Inspected all four conflicted modules (`knowledge_api.py`, `knowledge_production.py`, `knowledge_store.py`, `embedding_server.py`) and identified all conflict hunks and parse sites.

### What the next agent must do
1. **Resolve `embedding_server.py`:**
   - Preserve `HEAD`'s streaming request body reader and `validate_json_bounded(EmbeddingHttpRequest, bytes(request_body), max_depth=MAX_REQUEST_JSON_DEPTH)`.
   - Preserve `4ce6bf8`'s `bind_identity` header extraction, validation against `EMBEDDING_IDENTITY_SCHEMA`, and response header injection of `EMBEDDING_IDENTITY_RESPONSE_HEADER`.
2. **Resolve `knowledge_api.py`:**
   - Merge imports: include both depth constants (`MAX_REQUEST_JSON_DEPTH`, `validate_json_bounded`) and auto-bundle types (`AutoBundleRequest`, etc.).
   - Convert `create_auto_bundle` from an unbounded FastAPI body parameter to streamed reading using `validate_json_bounded(AutoBundleRequest, data, max_depth=MAX_REQUEST_JSON_DEPTH)`.
3. **Resolve `knowledge_store.py`:**
   - Merge error classes: retain both `KnowledgeStoredJsonError` from `HEAD` and `KnowledgeBlobUnavailableError`, `KnowledgeBlobTooLargeError` from `4ce6bf8`.
4. **Resolve `knowledge_production.py`:**
   - Merge imports: include `KnowledgeStoredJsonError` alongside `KnowledgeBlobUnavailableError` and `KnowledgeBlobTooLargeError`.
   - In `_freeze_bundle_serialized`: accept the `4ce6bf8` side (`_snapshot_selection` and `_require_current_selection`), NOT `HEAD`.
   - In `_snapshot_selection`: replace unbounded `json.loads(document.searchable_text)` with `loads_bounded(document.searchable_text, max_depth=MAX_STORED_JSON_DEPTH)`.
   - In `_load_auto_bundle`: ensure `KnowledgeStoredJsonError` is caught and mapped to HTTP `500 auto_bundle_invalid`.
   - In `snapshot_authorization`: ensure `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)` is used.
5. Reconcile capability inventory in `tests/fixtures/r3_depth_inventory.json` and verify `test_closed_capability_inventory` passes with zero unexplained rows.

### What must not be repeated
- Do not run commands in this analysis phase.
- Do not resolve conflicts directly within this pre-mortem session.
- Do not select `HEAD` blindly in `knowledge_production.py:928-1021`, which would delete A2 T1 rights checks.
- Do not select `4ce6bf8` blindly in `embedding_server.py:364-397` or `knowledge_api.py:1697`, which would re-introduce unbounded request parsing.
- Do not omit the ten-field DV2 identity binding or allow legacy index identity fallbacks.
