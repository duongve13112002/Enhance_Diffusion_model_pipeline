# Hosted edit catalogue selection and reference judgement

Decision 1214, R-261 and R-267. Bind `edit_concept_select` and `reference_judge`
independently in `vlm_role_backends`. Each binding must agree with its existing
`correction.references` selection. A refused call ends on the selected lane.
The catalogue workflow uses the configured local reference audit. Choose a
hosted reference judge in the automatic workflow without a catalogue block.

| Settings | OpenAI | Claude |
|---|---|---|
| Window | Add the selected role to `openai_vlm.window.role_limits` with a positive call cap. | Set `claude.escalation.roles.<role>.enabled`, declare `claude.role_inference.<role>`, and list the role in `claude.escalation.primary_vlm_arm.granted_roles`. |
| Job manifest | Pin an `edit` grant for each original prompt. List each exact ordered audit group starting with the same original SOURCE receipt. Number reference receipts from one within each group. | Pin the reviewed v2 arm manifest with edit jobs, the exact arm roles, ledger path, and weighted window and job limits. An edit-only arm has zero merged repairs. |
| Catalogue selector | Set `correction.references.catalogue.selection.arm_role: edit_concept_select` and match the named model and window. | Use the same edit arm role. Generation `concept_select_primary` authority remains scoped to generation. |
| Judge | Select `correction.references.judge_provider_id: openai`. Set the judge call cap and provide room for SOURCE plus the configured reference group. | Select `correction.references.judge_provider_id: claude` with the same existing judge limits. The arm charges according to the configured Claude attempt budget. |

The selector sends the pinned catalogue prompt and candidate IDs as text. The
reference judge's audit sends SOURCE followed by the named samples. Its negation
call uses the original prompt and sends text. Planning receipts pair the exact
session request digest with the independently booked provider wire digest. The
ordinary visual verifier retains final edit authority.

Cloud judge caps must cover one audit, the first negation call in VLM mode, and
one re-judge when mixed-span repair is enabled. The profile loader rejects
insufficient capacity before dispatch. OpenAI and Claude store the receipt
digest separately from the split re-judge request digest so authorization can
check both after reload. Existing local and Gemini reply records remain readable.

Existing windows retain their reviewed grants. The new roles require separate
reviewed edit grants before cloud use. The selector and judge reuse the accepted
OpenAI Responses/Chat and Claude Messages transports and their image fitting.
See the test configuration in
[the synthetic dispatch cases](../../tests/unit/test_t64b_edit_planning.py)
and [the authorization reload cases](../../tests/unit/test_t64b_judge_reload.py).
