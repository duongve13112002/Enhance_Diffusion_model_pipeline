# R2 P3 residual bundle (before the final GPU batch)

- **Assigned:** 2026-10-02 by the PM, under user decision 122: finish all code before the single GPU batch.
- **Responsible role:** Developer.
- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1 of 2.
- **Difficulty:** medium overall. Item 1 touches the shared scheduler, so it is reviewed as high-risk.
- **Effort:** high.
- **Worktree:** `.tmp/worktrees/p3b-20261002`, branch `p3b-20261002`, base `890e7ad` (main with R-F1 merged).
- **Parallel work:** the C2 placement task runs in `.tmp/worktrees/c2-20261002`. Do not touch it, and avoid editing the correction or placement modules C2 is changing unless an item requires it. If one does, say so.

## Items

For each item:
1. Find its source record first.
2. Confirm that it still reproduces on this base.
3. Fix it with a regression test.

If an item no longer reproduces, or its record is too vague to act on without guessing product semantics, record it as `not_reproduced` or `needs_PM` with the evidence, and continue.

1. **`startup_timed_out` is lost (Opus N2 in `tasks/R2_RF1_DEADLINE_ACCOUNTING_TASK.md`, "PM acceptance").** In `ConcurrentBatchScheduler.submit` (`src/image_correction/concurrency.py`), a processor exception that is a `TimeoutError` subclass, for example `WorkerStartupTimeoutError`, is set on the future. It is then caught by the `except TimeoutError` meant for the caller's wait timeout, so the caller gets a generic deadline error with `work_continues=True`. Distinguish the two and re-raise the processor's own exception unchanged. The R-F1 exactly-once accounting must keep holding; its tests in `tests/unit/test_concurrency.py` must still pass.
2. **Test hygiene (Opus N5 and N6, same section).**
   - The served-route `failed_check` tests run only on Windows: make them platform-neutral, or give a reason.
   - One test module imports a helper from another test module: move the helper into a shared fixture or helper module.
3. **SAM exact budget (STATUS around line 424).** The SAM 3 test does not assert the exact budget passed to `segment`, so a halved clamp still passes. Assert the exact value.
4. **Opus RESID3 notes.** Sources: `tasks/R2_PRE_P4B_RESIDUALS_TASK.md`, and the RESID3 reviews if they are still under `.tmp/review/` or `.tmp/pm-archive/` in the main checkout.
   - (a) The pre-review budget refusal code can mask a non-budget refusal in `correction_production.py`. Report the real refusal reason, without changing which routes are tried.
   - (b) In `tests/unit/test_correction_review_operator.py`, a `shutil.rmtree` failure in the outer `finally` can mask the original test failure. Keep the original failure primary.
5. **D7b leftovers (`tasks/R2_D7_KNOWLEDGE_MUTATIONS_TASK.md`, and the D7b records in STATUS or PROJECT_CONTEXT).**
   - (a) A pending tuple is lost on an asset switch.
   - (b) The conflict-create key is not reset after a definitive refusal.

   These may be frontend code under `frontend/`. Use the existing frontend test tooling only if it runs offline with the installed `frontend/node_modules`; never install. Otherwise mark them `needs_PM`.
6. **UNC and CA F2 (`tasks/R2_P3A23_CA_BLOCK_TASK.md`; `tasks/IMPLEMENTATION_PLAN.md` around line 1483).** Fix them if the record defines the expected behavior. If it does not, record `needs_PM`.

## Acceptance

- Each fixed item has a regression test that fails without the fix. Show this with targeted copied-tree mutants, one or two per item.
- ruff, ruff format, flake8 and mypy (CI scope) are clean. Run only the focused test files, serially.
- **Hash-scope note:** list any bound report whose closure includes a file you changed. They are probably already stale from R-F1; say so.
- **Configuration impact:** none expected. Classify any new literal. Report any real setting as `needs_PM`; do not add it silently.

## Constraints

- AGENTS.md sections 4-7.
- Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only.
- Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from this worktree's `src`.
- Put TMP, TEMP and TMPDIR under `<worktree>/.tmp/p3b/`.
- Run pytest with `-p no:cacheprovider` and a unique `--basetemp`.
- Never use `-n`; run one pytest process at a time, because another agent runs in parallel and the laptop overheats.
- Copied-tree mutants use `PYTHONPATH=<copy>/src` and `-o pythonpath=<copy>/src`.
- No full suite.
- Decision 122, short paperwork: record your work only in this file. Doc updates, if any, happen once at the end and briefly.
- Delete your own scratch.

## Security cautions

- Never touch `.secrets/`.
- No installs, network, GPU, providers or Gemini.
- No broad `git status` from the main checkout. In the worktree, `git status` is fine.
- No commit and no push. Do not edit `runs/` or `configs/` bindings.

## Required handoff

Keep the handoff to about one page. It must contain:
- a per-item result table (`fixed`, `not_reproduced` or `needs_PM`, each with its test);
- a table of checks;
- the Configuration audit;
- not_run items;
- **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Freeze a candidate manifest at `<worktree>/.tmp/p3b/reports/candidate-manifest.json`, in the same format as the R-F1 manifest: `{"base", "branch", "entries": {path: sha256}}`.
