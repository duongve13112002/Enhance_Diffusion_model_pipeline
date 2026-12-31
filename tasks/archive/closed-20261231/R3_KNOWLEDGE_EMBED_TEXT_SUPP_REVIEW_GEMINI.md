> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Supplementary Review Report: R3-KNOWLEDGE-EMBED-TEXT

**Reviewer:** Supplementary Other-Family Reviewer (Gemini, effort high)  
**Task base:** Attempts 1 and 2 of `R3-KNOWLEDGE-EMBED-TEXT`, accepted on Claude reviews per decision 243 and merged  
**Risk domain:** Knowledge index evidence binding, semantic projection allowlist, and retrieval text deciding reference images for generation (R-219, R-225)  
**Files reviewed:**
- `notes/R3_KNOWLEDGE_EMBED_TEXT_TASK.md`
- `notes/stat.txt`
- `notes/delta.diff` (including embedded note `docs/note/N076-knowledge-embedding-text.md` and reviews `tasks/R3_KNOWLEDGE_EMBED_TEXT_A1_REVIEW_CLAUDE.md`, `tasks/R3_KNOWLEDGE_EMBED_TEXT_A2_REVIEW_CLAUDE.md`)
- `src/image_correction/knowledge_text_projection.py`
- `src/image_correction/knowledge_index.py`
- `src/image_correction/reference_retrieval.py`
- `src/image_correction/knowledge_production.py`
- `src/image_correction/knowledge_auto_bundles.py`
- `src/image_correction/config.py`
- `src/image_correction/knowledge_runtime.py`
- `tests/unit/test_knowledge_text_projection.py`
- `tests/unit/test_reference_retrieval.py`
- `tests/unit/test_knowledge_auto_bundles.py`
- `tests/unit/test_knowledge_auto_bundle_service.py`
- `tests/fixtures/r3_depth_inventory.json`

---

## Verdict: PASS

No P0, P1, or P2 findings were identified. All core security, isolation, binding, allowlisting, and determinism requirements hold across all reviewed paths:
1. **True allowlist:** Closed on fields, predicates (`depicts` only via `SEMANTIC_PREDICATE_FRAMES`), and facet names (the 12 gate-vocabulary facets via `SEMANTIC_FACET_NAMES`). No ID, hash, URL, licence, locator, or provenance field can enter the index text under any casing or Unicode representation.
2. **Deterministic byte stability:** Total ordering (`_fold(value), value`) over aliases eliminates hash-seed and dictionary/set iteration sensitivity. Assertion order (`assertion_id`) and facet order (`(name, value)`) are total orders.
3. **Rigorous cryptographic and runtime binding:** The chosen projection is bound into `RetrievalSnapshotDescriptor`, SQLite `metadata`, database hash, `snapshot_id`, `_PersistedSnapshot` (`knowledge-production-snapshot-v2`), and `AutoThresholdSet` (`auto-threshold-set-v3`). Activation and startup restore refuse mismatched projections and v1 manifests with actionable rebuild steps.
4. **`evidence_document` separation:** The canonical JSON authorization payload is decoupled from `searchable_text`, is strictly bounded by `max_input_characters`, is never embedded or searched, and is used exclusively by all downstream snapshot bundle readers (`snapshot_asset`, `snapshot_authorization`, `_snapshot_selection`).
5. **Configuration audit:** Required `knowledge.index.text_projection` setting without hidden defaults, declared across all 16 committed profiles (`canonical_json_v1`).

Four non-blocking P3 findings (claim wording, documentation accuracy, diagnostic text, test subprocess hygiene) are detailed below to feed follow-up refinement.

---

