> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# R3-A2 threshold digest v2 pre-mortem (Gemini 3.8 Flash high, agy job premortem-a2-digest-v2-1007, 2026-10-07)

# Pre-Mortem Attack Catalogue: Knowledge Auto-Retrieval Threshold Set Digest v2 (R3-A2 / Decision 162c)

**Role:** Pre-Mortem Author (Gemini)  
**Target Change:** Binding Embedding Run Identity into Knowledge Auto-Retrieval `threshold_set_digest` v2 (User Decision 162c, extending R3-A2 using Embedding Service-Info Schema 0.2 from `embedding_families.py`).  
**Scope:** Attack catalogue only (no runtime code). Reasoned directly from `src/image_correction/knowledge_auto_bundles.py`, `TASK_AND_REPORT.md`, `e2-src-diff.patch` (`embedding_families.py`, `embedding_server.py`), and related contract sources.

---

## 1. Class: Unicode and Spelling

### ATK-V2-UNI-01: Dtype String Case or Alias Variation (`"bfloat16"` vs `"BFloat16"` / `"BF16"`)
* **Concrete input or state:** The embedding service-info schema 0.2 or an operator profile supplies `dtype="BFloat16"`, `dtype="bfloat16\u200b"` (containing zero-width space), or `"BF16"` instead of canonical lowercase `"bfloat16"`.
* **Wrong outcome:** If string comparison or serialization applies case-folding or loose normalization, a non-standard representation enters `AutoThresholdSet` v2. When serialized via `canonical_json_bytes`, the resulting `threshold_set_digest` differs from one calculated from canonical settings, producing a false mismatch; alternatively, an unvalidated alias slips through, masking float16 on an architecture where Gemma 2 overflows to NaN.
* **Fail-closed invariant:** Strict literal allowlist: `dtype` in `AutoThresholdSet` v2 must be validated against `Literal["bfloat16", "float32"]` (for Gemma 2) or `Literal["float32", "float16", "bfloat16"]` (for Qwen 3), with no trimming, no casefold normalization, and no alias mapping.
* **Test-table row:**
  `test_dtype_in_threshold_set_rejects_uppercase_aliases_and_invisible_chars_uni` | Input: `{"dtype": "BFloat16"}` | Expected: `ValidationError` (fail closed, rejected before digest computation).

### ATK-V2-UNI-02: Prompt String Decomposition Mismatch (NFD vs NFC in Prompt Text Hashing)
* **Concrete input or state:** The query prompt string in `config_sentence_transformers.json` (or configured Qwen query instruction) contains combining characters in NFD form (e.g. `e\u0301` instead of `\u00e9`, or Vietnamese `"Ho\u0300a"` vs `"Ho\u0300\u0061"`), while the hashing routine or service pre-normalizes text to NFC before calling `prompt_sha256()`.
* **Wrong outcome:** Gemma 2 and Qwen tokenizers produce distinct token sequences for NFD vs NFC strings, yielding distinct embedding vectors and score distributions. If the digest hashes normalized NFC while the model runtime actually prepends raw NFD (or vice versa), the bundle claims alignment with a prompt format that does not match the actual inference tokens.
* **Fail-closed invariant:** `prompt_sha256()` must compute `sha256(prefix.encode("utf-8"))` over exact raw bytes, paired with a mandatory pre-condition assert that verified snapshot prompts are strictly NFC-compliant (`unicodedata.is_normalized('NFC', prefix)`). Any non-NFC artifact prompt fails verification at snapshot bootstrap.
* **Test-table row:**
  `test_prompt_sha256_asserts_nfc_and_rejects_nfd_divergence_uni` | Input: NFD prompt prefix | Expected: `ArtifactVerificationError` / `ValueError` before digest generation.

### ATK-V2-UNI-03: Homoglyph and ASCII-Purity Violation in `prompt_template_id`
* **Concrete input or state:** `prompt_template_id` contains look-alike characters (such as Cyrillic `е` [U+0435] in `"qwen3-instruct-envelope-v1"` or a Unicode hyphen U+2010 instead of ASCII hyphen `-`).
* **Wrong outcome:** The template identifier appears identical in visual logs and audit reports, but generates a completely different SHA-256 digest, or bypasses an ASCII regex check if the validator relies on Python's default Unicode `\w` pattern.
* **Fail-closed invariant:** `prompt_template_id` must match a closed literal allowlist: `Literal["qwen3-instruct-envelope-v1", "embeddinggemma2-prompt-v1"]`, enforced with strict ASCII string equality.
* **Test-table row:**
  `test_prompt_template_id_refuses_homoglyphs_and_unicode_hyphens_uni` | Input: `"qwen3\u2010instruct\u0435nvelope-v1"` | Expected: `ValidationError` matching closed allowlist.

### ATK-V2-UNI-04: Modality Name Casing and Padding Infiltration
* **Concrete input or state:** Modalities array in `service-info` contains padded or mixed-case values: `["text ", "image"]`, `["Text", "Image"]`, or fullwidth characters `["ｔｅｘｔ"]`.
* **Wrong outcome:** If Pydantic parses modalities as `list[str]` without element-level literal constraints, whitespace or casing enters the canonical JSON payload, silently invalidating the threshold digest or enabling an uncalibrated modality mode.
* **Fail-closed invariant:** Modalities must be an immutable tuple of exact lowercase literals: `tuple[Literal["text", "image"], ...]`, matching an exact allowed ordered sequence allowlist (`("text",)` or `("text", "image")`).
* **Test-table row:**
  `test_threshold_set_modalities_rejects_casing_padding_and_fullwidth_uni` | Input: `modalities=("text ",)` | Expected: `ValidationError`.

