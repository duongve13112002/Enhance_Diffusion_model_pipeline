# REQUIREMENT_LEDGER_V13

The runtime source of truth is `_PLANNER_SYSTEM_TEXT` in `src/image_correction/requirement_planner.py`, rendered with wire v4. This document explains that prompt; it is not a separately loaded template.

Use payload version 3, exact original-language atomic spans and zero-based `depends_on` indexes to entity items in the same reply and segment. Entity/global items omit `depends_on` entirely, even empty arrays; dependent items use unique existing entity indexes without cycles. Separate objects, properties and counts. An attribute, count or identity binds only to the entities its own excerpt names, or to exactly one entity when its excerpt names none; never list more entities. An entity never sits inside a quoted identity text (`"NO SMOKING"` is one identity, with no entity `SMOKING`). Never translate excerpts or expand edit permissions from JSON validity. Schema repair includes fixed application labels in `schema_validation_codes`.

Neutral examples:

- `red cup`: entity `cup` at item 0; attribute `red` with `depends_on: [0]`.
- `蓝色杯子`: entity `杯子` at item 0; attribute `蓝色` with `depends_on: [0]`.
- `car next to a tree`: separate the two entity items; bind the exact relation excerpt to both indexes.

Two non-registered worked examples show whole-sentence decomposition. A: `A tall glass vase with three red tulips on a stone shelf, no water inside.` becomes entities `A tall glass vase`, `three red tulips`, `a stone shelf`; attributes and counts bound to them; `with` and `on a stone shelf` as relations to both participants; `no water inside` as a negative bound to the vase. B: `A chalkboard menu shows the word "SOUP" beside two potted ferns.` becomes entities, an event `shows`, an identity `"SOUP"`, a count `two` and a relation `beside`. Every word sits in one short span; a long or catch-all excerpt covers nothing, and a connector or negation word left out keeps the ledger in review.

Omission keeps containment inference. The `depends_on` set must include every entity the excerpt contains and may add other entities of the segment. An explicit empty array asserts no targets and conflicts with any contained entity. Null is accepted locally as omission; the advertised grammar field is an optional array. Unsupported cross-segment scopes and ungrounded references must remain visible.

V09 and C/X/D are historical evaluation identities. V11 added the binding capability with no measured score gain; V12 added the superset rule, atomic coverage and two worked examples; V13 repairs the examples (`a stone shelf` is entity 5, the quoting is fixed, both are tested to yield a trusted ledger), restricts over-binding to relation, event and negative participant lists and refuses an entity inside identity text (live effect `not_run`). Provider/resource/token settings are unchanged; the V13 system text is kept to the V11 byte size class so the configured byte-level input bound plus the output limit stays below the 8192-token slot (`test_configured_planner_token_budget_upper_bound`). The [completion report](../../tasks/R2_PLANNER_BINDING_TASK.md#completion-report) records compact-request byte bounds; larger prompts, chat framing, repair history and live quality require separately authorized P5 qualification.
