# Requirement planner payload v3 and wire v4

New requests advertise `contract_version: "3"` and `requirement-planner-wire-v4`. The local validator still accepts v2, including omitted version, with historical inference. V2 refuses any `depends_on` field. Application wire 0.5/0.6 is unchanged; the ledger contract is 3 (see below).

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
| `planner_binding_inference_conflict` | An explicit target set omits an entity the excerpt span contains, including an empty set. Extra same-segment entity targets are allowed (superset rule). |

Schema failures use redacted fixed labels. The bounded Qwen repair receives the previous attempt's labels in `schema_validation_codes`, including the precise `planner_binding_*` code for each binding refusal. Domain binding failures are blocking repair feedback and produce `needs_review`, untrusted coverage and no executable requirements. They never drop or reattach an invalid binding. The bounded Qwen-first call sequence and edit-permission gates are unchanged.

Optional ledger `planner_payload_version: "3"` labels v3 replies, including omitted bindings. Per-item `binding_evidence` records `explicit_agrees` or `explicit_no_inference`. Absent fields are omitted from v2/structured dumps, preserving historical ledger shapes and hashes. Durable decoding rechecks the evidence version, dependent kind, same-segment entity targets, exact offsets and inference agreement. V1 upgrade refuses the new fields and remains review-only.

Gemini Flash-Lite supports v3 via its projected schema and shared local validation, without granting fallback authorization or increasing call budgets. Qwen3.5-2B remains first. No endpoint was called.

WP13 normalized records carry the version and item evidence. Every v3 row gets graph and inference validation, with or without item evidence: a dependent item without evidence must carry exactly the span-contained entities, and entity or global items carry none. A v3 dependent whose span contains no entity can bind same-segment entities outside it, and a missing or wrong binding fails. The ledger now accepts any superset of the contained entities (see below); the scorer is unchanged, so gold participants outside a span that contains an entity still score `unscorable`, as in historical rows, not `failed`. Historical rows retain structural scoring. Cross-segment targets, non-entity targets and unnamed scopes remain `unscorable`, not missing. Score records never authorize edits.

## Superset binding, atomic coverage, ledger 3 (R3-PLANNER-CONTRACT, decision 265)

- **Superset binding.** An explicit `depends_on` set must include every entity whose span the excerpt contains; extra same-segment entity targets are accepted. An extra target only widens what must hold or what review covers: a violated or unseen extra target routes the dependent to review (`observation_dependency_conflict`) and never authorizes an edit. Omitted `depends_on` still infers exactly the contained entities. Durable decoding applies the same rule.
- **Atomic coverage.** Only application-typed spans and planner excerpts of at most `requirement_planner.max_atomic_excerpt_units` units cover words. A longer excerpt, a `global` catch-all and every `non_visual` audit entry cover nothing, so a ledger whose words are not all in atomic spans stays `needs_review`; `words_uncovered` names the words and feeds the repair feedback. No word list is involved.
- **Ledger contract 3.** `LEDGER_CONTRACT_VERSION` is `"3"`; the hash covers it. A stored ledger of contract 1 or 2 decodes with `upgraded_from_version` set and `coverage_verdict: needs_review` (the ledger holds no raw prompt, so it cannot be re-evaluated); it is never trusted, and any other combination is refused. Cached trusted verdicts, golden pins and qualification reports bound to ledger contract 2 are stale and must be regenerated by the owning, separately authorized run.
- **Claude primary repair.** `claude.roles.planner_primary.repair_attempts` (0 or 1, in every profile, default `0`) allows one `REPAIR` call after a readable reply that is a repairable failure or a complete-but-untrusted ledger. The repair replays the full contract on its own reply, so a repair that drops a requirement is not trusted. It is an evaluation-purpose call under the lifetime role and global limits; a refused call is recorded on the ledger and the first result stands. The setting applies only to a Claude primary.

See [the task and audit](../tasks/R2_PLANNER_BINDING_TASK.md), [prompt guidance](../prompts/vlm/requirement-planner.md) and [N044](../docs/note/N044-wp13-phase-c-atomic-decomposition.md). CPU tests establish the contract; live quality and tokenizer/grammar qualification remain separate.
