# Requirement planner payload v3 and wire v4

New requests advertise `contract_version: "3"` and `requirement-planner-wire-v4`. The local validator still accepts v2, including omitted version, with historical inference. V2 refuses any `depends_on` field. Application wire 0.5/0.6 and ledger contract 2 remain unchanged.

An optional v3 `depends_on` array names zero-based indexes in this reply's immutable `requirements` array. Forward references are allowed. The application resolves exact source spans before deduplication and mints its existing durable IDs; indexes never escape their reply.

```json
{
  "contract_version": "3",
  "stage": "requirement_planning",
  "requirements": [
    {"segment": 0, "excerpt": "cup", "kind": "entity"},
    {"segment": 0, "excerpt": "red", "kind": "attribute", "depends_on": [0]}
  ],
  "non_visual": []
}
```

This example assumes segment 0 contains `red cup`. Exact copying, multilingual source binding, atomic-unit checks and coverage thresholds are unchanged. An omitted or null binding keeps inference; an explicit empty array asserts no entity targets. Empty arrays on entity/global items carry no dependency in historical v3 replies. New Qwen and Gemini output schemas require entity/global items to omit the field entirely, using disjoint `anyOf` kind branches. Nonempty bindings are allowed only for attribute, count, identity, relation, event and negative items.

| Refusal | Condition |
|---|---|
| `binding_version` | New field in v2. |
| `binding_duplicate` | Repeated target index. |
| `binding_self` | Self-reference. |
| `binding_range` | Negative or nonexistent index. |
| `binding_cycle` | Reply-local graph cycle. |
| `binding_kind` | Nonempty binding from an entity or global item. |
| `binding_target_kind` | Target is not an entity. |
| `binding_segment` | Cross-segment target; v3 has no cross-segment rule. |
| `field_invalid` | Non-integer index or array beyond the existing 512-item protocol bound. |
| `planner_binding_unbound` | Dependent or target lacks an exact bound source span. |
| `planner_binding_ambiguous` | An explicit dependent or target excerpt matches more than one source occurrence under the shared excerpt-matching rules, so its span cannot be bound without guessing. |
| `planner_binding_duplicate_conflict` | Duplicate source obligation has different normalized declarations, including explicit versus absent. |
| `planner_binding_inference_conflict` | A nonempty inferred target set differs from the complete explicit set, including empty or extra targets. |

Schema failures use redacted fixed labels. The bounded Qwen repair receives the previous attempt's labels in `schema_validation_codes`, including the precise `planner_binding_*` code for each binding refusal. Domain binding failures are blocking repair feedback and produce `needs_review`, untrusted coverage and no executable requirements. They never drop or reattach an invalid binding. The bounded Qwen-first call sequence and edit-permission gates are unchanged.

Optional ledger `planner_payload_version: "3"` labels v3 replies, including omitted bindings. Per-item `binding_evidence` records `explicit_agrees` or `explicit_no_inference`. Absent fields are omitted from v2/structured dumps, preserving historical ledger shapes and hashes. Durable decoding rechecks the evidence version, dependent kind, same-segment entity targets, exact offsets and inference agreement. V1 upgrade refuses the new fields and remains review-only.

Gemini Flash-Lite supports v3 via its projected schema and shared local validation, without granting fallback authorization or increasing call budgets. Qwen3.5-2B remains first. No endpoint was called.

WP13 normalized records carry the version and item evidence. Every v3 row gets graph and inference validation, with or without item evidence: a dependent item without evidence must carry exactly the span-contained entities, and entity or global items carry none. A v3 dependent whose span contains no entity can bind same-segment entities outside it, and a missing or wrong binding fails. When the span contains an entity the ledger accepts only the contained entities, so gold participants outside the span are inexpressible and score `unscorable`, as in historical rows, not `failed`. Historical rows retain structural scoring. Cross-segment targets, non-entity targets and unnamed scopes remain `unscorable`, not missing. Score records never authorize edits.

See [the task and audit](../tasks/R2_PLANNER_BINDING_TASK.md), [prompt guidance](../prompts/vlm/requirement-planner.md) and [N044](../docs/note/N044-wp13-phase-c-atomic-decomposition.md). CPU tests establish the contract; live quality and tokenizer/grammar qualification remain separate.
