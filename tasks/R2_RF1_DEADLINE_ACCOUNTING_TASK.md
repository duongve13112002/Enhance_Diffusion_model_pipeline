# R2 R-F1: deterministic deadline accounting in the shared scheduler and the service qualification harnesses

- **Assigned:** 2026-10-02 by the PM, after the user chose "fix now".
- **Responsible role:** Developer.
- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2, attempt 1 of 2.
- **Difficulty:** moderately hard. The scheduler is shared by every service, and the change sits on an evidence-hashed code path.
- **Effort:** high, because a mistake silently breaks live qualification or changes service counters.
- **Worktree:** `.tmp/worktrees/rf1-20261002`, branch `rf1-20261002`, base `84bd13d`.

## Objective

Make the outcome of a queued request that expires deterministic in the scheduler's counters and in every live qualification harness. Remove the unlocked cancel/`set_exception` window. Make every harness failure record name the failing check. Then list exactly which bound reports become stale.

## Context (read these, not the whole history)

- `tasks/R2_P4B_LIVE_REQUAL_TASK.md`:
  - "PM decision on F1";
  - "PM triage of the P4b reviews" (Opus R1).
- The probe `runs/r2-p4b/20261002-075438/checks/f1-scheduler-race-probe.py` and its `.txt` output.
- `.tmp/pm-archive/p4b/P4B_REVIEW_OPUS55.md` (R1, R2) and `P4B_REVIEW_SOL61.md` (the F1 answers and N3 on the invalidation scope).
- `tasks/LESSONS_LEARNED.md`, last entry: "a live qualification asserted one side of a deadline race".

## Defects to fix

1. **Accounting race.** In `ConcurrentBatchScheduler.submit` (`src/image_correction/concurrency.py`), a caller whose `future.result(timeout)` expires cancels a still-queued future, and `rejected` is not incremented. If the scheduler worker, or another caller's `submit`, runs `_discard_unrunnable_locked` first, the expiry is counted (`rejected += 1`). The caller sees `ServiceDeadlineError` either way.
   - **Goal:** one queued request that expires is counted exactly once, whichever thread observes it first. It is never counted twice, and it is never counted after it started running.
   - Choose and document the semantics, with one of two approaches:
     - count every pre-execution expiry in `rejected`, consistently, which is likely the smallest change;
     - or add a separate counter.

     If `ConcurrencySnapshot` changes, update every consumer and its schema.
2. **Unlocked cancel window (Opus R1).** `_discard_unrunnable_locked` checks `future.cancelled()` and then calls `set_exception`. The caller's `future.cancel()` runs outside the scheduler lock, so it can land in between and raise `InvalidStateError`.
   - **Goal:** no `InvalidStateError` can escape into the worker or into an unrelated caller's `submit`, whatever the interleaving.
   - Also check that the late-completion and admission-release callbacks still fire exactly once.
3. **Harness assertions.** Update every live qualification harness that asserts the scheduler counters for its deadline case so that it asserts the new deterministic value and nothing order-dependent:
   - `editor_concurrency_smoke.py` (`_build_report`, the schema `scheduler_rejected`);
   - `flux2_service_concurrency_smoke.py`;
   - `qwen21_qualification.py` (service);
   - `flux2_private_http.py`;
   - the served Images Edit evidence, if it asserts counters.

   Grep `src/` for `rejected`, because the PM's list may be incomplete. Old reports must not validate as new ones unless their recorded counters are still correct under the new semantics; if a schema version must change, change it.
4. **Failure records.** Each such harness's failure record gains a non-sensitive `failed_check` code (a short enum, no payloads or paths) that names the predicate that failed. The SDXL `_build_report` currently raises one generic message for eleven predicates, and `_write_failure` keeps only the exception type.

## Scope

- **In scope:**
  - `concurrency.py`, the harness modules above and their tests;
  - `tasks/` records, plus doc updates once at acceptance (`docs/gpu-execution.md` or `docs/editors.md` where they describe counters).
- **Out of scope:**
  - any GPU or live run (the PM schedules the requalification afterwards);
  - `configs/` rebinding;
  - changes to deadline or batch-window values.

## Expected output and acceptance criteria

- **Deterministic CPU regression tests on the real scheduler** for these cases, using barriers or events, not sleeps-and-hope:
  - the caller cancels first;
  - the scheduler expires first;
  - another caller's `submit` expires it;
  - the cancel lands between the check and `set_exception`. Inject it deterministically, for example with a future subclass or a test seam that is labeled test-only.

  Each case asserts the counter value and that no exception escapes.
- **Harness tests** that drive the SDXL harness through both orderings with a fake service and assert the report and `failed_check`. Do the same for every other changed harness.
- **Existing counter tests:** every existing test asserting counters still passes, or is updated with a stated reason.
- **Hash-scope impact table.** For each bound report in `configs/dev.yaml` and the example profiles, say whether its implementation hash closure includes a changed file. Derive this from each module's `*_IMPLEMENTATION_FILES` or the equivalent; do not guess. That gives the exact list of reports the PM must requalify. Run `scripts/verify_evidence_bindings.py configs/dev.yaml` and `scripts/check_evidence_composition.py configs/dev.yaml`; their staleness failures must match the table.
- **Checks:**
  - ruff, ruff format, flake8 and mypy (CI scope) clean;
  - only the focused test files that cover the change, run serially;
  - 3-10 targeted mutants on a copied tree.

## Constraints

- AGENTS.md sections 4-7.
- Interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`, read-only.
- Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from the worktree's `src`.
- Put TMP, TEMP and TMPDIR under `<worktree>/.tmp/rf1/`.
- Run pytest with `-p no:cacheprovider` and a unique `--basetemp`.
- Never use `-n`; run one pytest process at a time, because the laptop overheats.
- Copied-tree mutants use `PYTHONPATH=<copy>/src` and `-o pythonpath=<copy>/src`.
- No full suite in the worktree.
- Delete your own scratch before handoff.

## Security cautions

- Never open, list, search, copy or hash anything under `.secrets/`.
- No installs, network, GPU, providers or Gemini.
- No broad `git status` from the main checkout. In the worktree, `git status` is fine.
- No commit and no push; the PM integrates.
- Do not edit `runs/` or `configs/` bindings.

## Configuration impact

None expected, for these reasons:
- The fix changes scheduler accounting semantics and harness assertions, not an operational value.
- The deadline-case timeout `batch_window_milliseconds / 4000` in the SDXL harness stays a harness-derived test input. Classify it in the audit as test-only, or as configurable if you move it into settings.
- If you add any new literal, for example a `failed_check` enum or a schema version, classify it as protocol-bound in the audit.
- If you find that a real setting is needed, stop and report it instead of adding it.

## Required handoff

Keep the handoff to about one page. It must contain:
- the result;
- a table of checks;
- the Configuration audit table, with every changed literal classified;
- the hash-scope impact table;
- not_run items;
- **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Put full commands and mutant lists in this file under "Attempt 1".