### ATK-V2-UNI-05: Embedding Family Name Separator Permutation
* **Concrete input or state:** Service-info or threshold configuration provides `"qwen-3-embedding"`, `"qwen3_embedding_0.6b"`, or `"embedding_gemma2"` (hyphenated or suffixed variants).
* **Wrong outcome:** If family parsing uses regex prefix matching or replaces hyphens with underscores, a misnamed or unapproved family gets treated as an approved family, bypassing family-specific token limits and dimension checks.
* **Fail-closed invariant:** Strict literal membership check against `Literal["qwen3_embedding", "embeddinggemma2"]` with exact string equality.
* **Test-table row:**
  `test_embedding_family_rejects_separator_and_naming_variants_uni` | Input: `family="embedding_gemma2"` | Expected: `ValueError("embedding family is not approved")`.

---

## 2. Class: Identity and Binding

### ATK-V2-ID-01: Cross-Family Calibration Smuggling (Qwen Threshold Bound to Gemma Scores)
* **Concrete input or state:** An auto-bundle request runs against an `embeddinggemma2` service (768 dimensions), but the bundle threshold set carries `min_dense_cosine=0.75` that was provisional/calibrated for `qwen3_embedding`.
* **Wrong outcome:** Dense cosine score distributions differ radically across embedding models. Gemma's Matryoshka representations have a distinct dynamic range; applying Qwen's 0.75 threshold either starves legitimate candidates (zero retrieval) or floods the bundle with false positives, breaking downstream image correction.
* **Fail-closed invariant:** Cross-validation between the active snapshot's embedding metadata and the threshold set: `(threshold_set.embedding_family, threshold_set.embedding_model, threshold_set.embedding_revision)` must be strictly validated against `approved_embedding_identity(family)` and the active snapshot, rejecting any cross-family pairing before threshold scoring begins.
* **Test-table row:**
  `test_auto_freeze_refuses_cross_family_threshold_set_id` | Input: `family="embeddinggemma2"`, `model="Qwen/Qwen3-Embedding-0.6B"` | Expected: 409 `embedding_identity_mismatch`.

### ATK-V2-ID-02: Empty vs Null Document Prompt Hash Confusion on Qwen
* **Concrete input or state:** An implementer sets `document_prompt_sha256 = None` or omits it for `qwen3_embedding` because Qwen documents take no prompt prefix, or hashes `"None"` / `"document"` instead of the empty byte string.
* **Wrong outcome:** In Qwen, documents take NO prefix, which means the exact UTF-8 bytes are `b""`, whose SHA-256 is exactly `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`. If `document_prompt_sha256` is nullable or omitted, a Qwen document prompt can be silently swapped with an arbitrary string prefix without altering the digest, corrupting dense index alignment.
* **Fail-closed invariant:** `document_prompt_sha256` is non-nullable `Sha256Digest`. For `family == "qwen3_embedding"`, `document_prompt_sha256` must strictly equal `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`; for `family == "embeddinggemma2"`, it must strictly equal the SHA-256 of the snapshot's verified `"Document"` prompt.
* **Test-table row:**
  `test_qwen_document_prompt_sha256_must_equal_empty_bytes_hash_id` | Input: Qwen threshold set with non-empty document prompt hash | Expected: `ValueError("qwen3_embedding document prompt SHA-256 must match empty string")`.

### ATK-V2-ID-03: Query vs Document Prompt Hash Role Inversion
* **Concrete input or state:** The query prompt hash and document prompt hash are swapped in `AutoThresholdSet` v2 (e.g., query gets empty hash and document gets instruction hash).
* **Wrong outcome:** The candidate records were indexed with document prompts, but queries are embedded without the query instruction envelope (or vice-versa). Retrieval scores drop precipitously, but `threshold_set_digest` appears valid because both fields are populated.
* **Fail-closed invariant:** Role-bound hash assertion: `query_prompt_sha256` must equal `prompt_sha256(qwen3_query_prompt_prefix(instruction))` (for Qwen) or `prompt_sha256(prompts.query)` (for Gemma), and cannot equal `document_prompt_sha256`.
* **Test-table row:**
  `test_threshold_set_rejects_inverted_query_document_prompt_hashes_id` | Input: Swapped query/document hashes | Expected: `ValueError("query and document prompt hashes do not match role requirements")`.

