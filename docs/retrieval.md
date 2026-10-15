# Knowledge and Semantic Retrieval

## Implemented record roles

Wire schema 0.5 remains unchanged, while the internal Sprint 6 knowledge/reference contracts implement the roles below and freeze them into `reference_bundle_v1`. Additive application schema 0.6 binds the resulting bundle identity without changing schema 0.5 client semantics.

| Class | Role |
|---|---|
| `binding_standard` | Approved rules that apply only to a confirmed configuration. |
| `identity_reference` | Observable identifying features of a particular target, limited to approved identity properties. |
| `component_evidence` | Evidence for a specific component, symbol, material or placement. |
| `context_reference` | Terminology, hierarchy, location or historical context; never binding by itself. |
| `illustration` | One valid example of an interaction, lighting, pose, material or style; not a mandatory template. |
| `negative_example` | A configuration or property that must not be transferred. |
| `verification_only` | Evidence reserved for the verifier or human reviewer. |
| `placement_guide` | Approved spatial guidance only; it cannot transfer unrelated visual content. |

Each record needs an ID, immutable version and hash, semantic description, typed relationships, applicability facets, source selectors, provenance, review state, attributes, reference-image registry IDs, roles, default-deny transfer fields and per-action usage rights. Public availability alone is not a usage license. Sample records must be labeled illustrative and must not masquerade as actual uniform/building standards. Use `variant_of`, `part_of` and `located_in` separately; a landmark located in a city is not a subtype of that city.

## Hybrid retrieval and deterministic gates

The Sprint 6 implementation indexes approved active knowledge projections with SQLite FTS5 and exact cosine vectors. It queries per trusted requirement rather than treating one top result for a whole prompt as sufficient. Aliases and lexical overlap are secondary signals, not the sole mechanism. Index staging writes a complete immutable snapshot and activates it atomically; requests already holding the prior snapshot continue consistently.

After candidate retrieval, apply deterministic provenance, rights and applicability gates for jurisdiction, organization, identity, version/time, role, rank, season/context and explicit negation. A false mandatory gate rejects the candidate; an unknown mandatory gate requires review. Similarity cannot compensate for a hard conflict. Select the correct identity/configuration before choosing references with a useful viewpoint or visible detail. Do not search for the most similar image to a possibly incorrect generated output and use that resemblance as proof of the standard.

### Lexical forms and rights classes

These are R3-KB-IMPORT settings (decisions 351, 356). Every `knowledge.index` profile states all three; a missing or invalid value is refused.

- **`lexical_form`.** `unicode61_v1` is one column with SQLite's default `unicode61` tokenizer. It folds only letters with a single diacritic: "tin" finds "tín", but "nguong" never finds "ngưỡng", and `đ` never folds. `exact_folded_vi_v1` indexes `searchable_text` under `unicode61 remove_diacritics 0` beside a `searchable_folded` shadow folded in Python (`fold_lexical_text`: `đ`→`d`, NFD, drop combining marks, casefold, NFC). SQLite's own `remove_diacritics 2` never folds `đ` (U+0111 has no decomposition), hence the shadow. A query is NFC-normalized and split into letter and digit tokens; FTS5 operators in it are plain words, and a query without tokens matches nothing. Each token is matched against both columns, and lexical scores are reciprocal ranks.
- **`lexical_column_weights`.** These are bm25 weights with exactly the form's columns (`exact`, plus `folded`), each finite and from 0.01 to 100 (protocol-bound). FTS5 multiplies a weight into the term frequency inside bm25's saturation. A moderate ratio therefore ranks an exact-accent hit above a folded-only one (the 8 GB profiles use `exact` 2.0 and `folded` 1.0), while very large weights saturate and stop separating rows (1e308 overflows to NULL) and very small ones underflow (1e-300 scores every row 0).
- **`rights_class_uses`.** This maps each user-declared class (`license_id: rights-class:<name>`) to the uses it permits: `text_index`, `editor_reference`, `local_vlm`, `cloud_vlm`, `cloud_editor_reference`, `publish` and `training`. `{}` declares none. A class absent from the map permits nothing, and an ordinary licence is unaffected. Record-level rights grants still apply; a class only narrows them.
  - **Index.** An asset whose class lacks `text_index` is skipped and counted: `skippedRightsClass` in `GET /index/status`, persisted in the snapshot manifest and production state.
  - **Automatic bundles.** An entry needs `local_vlm` or `cloud_vlm` for its verifier destination. Reaching the editor needs `editor_reference`, plus `cloud_editor_reference` for a cloud editor. The threshold set binds the map.
  - **Curator bundles.** Every frozen entry reaches the verifier projection, so `POST /bundles` refuses (422 `bundle_selection_rights_class`, with the count) a selected record whose class lacks `local_vlm`. The editor projection needs `editor_reference`, the cloud editor projection also `cloud_editor_reference`, the cloud verifier projection `cloud_vlm`; an entry without the use is left out of that projection only. Explicit editor references must be selected entries, so they inherit the gate.
  - **Profiles.** The 8 GB experiment profiles grant `rnd_noncommercial` `[text_index, editor_reference, local_vlm, cloud_vlm]` (Claude Haiku route only; no `publish` or `training`) and select `semantic_text_v3`, the only projection that indexes concept descriptions. Dev keeps `canonical_json_v1`, `unicode61_v1` and `{}`. `import-infor` writes `send_to_cloud: denied`, so `cloud_vlm` takes effect only after the P2b change in [R3_KB_IMPORT_TASK](../tasks/R3_KB_IMPORT_TASK.md).

