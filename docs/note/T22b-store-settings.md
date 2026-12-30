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

CPU tests cover loading, refusal, profile round trips and settings digest
compatibility. Live retrieval, import and generation qualification are outside
the configuration check.