### ATK-V2-ID-04: Modalities Set Ordering and Permutation Tampering
* **Concrete input or state:** Service-info returns `modalities=["image", "text"]` while threshold set uses `("text", "image")`, or modalities is passed as an unordered Python `set`.
* **Wrong outcome:** Different process hash seeds (Python hash randomization) or JSON serializers dump set items in differing orders, producing non-deterministic `threshold_set_digest` values across processes (repeating Lesson Learned 2 / Finding F4), or masking an image-enabled service as text-only.
* **Fail-closed invariant:** Modalities must be an immutable tuple conforming to an allowlist of valid ordered combinations: `("text",)` or `("text", "image")`. Any other sequence (e.g. `("image", "text")` or `("image",)`) is rejected by a strict validator.
* **Test-table row:**
  `test_threshold_set_modalities_requires_canonical_tuple_ordering_id` | Input: `modalities=("image", "text")` | Expected: `ValueError("modalities must be canonically ordered tuple ('text', 'image')")`.

### ATK-V2-ID-05: Matryoshka Truncation Dimension Hijacking
* **Concrete input or state:** `embeddinggemma2` is configured with Matryoshka dimension 256, but `threshold_set` binds `dimensions=768` (native), or `dimensions=512` without asserting that the active snapshot vectors match that slice.
* **Wrong outcome:** A 256-d vector dot product has different variance and error bounds than 768-d. Applying a 768-d calibrated cosine threshold to 256-d vectors causes severe threshold gating errors.
* **Fail-closed invariant:** Strict equality check: `threshold_set.dimensions == active_snapshot.dimensions == service_info.dimensions == len(candidate_vector)`. Gemma dimensions must be an element of `frozenset({128, 256, 512, 768})`.
* **Test-table row:**
  `test_threshold_set_dimensions_must_match_vector_and_snapshot_dimensions_id` | Input: Threshold dimensions 768, vector length 256 | Expected: 409 `embedding_identity_mismatch`.

### ATK-V2-ID-06: Context Window Over-Subscription (`max_length_tokens` Drift)
* **Concrete input or state:** `max_length_tokens` is set to 16,384 in configuration/threshold set, or lowered to 256 during runtime without updating threshold set.
* **Wrong outcome:** If lowered to 256, queries or documents are silently truncated, invalidating the dense representation; if set to 16,384, it exceeds Gemma's 8,192 token limit, leading to runtime crash or silent un-prompted truncation.
* **Fail-closed invariant:** `threshold_set.max_length_tokens` must be bound, must equal the active embedding service's `max_length_tokens`, and must be bounded by `1 <= max_length_tokens <= EMBEDDINGGEMMA2_MAX_LENGTH_TOKENS` (8,192).
* **Test-table row:**
  `test_threshold_set_max_length_tokens_bounded_by_family_artifact_id` | Input: `max_length_tokens=16384` for Gemma | Expected: `ValueError("embeddinggemma2 max_length_tokens must not exceed 8192")`.

---

## 3. Class: Version and Migration

### ATK-V2-MIG-01: Replay of Stored v1 Bundle to v2 Consumer
* **Concrete input or state:** A bundle generated prior to Decision 162c carrying `version="auto-threshold-set-v1"` and a v1 digest is read from disk or replayed via the bundle read route `GET /knowledge-v1/auto-bundles/{bundle_id}` or replayed to an A3 consumer expecting v2.
* **Wrong outcome:** A3 accepts a bundle that lacks embedding run identity (no prompt hash, no family, no dtype, no modality binding), allowing untracked embedding models or modified instructions to influence editor selections.
* **Fail-closed invariant:** Bundles carrying `threshold_set.version == "auto-threshold-set-v1"` must be rejected by the v2 bundle validator with `ValueError("unsupported threshold set version: auto-threshold-set-v1")`. The read route must return 410 `bundle_expired` or 409 `bundle_version_deprecated`.
* **Test-table row:**
  `test_v1_bundle_rejected_by_v2_bundle_validator_mig` | Input: Stored bundle with `auto-threshold-set-v1` | Expected: `ValueError` on model validation / 410 on API read route.

### ATK-V2-MIG-02: Silent Field Defaulting / Schema Downgrade Injection
* **Concrete input or state:** An implementer adds the 7 new fields to `AutoThresholdSet` with default values (e.g., `family: str = "qwen3_embedding"`, `prompt_template_id: str = "qwen3-instruct-envelope-v1"`) to maintain backward compatibility with v1 test fixtures.
* **Wrong outcome:** A legacy v1 payload missing the 7 fields silently defaults them to Qwen values, calculates a synthetic v2 digest, and passes validation as if it were a valid v2 bundle from an active Qwen run, completely bypassing the Decision 162c requirement.
* **Fail-closed invariant:** `AutoThresholdSet` v2 must declare ALL 7 new fields as required fields without defaults. `model_config = ConfigDict(extra="forbid")` must reject any unexpected or missing fields.
* **Test-table row:**
  `test_threshold_set_v2_fails_closed_when_any_new_field_omitted_mig` | Input: Threshold set v2 payload missing `query_prompt_sha256` | Expected: `ValidationError` (missing required field).

### ATK-V2-MIG-03: Embedding Service-Info Schema 0.1 Ingestion
* **Concrete input or state:** The knowledge retrieval service contacts an embedding server endpoint that returns `/v1/service-info` conforming to schema 0.1 (lacking `identity`, `family`, `modalities`).
* **Wrong outcome:** The knowledge service falls back to default assumptions or constructs an incomplete `EmbeddingPromptIdentity`, allowing an unverified embedding service to populate the threshold set.
* **Fail-closed invariant:** Knowledge retrieval must strictly check that `/v1/service-info` response has `schema_version == "0.2"`. Any response with `schema_version < "0.2"` or missing `identity` dict must raise `KnowledgeRuntimeConfigurationError("embedding service-info schema 0.2 required")`.
* **Test-table row:**
  `test_knowledge_retrieval_refuses_service_info_schema_01_mig` | Input: Mock `/v1/service-info` with `schema_version: "0.1"` | Expected: `KnowledgeRuntimeConfigurationError`.

