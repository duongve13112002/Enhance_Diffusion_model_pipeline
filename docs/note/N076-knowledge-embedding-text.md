# N076: Knowledge index embedding text (semantic projection)

Status: research and design only (Sonnet 5.5, 2026-10-10, base `12e6ecf`). No runtime code changed, no model loaded, no service started, no network used. Not independently reviewed. Related: [N059](N059-retrieval-calibration-and-evaluation.md) (section 3.3 predicted this risk; this note measures it), [N060](N060-embeddinggemma2-integration.md).

Evidence labels: **[doc]** model card or official document, **[code]** source inspection (file:line at base `12e6ecf`), **[meas]** offline measurement on the real package, **[assume]** assumption or proposal, **[not_run]** needs a model call.

## 1. Question and purpose

COLLECTOR a9 found that the index embeds the whole JSON of each asset record, so concept text is a tiny fraction of the embedded text. Generation retrieval (R-219, R-225) needs a query such as a concept name to land near the right reference. Questions: what exactly is embedded and searched, what the configured models expect, how large the problem is, and how to fix it without silently mixing old and new indexes.

## 2. Findings

### 2.1 What the index builds today [code]

| Item | Fact |
|---|---|
| Embedded records | Only `asset` records with an ACTIVE lifecycle, a rights policy that permits `index_text`, and at least one authoritative assertion produce documents (`knowledge_index.py:372-405`). One document per (asset, role): `record_id = "{asset_id}:{role}"`; all roles of one asset share one text (`:427-464`). `concept`, `assertion`, `source_document`, `publisher`, `provenance_activity`, `applicability`, `transfer_policy`, `rights_policy` are never embedded alone; they are joined into the asset text. `edge`, `asset_region`, `conflict` contribute nothing (regions and conflicts are filtered out at `:360`; edges are only validated at `:545`). |
| Text | `_searchable_text` (`knowledge_index.py:590-607`) is `canonical_json_bytes` (sorted keys, so section order is applicability, asset, domain, evidence, rights, transfer) of: domain, the full `asset` model dump, full applicability, transfer and rights payload dumps, and per assertion `{assertion, subject, source, publisher, provenance}` model dumps (`_join_assertion`, `:468-542`). |
| Dense | The same string goes to the embedding callback as `input_kind="document"` (`:289-295`). The Qwen backend adds no document prefix. |
| Lexical | The same string is inserted into SQLite FTS5 (`tokenize='unicode61'`) (`reference_retrieval.py:257-281`). The query is the set of `[^\W_]+` tokens, casefolded, quoted, joined with `OR` (`:629-632`); results are ordered by `bm25`, limited to `candidate_limit` (20 in `dev.yaml:1534`, `linux-h200.yaml:753`); the lexical score is `1/rank`, so rank 1 scores 1.0 whether or not the match is meaningful (`:689`). |
| Fusion | `fusion = (lexical_weight*lexical + dense_weight*(raw_cosine+1)/2) / (lexical_weight+dense_weight)`, weights 0.45 and 0.55 (`reference_retrieval.py:546-567`, `dev.yaml:1532-1533`). Order: fusion, raw cosine, record id. |
| Threshold | Eligibility in the automatic bundle is `raw_cosine >= min_dense_cosine` (0.42 in the committed profiles, decision 566, `dev.yaml:1766`; `knowledge_auto_bundles.py:613`), then gates, then at most `per_keyword_max_references`. Fusion never carries the threshold. |
| Query | `knowledge_production.py:1348` embeds the keywords with `input_kind="query"`; the Qwen backend wraps them as `Instruct: {instruction}\nQuery:{query}` with the configured instruction "Given an image-correction requirement, retrieve applicable authoritative reference evidence." (`dev.yaml:1447`). |

Callers of the text: (a) automatic bundles for both principals, `correction_retrieval` and `generation_retrieval` (`knowledge_production.py:1501` `score_records_async`, then `resolve_keyword`); the generation flow is `generation_retrieval.py:507-583`; (b) curator and public retrieval, `knowledge_production.py:795-810` (`retrieve_async`, no cosine threshold, fused rank, `request.limit`). Both read the same `searchable_text`, so one projection change affects both.

### 2.2 Index versioning today [code]

