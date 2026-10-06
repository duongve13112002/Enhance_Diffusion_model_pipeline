# R3-A2: knowledge-service automatic retrieval, threshold and multi-keyword bundle

## Task brief

- **Task name:** R3-A2. **Role:** Developer and AI Engineer.
- **Assignment:** Claude Code, Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`. Tier 3, attempt 1, Claude-only mode (Codex is unavailable until 2026-10-10).
- **Difficulty and effort:** hard, high-risk (authorization, evidence binding). Effort xhigh, because a scope or binding mistake lets an unapproved or foreign reference reach an editor.
- **Skills:** `config-audit`, `handoff-report`.
- **Branch and worktree:** `r3-retrieval-a2-20261006` at `.tmp/worktrees/r3-retrieval-a2`, base `b442c24`. A1 works on a separate branch and worktree; do not touch it.
- **User decisions:** 155, 156 and 157 (2026-10-06). Design: [R3_AUTO_RETRIEVAL_DESIGN.md](R3_AUTO_RETRIEVAL_DESIGN.md), sections 1, 3.1-3.3, 4 and 8. Code map: [R3_AUTO_RETRIEVAL_CODEMAP.md](R3_AUTO_RETRIEVAL_CODEMAP.md). Pre-mortem: [R3_AUTO_RETRIEVAL_PREMORTEM.md](R3_AUTO_RETRIEVAL_PREMORTEM.md), Gemini job `premortem-r3-retrieval-1006`, 0 denied actions.
- **Objective:** the knowledge service offers one versioned, service-identity route. In a single transaction pinned to one snapshot, it:
  - retrieves for several reference keywords, with a raw-cosine threshold and per-keyword top-k;
  - freezes one multi-keyword bundle in which every keyword is resolved (`matched` or `no_match_above_threshold`);
  - serves the bundle and its reference blobs, bound by sha256, to that identity only.

  The correction side (A3) consumes it later. A2 does not change correction code beyond the shared contract models it needs.
- **Current status:** PLANNING.
- **What was already done:** design, code map, pre-mortem, and PM triage (below).
- **Research notes:**
  - N058, prompting.
  - N059, calibration and evaluation. It is uncommitted on branch `r3-auto-retrieval-20261006`; read it at `.tmp/worktrees/r3-auto-retrieval/docs/note/N059-retrieval-calibration-and-evaluation.md`. It is read-only for you.

  N059 already answers research question 1 for the embedding card (last-token pooling, L2 normalization, query instruction format). Cite it, and verify only the code side.

### Research required before code (the research gate, AGENTS.md section 3)

Record the answers in a `Research evidence` table before the first code change.

1. **Embeddings and scoring.** How the current code computes and stores dense vectors and the fused score (`reference_retrieval.py`, `knowledge_index.py`, `knowledge_production.py`), and whether vectors are L2-normalized, so raw cosine equals the dot product. Check the Qwen3-Embedding-0.6B model card for normalization and the query instruction (cite N059 if it covers this).
2. **Authentication.** The existing authentication and identity model in `knowledge_api.py` and `knowledge_server.py`: the curator identity dependency, the trusted-gateway and production-service seams, and how a scoped service identity can be added without weakening curator routes. Also the project's existing outbound HTTPS and service-key pattern (`outbound_tls.py`, `secrets.py`, and how other services check keys).
3. **Snapshot and idempotency.** Snapshot activation and locking (`knowledge_production.py`, around 569-579) and the existing idempotency-key machinery (`knowledge_api.py`, around 1499-1506).
4. **Blobs.** Blob storage layout, the existing image decode limits (`knowledge_import.py`), and Pillow format detection at the installed version.
5. **Unicode.** Python `unicodedata` NFC behaviour and the existing project normalizers (search for NFC usage in `src/`), so one helper is reused rather than a new one invented.

### Required behaviour (design plus PM triage of the pre-mortem; binding)

1. **Text ingress normalization** (ATK-UNI-01, 05 and 06; class fix).
   - Keyword text and facet values are normalized at the knowledge API boundary: NFC, removal of Unicode `Cf`/`Cc` characters, all `Zs` whitespace mapped to one ASCII space and collapsed, and locale-independent casefold.
   - The same normalization is applied to the indexed facet values and the FTS query. Reuse an existing project helper if one exists.
   - Vietnamese tone-placement variants (ATK-UNI-04, "Hòa" vs "Hoà") and homoglyphs (ATK-UNI-02): record them as residuals with a pinning test. Do not invent a transliteration table. A mixed-script keyword is refused with a precise code rather than silently queried.
2. **Threshold and top-k.**
   - Expose the raw cosine per candidate. Add `min_dense_cosine` (required) and `per_keyword_max_references` (k) to the validated settings and every knowledge profile.
   - There is no fused-score threshold. N059 (section on fusion) shows that any lexical hit scores at least 0.725 fused even at cosine 0, so a fused-score threshold cannot separate matches; gate on raw cosine only.
   - A candidate must pass all of the gates and have raw cosine ≥ `min_dense_cosine`.
   - Rank by the fused score, with ties broken by raw cosine, then record id. Keep at most k per keyword.
   - The thresholds are service-side profile values only; client-supplied threshold fields are refused (ATK-ID-03).
   - A `threshold_set_digest` is bound into the bundle. It is sha256 over:
     - the canonical threshold values;
     - the embedding model id and revision, dimensions and query-instruction hash;
     - a `record_text_form` identifier for how record text is built for indexing.

     The text form is kept as it is today; N059 proposes an A/B in A4. Name the current form explicitly, so a later change invalidates the calibrated threshold.
   - Until A4 calibrates, profile values are explicit and marked provisional in a comment that cites the pending calibration note.
3. **Facets** (design flaw 1 of the pre-mortem; user decision 157 Q1).
   - In the automatic route, a facet absent from the request context evaluates to PASS with an annotation of `facet_unconstrained` (recorded per candidate).
   - A facet stated in the context that contradicts the record is FAIL.
   - Any other UNKNOWN gate drops the candidate (it never becomes a job-wide NEEDS_REVIEW).
   - The curator routes keep today's semantics unchanged.
4. **Keyword multiplicity** (ATK-NEG-04). k > 1 for one keyword is allowed only when the extra candidates share the top candidate's target entity identity (additional views of the same entity). Otherwise that keyword is clamped to its top-1, and the clamp is recorded.
5. **Automatic route.** A new versioned route, `POST /knowledge-v1/auto-bundles` or similar; follow the existing naming style.
   - **Input:**
     - the job id;
     - the canonical job ledger sha256;
     - the keywords (requirement id, normalized query text, stated facets);
     - the target destination class (`local` or `cloud`).

     Only positive ENTITY requirements may appear; the service validates the shape, and A3 guarantees the source (ATK-NEG-01).
   - **Snapshot:** one snapshot is captured at the start, and every keyword runs against it (ATK-CON-01).
   - **Idempotency:** keyed by job id plus ledger hash; a repeat returns the identical bundle (ATK-CON-03).
   - **Resolution per keyword:** `matched` (ranked accepted candidates with scores, gates and annotations) or `no_match_above_threshold`. Both are resolved, so the bundle is READY. NEEDS_REVIEW is kept for real conflicts.
   - **Bundle binding:**
     - the snapshot id;
     - the embedding identity;
     - `threshold_set_digest`;
     - k;
     - the ledger hash and job id;
     - every candidate's raw cosine, fused score, gates and rights;
     - each blob's sha256, media type and dimensions.
   - **Rights validity horizon** (ATK-CON-02): candidates whose rights expire sooner than `now + min_rights_validity_seconds` are dropped and recorded. This is a configured value.
   - **Cloud:** for `cloud`, only candidates that pass `SEND_TO_CLOUD` and retention enter the projection; the others are recorded as `dropped_cloud_rights` (ATK-ID-07).
   - **Roles:** `NEGATIVE_EXAMPLE` and verification-only roles never enter an editor projection (ATK-NEG-05).
6. **Service identity** (ATK-ID-08, ATK-PRO-01). A new scoped principal, `correction_retrieval`, authorized only for:
   - the automatic route;
   - reading its own bundles;
   - reading blobs of its own bundles.

   Every curator route returns 403 to it. Keys follow the existing project secret pattern: project-local `.secrets/` file, loaded only by project Python. Off loopback, HTTPS is required.
   - **Tests** use dummy test-owned keys only, and include a 403 test for every curator route (generated from the route table, so new routes are covered).
7. **Blob read route** (ATK-PRO-02, 03, 04, 05; ATK-ID-04).
   - Blob ids are validated by an allowlist pattern, never by path.
   - Paths are resolved inside the blob root, with containment checked after resolution.
   - A blob is served only if it belongs to a bundle readable by the caller.
   - Enforced: a configured `max_blob_bytes`, a raster format allowlist (PNG, JPEG, WebP if already supported by the import path), and a decode check of the dimensions.
   - Responses carry the sha256, and the content-type comes from the validated format, not from the file name.
   - The bundle never contains filesystem paths (ATK-PRO-06).
8. **Determinism.** Selection and ordering are deterministic for identical inputs. Hypothesis properties cover:
   - ordering;
   - k and the threshold;
   - keyword resolution completeness (every input keyword resolved exactly once);
   - no candidate below the threshold or with a failed gate ever selected.

### Configuration impact

| Setting | Schema and source | Profiles |
|---|---|---|
| `knowledge.retrieval.min_dense_cosine` (required), `per_keyword_max_references` | `config.py` knowledge settings, `HybridRetrievalSettings` | dev, linux-h200, external-knowledge and services examples, every evaluation profile that enables knowledge |
| `knowledge.auto_bundle.enabled`, `max_keywords`, `max_age_seconds`, `min_rights_validity_seconds` | new validated model | same |
| service principal `correction_retrieval`: key file reference under `.secrets/`, allowed scopes | knowledge server identity settings | same (example values point to example key paths, never real keys) |
| `knowledge.blobs.max_blob_bytes`, allowed formats | knowledge settings | same |
| route version and identifiers, `threshold_set_digest` algorithm | protocol-bound constants | n/a |

Every new value needs validation, a profile entry and a non-default override or failure test.

### Acceptance criteria

1. Every ATK id in the pre-mortem that belongs to A2 (UNI-*, NEG-01 shape, NEG-04, NEG-05, ID-02, 03, 04, 06, 07, 08, CON-01, 02, 03, PRO-01..06, FAIL-07 ordering) is a row in a tracked test table: a test, or a named residual with a pinning test. ATK ids that belong to A3 are listed as "A3".
2. The Hypothesis properties above pass under the `ci` profile.
3. Curator routes and existing bundle behaviour are unchanged: existing tests pass untouched, or change only with a stated reason.
4. ruff, ruff format, flake8 and mypy pass on the CI scope. Delta tests run at most `-n 2`. 3-10 targeted mutants run, using `-o pythonpath=<tree>` with an import-origin assertion.
5. The handoff includes the Configuration audit, the literal classification, the `Research evidence` table, and the hash-scope impact list.

### Constraints and security cautions

- **Workspace and environment.**
  - Work only in this worktree; the main checkout is read-only.
  - Use the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`.
  - Run pytest with `-o pythonpath=<worktree>/src`, `--no-cov -p no:cacheprovider` and `--basetemp`; TEMP and TMP go under `<worktree>/.tmp/`.
