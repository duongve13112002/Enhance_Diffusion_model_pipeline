# AuditPlan Wire Contract

Schema version: `0.5` (model-facing); `0.6` only for an application-assembled editor-placed plan and `0.7` only for an application-assembled count-removal plan (below). Runtime prompt revision: `V06`. All explanatory text and ordinary generated evidence should be English; `source.span` and exact user/image text retain their original language when necessary.

## Root object

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | literal `"0.5"`, `"0.6"` for an editor-placed plan, or `"0.7"` for a count-removal plan | Wire version. |
| `stage` | literal `"audit_plan"` | Stage discriminator. |
| `requirements` | list of Requirement | Grounded coverage of relevant user requirements. |
| `entities` | list of Entity | Observed entities and intended absent entities. |
| `knowledge_decisions` | list of KnowledgeDecision | Apply/exclude/unresolved decisions for candidates. |
| `regions` | list of RegionProposal | Existing support or proposed future support. |
| `edits` | list of EditOperation | Changes intended to repair violations. |
| `retrieval_requests` | list of QueryRequest | Bounded requests for additional internal evidence. |
| `recommendation` | `edit`, `unchanged`, `review` | Advisory; the application decides. |
| `open_questions` | list of string | Missing evidence, choices, or permissions. |
| `coverage_notes` | string | Brief coverage statement, not a long reasoning narrative. |

All root fields are required, although lists can be empty where valid. Use `additionalProperties=false` in the implemented schema. Reject invented fields such as credentials, commands, endpoints or self-approval flags. Validate cross-field semantics after parsing.

Requirement, entity, region and edit IDs are globally unique across those collections, not merely unique within each list. The runtime prompt uses distinct prefixes to reduce ambiguous model output, while the validator remains authoritative.

## Requirement

Fields: `id`, `kind`, `text`, `source`, `depends_on`, `status`, `evidence`, `observation_type`.

- `kind`: `entity|attribute|count|identity|relation|event|global|negative`.
- `source`: `{kind, ref, span}`. Its kind is `user_prompt|user_selection|approved_standard|system_default`.
- `source.ref`: `original_prompt` or an actual supplied registry ID. `span` must be an exact supporting source passage, not an invented translation.
- `depends_on`: other requirement IDs; dependencies must be acyclic.
- `status`: `satisfied|violated|unverifiable|not_applicable`.
- `observation_type`: `visible|not_observed|occluded|out_of_frame|too_small|inferred_relation|not_applicable`.
- `evidence`: one or two concise, checkable sentences.

`system_default` is valid only if the application supplied an approved default. `approved_standard` requires approved metadata and confirmed applicability. Illustrations cannot create binding standards. Mandatory flags are assigned by the application, not downgraded by the VLM.

The application projects typed negative scope from its ledger into audit and
verification requirements. Predicate participants remain required. Only a bound
excluded entity with explicit edit intent can authorize removing or replacing
that entity, subject to the ordinary grants. Exact text exclusions use the
separate text carrier and its removal checks. Untyped model evidence requires
review. See the [planner contract](REQUIREMENT_PLANNER.md).

## Entity

Fields: `id`, `description`, `visibility`, `box_xyxy_norm`.

`visibility`: `visible|partial|out_of_frame|not_observed`. The observed box is null or `[x0,y0,x1,y1]` normalized to the canonical source. An intended but absent entity has `visibility=not_observed` and a null observed box. A proposed placement is not an observed box. State whether left/right refers to the image or anatomy when relevant.

## KnowledgeDecision

Fields: `record_id`, `applicability` (`applied|excluded|unresolved`), `reason`. IDs must come from supplied candidates. `applied` establishes applicability, not that the rendered image already matches the reference. Do not use source-image similarity as the sole justification for selecting a standard.

## RegionProposal

Required fields: `id`, `kind`, `target_entity_ids`, `sam_text`, `selection`, `selector_box_xyxy_norm`, `parent_region_id`, `box_xyxy_norm`, `purpose`.

