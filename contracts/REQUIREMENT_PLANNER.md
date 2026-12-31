# Requirement planner (R-261, R-267)

With generation count qualification selected, standalone generation appends `_GEN_SCOPE_V01` to the planner revision and `.generation-scope-1` to the wire revision. Each row requires `count_scope`. COUNT uses `main_subject`, `whole_scene` or `unresolved` from the user's stated intent. Other rows require `inapplicable`. Only an affirmative checked reading carries scope. [Count protocol](../docs/note/GENCOUNT-1226.md).

Checked generation with the predicate inventory selected uses `.generation-negations-3`. Each requirement supplies `negation_complete` (boolean), `negation_count` (integer), and `negation_quotes` (array of strings). The application rebuilds `negation_evidence` before validating the count, quotes, and source binding. `source_selectors` must be empty. Repair feedback uses the provider field names, and inventory evidence remains subject to the first-reply hold.

## Payload v6, wire v16

Sourced standalone edits requesting checked relations use wire v15.1 or v16.2. An affirmative `on` or `in` relation binding one ADD subject and its anchor requires `relation_anchor_role` with `free_region`, `physical` or `uncertain`. The checked relation and participant index share the row. The ledger binds the vote to the relation and anchor by span. A repair cannot supply or change a vote. The existing v15 and v16 profile selectors and payload versions remain supported. [Automatic placement use](../docs/note/R3-auto-add.md#named-empty-placement-regions)

`requirement_planner.wire_revision: v16` selects `requirement-planner-wire-v16.1`
(v16.1: the row `anyOf` is split into the cells of the one role rule, each narrowing `kind`,
`change_kind` and `role`, so a schema reader never sees `negative` on an entity row; the
validator and the config value `v16` are unchanged, and reports labelled `-v16` carry the
full seven-role enum) and `REQUIREMENT_LEDGER_V51` (generation; supersedes `V47`: n7fix6 gives the
generation job its own offer, which has no `object_remove`/`object_replace` change kind and an empty
`source_selectors`, and a sentence saying the request is not an edit) /
`REQUIREMENT_LEDGER_V50` (edit; supersedes `V49`, adding that a quantity on a replace destination is
a `count` row depending only on that destination, bound to its source like the typed `count` form; V49
aligns spatial/positional locators on
removed/replaced targets strictly to `source_selectors` + `retained_anchors` with no linking
`relation`, and requires `change_kind="object_replace"` on `object_replace` removal
`negative` rows while reserving `kind="identity"` for proper named subjects rather than generic
category descriptors on `object_add` replacements) for the standalone Claude, Gemini and local
Qwen planner. Operation-retag repair uses `REQUIREMENT_LEDGER_RETAG_REPAIR_V53` (v15 uses
`REQUIREMENT_LEDGER_RETAG_REPAIR_V56`) and covers two forms, each with the same bound (entities and
spans kept, only one tag changed, never more authority): an `object_replace` entity that should be an
`attribute`, and (n7fix6) a removal `negative` whose `change_kind` is `object_remove` while its
`object_replace` entity says swap, retagged to the entity's. The proof records its `form`
(`entity_attribute` is the default and is not serialized, so stored ledgers keep their bytes; the
merged hosted repair does not take the removal form). V47/V48 resolve the `_CONTEXTUAL_PLANNER_TEXT`
contradiction (`negplan`): an entity-anchored preservation constraint is an unflagged `negative`
(`depends_on` naming that entity, `negative_target: "predicate"`), whereas a participantless
preservation clause naming no entity goes in `non_visual` and never `negative`. V45/V46 update `_PLANNER_SYSTEM_TEXT` so
`clarification` states all three `interpretation` values (`clear`, `usable`, `none`);
`PlannerClarification.interpretation` and `REPLY_SCHEMA` accept `["clear", "usable", "none"]`,
and `RequirementPlannerPayload`, `RequirementLedger`, `ledger_from_planner_payload` and
`CorrectionGate._honoured_clarification` normalize `"clear"` to `None` (no clarification)
without reading `question` text (decision 589). Stored `correction-clarification-v1`
artifacts and job receipts keep strictly `usable` | `none`. V40 changed only the role guidance, to follow the
validator's row rule: an entity with change kind `object_add` (every depicted entity of a
generation) is `final`; `retained` is for an entity whose change kind is not add, remove or
replace. V41 adds one sentence: a negative whose `negative_target` is an entity index states only
that entity's absence and carries no `count_*` field. The validator rule is the next paragraph.
`REQUIREMENT_LEDGER_V42` (edit jobs; superseded by `V43` then `V44`) added one sentence stating the
validator's undeclared-text rule (every letter and digit of an edit prompt lies in a requirement
excerpt or a `non_visual` row, the command word and articles included; an add command is a
`non_visual` row, not a flagged event). A generation job keeps V41.
`REQUIREMENT_LEDGER_V43` (planfail; superseded by `V44`): V42 plus three restated validator rules,
because a planner without a grammar (`prompt_only`) broke each of them in recorded replies: a clause
that keeps or forbids change without naming a thing has no entity participant, so it is a
`non_visual` row and never a negative (`planner_negative_target_participants`); a selector quote is
source-only qualifier text and overlaps no row but its retained anchors (`binding_selector_scope`);
an object carries only the schema's keys and every required key, `stage` included
(`field_extra`, `planner_binding_version`). No validator or role rule changed. A refused
declared negative or selector baseline still skips the one repair (decision 795 supplies only an
omitted `negative_target`). Decision 988 reverses "`field_extra` stays final" and decision 990
generalizes it: a first reply the payload model refused with only repairable labels
(`planner_refusal_repairable`; either provider route, a v16 edit with selectors included) gets the
one configured repair. The repair names the object by list position (`source_selectors[0]: has a
key the output schema does not define; delete every such key`), never the model-written key, and a
reply holding an escaped credential is never shown back. Such a reply is refused as a whole, so it
has no baseline: no selector or flag is read back from it (`WHOLE_REFUSAL_SCOPE`), and the repaired
reply is validated exactly as a fresh reply. A reply holding any final label
(`string_not_unicode`, wrong shapes, `binding_version`, `other_validation`, the historical labels)
stays final (a wrong `contract_version` value is `binding_version`). An absent required wire key
(`stage`, `contract_version`, `non_visual`, `coverage_complete`, `source_selectors`, row `atomic`,
`change_kind`, `left_context`, `right_context`) is a repairable `field_missing` named in the repair;
beside an item fault it is not reported with it, so the repaired reply is checked in full.
An edit job now takes `REQUIREMENT_LEDGER_V44` (removefix): V43 plus the removal-carrier rule
requiring every `object_remove` edit to emit either a `negative` row (`role: "negative"`,
`change_kind: "object_remove"`, `requested_edit: true`, `negative_target` and `depends_on`
naming the target entity index, excerpt containing that entity) or a `counted_removal` `count` row
(`role: "counted_removal"`, `change_kind: "object_remove"`, `count_basis: "removed"`,
`depends_on` naming the target entity index), and point any removal command event's `covered_by`
at that carrier. Ledger admission and `operation_facts` refuse uncarried `object_remove` rows or
folded `edit_verb_event` fragments with `operation_removal_carrier_missing` (`NEEDS_REVIEW`, never
`planning_no_op`), while an existing unflagged `negative` targeting the entity (`negative_target`
in `depends_on`, no `object_remove` command `event`) keeps its absence-constraint semantics so
`admit_operation_retag` and `ChangeKindGate` enforce their own refusals. On V44 (`contract_version`
`"6"`), `object_replace` and `attribute` command events also require a carrier of their class to
fold (`object_add` / `object_replace` negative, or `attribute` / `global` / `attribute` negative);
legacy `"3"` ledgers are unaffected. The one-repair path only supplies the missing removal `negative`
(`depends_on == (target,)`) for targets explicitly named by `operation_removal_carrier_missing`
issues in a non-truncated, unambiguous first reply.