- **Secrets.** Never open, list or print `.secrets/`. Tests use dummy keys in test-owned temp paths.
- **Forbidden actions.** No installs, network, GPU, provider calls or commits. Never run the full suite.
- **Scope.** Do not implement correction-side behaviour (A3) or prompt compilation (A1).

### Handoff

Append "Attempt 1" here. Include:
- the result;
- the checks table;
- the ATK test table;
- the Research evidence;
- the Configuration audit with literal classes;
- the hash-scope impact;
- the not_run items;
- the four labels.

### What must not be repeated

The design, code map, pre-mortem and research notes.

## Attempt 1

Claude Code, Opus 5.5 (`claude-opus-5-5`), tier 3, attempt 1, Claude-only mode.

### Research evidence (written before the first code change)

Installed versions read from the canonical `.venv` (probe run 2026-10-06): Python 3.12.10, `unicodedata` 15.0.0, SQLite 3.49.1, Pillow 12.3.0, FastAPI 0.141.1, Starlette 1.6.0, Pydantic 2.13.5, Hypothesis 6.168.3, uvicorn 0.52.4, httpx 0.28.1. Line numbers are at base `94a221a`.

| # | Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|---|
| 1a | Model card: pooling, normalization, query instruction | N059 sections 3.1 and 3.2 (raw Qwen3-Embedding-0.6B card and pinned snapshot files, accessed 2026-10-06) | summary of N059 | Last-token pooling, `2_Normalize`, cosine; queries use `Instruct: {task}\nQuery:{query}`; documents take no instruction. | documented (cited, not repeated) |
| 1b | How the code builds query text | `knowledge_production.py:200-204` (external), `qwen_embedding_backend.py:583-586` (`format_qwen_embedding_query`) | raw read | Both providers format queries with the configured instruction only when `input_kind == "query"`. The instruction is profile data (`knowledge.embedding.instruction`), so it belongs in the score identity. | source-verified |
| 1c | Are vectors L2-normalized; is raw cosine the dot product | `qwen_embedding_backend.py:304-311`; `reference_retrieval.py:717-722` | raw read | Managed vectors are L2-normalized after truncation. The retriever computes a true cosine with both norms and clamps it to [-1, 1], then maps it to `(c + 1) / 2`. Raw cosine therefore needs no normalization assumption: it is recomputed from the same formula without the mapping, so external (non-normalized) providers are covered too. | source-verified |
| 1d | Lexical and fused score | `reference_retrieval.py:45, 339-358, 526-586` | raw read | FTS5 `unicode61` tokenizer; query tokens `[^\W_]+` casefolded and OR-joined; lexical = `1 / rank` of `bm25` order, top `candidate_limit` only; fused = `(wL * lex + wD * dense) / (wL + wD)`; rank key `(-fused, record_id)`. `RetrievedReference` and `ReferenceBindingCandidate.retrieval_scores` require [0, 1], so raw cosine cannot be stored there and needs its own field. | source-verified |
| 1e | How record text is built | `knowledge_index.py:587-604` | raw read | `searchable_text` is canonical JSON of `{domain, asset, applicability, transfer, rights, evidence}`. Named `canonical_json_v1` in the threshold set. | source-verified |
| 1f | Fused threshold usefulness | N059 section 3.4 | summary | Any top lexical hit fuses to at least 0.725 at cosine 0, so the gate is raw cosine only. | computed (N059) |
| 2a | Curator identity | `knowledge_api.py:704-745` | raw read | `authenticate` calls the injected `TrustedGatewayAuthorizer` with request state and client host; `curator_identity` is a router-wide dependency on every `/knowledge-v1/*` route and raises 401 `identity_required` when no principal. `/health` and `/runtime-config.json` sit outside the router. | source-verified |
| 2b | Composition and gateway seam | `knowledge_server.py:109-210`; `service_boundary.py:93-282` | raw read | `load_inbound_security` loads one key through the project secret loader (32-character minimum, RFC 6750 `b64token` grammar, loopback-test mode needs service TLS plus key). `InboundKeyMiddleware` compares exactly one `Authorization` header with `hmac.compare_digest`, keeps `GET`/`HEAD /health` public and sets `state["gateway_actor_id"]`; `GatewayKeyActorAuthorizer` trusts only that state. `DevelopmentLoopbackAuthorizer` grants the dev actor to any loopback client, so a service request must be stopped before the app, not only by a missing actor. | source-verified |
| 2c | Key placement and listener rules | `config.py:291-401` (`_require_direct_secret_child`, `validate_service_listener`, `_validate_gateway_identity`), `config.py:5106-5181` (`validate_outbound_service_key_files`), `secrets.py:84-147` | raw read | Key files are direct `.secrets` children; a non-loopback bind requires service TLS and a key; one key file has exactly one owner across the profile (new key must join this list). Tests replace the Windows ACL probe as `test_wp12_service_boundary.py:62-73` does. | source-verified |
| 2d | Outbound HTTPS client pattern | `outbound_tls.py` (`resolve_ca_bundle`), `config.py:4507-4514` | raw read | The client side (A3) owns HTTPS and CA trust; the server side in A2 reuses the listener TLS rules unchanged. | source-verified |
| 3a | Snapshot pinning | `knowledge_production.py:567-624` | raw read | `retrieve` captures `self._active` under `_lock`, registers the task for close-time cancellation, then builds a fresh `HybridReferenceRetriever` and `activate`s the captured snapshot (model, revision, dimensions, record manifest and database digest checks). Capturing once per request pins every keyword to one snapshot. | source-verified |
| 3b | Idempotency machinery | `knowledge_api.py:1496-1515`; `knowledge_production.py:384-391, 626-688, 1408-1409` | raw read | Curator freeze: `Idempotency-Key` header, operation file `sha256(key).json` holding `request_sha256`, `bundle_id`, `actor_id`; a different request is 409 `idempotency_conflict`; `_bundle_lock` serializes freezes. Writes are atomic (`_atomic_json_write`) under pinned directory lineages. | source-verified |
| 3c | Currentness recheck | `knowledge_production.py:726-802` | raw read | Freeze rechecks the selected assets and assertions against `store.list_current`: open DRAFT conflict is 409 `open_conflict`; non-ACTIVE/non-APPROVED head, version or sha change, or a revised assertion is 409 `evidence_not_current`. Reused for the auto route. | source-verified |
| 4a | Blob layout | `knowledge_store.py:54, 1186-1311` | raw read | Content addressed: `<blob_root>/<sha[:2]>/<sha>`; publication verifies size and sha through `read_bounded_project_file`. There is no read API yet. | source-verified |
| 4b | Bounded safe read | `safe_artifact_io.py:18-150` | raw read | `read_bounded_project_file` rejects links, junctions and reparse points, checks containment after resolution, binds identity before and after the read, raises `ProjectArtifactSizeError` above the bound and `ValueError` on a sha mismatch. | source-verified |
| 4c | Image validation | `knowledge_import.py:312-361`; `config.py:124-126` | raw read | Format by magic bytes (PNG, JPEG, WebP), exact container end, Pillow `format` equality, single frame, pixel bound (`knowledge.import_limits.max_image_pixels`), `verify` then `load`, `DecompressionBombWarning` as error. WebP is already supported by the import path. | source-verified |
| 4d | Pillow detection at 12.3.0 | Pillow 12.3.0 installed; same calls as 4c | summary | `Image.open(...).format` returns `PNG`, `JPEG`, `WEBP`; `width` and `height` are available before `load`. | source-verified (used by existing tests) |
| 5a | NFC and categories at `unicodedata` 15.0.0 | probe `.tmp/a2-scratch/unicode_probe.py` | raw output | ZWSP, ZWJ, BOM, soft hyphen are `Cf`; NBSP and U+3000 are `Zs`; tab and newline are `Cc` and `isspace`; U+2028 is `Zl` and `isspace`. NFC keeps "Hoà" and "Hòa" distinct (UNI-04 residual). Fullwidth letters survive NFC (NFKC would fold them). | experiment |
| 5b | FTS5 `unicode61` folding | same probe, SQLite 3.49.1 | raw output | Default `remove_diacritics=1` folds single-diacritic letters ("hoà" and "hòa" both match "Hòa") but not two-diacritic letters ("ho" does not match "Hồ"). | experiment |
| 5c | Existing project normalizers | `observation_audit.py:1726-2593`, `reviewed_ledger.py:512-513` (search for `unicodedata.normalize` in `src/`) | raw read | Only NFKC plus casefold helpers exist, private to correction-side modules (A3 territory, evidence-hashed) and with different semantics (NFKC, apostrophe folding). There is no NFC helper to reuse, so one new knowledge-side helper is added. | source-verified |