- `RECORD_TEXT_FORM: "canonical_json_v1"` (`knowledge_auto_bundles.py:92`) is a `Literal` constant copied into the bundle's threshold set and so into `threshold_set_digest` (`knowledge_production.py:1449`). It is **not** persisted with the index and **not** checked at activation.
- The persisted snapshot `_PersistedSnapshot` has `contract_version`, `descriptor` (snapshot id, database hash, records hash, embedding model and revision, dimensions, record count), `records` (including `searchable_text`) and `embedding_identity` (`knowledge_production.py:508-516`). `activate()` checks model, revision, dimensions, count and hashes only (`reference_retrieval.py:332-346`). `embedding_identity` includes the query and document prompt hashes, so a prompt change is caught for auto bundles (`knowledge_production.py:1339-1345`), but a change of the text form is not.
- Consequence [code, reasoned]: if the projection changes and a previously built `canonical_json_v1` index is restored from disk, it activates silently and is scored against queries under the new threshold set digest. That is the silent mixing the task forbids. It must be closed in the same change as the projection.

### 2.3 What the configured models expect [doc]

Both profiles configure `Qwen/Qwen3-Embedding-0.6B`, dimensions 1024, `max_length_tokens: 8192`, no prompt names (`dev.yaml:1442-1471`, `linux-h200.yaml:661-690`). Pinned local snapshot `models/embeddings/qwen3-embedding-0.6b-97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` (read: `README.md`, `config_sentence_transformers.json`, `1_Pooling/config.json`, `tokenizer.json`); libraries in the project `.venv`: transformers 5.17.0, tokenizers 0.23.2, torch 2.14.0+cu130.

| Topic | Model card or snapshot fact |
|---|---|
| Query | `Instruct: {task}\nQuery:{query}`; instruction recommended, "typically" +1% to 5% (README, "Usage" and tip). Stored sentence-transformers prompt `query`: "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:". |
| Document | "No need to add instruction for retrieval documents" (README code comments); sentence-transformers prompt `document` is the empty string. The card gives no recommended document structure; its examples are natural-language passages. |
| Length | Context length 32k (README table); the project caps at 8192 with `truncation=True` (`qwen_embedding_backend.py:299-302`). The tokenizer has no stored truncation side; the fast-tokenizer default is right-side truncation [assume, not tested], and the post-processor appends `<|endoftext|>` (`tokenizer.json` `TemplateProcessing`), which last-token pooling (`1_Pooling/config.json`, `pooling_mode_lasttoken: true`) relies on. |
| Dimension | Up to 1024; MRL 32-1024. Project uses 1024. |
| Thresholds | The card states none; one worked example shows relevant about 0.60-0.76, irrelevant about 0.14 (N059 section 3.1). Those ranges came from short natural passages and do not transfer to JSON documents. |

EmbeddingGemma 2 is not configured in any profile (`grep` of `configs/*.yaml` finds no use); only its role in design is relevant. Model card [doc]: 8,192-token context; documents are formatted `title: {title} | text: {content}`, `title: none` when absent, and the `Document` prompt applies `title: none` while a titled document must be formatted manually. In this project the prompt is server-owned (`input_kind_header_v1`, `embedding_families.py:179`), so the projection must stay family-neutral plain text and leave every prefix to the embedding service and its identity hash.

### 2.4 Measurement on the real package [meas]