### ATK-V2-MIG-04: Mixed Contract Version Payload (v1 Bundle Body with v2 Threshold Set)
* **Concrete input or state:** A bundle body has `contract_version="auto_reference_bundle_v1"`, but contains a threshold set with `version="auto-threshold-set-v2"` (or vice-versa).
* **Wrong outcome:** Downstream consumers checking only `contract_version` parse the bundle under v1 rules, ignoring v2 threshold bindings, or validators apply inconsistent checks across nested schemas.
* **Fail-closed invariant:** Exact version coupling: `AutoReferenceBundleBody` must validate that `contract_version == "auto_reference_bundle_v2"` iff `threshold_set.version == "auto-threshold-set-v2"`.
* **Test-table row:**
  `test_bundle_rejects_mismatched_contract_and_threshold_versions_mig` | Input: `contract_version="auto_reference_bundle_v1"`, `threshold_set.version="auto-threshold-set-v2"` | Expected: `ValueError("contract version must match threshold set version")`.

### ATK-V2-MIG-05: Idempotency Key Reuse Across v1 and v2 Migrations
* **Concrete input or state:** A request with the same `(principal, job_id, ledger_sha256, destination)` was frozen under v1, and an identical request is submitted after the v2 upgrade.
* **Wrong outcome:** The idempotency layer finds the existing operation record and returns the cached v1 bundle, serving an un-bound v1 bundle to a client expecting v2.
* **Fail-closed invariant:** The operation record schema must include `threshold_set_version` (or `threshold_set_digest`). A replay request whose expected threshold set version or digest does not match the stored operation record must return 409 `idempotency_conflict`, never the legacy bundle.
* **Test-table row:**
  `test_idempotent_replay_refuses_legacy_v1_operation_record_mig` | Input: Same job/ledger ID, stored operation record v1 | Expected: 409 `idempotency_conflict`.

---

## 4. Class: Concurrency and Lifecycle

### ATK-V2-CON-01: Embedding Service Mid-Flight Hot-Swap Race
* **Concrete input or state:** The embedding service changes its active prompt template or model weights (e.g. prompt name reconfigured from `SearchQuery` to `QuestionAnswering`) between the knowledge service's initial `/v1/service-info` handshake and the actual keyword batch embedding call.
* **Wrong outcome:** The embeddings are generated using Prompt B, but `threshold_set_digest` is constructed from Prompt A (fetched during handshake). The bundle seals a false identity.
* **Fail-closed invariant:** Per-batch response validation: each embedding response must echo `identity_sha256` or the full prompt identity in response headers (`X-Image-Correction-Identity-SHA256`), and the retrieval service asserts equality with the active transaction's captured identity before admitting scores.
* **Test-table row:**
  `test_retrieval_aborts_if_embedding_response_identity_diverges_con` | State: Mock server changes prompt hash during query call | Expected: 409 `embedding_identity_mismatch`.

### ATK-V2-CON-02: Concurrent Freeze Race with Differing Threshold Configurations
* **Concrete input or state:** Two concurrent freeze requests with the same `job_id` and `ledger_sha256` arrive while an operator configuration reload updates `min_dense_cosine` from 0.70 to 0.75.
* **Wrong outcome:** Thread A computes scores under 0.70; Thread B reloads config to 0.75; Thread A writes the bundle with 0.70 scores but seals Thread B's 0.75 threshold set digest.
* **Fail-closed invariant:** Strict snapshot pinning: the entire `AutoSelectionPolicy` and `AutoThresholdSet` must be constructed and pinned at request admission under `_admission_lock`. The candidate scoring, filtering, and final bundle assembly must strictly use the admitted immutable instance.
* **Test-table row:**
  `test_concurrent_freeze_maintains_strict_admitted_threshold_set_con` | State: Config reload during active retrieval thread | Expected: Bundle seals exact admitted threshold set without drift.

### ATK-V2-CON-03: Partial Bundle and Sidecar Write on Service Termination
* **Concrete input or state:** Process SIGKILL or power fault occurs immediately after writing `<bundle_id>.json` to disk, but before the `<bundle_id>.file.json` sidecar (binding byte size and sha256) is flushed.
* **Wrong outcome:** On subsequent reads, the bundle is read without a verified sidecar, falling back to reading without a bound or loading a truncated JSON file.
* **Fail-closed invariant:** Atomic write sequence: write bundle and sidecar to temporary staging files (`.tmp`), flush to disk, then rename atomically. Bundle reading must require `<bundle_id>.file.json` to exist, verify that `file.sha256 == sha256(bundle_bytes)`, and fail closed with 500 `auto_bundle_invalid` if sidecar is absent.
* **Test-table row:**
  `test_bundle_read_fails_closed_when_sidecar_missing_or_mismatched_con` | State: Bundle file exists, sidecar deleted or corrupted | Expected: 500 `auto_bundle_invalid`.