## Findings Table

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix | Reproduced or Reasoned | Bug Class and Siblings Checked |
|---|---|---|---|---|---|---|---|
| F-01 | P3 | `src/image_correction/knowledge_text_projection.py:13-15`, `notes/R3_KNOWLEDGE_EMBED_TEXT_TASK.md:123` | Assertion with `predicate="depicts"`, `object_or_value="https://cdn.example.org/ref.png"`, or gate facet `jurisdiction="https://example.org"` | **Observed:** Emits `Depicts: https://cdn.example.org/ref.png` or `jurisdiction: https://example.org`.<br>**Expected:** Code behaviour is intended (curator-authored free text is preserved), but docstring claims: *"Identifiers, hashes, URLs, licences... have no path into the text under any field, predicate or facet name"*. | Clarify docstring/notes: no identifier, hash, URL, licence, or provenance *field* is admitted; free text within admitted fields (`depicts`, labels, gate facets) is emitted as authored. | Reasoned (confirmed by code inspection of `knowledge_text_projection.py:111-121`) | Claim overstatement / documentation accuracy. Sibling checked: concept preferred label and aliases also preserve authored strings without regex URL stripping. |
| F-02 | P3 | `docs/knowledge-platform.md:239` | Executing operator recovery step 3: `POST /index/builds/{build_id}/activate` | **Observed:** Route definition in `knowledge_api.py:1588` enforces required header `If-Match` (`expected_etag`), returning 422 if omitted.<br>**Expected:** Documented recovery step should instruct operator to provide `If-Match: <etag from GET /index/status>`. | Update `docs/knowledge-platform.md` step 3 to include the `If-Match` header. | Reasoned (inspected `knowledge_api.py:1588` and `test_knowledge_text_projection.py:2259`) | Documentation gap in operational recovery procedure. |
| F-03 | P3 | `src/image_correction/knowledge_production.py:2280-2286` | Reading a manifest with invalid or unknown `descriptor.text_projection` (e.g. `semantic_text_v3`) | **Observed:** Pydantic `ValidationError` has `detail["loc"] == ("descriptor", "text_projection")`, raising `_SnapshotRebuildRequiredError("a version-1 manifest")`. Startup error message reports it as *"a version-1 manifest"*.<br>**Expected:** Accurately describe error as *"an unsupported or unrecognized projection"* rather than claiming the manifest is version 1. | Inspect error location; if `("descriptor", "text_projection")` failed, report the unsupported projection value or label as an incompatible manifest. | Reasoned (inspected `_read_snapshot_manifest`) | Diagnostic wording imprecision. Still fails closed safely. |
| F-04 | P3 | `tests/unit/test_knowledge_text_projection.py:2598-2610` | Running subprocess probe in `test_same_store_gives_the_same_text_and_snapshot_under_every_hash_seed` | **Observed:** Subprocess imports `_hash_seed_probe` directly via `PYTHONPATH` without asserting that `image_correction.__file__` originates within `project_root/src`.<br>**Expected:** AGENTS.md §4 requires asserting `image_correction` import origin in child process tests. | Print `image_correction.__file__` in child probe and assert in parent test that it resolves under `project_root / "src"`. | Reasoned (inspected `_hash_seed_probe` invocation) | Test hygiene / venv isolation assertion. |

---

## Detailed Coverage and Dimension Analysis

### 1. Allowlist Integrity (Fields, Predicates, Facets, and Metadata)
- **Concept labels:** `_semantic_text` (`knowledge_index.py:702-714`) extracts only `preferred_label` and `concept.labels.values()`. Mapping keys (which may contain internal IDs or arbitrary strings) are never passed to `AssertionTextFacts`.
- **Predicate restriction:** `SEMANTIC_PREDICATE_FRAMES` is frozen to `{"depicts": "Depicts: "}` (`knowledge_text_projection.py:48`). Exact dictionary lookup (`SEMANTIC_PREDICATE_FRAMES.get(item.predicate)`) is performed. Any other predicate (`color`, `source_locator`, `license_id`, `sha256`, etc.) returns `None` and is skipped (`:111-114`).
- **Facet restriction:** `SEMANTIC_FACET_NAMES` defines the exact 12 names from `_FACETS_BY_GATE` (`jurisdiction`, `locale`, `organization`, `branch_or_unit`, `role`, `role_or_duty`, `rank`, `version`, `valid_time`, `depiction_time`, `season`, `season_or_climate`). Filter `if name in SEMANTIC_FACET_NAMES and cleaned:` (`:120`) ensures no unapproved facet (e.g. `source_url`, `license_id`, `asset_sha256`) can reach the text.
- **Excluded entity payloads:** `asset` (ids, hashes, bundle paths), `source_document` (URLs, locators), `rights_policy` (licence, permissions, duties), `transfer_policy`, `publisher`, `provenance_activity`, `qualifiers`, `assertion_id`, `selector`, `sha256`, timestamps, and reviewer IDs are excluded by construction: they are absent from `AssertionTextFacts` and omitted from `semantic_text_v2`.
- **Injection prevention:** `_clean` decomposes tokens with `split()` and rejoins with `" "` (`:130-131`), collapsing carriage returns, newlines, and multi-spaces. An adversary cannot inject fake lines into the template.
- **Bounds enforcement:** Output is checked against `MAX_PROJECTION_CHARACTERS = 8192` (`:125-126`). Exceeding the bound or producing an empty string raises `TextProjectionError`, which converts to `KnowledgeIndexError` during index build (`knowledge_index.py:723-724`). The string is never truncated silently.

