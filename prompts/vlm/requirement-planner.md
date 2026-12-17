# Requirement planner prompts

`REQUIREMENT_LEDGER_V51` (generation; supersedes `V47`) / `REQUIREMENT_LEDGER_V50` (edit; supersedes `V49`, adding the destination-quantity sentence: a quantity on a replace destination is a `count` row depending only on that destination) are the standalone v16 (`requirement-planner-wire-v16.1`) opt-in revisions, and `REQUIREMENT_LEDGER_RETAG_REPAIR_V53` uses the same payload for v16 operation-retag repair (superseding `V48` and earlier `V38`–`V40` drafts). `n7fix6` (R-261/R-259, decision 999): `V51` and the v15 `V52` add `_PLANNER_GENERATION_TEXT` to a generation job (the request is not an edit, so no `object_remove`/`object_replace` and empty `source_selectors`; "no X / without X / not X but Y" is one `negative` for X plus Y as its own `entity`), the generation wire schema no longer offers `object_remove`, `object_replace` or any `source_selectors` item, v15 gains `_PLANNER_V15_STRUCTURE_TEXT` (the v16 structural rules that hold for both wires), and every count illustration states its noun inside the counted excerpt (`REQUIREMENT_PLANNER_ILLUSTRATIONS_V02`). The edit prompt `V50` is unchanged. `n7fix7` (v15 only, `V53`/`RETAG_REPAIR_V55`): `_PLANNER_V15_STRUCTURE_TEXT` ends with two structural clauses: a negative about where or how something is names both participants, and negatives sharing one negation clause all use that whole clause as the excerpt (Haiku and Sonnet nested coordinated negatives after the own-excerpt sentence and failed `negative_scope_fold`/`negative_target_binding`; `negative_scope_fold` itself is unchanged). `n7fix8` (v15 only, `V54`/`RETAG_REPAIR_V56`): the relation-negative clause is replaced. It asked for a `predicate` negative whose `depends_on` names both participants; with the excluded entity tagged polarity `negative` the payload model refuses that (`planner_negative_target_participants`, `requirement_ledger._negative_target_error`: a predicate needs affirmative entity participants; Haiku relation rows 21/24 before the clause, 9/24 after). The structure text now says: an integer `negative_target` names an entity inside the negative's own excerpt, a relation negative's excluded entity included; otherwise `predicate` with only affirmative entities in `depends_on`. The coordinated-negatives clause is unchanged. The v16 prompts do not carry the structure text and are unchanged. The retag repair also covers one removal `negative` whose `change_kind` disagrees with its `object_replace` entity: only that negative's tag may change, to the entity's. V47/V49/V47 retag-repair align `_CONTEXTUAL_PLANNER_TEXT` with the validator: an entity-anchored preservation constraint is an unflagged `negative` (`depends_on` naming that entity, `negative_target="predicate"`), whereas a participantless preservation clause naming no entity goes in `non_visual`, never `negative`. `REQUIREMENT_LEDGER_V49` additionally clarifies `_PLANNER_EDIT_REPLY_TEXT`: spatial/positional locating phrases for `object_remove`/`object_replace` targets belong only in `source_selectors` (referencing retained `entity` rows via `retained_anchors`, never in a `relation` linking removed/replaced + retained, which triggers `binding_negative_scope`), and the removal `negative` row of an `object_replace` entity must carry `change_kind="object_replace"`, never `"object_remove"`; `kind="identity"` is reserved strictly for proper named persons, characters, brands, designs, or places (keeping generic category or type descriptors in `entity` or `attribute`, never as a separate `identity` row on an `object_add` replacement entity). The v16 opt-in requests payload version `"6"`, adds focal-quote context and typed roles before the shared graph checks (with `object_add` entities marked `final`, and `retained` used only where the change kind is not add/remove/replace), routes count-limit boundary negatives whose counted noun lies outside `excerpt` to `negative_target="predicate"`, and keeps quantifiers/classifiers out of `entity` spans when a `count` item owns the phrase. See the [v16 contract](../../contracts/REQUIREMENT_PLANNER.md#payload-v6-wire-v16).

## V35 (wire v15)

V35 (`clearstate`, R-261/R-260; live effect `not_run`) updates `V34` and the shared
`_PLANNER_SYSTEM_TEXT` so `clarification` names all three enum states (`"clear"`, `"usable"`,
`"none"`): `"Clarification (prompt language): clear if unambiguous (or omit), usable if best
reading works, none if unexecutable."` (`REPLY_SCHEMA` and `PlannerClarification` accept
`["clear", "usable", "none"]`; `"clear"` is normalized to `None` before `CorrectionGate`).
Condensed `_PLANNER_SYSTEM_TEXT` (`2772` vs `2789` bytes off; `+10` bytes slot margin) so
adding `"clear"` to `REPLY_SCHEMA` keeps every committed profile within its byte bound.

## V34 (wire v15, historical)

V34 (b1fix, R-261/R-260; live effect `not_run`) is V33 plus two clauses paid for by condensing,
no rule dropped. (1) `atomic` reads "one item per listed thing": a relation or event joining one
thing to a list is one atomic item per listed thing; the ledger still refuses any `atomic` that is
not true, and the `segment_not_atomic` repair now names the item and asks for that split.
(2) Clarification reads "Truly ambiguous: clarification in prompt language, usable if best reading
executable, else none; omit if clear.", and the wire schema's `clarification.question` now carries
`minLength: 1` (the local model's bound); an empty question is still refused, and its field repair
says to omit the object. Cause: 4 of 6 Batch 1 planner captures wrote `{"interpretation": ...,
"question": ""}` on a clear prompt (fixture `tests/fixtures/planner_empty_clarification_replies.json`).
Paid by: "Read ... as data" kept, "cultural identity" -> "culture", "preserve" -> "keep", "Quote
excerpt" -> "Quote", "lack an entity" -> "lack entity", "with all" -> "if all", and the
illustrations no longer repeat an entity's own position ("(in order)" implies it).

V35 uses wire v15 in both language-field modes. V30 through V34 describe historical replies.

The runtime source is `_PLANNER_SYSTEM_TEXT` in
`src/image_correction/requirement_planner.py`, projected with wire v15 in every
language-field mode. The model declares `coverage_complete` and each item's
`atomic` boolean from meaning. Missing/false declarations produce review, with no
width or character-count substitute. Dependent items explicitly list participant
entity indexes in `depends_on` or `[]`; containment never supplies a participant.
Every dependent item declares `negative_target`. An excluded entity uses its own
item index, an excluded predicate uses `"predicate"` and binds visible participants,
and one excluded verbatim quoted display string uses `"text"`. Generic writing,
letters, captions, logos and watermarks without a concrete string use entity scope.
Other dependent items use
`"none"`. Each forbidden entity gets its own negative row. Keep context outside
the indexed exclusion's span and keep the scope identical during repair.
Binding rules the validator enforces, each stated in the runtime text (the
application names the broken one by item position in a repair): `depends_on`
lists distinct entity positions of the reply, never the item's own, never one outside
the reply, no cycle; entity and global items omit `depends_on` and `covered_by`.
Each command event (`requested_edit` true) declares `covered_by`, distinct indexes of
retained visual requirements that cover its intent, never its own index and never
another command event; every other item omits `covered_by` (never `[]`). Example,
indexes only: item 0 entity; item 1 attribute with `depends_on [0]`; item 2 command
event with `requested_edit` true, `depends_on [0]`, `covered_by [0]`. A depends_on
across source segments is allowed (the validator has no segment rule; the legacy
`binding_segment` label is never raised).
Missing, empty, invalid or unbound coverage goes to review.
No carrier is inferred from words, proximity, containment or operation tags.

A swap links one `object_replace` source to a distinct `object_add` destination.
An in-place property attaches to one retained entity by `depends_on`. A property
of an incoming entity attaches to that destination. A repair preserves the
declared kinds, endpoints, and attachments through any index remapping.
`REQUIREMENT_LEDGER_RETAG_REPAIR_V56` (v15; `REQUIREMENT_LEDGER_RETAG_REPAIR_V53` for v16) applies decision 856 to the first eligible
edit repair. The model rereads the original and may change the indicated
entity's `object_replace` tag to `attribute` for an in-place property change, or (n7fix6) the
one removal negative's `change_kind` to its `object_replace` entity's.
All other declarations must compare equal; the entity keeps its tag and no span moves.
Ambiguity or a true swap stays in review.

Give `source_selectors: []` when there is no source-only qualifier. A selector
gives the exact quote and segment, the existing `edit_carrier` index, its
`source_target` index and the entity indexes in `retained_anchors`. The qualifier
locates the old source instance. Give preservation, quantity and final-state
relations their own explicit bindings.

| Prompt | Selector and final obligations |
| --- | --- |
| Remove the bicycle leaning against the wall. | Bind the removal to the bicycle. Use “leaning against the wall” to locate it. Keep the wall as an anchor, and bind the command through `covered_by`. |
| Remove one of the birds from the wire. | Bind a typed decrement of one bird. Use “from the wire” to ground the eligible source group. Keep the wire and remaining birds. |
| Đổi bát mì trên bàn thành một bát phở bò. | Use “trên bàn” to locate the old bowl. The table stays. A final relation using the same quote can bind the new bowl to the table. |
| Remove the bicycle and keep it leaning against the wall. | Keep the relation as a final obligation with the bicycle as a participant. The conflict blocks admission. |

See the [requirement planner contract](../../contracts/REQUIREMENT_PLANNER.md)
for the application's order-check admission after the planner reply.
The request carries the entire original prompt, including structure, comments and
symbols. A repair retains exact obligation spans/kinds/change tags; containment or
overlap cannot certify a semantic split.
All quotes bind by exact NFC text only, preserving case, spacing and compatibility
characters. The model extends ambiguous quotes. Quantities, nouns, negation,
relations and image references come from structured readings, including numeric
names and mixed scripts; code never parses their prose. No extra model call is added.

The paragraphs below are historical prompt/research descriptions. Their width,
word-edge, digit-agreement, inference and V22/V24 fit statements do not describe or
prove the current V54 (v15) / V50–V51 (v16) contracts. Current prompt/schema digests are tested from the
rendered bytes; historical tokenizer measurements must not be reused for V35 or V47–V54.

## Historical REQUIREMENT_LEDGER_V22

The runtime source of truth is `_PLANNER_SYSTEM_TEXT` in `src/image_correction/requirement_planner.py`, rendered with wire v7. This document explains that prompt; it is not a separately loaded template.

Use payload version 3, exact original-language atomic spans and zero-based `depends_on` indexes to entity items in the same reply and segment. Entity/global items omit `depends_on` entirely, even empty arrays; dependent items use unique existing entity indexes without cycles. Separate objects, properties and counts. An attribute, count or identity binds only to the entities its own excerpt names, or to exactly one entity when its excerpt names none; never list more entities. An entity never sits inside a quoted identity text (`"NO SMOKING"` is one identity, with no entity `SMOKING`), and a count, event or relation about such a text binds to no entity (V20: omit `depends_on`). Never translate excerpts or expand edit permissions from JSON validity. Schema repair includes fixed application labels in `schema_validation_codes`.

Neutral examples:

- `red cup`: entity `cup` at item 0; attribute `red` with `depends_on: [0]`.
- `蓝色杯子`: entity `杯子` at item 0; attribute `蓝色` with `depends_on: [0]`.
- `car next to a tree`: separate the two entity items; bind the exact relation excerpt to both indexes.

Two non-registered worked examples show whole-sentence decomposition. A: `A tall glass vase with three red tulips on a stone shelf, no water inside.` becomes entities `A tall glass vase`, `three red tulips`, `a stone shelf`; attributes and counts bound to them; `with` and `on a stone shelf` as relations to both participants; `no water inside` as a negative bound to the vase. B (V19, Chinese, an unspaced script, so the example set is mixed-language, decision 534; V18 and earlier showed an English chalkboard sentence here): `一只猫坐在红色椅子旁边。` becomes entities `一只猫` and `红色椅子` (the classifier joins its noun), a count `一只`, an event `坐在` (the particle joins its verb), an attribute `红色` and a relation `旁边`. Every word sits in one short span; a long or catch-all excerpt covers nothing, and a connector or negation word left out keeps the ledger in review.

Every item also carries `change_kind` (R-259), one of the closed list `attribute`, `object_add`, `object_remove`, `object_replace`, `count`, `identity`, `age_or_gender`, `expression`, `pose`, `viewpoint`, `background`, `lighting_or_time`, `style`, `text`, `layout`: the kind of change that the item's own excerpt asks for. The model chooses the value from the excerpt in the prompt's language; the application keeps no keyword table. The tag is required by the grammar and never widens an edit permission by itself: the deployment ceiling and the request grants still decide ([contract](../../contracts/AUDIT_PLAN.md)).

A negative item is by default a description of what must be absent: its tag is ignored and it authorises no change (decision 514). V17 (F-REMOVAL part, PM ruling pending user review) adds the optional boolean `requested_edit` on a negative item. The planner sets it true only when the user's own words order an existing thing taken away or swapped (in any language), only on the negative item of that thing and on the event item that is the edit order itself (V21, decision 554: never on a depicted action, relation or new-object item; V22, decision 561: the event flag is the edit command; an order turning X into Y is a flagged negative X plus a normal item Y), and then names `object_remove`, `object_replace` or `text` for it. It stays out for plain absence, a request to keep something, an exception or a double negation. Omitted means false and the key is left out of every dump, so stored ledger digests are unchanged. The application never infers the flag from words: it only checks the structure. A flagged item with any other kind loses both the flag and the kind at binding; two items with the same span and different flags are the blocking issue `change_kind_conflict`; a repair may keep a flag the first reply set but never turn one on.

The reply may also carry one optional `clarification` object (R-260, R-070): `{"interpretation": "usable" | "none", "question": "<one line in the prompt's language>"}`. `usable`: the prompt can be carried out on a best reading and a question would still help (`make it nicer` reads as a global enhancement, question `Lighting, colour or style?`). `none`: no reading can be carried out (`put it there` with no reference and no placement, question `Where should it go?`). The model omits the object for a clear prompt and never asks out of caution. The application never writes a question itself and keeps the object only on a complete, trusted ledger and only when `correction.clarification` is on and the question fits `max_question_characters` (a longer one is ignored, never cut). It never changes a requirement, the coverage verdict or any permission; it is advisory text, stored once per job and shown on the job receipt only in the two cases above ([contract](../../contracts/REQUIREMENT_PLANNER.md)).

Omission keeps containment inference. The `depends_on` set must include every entity the excerpt contains and may add other entities of the segment. An explicit empty array asserts no targets and conflicts with any contained entity. Null is accepted locally as omission; the advertised grammar field is an optional array. Unsupported cross-segment scopes and ungrounded references must remain visible.

V09 and C/X/D are historical evaluation identities. V11 added the binding capability with no measured score gain; V12 added the superset rule, atomic coverage and two worked examples; V13 repairs the examples (`a stone shelf` is entity 5, the quoting is fixed, both are tested to yield a trusted ledger), restricts over-binding to relation, event and negative participant lists and refuses an entity inside identity text (live effect `not_run`). V14 (decision 374) types named places, landmarks, insignia and named cultural items as identity, and a bare name (`Landmark 81`) is also its own entity with the same excerpt, so the P4 `identity_unreferenced` cap and the P3 name-key match see it (live effect `not_run`). V15 (R-259) adds the required `change_kind` tag (wire `requirement-planner-wire-v5`; live effect `not_run`). V16 was drafted twice in parallel and never shipped as one revision; V17 carries both changes (wire `requirement-planner-wire-v7`; live effect `not_run`). (F-REMOVAL) adds the optional negative-item flag `requested_edit` (pre-registered probe `scripts/removal_flag_probe.py`). (R-260) adds the optional `clarification` object. Provider/resource/token settings are unchanged; the V14 system text is kept to the V11 byte size class so the configured byte-level input bound plus the output limit stays below the 8192-token slot (`test_configured_planner_token_budget_upper_bound`). The [completion report](../../tasks/R2_PLANNER_BINDING_TASK.md#completion-report) records compact-request byte bounds; larger prompts, chat framing, repair history and live quality require separately authorized P5 qualification.

V18 (T-E2d, R-262, decisions 514, 515, 524) adds one sentence, the text carrier: text the image must show goes into an `identity` item, text an order takes away or swaps goes into a `requested_edit` negative item, both with `change_kind` `text`, one text per item, and a plain absence rule never gets the tag. Wire stays `requirement-planner-wire-v7` (schema bytes unchanged); the live effect is `not_run`. The sentence pushed the largest probe prompt 250 bytes over the 8192-token slot, so the PM ruling condensed `_PLANNER_SYSTEM_TEXT` from 3784 to 3423 bytes (wording only; the 15 `change_kind` values stay in the schema enum, `Use contract_version 3. ` and `Return exactly one JSON object matching OUTPUT_SCHEMA.` stay byte-exact for the merged contract). Headroom (slot context minus the byte-level input bound minus `max_output_tokens`) is 307 bytes on each of the 14 committed profiles that carry both `vision` and `requirement_planner` with a context size and slots, re-measured after the merge with T-PLANNER-OBS (which changed no prompt text); the next prompt sentence has 307 bytes to spend before `test_configured_planner_token_budget_upper_bound` fails. Binding rules for an ambiguous text, the issue code `text_unbound` and the repair hold: [contract](../../contracts/REQUIREMENT_PLANNER.md#text-carriers-t-e2d-r-262-decisions-514-515-524-v18).

V19 (decision 533, T-PLANNER-WF-FIX; wire stays `requirement-planner-wire-v7`, live effect `not_run`) states the rules the resolver already enforced and the prompt did not: one uncovered word leaves the prompt in review; function words (articles, coordinators, particles, classifiers, case markers) join a neighbour (the V18 join rule named only English articles and coordinators); a count, attribute or identity lists only the entities inside its excerpt, or exactly one; never an entity inside an identity; an excerpt with `depends_on`, or listed in one, occurs once as a whole word in any script (extend it) while other repeated words get one item per place in prompt order; one span and kind has one `change_kind`. A repair is told to keep every other item's excerpt and kind unchanged (repair text only, so the normal prompt does not grow). The English chalkboard example is replaced by a Chinese one; the user writes in many languages (decision 534), so no single-language example is used. System text is 3705 bytes (V18: 3423); headroom is 25 bytes on each of the 15 committed profiles with `vision` and `requirement_planner` (the earlier "14" missed `configs/external-sam3.example.yaml`; `test_planner_wf_fix.py` covers all of them); no profile value changed. Matching, repeats and feedback: [contract](../../contracts/REQUIREMENT_PLANNER.md#word-edge-matching-and-repeated-words-decision-533-v19).

V20 (decision 547, T-V20-ENH; wire stays `requirement-planner-wire-v7`, live effect `not_run`) adds one sentence to `_PLANNER_SYSTEM_TEXT`: a count, event or relation about a quoted identity text has no entity, so it omits `depends_on`. Cause: the Haiku A/B run `e2e-027` medium (`runs/planner-effort-ab/`) bound a count, an event and a relation to its `BAKERY` identity item, and the validator refuses a non-entity target (`binding_target_kind`); the V19 text gave such a statement no legal target. The sentence needs 84 bytes, so the system text was condensed without dropping a rule (task file `R3_V20_ENH_TASK.md`, step 1): it is 3726 bytes (V19: 3705, +21); headroom is 4 bytes on each of the 15 committed profiles; no profile value changed.

V21 (decision 554, T-PLANNER-FLAG; wire stays `requirement-planner-wire-v7`, live effect `not_run`) fixes where `requested_edit` goes. Cause: demo 2 edit8 (`edit-vn-02`) had Haiku 5.5 flag the `event` item `Đổi` of a swap, and the validator refused it (`requested_edit_not_negative`). The flag clause now reads "on its negative item only, never on an event, relation or new item ('change X into Y' = flagged negative X, normal Y)" (+109 bytes). Condensed to pay for it, no rule dropped: the target/cycle sentence, "this reply's array and segment", the `none` clarification example, `(an allowed value)` after `change_kind` (the enum is in OUTPUT_SCHEMA), "copied exactly", the verb `take out`, and the V18 clause "plain absence never gets that tag" (the flag clause keeps `never for plain absence`). System text 3726 bytes (V20: 3726), headroom 4 bytes on each of the 15 profiles; no validator, schema or profile change. Replay of the saved reply: `tests/unit/test_planner_flag_replay.py` ([contract](../../contracts/REQUIREMENT_PLANNER.md#where-requested_edit-goes-decision-554-v21)).

V22 (decision 561, T-LEDGER-FOLD; wire stays `requirement-planner-wire-v7`, live effect `not_run`) lets the same optional boolean `requested_edit` also sit on an `event` item that is the edit order itself (the command such as "change" or "into" in the user's own words, not an action the image must show); it never sits on a depicted action, a relation or a new-object item. The flag clause now reads "on its negative item and on the event that is the order itself, never on a depicted action, relation or new item (an order turning X into Y = flagged negative X, flagged order event, normal Y)". The application never infers it from words: at binding an event's flag becomes `BoundRequirement.edit_command` and never a ledger `requested_edit`, so every ledger digest is unchanged; only the edit-fragment fold reads it, and only on a job whose request carries the typed `edit_job` marker. A repair may keep an event flag the first reply set, never raise one. System text 3653 bytes (3720 before G7d took the English cue example words out of this unreleased revision; V21: 3726, condensed to pay for the clause: "image prompt", "(its number)", "that segment", the `none` clarification gloss, "erase"), headroom 10 bytes on each of the 15 profiles; no schema or profile change.

## V23 language fields (T-LANG-MODEL-FIRST, decisions 576/577; only under `requirement_planner.language_fields.mode: required`)

At V24, `required` rendered `REQUIREMENT_LEDGER_V24` (part 6: V23 plus one language-neutral sentence, a number or position that only names a reference image is not a count, and the `depends_on` sentence of the field repair text) with wire `requirement-planner-wire-v10` (part 5e: the flat item the hosted provider accepted; `polarity` is required, `requested_edit` is required on dependent kinds with `false` meaning not requested, `image_index` is an integer enum starting at 1, `plain_noun_phrase` exists only on entity/global items, and 20 optional parameters stay under the provider's limit of 24). It appended language guidance to the V22 system text and added the flat item fields `polarity` (required on the wire), `negation_quote`, `count_basis`, `count_value`, `count_value_high`, `count_unit`, `count_quote`, `image_index`, `image_index_quote`, `plain_noun_phrase`, and the root `language` (BCP 47 tags). At that revision `off` rendered V22 / wire-v7 byte for byte, and a reply that carried any of these fields under `off` was a schema failure. The application checks that every quote is verbatim text of its segment and unique there, that digits in a count or image quote equal the stated number, that a negative quote touches the NEGATIVE item, and that two items on one span agree. Non-removal authority needs a listed, reported planner identity and a second, different reader (`language_fields.authority`, `reviewed_second_reader`).

G7b (`REQUIREMENT_LEDGER_V26`, `requirement-planner-wire-v12`): V25 appended the `count_noun_quote` sentence (G2i); V26 appends ` A relation requirement also gives relation_type, the closed value that matches how the words place one thing against another (other when none fits), and relation_anchor, the list position of the entity it is placed against; that position is also in its depends_on. A segment with field_path is the value found under that key path of a structured prompt: the keys say where the text sits, they are not requirements, and every excerpt is still copied from the segment text.` (G7c: the last sentence tells the model what the payload's `field_path` is; it rides in the same unreleased V26 and in `merged_vlm_v06`.) Both fields sit on the dependent branch only, so the wire has exactly 24 optional parameters per place (the provider limit, no headroom).

The following base language-fields paragraph (`_PLANNER_FIELDS_TEXT`) is from the current required mode (`REQUIREMENT_LEDGER_V54` with `requirement-planner-wire-v15`; v16 uses `REQUIREMENT_LEDGER_V50`/`V51`/`RETAG_REPAIR_V53` with `requirement-planner-wire-v16.1`, appending `_PLANNER_COUNT_NOUN_TEXT` and `_PLANNER_RELATION_TEXT` when enabled).

```text
Every requirement states polarity: affirmative when the prompt asks for the thing to be present or done; negative when the prompt, in its own language, excludes it (any negating word, affix, particle or construction, in any script); mixed when one requirement holds a wanted and an excluded part; unknown when you cannot tell. For negative and mixed copy the negating text exactly into negation_quote. Judge from the prompt's own words, never from a translation. A count requirement gives count_basis (total: the whole number of that thing in the picture; added or removed: how many more or fewer; at_least; at_most; range, with count_value_high as the upper end; ordinal: a position), count_value as an integer, count_unit (single for individual things; pair, dozen, set or group when the number counts those; other when unsure) and count_quote, the exact text stating the number as written (digits in any script, or a number word). A reference image named by position gives image_index (1 is the first) and image_index_quote, the exact referring text; otherwise omit both. A number or position that only names a reference image, in any language, is not a count of things in the picture: keep the referring text in the item that uses the image, and never make it a separate count requirement. Set plain_noun_phrase true for an entity naming a thing to depict, common or proper; false for writing to show (quote, sign, title), input image pointers or deixis. Put BCP 47 tags in language, most used first, und when unsure. Omit any field that does not apply; never invent a quote.
```