### ATK-V2-CON-04: Stale Authorization Recheck Race During v2 Digest Sealing
* **Concrete input or state:** A rights policy for a top candidate expires or is revoked in the store during the 500ms window between embedding inference and bundle digest calculation.
* **Wrong outcome:** The candidate is sealed into a v2 bundle with outdated rights, violating the R3-A2 T1 invariant while appearing valid because the embedding identity v2 was verified.
* **Fail-closed invariant:** Transactional currency recheck (R3-A2 T1): immediately before computing `bundle_sha256` and sealing `threshold_set_digest`, re-verify that every candidate's rights head and transfer policy head in the store are ACTIVE, APPROVED, and payload-identical to snapshot, aborting with 409 `evidence_not_current` if stale.
* **Test-table row:**
  `test_v2_freeze_fails_closed_if_rights_expire_before_sealing_con` | State: Rights head revoked during retrieval scoring | Expected: 409 `evidence_not_current`.

### ATK-V2-CON-05: Service Closure During Async Embedding Call Drain
* **Concrete input or state:** `close()` is invoked on `KnowledgeProductionService` while an auto-bundle retrieval thread is awaiting responses from an external embedding worker.
* **Wrong outcome:** Unhandled `CancelledError` leaves partial state or attempts to write an incomplete bundle to disk.
* **Fail-closed invariant:** In-flight tasks registered via `_admitted_request` drain cleanly on cancellation; any uncompleted freeze drops all disk writes and returns 503 `auto_bundles_closed` without creating orphan bundle files.
* **Test-table row:**
  `test_service_close_cancels_in_flight_v2_freeze_without_disk_artifacts_con` | State: Service closed during embedding await | Expected: Clean 503, 0 files created in bundles directory.

---

## 5. Class: Protocol and Platform

### ATK-V2-PRO-01: Non-Canonical JSON Float / Array Formatting Across OS Platforms
* **Concrete input or state:** `AutoThresholdSet` v2 is serialized on Windows using a standard serializer that formats floats with different precision or emits CRLF line separators, compared to Linux CI.
* **Wrong outcome:** `threshold_set_digest` computed on Windows differs from Linux for identical numerical settings (e.g. `lexical_weight: 0.50` vs `0.5`, or `\r\n` vs `\n`), causing cross-platform verification failure in CI and deployments.
* **Fail-closed invariant:** `threshold_set_digest` MUST strictly use `canonical_json_bytes()` (RFC 8785 rules: strictly UTF-8, sorted keys, no whitespace, uniform float formatting without trailing zeroes).
* **Test-table row:**
  `test_threshold_set_digest_v2_byte_identical_across_platforms_pro` | State: Compare digest on Windows and Linux runtimes for identical model | Expected: Byte-identical hex digests.

### ATK-V2-PRO-02: Non-Finite Numeric Injection in Threshold Fields (NaN / Inf)
* **Concrete input or state:** An external service-info or malicious override injects `NaN`, `Infinity`, or `-Infinity` for `min_dense_cosine`, `lexical_weight`, or `dense_weight`.
* **Wrong outcome:** Python's standard `json.dumps()` emits non-standard `NaN` tokens. In comparisons, `raw_cosine >= NaN` is always False (dropping all candidates), or `min(1.0, nan)` returns `1.0` (as discovered in triage T5), silently accepting invalid candidates.
* **Fail-closed invariant:** Pydantic `StrictFloat` coupled with `@model_validator` asserting `math.isfinite(val)` on every float in `AutoThresholdSet` v2, rejecting non-finite values at admission.
* **Test-table row:**
  `test_threshold_set_v2_rejects_nan_and_infinity_pro` | Input: `min_dense_cosine=float('nan')` | Expected: `ValueError("threshold values must be finite")`.

### ATK-V2-PRO-03: Header Injection in Prompt Template ID or Service-Info Echo
* **Concrete input or state:** `prompt_template_id` in service-info contains CRLF characters: `"qwen3-instruct-envelope-v1\r\nX-Injected: evil"`.
* **Wrong outcome:** When echoed in downstream logging or HTTP response headers, causes HTTP response splitting or log injection.
* **Fail-closed invariant:** `prompt_template_id` validated against strict ASCII regex allowlist: `pattern=r"^[a-z0-9]+(-[a-z0-9]+)+$"`, max length 64 characters.
* **Test-table row:**
  `test_prompt_template_id_rejects_crlf_and_special_characters_pro` | Input: Template ID with `\r\n` | Expected: `ValidationError`.

### ATK-V2-PRO-04: Endianness Corruption in Base64 Embedding Vectors
* **Concrete input or state:** Embedding service serving `encoding_format: "base64"` serializes floats in big-endian order (`>{len}f`) or non-IEEE-754 format.
* **Wrong outcome:** Knowledge client decodes base64 as little-endian (`<{len}f`), resulting in corrupted vectors (near-zero, NaN, or inverted floats) that produce nonsense cosine scores.
* **Fail-closed invariant:** The base64 decoder explicitly unpacks strictly with `<f`, followed by `validate_unit_vectors()` which asserts that the decoded vector has finite values and unit norm within `rel_tol=1e-5`, `abs_tol=1e-6`.
* **Test-table row:**
  `test_base64_vector_decoding_fails_closed_on_endian_corruption_pro` | Input: Big-endian packed float32 bytes | Expected: `EmbeddingGemma2BackendError("managed_embedding_output_invalid")`.

