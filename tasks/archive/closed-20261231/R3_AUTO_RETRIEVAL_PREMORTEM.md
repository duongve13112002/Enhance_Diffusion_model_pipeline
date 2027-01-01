> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue: R3 Automatic Reference Retrieval & Reference-Aware Editor Prompting (Packages A2 & A3)

This pre-mortem attack catalogue evaluates the coupled work packages **A2** (Knowledge Service: raw-cosine threshold, per-keyword top-k, multi-keyword bundle freeze, scoped service identity, sha256-bound blob transfer) and **A3** (Correction Pipeline: ledger ENTITY keywords & prompt facet extraction, retrieval client, VLM reference audit, trigger modes, deterministic per-route allocation, prompt recompilation, verifier projection identity check).

---

## Class 1: Unicode and Spelling

### ATK-UNI-01: Canonical Decomposition (NFD) in Prompt vs Precomposed (NFC) in Knowledge Index
- **Class:** 1. Unicode and spelling
- **Scenario (Inputs):** The user prompt contains Vietnamese diacritics in NFD (decomposed Unicode, e.g., `cảnh sát` encoded with `a` + combining hook above `\u0309`). The knowledge store index contains curator-approved records normalized in NFC (precomposed `\u1ea3`). The planner extracts the ENTITY keyword and facet `organization: "Cảnh sát giao thông"` in NFD.
- **Wrong Result:** `_normalized()` in `knowledge_index.py:769` only performs `" ".join(value.casefold().split())`, without Unicode normalization. Exact string comparison in `_facet_gate` fails (`_normalized(facet.value) != _normalized(context[name])`). The candidate's `ORGANIZATION_MATCH` gate fails with `GateState.FAIL`, dropping an authentic official uniform reference and falling back to text-only correction.
- **Fail-Closed Invariant:** All text inputs across ledger extraction, facet extraction, FTS5 queries, and gate evaluations must be normalized to Unicode Normalization Form C (`unicodedata.normalize("NFC", text)`) at system ingress boundaries before comparison or hashing. Allowlist: comparison must operate solely on canonical NFC-normalized, case-folded token sequences.
- **Test Idea:** Hypothesis property test generating paired random Vietnamese text strings in NFC and NFD, asserting that `_facet_gate` produces identical `GateState.PASS` outcomes for both representations.
- **Code Citation:** [`knowledge_index.py:707-709`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L707-L709), [`knowledge_index.py:768-770`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L768-L770).

---