### Refined configuration impact (before code)

All new values live in one new required section, `knowledge.auto_bundle`, validated by `KnowledgeAutoBundleSettings` in `config.py`, assembled into `KnowledgeRuntimeSettings.auto_bundle`, and declared in all 14 knowledge profiles.

| Setting | Validation | Profiles |
|---|---|---|
| `enabled` | strict bool; true requires index, retrieval and bundles enabled and a service key | all 14, `false` (decision D8) |
| `min_dense_cosine` | finite, -1 to 1, required | all 14; provisional value with a comment citing the pending A4 calibration (N059 section 8) |
| `per_keyword_max_references` | 1 to 16, at most `knowledge.index.candidate_limit` | all 14 |
| `max_keywords` | 1 to 256, at most `knowledge.embedding.max_batch_inputs`; `max_keywords * index.max_query_characters` at most `embedding.max_total_characters` | all 14 |
| `max_age_seconds` | 1 to 31 536 000 | all 14 |
| `min_rights_validity_seconds` | 0 to 31 536 000 | all 14 |
| `service_principal.api_key_file` | direct `.secrets` child; required when enabled, null when disabled; must differ from every other key file (`validate_outbound_service_key_files`) | all 14 (null) |
| `service_principal.scopes` | non-empty unique subset of the three protocol scopes | all 14 |
| `blobs.max_blob_bytes` | 1 to 268 435 456, at most `knowledge.api.max_response_bytes` | all 14 |
| `blobs.allowed_media_types` | non-empty unique subset of PNG, JPEG, WebP | all 14 |

Reused existing settings (no new field): `knowledge.import_limits.max_image_pixels` (decode bound), `knowledge.bundle.cloud_projection_enabled` and `require_cloud_retention_permission` (cloud rule), `knowledge.api.public_request_timeout_ms` (request deadline), `knowledge.index.candidate_limit` (evaluation window). Protocol-bound: route paths, scope names, principal id, contract versions, `record_text_form` and query-normalization ids, digest algorithm (sha256 over canonical JSON).

### Design decisions and deviations (PM decision pending review)