### ATK-V2-PRO-05: Path Traversal via `embedding_model` in Threshold Set
* **Concrete input or state:** `embedding_model` is submitted as `../../etc/passwd` or `models/../../../unapproved_weights`.
* **Wrong outcome:** Path traversal during model verification or log auditing, or loading unapproved weights outside the project root.
* **Fail-closed invariant:** `embedding_model` must match an approved model identifier from `approved_embedding_identity(family)` (`"Qwen/Qwen3-Embedding-0.6B"` or `"google/embeddinggemma-2"`). Arbitrary paths are rejected.
* **Test-table row:**
  `test_threshold_set_embedding_model_rejects_path_traversal_pro` | Input: `embedding_model="../../models/fake"` | Expected: `ValueError("managed embedding identity must match the approved artifact")`.

---

## 6. Class: Failure Paths

### ATK-V2-FAIL-01: Silent Dense Failure Fallback to Lexical-Only Retrieval
* **Concrete input or state:** The embedding service returns 500/503 or times out during query embedding computation for a keyword.
* **Wrong outcome:** The retriever falls back to lexical (FTS5 BM25) scoring, assigning 0.0 to dense score. As proved in Research Note N059, any strong lexical hit scores ≥ 0.725 fused even with cosine 0, so lexical-only candidates bypass dense scoring while the bundle records a v2 threshold set.
* **Fail-closed invariant:** Zero-tolerance dense failure policy: if embedding generation fails or times out for any keyword, the auto-bundle freeze transaction aborts immediately with 503 `embedding_service_unavailable`; lexical-only fallback is strictly prohibited in automatic retrieval.
* **Test-table row:**
  `test_auto_freeze_aborts_immediately_on_embedding_error_without_lexical_fallback_fail` | State: Mock embedding service raises 503 | Expected: 503 `embedding_service_unavailable` (0 candidates returned).

### ATK-V2-FAIL-02: Zero-Norm / Subnormal Vector Division by Zero
* **Concrete input or state:** The embedding model outputs an all-zero vector `(0.0, ..., 0.0)` or a subnormal vector whose squared norm underflows to zero.
* **Wrong outcome:** `_raw_cosine` computation performs `0.0 / 0.0 = NaN`. If mapped to `1.0` (as in `min(1.0, nan)`), an invalid zero vector is accepted with maximum cosine score 1.0.
* **Fail-closed invariant:** `_raw_cosine` checks norms before division: if either vector has norm ≤ 0.0 or is non-finite, it immediately raises `HybridRetrievalError("vector norm is zero or undefined")`, failing closed.
* **Test-table row:**
  `test_raw_cosine_fails_closed_on_zero_norm_vector_fail` | Input: Query vector `(0.0, 0.0, ...)` | Expected: `HybridRetrievalError`.

### ATK-V2-FAIL-03: Unhandled Pydantic Validation Error on Service-Info Leaking Paths
* **Concrete input or state:** The external embedding server returns an unexpected JSON structure for `/v1/service-info` (e.g. missing keys or extra types).
* **Wrong outcome:** An unhandled Pydantic `ValidationError` escapes to FastAPI/Starlette, emitting a raw 500 error containing internal system paths, module filenames, and configuration traces.
* **Fail-closed invariant:** All external service-info parsing is wrapped in an explicit boundary handler that translates parsing failures into sanitized `AutoBundleError(502, "embedding_service_info_invalid", "Embedding service info is invalid.")`.
* **Test-table row:**
  `test_malformed_service_info_returns_sanitized_502_fail` | Input: Malformed `/v1/service-info` JSON | Expected: 502 with structured sanitized error code.

### ATK-V2-FAIL-04: Completeness Invariant Violation Masked by Filter Drop
* **Concrete input or state:** An evaluation error occurs during candidate filtering (e.g. rights check throws an exception), and the candidate is neither placed in `entries`, `drops`, nor `clamped_record_ids`.
* **Wrong outcome:** Downstream auditing cannot account for all evaluated candidates, masking potential silent authorization bypasses.
* **Fail-closed invariant:** Completeness invariant check in `_validate_resolution`: `len(outcome_ids) == keyword.evaluated_count`, where `outcome_ids` is the strict set union of kept entries, recorded drops, and clamped IDs. Any discrepancy raises `ValueError("keyword outcomes do not account for every evaluated candidate")`.
* **Test-table row:**
  `test_resolution_validation_fails_closed_on_unaccounted_candidate_fail` | State: Artificially omit a candidate from drops | Expected: `ValueError("keyword outcomes do not account for every evaluated candidate")`.

