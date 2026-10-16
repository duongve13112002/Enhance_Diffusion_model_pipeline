# Lessons Learned recent entries, 2026-10-16 (archived verbatim by R3-DOC-CONDENSE)

Verbatim "Recent entries" of tasks/LESSONS_LEARNED.md before condensing (decision 165/263). Their prevention rules are folded into the live digest ("Copied-tree and worktree runs" and "A CI shard that stalls").

- 2026-10-16 mutants "killed" against unmutated code. Symptom: mutant runs reported kills while testing the worktree. Root cause: `pytest -c <worktree>/pyproject.toml` (`pythonpath = src`) imports the worktree `src`, not the scratch copy. Prevention: set `PYTHONPATH` and `-o pythonpath` to the scratch `src` and assert `image_correction.__file__` is under the scratch copy before counting a mutant.
- 2026-10-16 CI shard 4 stalls at 95% and a `-q` log names no test. Root cause: unproven (no dump fired, so likely outside a test body). Prevention: Ubuntu runs `-v`, `faulthandler_timeout=600` plus `faulthandler_exit_on_timeout=true`, a `CI_HEARTBEAT_SECONDS` heartbeat and a step `timeout-minutes`; Windows keeps `-q` (`tests/support/pytest_safety.py`).
- 2026-10-16 the shard stall recurred: Ubuntu shard 3 idled 61 min in `test_qwen_client` with no dump.
  - Root cause: the pool skipped the client close once its cleanup budget was spent. At loop teardown, the suspended close generator then awaited forever. pytest cancels `faulthandler_timeout` as soon as a test's call phase fails, so the teardown ran unguarded.
  - Prevention: a close always runs under `asyncio.timeout(max(remaining, 0))`, never skipped and never `wait_for` with `<= 0`. The conftest re-arms the stall timer for the teardown of a failed test. The same skip pattern still exists in `gemini_flash_lite_planner.py:303-307` (follow-up).
