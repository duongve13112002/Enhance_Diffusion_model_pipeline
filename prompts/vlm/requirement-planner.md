# REQUIREMENT_LEDGER_V11

The runtime source of truth is `_PLANNER_SYSTEM_TEXT` in `src/image_correction/requirement_planner.py`, rendered with wire v4. This document explains that prompt; it is not a separately loaded template.

Use payload version 3, exact original-language atomic spans and zero-based `depends_on` indexes to entity items in the same reply and segment. Entity/global items omit `depends_on` entirely, even empty arrays; dependent items use unique existing entity indexes without cycles. Separate objects, properties and counts. Never translate excerpts or expand edit permissions from JSON validity. Schema repair includes fixed application labels in `schema_validation_codes`.

Neutral examples:

- `red cup`: entity `cup` at item 0; attribute `red` with `depends_on: [0]`.
- `蓝色杯子`: entity `杯子` at item 0; attribute `蓝色` with `depends_on: [0]`.
- `car next to a tree`: separate the two entity items; bind the exact relation excerpt to both indexes.

Omission keeps containment inference. An explicit empty array asserts no targets and conflicts with any contained entity. Null is accepted locally as omission; the advertised grammar field is an optional array. Unsupported cross-segment scopes and ungrounded references must remain visible.

V09 and C/X/D are historical evaluation identities. V11 adds a protocol capability with no measured score gain. Provider/resource/token settings are unchanged. The [completion report](../../tasks/R2_PLANNER_BINDING_TASK.md#completion-report) records compact-request byte bounds; larger prompts, chat framing, repair history and live quality require separately authorized P5 qualification.