- **D1 Config placement.** The brief names `knowledge.retrieval.*` and `knowledge.blobs.*`. There is no `knowledge.retrieval` section (the top-level `retrieval` section is the legacy semantic index), and only the automatic route uses these values, so they live in `knowledge.auto_bundle` (with `blobs` nested). Curator retrieval settings are untouched.
- **D2 Idempotency key.** Literal brief reading: the key is `(job_id, ledger_sha256)`. A repeat with the identical request returns the stored bundle; the same key with any other content (for example another destination) is 409 `idempotency_conflict`. A3 needs a new job id for a second destination, or the PM widens the key.
- **D3 Target identity and domain.** The request has no target entity or domain, so the auto route records `TARGET_IDENTITY_MATCH` as PASS with the annotations `target_identity_unconstrained` and `domain_unconstrained` (decision 157 Q1, extended). The VLM identity judgement in A3 remains the identity gate.
- **D4 Facet names.** Stated facet names must be in the existing gate vocabulary (`jurisdiction`, `locale`, `organization`, `branch_or_unit`, `role`, `role_or_duty`, `rank`, `version`, `valid_time`, `depiction_time`, `season`, `season_or_climate`). An unknown name is refused (422 `facet_name_unsupported`) rather than ignored, because an unenforceable stated constraint must not pass silently.
- **D5 Whitespace.** Every `str.isspace()` character (Zs plus Zl, Zp and whitespace `Cc` such as tab and newline) maps to one ASCII space before other `Cc`/`Cf` characters are removed, so a newline never joins two words. Zero-width `Cf` characters are removed as the brief says, which joins the words around them (residual, pinned).
- **D6 Multiplicity.** Literal reading of ATK-NEG-04: take the top-k accepted candidates of a keyword; if any extra candidate has an identity key different from the top candidate, keep only the top-1 and record the clamp. Identity key = the record's assertion subjects other than the asset itself, or the asset id when there are none.
- **D7 Fail closed on stale evidence or bad blobs.** A selected candidate whose evidence is no longer current, or whose blob is missing, oversized, not an allowed raster or has the wrong sha, fails the whole request with 409; it is never silently dropped, because the active snapshot no longer matches the store.
- **D8 Profiles ship disabled.** Enabling needs a new key file, and the B3 launcher (`b3_cluster_smoke.py`, outside scope) provisions only the listener key, so every checked-in profile sets `enabled: false` with all values declared. Tests enable it through overrides.
- **D9 Roles in k.** Selection counts every accepted role toward k; projections filter afterwards (editor projection: `EDITOR_INPUT_ROLES`, `USE_AS_EDITOR_INPUT` granted, deduplicated by blob sha). A keyword can therefore be `matched` with an empty editor projection; the verifier projection keeps every entry.

Decisions taken during implementation (all PM decision pending review):

- **D7 (revised).** A selected candidate whose blob exceeds `blobs.max_blob_bytes` is dropped and recorded as `dropped_blob_too_large`: the bound is a serving policy, not evidence corruption. A missing blob, a sha mismatch, a non-raster or a media type that differs from the asset record still fails the whole request with 409 `blob_integrity_failed`. Stale evidence stays 409 `evidence_not_current` or `open_conflict`.
- **D10 Requested transfers.** An editor-capable entry (editor role and `USE_AS_EDITOR_INPUT` granted) requests exactly the transfers its own transfer policy allows, plus the editor right. Any other entry requests no transfer and needs only `INDEX_TEXT`.
- **D11 Request digest.** `request_sha256` is computed over the normalized request (normalized keywords, sorted facets, destination, job id, ledger hash, principal). An NFD or whitespace variant of the same request is therefore the same request.
- **D12 Blob currentness.** The blob route rechecks the asset head (ACTIVE, APPROVED, same version and sha) on every read. A withdrawn or revised asset stops serving before the bundle expires (409 `evidence_not_current`).
- **D13 Lifecycle.** Auto-bundle directories are created only when the route is enabled; a disabled service keeps today's on-disk layout and returns 503 `auto_bundles_disabled`.
- **D14 Embedding identity.** A query embedding whose model, revision or dimensions differ from the active snapshot is 409 `embedding_identity_mismatch` (ATK-ID-02); it is never compared.
- **D15 Key separation and ordering.** The service key must differ from the curator key (`hmac.compare_digest` at composition) and from every other key file in the profile. The identity middleware is the outermost layer, so a service-key request never reaches the curator authorizer, including the development loopback authorizer.
- **D16 Enable prerequisites.** `enabled: true` requires `knowledge.enabled` and the index, retrieval and bundle APIs.
- **D17 Cloud rule.** The cloud check reuses the existing rule: `SEND_TO_CLOUD` granted, plus `cloud_retention_allowed is True` when `bundle.require_cloud_retention_permission` is set. A cloud request while `bundle.cloud_projection_enabled` is false is 422 `cloud_projection_disabled`.
- **D18 k against the candidate limit.** The check `per_keyword_max_references <= index.candidate_limit` cannot fail under today's field bounds (k <= 16, candidate limit >= 20). It is kept as a defensive cross-check and tested directly.
- **D19 Disabled-route cross-checks.** The cross-component checks (k, keyword batch, character budget, blob bound, prerequisites) run only when the route is enabled. Applying them to a disabled route broke two existing tests whose profiles lower `embedding.max_batch_inputs` below the default `max_keywords`.
- **D20 Canonical wire bytes.** The two bundle routes serve `canonical_json_bytes(bundle)` (sorted keys and sorted set members), the encoding the `bundle_sha256` is computed with. Pydantic's JSON mode emitted frozenset members in hash-seed order, so one bundle had different bytes per process (finding F4).
- **Note for A3.** The idempotency key is (principal, job id, ledger hash). An expired bundle is still returned on replay, and its blob route then answers 410 `bundle_expired`, so A3 needs a new job id to refreeze after expiry.

### Result

Implemented. `POST /knowledge-v1/auto-bundles` and the two read routes work end to end against the concrete production service, including selection, gating, idempotency, snapshot pinning, canonical serving, scoped identity and blob serving. They are covered by 180 new CPU tests (179 pass; 1 symlink test is skipped on this host). All A2 ATK ids are tracked below. The route ships disabled in every profile (D8).

Files:
- **New:** `src/image_correction/knowledge_auto_bundles.py` (contract models, normalizer, selection, bundle validation) and `src/image_correction/knowledge_service_identity.py` (scoped service-identity middleware).
- **Changed source:** `config.py`, `knowledge_api.py`, `knowledge_import.py`, `knowledge_production.py`, `knowledge_runtime.py`, `knowledge_server.py`, `knowledge_store.py` and `reference_retrieval.py`; the hash-scope tuples in four modules (see below); and the 14 knowledge profiles.
- **New tests:** `tests/unit/test_knowledge_auto_bundles.py`, `test_knowledge_auto_bundle_service.py` and `test_knowledge_auto_bundle_inputs.py`. No existing test file was changed.

### Checks