**Undeclared edit text (edplan).** `segment_uncovered` carries the offsets of each run of prompt
text no excerpt or `non_visual` row covers: `trace.uncovered` and `detail.uncovered` hold one
`(segment, start, end)` per run, trimmed to its first and last letter or digit, and the issue span
is their extent (it was the whole segment). `uncovered_word_segment_count` still counts the retired
`words_uncovered` issue only and stays 0 for payload v6; `detail.uncovered_count` is the real
count. The repair request names each run by its quote and segment offsets (at most 8 runs, 80
characters each) and the legal homes: widen an adjacent excerpt, add an item, or list it in
`non_visual`.

**Count on an entity-targeted negative.** Such a negative may carry only the count that restates its
absence: `count_basis` `total` or `at_most` with `count_value` 0 and no `count_value_high`; the
binding ignores it. Any other count group is `binding_negative_target_count` (blocking; the ledger
holds no requirements). It is distinct from `binding_negative_target_span` (entity outside the
exclusion, or a span edge inside a combining sequence) because only the model's count fields are
wrong: the first reply's scope is read as if those fields were absent, so the one repair is
offered, and it is trusted only when it reproduces that scope (every span, target, participant,
flag and selector declaration) with the count fields removed. A repair that still carries the
count, or changes anything else, is `needs_review`. A predicate or text target is unchanged by
this rule. A zero count on such a negative still fails the field check (`count_on_wrong_kind`,
no field authority) and, on an edit, the edit-count check (`count_value` must be positive).
They share one validator. Committed base profiles pin v15. Profile
load refuses merged/nested v16 with `planner_wire_revision_unsupported`.
See [profile setup](../configs/README.md#requirement-planner-wire-and-count-verdict).

Claude uses the [shared reply contract](../configs/README.md#claude-vlm-roles-and-verifier-trust).
Both Claude response modes enforce the v16 kind-specific fields after local decoding.

Each requirement, non-visual row and source selector includes `left_context`
and `right_context`. The focal `excerpt` plus this adjacent context must
match once in the selected source segment under NFC. Use empty context when
the focal quote already identifies one occurrence. Offsets point into the raw
prompt. Only the focal span binds a requirement or earns coverage. Count,
language and retrieval bindings use these checked spans where the wire
supplies them. The selector boundary check still applies.

Requirement roles are `final`, `retained`, `negative`, `preservation`,
`command`, `counted_removal` and `swap`. The validator checks the roles and
lowers them to the v5-shaped graph before running the existing scope,
dependency and edit-authorization checks. Source qualifiers belong in
selectors, and a command uses explicit `covered_by` edges. Every untyped edit
segment is scanned for uncovered material after checked coverage is applied.
Uncovered material requires review.

Repair compares a role-keyed projection of checked focal spans, declarations
and links. Reply-local reorderings may preserve the same graph. Unreadable or
unsafe protected scope refuses repair. An otherwise eligible repair can use a
bounded raw first reply that establishes the absence of selector and negative
scope, even if ordinary binding failed. In that partial graph, protect each
source-bound edge that passes the applicable dependency, relation anchor or
command coverage rules. A repair may re-point an illegal edge subject to the
final decoding, source-binding, coverage and trust checks. Decisions 795 and
856 retain their specific repair exceptions. Evidence binds the wire and the
checked spans.

A first reply refused only for a role that its kind or change kind does not
allow is still a readable repair baseline when the row is neither a negative nor
a flagged command (for example a depicted count labelled `counted_removal`, a
role only for `object_remove` with `count_basis` removed). Its negative
declarations stay protected and the single repair runs. The digest ignores the
role of those rows on both sides, and the repaired reply must pass full v6
validation; a conflicting negative row, flagged command or negative selector
carrier still refuses repair. A tolerated row whose fix would need a different
`count_basis` or a carrier role spends the repair and ends NEEDS_REVIEW, because
those fields stay in the digest.

A v6 quantitative edit needs a matching prompt-count verdict. The opt-in
`count_verdict.route: reader` asks the configured Claude `reviewed_second_reader`
for an integer, unit and exact quantity and noun quotes. The request withholds
the planner's value. The verdict binds the prompt digest, source spans and
target IDs. Missing, mismatched or unavailable verdicts require review.
Unquantified additions, preservation constraints and `remove all` stay under
their own existing checks. The count cohort rides an existing eligible reader
call when available. Otherwise one count-only invocation can use the same role
and existing consent, deadline and budget gates. See the
[acceptance evidence and limits](../docs/note/R3-planner-v16-binding.md).

## Payload v5, wire v15 and shared graph rules

v15 requests use `requirement-planner-wire-v15` and `REQUIREMENT_LEDGER_V54` (n7fix8: the relation-negative clause now teaches only shapes the payload model admits, an integer `negative_target` inside the negative's own excerpt or `predicate` over affirmative entities; n7fix7: two more structural clauses on shared negation clauses and relation negatives; n7fix6: the shared structure text, the illustrations with their counted noun inside the excerpt, and the generation offer; formerly `V35`)
in both language-field modes (`clearstate` updates the shared clarification instruction to name
`clear`, `usable` and `none` while condensing `_PLANNER_SYSTEM_TEXT` to stay within the
configured slot byte budget).
The model can mark a common or proper name of a thing to depict as
`plain_noun_phrase: true`. Writing the image must show, input image pointers and
deixis receive `false`. The application checks the model's evidence structurally.

The request includes the complete `original_prompt` verbatim alongside structural
segments and its source hash. Keys, comments, symbols and formatting remain visible
to the model; code never substitutes character coverage for semantic completeness.

Payload v5 requires the closed `source_selectors` array, including `[]` when
unused. Each row gives `segment`, `excerpt`, `edit_carrier`, `source_target`
and `retained_anchors`. Only an exact unique source quote of an edit can bind.
The edit carrier determines the target and operation. The selector supplies
source grounding and coverage for its own span. It must stay in the edit
carrier's segment and clear of other obligations, except for contained retained
anchors and an exact final relation binding the replacement destination to
retained anchors. The negative fold still sees all final requirements.

The ledger binds the selector spans and resolved IDs to its canonical digest.
Repair preserves the first reply's selector graph, including edit flags, counts,
dependencies and coverage declarations. An unreadable or conflicting selector
baseline refuses. Historical payloads and capture records use their historical
bindings. A source audit can use admitted selector context to ground a target
box. The reviewed plan and its SAM evidence bind the selected mask to that box.
Ambiguous grounding and masks outside the target box require review.

Repairs retain every bound obligation's exact source span, kind and any
declared change tag. Tagged entities likewise retain their exact declaration.
No contained fragment or overlapping item proves that a split preserved meaning;
without an explicit model mapping the changed declaration goes to review.

An edit swap requires a unique, distinct source and destination connected by
the declared graph. A property edit requires an explicit entity binding. The
codes `operation_missing_destination`, `operation_endpoint_conflict`, and
`operation_attachment_conflict` refuse incomplete or conflicting operations
before audit. Existing repairs preserve bound operation declarations. Decision
856 permits the first configured edit repair to retag exactly one destination-less
source entity to `attribute` when its one property and every other declaration
stay bound. The baseline comes from the job's first attempt. The repair records
the first reply SHA-256, stable entity ID, and
original item coordinate. The ledger digest binds this proof. The edit gate
requires target grants for both operation kinds, including on a reused ledger.
Visual grounding, support and editor gates still apply.

The reply must declare root `coverage_complete: true` and `atomic: true` on every
requirement before it can produce a trusted ledger. These are semantic declarations
by the model, not measurements. Every supplied segment must have bound requirement
or non-visual evidence. Missing, false, ambiguous or unbound declarations end in
review. Legacy payloads still decode, but missing declarations do not earn trust.
Durable ledgers carry `model_coverage_complete` and per-item `model_atomic`; missing
evidence downgrades historical trusted status rather than rewriting stored evidence.

Each dependent requirement explicitly supplies `depends_on`, including `[]` when
there is no participant. Entity/global items omit it. Indexes resolve to unique
entity items in the same reply, across source segments; schema, ranges, kinds and cycles are
validated. Text containment, overlap and identity spelling do not add or remove
participants. Current replies never infer omitted dependencies.
The order checker receives the complete source and all declared entity candidates;
its legacy `segment` context field does not impose a participant proximity limit.

Dependent items must supply `negative_target`. Use a strict zero-based entity
index for an excluded object, `"predicate"` for an excluded state, action,
attribute or relation, `"text"` for one excluded verbatim quoted display string, and
`"none"` on non-negative dependent items. Independent items omit the field.
An indexed target must be a bound atomic ENTITY in `depends_on`, contained in
the negative span. Other participants are required visible context and must
lie outside that span. Predicate exclusions require affirmative participants.
Distinct indexed exclusions can share a source span and retain distinct IDs.
A negative about generic writing, letters, captions, logos or watermarks without
a concrete display string uses an entity target. The VLM judges that entity's
absence. For `"text"`, an exact clause around one quoted string can supply the
excerpt. OCR checks only the quoted string.

Only a uniquely owned, contained indexed target seeds a fold. Contained rows
whose dependencies are exclusively folded can follow it. Orphan entities,
multiple contained entities, duplicate target owners and targets still needed by
affirmative obligations require review. A discharged edit command does not count as
still needing its covering negative's exact target. Both repair paths preserve
scope recovered from the first reply, even if another field failed validation.
A non-JSON reply or an object without a usable requirements list has an absent
baseline. A readable list with recoverable scope, including an empty list, has a
recoverable baseline. With either baseline, bounded repair can restore an omitted
negative when it binds to the prompt, passes the typed, text and coverage checks,
and adds no edit authority. Eligible escalation follows the existing route rules.
Parser guard refusals and invalid or unbound declared negatives are unsafe and skip
strict repair. One exception (`negplan`): an unflagged (`requested_edit: false`, non-`text`)
`negative` with `negative_target: "predicate"` and explicit `depends_on: []` is tolerated in the
repair baseline so the one repair may move that unanchored preservation/negation clause into
`non_visual` (with `non_visual` only absorbing those spans and all other requirements/selectors
held equal). The repaired plan must preserve every declared target, source span,
participant and edit flag. Decision 795 allows one repair to supply an omitted target
on an otherwise bound negative. The redacted repair detail records its original
zero-based index as `negative_target_from_repair`.
Historical model negatives without typed scope seed no fold and require review.
Resuming an old plan checks its stored ledger digest before downgrading its
coverage. Pending v1 generation verdict records go to review on restore because
their `ledger_requirements_sha256` predates typed applicability. Completed
records remain historical evidence. A typed declaration
can still be semantically mistaken. `entity_negative_target_count` supplies the
denominator for external adjudication of that error.

A `non_visual` row lying fully inside a bound `source_selectors` span (equality included) is a
redundant second declaration: the selector already covers those letters. Admission drops such a
row by span containment alone (no word, case or language rule) before the overlap check and
records its offsets as `dropped_non_visual` in the redacted attempt detail (absent when none).
A row that only partly overlaps a selector stays refused (`binding_selector_scope`, "Source
selector overlaps non_visual."); the one repair then handles it as before. Nothing is dropped
while a selector is refused (a reply refused for another reason may still record the dropped spans as
evidence). No schema, revision or digest changes: the new
detail field is optional and omitted when empty.

A flagged command event supplies `covered_by`: reply-local indexes of retained
visual requirements that the model declares to carry its intent. They must be
distinct, bound, atomic and cannot point to the command itself or another command.
Missing, empty or unbound declarations review. Code never reconstructs this edge
from negatives, operation tags, adjacency or containment. A fold records durable
`model_carriers` IDs; missing historical carrier evidence cannot earn current trust.
Configured order-check failures, missing reply hashes or non-order verdicts keep the
command. Decision 680 also keeps the command if any `taken` span falls outside the
exact source spans of the ENTITY carriers named by that command's `covered_by`.
A carrier from another source segment is eligible when this command names its
exact span. These model declarations establish structural binding only. Live
semantic accuracy remains unmeasured.

All source evidence binds by exact text after Unicode NFC only, with raw offsets
preserved. Case, whitespace, accents and compatibility characters remain distinct.
A v5 repeated quote must be extended by the model until it identifies one occurrence.
Count/image/negation field quotes bind against the complete prompt, without a
neighbour-segment radius; segmentation cannot overrule the model's declared scope.
The source-selector boundary check applies separately. Integers, polarity,
count basis/unit/noun, relations, anchors and image indexes come from structured
model fields; absent necessary fields remain unverified. Numeric proper names are
valid nouns. A model source noun may differ from an execution label in another
language; code binds the noun quote to source rather than equating their spellings.

The three planner measurement settings `max_atomic_excerpt_units`,
`min_blocking_uncovered_run_units`, and `max_uncovered_unit_fraction` are removed.
Profiles containing any of them are refused with an obsolete-setting error. The
placement guard likewise refuses `veto_synonyms` and `veto_hypernyms`; model
`forbidden_conflict` and anchor IDs supply semantics.
A placement is admitted (code `None`) only when its group's typed context equals the
context re-derived from the authoritative ledger through `placement_proposal_groups`
(P-G4): `forbidden_indices` are every typed NEGATIVE row in ledger order, `keep_indices`
every eligible non-target row, and `visible_keep_indices` an ordered subset of those keeps.
A missing, partial, reordered, duplicate or non-integer tuple refuses as
`PlacementCode.RESPONSE_INVALID`; a ledger with no negative still admits `()`.
Provider, attestation, call-budget and language-field authority policy remain
explicit configuration.

The following sections describe **historical revisions**, not current admission
rules or evidence for V27. Old wire identifiers, measurements and run evidence are
retained as history; they cannot attest a current request.

## Historical wire v7 and earlier behavior

Historical: at this revision (prompt `REQUIREMENT_LEDGER_V22`) new requests advertised `contract_version: "3"` and `requirement-planner-wire-v7`. Current wire and prompt: `requirement-planner-wire-v13` and `REQUIREMENT_LEDGER_V28` (line 3; `src/image_correction/planner_wire_schema.py:38`, `requirement_planner.py:112`). Wire v7 is the one revision that carries both changes first drafted in parallel as "v6": the R-260/R-070 root `clarification` and the F-REMOVAL `requested_edit` flag. The local validator still accepts v2, including omitted version, with historical inference. V2 refuses any `depends_on` field and any `change_kind` field. Wire v5 (R-259) adds `change_kind` to every item: a required member of the closed enum `attribute | object_add | object_remove | object_replace | count | identity | age_or_gender | expression | pose | viewpoint | background | lighting_or_time | style | text | layout`, chosen by the model from the item's own excerpt (no application keyword table, any language). The ledger keeps it as the optional `change_kind` of a non-negative requirement and omits the key when absent, so every stored ledger digest is unchanged. A negative item's tag is dropped unless the item is flagged (below); two items with the same span and kind but different tags or flags are the blocking issue `change_kind_conflict`. Wire v7 (F-REMOVAL part, PM ruling pending user review) adds the optional strict boolean `requested_edit`, offered only on the dependent branch that admits `negative` and never required: the planner sets it on a negative item that orders an existing thing removed, erased or replaced, as opposed to a plain "no X" (decision 514, never flagged). Omitted means false and the ledger omits the key while false, so stored digests are unchanged. The ledger keeps the flag together with its tag only for `object_remove`, `object_replace` and `text`; a flagged item of any other kind loses both at binding, and a flag on any item but a negative or an event is a validation error (on an event it is the edit command, see "The command event" below). A repair reply may keep a flag the first reply set on the same span but never turn one on (`planner_repair_dropped_requirement`, review), including after an unreadable first reply. The merged-VLM Claude escalation applies the same hold to its strict repair (`repair_raised_edit_flag`); the flagged span of a repair must lie inside one the first reply flagged. The edit gate ([AUDIT_PLAN](AUDIT_PLAN.md)) authorises an edit bound to negative requirements only if every bound negative is flagged and the edit's operation is `remove` or `replace`. Application wire 0.5/0.6 is unchanged; the ledger contract is 3 (see below).

Wire v7 (R-260, R-070 part) adds one optional root object `clarification` = `{"interpretation": "usable" | "none", "question": "<string>"}` (both members required, no other key). `usable`: the job continues on the best reading and the question is advisory; `none`: no reading can be carried out. The question is one visible line (no control, line or paragraph separator, bidi control or tag character; at most 4096 characters in the payload). The payload model refuses a malformed object whole, and a v2 payload refuses the key. The ledger keeps it as the optional `clarification` and omits the key while absent, so every stored ledger digest is unchanged; it never alters the status, the coverage verdict or any requirement. The gate honours it only on a complete, trusted ledger, only when `correction.clarification.enabled` is true and only when the question fits `max_question_characters` (otherwise it is ignored, never cut): `none` ends the job `failed` as `request_ambiguous` before the audit call and no edit is attempted (a generate-then-correct job, whose generation already carried out this ledger's reading, ignores a `none`); `usable` is stored and the result is delivered `unverified` as `interpretation_unconfirmed`, never passed. A reply without the object keeps its meaning. The two parts do not interact in the planner reply: a `clarification` never sets, keeps or removes `requested_edit`, a repair may not raise a flag whatever the first reply's `clarification` said, and a flagged negative is still subject to the `request_ambiguous` gate (the order of the gate checks is unchanged).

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
| `planner_binding_ambiguous` | An item's quote, read with its context when it carries one, matches more than one source occurrence under the shared [excerpt-matching rules](#word-edge-matching-and-repeated-words-decision-533-v19), so its span cannot be bound without guessing. |
| `planner_binding_duplicate_conflict` | Duplicate source obligation has different normalized declarations, including explicit versus absent. |
| `planner_binding_inference_conflict` | An explicit target set omits an entity the excerpt span contains, including an empty set. Extra same-segment entity targets are allowed only as the superset rule describes below. |
| `planner_binding_fan_out` | An attribute, count or identity binds more entities than its excerpt contains, or any target when the excerpt contains none and more than one is named. Blocks the ledger's requirements. |
| `planner_binding_negative_target_count` | An entity-targeted negative carries a count group other than a zero total or at-most (see [count on an entity-targeted negative](#payload-v6-wire-v16)). Blocks the ledger's requirements; the one repair is offered. |
| `planner_binding_entity_in_identity` | An entity span lies strictly inside an identity span of the same segment (for example `SMOKING` inside `"NO SMOKING"`). Blocks the ledger's requirements. |

Schema failures use redacted fixed labels. The bounded Qwen repair receives the previous attempt's labels in `schema_validation_codes`, including the precise `planner_binding_*` code for each binding refusal. The repair also receives `schema_validation_problems` naming the row: a v6 role refusal gives the list position, the observed role, the item's kind and change kind and the roles allowed for them (for example an entity with change kind `object_add` allows only `final`); a source-selector refusal names the selector and its carrier position; a dependency cycle names the closing edge. The lines come from the same rule function as the validator and carry only positions, enum members and role names, never reply text; acceptance is unchanged. Domain binding failures are blocking repair feedback and produce `needs_review`, untrusted coverage and no executable requirements. They never drop or reattach an invalid binding. The bounded Qwen-first call sequence and edit-permission gates are unchanged.

A refused binding (any `binding_*` but `binding_negative_scope`) empties the ledger's requirements. For generation retrieval only (`untrusted_ledger.mode: on`; not an edit, decision 1077), the `entity` items that bound in such a reply stay candidate mentions that the keyword judge must affirm; they are not requirements (`contained_entity_spans`). A refused item, what depends on it and any place sharing its text are withheld. A refused edit operation, cut or malformed evidence and a planner deadline give none; a merged reply keeps only its ledger rows.

Optional ledger `planner_payload_version: "3"` labels v3 replies, including omitted bindings. Per-item `binding_evidence` records `explicit_agrees` or `explicit_no_inference`. Absent fields are omitted from v2/structured dumps, preserving historical ledger shapes and hashes. Durable decoding rechecks the evidence version, dependent kind, same-segment entity targets, exact offsets and inference agreement. V1 upgrade refuses the new fields and remains review-only.

Gemini Flash-Lite supports v3 via its projected schema and shared local validation, without granting fallback authorization or increasing call budgets. Qwen3.5-2B remains first. No endpoint was called.

WP13 normalized records carry the version and item evidence. Every v3 row gets graph and inference validation, with or without item evidence: a dependent item without evidence must carry exactly the span-contained entities, and entity or global items carry none. A v3 dependent whose span contains no entity can bind same-segment entities outside it, and a missing or wrong binding fails. The ledger accepts a superset of the contained entities only where the superset rule below allows it; the scorer is unchanged, so gold participants outside a span that contains an entity still score `unscorable`, as in historical rows, not `failed`. Historical rows retain structural scoring. Cross-segment targets, non-entity targets and unnamed scopes remain `unscorable`, not missing. Score records never authorize edits.

## Superset binding, atomic coverage, ledger 3 (R3-PLANNER-CONTRACT, decision 265)

- **Superset binding, restricted by kind.** An explicit `depends_on` set must include every entity whose span the excerpt contains. Over-binding is allowed only to entities the excerpt itself names: a relation, event or negative may list further same-segment participants (an n-ary participant list), while an attribute, count or identity binds exactly the contained entities, or exactly one explicit target when the excerpt contains none. A wider attribute, count or identity binding (`green` bound to three entities) is `binding_fan_out`; an extra target on a participant list widens what must hold and routes a violated or unseen target to review (`observation_dependency_conflict`), so it is a review obligation, not a free pass. Omitted `depends_on` still infers exactly the contained entities. Durable decoding applies the fan-out rule; it does not apply the identity-nesting rule. An explicit empty `depends_on` on an attribute or count remains accepted (recorded residual).
- **Entity inside identity text.** An entity strictly inside an identity span of the same segment is refused (`binding_entity_in_identity`), so `"NO SMOKING"` never yields an entity `SMOKING`. Quoted text that no identity item encloses stays a recorded residual: quoted text typed as one whole entity, an identity item holding only part of the quote with the rest in another item, and an entity that crosses out of the quote. Each needs a malformed excerpt, and a quote-aware check would need a per-script quote taxonomy, which the span rule avoids.
- **Atomic coverage.** Only application-typed spans and planner excerpts of at most `requirement_planner.max_atomic_excerpt_units` units cover words. A longer excerpt, a `global` catch-all and every `non_visual` audit entry cover nothing, so a ledger whose words are not all in atomic spans stays `needs_review`; `words_uncovered` names the words and feeds the repair feedback. No word list is involved.
- **Ledger contract 3.** `LEDGER_CONTRACT_VERSION` is `"3"`; the hash covers it. A stored ledger of contract 1 or 2 decodes with `upgraded_from_version` set and `coverage_verdict: needs_review` (the ledger holds no raw prompt, so it cannot be re-evaluated); it is never trusted, and any other combination is refused. Cached trusted verdicts, golden pins and qualification reports bound to ledger contract 2 are stale and must be regenerated by the owning, separately authorized run.
- **Planner repair (every provider).** `claude.roles.planner_primary.repair_attempts` (0 or 1, in every profile, default `0`) allows one `REPAIR` call of a Claude primary after a readable reply that is a repairable failure or a complete-but-untrusted ledger; the bounded Qwen repair is configuration-free. The repair replays the full contract on its own reply. One check in `_attempt` holds every `REPAIR` of every provider to the first reply (decision 276): when that reply resolved into items, the repaired ledger is trusted only if each provider-authored, non-entity item of it survives; otherwise it is `needs_review` with `planner_repair_dropped_requirement`. An atomic item (at most `max_atomic_excerpt_units` units) must return with the same kind and located span. An over-limit item of any other kind than `global` (a long negative, relation, event, identity, count or attribute) may be split, so it needs at least one repaired item of the same kind inside its span. Only the over-limit `global` catch-all imposes nothing, because splitting it is what a repair is for. R-259: the change kind the first reply tagged an item with is held too: a kept item (atomic, or each same-kind part of a split one) must carry the same `change_kind`, a lost or different tag is `planner_repair_dropped_requirement`, and a tagged entity item keeps its tag on every repaired entity overlapping its span. An item the first reply left untagged binds nothing, so a repair may add tags. A first reply that never resolved (schema failure) imposes no obligation (recorded residual). The Claude call is an evaluation-purpose call under the lifetime role and global limits; a refused call is recorded on the ledger and the first result stands. The setting applies only to a Claude primary.
- **Fresh planner calls (plretry, Claude primary only).** `claude.roles.planner_primary.max_fresh_attempts_after_unusable_reply` (non-negative integer, required, `0` in every committed profile) allows that many further `fresh` attempts when no plan stands after the first `NORMAL` attempt and its repair step, whether the repair was skipped (including `planner_repair_skipped_undeclared_negative` and `planner_repair_skipped_source_selector`), failed or was not due. No plan stands when there is no ledger, or a ledger with no requirement, no clarification and no operation issue (a refused binding empties it); a partial plan stays. The last outcome must be a response, schema, domain or incomplete-coverage failure. If no fresh call gives a plan, the job ends on the first ledger or its skipped repair as without them (on the last empty `fresh` ledger if the first call left none), with every attempt recorded; a `fresh` attempt that brought no reply (not a safety block) does not change whether the edit counts as an unusable reply (decision 1066). A `fresh` attempt is the `NORMAL` prompt again: same provider, model and contract, no repair text, no negative-row repair, no weakened check, no provider switch or local fallback. It is a planner call in `calls_per_job` (the chain sum must fit `requirement_planner.max_attempts`), the job cap, the cloud projections and the Claude ledger (`claude-planner:<sha256(request)>:fresh<n>`); a refused or failed call ends the sequence. Stop (decision 1076, `fresh_call_stop`), whatever the earlier replies left: a `fresh` call that failed on this machine (Claude setup, image transfer, window or USD refusal, call ledger) ends an edit with `planner_identity_missing`. No other `fresh` outcome adds a stop, except the safety stop below. Evidence: every attempt, `fresh` included, is in `planner_attempts` and `attempt_sequence`; the ledger accepts repeated `fresh` entries only after a `NORMAL` entry of the same provider and model. Named-edit profiles refuse either count above `0`.
- **Safety block (decision 1083).** `claude.roles.planner_primary.max_fresh_attempts_after_safety_block` (non-negative integer, required) allows that many `fresh` attempts after a safety-blocked call: the identical request, never reworded. For a job with an input image this includes a blocked repair beside a partial plan, but not one beside a question. A `fresh` call is paid from the count of the outcome right before it; both counts join `calls_per_job`. Stop (`safety_block_stands`, any planner provider, also at `0`): when a planner call was blocked and no usable plan stands, whatever the later calls returned, the job ends `planner_safety_blocked` on the generation path and on the correction API, never with a plan-less edit. A usable plan from a later call lifts the block. A job with an input image needs a trusted plan, on both paths; text-to-image also goes on from a partial plan. An operation issue keeps its own code at the gate.

## Word-edge matching and repeated words (decision 533; V19)

Diagnosis: [R3_PLANNER_WORKFLOW_DIAG_TASK](../tasks/archive/closed-20261231/R3_PLANNER_WORKFLOW_DIAG_TASK.md). Task and audit: [R3_PLANNER_WF_FIX_TASK](../tasks/archive/closed-20261231/R3_PLANNER_WF_FIX_TASK.md).

- **A place is an exact NFC substring (decision 631).** `excerpt_occurrences` (`prompt_segments.py`), which `locate_excerpt` and `excerpt_is_ambiguous` use, returns every place in the segment whose raw text equals the quote under NFC. There is no word-edge rule and no case, accent or separator folding, and every script is matched alike: `in` is a place inside `raincoat`, `D` inside `3D`; `Red` and `red` are different quotes, so `red` in `Red car, red tree` has one place, at the tree. The `prefer_exact` and `any_case` parameters have no effect.
- **Context.** With `left_context` and `right_context` (wire v16, above), the focal quote must resolve to exactly one place, and that place neither starts nor ends on a combining mark.
- **Repeated words.** A quote without context that has more than one place in its segment is `binding_ambiguous` for every item, whether or not a `depends_on` names it; no place is assigned by reply order. A repeated `non_visual` quote is `binding_unbound`. Either refusal empties the ledger.
- **Source selectors** must match exactly once, and neither edge may fall between two letters, digits or combining marks.
- **Repair feedback.** `binding_ambiguous`, `binding_unbound`, `binding_duplicate_conflict` and `change_kind_conflict` each have their own text; `binding_inference_conflict` and `binding_fan_out` share one. `binding_ambiguous` states the repeated-words rule above (one exact place, whatever the kind, with or without `depends_on`) and asks for a longer quote; wire v16 also offers `left_context` and `right_context`. Each names `item N ('excerpt')` when the issue carries an item (the excerpt is read from the previous reply; an unreadable reply leaves the index alone).
- **Reviewed proposals** (`reviewed_ledger`) use the same matching: a quote with no exact NFC place is `ledger_excerpt_not_exact` (the pre-v16 check), and the binder's blocking refusals, repeats included, are `ledger_planner_validation_failed`.

## Quoted identity text and the recorded schema codes (decision 547; V20)

Cause: [R3_V20_ENH_TASK](../tasks/archive/closed-20261231/R3_V20_ENH_TASK.md). e2e-027 (`the single word 'BAKERY'`) had the Haiku medium reply bind a `count` to the `identity` item holding the quoted text; the validator refuses a `depends_on` target that is not an `entity` (`planner_binding_target_kind`, code `binding_target_kind`).

- **Prompt.** One sentence (85 bytes): a count, event or relation about quoted identity text has no entity, so it omits `depends_on`. The validator is unchanged. Seven other sentences were condensed to pay for it (system text 3705 to 3726 bytes, headroom 25 to 4 on each of the 15 committed profiles); the rule each still states is pinned by `test_planner_wf_fix.py`.
- **Codes on every provider.** A Claude planner reply that the payload model refuses keeps its fixed labels (`schema_error_category`, `schema_error_locations`, `schema_error_codes`; never text or values) through `PlannerProviderError.schema_classification`, as the local path does. Its outcome stays `response_failure`, so routing, repair and the paid-call count do not change; `validate_schema_error_evidence` allows the labels on a `response_failure` that carries `response_sha256`. The merged route's `plan_invalid` (a `schema_failure`) records them the same way (`MergedReplyError.schema_classification`).
- **One code per validator error (decision 551).** Every error type a `RequirementPlannerPayload` validator can raise has its own fixed `PlannerSchemaCode`; `other_validation` is left for a type this build has not seen. The three validators that raised a plain `ValueError` (pydantic `value_error`) now raise `PydanticCustomError` with the same condition and message. `PLANNER_PAYLOAD_ERROR_CODES` maps each type; `test_planner_schema_codes.py` fails on a new validator without a row.

  | Code | Condition |
  |---|---|
  | `root_non_object`, `item_non_object`, `non_visual_item_non_object`, `clarification_non_object` | The payload, a `requirements` item, a `non_visual` item or `clarification` is not an object. |
  | `source_offset_pair`, `source_offset_order` | A source start without an end (or the reverse); an end before the start. |
  | `duplicate_dependency_index` | A repeated `depends_on_indices` entry. |
  | `excerpt_blank` | A requirement excerpt that is empty after stripping. |
  | `requested_edit_not_negative` | `requested_edit` on an item that is neither a `negative` nor an `event` one (stored label, kept; decision 561). |
  | `clarification_question_invalid` | A clarification question that is not one visible line. |
  | `string_not_unicode` | A string that is not valid Unicode (a lone surrogate). |

  The same classifier serves the local planner, the Claude planner client and the merged plan; a code is a fixed label, never input text.
- **Saved failing reply (decision 551).** `requirement_planner.schema_failure_capture: {enabled, directory}` (both required; `enabled: false` and `./runs/planner-schema-failures` in every committed profile). On, a reply the payload model refuses, or a schema-valid reply whose attempt ends `incomplete_coverage` (edplan: any planner provider; the record then has `classification: null` and `coverage_issue_codes`, the blocking issue codes, and replay says the schema passed), is written once as `<response_sha256>.json` (opened `xb`, never overwritten) under a directory that must resolve inside `runs/` (`runs/` is Git-ignored). The record holds the reply text, its sha256, provider, model, call id, attempt (`first`/`repair`), path (`local`/`claude`/`merged`) and the classification; never headers, keys or the request. The planner can capture its first attempt and repair; a record over `max_response_bytes` is not saved (`too_large`). The bound is on the saved record, not the reply text: its ASCII escapes make a non-ASCII reply about 3x larger (a 10,000-byte reply gave 30,273 bytes). The result is the evidence label `schema_failure_capture` (`written`, `exists`, `too_large`, `failed`); a write error never changes the planning outcome. Claude stage client also captures bounded malformed JSON for other stage roles when this switch is on. Credential-bearing replies are withheld. Offline replay: `python scripts/replay_planner_schema_failure.py <record under runs/> --max-response-bytes N` prints codes, error types and locations, never a value ([note](../docs/note/N021-qwen-planner-private-failure-capture.md)).
- **Not run.** The live effect of the V20 sentence is `not_run`: the e2e-027 retest is the two-call window `scripts/planner_effort_ab.py --design v20-e2e027` ([manifest](../configs/evaluation/planner-v20-e2e027-retest-20261031.json), [window overlay](../configs/overlays/planner-v20-retest-window.example.yaml)), run only on the user's per-run go.

## Where `requested_edit` goes (decision 554; V21, widened by decision 561)

Superseded in part by "The command event" below: since V22 the flag may also sit on the event that is the order itself.

Cause: demo 2 edit8 (`edit-vn-02`, "Thay bát mì trên bàn bằng một bát phở bò.") had Haiku 5.5 put `requested_edit: true` on the `event` item `Đổi`; the validator refused it (`requested_edit_not_negative` at `requirements.3`). The V17 wording ("order an existing thing taken away or swapped") could be read as "flag the swap item".

- **Prompt.** The flag clause now says `requested_edit` sits on the negative item of the removed or swapped thing only, never on an event, relation or new-object item, and that `change X into Y` is a flagged negative X plus a normal Y. Wording only: the validator, schema (wire v7), binding and merged splice anchors are unchanged, and nothing is moved or dropped automatically. Other wording was condensed without losing a rule (the V18 clause "plain absence never gets that tag" is covered by `never for plain absence`), so the system text is 3726 bytes before and after and the headroom is 4 bytes on each of the 15 profiles.
- **Replay test.** `tests/unit/test_planner_flag_replay.py` runs the saved reply verbatim (`tests/fixtures/planner_flag/edit8_reply.json`) through `load_saved_reply` and `replay_saved_reply` and asserts `requested_edit_not_negative` at `requirements.3`; the corrected shape (flag on a negative item) validates.
- **Not run.** The live effect of the V21 wording on a model is `not_run`; `requirement_planner.py` is FLUX-scoped, so the FLUX HTTP report needs a requal before a rerun.

## The command event (decision 561, rulings 562; V22)

`requested_edit` may also sit on an `event` item that is itself the order to edit (the command in the user's own words, never an action the image shows, never a relation or new item). At binding it becomes `BoundRequirement.edit_command` and never a ledger `requested_edit`, so ledger digests, `ChangeKindGate`, carrier roles and the equivalence judge are unchanged. Only the edit-fragment fold (`fold_edit_fragments`) reads it, and only when the request carries `edit_job: "edit-v1"` (typed field of `CorrectionRequest`, set by the Images Edit entry only; generate-then-correct and every generation caller pass `edit_instruction=False`). A repair may keep a fold of a flagged event, never raise one (`repair_raised_edit_flag`).

- **Event fold (`edit_verb_event`).** A flagged event is dropped from the audited ledger only if it also passes the structural allowlist (object-level change kind, declared non-empty `depends_on`, overlaps no entity, unique span, not referenced) and its order survives in a retained carrier tied to THIS event's own objects (its declared dependency entities), not just its segment: for `object_remove`/`object_replace` a flagged negative whose span contains or equals one of them (or that declares one as its dependency), for `object_add` one of them that is a retained non-event `object_add` requirement. A replace event linked only to the incoming object is carried by a flagged negative of the segment only when every entity the segment takes away has such a negative. Otherwise the event stays and the job goes to review ("Replace the cup with a vase and remove the hat" with no hat negative keeps "remove").
- **Negative re-span (`requested_edit_negative_respan`).** A flagged negative with one contained entity and no count, attribute, relation or identity item inside is narrowed to that entity only if every other letter or digit inside the negative lies inside a flagged command-event span of the same segment ("Đổi bát mì" -> "bát mì" when "Đổi" is a flagged event). An exception ("except the cat"), a new object ("with a dog") or an unflagged number word keeps the span. Residual, accepted (B-F2): an event the planner wrongly flags although it is a depicted action is dropped; only the model's flag guards it, never a word list (S27).
- **Connective fold (`edit_connective`, T-FOLD-RELATION, decision 568).** "Đổi X thành Y": the planner flags the verb but types "thành" as a normal relation (the wire refuses a flag on a relation, `requirement_ledger.py` `_FLAGGABLE_KINDS`), so the event fold had nothing to drop and the audit read an unresolved row ("not applicable to an image"). An unflagged `relation` or `event` item is dropped (its span credited) only when all of this holds, structure only, no word list: change kind `object_replace`; declared dependencies exactly two entities of its segment, X taken by a flagged negative and Y an `object_add` entity no negative takes; a flagged `object_replace` command event of the segment depends on X or Y; its span overlaps no other item and no item declares a dependency on it; and it is the only such item over its (X, Y) pair (two qualifying items, "with" and "in the same pose", fold neither and the ledger stays in review). The repair hold counts this fold too: a connective fold is a raised flag when the first reply flagged no event at all (`repair_raises_edit_command`). A real relation ("on the table", "next to Y", any `layout` or other change kind, any other dependency set) stays. Any other kind (entity, attribute, count, identity, global, negative) is never a connective and stays, so the job goes to review. Fixture: `tests/fixtures/fold_relation_live_v22_reply.json` (one live Haiku V22 reply). Open until integration: T-FOLD-RISKS `order_verdicts` must also gate this fold on the checker's `order` verdict for the flagged event it relies on.
- **Replaced object.** A SATISFIED entity row that is a declared dependency (`depends_on`) of a VIOLATED negative an edit carries (the object the edit removes or replaces; a flagged negative whose span equals its entity's span depends on it) is left out of the preserve list and frozen inapplicable for the post-edit verifier (`replaced_entity_ids`, plan side `plan_replaced_entity_ids`: the negative's id is in an edit's `requirement_ids`). An entity of the same text that no such negative depends on, and a negative no edit carries (a generation job's ordinary negative), exempt nothing; the negative stays mandatory and carries the check.
- **Not run.** The live effect of the V22 wording on Qwen and Haiku is `not_run`; the replay flags are simulated.

## Text carriers (T-E2d, R-262, decisions 514, 515, 524; V18)

- **Who carries a text.** An `identity` tagged `change_kind: "text"` carries a string the image must show. A `negative` with `negative_target: "text"` supplies the tag on the wire and carries a quoted string the image must omit. The ledger retains the change tag only when the negative has `requested_edit: true`. Other kinds carrying the tag are refused as `text_carrier_kind_invalid`.
- **Binding.** A carrier must bind to exactly one place. An excerpt that occurs more than once is placed in this order: the occurrences inside another uniquely placed carrier of the same reply belong to that carrier; then the one occurrence spelled exactly as the excerpt; then the one inside a quoted span. A doubt after that is never guessed. A **present** text still ambiguous is skipped: only that text is `unverified` (`unbound_text_items` on the ledger, plan problem `text_planner_unbound`), no requirement is bound for it, the other requirements keep their trust and its words keep coverage credit (`resolve_planner_credit`, `assess_coverage(credited=)`). An **absent** text still ambiguous is the blocking `binding_ambiguous` plus `text_unbound`: the whole ledger is untrusted and no edit is authorised. A text that does not bind at all (not found, wrong segment, conflicting duplicate) is counted the same way, for every kind but a plain negative.
- **Issue code `text_unbound`.** One value of the closed issue-code set (`PlannerIssueCode`, shared with the attempt detail), non-blocking, naming the reply item (`item`) and the segment; the issue text is never stored. The detail of a skipped item is unlocated: `excerpt_length` and `excerpt_sha256` only, no span, no text; a bound item keeps its final span (also after the carrier relocation above). Stored attempts written before the code existed load unchanged (the set only grew); no schema or contract version moves.
- **Repair.** A repair may keep the carriers of a readable first reply but never add, move or drop one: `planner_repair_changed_text` (planner service, every provider) / `repair_changed_text` (merged route), ledger `needs_review`. Every first-reply text item that never reaches `bound` (unlocated, still ambiguous, unbound dependency or command carrier, conflicting duplicate) is an immutable typed obligation across the whole repair lineage (P-F1): a later reply that leaves it out still reads `unverified` (`carry_unbound_text`; `text_planner_unbound` on a visually complete ledger, `needs_review` where coverage is refused). An item that bound and only lacked `depends_on` or `covered_by` is no obligation, so a repair that adds that metadata reads trusted. A corrected spelling (`OPN` to `OPEN`) stays unverified (decision 670). A first reply that is valid JSON but fails the strict decoders still counts its explicitly tagged text items (`unreadable_text_baseline`, counting only; the decoders and their refusals are unchanged). Invalid JSON or a reply with no readable declaration gives no baseline (recorded residual shared with R-259; a diagnostic would make every such repair untrusted).
- **T-PLANNER-OBS parity.** Every attempt that parsed a payload takes its detail from `analyse_planner_reply` alone, on the planner route and the merged route; a skip or an unverified text adds issues of the closed code set (offsets, enums and counts, never text). An attempt that parsed nothing owes a closed `no_detail_reason`; a path that forgot either fails `planner_evidence_incomplete` at the write and at the job record. The resolver has one core (`_resolve_planner_reply`) behind `resolve_planner_payload`, `resolve_planner_payload_traced` and `resolve_planner_credit`.
- **Limits.** A text piece that repeats verbatim inside the prompt stays ambiguous (absent: `needs_review`; present: that text unverified). `expected_text` in a request is refused as `expected_text_unsupported` by the production service until E2e adds it to the supported fields; with a capability set that names it, each entry must pass `extract_prompt_excerpt` against the original prompt (`expected_text_invalid`). `text_verification.max_expected_texts` and `max_expected_text_characters` are required profile values, never cut. Live planner effect of the V18 sentence is `not_run`.

See [the task and audit](../tasks/archive/closed-20261231/R2_PLANNER_BINDING_TASK.md), [prompt guidance](../prompts/vlm/requirement-planner.md) and [N044](../docs/note/N044-wp13-phase-c-atomic-decomposition.md). CPU tests establish the contract; live quality and tokenizer/grammar qualification remain separate.

## Language fields (wire-v10, T-LANG-MODEL-FIRST, decisions 576/577)

Wire-v10 is the flat item (the two v7 `anyOf` branches) with the additions that cost the hosted compiler nothing. History: v8 (LMF-1 run 1) had flat optionals the hosted projection could not keep empty-free (`minLength`/`minimum` are dropped, so a model wrote `""` or `0`); v9 made that unrepresentable with 24 item branches and never ran: the provider refused it twice (HTTP 400 "Schemas contains too many optional parameters (50) ... limit: 24", part 5c, and "The compiled grammar is too large", part 5d; the 8-branch fallback holds 48 optional parameters and is invalid for the same first reason). v10 keeps the item flat: `polarity` is required on both branches, `requested_edit` is required on the dependent branch (`false` is what an absent flag meant), `image_index` is an integer `enum` 1..64 (an enum survives the projection, so 0 cannot be written), `plain_noun_phrase` exists only on the independent branch, and root `language` has `minItems: 1`. The provider accepted it (HTTP 200, part 5e). It has 20 optional parameters counted once per `anyOf` branch copy (limit 24): 9 on the independent branch (8 language fields and `plain_noun_phrase`), 9 on the dependent branch (8 language fields and `depends_on`), root `clarification` and root `language`; `scripts/claude_schema_complexity.py` counts them offline and a test pins 20. A non-empty quote, a count lower bound and the language tag shape cannot be expressed on that wire, so an empty quote can still be written and stays a local refusal at its exact path; a count of 0 is a valid reading that never attests equality. A payload the local model refuses for a field bound or presence is repaired once (existing `primary_repair_attempts` cap and call counting): the repair prompt names the exact path and the violated bound, never the expected value; a second refusal ends the unit.

Per-item fields `polarity` (`affirmative` | `negative` | `mixed` | `unknown`), `negation_quote`, `count_basis`, `count_value`, `count_value_high`, `count_unit`, `count_quote`, `image_index`, `image_index_quote`, `plain_noun_phrase`, and the root `language` (at most 8 BCP 47 tags). They exist only under `requirement_planner.language_fields.mode: required` (planner prompt `REQUIREMENT_LEDGER_V26`, schema revision `requirement-planner-wire-v12` since G7b, which adds `relation_type` (the 7 `PlacementRelation` values plus `other`) and `relation_anchor` (a list position that must also be in the item's `depends_on`; the anchor ENTITY's text is the relation's anchor name) to a dependent RELATION item on top of `count_noun_quote` of wire-v11 (G2i); an incomplete pair, a position outside `depends_on`, an unlocated anchor or a non-RELATION item refuses the item with `relation_incomplete`, `relation_anchor_not_participant`, `relation_anchor_not_located` or `relation_on_wrong_kind`, and the ledger stores the checked relation by source span; wire-v12 is exactly 24 optional parameters per place, the provider limit (N069), so it has no headroom; merged template `merged_vlm_v06`, `MERGED_VLM_TEMPLATE_ID_V2`); under `off` the contract is wire-v7 byte for byte and a reply with any of them is refused. Implementation: `src/image_correction/language_fields.py` (structure-only checks, no word list), `planner_wire_schema.py` (flat scalars in the two v7 `anyOf` branches, no nested union). Quotes are verbatim and unique in their segment (NFKC and case-folded with an exact map to raw offsets); digits in a count or image quote equal the stated number; only `total` with unit `single` can attest a count, a word numeral stays `unquantified`; a negative quote touches its NEGATIVE item; two items on one segment span and kind must carry equal fields; controls, format, private-use, unassigned and surrogate characters and mixed Latin/Cyrillic/Greek words are refused. Authority needs the mode, one producing identity listed in the profile with a passing LMF-1 report (`report_sha256` verified at composition), every segment item checked `affirmative` and a different reader that affirms it; anything less is removal-only scope or none. The ledger carry of the fields and the cut-over of the language lists are later steps (S3, S4).