### 2. Byte Stability Across Hash Seeds and Platforms
- **Alias ordering:** `aliases` in `semantic_text_v2` (:104-107) are deduplicated via set comprehension and sorted by `key=lambda value: (_fold(value), value)`. Because `_fold` produces NFC casefolded strings and `value` tie-breaks by Unicode code points, this establishes a strict total order over all distinct strings. It is completely invariant to `PYTHONHASHSEED`, dictionary order, or set iteration order.
- **Assertion ordering:** In `knowledge_index.py:414-417`, assertions are sorted by `assertion_id` (`sorted(asset.assertion_ids)`).
- **Facet ordering:** In `knowledge_text_projection.py:118`, `known_facets` is iterated via `sorted(known_facets)`, sorting lexicographically by `(name, value)`.
- **Platform independence:** Standard `\n` line separators are hardcoded; NFC normalization via Python's standard `unicodedata` guarantees identical code point representations on Windows and Linux.
- **Subprocess verification:** `test_same_store_gives_the_same_text_and_snapshot_under_every_hash_seed` executes subprocess builds across seeds 0 through 5, proving identical output bytes, `records_sha256`, `database_sha256`, and `snapshot_id`.

### 3. Cryptographic and Version Binding
- **Prepared index:** `PreparedKnowledgeIndex` stores `text_projection` (`knowledge_index.py:607`). `finalize_knowledge_index_build` asserts `prepared.text_projection == settings.text_projection` (`:327-328`), preventing build-stage mismatch.
- **Record hash:** `_record_sha256` (`reference_retrieval.py:871-880`) serializes `record.model_dump(mode="python")`, canonicalizing mappings with sorted keys. It covers both `searchable_text` and `evidence_document`. Any alteration to either string invalidates `_record_sha256`, which invalidates `records_sha256`, which changes `database_sha256` and `snapshot_id`.
- **FTS metadata:** SQLite table `metadata` explicitly stores key `"text_projection"` with `settings.text_projection` (`:277`), guaranteeing distinct database file bytes and hashes between projections even for identical corpus contents.
- **Activation guard:** `HybridReferenceRetriever.activate()` checks `descriptor.text_projection == self._settings.text_projection` (`:351-352`).
- **Persisted manifest:** `_PersistedSnapshot` requires `contract_version: "knowledge-production-snapshot-v2"` (`knowledge_production.py:766`) and `descriptor.text_projection`. A v1 manifest or projection mismatch fails startup restore, raising an actionable `KnowledgeRuntimeConfigurationError` with rebuild guidance (`:2227-2235`).
- **Auto-bundle threshold digest:** `AutoThresholdSet` binds `version: "auto-threshold-set-v3"` and `record_text_form: TextProjection` (`knowledge_auto_bundles.py:538-548`). Bundles generated under different projections or older threshold versions cannot be mixed or validated under mismatched settings.

