# R3 T-VLM-EDIT-NEUTRAL: provider-neutral edit-cloud permission, call window and attesting verifier

R-IDs: R-263, R-261, R-262. Decisions: 526, 527, 528 (restating 450, 454). Worktree `.tmp/worktrees/r3-vlm-neutral`, branch `r3-vlm-neutral-20261030`, base `438fb443`.

## User words (verbatim)

- 526 (2026-10-29 22:42): "Option A nha nhưng lưu ý là áp dụng cho tất cả model vlm chứ ko mỗi haiku nha". Rule: the edit-cloud permission, the own call window and the attesting verifier work for every configured VLM provider, not only Haiku; a Haiku/412-only gate is a defect.
- 527: "Ok vậy option A nha": tonight's edit used the Haiku planner with post-edit `unverified`, because `config.py:11380` refuses a Claude verifier beside the arm; an attesting VLM comes in this task plus a later edit smoke.
- 528 (22:58): "Option A nha": ordinary edits: the same configured VLM may plan and attest, labelled "same model"; automatic placement keeps 502; a profile switch can require a different attesting model for every job.

## Inventory (found during smoke 517, nothing fixed)

The 13 Haiku/412-bound places are listed in `tasks/R3_SMOKE_517_TASK.md`, section "Decision 526 ...", part E (groups: permission 1-4, window 5-8, verifier and attesting 9-11, labels 12-13).

## Step 0

(The worker writes it here.)
