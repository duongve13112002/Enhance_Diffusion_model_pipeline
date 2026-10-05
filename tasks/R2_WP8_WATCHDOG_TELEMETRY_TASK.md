# R2 WP8 execute watchdog: `telemetry_unavailable` on the second SDXL row

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high. Tier 2, attempt 1.
- **Difficulty:** medium. The harness watchdog is a monitor and does not run the editor; a fix that changes editor or service lifecycle makes it high-risk, so stop and report first.
- **Review:** Opus 5.5 (cross-family).
- **Worktree:** `.tmp/worktrees/wdog-20261005`, branch `wdog-20261005`.
- **Parallel tasks:** `tasks/R2_LEDGER_SIMULATION_TASK.md` and `tasks/R2_PLURAL_SUPPORT_PREVIEW_TASK.md` run in other worktrees. Keep your edits to the WP8 live and watchdog modules (`wp8_live.py`, `wp8_live_runtime.py`, `wp8_live_io.py`) and their tests. If `wp8_live.py` needs a change, keep it minimal and local.

## Problem (evidence from WP8 run `wp8-final-c`, 2026-10-05)

- `execute --family sdxl` ran 2 rows:
  - **C06 SDXL** completed to `candidate_pending_review`. The watchdog saw 19 of 19 steps and 39.5 s of generation, and its baseline was still `calibrating`.
  - **vi-mug SDXL**, the next row, failed `watchdog_triggered` / `telemetry_unavailable` at 10.1 s with 0 steps and no candidate. The whole phase then stopped `refused` (`InfrastructureStopError`), so xml-umbrella and tags-mug never ran. One generation was debited for nothing.
- **Evidence:**
  - `.tmp/wp8-operator/exec-sdxl.out.txt`;
  - the harness logs under `.tmp/wp8-wp8-final-c/`;
  - the run receipts and phase records under `runs/r2-editor-comparison/wp8-final-c/` (read only);
  - the round record in `tasks/R2_FINAL_GPU_PHASE_C_TASK.md`.
- **Candidate trigger sites** (`telemetry_unavailable` is returned from several):
  - `wp8_live.py:1133-1137`: no current telemetry;
  - `wp8_live_runtime.py:138-168` `observe`: the slot set changed, a generation delta outside {0,1}, more than one advanced slot, the watched worker switched, steps went backwards, steps exceed the total, or `seconds_since_start` is missing;
  - `:196` and `:214`: the final history;
  - `:225`: the step count differs from the baseline.
- **PM hypothesis (unverified):** the SDXL editor service unloads its worker when the queue drains after C06 (CLAUDE.md lifecycle rule). It then reloads for vi-mug with a new worker slot, slot set or generation counter, and the watchdog treats that legitimate lifecycle change as broken telemetry. A first-step window lag after the reload is another candidate.

## Required behaviour

1. **Root cause on CPU, with proof.** Use the logs and receipts, and rebuild the telemetry sequence in a unit test with labelled doubles. Name the exact trigger site and the snapshot values involved.
2. **Fix the class.** The watchdog must tolerate legitimate lifecycle transitions between rows: worker unload and reload, a new slot id, a generation reset, and a pre-first-step window. It must still trigger on real stalls, rollbacks and ambiguous multi-slot progress inside one row. State the invariant, for example: "telemetry is evaluated per dispatched row against a baseline captured after that row's dispatch, and lifecycle-only changes before the first step are `continue` until the dispatch or first-step deadline".
3. **Sibling sweep** (decision 130): every other `telemetry_unavailable` site and the calibration path (`calibration_interrupted`). Add a Hypothesis property test over telemetry sequences: legitimate lifecycle sequences never trigger, and each real stall class always triggers within its deadline.
4. **Safe stop:** a watchdog trigger on one row must not be ambiguous about the debit. Record whether the row debit is truthful. Change the phase-level stop behaviour only if the documented contract says one row's trigger should stop the phase; otherwise report.

## Constraints

- Use the canonical `.venv` read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Scratch goes under the worktree `.tmp/` and is deleted at handoff.
- Run at most 2 pytest workers, the delta tests only, and 3-10 targeted mutants. Run ruff, format, flake8 and mypy on the changed files.
- No GPU, models, listeners, network, installs, commits or pushes. Never open `.secrets/`. No broad `git status` in the main checkout. Do not write under `runs/`.
- **Hash scopes:** list every `configs/dev.yaml` evidence scope the changed files fall in.

## Configuration impact

- Any new or changed timing window (for example a post-reload grace) must be a validated WP8 setting with a documented default in `configs/evaluation/wp8.example.yaml` and an override test.
- Classify every literal you retain.

## Required handoff

Append "Attempt 1" here with:
- the root cause and its proof;
- the invariant;
- the sibling sweep;
- the diff summary;
- the tests and mutants;
- the hash-scope impact;
- the Configuration audit;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Also write a one-page copy to `.tmp/wdog-final.md` in the worktree.
