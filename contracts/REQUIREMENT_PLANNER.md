# Requirement planner payload v3 and wire v4

New requests advertise `contract_version: "3"` and `requirement-planner-wire-v5`. The local validator still accepts v2, including omitted version, with historical inference. V2 refuses any `depends_on` field and any `change_kind` field. Wire v5 (R-259) adds `change_kind` to every item: a required member of the closed enum `attribute | object_add | object_remove | object_replace | count | identity | age_or_gender | expression | pose | viewpoint | background | lighting_or_time | style | text | layout`, chosen by the model from the item's own excerpt (no application keyword table, any language). The ledger keeps it as the optional `change_kind` of a non-negative requirement and omits the key when absent, so every stored ledger digest is unchanged. A negative item's tag is dropped; two items with the same span and kind but different tags are the blocking issue `change_kind_conflict`. Application wire 0.5/0.6 is unchanged; the ledger contract is 3 (see below).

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
| `planner_binding_inference_conflict` | An explicit target set omits an entity the excerpt span contains, including an empty set. Extra same-segment entity targets are allowed only as the superset rule describes below. |
| `planner_binding_fan_out` | An attribute, count or identity binds more entities than its excerpt contains, or any target when the excerpt contains none and more than one is named. Blocks the ledger's requirements. |
| `planner_binding_entity_in_identity` | An entity span lies strictly inside an identity span of the same segment (for example `SMOKING` inside `"NO SMOKING"`). Blocks the ledger's requirements. |

Schema failures use redacted fixed labels. The bounded Qwen repair receives the previous attempt's labels in `schema_validation_codes`, including the precise `planner_binding_*` code for each binding refusal. Domain binding failures are blocking repair feedback and produce `needs_review`, untrusted coverage and no executable requirements. They never drop or reattach an invalid binding. The bounded Qwen-first call sequence and edit-permission gates are unchanged.

Optional ledger `planner_payload_version: "3"` labels v3 replies, including omitted bindings. Per-item `binding_evidence` records `explicit_agrees` or `explicit_no_inference`. Absent fields are omitted from v2/structured dumps, preserving historical ledger shapes and hashes. Durable decoding rechecks the evidence version, dependent kind, same-segment entity targets, exact offsets and inference agreement. V1 upgrade refuses the new fields and remains review-only.

Gemini Flash-Lite supports v3 via its projected schema and shared local validation, without granting fallback authorization or increasing call budgets. Qwen3.5-2B remains first. No endpoint was called.

WP13 normalized records carry the version and item evidence. Every v3 row gets graph and inference validation, with or without item evidence: a dependent item without evidence must carry exactly the span-contained entities, and entity or global items carry none. A v3 dependent whose span contains no entity can bind same-segment entities outside it, and a missing or wrong binding fails. The ledger accepts a superset of the contained entities only where the superset rule below allows it; the scorer is unchanged, so gold participants outside a span that contains an entity still score `unscorable`, as in historical rows, not `failed`. Historical rows retain structural scoring. Cross-segment targets, non-entity targets and unnamed scopes remain `unscorable`, not missing. Score records never authorize edits.

## Superset binding, atomic coverage, ledger 3 (R3-PLANNER-CONTRACT, decision 265)

- **Superset binding, restricted by kind.** An explicit `depends_on` set must include every entity whose span the excerpt contains. Over-binding is allowed only to entities the excerpt itself names: a relation, event or negative may list further same-segment participants (an n-ary participant list), while an attribute, count or identity binds exactly the contained entities, or exactly one explicit target when the excerpt contains none. A wider attribute, count or identity binding (`green` bound to three entities) is `binding_fan_out`; an extra target on a participant list widens what must hold and routes a violated or unseen target to review (`observation_dependency_conflict`), so it is a review obligation, not a free pass. Omitted `depends_on` still infers exactly the contained entities. Durable decoding applies the fan-out rule; it does not apply the identity-nesting rule. An explicit empty `depends_on` on an attribute or count remains accepted (recorded residual).
- **Entity inside identity text.** An entity strictly inside an identity span of the same segment is refused (`binding_entity_in_identity`), so `"NO SMOKING"` never yields an entity `SMOKING`. Quoted text that no identity item encloses stays a recorded residual: quoted text typed as one whole entity, an identity item holding only part of the quote with the rest in another item, and an entity that crosses out of the quote. Each needs a malformed excerpt, and a quote-aware check would need a per-script quote taxonomy, which the span rule avoids.
- **Atomic coverage.** Only application-typed spans and planner excerpts of at most `requirement_planner.max_atomic_excerpt_units` units cover words. A longer excerpt, a `global` catch-all and every `non_visual` audit entry cover nothing, so a ledger whose words are not all in atomic spans stays `needs_review`; `words_uncovered` names the words and feeds the repair feedback. No word list is involved.
- **Ledger contract 3.** `LEDGER_CONTRACT_VERSION` is `"3"`; the hash covers it. A stored ledger of contract 1 or 2 decodes with `upgraded_from_version` set and `coverage_verdict: needs_review` (the ledger holds no raw prompt, so it cannot be re-evaluated); it is never trusted, and any other combination is refused. Cached trusted verdicts, golden pins and qualification reports bound to ledger contract 2 are stale and must be regenerated by the owning, separately authorized run.
- **Planner repair (every provider).** `claude.roles.planner_primary.repair_attempts` (0 or 1, in every profile, default `0`) allows one `REPAIR` call of a Claude primary after a readable reply that is a repairable failure or a complete-but-untrusted ledger; the bounded Qwen repair is configuration-free. The repair replays the full contract on its own reply. One check in `_attempt` holds every `REPAIR` of every provider to the first reply (decision 276): when that reply resolved into items, the repaired ledger is trusted only if each provider-authored, non-entity item of it survives; otherwise it is `needs_review` with `planner_repair_dropped_requirement`. An atomic item (at most `max_atomic_excerpt_units` units) must return with the same kind and located span. An over-limit item of any other kind than `global` (a long negative, relation, event, identity, count or attribute) may be split, so it needs at least one repaired item of the same kind inside its span. Only the over-limit `global` catch-all imposes nothing, because splitting it is what a repair is for. R-259: the change kind the first reply tagged an item with is held too: a kept item (atomic, or each same-kind part of a split one) must carry the same `change_kind`, a lost or different tag is `planner_repair_dropped_requirement`, and a tagged entity item keeps its tag on every repaired entity overlapping its span. An item the first reply left untagged binds nothing, so a repair may add tags. A first reply that never resolved (schema failure) imposes no obligation (recorded residual). The Claude call is an evaluation-purpose call under the lifetime role and global limits; a refused call is recorded on the ledger and the first result stands. The setting applies only to a Claude primary.

See [the task and audit](../tasks/R2_PLANNER_BINDING_TASK.md), [prompt guidance](../prompts/vlm/requirement-planner.md) and [N044](../docs/note/N044-wp13-phase-c-atomic-decomposition.md). CPU tests establish the contract; live quality and tokenizer/grammar qualification remain separate.
