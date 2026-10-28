# R-259 change-kind permission model: plan for user review (no code)

Status: **plan only** (PM answer to Q1, 2026-10-23). Nothing here is built; the rental keeps the three flags. Evidence: code inspection of this worktree plus `docs/note/R3-experiment-gap-audit.md` features 1 and 2; no run, no model call.

## What the user asked

R-259 (user: "Tui nghĩ ok nhưng ngoài đời có nhiều case lắm bạn mở rộng dc ko"; "3 có"): edits are permitted per change kind, per target or for the whole image, and an explicit prompt instruction authorises the kind it names, under a configurable deployment ceiling.

## What exists today (verified in code)

- `CorrectionPolicy` holds three trusted flags: `allow_pose_change`, `allow_layout_change`, `allow_global_edit` (`contracts.py:122-124`). The audit plan enforces them only for `RESHAPE_POSE` (`audit_plan.py:767`), for `INTERACTION`/`RELATION`/`RESHAPE_POSE` (`:797`) and for global regions or `GLOBAL` (`:802`). The runtime holds a deployment copy of each flag and refuses a request flag the deployment does not allow (`correction_runtime.py:2093-2095`); the generation-to-correction hand-over sets them from `settings.permissions` (`generation_correction.py:222-224`).
- The operation vocabulary is `EditOperationKind`: attribute, add, remove, replace, reshape_pose, interaction, relation, global (`audit_plan.py:187-195`). Attribute, add, remove and replace need no permission, so an age, gender, identity, style or text change is not distinguished from a colour change.
- A generation request cannot carry permissions: `permitted_change_kinds` in a request is refused (`tests/unit/test_generation_request_v2.py:178`); permissions are profile values.

## Proposed design (smallest that fits)

1. **Closed `ChangeKind` enum** from the R-259 list: `attribute`, `object_add`, `object_remove`, `object_replace`, `count`, `identity`, `age_or_gender`, `expression`, `pose`, `viewpoint`, `background`, `lighting_or_time`, `style`, `text`, `layout`. Adding a kind is a schema change, never a profile string.
2. **Scope** per change: `target` (a ledger entity or region) or `whole_image`. A kind allowed for a target is not allowed for the whole image, and the reverse.
3. **Effective permission = requested kinds ∩ ceiling.** The ledger records `requested_change_kinds`, each bound to a verbatim excerpt of the user's prompt (as every requirement already is). The deployment ceiling `change_kind_ceiling` is a required profile field with no default. A kind the prompt does not name stays denied.
4. **Fail closed.** The planner tags every edit operation with one kind; an unknown, untagged or unnamed kind is refused `change_kind_not_permitted` or `change_kind_above_ceiling`; a weak planner's mis-tag therefore produces a refusal, never extra permission.
5. **Migration of the three flags.** `allow_pose_change` -> `pose`, `allow_layout_change` -> `layout`, `allow_global_edit` -> `lighting_or_time`, `style`, `background` at whole-image scope. A new additive schema version carries `change_kind_ceiling`; until a profile declares it, the old flags keep working unchanged (no silent behaviour change). Profiles that declare both are refused.
6. **Per-kind caps** (for example one round for watermark removal, gap audit feature 11) become possible on the same enum; not part of this plan.

## Five examples (input -> result)

| # | Prompt | Today | With R-259 |
|---|---|---|---|
| 1 | "đổi cô gái thành cụ già" | refused: no age kind exists, the case is reported refused | allowed if `age_or_gender` is in `change_kind_ceiling`; the excerpt "thành cụ già" is the binding |
| 2 | "xóa cái cây bên trái" | local remove, allowed | unchanged: `object_remove` on one target |
| 3 | "đổi sang buổi tối" | refused unless `allow_global_edit` is on | allowed if `lighting_or_time` is in the ceiling, whole-image scope |
| 4 | "làm cô gái cười" | not distinguished from an attribute change | allowed if `expression` is in the ceiling, target scope |
| 5 | "thêm chữ OPEN lên cửa", ceiling without `text` | not distinguished from an add | refused `change_kind_above_ceiling`; the refusal names the kind, nothing is dropped silently |

## Cost and risk

- **Cost:** large (L). Wire-schema migration (clients on 0.5), planner schema and prompt (`requirement_planner.py`, contract v3 -> v4), audit plan, runtime and generation-to-correction hand-over (`correction_runtime.py:2093-2095`, `generation_correction.py:222-224`), config blocks, and the tests of the gap audit section 4 (`test_audit_plan.py`, `test_contracts.py`, `test_config.py`, `test_correction_runtime.py`, `test_generation_correction_adapter.py`, `test_a3_synthesized_placement.py`, `test_planner_contract_v3.py`, `test_planner_wire_schema.py`, `test_generation_planner.py`). I did not re-measure the line counts of those files.
- **Risk:** permission expansion through injected prompt text (mitigated by the excerpt binding and the ceiling); the 2B planner missing a named kind (leads to a refusal); every changed planner prompt moves the pinned digests.

## Questions for the user

1. Start the build after the first rental, or keep the three flags for the whole experiment? (Recommendation: after the rental, because the rental measures with the flags and a wire change moves every pinned digest.)
2. Which kinds belong in the committed ceiling of the H200 profile (recommendation: start with the five of the examples above and add after a measured round)?
3. Is `identity` (changing who a person is) ever allowed by a prompt, or always denied (recommendation: ceiling decides, committed off)?
