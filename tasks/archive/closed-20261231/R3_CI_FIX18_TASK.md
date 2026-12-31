> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX18: S6 merge left two failures in CI shard 4 (decisions 259, 418, 419; R-254, R-255)

Role: dev-medium implementer (Sonnet 5.5). Branch `r3-ci-fix18-20261017`, base `5313f472`. Step 0 skipped for the test-side half (brief: `trivial` if test-side); the product half is a one-call origin check on a spawned child (see below), flagged for the PM.

## Configuration impact

None for settings: no key, default, profile or literal is added. The one product edit is `child_origin_refusal(required=False)` at the start of `dino_server.main`, the same call `ocr_server.main` makes (protocol-bound: the parent-origin pin of `process_origin`, a safety invariant, not a deployment choice). No Configuration audit rows apply.

## Root cause (two independent gaps from the S6 merge `b8a70b9e`; bisect not needed, both traced by reading)

1. `test_wp12_vlm.py` (11 tests): test-side. S6 added `load=pool.load_reading()` to `_GatewaySignals.counters` (`vlm_gateway.py:259`). The hand-written `_FakePool` (`test_wp12_vlm.py:208`) has no `load_reading`, so counters raise `AttributeError`, the front answers `service_failed`, `ready` is False, `/health` 503, the stop state is `failed`. The real pool has it (`qwen_service.py:873`). Product is right.
2. `test_process_origin::test_every_spawned_project_module_refuses_another_origin`: product gap. S6's `cold_start_harness.serve_command` (`cold_start_harness.py:260`) launches `-m image_correction.dino_server`, a new project child spawn; `dino_server.main` had no origin check (`ocr_server` has one). The harness already pins the child via `child_origin_environment()` (`cold_start_harness.py:723-727`). Fix class: every `-m image_correction.<module>` the sweep guard finds now checks its origin.

## Fix

- `src/image_correction/dino_server.py`: import `child_origin_refusal`; `main` returns its refusal first, with `required=False` because operators also run `dino_server` directly (same comment and form as `ocr_server.main`). Direct runs without a parent are unchanged.
- `tests/unit/test_wp12_vlm.py`: `_FakePool.load_reading()` returns `LoadReading(0, None, "server_spawn_to_ready")` (the real pool's shape and scope); import added.
- `tests/unit/test_process_origin.py`: new behavioural test for both harness-spawned fronts (`dino_server`, `ocr_server`): another origin -> `main([])` returns 2 with one `process_origin_refused:` line; no parent named -> the argument parser answers (`SystemExit(2)`).

## Sweep

- Spawned modules (`-m image_correction[.x]` in `src` and `scripts`): all pass the guard now (`__main__`, `ocr_server`, `dino_server`, `editor_worker`, `sam3_worker`, `b3_cluster_smoke`, smokes, ...). The harness's other kinds go through `image_correction <cmd>` (`__main__` already checks).
- Test fakes of the five services: hand-written pool fakes live only in `test_wp12_vlm.py` (`rg "busy_replicas|def lease\("`); other fronts are tested with the real services. Ran the test files naming `vlm_gateway|dino_server|sam3_service|embedding_server|editor_service|ocr_server` that exercise signal fronts (list below): green. Remaining test files naming these modules were green in CI 39022402139 and not touched.

## Evidence (each run once, `test_slot`, worktree `src` as `PYTHONPATH` and `-o pythonpath`, import origin asserted, `ANTHROPIC_*` cleared, `-n 2`)

- Target set: `test_wp12_vlm test_process_origin test_service_cold_start test_service_cold_start_wiring test_service_demand test_service_demand_clients test_service_signal_front test_cold_start_harness test_correction_signals` -> `540 passed in 23.15s`.
- Sweep set: `test_dino_service test_dino_followup test_dino_fix_round test_embedding_server test_ocr_server test_sam3_service test_editor_service test_managed_service_server test_service_admission_accounting test_wp12_service_boundary test_vlm_backend_gateway tests/integration/test_sam3_asgi_service` -> `720 passed in 54.14s`.
- `ruff check` on the 3 files: `All checks passed!`. `ruff format --check`: `3 files already formatted`. `mypy --platform win32` and `--platform linux` (project config, all of `src`): `Success: no issues found in 382 source files` (both). Tests are outside the mypy scope (`pyproject.toml` `files = ["src/image_correction"]`).
- Mutants (scratch copy, `-k "harness_spawned or every_spawned"`) on `dino_server.main`: `required=True` -> killed (1 failed); check removed -> killed (2 failed); check moved after `parse_args` -> killed (1 failed). Fake-side mutant not run: removing `load_reading` is exactly the CI failure (superseded).

## LESSON and budget

`tasks/LESSONS_LEARNED.md`: new CI-FIX18 entry (class: S6 merge tests missed a fake of a collaborator and a new spawn entry point). The CI-FIX17 entry is archived verbatim in `tasks/archive/LESSONS_LEARNED-entries-20261017.md` with a one-line rule left live. Size 19996 of 20000.

## not_run

Full suite (Ubuntu CI is canonical); Windows+Ubuntu dispatch; Hypothesis (no parser or grammar changed); a real `dino_server` child launch (no GPU/model; the origin check is exercised in-process); GPU, network, paid calls (none allowed). No bisect of `e48ed4c9..13673972`: the CI log and the two diffs name the cause, and the fixed files pass.

## Handoff labels

- Current status: complete, uncommitted (the PM commits). Scratch under `.tmp/r3-ci-fix18/` removed.
- What was already done: root causes, 3 file edits plus the lesson/archive, target and sweep runs, lint/type, 3 mutants killed.
- What the next agent must do: commit; confirm on the Ubuntu CI of the push; note for the merge-test set that `test_wp12_vlm` and `test_process_origin` are now listed by the lesson.
- What must not be repeated: no re-run of the sweep sets on the same bytes; do not give `_FakePool` a `None` load (the real pool returns a reading).
