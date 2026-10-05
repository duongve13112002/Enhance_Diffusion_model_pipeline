# R2 final GPU batch, phase D: WP8 rerun from prepare (user decision 142)

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Skills: `config-audit`, `gpu-live-run` and `handoff-report`.
- **Difficulty:** medium. This is the documented WP8 operator sequence from phase C, with three additions:
  - the support-preview phase;
  - reviewed ledger replacement forks;
  - an owned `sam3-serve`.
- **Authorization:**
  - Decision 142 says to rerun WP8 from prepare after the fixes.
  - Decisions 121, 127, 131 and 141 allow the unattended GPU batch, Qwen at the end of the batch, and PM review of every gate.
  - Resource rules: one heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM.
- **Start only after** the PM confirms that the single requalification batch (`tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md`) is bound and that both evidence checkers exit 0 on `main`.

## What changed since phase C

- **`wp8-final-c` is superseded.** It is preliminary and has `SUPERSEDED.txt`. Do not reuse the run ids `wp8-final`, `wp8-final-b` or `wp8-final-c`. Use **`wp8-final-d`**.
- **Plural support preview (A + C)** is merged (`70fee65`).
  - WP8 runs `support-preview` between `fork` and `execute`.
  - The PM reviews each preview and approves the exact candidate set, plus an envelope where the edit is an interaction.
  - The refusal before debit is now fail-closed.
- **Reviewed ledger replacement** is merged (`4073166`).
  - Untrusted-ledger parents can now get a v2 fork packet with a reviewed ledger proposal.
  - Qwen-first proof is required.
  - The PM authors these packets: the 16 rows that closed as `review` in phase C, which are C01, C03 (main and cancel), C07, C10, C12, zh-mug and json-lake.
- **WP8 owns `sam3-serve`** in every route (`56bc795`), with a fail-closed loopback-dependency preflight.
- **The watchdog** now reports the real support-stage stop reason (`f7d87a7`).
- **Qwen-Image** has a refs-0 base route from the requalification batch, so `admit-qwen` can admit it.

## Inputs

- **`main`:** the commit the PM names after the requalification batch. Record it, and require a clean `git diff --quiet HEAD -- src scripts configs`.
- **Procedure:** `tests/CPU_GPU_TEST_PLAN.md`, section "WP8 editor comparison operator run", including the new support-preview step. Run the commands exactly, one at a time, inspecting each receipt.
- **Contracts:**
  - `docs/architecture.md`;
  - `docs/note/R2-plural-support-preview.md`;
  - `docs/note/N054-reviewed-ledger-admission.md`;
  - `docs/upstream-integration.md` (reviewed ledger replacement, F4 placement review operator).
- **Local profiles:**
  - Regenerate the ignored `configs/evaluation/wp8-*.local.yaml` files and `wp8.local.yaml` from the newly bound `configs/dev.yaml` and the updated tracked example, using `.tmp/wp8-operator/wp8_derive_route_profiles.py`.
  - Keep the phase-C evaluation-only deviations that decision 142 accepted: pose, layout and global ceilings open, cloud off, `job_timeout_seconds` 86400.
  - Carry the `correction.support_preview` block and the owned `sam3-serve` through to every route.
  - Record every value in the Configuration audit.

## Scope

1. **Preflight** per the gpu-live-run skill: baseline VRAM, processes and ports.
2. Run **`prepare`**, then **`run-phase plan`**.
3. **Review gates.** Stop and hand back to the PM at every gate that needs a reviewer-authored packet or decision:
   - the fork packets, both v1 plan-only and v2 ledger proposals;
   - the support-preview approvals;
   - the candidate review;
   - the V08 grounding annotations.

   Each hand-back lists every pending request with its path, its deadline and the exact consuming command. Never author, confirm or approve a review decision yourself.
4. **After each PM resume:**
   1. `fork`, then `support-preview`;
   2. `execute --family sdxl`, then `--family flux2_klein`;
   3. `candidate-review`, then `ground`;
   4. dilation, if eligible;
   5. `seal-families`;
   6. `admit-qwen` and the Qwen phases.
5. **Scoring** belongs to a Codex Sol scorer arranged by the PM. Hand back the candidate list and the import format.
6. **After score import:** `seal`, `validate`, `select-pm-sample`, the PM score import, and `report`. The PM publishes the private artifact and runs `record-delivery`.

## Rules

- Follow the same "Common rules" as `tasks/R2_FINAL_GPU_PHASE_B_TASK.md`:
  - use the project environment; no installs or downloads;
  - secrets are never opened, listed or printed;
  - no source, test or contract change; report code defects with proof;
  - storage stays under the project root;
  - you own and tear down every process you start;
  - no git commits;
  - keep heat down;
  - never ask the user.
- Run outputs go under `runs/r2-editor-comparison/wp8-final-d/`. Scratch goes under `.tmp/wp8-operator/` and is deleted at the end, except the PM's draft and helper files.
- `approved_scope` in `configs/dev.yaml` is not yours to change. The PM decides it after the V08 grounding gate (decision 124b).

## Acceptance criteria

- Every phase result is recorded truthfully: success, refusal or stop with its reason code, or `not_run` with its reason.
- `run_accounting`, `scoring`, `lifecycle` and `delivery` stay separate gates.
- No process you started is still running, no port is held, and VRAM is back at baseline after each family.

## Configuration impact

- **Touched:** only the ignored local profiles, derived from the tracked example and `configs/dev.yaml`.
- **Schema:** `r2-wp8-settings-v1`, plus the `correction.support_preview` settings in `src/image_correction/config.py`.
- **Tracked profiles:** none.

## Required handoff

Append "Attempt 1" (and later rounds) to this file and write a one-page copy to `.tmp/final-gpu-d-final.md`. Each round gives:
- the result;
- a checks table;
- the pending review requests;
- the Configuration audit;
- the not_run items;
- the four labels.