### ATK-UNI-02: Homoglyph and Confusable Script Injection in Entity Keyword
- **Class:** 1. Unicode and spelling
- **Scenario (Inputs):** A user prompt or prompt-enhancement hint contains Cyrillic homoglyphs (e.g., Cyrillic small `а` `\u0430` and `о` `\u043e` substituting Latin `a` and `o` in `police`).
- **Wrong Result:** SQLite FTS5 lexical matching tokenizes the word as Cyrillic, producing 0 lexical hits. The embedding model (`Qwen3.5-Embedding`) tokenizes Cyrillic subwords differently, yielding an uncalibrated dense cosine vector below `min_dense_cosine`. The keyword is silently resolved as `no_match_above_threshold` and dropped, leaving a required object unreferenced.
- **Fail-Closed Invariant:** Keywords extracted from ledger ENTITY spans must be validated against a strict script allowlist (ASCII Latin + approved language diacritic ranges such as Vietnamese Latin Extended). Any homoglyph/confusable detection outside the active locale's allowed character set must trigger an explicit validation error or canonical transliteration before querying.
- **Test Idea:** Unit test submitting prompt strings with mixed Latin/Cyrillic homoglyphs, asserting that the retrieval client rejects or normalizes the token before passing it to the knowledge API.
- **Code Citation:** [`requirement_ledger.py:234-237`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/requirement_ledger.py#L234-L237), [`audit_plan.py:370-374`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/audit_plan.py#L370-L374).

---

### ATK-UNI-03: FTS5 Stemming / Lemmatization Failure on Plural Nouns
- **Class:** 1. Unicode and spelling
- **Scenario (Inputs):** Prompt states "two police motorcycles". The ledger ENTITY requirement text is "police motorcycles" (plural). The knowledge base has indexed the asset under "police motorcycle" (singular).
- **Wrong Result:** In SQLite FTS5 lexical ranking (`reference_retrieval.py:332`), the plural token fails exact prefix/BM25 matching. Because lexical score drops to 0, the fused score `(wL * 0.0 + wD * dense) / (wL + wD)` falls below the fused ranking cutoff or gets deprioritized beneath unrelated partial matches, even if raw cosine passes `min_dense_cosine`.
- **Fail-Closed Invariant:** The candidate selection gate must enforce that passing `min_dense_cosine` qualifies a candidate for threshold evaluation regardless of lexical zero-rank, and keyword generation must produce singularized lemma forms as search aliases alongside literal spans.
- **Test Idea:** Integration test with synthetic records indexed under singular nouns, querying with plural ENTITY ledger requirements, asserting that the candidate passes threshold and reaches `matched` status.
- **Code Citation:** [`reference_retrieval.py:332`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_retrieval.py#L332), [`reference_retrieval.py:343-346`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_retrieval.py#L343-L346), [`knowledge_index.py:587-604`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L587-L604).

---

### ATK-UNI-04: Vietnamese Tone Placement Dialectal Variation (Hòa vs Hoà)
- **Class:** 1. Unicode and spelling
- **Scenario (Inputs):** The prompt states `khu vực Hòa Bình` (traditional orthography: tone placed on `o`), whereas the curated knowledge record assertion metadata uses `Hoà Bình` (modern orthography: tone placed on `a`). Both are valid NFC strings in Python.
- **Wrong Result:** In `_facet_gate` ([`knowledge_index.py:707`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L707)), `_normalized("Hòa Bình") != _normalized("Hoà Bình")` evaluates to `False`. The mismatch is added to `conflicting`, causing `GateState.FAIL`. An authorized regional uniform reference is rejected as a jurisdiction mismatch.
- **Fail-Closed Invariant:** Structured facet values must be validated against a closed enumerated vocabulary allowlist (e.g., standard ISO/administrative codes or canonicalized Vietnamese geographic dictionaries), rather than unconstrained raw string equality.
- **Test Idea:** Unit test querying facet matches using both Vietnamese tone placement conventions across all 63 Vietnamese administrative divisions, asserting consistent `GateState.PASS`.
- **Code Citation:** [`knowledge_index.py:654-656`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L654-L656), [`knowledge_index.py:707-712`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L707-L712).

---

### ATK-UNI-05: Zero-Width Characters and Non-Breaking Whitespace in Prompt Spans
- **Class:** 1. Unicode and spelling
- **Scenario (Inputs):** A rich-text prompt contains non-breaking spaces (`\u00A0`) or zero-width joiners (`\u200D` / `\u200B`) inside an entity description: `"traffic\u200Bpolice\u00A0uniform"`.
- **Wrong Result:** Python's `.split()` without arguments splits on `\u00A0`, but leaves `\u200B` intact. The raw query string passed to `embed()` produces an embedding shifted by unseen subword tokens. Dense cosine drops below `min_dense_cosine`. Additionally, SQLite FTS5 fails to match the indexed phrase `"traffic police uniform"`.
- **Fail-Closed Invariant:** Prompt preprocessing must strip all non-printable Unicode categories (`\p{Cf}`, `\p{Cc}`) and normalize all whitespace variants (`\p{Zs}`) to standard ASCII spaces (`\u0020`) before ledger excerpt extraction and query dispatch.
- **Test Idea:** Hypothesis test fuzzing entity query strings with random zero-width characters and unusual whitespace, asserting that the sanitized query string matches the exact canonical representation.
- **Code Citation:** [`knowledge_production.py:596`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L596), [`reference_retrieval.py:328-330`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_retrieval.py#L328-L330).

---

### ATK-UNI-06: Case-Folding Collapse / Turkish Dotted-I in Role Facets
- **Class:** 1. Unicode and spelling
- **Scenario (Inputs):** An environment running in Turkish locale or processing Turkish/Azeri role facets executes `value.casefold()` where `I` maps to `ı` (dotless i) instead of `i`.
- **Wrong Result:** A role facet like `ADMINISTRATIVE` fails to match `administrative`, yielding `GateState.FAIL`.
- **Fail-Closed Invariant:** All string operations, regexes, and casing logic must explicitly use ASCII/invariant Unicode collation, completely decoupled from OS locale and environment variables.
- **Test Idea:** Unit test executing facet evaluation under forced `tr_TR.UTF-8` locale settings, asserting zero divergence in gate states.
- **Code Citation:** [`knowledge_index.py:768-770`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L768-L770).

---

## Class 2: Negation and Quantity

### ATK-NEG-01: Negated Entity in Prompt Generates Reference Query and ADD Proposal
- **Class:** 2. Negation and quantity
- **Scenario (Inputs):** User prompt: *"A security officer standing at a checkpoint, no hat, wearing summer uniform."* The ledger contains a `RequirementKind.NEGATIVE` requirement for *"no hat"*, but also extracts an ENTITY requirement for *"hat"*. A retrieval query runs for *"hat"*, passing `min_dense_cosine`. In `on_vlm_mismatch` mode, the audit observes no hat in the generated image, marks it `absent`, and triggers an `add` edit proposal with the retrieved reference hat.
- **Wrong Result:** The editor receives an image of a hat as `<image2>` and paints a hat onto the officer's head, directly violating the user's explicit negative requirement.
- **Fail-Closed Invariant:** Only positive ENTITY requirements (where `kind == RequirementKind.ENTITY` and no dependent or conflicting `RequirementKind.NEGATIVE` constraint exists) are permitted in the retrieval keyword list. Furthermore, `GateName.NO_NEGATED_CONSTRAINT_CONFLICT` must reject any candidate whose category or assertion facts intersect with prompt negated facts.
- **Test Idea:** Unit test providing a prompt with explicit negative objects ("no hat", "without sunglasses"), asserting that zero retrieval queries are issued for the negated concepts and zero reference bindings are generated.
- **Code Citation:** [`audit_plan.py:42-50`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/audit_plan.py#L42-L50), [`knowledge_index.py:662-667`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L662-L667), [`observation_audit.py:586-593`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/observation_audit.py#L586-L593).

---

### ATK-NEG-02: Reference Allocated to a REMOVE Edit Operation
- **Class:** 2. Negation and quantity
- **Scenario (Inputs):** An unwanted object exists in the generated image (e.g., an unauthorized patch on a sleeve). The ledger and planner formulate an edit with `operation = EditOperationKind.REMOVE`. However, because the keyword *"patch"* had retrieved a reference candidate, the allocator binds the reference to the edit.
- **Wrong Result:** The prompt compiler generates: *"Edit image 1. Put the patch from image 2 on the sleeve..."* instead of removing it, or the editor repaints the patch with the reference image rather than deleting it.
- **Fail-Closed Invariant:** Edit operation allowlist for reference attachment: reference bindings are strictly permitted ONLY on `EditOperationKind.REPLACE`, `EditOperationKind.ATTRIBUTE`, and `EditOperationKind.ADD` (for missing objects). References are strictly forbidden on `EditOperationKind.REMOVE` and `EditOperationKind.GLOBAL`.
- **Test Idea:** Unit test validating that passing an `EditOperationKind.REMOVE` edit with non-empty `reference_ids` fails validation in `AuditPlan`.
- **Code Citation:** [`audit_plan.py:105`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/audit_plan.py#L105), [`audit_plan.py:603-610`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/audit_plan.py#L603-L610), [`support_assembly.py:915-923`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L915-L923).

---

### ATK-NEG-03: Semantic Object Count Collapsing into Technical Reference Cap
- **Class:** 2. Negation and quantity
- **Scenario (Inputs):** Prompt: *"Generate three identical ceremonial guards in white uniforms."* The ledger records `RequirementKind.COUNT = 3`. The route reference cap is 2 (`max_reference_images = 2`). The allocator allocates 2 reference images for the keyword *"white uniform"*.
- **Wrong Result:** The prompt compiler writes: *"Dress the guards in image 1 using the uniform from image 2 and image 3"*, causing the editor to generate two guards instead of three, or to render one guard in uniform 2, one in uniform 3, and leave the third incorrect or omitted.
- **Fail-Closed Invariant:** Independence of semantic count and reference count: `RequirementKind.COUNT` must never be bounded or modulated by `policy.max_reference_images`. When multiple instances of an object share a single reference standard, exactly 1 reference image must be passed, with explicit prompt instruction specifying the multiplicity ("apply reference <image2> to all three guards").
- **Test Idea:** Integration test with a prompt specifying count > cap, verifying that the compiled prompt preserves the required count while strictly adhering to the technical reference cap.
- **Code Citation:** [`audit_plan.py:44`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/audit_plan.py#L44), [`N058-editor-reference-prompting.md:95-97`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/N058-editor-reference-prompting.md#L95-L97).

---

### ATK-NEG-04: Multi-Reference Allocation ($k > 1$) for Plural Objects Causes Chimeric Feature Bleeding
- **Class:** 2. Negation and quantity
- **Scenario (Inputs):** Prompt: *"Two vintage military radios on the table."* The allocator fills $k=2$ for the single keyword *"vintage military radio"*, sending candidate A (green 1940s field radio) as image 2 and candidate B (tan 1960s vehicular radio) as image 3.
- **Wrong Result:** The prompt compiler emits: *"Put the vintage military radios from image 2 and image 3 on the table."* The diffusion model mixes visual features from both references, generating physically impossible hybrid radios, or replaces both with copies of image 2.
- **Fail-Closed Invariant:** Multi-reference consistency invariant: If $k > 1$ references are allocated to a single keyword, all allocated candidates must share identical variant identity attributes, OR the prompt compiler must emit distinct per-instance discriminators. Otherwise, allocation must clamp to top-1 for that keyword.
- **Test Idea:** Unit test validating that when candidate A and candidate B have conflicting variant assertions, the allocator refuses $k > 1$ and keeps only candidate A.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.6`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L121-L136), [`N058-editor-reference-prompting.md:109`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/N058-editor-reference-prompting.md#L109).

---

### ATK-NEG-05: Leakage of Negative Reference Role into Editor Input
- **Class:** 2. Negation and quantity
- **Scenario (Inputs):** A knowledge store contains a record with `ReferenceRole.NEGATIVE_EXAMPLE` (an illustration of an unauthorized, counterfeit badge style). A dense search for *"security badge"* matches it above threshold.
- **Wrong Result:** The record enters `editor_projection` because the projection logic failed to filter against `EDITOR_INPUT_ROLES`. The prompt compiler instructs the editor to apply the counterfeit badge to the image.
- **Fail-Closed Invariant:** Editor projection role allowlist: An asset can enter `editor_projection` if and only if its binding role is an element of `EDITOR_INPUT_ROLES` (`BINDING_STANDARD`, `IDENTITY_REFERENCE`, `COMPONENT_EVIDENCE`, `ILLUSTRATION`, `PLACEMENT_GUIDE`). `ReferenceRole.NEGATIVE_EXAMPLE` must be strictly restricted to `verifier_projection` with `BindingStrength.MUST_NOT_MATCH`.
- **Test Idea:** Unit test verifying that a candidate with `ReferenceRole.NEGATIVE_EXAMPLE` is excluded from `editor_projection` and `cloud_editor_projection`.
- **Code Citation:** [`references.py:91-99`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/references.py#L91-L99), [`reference_bundles.py:411-416`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L411-L416).

---

### ATK-NEG-06: Negated Sub-Clause Inside Compound Prompt Span
- **Class:** 2. Negation and quantity
- **Scenario (Inputs):** Prompt: *"A police officer in summer uniform without raincoat."* The ledger extraction groups the phrase into a single ENTITY requirement: *"summer uniform without raincoat"*.
- **Wrong Result:** Dense embedding matches records for "police raincoat" because "raincoat" appears prominently in the text. The reference raincoat image is retrieved, passing threshold.
- **Fail-Closed Invariant:** Syntactic negation splitting: Extraction must parse compound noun phrases and isolate prepositional negative clauses (`without X`, `excluding Y`, `no Z`), converting them into distinct negative ledger constraints and stripping them from positive entity query strings.
- **Test Idea:** Unit test checking query extraction for spans containing "without [noun]", asserting that the query string passed to `embed()` excludes the negated noun phrase.
- **Code Citation:** [`requirement_ledger.py:25-32`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/requirement_ledger.py#L25-L32), [`knowledge_production.py:596`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L596).

---

## Class 3: Identity and Binding

### ATK-ID-01: Ledger Hash Mismatch between Job Ingestion and Bundle Freeze
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** A job is ingested with ledger $L_1$ (`ledger_sha256 = H_1`). Prior to retrieval, an asynchronous prompt-enhancement pass updates the ledger to $L_2$ (`ledger_sha256 = H_2`). The auto-freeze endpoint is called with $H_1$.
- **Wrong Result:** The bundle binds $H_1$, but downstream execution references $L_2$. `_validate_reference_requirement_scope` in [`reviewed_authorizations.py:1326`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reviewed_authorizations.py#L1326) detects scope mismatch and raises an authorization error, or worse, references approved for $L_1$ are bound to mismatched requirements in $L_2$.
- **Fail-Closed Invariant:** Strict cryptographic binding: The auto-freeze request must require the exact canonical SHA-256 hash of the active job's ledger, and `reference_pipeline.py:141` must verify `bundle.ledger_sha256 == job.ledger_sha256`. Any discrepancy fails closed with `InputRefusalCode.BUNDLE_IDENTITY`.
- **Test Idea:** Integration test modifying a single requirement attribute in the ledger after bundle freeze, asserting that `bind_schema_06_request` rejects the job with `BUNDLE_IDENTITY`.
- **Code Citation:** [`reference_bundles.py:318-320`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L318-L320), [`reference_pipeline.py:138-146`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_pipeline.py#L138-L146), [`reviewed_authorizations.py:957-961`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reviewed_authorizations.py#L957-L961).

---

### ATK-ID-02: Dense Embedding Model Identity Drift across Index and Query
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** The knowledge index snapshot was computed using `Qwen3.5-Embedding` (revision `v1.0.0`, 1024-dim). The knowledge runtime configuration is updated to use `bge-large-en-v1.5` (1024-dim) without re-indexing the store.
- **Wrong Result:** Dense vectors exist in completely different latent spaces. Raw cosine similarities between query vectors and document vectors produce meaningless dot products that arbitrarily cross `min_dense_cosine`, retrieving completely unrelated references.
- **Fail-Closed Invariant:** The snapshot descriptor must bind `(embedding_model_id, revision_id, dimensions, instruction_hash)`. Before query embedding, `_validate_embedding_result` must verify that the runtime embedding model's full tuple matches the snapshot's descriptor exactly.
- **Test Idea:** Unit test calling `retrieve()` with an embedding model ID different from the active snapshot's embedded descriptor, asserting immediate refusal with `KnowledgeApiError(409, "embedding_model_mismatch")`.
- **Code Citation:** [`knowledge_production.py:601-606`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L601-L606), [`reference_retrieval.py:326-330`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_retrieval.py#L326-L330).

---

### ATK-ID-03: Threshold Set Digest Tampering or Profiling Omission
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** A client sends an auto-freeze request specifying an override `min_dense_cosine = 0.1` instead of the calibrated profile value `0.65`.
- **Wrong Result:** Noise records pass threshold and enter the frozen bundle, corrupting editor prompting with low-confidence references.
- **Fail-Closed Invariant:** Threshold parameters must be service-side profile constants bound to a cryptographic `threshold_set_digest = sha256(min_dense_cosine, min_fused_score, embedding_model_rev)`. The client cannot supply threshold values; the frozen bundle must embed the service's verified `threshold_set_digest`.
- **Test Idea:** Unit test submitting a bundle freeze request with client-supplied threshold fields, asserting that the service ignores client values and binds the verified profile digest.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.2-3.3`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L80-L98), [`reference_bundles.py:190-200`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L190-L200).

---

### ATK-ID-04: In-Transit Reference Blob Tampering / Truncation
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** The correction client fetches reference image bytes from the knowledge service blob endpoint. A proxy or network hiccup corrupts or truncates the byte stream.
- **Wrong Result:** If the client accepts the bytes without checking the hash, corrupted or incomplete image bytes are sent to the editor, causing decoding errors or distorted image synthesis.
- **Fail-Closed Invariant:** Cryptographic integrity check: After fetching blob bytes over the network, the client must compute `hashlib.sha256(blob_bytes).hexdigest()` and assert that it equals `entry.reference_sha256` from the frozen bundle before instantiating `ReferenceImageEvidence`.
- **Test Idea:** Integration test mocking blob transfer to flip a single byte in the payload, asserting that the client raises an integrity error and marks the reference as dropped.
- **Code Citation:** [`reference_bundles.py:340`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L340), [`reference_pipeline.py:141-146`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_pipeline.py#L141-L146), [`support_assembly.py:954`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L954).

---

### ATK-ID-05: Cross-Keyword Duplicate Asset Slot Desynchronization
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** Keyword 1 ("police badge") and Keyword 2 ("police cap") both retrieve the same image asset `asset_001` (an overview photo showing both badge and cap).
- **Wrong Result:** `support_assembly.py:915` deduplicates assets via `ordered_assets = tuple(dict.fromkeys(...))`. The editor receives only one reference image (`image 2`). However, if the prompt compiler naive indexer assigns `image 2` to the badge and `image 3` to the cap, the prompt references `image 3` which was never uploaded!
- **Fail-Closed Invariant:** Prompt compiler slot bijection invariant: The prompt compiler's reference ordinals ($2 \dots N$) must strictly correspond to the deduplicated, sent asset list. If an asset satisfies multiple keywords, it must map to the same image index in the prompt (e.g., *"the badge and cap shown in image 2"*). An index must never be emitted for an unsent or duplicate slot.
- **Test Idea:** Unit test generating a plan where two distinct requirements reference the same asset ID, verifying that the compiled prompt references only image 2 for both and passes exactly 1 reference image to the editor.
- **Code Citation:** [`support_assembly.py:915-917`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L915-L917), [`support_assembly.py:935-938`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L935-L938), [`reviewed_authorizations.py:1316-1327`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reviewed_authorizations.py#L1316-L1327).

---

### ATK-ID-06: Curator-Unapproved / Draft Record Ingestion via Race Condition
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** A curator record is in `DRAFT` state or undergoes an unapproved edit while retrieval is executing.
- **Wrong Result:** An unverified or conflicting asset is frozen into the bundle and dispatched to an editor.
- **Fail-Closed Invariant:** Double-checked verification of review state: During `_freeze_bundle_serialized`, every candidate's asset and assertion IDs must be verified against `store.list_current()` to ensure `head.lifecycle_state is KnowledgeLifecycleState.ACTIVE` and `head.review.state is ReviewState.APPROVED`. Any draft or open conflict must fail closed with HTTP 409.
- **Test Idea:** Unit test attempting to freeze a bundle that references an asset whose store record is in `ReviewState.IN_REVIEW`, asserting that freeze raises `KnowledgeApiError(409, "evidence_not_current")`.
- **Code Citation:** [`knowledge_production.py:774-785`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L774-L785), [`knowledge_production.py:766-772`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L766-L772).

---

### ATK-ID-07: Cloud Projection Leak: Reference Without `SEND_TO_CLOUD` Sent to Gemini
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** An asset has rights policy: `USE_AS_EDITOR_INPUT = GRANTED`, but `SEND_TO_CLOUD = DENIED`. The correction job routes to Gemini (a cloud-hosted editor).
- **Wrong Result:** Private, on-premise reference images are transmitted to Google's cloud API, violating data sovereignty and contract rights.
- **Fail-Closed Invariant:** Destination projection binding: When dispatching to any cloud endpoint, the pipeline must strictly bind `bundle.cloud_editor_projection`. If `_may_enter_cloud()` evaluates to `False`, the reference must be omitted from cloud allocation. If no references remain, the cloud route must execute text-only.
- **Test Idea:** Integration test submitting a request with a local-only reference to the Gemini route, asserting that `cloud_editor_projection` is empty and zero reference images are transmitted in the Gemini API payload.
- **Code Citation:** [`reference_bundles.py:419-423`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L419-L423), [`reference_pipeline.py:162-164`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_pipeline.py#L162-L164), [`references.py:459-464`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/references.py#L459-L464).

---

### ATK-ID-08: Privilege Escalation: Correction Service Identity Accessing Curator Endpoints
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** A compromised or buggy correction service client uses its service credentials to invoke curator routes such as `POST /knowledge-v1/index/builds` or `POST /knowledge-v1/bundles` (curator manual freeze).
- **Wrong Result:** Automated correction tasks modify the knowledge store index, bypass curator review, or trigger arbitrary index rebuilds.
- **Fail-Closed Invariant:** Strict role-based principal separation: The knowledge API must enforce two distinct authentication scopes: `curator_identity` and `service_identity`. The service identity must be authorized ONLY on `POST /knowledge-v1/auto-retrieval-bundle` and `GET /knowledge-v1/blobs/{blob_id}`. All other endpoints must return HTTP 403.
- **Test Idea:** Unit test invoking curator index activation and store mutation endpoints with `correction_retrieval` service credentials, asserting HTTP 403 Forbidden on all calls.
- **Code Citation:** [`knowledge_api.py:740-745`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_api.py#L740-L745), [`knowledge_api.py:1473-1485`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_api.py#L1473-L1485).

---

### ATK-ID-09: Verifier Projection Identity Disconnection
- **Class:** 3. Identity and binding
- **Scenario (Inputs):** An editor successfully applies a reference uniform from `editor_projection`. However, the visual verifier is provided with the full candidate bundle or editor input images without `verifier_projection` binding.
- **Wrong Result:** `visual_composition.py:469-480` passes editor references to the verifier, ignoring `verifier_references`. Negative references or verification-only standards are never checked, or the verifier validates the wrong asset identity.
- **Fail-Closed Invariant:** Verifier evidence binding: The visual verification stage must strictly consume `bound_context.verifier_references` (which includes `VERIFICATION_ONLY` standards and maps directly to the active requirement).
- **Test Idea:** Unit test asserting that `bound_context.verifier_references` is populated and consumed by the visual verifier step, verifying that a mutated reference asset triggers `NEEDS_REVIEW`.
- **Code Citation:** [`reference_pipeline.py:170-172`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_pipeline.py#L170-L172), [`R3_AUTO_RETRIEVAL_CODEMAP.md:55`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_CODEMAP.md#L55).

---

## Class 4: Concurrency and Lifecycle

### ATK-CON-01: Index Snapshot Activation Mid-Multi-Keyword Retrieval
- **Class:** 4. Concurrency and lifecycle
- **Scenario (Inputs):** A correction request queries two keywords: `keyword_1` and `keyword_2`. While the knowledge service is processing `keyword_1`, a curator activates a new snapshot $S_2$ via `POST /knowledge-v1/index/builds/{id}/activate`. `keyword_2` is then evaluated against $S_2$.
- **Wrong Result:** `build_frozen_reference_bundle` detects candidates with differing `snapshot_id` values and crashes with `ReferenceBundleError("a bundle cannot mix retrieval snapshots")` ([`reference_bundles.py:217`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L217)), failing an innocent user correction request.
- **Fail-Closed Invariant:** Atomic snapshot transaction: A multi-keyword retrieval and freeze transaction must capture and hold an explicit reference lock on `self._active` at the start of the request, executing all keyword queries and bundle freezing against that identical snapshot instance.
- **Test Idea:** Concurrency test simulating an index activation while a 5-keyword retrieval is in flight, verifying that all candidates in the frozen bundle originate from a single snapshot without error.
- **Code Citation:** [`knowledge_production.py:569-576`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L569-L576), [`reference_bundles.py:215-217`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L215-L217).

---

### ATK-CON-02: Bundle Rights Expiration Mid-Job Execution
- **Class:** 4. Concurrency and lifecycle
- **Scenario (Inputs):** A candidate has a rights policy expiring in 30 seconds (`expires_at = now + 30s`). The bundle is frozen with `expires_at = candidate.expires_at`. The VLM audit and route preparation take 40 seconds. When the job invokes `bind_schema_06_request` before editor execution, `evaluated_at >= bundle.expires_at`.
- **Wrong Result:** `reference_pipeline.py:151` raises `ReferencePipelineError` with `BUNDLE_EXPIRED`, aborting the pipeline after expensive VLM audit computation.
- **Fail-Closed Invariant:** Minimum validity horizon: During candidate evaluation, any rights policy whose `expires_at` is less than `now + job_timeout_budget + expiry_buffer` (e.g., minimum 300 seconds) must be rejected with `rights_policy_expiring_soon`.
- **Test Idea:** Unit test generating a candidate whose rights expire in 10 seconds, asserting that `build_frozen_reference_bundle` excludes it or rejects the bundle.
- **Code Citation:** [`reference_bundles.py:301`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_bundles.py#L301), [`reference_pipeline.py:151-155`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_pipeline.py#L151-L155), [`references.py:431-432`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/references.py#L431-L432).

---

### ATK-CON-03: Job Retry Nondeterminism and Race Condition on Auto-Freeze
- **Class:** 4. Concurrency and lifecycle
- **Scenario (Inputs):** A transient network failure causes the correction runner to retry job $J$. The first attempt initiated a freeze; the second attempt calls `freeze_bundle` concurrently with a new timestamp or floating-point score drift.
- **Wrong Result:** If idempotency key handling is omitted or unkeyed by job ID, two conflicting bundles are created for the same job, leading to cache thrashing and evidence hash mismatches.
- **Fail-Closed Invariant:** Strict operation idempotency: The auto-freeze endpoint must enforce an `Idempotency-Key` header deterministically formatted as `f"auto-{job_id}-{ledger_sha256}"`. Subsequent calls within the operation window must return the identical frozen bundle.
- **Test Idea:** Concurrent test issuing two identical auto-freeze requests with the same `Idempotency-Key` concurrently, verifying that exactly one bundle is constructed and both callers receive identical payloads and digests.
- **Code Citation:** [`knowledge_api.py:1499-1506`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_api.py#L1499-L1506), [`knowledge_production.py:670-688`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L670-L688).

---

### ATK-CON-04: Cancellation During Blob Transfer Leaves Incomplete File in Cache
- **Class:** 4. Concurrency and lifecycle
- **Scenario (Inputs):** While the correction client is streaming a 5 MB reference blob from the knowledge service, the client's parent request is cancelled (`asyncio.CancelledError`).
- **Wrong Result:** The client leaves a partial file on disk under `.cache/references/{sha256}.tmp` or renames an unverified partial file into the cache, corrupting future runs.
- **Fail-Closed Invariant:** Atomic write-and-rename: Streamed blobs must be written to an isolated temporary file with a unique PID/UUID suffix, verified against `expected_sha256`, and atomically renamed to the destination cache path only upon successful completion. Cancelled transfers must immediately clean up temporary files.
- **Test Idea:** Unit test cancelling an asynchronous blob download mid-stream, verifying that no corrupted artifact remains in the cache directory and underlying file handles are closed.
- **Code Citation:** [`reference_retrieval.py:395-403`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_retrieval.py#L395-L403), [`knowledge_production.py:573-579`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L573-L579).

---

### ATK-CON-05: Worker Starvation When Retrieval and Audit Compete for CPU/GPU Threads
- **Class:** 4. Concurrency and lifecycle
- **Scenario (Inputs):** Under concurrent load, multiple correction tasks trigger Qwen3.5-2B VLM audit calls while simultaneously calling SQLite FTS5 and embedding inference in the knowledge service.
- **Wrong Result:** SQLite locks or CPU thread pool saturation causes `retriever.retrieve_async()` to exceed `deadline_monotonic`, raising `KnowledgeApiError(504, "retrieval_timeout")`.
- **Fail-Closed Invariant:** Cooperative task yielding and bounded deadline isolation: Retrieval SQLite operations must execute in dedicated non-blocking thread pools with explicit timeouts, and timeout errors must fail closed without crashing background threads.
- **Test Idea:** Load test running concurrent retrieval requests with synthetic thread contention, verifying that timed-out tasks cleanly release SQLite locks.
- **Code Citation:** [`knowledge_production.py:586-590`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L586-L590), [`knowledge_production.py:616-619`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L616-L619).

---

## Class 5: Protocol and Platform

### ATK-PRO-01: Unencrypted HTTP or Non-Loopback Service Key Transmission
- **Class:** 5. Protocol and platform
- **Scenario (Inputs):** The knowledge service is deployed on a remote machine (e.g., GPU cluster `192.168.1.100`), but the correction client is configured with `http://192.168.1.100:8000` and transmits `Authorization: Bearer <service_key>`.
- **Wrong Result:** The secret service key and reference images traverse the local network in plaintext, violating Rule 8 and compromising credentials.
- **Fail-Closed Invariant:** Transport security invariant: The retrieval client must assert that any target URL whose host is not loopback (`localhost`, `127.0.0.1`, `::1`) strictly utilizes the `https://` protocol. Non-HTTPS remote requests must be refused prior to dispatch.
- **Test Idea:** Unit test configuring the client with `http://remote-server:8000`, asserting that client initialization or request dispatch raises a configuration refusal error.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.3`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L91-L93), Rule 8 of `AGENTS.md`.

---

### ATK-PRO-02: Path Traversal Attack in Reference Blob Identifier
- **Class:** 5. Protocol and platform
- **Scenario (Inputs):** A malicious actor or compromised record injects a `reference_asset_id` formatted as `../../.secrets/qwen_credentials.json` into a blob read route `GET /knowledge-v1/blobs/{blob_id}`.
- **Wrong Result:** The knowledge service resolves the relative path outside the project storage root and streams sensitive system files to the client.
- **Fail-Closed Invariant:** Strict path containment and regex validation: `blob_id` must match `^[a-zA-Z0-9_-]{1,64}$`. Resolved filesystem paths must be verified using `resolved_path.is_relative_to(trusted_blobs_root)` before opening.
- **Test Idea:** Unit test querying `GET /knowledge-v1/blobs/..%2F..%2Fsecrets%2Ftest`, asserting HTTP 400/404 and zero file access outside `models/` or `data/blobs`.
- **Code Citation:** [`knowledge_api.py:1505`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_api.py#L1505), [`knowledge_production.py:641-645`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L641-L645).

---

### ATK-PRO-03: Oversized Reference Blob Causing Out-of-Memory Crash
- **Class:** 5. Protocol and platform
- **Scenario (Inputs):** A curated asset contains an uncompressed 100 MB TIFF or raw image. The correction service attempts to download the blob into memory.
- **Wrong Result:** Memory exhaustion (OOM) on the 8 GB development machine, causing immediate process termination.
- **Fail-Closed Invariant:** Strict Content-Length and streaming limit: The blob fetch client must check `Content-Length <= max_blob_bytes` (e.g., 10 MB) and stream bytes through a counting reader that aborts immediately if cumulative byte count exceeds `max_blob_bytes`.
- **Test Idea:** Integration test mocking a blob endpoint returning an infinite or 50 MB byte stream, verifying that the client aborts with a size violation error without exhausting memory.
- **Code Citation:** [`knowledge_production.py:646`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_production.py#L646).

---

### ATK-PRO-04: Content-Type Confusion / Polyglot Payload Ingestion
- **Class:** 5. Protocol and platform
- **Scenario (Inputs):** A blob passes SHA-256 verification, but contains an HTML file, SVG XML, or a disguised executable rather than raster image bytes (JPEG/PNG).
- **Wrong Result:** Diffusers or PIL throws an unhandled decoder exception, crashing the editor adapter mid-run, or triggering unpredictable behavior in downstream C-libraries.
- **Fail-Closed Invariant:** Raster format validation allowlist: The blob ingestion pipeline must decode image headers using a strict allowlist of formats (`{"JPEG", "PNG"}`) and assert valid dimensions (`min_dim <= width, height <= max_dim`) immediately upon download.
- **Test Idea:** Unit test sending an SVG file or random ASCII text with a valid SHA-256 hash, asserting that blob validation raises a format refusal error before passing the image to any editor.
- **Code Citation:** [`openai_images_editor.py:1103-1145`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/openai_images_editor.py#L1103-L1145), [`support_assembly.py:912`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L912).

---

### ATK-PRO-05: Windows vs Linux Backslash Separator Injection in Asset Identifiers
- **Class:** 5. Protocol and platform
- **Scenario (Inputs):** An asset is curated on Windows with a composite key containing backslashes: `uniforms\vietnam\asset_01`. The ID is sent across HTTP to a Linux server.
- **Wrong Result:** On Linux, backslashes are treated as literal filename characters rather than path separators, causing 404 Not Found errors or creating malformed nested directories on disk.
- **Fail-Closed Invariant:** Protocol-level identifier allowlist: Asset, record, and bundle identifiers must be strictly alphanumeric with hyphens and underscores (`^[a-zA-Z0-9_-]+$`). Backslashes and slashes are strictly forbidden in identifier strings.
- **Test Idea:** Unit test asserting that attempting to create or query a record with backslashes in its identifier raises a validation error.
- **Code Citation:** Rule 4 of `AGENTS.md`, [`knowledge_api.py:1505`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_api.py#L1505).

---

### ATK-PRO-06: Shared Filesystem Fallback Assumption
- **Class:** 5. Protocol and platform
- **Scenario (Inputs):** A developer attempts to optimize reference transfer by passing a local disk path (e.g., `D:\Project\models\asset.png`) in the bundle payload instead of streaming bytes over HTTP.
- **Wrong Result:** When deployed across separate hosts (e.g., knowledge service on dev machine, editor on GPU server), the path does not exist, causing fatal file access failures.
- **Fail-Closed Invariant:** Decoupled network protocol invariant: The bundle schema must never contain local filesystem paths. All image assets must be referenced strictly by abstract IDs and SHA-256 digests, retrievable solely via versioned HTTP endpoints.
- **Test Idea:** Contract test verifying that `FrozenReferenceBundle` serialization contains zero filesystem paths or absolute URI file schemes.
- **Code Citation:** Rule 8 of `AGENTS.md`, [`R3_AUTO_RETRIEVAL_DESIGN.md:3.3`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L97-L98).

---

## Class 6: Failure Paths

### ATK-FAIL-01: Knowledge Service Outage Blocking Text-Only Correction
- **Class:** 6. Failure paths
- **Scenario (Inputs):** The knowledge service is down (503 Service Unavailable or connection refused). A user submits a correction request requiring edits for counts, colors, and missing objects. `correction.references.mode` is set to `auto`.
- **Wrong Result:** The correction pipeline crashes with an unhandled network error, refusing to edit the image text-only.
- **Fail-Closed Invariant:** Graceful degradation invariant: When `references.mode == auto`, a knowledge service failure must be caught, recorded in diagnostics as `references_unavailable`, and the pipeline must proceed cleanly in text-only mode with zero references allocated. It must NEVER fake a match or abort the entire job.
- **Test Idea:** Integration test with the knowledge service endpoint disabled, asserting that the correction pipeline completes successfully text-only and logs `references_unavailable`.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:1.4`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L19), [`R3_AUTO_RETRIEVAL_DESIGN.md:4`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L159).

---

### ATK-FAIL-02: Partial Bundle Fetch Failure Drops Record Without Trace
- **Class:** 6. Failure paths
- **Scenario (Inputs):** A bundle is frozen with two keywords: `uniform` (asset 1) and `badge` (asset 2). Asset 1 downloads successfully, but asset 2 returns 404 or fails SHA-256 validation.
- **Wrong Result:** Asset 2 is omitted from upload, but the prompt compiler was not notified, causing the prompt to emit: *"Place the badge from image 3..."* when only image 1 and image 2 exist.
- **Fail-Closed Invariant:** Atomic re-allocation and drop recording: Any asset that fails to download or verify must be formally marked as `dropped_by_fetch_error`. The allocator and prompt compiler must be re-executed on the reduced set of verified assets, ensuring image ordinals strictly match sent images.
- **Test Idea:** Integration test mocking a 404 error on the second asset download, asserting that the second keyword is recorded as dropped and the compiled prompt contains zero references to an unsent image index.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.5-3.6`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L110-L136), [`N058-editor-reference-prompting.md:101-102`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/N058-editor-reference-prompting.md#L101-L102).

---

### ATK-FAIL-03: VLM Reference Audit Omits an Input Keyword
- **Class:** 6. Failure paths
- **Scenario (Inputs):** The audit submits the source image and references for three keywords: `uniform`, `hat`, and `shoes`. Qwen3.5-2B returns JSON judgments for `uniform` and `hat`, but hallucinates or truncates, omitting `shoes`.
- **Wrong Result:** The pipeline defaults missing judgments to `matches` (no-op) or raises an unhandled KeyError, silently dropping an unfulfilled requirement.
- **Fail-Closed Invariant:** Strict audit coverage check: The audit parser must assert that every input keyword has an explicit judgment in `{"matches", "mismatch", "absent"}`. Any missing keyword must trigger a bounded schema repair attempt, and if unresolved, fail closed with `audit_coverage_incomplete`.
- **Test Idea:** Unit test mocking a VLM audit response that omits one keyword, verifying that the audit component refuses the response and triggers schema repair.
- **Code Citation:** [`audit_plan.py:591-602`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/audit_plan.py#L591-L602), [`observation_audit.py:586-593`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/observation_audit.py#L586-L593).

---

### ATK-FAIL-04: Visual Verifier Identity Failure Silently Overridden by Technical Preservation
- **Class:** 6. Failure paths
- **Scenario (Inputs):** The editor applies a reference uniform, but alters the color shade or collar style. Technical preservation checks pass. However, visual verification against `verifier_projection` judges reference identity as a mismatch.
- **Wrong Result:** The system flags overall status as `PASSED`, delivering an inaccurate uniform edit to the user.
- **Fail-Closed Invariant:** Verifier identity gate veto: A failed reference identity check in the visual verifier must immediately produce `NEEDS_REVIEW`, never `PASSED`.
- **Test Idea:** Integration test mocking a visual verifier response with `identity_match = False`, asserting that the job terminal status is `NEEDS_REVIEW`.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.7`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L143-L149), [`references.py:405`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/references.py#L405).

---

### ATK-FAIL-05: Route Fallback to Cap 0 (SDXL) Leaves Orphaned Reference Metadata
- **Class:** 6. Failure paths
- **Scenario (Inputs):** Primary route FLUX.2 Klein fails. The router falls back to SDXL inpainting. SDXL has `max_reference_images = 0`.
- **Wrong Result:** `support_assembly.py:919-923` checks `if request.evidence is not None and request.evidence.reference_images: return _SupportFailure(SupportStatus.NEEDS_REVIEW, "unreferenced_reference_evidence")`, or references are included in the SDXL request, which fails with `reference_limit_exceeded`.
- **Fail-Closed Invariant:** Clean reference stripping on zero-cap fallback: When falling back to a route with `cap == 0`, the allocation step must clear all allocated references, record all candidates as `dropped_by_route_cap`, and recompile the prompt using the editor's text-only no-reference template.
- **Test Idea:** Unit test executing route fallback from a 2-reference FLUX route to SDXL, verifying that SDXL receives 0 reference images, no index tags in its prompt, and status succeeds.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.5`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L119), [`support_assembly.py:918-923`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L918-L923), [`support_assembly.py:926-931`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L926-L931).

---

### ATK-FAIL-06: VLM Context Window Overflow on Multi-Reference Audit
- **Class:** 6. Failure paths
- **Scenario (Inputs):** A request has 4 keywords. The audit attempts to pass 1 source image + 4 high-resolution reference images to Qwen3.5-2B simultaneously on an 8 GB GPU.
- **Wrong Result:** CUDA OOM crash or unhandled token truncation that clips the system prompt or early image tokens.
- **Fail-Closed Invariant:** Bounded audit reference batching: Audit inputs must strictly adhere to `max_audit_reference_images` (profile default 2 on 8 GB). If keyword count exceeds this budget, the audit must partition requests across multiple sequential calls within `max_extra_vlm_calls`, or mark excess keywords as `unsupported` and fall back to text-only.
- **Test Idea:** Unit test verifying that when 4 references are available, the audit splits calls into two 2-reference batches without exceeding VLM context limits.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.4`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L101-L109), [`correction_production.py:631-657`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/correction_production.py#L631-L657).

---

### ATK-FAIL-07: Allocation Tie-Breaking Nondeterminism Leading to Prompt Mismatch
- **Class:** 6. Failure paths
- **Scenario (Inputs):** Keywords $K_1$ and $K_2$ have candidates with identical scores ($0.8500000$) competing for the final slot in a cap-1 route.
- **Wrong Result:** Python's standard sorting without stable secondary keys yields indeterminate ordering across architectures, causing different candidates to be picked between route attempts or prompt recompilation passes.
- **Fail-Closed Invariant:** Deterministic total ordering: Allocation sorting must use a strict composite key: `(-score, record_id, keyword_id)`.
- **Test Idea:** Hypothesis property test generating candidate sets with identical scores, asserting deterministic, reproducible allocation ordering across 100 iterations.
- **Code Citation:** [`R3_AUTO_RETRIEVAL_DESIGN.md:3.5`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md#L117), [`reference_retrieval.py:341-348`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reference_retrieval.py#L341-L348).

---

## The 6 Attacks Most Likely to Slip Through

1. **ATK-ID-05 (Cross-Keyword Duplicate Asset Slot Desynchronization):**
   *Why it slips through:* A single curated reference photograph frequently illustrates multiple entities (e.g., both a uniform cap and a badge). Current support assembly deduplicates assets to avoid uploading identical image bytes twice, but prompt compilers index references positionally. If the compiler increments image ordinals per keyword rather than per unique uploaded asset, the prompt will reference `<image3>` while the editor only received `<image1>` and `<image2>`. Every editor will either hallucinate or fail silently.

2. **ATK-FAIL-05 (Route Fallback to Cap 0 Leaving Orphaned Reference Evidence):**
   *Why it slips through:* In today's `dev.yaml`, SDXL has `max_reference_images: 0`. When FLUX fails and execution falls back to SDXL, existing code in [`support_assembly.py:919-922`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/support_assembly.py#L919-L922) explicitly raises `unreferenced_reference_evidence` if `evidence.reference_images` is non-empty while the plan has zero references. Unless the allocator explicitly clears and unbinds reference evidence upon fallback, the entire pipeline aborts instead of smoothly editing text-only.

3. **ATK-UNI-01 (NFC vs NFD Normalization in Vietnamese Diacritics):**
   *Why it slips through:* Vietnamese text entered from macOS or certain IME tools uses NFD, whereas web/corpus datasets use NFC. Standard Python string equality and `.casefold()` do NOT reconcile NFD with NFC. The failure is completely silent: FTS5 or facet matching simply yields zero hits, and the system quietly records `no_match_above_threshold` without an exception, depriving the editor of a valid reference.

4. **ATK-NEG-01 (Negated Prompt Entity Triggering Reference ADD Proposal):**
   *Why it slips through:* The VLM audit in `on_vlm_mismatch` mode inspects the source image. If the prompt specifies "no hat", the source image naturally has no hat. The VLM sees the reference hat, notes that a hat is `absent` in the source image, and triggers an `add_missing_object` proposal. The editor then paints a hat onto the character.

5. **ATK-ID-07 (Cloud Projection Leak on Gemini Route):**
   *Why it slips through:* Developers frequently test locally on SDXL/FLUX where all assets pass `USE_AS_EDITOR_INPUT`. When running against Gemini, if the route adapter selects references from the general `editor_projection` rather than `cloud_editor_projection`, assets lacking `SEND_TO_CLOUD` permission will be transmitted to Google's API, causing an undetected privacy and rights violation.

6. **ATK-CON-02 (Bundle Rights Expiration Mid-Job Execution):**
   *Why it slips through:* Bundles are frozen with the exact `expires_at` timestamp of their constituent rights policies. In automated pipelines, VLM inference on Qwen3.5-2B can take 30–60 seconds. If an asset's rights expire during the audit, the subsequent editor call in `reference_pipeline.py:151` fails closed with `BUNDLE_EXPIRED`, aborting after significant compute expenditure.

---

## Design Flaws and Ambiguities in R3_AUTO_RETRIEVAL_DESIGN.md

During the pre-mortem analysis, the following structural flaws and ambiguities were uncovered in [`R3_AUTO_RETRIEVAL_DESIGN.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/R3_AUTO_RETRIEVAL_DESIGN.md):

1. **Unstated Facets vs `GateState.UNKNOWN` Conflict:**
   - *Design Section 8 (Q1):* Stated that unstated facets are **unconstrained** and accepted with `facet_unconstrained`.
   - *Design Section 3.2:* States that candidates with an `UNKNOWN` gate are **dropped** (fail-closed).
   - *Current Code ([`knowledge_index.py:703`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/knowledge_index.py#L703)):* Explicitly marks any facet where `name not in context` as `GateState.UNKNOWN`!
   - *The Flaw:* If Section 3.2 drops all `UNKNOWN` gates, and current code marks omitted facets as `UNKNOWN`, then **any candidate with metadata attributes not explicitly typed in the user's prompt (e.g., season, era) will be dropped**! The design fails to specify that `_facet_gate` must evaluate unstated context facets as `GateState.PASS` with an unconstrained annotation rather than `UNKNOWN`.

2. **Bundle Scope vs Route Allocation in Authorization Contracts:**
   - *Design Section 3.3 & 3.5:* The knowledge service auto-freezes **ONE** multi-keyword bundle for the job (potentially containing 6–8 candidates across keywords). However, allocation to caps (e.g., cap = 2) is done **per route attempt** inside the correction service.
   - *Current Code ([`reviewed_authorizations.py:1346-1355`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/premortem-r3-retrieval/files/reviewed_authorizations.py#L1346-L1355)):* Enforces that `actual_bindings` in support evidence must match the **entire** `destination_references.editor_references` set (`set(actual_by_key) == set(expected_entries)`).
   - *The Flaw:* If the frozen bundle contains 6 candidates, but the active route's cap allocates only 2, `_validate_destination_references` will raise `authorization references do not match destination transfer rights` because only 2 of the 6 bundle references are present in evidence. The design does not reconcile how route-specific sub-allocations can satisfy the existing strict bundle authorization contract.

3. **Ambiguity in Keyword Tie-Breaking and Score Definition:**
   - *Design Section 3.5:* States: *"1. Take each keyword's top-1, sorted by score, descending. 2. If the keyword count exceeds the cap, keep the first cap keywords... 4. Break ties by score, then record id."*
   - *The Ambiguity:* A keyword does not have a single score or record ID—its candidates do. If keyword A's top candidate has score 0.85 and keyword B's top candidate has score 0.85, step 4 says "break ties by score, then record id". Does it mean candidate record ID? What if candidate A and candidate B have the same record ID (as in ATK-ID-05)? Furthermore, step 3 says "Fill remaining slots by score across the kept keywords' further candidates"—does this use raw cosine or hybrid fused score? If hybrid score is used, FTS5 lexical noise will distort the fill allocation.

4. **VLM Context Overflow and Budget Depletion Handling:**
   - *Design Section 3.4:* Mentions that if the audit cannot fit references on the 8 GB VLM, it *"splits per keyword within budget, or reports unsupported for the excess keywords. It never silently skips them."*
   - *The Flaw:* The design does not define what happens to a keyword reported as `unsupported` by the audit. Does it fall back to text-only correction? Does it cause the entire job to fail? If splitting requires 3 extra VLM calls and `max_extra_vlm_calls` is capped at 2, how does the audit prioritize which keyword to audit? The specification must define the fallback state machine for partial audit budget exhaustion.
