# R2 final GPU batch, phase C: WP8 matched editor comparison (live)

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium; skills `config-audit`, `gpu-live-run`, `handoff-report`).
- **Why a Claude agent:** this is live GPU and service work on the Windows host with process teardown, as in phases A and B. Decision 140 ended Claude-scarce mode.
- **Difficulty:** medium. The harness is implemented and accepted (`tasks/R2_P7_WP8_HARNESS_TASK.md`, plus the F4 integration); this task runs its documented operator sequence.
- **Authorization:** decisions 121, 127 and 131 allow the final GPU batch unattended. Keep one heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM. Under decision 131, Qwen-Image runs at the end of the batch, after the SDXL and FLUX families are sealed.

## Inputs

- **`main`:** at least `c965170`, or whatever the PM names when assigning. Phase A evidence was refreshed at `bfa0aae` (`runs/r2-final/20261003-191432/` plus `runs/r2-final/20261004-000830/`).
- **Procedure:** `tests/CPU_GPU_TEST_PLAN.md`, section "WP8 editor comparison operator run". Run the commands exactly, one at a time, inspecting each receipt.
- **Plan and contracts:** `tasks/R2_P7_WP8_PLAN.md` (sections 6-9 especially), `docs/architecture.md` "WP8 matched editor evaluation harness", `docs/gpu-execution.md` "WP8 matched evaluation run", and `docs/upstream-integration.md` "F4 placement review operator".
- **Profile:** create an ignored `configs/evaluation/wp8.local.yaml` from `configs/evaluation/wp8.example.yaml`.
  - It points at the current qualified dev routes.
  - It selects the Qwen include mode that decision 131 approves. If the include mode needs a separate authority record, prepare it, and hand the authority decision to the PM.
  - Keep the example's budgets and seeds unless they fail admission. Record every change in the Configuration audit.

## Scope

1. **Preflight**, per the gpu-live-run skill:
   - record the SHA and require a clean `git diff --quiet HEAD -- src scripts configs`;
   - take a baseline of VRAM, processes and ports.
2. **`prepare`**, then **`run-phase plan`**.
3. **Review gates.** Stop and hand back to the PM at every gate that needs a reviewer-authored packet or decision: the plan review, the fork packets, the candidate review, and the C2/V08 grounding annotations. The PM authors these decisions, agent-reviewed under user delegation (decision 98).
   - Your hand-back message lists each pending review request with its path, its deadline (if any) and the exact command that consumes the decision.
   - Never author, confirm or approve a review decision yourself. Never manufacture approvals.
4. **After each PM resume**, continue with the documented next phase:
   - `fork`;
   - `execute --family sdxl`, then `execute --family flux2_klein`;
   - `candidate-review`;
   - `ground`;
   - the dilation phases, if eligible;
   - `seal-families`;
   - then `admit-qwen` and the Qwen phases (decision 131).
5. **Scoring** is not yours. Under decision 79, a Codex Sol scorer, arranged by the PM, scores every emitted raw and final candidate. When candidates exist, hand back the list of candidate images and the score-import format that the harness expects.
6. **After scores are imported** (PM): `seal`, `validate`, `select-pm-sample`, the import of PM scores, then `report`. The PM publishes the private artifact and runs `record-delivery`.

## Rules

- Same rules as `tasks/R2_FINAL_GPU_PHASE_B_TASK.md` "Common rules":
  - environment;
  - no installs or downloads;
  - secrets;
  - no source, test or contract change (report code defects with proof);
  - storage;
  - process ownership and teardown;
  - no git commits;
  - heat;
  - never ask the user.
- Run outputs go under `runs/r2-editor-comparison/wp8-final/`. Scratch goes under `.tmp/wp8-operator/` and is deleted at the end.
- `approved_scope` in `configs/dev.yaml` is **not** yours to change. The PM decides it after the V08 grounding gate (decision 124b).

## Acceptance criteria

- Every phase result is recorded truthfully:
  - command success;
  - refusal or stop, with its reason code;
  - `not_run`, with its reason.
- `run_accounting`, `scoring`, `lifecycle` and `delivery` stay separate gates.
- No process you started is still running, no port is held, and VRAM is back at baseline after each family.

## Configuration impact

- **Touched:** the ignored `configs/evaluation/wp8.local.yaml` only, derived from the tracked example.
  - Its route and profile paths are configurable.
  - Its budgets and seeds come from the example and are configurable.
  - The Qwen mode is configurable, tied to an authority record.
- **Schema:** `r2-wp8-settings-v1` in `src/image_correction/wp8_*.py`.
- **Tracked profiles:** none. `configs/dev.yaml` stays as phase A and B2 bound it.

## Required handoff

Append "Attempt 1" (and later rounds) to this file, and write a one-page copy to `.tmp/final-gpu-c-final.md`. Each round gives:
- the result;
- a checks table;
- the pending review requests;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.
