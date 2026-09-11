# Knowledge and Semantic Retrieval

## Current and proposed record roles

Wire schema 0.5 retains `binding_standard`, `identity_reference` and `illustration`. Release 0.7 research proposes the additional roles below; adopting them requires a reviewed schema migration. The table describes the target semantics, not an already implemented enum.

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

## Baseline retrieval

Index semantic descriptions and useful metadata offline with a configured multilingual embedding model, using CPU in the initial profile. Query from the original prompt and meaningful spans/paraphrases; aliases are secondary signals, not the sole mechanism. For multiple targets, support bounded multi-query coverage rather than treating one top-1 result for the whole paragraph as the answer.

After candidate retrieval, apply deterministic provenance, rights and applicability gates for jurisdiction, organization, identity, version/time, role, rank, season/context and explicit negation. A false mandatory gate rejects the candidate; an unknown mandatory gate requires review. Similarity cannot compensate for a hard conflict. Select the correct identity/configuration before choosing references with a useful viewpoint or visible detail. Do not search for the most similar image to a possibly incorrect generated output and use that resemblance as proof of the standard.

A generic landscape or play activity may need no external reference. A claim that a specific insignia or exact design is correct requires the appropriate approved source; the VLM's remembered knowledge is not a substitute.

## Selection and budgeting

Explicit user-selected references bypass candidate search but still require applicability, provenance, permission and payload checks. References must be assigned to edits/requirements, not sent as an anonymous bundle. An activity illustration must not replace faces, clothing, background or participant count unless explicitly requested.

Count source images, references, guides, crops and their resolutions separately. If a budget is exceeded, select a subset only with recorded rationale and validated coverage; do not silently remove mandatory evidence. Additional query refinement uses the shared bounded extra-call budget.

Crops may help the 2B VLM inspect a small detail. Record crop-to-source coordinates, but do not change the editor's source canvas or turn analysis cropping into hidden edit-and-reinsert.

## Storage and scaling

Store embedding models and indexes under configured project paths; model files follow [model storage](model-storage.md). Keep the taxonomy, index, embedding model, source record versions and file hashes in retrieval output. Independent indexing/caching jobs should support the dynamic scheduler in [GPU execution](gpu-execution.md) when accelerated, while remaining usable on CPU. Do not require an additional large multimodal embedding model before the text baseline is evaluated. The full proposal and metric set are in [N003](note/N003-reference-knowledge-architecture.md).