All runs use the canonical `.venv` with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`, plus `-o pythonpath=<worktree>/src --no-cov -p no:cacheprovider --basetemp=<worktree>/.tmp/...`. The import origin was asserted as the worktree before each run. Every result here is `unit` or `mock_contract`, using labelled doubles.

| Check | Result |
|---|---|
| `test_knowledge_auto_bundles.py` (Hypothesis `ci` profile) | 64 passed |
| `test_knowledge_auto_bundle_service.py` | 50 passed |
| `test_knowledge_auto_bundle_inputs.py` | 65 passed, 1 skipped (symlink creation needs a privilege on this host) |
| Properties under `--hypothesis-profile=explore` (`-k property`, 5 properties) | 5 passed (a run before the final PRO-05 test additions, which touch no property) |
| Hash-seed sweep: service file under `PYTHONHASHSEED` 2, 5 and 6 | 47 passed each (after the F4 fix; the 3 later tests were not in this sweep) |
| Delta 1 (all `test_knowledge*`, `test_reference_retrieval`, `test_reference_bundles`, `test_embedding_server`), `-n 2` | 531 passed, 7 skipped, 2 failed. Both failures were my regression F3, now fixed. |
| Delta 3, after the F3 and F4 fixes (Delta 1 set plus `test_config_r1_edges`, `test_wp12_service_profiles`, `test_evidence_hash_scopes`), `-n 2` | 702 passed, 7 skipped |
| Delta 2 (`test_config`, `test_config_preservation`, `test_config_r1_edges`, `test_wp12_service_boundary`, `test_wp12_service_profiles`, `test_loopback_*` (3), `test_evidence_hash_scopes`, `test_b3_correction_setup`, `test_b3_cluster_smoke`, `test_b3_wire_ownership`, `test_b3_response_boundary`, `test_b3_wire_lifecycle`, `test_b3_tls_qualifier`, `test_missing_object_placement`, `test_cli`, `test_images_edit_served_evidence`, `test_qwen21_qualification`, `test_gemini_reference_smoke`, `test_flux2_private_http`, `test_editor_route_profiles`), `-n 2` | 5472 passed, 8 skipped, 2 failed. Both failures are environmental: `test_cli::test_doctor_reports_project_environment_without_checking_secret_values` and `test_flux2_private_http::test_windows_venv_launcher_and_real_child_share_the_owned_job` raise `ProjectPathError` because this worktree has no `.venv` of its own. This run predates the F3, F4 and test edits; the affected areas reran in Delta 3 and the final runs. |
| Final: new files plus `test_knowledge_api` and `test_knowledge_server`, `-n 2` | 273 passed, 1 skipped (before the last 3 tests were added; those reran in the per-file counts above) |
| `python -m flake8 src tests` | exit 0 |
| `python -m ruff check src tests scripts` | all checks passed |
| `python -m ruff format --check src tests scripts` | 450 files already formatted |
| `python -m mypy` (CI configuration, `MYPY_CACHE_DIR` under `.tmp`) | no issues in 174 source files |
| LF, BOM and final-newline check on the 32 changed or new files | all LF, no BOM |
| Targeted mutants (11, plus an unchanged control), copied `src/` trees with an in-session import-origin plugin; report `.tmp/a2-reports/mutants.json` | 11 of 11 killed, control survived (table below) |

| Mutant | Target | Killing test |
|---|---|---|
| M01 threshold `>=` to `>` | `knowledge_auto_bundles.py` pool filter | `test_no_candidate_at_threshold_resolves_without_match` |
| M02 clamp identity `!=` to `==` | multiplicity clamp | `test_multiplicity_keeps_same_identity_views_neg_04` |
| M03 cloud retention ignored | `_may_send_to_cloud` | `test_cloud_destination_requires_cloud_rights_id_07[granted-None-True-False]` |
| M04 duplicate `Authorization`, last value wins | identity middleware | `test_identity_middleware_routes_only_the_exact_service_key` |
| M05 curator marker check removed | `authenticate` in `knowledge_api.py` | `test_every_curator_route_refuses_the_service_identity_id_08` |
| M06 route scope check removed | `_require_service_scope` | `test_auto_routes_require_the_marked_principal_and_scope[correction_retrieval-scopes3]` |
| M07 blob expiry `>=` to `>` | `read_auto_bundle_blob` | `test_blob_route_rechecks_expiry_bounds_integrity_and_currentness` |
| M08 blob membership removed | `read_auto_bundle_blob` | `test_blob_route_refuses_foreign_unlisted_and_malformed_ids_pro_02_id_04` |
| M09 shared-key check inverted | `_service_authorization` | `test_composition_refuses_a_shared_missing_or_unused_service_key` |
| M10 decoder catch narrowed back | `_validate_image` | `test_corrupted_rasters_fail_only_with_the_import_error_property` |
| M11 disabled-route early return removed | `_validate_auto_bundle_limits` | `test_disabled_route_skips_the_cross_component_checks` |

### Findings fixed during this attempt (class, root cause, sibling sweep)

- **F1 (P1 class): route dependency resolution.** `Annotated[str, Depends(local_function)]` under `from __future__ import annotations` is resolved by FastAPI 0.141 against module globals only. An unresolved local name silently became a required query parameter, so every auto route answered 422.
  - Fix: default-value `Depends(...)` for the three local scope dependencies, with a comment.
  - Sweep: every `Depends` on the new routes. The existing curator routes use module-level names or default values.
  - Every new route is now exercised through an HTTP client.
- **F2 (P2 class): incomplete exception allowlist at an untrusted decoder.** `_validate_image` caught only `OSError`, `ValueError` and the decompression-bomb types. Pillow 12.3 raises `SyntaxError` on a bad PNG chunk CRC during `verify()`, found by the byte-flip property at `position=41, flip=1`.
  - The exception escaped as a 500 on the curator import path, in the freeze verifier and on the blob route. The exception list was pre-existing at base.
  - Fix: any decoder exception becomes `KnowledgeImportError` (fail closed).
  - Sweep: the property ran 2 000 explore examples over every byte position; M10 proves the test kills a narrowed catch.
- **F3 (regression, mine): cross-checks on a disabled route.** The route's cross-checks rejected existing profiles and test payloads that lower `embedding.max_batch_inputs`. Fix D19, with `test_disabled_route_skips_the_cross_component_checks`.
- **F4 (P2 class): non-canonical wire serialization.** Pydantic JSON mode emits frozenset fields (`granted_actions`, `allowed_transfers`, `requested_transfers`, `required_rights_actions`, `prohibited_transfers`) in hash-seed order. One bundle therefore had different bytes in different processes, and a create and a later read differed for some seeds. The unchanged control mutant exposed it as a seed-dependent failure.
  - Fix D20, with byte-equality and sorted-set assertions.
  - Sweep: `bundle_sha256`, `threshold_set_digest` and `request_sha256` already use `canonical_json_bytes`, which sorts sets, so binding was never affected. The stored bundle file is read back through the model.
  - **Pre-existing, out of scope:** the curator `/knowledge-v1/bundles` routes still emit Pydantic JSON with seed-ordered sets from the shared `references.py` models. I recommend a separate task.
- **F5 (test-table defect): PRO test ids mislabelled.** Two test names used the wrong PRO ids against the pre-mortem.
  - Renamed `..._pro_03` (oversized) and `..._pro_04` (non-raster or polyglot).
  - Added `test_separator_identifiers_are_refused_pro_05`, which covers backslash and slash separators in job, requirement, bundle and blob ids at the model, service and route layers.

### ATK test table

| ATK id | Owner | Tests, or residual and its pinning test |
|---|---|---|
| UNI-01 NFD versus NFC | A2 | `test_nfd_and_nfc_spellings_normalize_identically_uni_01`, `test_normalization_is_a_stable_fixpoint_property`, `test_auto_freeze_is_idempotent_per_principal_job_and_ledger_con_03` (an NFD plus U+3000 replay returns the same bundle) |
| UNI-02 homoglyph | A2 | Mixed-script keyword or facet refused: `test_mixed_script_keyword_is_refused_uni_02`, `test_request_normalization_refusals`. **Residual:** a single-script look-alike is a different string with no transliteration, pinned by `test_single_script_homoglyph_is_a_residual_uni_02`. Script-family edges (fullwidth, micro sign, Han/kana/Hangul, unnamed scripts) pinned by `test_script_family_edges_are_pinned`. |
| UNI-03 plurals | A2 | **Residual** (no stemming): `test_plural_and_tone_placement_are_residuals_uni_03_uni_04` |
| UNI-04 tone placement | A2 | **Residual** (NFC keeps "Hòa" and "Hoà" distinct): same test |
| UNI-05 zero-width and NBSP | A2 | `test_whitespace_and_format_characters_uni_05`. **Residual:** ZWSP joins the words around it, pinned by `test_zero_width_space_joins_words_residual_uni_05`. |
| UNI-06 casefold, Turkish I | A2 | `test_caseless_folding_is_locale_independent_uni_06` |
| NEG-01 shape | A2 (shape); A3 (source) | `test_only_positive_entity_keywords_are_accepted_neg_01`, `test_service_scopes_limit_routes_and_shape_is_validated_neg_01_id_03` |
| NEG-02, NEG-03, NEG-06 | A3 | n/a |
| NEG-04 multiplicity | A2 | `test_multiplicity_keeps_same_identity_views_neg_04`, `test_multiplicity_clamps_distinct_identities_to_top_1_neg_04`, `test_identity_key_falls_back_to_the_asset`, `test_selection_invariants_property` (clamp oracle) |
| NEG-05 roles | A2 | `test_negative_and_verification_roles_never_reach_the_editor_neg_05`, `test_editor_projection_deduplicates_blobs_per_keyword`, `test_bundle_rejects_entries_that_break_the_selection_invariants` |
| ID-01 ledger hash | A3 (A2 binds the hash) | n/a in A2 beyond binding; see CON-03 |
| ID-02 embedding drift | A2 | `test_auto_freeze_refuses_another_embedding_identity_id_02`, `test_bundle_round_trips_and_binds_its_threshold_set_id_03` |
| ID-03 threshold tampering | A2 | `test_client_threshold_fields_are_refused_id_03`, `test_bundle_round_trips_and_binds_its_threshold_set_id_03`, `test_stored_bundle_tampering_and_lost_bundle_fail_closed`, `test_service_scopes_limit_routes_and_shape_is_validated_neg_01_id_03` |
| ID-04 blob tampering | A2 (server); A3 (client verify) | `test_blob_route_serves_member_blobs_with_bound_headers` (sha256 header), `test_blob_route_refuses_foreign_unlisted_and_malformed_ids_pro_02_id_04`, `test_blob_route_rechecks_expiry_bounds_integrity_and_currentness`, `test_read_blob_refuses_changed_content_without_poisoning_the_store` |
| ID-05, ID-09 | A3 | n/a |
| ID-06 draft or withdrawn race | A2 | `test_auto_freeze_refuses_evidence_that_is_no_longer_current_id_06`, blob-route withdrawal recheck in `test_blob_route_rechecks_expiry_bounds_integrity_and_currentness` |
| ID-07 cloud leak | A2 | `test_cloud_destination_requires_cloud_rights_id_07` (rights and retention matrix), `test_cloud_destination_is_gated_by_profile_and_rights_id_07` |
| ID-08 privilege escalation | A2 | `test_every_curator_route_refuses_the_service_identity_id_08` (route table walked recursively and cross-checked against OpenAPI; middleware layer and `authenticate` layer), `test_auto_routes_require_the_marked_principal_and_scope`, `test_identity_middleware_routes_only_the_exact_service_key`, `test_composed_listener_separates_service_and_curator_keys`, `test_composition_refuses_a_shared_missing_or_unused_service_key`; mutants M04, M05, M06 and M09 |
| CON-01 snapshot switch | A2 | `test_auto_freeze_keeps_the_snapshot_captured_at_admission_con_01`, `test_auto_freeze_resolves_every_keyword_against_one_snapshot` |
| CON-02 rights expiry | A2 | `test_rights_expiring_inside_the_horizon_are_dropped_con_02`, `test_bundle_expires_at_the_earliest_rights_expiry`, 410 after expiry in the blob recheck test |
| CON-03 retry and race | A2 | `test_auto_freeze_is_idempotent_per_principal_job_and_ledger_con_03`, `test_concurrent_identical_freezes_share_one_bundle_and_jobs_overlap`, byte-identical replay in `test_blob_route_serves_member_blobs_with_bound_headers` |
| CON-04, CON-05 | A3 | n/a |
| PRO-01 plaintext key | A2 (server); A3 (client HTTPS) | The service key rides the existing listener rules (non-loopback needs service TLS plus a key, covered by the unchanged `test_wp12_service_boundary` tests). Key placement and sharing: `test_enabled_route_configuration_fails_closed`, `test_disabled_route_cannot_claim_a_service_key`, `test_composition_refuses_a_shared_missing_or_unused_service_key`. The client-side `https://` refusal belongs to A3. |
| PRO-02 path traversal | A2 | `test_blob_route_refuses_foreign_unlisted_and_malformed_ids_pro_02_id_04`, `test_read_blob_accepts_only_a_lowercase_sha256`, `test_service_routes_admit_no_traversal_property`, `test_required_service_scope_is_an_exact_allowlist`, `test_read_blob_refuses_a_link_in_place_of_the_blob` (skipped on this host) |
| PRO-03 oversized blob | A2 (server); A3 (streaming client) | `test_oversized_blob_is_dropped_at_freeze_pro_03`, `test_read_blob_returns_verified_bytes_within_the_bound`, `test_read_blob_requires_a_positive_integer_bound`, current-bound recheck in the blob recheck test |
| PRO-04 polyglot or content type | A2 | `test_selected_blob_that_is_not_its_raster_fails_closed_pro_04` (svg, jpeg_as_png, missing, gif), `test_non_rasters_polyglots_and_truncations_are_refused`, `test_allowed_rasters_decode_with_their_container_type`, `test_corrupted_rasters_fail_only_with_the_import_error_property` |
| PRO-05 separators | A2 | `test_separator_identifiers_are_refused_pro_05` (backslash and slash), the backslash cases in `test_read_blob_accepts_only_a_lowercase_sha256` |
| PRO-06 no paths | A2 | `test_bundle_has_no_filesystem_paths_pro_06`, path assertions in `test_blob_route_serves_member_blobs_with_bound_headers` |
| FAIL-07 ordering | A2 | `test_ties_break_by_raw_cosine_then_record_id_fail_07`, `test_selection_invariants_property` (shuffle invariance) |
| FAIL-01 to FAIL-06 | A3 | n/a |

