> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLOSE-DEADLINE: exact-deadline close skip in knowledge_production (R-261)

Worktree `.tmp/worktrees/r3-close-deadline`, branch `r3-close-deadline-20261016`, base `7f9019c2`. Trivial task: no Step 0 stop.

## Result

- **Root cause:** `_run_close` judged the drain with `loop.time() > deadline`. A drain ending exactly at the deadline was "on time", leaving `provider_timeout = max(0, deadline - now) = 0.0`. `wait_for(embeddings.close(), 0.0)` then cancelled the provider close at its first suspension, so the close was skipped and reported as a timeout with no fresh budget.
- **Fix 1 (instance):** `knowledge_production.py` `_run_close` uses `>=`. An exact-deadline drain is now a cancellation timeout, so the provider gets a full `close_timeout_seconds` and still runs to completion. The error `production_cancellation_contract_broken` is raised as before.
- **Fix 2 (clock class):** `asyncio.timeout_at(deadline)` was fed `time.monotonic()` deadlines at four request sites (embedding query, blob read, auto-bundle embedding, auto-bundle resolution). `timeout_at` reads `loop.time()`, which has no guaranteed shared origin. New `_timeout_at_monotonic(deadline)` uses `asyncio.timeout(max(0.0, deadline - time.monotonic()))`. Default loops behave identically.

## Sweep list (strict vs non-strict, clock source)

| Site | Clock | Comparison | Verdict |
| --- | --- | --- | --- |
| `_run_close` drain check | loop | `>` | fixed to `>=` |
| `_run_close` `provider_timeout` | loop | `max(0, ...)` | consistent with `>=` |
| `_retrieve_active` (embed) | monotonic deadline into `timeout_at` | n/a | fixed (helper) |
| `read_blob` thread (`timeout_at`) | monotonic into `timeout_at` | n/a | fixed (helper) |
| auto-bundle embed and resolve (`timeout_at`) | monotonic into `timeout_at` | n/a | fixed (helper) |
| Embedding admission (`~L349-377`) | loop deadline, loop `timeout_at` | n/a | consistent, unchanged |
| `_run_build` `timeout_at` | loop deadline | n/a | consistent, unchanged |
| `time.monotonic() >= deadline` (blob read, resolve loop, `require_time`) | monotonic | `>=` | already correct |

## Checks

- `test_slot` pytest: `tests/unit/test_knowledge_close_deadline.py` (4 passed). `tests/unit/test_knowledge_index.py -k "clock_origin or close or deadline or monotonic"` with the new file: 25 passed.
- Tracked tests: exact-deadline close (injected `loop.time`, no sleeps), drain inside the deadline stays clean, helper ignores loop clock origin, helper times out at or past now, and `service.retrieve` works with a skewed loop clock (`test_knowledge_index.py`).
- ruff check: All checks passed. `ruff format --check`: "3 files already formatted" on the source, new test and `test_knowledge_index.py`. flake8: clean. mypy on source and new test: "Success: no issues found in 2 source files".
- Mutants (scratch copy, focused tests): `>=` to `>` KILLED; helper back to `timeout_at` KILLED; no fresh provider budget KILLED; `_retrieve_active` site back to `timeout_at` KILLED. The three other changed `timeout_at` sites have no site-level test (helper-covered only): `not_run` for their mutants.
- Not run: full suite, GPU, network, paid calls.

## Configuration audit

Configuration impact: `None`. Only comparison and clock handling changed; no new literal. The existing `close_timeout_seconds` and `public_request_timeout_ms` remain the budgets. The only new numeric literal is `0.0` in `max(0.0, ...)`: `safety-bound`. Test constants `_CLOSE_TIMEOUT`, `_START` and the `1_000_000.0` offset: `test-only`.

## Four labels

- **Current status:** fix and tests done, uncommitted in the worktree (PM commits).
- **What was already done:** the finding fixed, with the clock sweep above.
- **What the next agent must do:** the PM commits, then updates STATUS row R3-GEMINI-CLOSE.
- **What must not be repeated:** no re-sweep of these sites; no full suite in the worktree.
