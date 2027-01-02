# Reference identity (decision 1253, R-261, R-267)

The [code-owned templates](../../src/image_correction/auto_reference_audit.py) ask for reference consistency and then a candidate verdict. `auto_reference_identity_v02` asks whether the candidate shows the reference's identity, design and distinguishing details and meets every stated attribute. `store_reference_identity_v01` is used when the ordered roster contains a store reference. Each keyword row in that prompt carries the application's boolean `store_reference`. A row with `false` retains the exact-identity question. A row with `true` uses the following question.

> Decide 'match' when the CANDIDATE image shows the same kind of item as the reference image with every stated attribute; 'mismatch' when the item is missing, is a different kind, or differs from a stated attribute; 'unknown' when you cannot tell. Ignore differences in the individual item's design or distinguishing details unless they are stated attributes.

Generation reads the role in the frozen reference record. Correction gets store provenance from the automatic bundle entry it has prepared. Every call in the run uses one template, including a user-only batch of a mixed roster. The template digest is SHA-256 of its id, a NUL byte and its canonical system text. The response keeps `match`, `mismatch` and `unknown`, with `reference_consistency` of `consistent`, `contradicts` or `unknown`. The pre-edit source audit, reference screening, second look and count verification remain separate prompts.

| Template | SHA-256 |
|---|---|
| `auto_reference_identity_v02` | `9dcbd5517525c0e58a27442fa74678102aa240aba74846eb283090e7e9dfd3b6` |
| `store_reference_identity_v01` | `1f48556a2ccfa2b058e47fcfb6b8e04f30920899f493ef15aa1c58356fd58428` |