### ATK-V2-FAIL-05: Non-Finite Cosine Threshold Bypass in Candidate Ranking
* **Concrete input or state:** A candidate's raw cosine evaluates to NaN due to floating point overflow in dense dot product, while its fused score is non-zero due to BM25.
* **Wrong outcome:** In tie-breaking or sorting `(-fused, -raw_cosine, record_id)`, Python's float sort with NaN produces undefined ordering, potentially promoting an un-gated candidate to rank 1.
* **Fail-closed invariant:** Candidate admission explicitly validates `math.isfinite(item.raw_cosine)` before ranking and gating. Candidates with non-finite cosine are dropped immediately with reason `dropped_gate_failed`.
* **Test-table row:**
  `test_candidate_with_non_finite_cosine_is_dropped_fail` | State: Mock raw cosine returns NaN | Expected: Candidate recorded as drop, never admitted to entries.

---

## The Three Attacks Most Likely to Be Missed

### 1. The Embedding Service-Info Schema Downgrade / Leniency Trap (ATK-V2-MIG-03 & ATK-V2-MIG-02)
* **Why it will be missed:** Implementers migrating R3-A2 to support v2 will want existing unit tests, doubles, and Qwen fixtures to keep passing without updating every mock. The natural developer instinct is to write:
  ```python
  # BUGGY PATTERN
  identity = service_info.get("identity")
  if identity is None:
      identity = qwen3_prompt_identity(...) # silent fallback!
  ```
  Or to provide default values on `AutoThresholdSet` v2 for the new fields (`family="qwen3_embedding"`, `prompt_template_id=...`). If this occurs, any legacy service, unverified external endpoint, or schema 0.1 payload silently generates a synthetic v2 digest without ever validating the real prompt hashes or runtime modalities against the live model.
* **Root cause:** Leniency in contract boundaries and attempting to maintain fixture convenience across a breaking security boundary.
* **Enforcement rule:** Zero defaults in `AutoThresholdSet` v2; require `/v1/service-info` `schema_version == "0.2"` with hard rejection of schema 0.1.

### 2. The Modality Sequence Permutation & Hash-Seed Non-Determinism Trap (ATK-V2-ID-04 & ATK-V2-PRO-01)
* **Why it will be missed:** Modalities conceptually represent a set of supported features (`{"text", "image"}`). If `modalities` is typed as `tuple[str, ...]` without asserting a canonical sort order, or if an implementer uses a `frozenset` inside the model before dumping to JSON, Pydantic's serialization order becomes dependent on Python's hash seed (the exact bug encountered in Attempt 1, Finding F4!).
  Tests run under a single test process with a fixed seed will pass 100% of the time. But across different processes, OS platforms (Windows vs Linux), or between the embedding server and the knowledge server, `canonical_json_bytes` will serialize `["image", "text"]` on one node and `["text", "image"]` on another, causing intermittent, unreproducible `threshold_set_digest` validation rejections in production.
* **Root cause:** Treating an unordered semantic domain (modalities) as an arbitrary sequence in an evidence-hashed artifact without an explicit canonical sort invariant.
* **Enforcement rule:** Modalities must be an immutable tuple restricted to an exact allowlist of canonical sequences (`("text",)` or `("text", "image")`), validated by asserting `tuple(sorted(set(modalities))) == modalities`.

### 3. The Empty Document Prompt Collision Trap for Qwen (ATK-V2-ID-02)
* **Why it will be missed:** In Qwen3-Embedding, queries take the `Instruct: ...\nQuery:` prefix, but documents take *no instruction prefix*. Developers frequently represent "no prefix" as `None`, an empty string `""`, or omit the document hash field entirely.
  If `document_prompt_sha256` is made optional (`str | None = None`), a Qwen bundle can be constructed without binding document prompt identity. Conversely, an implementer might erroneously hash `"None"` or `"document"` instead of the UTF-8 bytes of the empty string (`sha256(b"") = e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`). If Gemma 2 is subsequently deployed, an attacker or misconfiguration could supply an empty document prompt hash for Gemma (which requires `"Document"`), destroying document score alignment while passing schema validation.
* **Root cause:** Asymmetry in prompt semantics between Qwen (query prompted, document unprompted) and Gemma (both query and document prompted from snapshot).
* **Enforcement rule:** `document_prompt_sha256` must be a mandatory, non-nullable 64-character lowercase hex string. For `qwen3_embedding`, it must be hard-asserted to equal `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`; for `embeddinggemma2`, it must strictly equal `prompt_sha256(snapshot_document_prompt)`.

---

## 7. Implementer Tracking Test Table

