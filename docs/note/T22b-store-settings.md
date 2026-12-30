# T22b store settings (decision 1196)

R-206, R-258, R-261. The first slice reserves five settings. Use the
[configuration specification](../../configs/README.md) to update a local YAML
profile before loading it. The batch key belongs to the shared selection model
used by generation and the correction catalogue.

| Question | Source | Finding |
|---|---|---|
| How do profiles omit inert fields from identities? | [Runtime settings](../../src/image_correction/config.py) at `02c6dc45` (embedding options and profile/identity projections) | Embedding options use value-based field exclusion. For required runtime store keys, the identity projection excludes nulls while profile dumps retain them for validation. |
| What does the serializer exclude? | Installed Pydantic 2.13.5, `fields.py:1234` and `main.py:427` | `exclude_if` applies to both Python and JSON model dumps. Required fields still fail validation when missing. |
| What binds the curator profile to a manifest? | [Manifest writer](../../src/image_correction/knowledge_curator_manifest.py) and [canonical JSON encoder](../../src/image_correction/knowledge_contracts.py) | The writer digests the validated model's canonical JSON, so the omitted null key leaves its binding intact. |

## Picture vectors and representatives

R-206, R-258, R-261. The S2 build accepts explicitly approved and active pictures
whose current rights grant image indexing and whose rights class permits it. It
checks the current raster bounds, consults a project-local cache, then refuses
before image dispatch if the number of misses exceeds the configured build cap.
Qwen3-VL and Mistral supply bound preprocessing evidence through service-info.

Each concept first takes a picture from the smallest group of depicted concepts.
The first pick is closest to the centroid of its concept. Picks after that maximize
distance to the closest already-selected picture, taking fresh groups in order of
ascending concept count. Exact ties use record ID. A candidate at or above the
configured cosine threshold to any prior pick is ineligible. The snapshot seals
the picture membership, vector identity, selection policy and ordered representatives.
Concept-bound freezes carry the selected concept's assertion ID and selector.

| Question | Source | Finding |
|---|---|---|
| How much distance state is needed? | NumPy 2.5.3 `_core/einsumfunc.py`, pinned in `requirements.txt` | Binary64 row contractions without a matrix product compute one distance per eligible picture and use linear workspace. |
| Who owns model lifecycle? | `knowledge_production.py`, `embedding_server.py`, `managed_embeddings.py` | The knowledge build uses existing asynchronous admission and cancellation. The configured embedding service owns on-demand model loading and release. |

See the [opt-in example](../../configs/README.md) before configuring a build.
CPU tests use a labelled embedding double. Live qualification is pending.