### 4. `evidence_document` Separation
- **Decoupling:** `_project_snapshot` (`knowledge_index.py:434-444`) builds `evidence_document` via `_evidence_document()` (canonical JSON). Under `semantic_text_v2`, `searchable_text` receives the allowlist projection, while `evidence_document` retains the full payload.
- **Zero embedding / search leakage:** `prepare_knowledge_index_build` constructs `IndexEmbeddingRequest` with `texts=tuple(item.searchable_text for item in projected)` (`:308`). SQLite FTS5 table `search_index` inserts only `searchable_text` (`reference_retrieval.py:288-290`). `evidence_document` is never passed to embedding models and never indexed in FTS.
- **Authorization readers updated:** All three consumers that parse JSON from immutable records read `evidence_document`:
  - `snapshot_asset()` (`knowledge_auto_bundles.py:555`)
  - `snapshot_authorization()` (`knowledge_auto_bundles.py:565`)
  - `_snapshot_selection()` (`knowledge_production.py:2623`)
  `tests/fixtures/r3_depth_inventory.json` tracks and confirms these bounded calls.
- **Size bounding:** `knowledge_production.py:1952-1958` validates `len(item.evidence_document) <= self._embedding_max_input_characters()`. Manifest file allowance is scaled to `input_characters * 8` (`:2398`) to safely accommodate both strings.

### 5. Configuration Audit
- **Setting definition:** `KnowledgeIndexSettings.text_projection: TextProjection` in `config.py:4221` (required `Literal["canonical_json_v1", "semantic_text_v2"]`, no default).
- **Runtime assembly:** `assemble_knowledge_runtime_settings` forwards `text_projection` directly to `HybridRetrievalSettings` (`knowledge_runtime.py:288-295`).
- **Profiles audited:** All 16 configuration profiles under `configs/` containing a `knowledge.index` block declare `text_projection: canonical_json_v1` with documentation comments noting rebuild requirements.
- **Literal classification:**
  - `knowledge.index.text_projection`: `configurable`
  - `MAX_PROJECTION_CHARACTERS = 8192`: `protocol-bound`
  - `SEMANTIC_PREDICATE_FRAMES` (`depicts`): `protocol-bound`
  - `SEMANTIC_FACET_NAMES` (12 gate names): `protocol-bound`
  - Allowlist filters: `safety-bound`
  - Contract versions `knowledge-production-snapshot-v2`, `auto-threshold-set-v3`: `protocol-bound`
  - Hash seeds 0-5: `test-only`

### 6. Unicode and Case Attacks
- **Predicate lookup:** Exact string matching in `SEMANTIC_PREDICATE_FRAMES.get(item.predicate)`. Near-misses, case variations (`Depicts`, `DEPICTS`), trailing/leading whitespace (`depicts `), zero-width characters (`depicts\u200b`), fullwidth forms, or Cyrillic homoglyphs fail the lookup and are omitted.
- **Facet name membership:** Exact set check `name in SEMANTIC_FACET_NAMES`. Casing variants (`Season`), padded strings (`season `), trailing newlines (`locale\n`), non-ASCII homoglyphs, or ligatures (`ﬁ`, `ſeason`) evaluate to `False` and are omitted.
- **Normalization:** Curated values are normalized to NFC before comparison and formatting.

---

## Verification Scope and Limitations

### Verified in this Session
- Full static code inspection of all modified runtime files in `src/image_correction/`, contracts, configuration schemas, and unit test suites.
- Cryptographic binding chains from `_canonical_value` to `records_sha256`, SQLite database hashes, `snapshot_id`, and persisted manifests.
- Trace of all JSON parsing callers against snapshot records to ensure complete migration to `evidence_document`.
- Review of previous Claude reviews (A1 and A2) to ensure all earlier defects (F-01 hash seed instability, F-02 facet/predicate open allowlists) were eliminated.

### Assumptions and Limitations
- **No test commands run:** Per user instructions (*"run no commands unless the task says so"*), no shell commands or pytest processes were executed during this review session. Verification relies on strict symbolic code tracing, verification of test source logic, and examination of reported test evidence from `notes/R3_KNOWLEDGE_EMBED_TEXT_TASK.md` and `notes/delta.diff`.
- **Embedding model behavior:** Tokenizer truncation behavior and dense cosine threshold calibration on live models were treated as external documented specifications per N076 and were not run live.