Changing the form or the map needs an index rebuild ([procedure](knowledge-platform.md#changing-the-index-text-projection)).

A generic landscape or play activity may need no external reference. A claim that a specific insignia or exact design is correct requires the appropriate approved source; the VLM's remembered knowledge is not a substitute.

## Managed and external embedding boundaries

The managed candidate is exactly `Qwen/Qwen3-Embedding-0.6B` at revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`. Its offline artifact verifier rejects missing, extra, linked or hash-mismatched files before optional runtime import. The Transformers adapter uses configured device/dtype/attention/token/memory settings, left padding, last-token pooling, Matryoshka truncation and L2 normalization. A lazy per-device scheduler admits multiple concurrent requests, micro-batches compatible query/document work separately and unloads each backend when its queue drains. These are CPU contract results; the real checkpoint/GPU and Vietnamese quality benchmark remain unrun.

Managed profiles expose both query and document embedding through the OpenAI-compatible `POST /v1/embeddings` route. The OpenAI request body is unchanged; the optional versioned `X-Image-Correction-Input-Kind` header accepts only `query-v1` or `document-v1`, while omission uses the explicitly configured default. Index clients must select `document-v1`; retrieval clients select `query-v1`. The ASGI adapter applies separately configured HTTP byte, admission and deadline bounds, validates the exact model/dimension/float encoding and delegates to the scheduler without a second inference path. Responses include exact tokenizer-derived OpenAI `usage`; unavailable usage fails closed. The server starts without loading a model, closes the scheduler on shutdown and never falls back to the external provider.

The implemented transport can call an independently deployed OpenAI-compatible `/v1/embeddings` endpoint through synchronous or asynchronous clients. The profile declares the exact protocol/SDK revision, HTTPS base URL, opaque project-local credential path, model, optional dimensions, float encoding, batch and active-request limits, provider-transport timeout, input/response bounds and zero retries. The credential is loaded once only when the selected runtime transport is constructed; ambient OpenAI SDK configuration is rejected. External mode cannot claim a local embedding model path or device. The response must match the configured model, contain every input index exactly once and return consistent finite vectors of the configured or observed dimension.

At least two active requests are required by project policy. Capacity is fail-fast before preflight: a caller above the configured active limit receives `embedding_overloaded` rather than joining an unbounded pending queue or scanning its input. Hostile `Sequence` objects are materialized through at most `max_batch_size + 1` items. Async input/response validation uses lifecycle-owned one-shot workers, while `request_timeout_seconds` bounds provider transport rather than bounded local validation. A timed-out or caller-cancelled transport remains counted until it actually exits, and close waits for it; synchronous transports rely on the SDK/provider honoring the forwarded timeout. Provider, response-access and credential errors are translated without preserving private payloads in normal exception tracebacks. These are CPU contract results with injected SDK seams; no external embedding server has been called and no production embedding model, corpus index or ranking threshold has been selected. Transport readiness therefore does not mean semantic retrieval is production-qualified.

## Selection and budgeting

Explicit user-selected references bypass candidate search but still require applicability, provenance, permission and payload checks. References must be assigned to edits/requirements, not sent as an anonymous bundle. An activity illustration must not replace faces, clothing, background or participant count unless explicitly requested.

Count source images, references, guides, crops and their resolutions separately. If a budget is exceeded, select a subset only with recorded rationale and validated coverage; do not silently remove mandatory evidence. Additional query refinement uses the shared bounded extra-call budget.

Crops may help the 2B VLM inspect a small detail. Record crop-to-source coordinates, but do not change the editor's source canvas or turn analysis cropping into hidden edit-and-reinsert.

## Storage and scaling

Store embedding models and indexes under configured project paths; model files follow [model storage](model-storage.md). Keep the taxonomy, index, embedding model, source record versions and file hashes in retrieval output. Independent indexing/caching jobs should support the dynamic scheduler in [GPU execution](gpu-execution.md) when accelerated, while remaining usable on CPU. Do not require an additional large multimodal embedding model before the text baseline is evaluated. The full proposal and metric set are in [N003](note/N003-reference-knowledge-architecture.md).