| Kind | Field requirements |
|---|---|
| `existing` | Nonempty sam_text; selection is `one|all|roi`, or `count` with `selection_count` in schema 0.7; parent and box are null. Selector box may guide instance selection. |
| `host_subregion` | Parent is a grounded existing region; box proposes a subregion in canonical source coordinates. sam_text, selection and selector box are null. |
| `placement` | A future box is required. sam_text and selection are null. Parent may identify host/context; do not clip to it automatically. |
| `global` | sam_text, selection, parent and both boxes are null; the application creates full-frame support only with permission. |

| `editor_placed` | Schema 0.6 only. sam_text, selection, parent and both boxes are null; the editor chooses the location (decision 289a). |

Selection `count` (schema 0.7 only, decision 295 F2) removes exactly `selection_count` (strict integer `1..999`) of the region's SAM instances. `selection_count` is required exactly for `count` and is left out of the wire otherwise, so pre-0.7 plans keep their bytes and digests. A `count` region is `existing`, targets one entity, has no selector box, is the only region of its own `remove` edit (same targets, no references) addressing one non-negative requirement or, as a merged removal of one target (decision 306a), several distinct non-COUNT, non-negative requirements whose summed k is `selection_count`, and is valid only in an executable plan. Two `count` regions of one plan refuse `count_removal_same_entity` when their removals' names meet or a requirement text of one reads as a change or total of the other's `sam_text` (number forms such as "cup"/"cups"; R3-COUNT-SAME-TARGET). That edit is one plan edit (decision 302b): it may share the plan and an editor request with other edits, overlapping regions included; the pass and whole verifications re-check the count and every kept requirement. The model never emits it (the rendered schema omits `count`, `selection_count` and `0.7`); the application assembles it from a `remove_count` edit proposal, and only the automatic authorization selects and binds the instances (see [the support preview contract](../docs/note/N087-count-surplus-deficit-support.md)); every reviewed path refuses it.

Region kind is `existing|host_subregion|placement|global|editor_placed`. The model never emits `editor_placed` (the rendered model schema stays 0.5 and omits it); the application assembles it only when `correction.review.automatic_add.placement_mode` is `editor_placed`, and the validator accepts it only with that trusted permission, only on `add` edits whose regions are all `editor_placed`, and never in a plan with a `global` region or edit. Coordinates lie in `[0,1]` with ordered, nonzero bounds. If location cannot be supported, omit that proposal and request review instead of fabricating plausible coordinates. All target and parent IDs must exist and be acyclic.

## EditOperation

Fields: `id`, `requirement_ids`, `operation`, `target_entity_ids`, `region_ids`, `reference_ids`, `change_instruction`, `preserve_content`.

The application can attach `preserve_requirement_ids` to a stored edit after building the plan.
It has one group of verified requirement IDs for each preserve entry. An empty group declares an
independent preserve goal. The editor uses these groups to scope the current call while the verifier
retains the original obligations. A legacy plan omits the field and cannot scope an unbound goal
against omitted requirements. The field is excluded from the model schema and refused in model replies.

A counted removal (an edit whose region has `selection: count`) keeps some instances of its entity and
takes others away, so the entity rows its requirement depends on (or the row itself when it is an
entity) are no unqualified preserve goal: the audit leaves them out of `preserve_content` and the
editor projection leaves them out of the editor requirements and their preserve entries (n7fix, one
rule: `counted_removal_source_ids`). Unlike a replaced entity (decision 562) they stay applicable, so
the post-edit check still judges them, and the kept instances stay protected by the native mask
outside the selected instances' support. An ordinary edit keeps every satisfied entity as before.

`operation`: `attribute|add|remove|replace|reshape_pose|interaction|relation|global`.

