# R3 addrel: an added object whose host was named on every row (task addrel, 2026-12-13; R-261, R-260)

Status: root cause measured offline from the recorded run (no paid call, no GPU); fix verified with labelled doubles only. The live effect on the laptop round is unmeasured.

## Measured root cause (lr779-edit-obj-01-r9 and -r4)

- Planner ledger (trusted): `[0 entity "small potted plant" (object_add), 1 relation "on the windowsill" (object_add, depends_on 0 and 2), 2 entity "windowsill" (layout)]`; the checked language fields read the relation as `on`, anchor row 2.
- The local `qwen35-2b` observer (config `r3-test-ui-haiku-edit-l3-ea798.local.yaml`: `audit_provider_id: local`) judged all three rows `violated`/`visible`, including the windowsill, which the image shows. Its edit reply proposed `add_missing_object` with target `windowsill` on all three rows: it named the host, not the object.
- `_placement_groups` groups add rows by target label, so one group `[0, 1, 2]` formed. `_bind_group` found the anchor (row 2) inside the group and refused at `observation_audit.py` `RELATION_UNESTABLISHED`: `automatic_add_relation_unestablished`, before any placement call. r4 is the same with four rows.
- Even without that check the edit would have mixed change kinds `{object_add, layout}`, and the placement call would have been asked to place a "windowsill".

## Fix (one class: a seen host proposed as an add row)

- `observation_audit.relation_hosts`: an ENTITY row that is the checked anchor (`relation != other`) of an add-proposed RELATION row and whose verdict observation type is `visible`. No word list; the planner's span-bound reading and the observer's own verdict decide.
- `_placement_groups`: host rows leave the add set (they stay keep context, so the host box stays mandatory evidence). A row whose label equals a host's label takes the ledger's own text of its subject entity, only if the planner marked that exact span `plain_noun_phrase` (`language_fields.ledger_plain_noun_entities`); otherwise `placement_target_ambiguous`. The rebinding in `_validate_placement` is unchanged.
- `assemble_audit_plan`: a host whose relation row has an accepted placement is overridden to `satisfied` (the existing "Re-checked while planning" evidence), so it is not an unsupported violated row.
- A host the checker did not see (`not_observed`, `occluded`, `not_applicable`) keeps the old refusal: an absent anchor cannot be placed against.
- `automatic_placement.automatic_reason_for_codes` prefers a root-cause code over a sibling's `placement_not_attempted` marker. With only that placement marker it reports `automatic_add_not_attempted`. The vn-03 row below preserves the historical recorded reason.

## Sweep of the pre-proposal refusals (replayed with the real code)

| Job | Recorded reason | Deciding values | Verdict |
| --- | --- | --- | --- |
| obj-01 r4, r9 | `automatic_add_relation_unestablished` | host named on every row, group holds the anchor | **Fixed**; replay now reaches one group `small potted plant` / `on` / `windowsill`, no failures |
| cnt-01 r3 | `automatic_add_relation_unsupported` | relation of "to the plate" read as `other` (outside the seven-relation set); label also the host | **Correct refusal** under the current vocabulary; r4 now stops later at `automatic_add_count_verdict_required` |
| vn-03 | `automatic_add_proposal_invalid` | the location row is typed `global` (`placement_kind_unsupported`); `placement_not_attempted` of a sibling was listed first | **Correct refusal**; the reported reason was an ordering artefact, now `automatic_add_kind_unsupported` |
| obj-02 r4 | `request_ambiguous` | Haiku planner returned `clarification {interpretation: none}` on a complete, trusted ledger; no audit, SAM or grounding ran | **Not a placement refusal.** The gate honours `none` unconditionally (R-260, `correction_gate.py` clarification branch). Whether `none` on an unambiguous prompt should be ignored is a product decision (see below) |
| attr-02 r3 (and 12-05/06) | `planning_requires_review`, `observation_recommendation_conflict` | the 2B observer judged the entity row "her jacket" `violated` by the colour ("wearing a blue jacket, not a dark green one"); the bound-attribute rule needs a satisfied, visible entity row | **Not fixed.** A 2B verdict error; fixing it needs a prompt or reader experiment, not a gate loosening |

## Common upstream blocker

The local `qwen35-2b` (`audit_provider_id: local`) writes the observation verdicts and the edit proposals on all four failing add/attr jobs, and `observation_recommendation_conflict` is only the reconcile consequence of its verdicts. Using a Claude route for the audit is a deployment and paid-call decision for the PM; it was not taken here.

## Evidence

`tests/unit/test_addrel_recorded_ledgers.py` replays the recorded ledgers and raw audit replies (`tests/fixtures/addrel_recorded_ledgers.json`, copied verbatim from the run's planning evidence and `vlm/audit_plan-*.txt`), labelled doubles for the placement reply. It includes a Hypothesis property of the host invariant and mutants M1-M5 (all killed).

## Experiments the PM may want (not run)

1. obj-02: ignore a planner `none` clarification when the ledger is complete and trusted, or ask the planner for the reason (paid planner call).
2. attr-02: tag the entity row presence-only in the observation prompt, or read it with Claude; measure on attr-02 r3, 12-05/06.
3. Audit provider `claude` for the add jobs (budgeted paid calls).