Required properties:
- `test_selection_invariants_property` covers ordering, k, the threshold, and no below-threshold or failed-gate selection.
- `test_every_keyword_resolves_exactly_once_property` covers completeness.
- Extra properties: `test_normalization_is_a_stable_fixpoint_property`, `test_service_routes_admit_no_traversal_property` and `test_corrupted_rasters_fail_only_with_the_import_error_property`.

Normalization scope: indexed facet values are normalized at comparison time with the same helper (`_comparable_value`), and the FTS query is the normalized keyword. Record `searchable_text` is indexed unchanged (`record_text_form = canonical_json_v1`), because the brief keeps the text form for the A4 A/B.

### Configuration audit

| Operational value | Configuration path | Validation | Profiles | Non-default override or failure test | Literal class |
|---|---|---|---|---|---|
| Route switch | `knowledge.auto_bundle.enabled` | `StrictBool`; true needs a key file and enabled index, retrieval and bundles (D16) | all 14: `false` | `test_dev_profile_values_and_a_full_override`, `test_auto_route_is_disabled_by_default_and_keeps_the_layout`, `test_disabled_route_leaves_the_listener_unchanged`, failure table in `test_enabled_route_configuration_fails_closed` | configurable |
| Raw-cosine threshold | `knowledge.auto_bundle.min_dense_cosine` | `StrictFloat`, finite, -1 to 1; bound into `threshold_set_digest` | all 14: 0.75, provisional (comment cites A4 and N059 section 8) | Service profile 0.5 observed in `test_auto_freeze_resolves_every_keyword_against_one_snapshot`; `test_threshold_gates_raw_cosine_only_not_the_fused_score`; failures 1.5, -1.5, NaN | configurable |
| Per-keyword k | `knowledge.auto_bundle.per_keyword_max_references` | `StrictInt` 1 to 16; at most `index.candidate_limit` | 13 profiles: 2; linux-h200: 3 | Service profile 3 (threshold-set assertion in the first service test); failures 0, 17, "2"; `test_per_keyword_k_is_bounded_by_the_index_candidate_limit`; property | configurable |
| Keyword cap | `knowledge.auto_bundle.max_keywords` | `StrictInt` 1 to 256; at most `embedding.max_batch_inputs`; times `index.max_query_characters` at most `embedding.max_total_characters` | all 14: 8 | `test_configured_keyword_limit_is_enforced_before_embedding` (4 enforced, no embed call); failures 33 and the character budget | configurable |
| Bundle lifetime | `knowledge.auto_bundle.max_age_seconds` | `StrictInt` 1 to 31 536 000; expiry = min(frozen + max_age, earliest rights expiry) | 13: 3600; h200: 7200 | Service profile 600 (`bundle.expires_at == NOW + 600 s`); `test_bundle_expires_at_the_earliest_rights_expiry`; failure 0 | configurable |
| Rights horizon | `knowledge.auto_bundle.min_rights_validity_seconds` | `StrictInt` 0 to 31 536 000 | 13: 3600; h200: 7200 | Service profile 60; `test_rights_expiring_inside_the_horizon_are_dropped_con_02`; failure -1 | configurable |
| Service key file | `knowledge.auto_bundle.service_principal.api_key_file` | Direct `.secrets` child; required when enabled, null when disabled; one owner across the profile; must differ from the curator key | all 14: null | Failure table (nested, outside `.secrets`, absolute, shared with `inbound_api_key_file`); `test_disabled_route_cannot_claim_a_service_key`; composition tests with test-owned dummy keys | configurable |
| Service scopes | `knowledge.auto_bundle.service_principal.scopes` | Non-empty unique subset of the 3 protocol scopes | all 14: all 3 | `test_service_scopes_limit_routes_and_shape_is_validated_neg_01_id_03` (read-only scope); override to `["auto_bundles:read"]` in the full-override test; failures empty, duplicate, unknown | configurable |
| Blob byte bound | `knowledge.auto_bundle.blobs.max_blob_bytes` | `StrictInt` 1 to 268 435 456; at most `api.max_response_bytes` | all 14: 16 777 216 | Service profile 4096; `test_oversized_blob_is_dropped_at_freeze_pro_03`; current-bound recheck; failures 0 and 67 108 865 | configurable |
| Raster allowlist | `knowledge.auto_bundle.blobs.allowed_media_types` | Non-empty unique subset of PNG, JPEG and WebP | all 14: all 3 | Service profile png only; `test_role_strength_conflict_and_media_type_drop`; current-bounds recheck (jpeg-only); failures empty, gif, duplicate | configurable |
| Decode pixel bound (reused) | `knowledge.import_limits.max_image_pixels` | existing | existing | `test_allowed_rasters_decode_with_their_container_type` (12 passes, 11 fails) | configurable |
| Cloud projection (reused) | `knowledge.bundle.cloud_projection_enabled`, `require_cloud_retention_permission` | existing | existing | `test_cloud_destination_is_gated_by_profile_and_rights_id_07` (422 when disabled), `test_cloud_destination_requires_cloud_rights_id_07` | configurable |
| Freeze deadline (reused) | `knowledge.api.public_request_timeout_ms` | existing (minimum 100) | existing | `test_auto_freeze_deadline_is_the_public_request_timeout` (100 ms, 504) | configurable |
| Evaluation window (reused) | `knowledge.index.candidate_limit` | existing | existing | `test_candidate_window_bounds_evaluation` | configurable |
| Score identity (reused) | retrieval fusion weights, embedding model, revision, dimensions, query instruction | existing; bound into `threshold_set_digest` | existing | `test_bundle_round_trips_and_binds_its_threshold_set_id_03`, `test_auto_freeze_refuses_another_embedding_identity_id_02` | configurable |
| Concurrency and lifecycle | no new setting: per-operation-key lock, independent jobs overlap, directories created only when enabled, tasks cancelled at close | n/a | n/a | `test_concurrent_identical_freezes_share_one_bundle_and_jobs_overlap` (`max_active == 2`, locks cleaned), `test_auto_route_is_disabled_by_default_and_keeps_the_layout` | protocol-bound (no user choice) |

