# Knowledge and Semantic Retrieval

## Record classes

| Class | Role |
|---|---|
| `binding_standard` | Approved rules that apply only to a confirmed configuration. |
| `identity_reference` | Observable identifying features of a particular target. |
| `illustration` | One valid example of an interaction, lighting, pose, material or style; not a mandatory template. |

Each record needs an ID, revision, semantic description, applicability conditions, source, review state, attributes, applicable constraints, reference-image registry IDs, roles, do-not-transfer fields and usage rights. Public availability alone is not a usage license. Sample records must be labeled illustrative and must not masquerade as actual uniform/building standards.

## Baseline retrieval

Index semantic descriptions and useful metadata offline with a configured multilingual embedding model, using CPU in the initial profile. Query from the original prompt and meaningful spans/paraphrases; aliases are secondary signals, not the sole mechanism. For multiple targets, support bounded multi-query coverage rather than treating one top-1 result for the whole paragraph as the answer.

After candidate retrieval, check country, version, identity, role, rank where relevant, and explicit negation. Unknown attributes remain unresolved. Select the correct identity/configuration before choosing references with a useful viewpoint or visible detail. Do not search for the most similar image to a possibly incorrect generated output and use that resemblance as proof of the standard.

A generic landscape or play activity may need no external reference. A claim that a specific insignia or exact design is correct requires the appropriate approved source; the VLM's remembered knowledge is not a substitute.

## Selection and budgeting

Explicit user-selected references bypass candidate search but still require applicability, provenance, permission and payload checks. References must be assigned to edits/requirements, not sent as an anonymous bundle. An activity illustration must not replace faces, clothing, background or participant count unless explicitly requested.

Count source images, references, guides, crops and their resolutions separately. If a budget is exceeded, select a subset only with recorded rationale and validated coverage; do not silently remove mandatory evidence. Additional query refinement uses the shared bounded extra-call budget.

Crops may help the 2B VLM inspect a small detail. Record crop-to-source coordinates, but do not change the editor's source canvas or turn analysis cropping into hidden edit-and-reinsert.

## Storage and scaling

Store embedding models and indexes under configured project paths; model files follow [model storage](model-storage.md). Keep record versions and file hashes in retrieval output. Independent indexing/caching jobs should support the dynamic scheduler in [GPU execution](gpu-execution.md) when accelerated, while remaining usable on CPU. Do not require an additional large multimodal embedding model before the baseline is evaluated.
