> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FLAKE: Windows CI failure in an exact-deadline test

Agent `sonnet-ci-flake` (Claude Sonnet 5.5, effort high). Branch `r3-ci-flake-20261014` from `ab050664`. Requirement: R-248 (chain deadline, strict `needed == available` runs).

## Current status

Fixed in tests only; no `src` change. Awaiting PM review and commit.

## Root cause

The test is wrong, production is not. The failing test froze `time` in two modules (`reference_pass_execution`, `test_reference_pass_execution`). Other deadline readers on the path hold their clock as a parameter default bound at definition time (`monotonic: Callable = time.monotonic`), which a module-level `time` patch never reaches:

| Reader | Clock form |
|---|---|
| `CorrectionPipeline.__init__(monotonic=, timing_clock=)` (`correction_pipeline.py:972`) | default-bound, real |
| `prepare_auto_reference_support`, `finalize_auto_reference_result` (`auto_reference_execution.py:70,164`) | default-bound, real |
| `assemble_support(monotonic=)` (`support_assembly.py:401`) | default-bound, real |
| `reference_pass_execution.py:201,226,231,278,293,339,483,518` | `time.monotonic()` via module `time` (frozen) |

The pass runner derives `pass_deadline = frozen + 1 s` and hands it to the pipeline, which compares it with the real clock. The old origin was `floor(real now)`, so the pipeline had only `1 - frac(real now)` seconds of real time minus the test's runtime. A slow Windows runner (shard 1 ran about 2 h) spent it, giving `deadline_exceeded` / `multipass_partial_candidate`.

Production mixes nothing: every default is the same real `time.monotonic`, and the pass runner uses one clock for one deadline. The injectable clocks are test seams. No `asyncio.timeout` or `loop.time()` is on this synchronous path (probe: no other module-level reader of `time.monotonic` was hit).

## What was done

- New `tests/support/frozen_clock.py::freeze_monotonic(monkeypatch, now, *modules)`:
  - puts a `ModuleView` with a frozen `monotonic` on each given module's `time`;
  - rebinds every `time.monotonic` parameter default (`__kwdefaults__` / `__defaults__`) in all loaded `image_correction.*` modules, so a clock parameter added later is covered. The shared `time` module is never patched.
- `tests/unit/test_edit_batching_execution.py`:
  - `execute_frozen` wraps `execute` with the helper. `FROZEN_NOW = 1024.0` is a fixed whole second (exact in floating point).
  - `test_a_chain_its_deadline_holds_exactly_runs` now uses it.
  - Sibling `test_a_chain_its_deadline_cannot_hold_is_refused_with_its_seconds`: both halves frozen. The 6.5 s half had only 0.5 s of real-time margin, and `available_seconds` is now asserted `== 5.5`.
  - New `test_an_exact_deadline_chain_does_not_depend_on_runner_speed`: `BoxEditor(first_call_delay_seconds=1.1)` really sleeps in the first editor call (slow-runner injection) while the clock stands still. This is the regression guard for any reader left on the real clock.
  - New `test_a_chain_one_second_short_is_refused_with_a_frozen_clock` (5.0 s: refused with `available_seconds == 5.0`, `needed_seconds == 6.0`), so the strict boundary is pinned on both sides.
- Strict `needed == available` semantics untouched (`src` unchanged).
- Sibling sweep: `test_edit_batching.py`, `_config.py`, `_counts.py`, `_evidence.py` have no clock use. In `_execution.py` the remaining `deadline_seconds=0.5` test is monotone (refused for any speed). Other tests there use the default 30 s with a 1 s real pass window (not exact). That is residual speed sensitivity only on a runner stalling over 1 s inside one pass, and would need a separate decision.

## Checks (each run once)

| Check | Result |
|---|---|
| `test_edit_batching*.py` via `test_slot.py`, `-n 2` | 169 passed (27.6 s) |
| `ruff format --check` (2 files) | `2 files already formatted` |
| `ruff check` | `All checks passed!` |
| flake8 | clean |
| mypy win32 and linux on `frozen_clock.py` | `Success: no issues found in 1 source file` (both) |
| mypy on `src` | `not_run`: `src` unchanged |
| Counter-proof (scratch copy): old two-module freeze, origin `floor(real now)` | exact test passes when fast; the 1.1 s delay variant fails with the CI error `('deadline_exceeded', 'multipass_partial_candidate')` |
| Mutant (scratch): `_rebind_defaults` disabled in the helper | the three frozen-clock tests fail (killed) |

The first helper version (modules named by hand) still failed on `support_assembly`'s clock; this is why the helper scans the package. The full suite was not run (worktree rule); the Ubuntu CI of the push is the canonical run.

## Configuration audit

Configuration impact: `None`. Test-only change with no runtime setting, service, backend, model, path or default. No rows apply.

| Literal | Class |
|---|---|
| `FROZEN_NOW = 1024.0`, `1.1` s delay, 5.0/5.5/6.0 deadlines | `test-only` |
| `package="image_correction"` default in the helper | `test-only` |

## What the next agent must do / must not repeat

- PM: review and commit the 3 files (`tests/support/frozen_clock.py`, `tests/unit/test_edit_batching_execution.py`, this file); watch the next Windows shard-1 run.
- Do not re-probe the clock readers or re-run the mutants; both are recorded above.
- Reuse `freeze_monotonic` for any new exact-deadline test; never freeze with a per-module `time` patch alone.

## Cleanup

Scratch (`.tmp/r3-ci-flake/`) removed. No process left running. No `.git` writes, no `.secrets` access, no GPU or network.