**Retained literal classification.** Scan: added `src/` diff lines plus the two new modules. Every literal falls in one of these classes:
- **protocol-bound:**
  - HTTP statuses 403, 404, 409, 410, 422, 500, 503 and 504, and websocket close code 1008;
  - error codes and messages;
  - the route prefix `/knowledge-v1/auto-bundles`, the scope names, principal id `correction_retrieval`, `auto_reference_bundle_v1`, `auto-bundle-request-v1`, `canonical_json_v1`, and the bundle-id and blob-id patterns;
  - the facet vocabulary (the existing gate names);
  - schema and parser limits: `_MAX_QUERY_INPUT_CHARACTERS` 4096, `_MAX_FACET_VALUE_CHARACTERS` 1024, `_MAX_REQUEST_KEYWORDS` 256, `_MAX_REASON_CODES` 64, `_AUTO_BUNDLE_DROP_MAX_BYTES` 8192, `max_length` 64, 128 and 256, `candidate_window` at most 10 000, `dimensions` at most 65 536;
  - score ranges [0, 1] and [-1, 1], and the existing `(raw + 1) / 2` mapping;
  - the RIFF/WEBP offsets 0-12 and the magic bytes;
  - UTF-8 4 bytes per code point.
- **safety-bound:**
  - the configuration ceilings 268 435 456, 16, 256 and 31 536 000, and the cosine bounds (the values themselves stay configurable within them);
  - the response headers `X-Content-SHA256`, `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`;
  - the Unicode categories removed (`Cc`, `Cf`) and refused (`Cs`, `Co`, `Cn`).
- **test-only:** dummy keys and the service test profile values (0.5, 3, 4, 600, 60, 4096, png).
- **defect:** none.

### Hash-scope impact

The four full-closure evidence scopes (`flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` and `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`) gained `knowledge_auto_bundles.py` and `knowledge_service_identity.py`. `test_top_scope_equals_full_project_import_closure` passes.

Evidence-hashed modules changed:
- `config.py`, `knowledge_api.py`, `knowledge_import.py`, `knowledge_production.py`, `knowledge_runtime.py`, `knowledge_server.py`, `knowledge_store.py` and `reference_retrieval.py`;
- the four scope modules themselves;
- the two new modules.

The 14 profiles also changed, including `dev.yaml` and `linux-h200.yaml`. Every evidence manifest bound to these scopes or profiles (FLUX.2 private HTTP, Gemini reference smoke, Images Edit served evidence and Qwen-Image 2.1 qualification) will not match after integration. The PM decides requalification or rebinding at the R3 merge.