`change_kind` (R-259, optional, omitted from the dump while absent so stored plan digests are unchanged): one of the 15 `ChangeKind` values. The application, never the model, stamps it from the ledger: it is the one kind shared by every requirement the edit binds, and stays empty when the bound requirements disagree or carry none. When the validation context carries a `change_kind_gate` (built by `AuditInvocation.change_kind_gate()` from the request grants, the deployment `policy.change_kind_ceiling` and the trusted ledger tags; built only from a required `AuditInvocation.change_kind_ceiling`; a harness without a deployment profile passes the named opt-out `UNGATED_CHANGE_KINDS` and gets no gate, and `None` or any non-grant value is refused), every edit must pass it or the plan is refused with `change_kind_untagged`, `change_kind_mismatch`, `change_kind_binding_ambiguous`, `change_kind_not_permitted`, `change_kind_above_ceiling` or `change_kind_scope_not_permitted`. The scope is `whole_image` for a `global` operation or region and `target` otherwise. A negative requirement authorises nothing unless the planner flagged it `requested_edit` (F-REMOVAL, [REQUIREMENT_PLANNER](REQUIREMENT_PLANNER.md)): an edit bound to any negative is permitted only when EVERY bound negative is flagged with a kind in `{object_remove, object_replace, text}` and the edit's `operation` is `remove` or `replace`; one unflagged negative, another kind or another operation refuses the whole edit with `change_kind_not_permitted`. The remove-count path binds the affirmative count requirement only. The gate runs in addition to the three flag checks above, which stay unchanged.

Every edit must address a violated requirement or a justified dependency. Adding absent people may address a violated entity requirement and its currently unverifiable dependent event, but cannot claim to have observed their current pose. Reference IDs identify real supplied images with validated roles; no paths or URLs may be invented.

## QueryRequest

Fields: `query`, `reason`. Query text requests internal knowledge only; it cannot choose a network provider, credentials, URL, or policy. The application enforces the shared extra-call budget.

## Complete hypothetical example

Fixture source: a single person in a blue shirt in a park. Fixture prompt: `a person wearing a red shirt in a park`. Coordinates belong only to this hypothetical fixture, never to other images. This is not an inference result.

```json
{
  "schema_version": "0.5",
  "stage": "audit_plan",
  "requirements": [
    {"id": "q1", "kind": "entity", "text": "A person is present", "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "a person"}, "depends_on": [], "status": "satisfied", "evidence": "The fixture contains one person near the center.", "observation_type": "visible"},
    {"id": "q2", "kind": "attribute", "text": "The person wears a red shirt", "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "wearing a red shirt"}, "depends_on": ["q1"], "status": "violated", "evidence": "The shirt in the fixture is blue rather than red.", "observation_type": "visible"},
    {"id": "q3", "kind": "global", "text": "The setting is a park", "source": {"kind": "user_prompt", "ref": "original_prompt", "span": "in a park"}, "depends_on": [], "status": "satisfied", "evidence": "The fixture already depicts the required park setting.", "observation_type": "visible"}
  ],
  "entities": [{"id": "e1", "description": "The person at the center", "visibility": "visible", "box_xyxy_norm": [0.2, 0.08, 0.8, 0.96]}],
  "knowledge_decisions": [],
  "regions": [{"id": "r1", "kind": "existing", "target_entity_ids": ["e1"], "sam_text": "shirt", "selection": "roi", "selector_box_xyxy_norm": [0.27, 0.28, 0.73, 0.7], "parent_region_id": null, "box_xyxy_norm": null, "purpose": "Select the target person's existing shirt; SAM must still produce its actual mask."}],
  "edits": [{"id": "ed1", "requirement_ids": ["q2"], "operation": "attribute", "target_entity_ids": ["e1"], "region_ids": ["r1"], "reference_ids": [], "change_instruction": "Change the existing blue shirt to red while preserving its design, folds and lighting.", "preserve_content": ["The person and face", "The pose", "The park background", "The camera view"]}],
  "retrieval_requests": [],
  "recommendation": "edit",
  "open_questions": [],
  "coverage_notes": "Person, shirt color and setting are covered; no identity-specific standard is required."
}
```

The validator must check spans against the actual prompt, not the translated example text when processing a different-language input. JSON syntax, valid coordinates and correct IDs do not establish visual correctness. See [validation tests](../tests/VALIDATION_AND_PROMPT_EVAL.md).
