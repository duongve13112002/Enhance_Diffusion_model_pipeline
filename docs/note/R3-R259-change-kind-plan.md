# R-259 change-kind permission model: plan and as-built record

Status: **built (T-R259, decision 512; unit-tested, no live run)**. The plan below was the user-reviewed starting point; the next section records what was built and how it differs. Plan evidence: code inspection plus `docs/note/R3-experiment-gap-audit.md` features 1 and 2; no run, no model call. Built evidence: the unit tests named below; a live planner effect of the new `change_kind` tag is `not_run`.

## As built (T-R259)

- **Module** `src/image_correction/change_kinds.py`: `ChangeKind` (15), `ChangeScope`, `SCOPES_BY_KIND`, `ChangeKindGrant`, the reason codes, `authorize_change` and `ChangeKindGate`. Fail-closed invariant: an edit is allowed only when every bound requirement is known, non-negative and tagged with exactly the edit's kind, and `(kind, scope)` is in both the request grants and the deployment ceiling. Refusal codes: `change_kind_untagged`, `_mismatch`, `_binding_ambiguous`, `_not_permitted`, `_above_ceiling`, `_scope_not_permitted`.
- **Ceiling** `policy.change_kind_ceiling` (and the handoff's `permissions.change_kind_ceiling`) is required with no default; it replaces nothing silently: the three flags remain real fields and a validator keeps them equal to "the ceiling holds a `pose` entry", "holds a `layout` entry" and "holds any `whole_image` entry". Committed profiles translate their flags; `identity`, `age_or_gender`, `expression`, `viewpoint` and `text` stay off.
- **Request** `CorrectionPolicy.change_kinds` is optional and excluded from the dump while empty, so `policy_sha256` and every stored digest are unchanged. Empty means the flag-implied kinds. The runtime refuses explicit kinds above the ceiling at admission.
- **Binding** The planner tags each item with `change_kind` (closed enum in the grammar, wire `requirement-planner-wire-v5`, prompt `REQUIREMENT_LEDGER_V15`; no keyword table, any language). The tag is bound to the item's verbatim excerpt like the rest of the requirement. A negative requirement carries no tag and authorises nothing; a conflicting duplicate tag blocks the ledger (`change_kind_conflict`). `observation_audit` stamps `EditOperation.change_kind` with the common kind of the bound requirements, else leaves it empty, which the gate refuses. The gate runs in the audit-plan validation context, built by `AuditInvocation.change_kind_gate()`; the three production invocations all pass the ceiling (an AST test enforces it).
- **R-028** `structure_verified` is refused at load unless `correction.review.structure_calibration {run_id, report_sha256}` names a calibration record; committed profiles stay `completed_unverified_only`. Residual: shape check only; no calibration report location exists in config or `runs/` to verify the sha256 against.
- **F-REMOVAL (option b, PM rulings pending user review).** Wire v7 and prompt V17 (the F-REMOVAL draft was first numbered v6/V16) add the optional planner flag `requested_edit` on a negative item. An edit bound to negatives is authorised only if every bound negative is flagged with `object_remove`, `object_replace` or `text` and the edit's operation is `remove` or `replace`; a plain "no X" (decision 514) stays refused; a repair never turns the flag on; the merged-VLM equivalence compares it. Details: [implementation notes](../../implementation-notes.md), [task file 3d](../../tasks/archive/closed-20261231/R3_R259_TASK.md); live effect `not_run` (pre-registered probe `scripts/removal_flag_probe.py`).
- **Fix round 1 (review of 45e2866c).** A repair is held to the first reply's change kinds (`ReplyObligation.change_kind`, entity `EntityKindBinding`); `AuditInvocation.change_kind_ceiling` is required, `UNGATED_CHANGE_KINDS` is the one named opt-out (Sprint 4 evaluation cases only, guarded by an AST test over `src` and `scripts`).
- **Not done / open:** per-kind caps (plan item 6); live effect of the tag on a 2B planner; a violated "no X" requirement is refused `change_kind_not_permitted` (negatives authorise nothing); a legacy full-plan audit without a ledger is refused `change_kind_untagged` once a ceiling is set; a mixed-kind global requirement is refused `change_kind_binding_ambiguous` (the assembler does not split it).
- **Tests:** `tests/unit/test_change_kinds.py` (pure function and Hypothesis properties), `test_change_kind_plan.py` (ledger, planner payload, plan gate, invocation), `test_change_kind_config.py` (ceiling required, override and refusal, flag agreement, handoff bound, request kinds, R-028), plus the runtime admission tests in `test_correction_runtime.py`.

## Plan as reviewed (historical)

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