| Test Identifier | Category | Input / Trigger State | Expected Fail-Closed Invariant |
|---|---|---|---|
| `test_dtype_in_threshold_set_rejects_uppercase_aliases_and_invisible_chars_uni` | Unicode | `dtype="BFloat16"` or `"bfloat16\u200b"` | `ValidationError` on `AutoThresholdSet` v2 admission |
| `test_prompt_sha256_asserts_nfc_and_rejects_nfd_divergence_uni` | Unicode | Decomposed NFD prompt string in snapshot | `ArtifactVerificationError` / `ValueError` before digest generation |
| `test_prompt_template_id_refuses_homoglyphs_and_unicode_hyphens_uni` | Unicode | Cyrillic homoglyph or U+2010 hyphen in template id | `ValidationError` matching closed literal allowlist |
| `test_threshold_set_modalities_rejects_casing_padding_and_fullwidth_uni` | Unicode | `modalities=("text ",)` or fullwidth characters | `ValidationError` on element allowlist |
| `test_embedding_family_rejects_separator_and_naming_variants_uni` | Unicode | `family="embedding_gemma2"` or `"qwen-3-embedding"` | `ValueError("embedding family is not approved")` |
| `test_auto_freeze_refuses_cross_family_threshold_set_id` | Identity | Gemma service running with Qwen threshold settings | 409 `embedding_identity_mismatch` |
| `test_qwen_document_prompt_sha256_must_equal_empty_bytes_hash_id` | Identity | Qwen threshold set with non-empty document prompt hash | `ValueError("qwen3_embedding document prompt SHA-256 must match empty string")` |
| `test_threshold_set_rejects_inverted_query_document_prompt_hashes_id` | Identity | Swapped query and document prompt hashes | `ValueError("query and document prompt hashes do not match role requirements")` |
| `test_threshold_set_modalities_requires_canonical_tuple_ordering_id` | Identity | `modalities=("image", "text")` | `ValueError("modalities must be canonically ordered tuple ('text', 'image')")` |
| `test_threshold_set_dimensions_must_match_vector_and_snapshot_dimensions_id` | Identity | Threshold dimensions 768, vector length 256 | 409 `embedding_identity_mismatch` |
| `test_threshold_set_max_length_tokens_bounded_by_family_artifact_id` | Identity | `max_length_tokens=16384` for Gemma | `ValueError("embeddinggemma2 max_length_tokens must not exceed 8192")` |
| `test_v1_bundle_rejected_by_v2_bundle_validator_mig` | Migration | Bundle payload with `auto-threshold-set-v1` | `ValueError` on bundle validation; 410 on API read |
| `test_threshold_set_v2_fails_closed_when_any_new_field_omitted_mig` | Migration | Payload missing any of the 7 new identity fields | `ValidationError` (no defaults permitted) |
| `test_knowledge_retrieval_refuses_service_info_schema_01_mig` | Migration | Embedding service `/v1/service-info` schema 0.1 | `KnowledgeRuntimeConfigurationError` |
| `test_bundle_rejects_mismatched_contract_and_threshold_versions_mig` | Migration | `contract_version="auto_reference_bundle_v1"` with v2 threshold set | `ValueError("contract version must match threshold set version")` |
| `test_idempotent_replay_refuses_legacy_v1_operation_record_mig` | Migration | Same idempotency key, stored v1 operation record | 409 `idempotency_conflict` |
| `test_retrieval_aborts_if_embedding_response_identity_diverges_con` | Concurrency | External server changes prompt hash mid-flight | 409 `embedding_identity_mismatch` |
| `test_concurrent_freeze_maintains_strict_admitted_threshold_set_con` | Concurrency | Config reload during active retrieval thread | Admitted immutable threshold set bound without drift |
| `test_bundle_read_fails_closed_when_sidecar_missing_or_mismatched_con` | Concurrency | Bundle sidecar `<bundle_id>.file.json` missing | 500 `auto_bundle_invalid` |
| `test_v2_freeze_fails_closed_if_rights_expire_before_sealing_con` | Concurrency | Rights record revoked between scoring and sealing | 409 `evidence_not_current` (R3-A2 T1 invariant) |
| `test_service_close_cancels_in_flight_v2_freeze_without_disk_artifacts_con` | Concurrency | Service `close()` called during embedding await | 503 `auto_bundles_closed`, 0 orphan files |
| `test_threshold_set_digest_v2_byte_identical_across_platforms_pro` | Platform | Windows vs Linux canonical JSON serialization | Hex digests byte-identical |
| `test_threshold_set_v2_rejects_nan_and_infinity_pro` | Platform | `min_dense_cosine=float('nan')` or `float('inf')` | `ValueError("threshold values must be finite")` |
| `test_prompt_template_id_rejects_crlf_and_special_characters_pro` | Platform | Template ID containing `\r\n` or header injection | `ValidationError` on ASCII regex |
| `test_base64_vector_decoding_fails_closed_on_endian_corruption_pro` | Platform | Big-endian packed float32 vector response | `EmbeddingGemma2BackendError("managed_embedding_output_invalid")` |
| `test_threshold_set_embedding_model_rejects_path_traversal_pro` | Platform | `embedding_model="../../models/fake"` | `ValueError("managed embedding identity must match the approved artifact")` |
| `test_auto_freeze_aborts_immediately_on_embedding_error_without_lexical_fallback_fail` | Failure | Embedding service returns 503 or times out | 503 `embedding_service_unavailable` (no BM25 fallback) |
| `test_raw_cosine_fails_closed_on_zero_norm_vector_fail` | Failure | Vector norm is zero or underflows to zero | `HybridRetrievalError` |
| `test_malformed_service_info_returns_sanitized_502_fail` | Failure | Embedding `/v1/service-info` response malformed | 502 with structured sanitized error code |
| `test_resolution_validation_fails_closed_on_unaccounted_candidate_fail` | Failure | Candidate omitted from entries, drops, and clamps | `ValueError("keyword outcomes do not account for every evaluated candidate")` |
| `test_candidate_with_non_finite_cosine_is_dropped_fail` | Failure | Candidate raw cosine evaluates to NaN | Candidate recorded as `dropped_gate_failed`, never admitted |

