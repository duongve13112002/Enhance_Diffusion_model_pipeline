# R3 job-set proposals for the Vast / H200 round (unfrozen drafts)

Written 2026-10-23 (Batch C of [R3_VAST_PREP_TASK](../../tasks/archive/closed-20261231/R3_VAST_PREP_TASK.md)). Requirements: R-258, R-261. Decisions: 340, 459, 460, 483. Nothing here was run, frozen, registered or approved by the user.

## What was drafted

Three 30-job plans, one per flow (decisions 459, 460), and the follow-up prompt list for the generate+edit flow. They sit beside the 5-job and 3-job plans in `configs/evaluation/`, in the same format, and carry the marker `proposal-unfrozen` in the file name and in `registered_set`:

| File | Flow | Schema |
|---|---|---|
| `r3-e2e-generation-plan.proposal-unfrozen.json` | generation | `r3-e2e-generation-plan/2` |
| `r3-e2e-edit-plan.proposal-unfrozen.json` | edit (the `flux2-klein-images-edit` route) | `r3-e2e-edit-plan/1` |
| `r3-e2e-generate-edit-plan.proposal-unfrozen.json` | generate then automatic correction | `r3-e2e-generation-plan/2` |
| `r3-e2e-generate-edit-followups.proposal-unfrozen.json` | the user's follow-up edit prompts (30), no reader | none |

Each plan has 30 cases spread over objects, attributes, counts, identity, relations, events, global context, negation and Vietnamese cultural concepts (ids such as `gen-obj-01`, `edit-vn-03`, `ge-cnt-04`). Prompts are `infor.txt`-style prose, with Vietnamese and messy-spelling items, and no hints about the expected outcome (decision 340). A marker-bearing plan or file name is refused by the runner (`plan_unfrozen_proposal`, `scripts/r3_e2e/run_generation_e2e.py`), and the Vast kit never names one (`test_batch_c_flow_plans_never_name_an_unfrozen_proposal`).

## Assumptions the user must check

- **Edit sources.** The edit and generate+edit plans need source images with a SHA-256. The drafts carry zero digests and the path `data/r3-e2e-edit/sources/<id>.png`; no source exists. Each edit prompt assumes a source scene (for example `edit-cnt-02`: five birds on a wire; `edit-vn-04`: a girl on a pier). The user supplies or approves the sources; the digests are filled when the set is registered.
- **Run parameters** were copied from the 8 GB examples, not chosen: `n` = 2, deadlines 3600 / 14400 / 120 / 5, cooldown 60 s, `gemini_success_budget` 0. The H200 targets (decision 461: 30 / 30 / 40 s) may need different deadlines.
- **Edit provider.** The edit plan names the `flux2-klein-images-edit` route; the user may prefer another route per flow.
- **Follow-up edit half** of generate+edit has no plan schema or runner (gap G13 in [the round plan](R3-vast-round-plan.md)); the follow-up list is data for that future runner.

## Open questions for the user

1. Approve, edit or replace the prompts (R-258: the set must be user-judged before it is frozen).
2. Supply the edit source images (or approve generating them from the generation plan).
3. Choose `n`, the deadlines and the cooldown for the H200 round.
4. Choose the edit route for the edit flow.

Verification: CPU tests only (`tests/unit/test_r3_e2e_generation_driver.py`: 30 cases per plan, every category present, the refusals). No GPU, host or live evidence.
