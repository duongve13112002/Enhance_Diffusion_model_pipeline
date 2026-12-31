> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEMINI-CLOSE: the Gemini planner client close is skipped when its cleanup budget is spent

This task is trivial: a follow-up of R3-CI-FIX10 for the same bug class. Requirement: R-261. Lifecycle rules are in CLAUDE.md section 8.

## Current status

New. Worktree `.tmp/worktrees/r3-gemini-close`, branch `r3-gemini-close-20261016`, base `f2a7e4ff`.

## What was already done

- R3-CI-FIX10 (`e6bc7e2e`) fixed `AsyncManagedQwenClientPool.lease` in `qwen_client.py`. It had skipped the client close when the cleanup budget was spent, which left a suspended close and hung loop teardown. The close now always runs under `asyncio.timeout(max(remaining, 0.0))`. Read that diff (`git show e6bc7e2e -- src/image_correction/qwen_client.py`) and the lesson dated 2026-10-16 in `tasks/LESSONS_LEARNED.md`.
- The Gemini review of CI-FIX10 (P2) found the same pattern in `src/image_correction/gemini_flash_lite_planner.py:303-322`. When `cleanup_remaining <= 0`, `_close_client(client)` is skipped, and the code uses `asyncio.wait_for` otherwise. On CPython 3.12, `wait_for` with a timeout `<= 0` cancels before the close starts.

## What the next agent must do

1. Apply the same fix. The client close always runs under `asyncio.timeout(max(remaining, 0.0))`, and the budget comes from the existing deadline (no new constant).
   - Keep the existing behaviour after a timeout, including how an outer cancellation is re-raised.
   - Make sure a `CancelledError` from an outer cancel is never swallowed.
2. Sweep `src/` for the same class: a close or cleanup skipped when a budget is spent, or `wait_for` with a timeout that can be `<= 0` on a close path. Fix the instances that match; list the others with a reason.
3. Tests:
   - a regression test showing the close runs when the budget is already spent;
   - a test showing an outer cancellation still propagates.
   - Every wait in the tests is bounded.
4. Checks:
   - `test_slot` on the Gemini planner tests and every file you touch;
   - ruff, format, flake8 and mypy once;
   - 3 mutants.
5. Write the handoff below. The PM commits; workers cannot write to Git.

## Configuration impact

None. The bound is the existing deadline. Classify every literal you add.

## What must not be repeated

Do not change `qwen_client.py` (already fixed). Do not run the full suite.

## Handoff (fill in)

Written by the PM from the worker's result (`.tmp/cli-jobs/sonnet-gemini-close/001.result.md`).

- **Result:**
  - `gemini_flash_lite_planner.py`: the client close always runs under `asyncio.timeout(max(deadline - now, 0.0))`. After a timeout it still raises `DEADLINE_EXCEEDED` unless the task is being cancelled, and an outer `CancelledError` propagates.
  - Sweep fix: `requirement_runtime.py` `_external_async_qwen_client_context_factory` had the same close skip and got the same fix.
- **Behaviour change:** when the budget is spent and the close completes without suspending, `DEADLINE_EXCEEDED` is no longer raised. Before, the close was skipped and the error raised.
- **Not changed (residual):**
  - `knowledge_production.py` `_run_close`: `wait_for(..., timeout=provider_timeout)` can reach 0 only at an exact deadline. The fix was reverted for lack of a bounded test.
  - `gemini_requirement_provider.py:140-146`: the ledger settle is cancelled before it starts when the budget is spent. That is a ledger settle, not a client close; whether a pending reservation stays fail-closed needs review.
  - Fixed positive timeouts (`concept_model_pool`, `managed_embeddings`, dino/ocr/embedding servers, `knowledge_api`) cannot hit the skip.
- **Tests:**
  - spent-budget close regression in both files, plus an outer-cancel propagation test;
  - every wait is bounded by `wait_for(..., 10.0)`;
  - `test_slot` run on the planner file and `test_requirement_runtime.py`: 123 passed.
- **Checks:**
  - ruff and format are clean.
  - mypy (PM rerun): no errors in the changed source. `test_requirement_runtime.py:597` union-attr repeats the existing pattern at :553; the other test-file errors predate this change.
  - Mutants: 3 of 3 killed (`wait_for` restored in the planner, `CancelledError` swallowed in the planner, `wait_for` restored in the runtime).
- **Configuration audit:** no new literals; the bound is the existing deadline.
- **Current status:** implemented, awaiting review.
- **What was already done:** the above.
- **What the next agent must do:** review the delta `git diff f2a7e4ff HEAD`, including the residual list.
- **What must not be repeated:** the full suite.