Method: the real `knowledge-import.jsonl` (285 records) was read offline and the exact `_searchable_text` structure was rebuilt from the raw payloads (the importer's dumps, not the store, so the string is an equivalent reconstruction, not byte-verified against a built index). Lengths counted with the pinned Qwen3 and EmbeddingGemma `tokenizer.json` through `tokenizers` (no model weights loaded). "Semantic" leaves are `concept.preferred_label`, every `concept.labels` value, `assertion.object_or_value` and `source_document.title`, counted at every occurrence. Scripts were kept in the session scratchpad and deleted.

Record counts: 39 assets (all role `illustration`, all domain `other`, one assertion each, predicate `depicts`, selector `whole-image`), 39 each of rights, applicability, transfer, provenance, assertion and source document, 11 concepts, 1 publisher. No edge, region or conflict records.

| Measure (39 documents) | min | median | max |
|---|---|---|---|
| Characters | 3,255 | 3,386 | 3,606 |
| Qwen3 tokens | 1,039 | 1,131 | 1,287 |
| EmbeddingGemma tokens | 1,151 | 1,225 | 1,421 |
| Semantic characters (all occurrences) | 91 | 127 | 166 |
| Concept text only (preferred label plus label values), characters | 45 | 76 | 86 |
| Concept text only, Qwen3 tokens | 15 | 20 | 25 |

- Semantic share of the embedded text: median 3.7% of characters (concept-only 2.2%), about 20 of about 1,130 Qwen3 tokens. This reproduces the collector's "under 4%".
- Median section sizes in characters: evidence 1,776 (assertion 710, source 348, provenance 266, subject 242, publisher 142), rights 674, transfer 383, asset 321, applicability 170, domain 7. Rights holds licence id, attribution duties (a sentence with a URL) and rights holder. The assertion carries `sha256`, ids, reviewer ids and timestamps; the source document carries a `source_locator` URL; the asset carries `sha256`, `version_id` and a bundle path.
- Truncation: maximum 1,287 tokens against 8,192 (Qwen3) and 8,192 (Gemma): no semantic text is cut today. The risk is future records with many assertions; the sorted-key order puts `evidence` (where the subject concept lives) after `asset` and `applicability` and before `rights` and `transfer`, so right-side truncation would remove rights and transfer first, then evidence.
- All 39 texts are distinct (ids, hashes and licence differ), so near-duplicates of the same concept differ only by identifier noise, while the concept words are the shared signal. Under mean-like attention this noise is what a one-to-three word query is compared against [assume].
- Lexical, offline FTS5 replay with the production tokenizer and query form (32 distinct label queries, the 11 preferred labels plus label values; queries are the labels themselves, so this is an upper bound on lexical recall, not a quality estimate): every concept's assets rank in the lexical top-n for both the current JSON text and a label-only text (mean fraction 1.0). The current text lets a generic query token match more unrelated documents (wrong-concept documents matched per query: median 0 both, maximum 15 against 10 for a label-only text), and every matched document is ranked and scored `1/rank`.
- Dense cosine distribution, top-k hit rate and the effect on the 0.75 threshold: **[not_run]** (needs the embedding service). Nothing in this note claims how the cosine changes; N059 section 3.3 predicts compression and this note only supplies the measured dilution (3.7% semantic text).

## 3. Design

### 3.1 Principle

Embed only what a requester can mean; keep identity, rights, lifecycle and provenance in the gates and evidence, where they already live. Fail closed: a projection is an allowlist of fields. A field enters dense or lexical text only if named below; any new payload field is excluded until added.

### 3.2 Projection `semantic_text_v2` [assume]

One `searchable_text` per document, used for both dense and lexical (single field, so `RetrievalRecord` and its manifest hash keep their shape). Plain prose lines, newline-separated, no JSON, no key names, no model prefix. The same string is used for every role of an asset.

Per document, for each authoritative assertion in sorted `assertion_id` order, whose subject is a concept:

1. `concept.preferred_label`.
2. `Also known as: ` plus the other `concept.labels` **values** joined by `; `, de-duplicated by NFC plus casefold against the preferred label and each other, in a total order (NFC plus casefold, then code points, so `Mug`/`mug`/`MUG` keep `MUG` in every process and hash seed). Label **keys are never emitted**: in the real package they are opaque tokens (`query-2`, `query-3`), not language tags.
3. `Depicts: {object_or_value}` only when `predicate == "depicts"` (exact, case-sensitive), `object_or_value` is a string and it is not already present after the same folding. Every other predicate is omitted (a2, PM decision): the knowledge contract leaves `ReferenceAssertion.predicate` an open string with no vocabulary, the real package uses only `depicts` (39 of 39), and a free predicate name would let a locator, licence or hash value reach the text. Structured values are not rendered. Admitting another predicate means naming it in `SEMANTIC_PREDICATE_FRAMES` with a new projection version.
4. When the subject is an asset, steps 1 and 2 are skipped and only step 3 applies.

Then, once per document, from the applicability payload: one line `{facet_name}: {value}` for each facet whose state is `known` and whose name is in `SEMANTIC_FACET_NAMES`, in sorted name order. That set is exactly the vocabulary of `_FACETS_BY_GATE` (jurisdiction, locale, organization, branch_or_unit, role, role_or_duty, rank, version, valid_time, depiction_time, season, season_or_climate; a test pins the equality). The store accepts any facet name, so a known facet under another name (a URL, licence id or hash) is omitted (a2); `unknown` and `not_applicable` states emit nothing.

Per record kind:

| Kind | Dense and lexical | Reason |
|---|---|---|
| asset | Nothing from the asset payload itself (`asset_id`, `version_id`, `sha256`, `content_type`, `bundle_path`, role names stay out). It is the document identity. | Ids and hashes are not meaning; roles drive binding strength, a gate. |
| concept | preferred label, other label values | Primary semantic content. |
| assertion | `object_or_value` (string) of a `depicts` assertion only (3.2 rule 3); never `assertion_id`, `selector`, `sha256`, reviewer fields, timestamps, `status`, `authority_tier`, `qualifiers` | Qualifiers can be structured; reasoned as gate inputs [assume]. |
| source_document | Excluded by default. `title` is optional, ablation variant P2 (3.3), because in this package it is the boilerplate "Reference image of {label}". `source_locator` (URL), ids, languages: never. | A URL or boilerplate adds shared tokens to every document. |
| publisher, provenance_activity | Excluded | Authority and provenance are evidence, not subject matter. |
| rights_policy | Excluded: licence id, holder, duties (contain URLs), permissions, expiry | Gated by rights logic; text would match "attribution" queries by accident. |
| transfer_policy | Excluded | A gate (`allowed`/`prohibited` properties), not a topic. |
| applicability | Known facet values only (above) | Stated facets are gates but also describe the subject (season, organisation); unstated facets add nothing. |
| edge, asset_region, conflict | Excluded (unchanged: not documents) | |

Bounds: the projection is validated, not truncated. If a document exceeds `MAX_PROJECTION_CHARACTERS` the build fails with a precise `KnowledgeIndexError` (the existing `RetrievalRecord` limit is 1,048,576 characters, far above the model window, so it does not protect the model window). Value: protocol-bound literal 8,192 characters, a sanity cap on one projection that does not depend on the embedding model; the configured `max_input_characters` of the embedding service bounds what the model actually receives. A document the model would truncate is a defect, not a silent clip.

Expected size for this package [meas on proposed text, characters]: 45-86 for concept text plus `Depicts:` line only if it adds a new word (here the object equals the label, so omitted), against about 3,400 today.

Model prefixes (nothing new in the projection):
- Qwen3 query: unchanged `Instruct: {instruction}\nQuery:{query}` from configuration; document: no prefix (model card). The configured instruction is about "image-correction requirement ... evidence"; generation queries are concept keywords. The instruction is query-side only, so changing it needs no re-index but changes every cosine and the threshold identity; test it as an ablation (3.6), do not change it in this task.
- Gemma 2 (future): document prefix is server-owned (`title: none | text: `); the projection stays plain, so a titled form remains an explicit later decision, not hidden in the text.

Lexical: same text. With a label-only text the lexical channel matches only meaningful words and no longer matches `reference`, `image`, `asset`, `active` and similar key or boilerplate tokens [meas partly: max wrong-concept matches 15 to 10]. `1/rank` scoring and `candidate_limit` remain unchanged and are out of scope (see 3.8).

### 3.3 Variants to measure instead of deciding by argument [assume]

| Variant | Text |
|---|---|
| P0 | current `canonical_json_v1` (baseline) |
| P1 | rules 1-3 plus known facets (recommended default if measurements agree) |
| P2 | P1 plus `source_document.title` |
| P3 | P1 as a sentence: "A reference image of {label} (also known as ...)." (tests whether a prose frame helps Qwen3 more than bare lines; the card suggests natural passages) |

### 3.4 Versioning and re-index (the core safety requirement)

1. New protocol constant `KNOWLEDGE_TEXT_PROJECTION` with values `canonical_json_v1` and `semantic_text_v2` (`Literal`), replacing `RECORD_TEXT_FORM` as the single source in `knowledge_auto_bundles.py`.
2. Bind it in three places so mixing is impossible:
   - **Snapshot descriptor and FTS metadata.** Add `text_projection` to `RetrievalSnapshotDescriptor` (required, no default) and to the `metadata` table written by `build_retrieval_snapshot`. The database bytes and `snapshot_id = snapshot-{sha256[:24]}` then change with the projection automatically (the text is part of `records_sha256` already).
   - **Persisted manifest.** Bump `_PersistedSnapshot.contract_version` to `knowledge-production-snapshot-v2` and carry `text_projection`; the v1 literal is no longer accepted. Restoring a v1 manifest fails in `_read_snapshot_manifest` with the existing restore error (`knowledge_production.py:2205-2209`, `KnowledgeRuntimeConfigurationError`), the index shows as not active, and the operator rebuilds. No implicit migration, no reuse of old vectors (vectors are bound to the old text).
   - **Activation.** `HybridReferenceRetriever.activate` compares `descriptor.text_projection` to `settings.text_projection` and raises `HybridRetrievalError("snapshot text projection does not match settings")`. Candidate builds carry the setting, so a candidate built under the old setting cannot be activated under the new one.
3. The auto-bundle threshold set takes `record_text_form` from the same constant; `AUTO_THRESHOLD_SET_VERSION` becomes `auto-threshold-set-v3` because the `Literal` set of `record_text_form` changes. A bundle frozen under v2 therefore never verifies against a v3 service and vice versa (the existing digest check already rejects it).
4. Re-index is the existing rebuild flow (`prepare_knowledge_index_build` then embed then `finalize`); the active index stays until a candidate is activated, so there is no downtime. 39 short documents cost one embedding call; the cost is negligible next to the JSON form (about 44K tokens now, about 1K tokens after).

### 3.5 Evidence and hash scope

- Changes `searchable_text`, so `records_sha256`, `database_sha256`, `snapshot_id`, every `RetrievedReference` binding that quotes `snapshot_id`, and the `threshold_set_digest` of every new bundle. Bundles and calibration artifacts frozen under `canonical_json_v1` stay verifiable as history but are labelled with the old form; they cannot be mixed with v3 evidence.
- Does not change any asset hash, rights policy hash, blob hash or `reference_sha256`: the projection reads records, it never rewrites them. The importer, `payload_sha256` and the store are untouched.
- N059's calibration binding (section 8 step: "searchable-text format version") is satisfied by the new descriptor field. The provisional 0.75 threshold was never calibrated against either form; after the switch it must be re-derived (3.7), not carried over.
- Generation evidence: `generation_retrieval.py` stores bundle ids and the threshold digest; no field there names the text form directly, so its evidence stays valid through the digest.

### 3.6 Configuration [assume, subject to PM]

| Item | Proposal |
|---|---|
| New setting | `knowledge.index.text_projection: canonical_json_v1 \| semantic_text_v2` in `KnowledgeIndexSettings` (`config.py:4217`), required (no hidden default), forwarded to `HybridRetrievalSettings.text_projection`. Reason it is configuration and not a constant: it materially changes retrieval quality and is needed to run the before and after comparison and roll back without a code change. |
| Profiles | `configs/dev.yaml` and `configs/linux-h200.yaml` set `semantic_text_v2` after the e2e measurement accepts it; until then the profiles keep `canonical_json_v1` so the change can ship dark. Other example profiles that contain `knowledge.index` get the same key (all must be updated or load fails; required field). |
| Tests | Override test (profile with `canonical_json_v1` builds the legacy text byte-for-byte); refusal tests (unknown value; missing key; descriptor/settings mismatch on activate; v1 manifest on restore); the existing configuration audit rows. |
| Literal classes | `MAX_PROJECTION_CHARACTERS` 8,192: protocol-bound (projection sanity cap, independent of the embedding model; document in the code). Projection field, predicate and facet-name allowlists: protocol-bound. `Also known as:` and `Depicts:` labels: protocol-bound text frame, part of the projection id. No new model, endpoint, device or timeout values. |
| Not changed here | `min_dense_cosine`, weights, `candidate_limit`, the query instruction. They are calibration outputs (N059) and must be re-derived from the measurement below. |

### 3.7 Test plan (CPU, tiny fixtures)

1. **Golden projection tests**: a fixture store with one concept (two labels, one duplicate by case), one asset, one known and one unknown facet; assert the exact text for P1; assert byte-stable output across runs and insertion order.
2. **Hypothesis property (invariant)**: for generated records whose ids, hashes, URLs, licence ids, reviewer ids, timestamps, bundle paths and lifecycle values are unique random sentinels, no sentinel substring appears in `searchable_text`; label keys never appear; output is a function of (preferred label, label values, string object, known facets) only; reordering label mapping or assertions does not change the text; NFC plus casefold duplicates collapse. Use the repository's `ci` derandomised profile; reviewers hunt with `--hypothesis-profile=explore`.
3. **Allowlist sentinel test**: add an unknown extra field to each payload dump in a double and assert it never enters the text (fail-closed against future fields).
4. **Bound test**: a document over `MAX_PROJECTION_CHARACTERS` fails the build with `KnowledgeIndexError`; nothing is truncated.
5. **Versioning tests**: descriptor carries `text_projection`; activation refuses a mismatch; `snapshot_id` changes between projections for identical records; a v1 persisted manifest is refused at restore; threshold digest differs between forms; an old bundle fails verification under the new digest.
6. **Lexical test**: FTS5 over projected text finds a concept by label and by alias, and does not match a query made only of key words (`asset`, `sha256`, `license`) or of a URL host.
7. **Request-shape test** (existing double): the callback receives `input_kind="document"` and the projected texts in `prepare_knowledge_index_build`.
8. **Pass-through regression**: bundle selection and ordering tests keep passing with the new text; they use doubles, not the model.

Mutants (targeted): drop the label-key filter; emit `asset_id`; remove the descriptor comparison in `activate`; accept `contract_version` v1; skip dedupe.

### 3.8 Measurement plan for the e2e run [not_run]

Needs the managed embedding service (Qwen3-Embedding-0.6B, pinned revision) and the imported index; GPU lease rules of the repository apply; one build per variant (3-4 tiny builds).

1. **Inputs**: the 11 concept queries (preferred labels) plus their label values (about 32 query strings), plus a no-match set the user approves (queries for concepts not in the package, and generic prompts such as scene words). Labels: each query maps to its concept's assets; the user's judgement of a "right reference" overrides it.
2. **Builds**: P0, P1, P2, P3 under identical settings. Embed documents without prefix and queries with the profile instruction, through `build_and_activate_knowledge_index` and the production query path (not a reimplementation).
3. **Record per variant**: full raw-cosine matrix (queries x 39 documents), lexical rank list, fused score; cosine distribution for correct pairs versus other-concept pairs (min, P10, median, P90, max); the gap `P10(correct) - P95(wrong)`; top-k hit rate for k = 1, 2, 3 at the document level and at the concept level; hit rate above the provisional 0.75 and above a swept threshold; no-match false pass rate; ties (identical sibling texts share an identical vector, so they tie; expect tie-break by record id).
4. **Ablations (one change at a time)**: instruction wording (profile instruction versus a keyword-to-reference sentence) on the best variant; dense-only versus fused ranking (the `1/rank` lexical term is a rank artefact and may distort the fusion).
5. **Decision rule** (proposal): adopt P1/P2/P3 if the correct-pair P10 exceeds the wrong-pair P95 by at least 0.05 cosine (N059 rule) and top-1 concept hit rate is at least that of P0 with a strictly better gap; otherwise keep the form that separates best and report the shortfall with evidence. Re-derive `min_dense_cosine` from the chosen form by the N059 procedure; do not reuse 0.75.
6. **Report**: the matrix hash, the identity (model, revision, instruction hash, projection id, snapshot id), and a statement that 11 concepts and 39 images support a smoke-level comparison, not a calibration (N059 sample sizes).

## 4. Risks and open points

- Short bare queries and short documents may both sit near the same generic region of embedding space; the form P3 (a prose frame) exists to test that. The card suggests natural-language passages but provides no document template [doc]; which frame is best is `not_run`.
- Sibling assets of one concept get identical vectors, so only the tie-break (record id) separates them. That is acceptable for "any correct reference" but not for choosing the best image of a concept; image-side or caption text would be a separate feature.
- A concept with only an alias and no label values yields a one-line document; very short documents may behave unstably under last-token pooling [assume, not tested].
- Non-English labels are embedded as-is (NFC, no translation); retrieval across languages relies on the model, as the card claims multilingual support [doc, not tested here].
- `Depicts:` and `Also known as:` frames are English; they are protocol-bound and part of the projection id, so a later wording change is a new projection version.
- The 8,192-character bound and the allowlist are conservative; a future record kind (for example attribute assertions) needs an explicit projection rule before it can be indexed.
- The reconstruction in 2.4 is not byte-verified against a built index; a built index was not available offline.

## 5. Validation still required

CPU tests in 3.7; the e2e measurement in 3.8 (`not_run`); independent review (high-risk: evidence binding and index activation, so two reviewers per repository policy); configuration audit rows when implementation starts. Implementation starts only after an explicit user command.

## 6. Index update

Row added to [README.md](README.md). Implementation-notes entry to be added by the PM at acceptance.