### not_run

- The full suite (forbidden in worktrees). Ubuntu CI and Windows CI dispatch.
- Symlink tests on this Windows host (privilege): `test_read_blob_refuses_a_link_in_place_of_the_blob` and the existing symlink skips.
- Live runs (real embedding model, GPU, network, real keys, an HTTPS listener). Every embedding, authorizer and production double is labelled in the tests.
- `test_cli` doctor and the FLUX.2 Windows venv-launcher test pass only where the checkout has its own `.venv`. They failed here for that environmental reason, and I did not run them elsewhere.
- Delta 2 was not rerun after the final edits (the D19 early return, D20 canonical response and test edits). The affected areas were rerun in Delta 3 and the per-file runs.
- The explore profile was not rerun after the PRO-05 additions, which touch no property.
- The A3 client-side parts of ID-04, PRO-01 and PRO-03.

### Lessons learned (for the PM to record at acceptance)

1. **FastAPI dependency resolution.** Symptom: every new route answered 422 "missing query parameter". Root cause: `Annotated[..., Depends(local)]` under postponed annotations resolves only module globals. Prevention: use default-value `Depends` for local dependencies, and exercise every new route through an HTTP client.
2. **Hash-seed-dependent JSON.** Symptom: a create and a later read of one bundle differed for some processes. Root cause: Pydantic JSON emits frozenset members in hash-seed iteration order. Prevention: serve evidence-bound JSON as `canonical_json_bytes`, and assert byte equality.
3. **Mutation harness control.** Symptom: five unrelated mutants were "killed" by the same test. Root cause: the copied tree ran in a fresh process with a new hash seed, so the bug in lesson 2 fired. Prevention: every mutant batch includes an unchanged control that must survive.
4. **Untrusted decoders.** Symptom: a corrupted PNG produced a 500. Root cause: Pillow raises `SyntaxError` (and other non-`OSError` types) on malformed input. Prevention: catch-all at the untrusted decode boundary, plus a byte-flip property.

### Current status

REVIEWING. Attempt 1 is complete and awaits the independent review (high-risk: a fresh Claude reviewer at least as strong as Opus 5.5 in Claude-only mode).

### What was already done

- The research gate, D1-D20, and the implementation of the route, the service identity, the blob route and the configuration in 14 profiles.
- 180 new tests: 179 pass and 1 symlink test is skipped on this host.
- Delta suites, lint, mypy and 11 killed mutants. The mutant report is `.tmp/a2-reports/mutants.json`.

### What the next agent must do

- **Reviewer:** check the four findings (F1-F4) and the PM-pending decisions D1-D20. In particular:
  - D2 and the A3 note: the idempotency key and refreeze after expiry;
  - D7: oversized means drop, other blob faults mean 409;
  - D8: profiles ship disabled;
  - D19 and D20.
- **PM:**
  - triage the pre-existing non-canonical JSON on the curator bundle routes (F4 sweep) as a separate task;
  - decide requalification or rebinding for the hash-scope impact;
  - record the lessons and update the docs at acceptance (README or knowledge docs, the configuration reference and `implementation-notes.md`).
- **A3:** consume `AutoReferenceBundle` through the model. Verify `bundle_sha256`, `threshold_set_digest` and the blob `X-Content-SHA256`; enforce HTTPS off loopback and a streaming byte bound on the client.

### What must not be repeated

- The research (table above) and the pre-mortem.
- Comparing bundle JSON with `.json() ==` across processes or reads; compare canonical bytes or parsed models.
- Mutation runs without the unchanged control.
- Running `test_cli` doctor or the FLUX.2 venv-launcher test in a worktree without `.venv` and reading the failure as a regression.

## PM triage of attempt 1 reviews (2026-10-07)

**Inputs.** Reviewer 1 is in `tasks/R3_A2_REVIEW_1.md` and reviewer 2 in `tasks/R3_A2_REVIEW_2.md`. Both returned the attempt with RETURN. The list below is deduplicated, and its severities are confirmed. Attempt 2 fixes the whole list in one attempt, class by class, each with a sibling sweep.

| ID | Sev | Class | Source | Required fix |
|---|---|---|---|---|
| T1 | P1 | Currency of authorization records | R1 F-1, R2 F1 | The snapshot can disagree with the store on the rights records or the transfer-policy records. Both freeze routes call the shared `_require_current_selection`, so both are affected: the auto route and the curator `/bundles` route. Each selected candidate's current rights head and transfer-policy head must be ACTIVE and APPROVED, and its payload must equal the snapshot copy. Otherwise the request returns 409 `evidence_not_current`. Expiry is evaluated against the current record and `min_rights_validity_seconds`. The bundle's claimed validity must never outlive the current rights. The blob route rechecks the rights head and the cloud right for a cloud bundle. Tests: one tracked table covering revoke, withdraw, cloud revoke, expiry inside the horizon and transfer narrowing, at freeze and on the blob route. Facets and applicability stay tolerated by design (CON-01) and are recorded as residual T1-r. |
| T2 | P2 | Script-family classification refuses valid keywords | R1 F-2 | Classify by script property, not by the first word of the Unicode name. `Lm` and the Katakana-Hiragana prolonged sound mark are neutral or joined to the adjacent script. ª and º are Latin. Letterlike symbols such as ℓ are neutral. Test cases: "コーヒー", "ビール", "1ª edición", "3º andar", "5ℓ bottle". Add a Hypothesis property: a keyword built from one script plus neutral characters is never `keyword_mixed_script`. |
| T3 | P3 | Ingress normalization leaves invisible characters | R2 F2 | Remove default-ignorable code points (combining grapheme joiner, variation selectors) and fold blank-like symbols such as the braille blank, so visually identical keywords give one request digest. This is the same normalization class as T2. Extend the property that equivalent inputs give equal digests. |
| T4 | P3 | Fixed cap overrides configuration | R1 F-3, R2 F3 | A fixed 4096-character contract cap can conflict with `index.max_query_characters`. Either cross-check at config load (refuse a setting above the contract cap) or derive the cap from the setting. Check the length after casefolding and before the embedding call. Add a non-default override test. |
| T5 | P3 | Non-finite numeric handling | R2 F4 | `_raw_cosine` must refuse non-finite vectors, norms or results (fail closed) instead of mapping NaN to 1.0. Sweep the other score paths for the same pattern. |
| T6 | P3 | Test gap | R2 F5 | Add a test that kills the "bundle outlives entry rights" mutant at `knowledge_auto_bundles.py:974`. |
| T7 | P3 | Deadline and lifecycle | R1 notes | The request deadline covers the currentness recheck and blob decoding. The read routes honour the service-closed state. Reading a bundle uses the bound frozen with it, not the current settings. |

**PM decisions on the pending items** (PM decision pending user review; the user is away):
- **D2.** The idempotency key also includes the destination (local or cloud), so a job with both routes does not get a 409. Replaying an expired bundle returns 410 `bundle_expired`; it is never served, and it does not refreeze under the same key.
- **D7.** Configured size limits are applied consistently. A blob that exceeds either the byte or the pixel bound drops only that candidate. Integrity faults (hash mismatch, decode error) fail the request with 409. A candidate that the multiplicity clamp would discard is not fetched and cannot fail the request.
- **D8, D19, D20.** Accepted.

**Not to repeat.** The research, the pre-mortem, the reviewers' probes (turn F1's scenarios into tracked tests), the author's attempt-1 mutants, and the hash-seed sweep.
