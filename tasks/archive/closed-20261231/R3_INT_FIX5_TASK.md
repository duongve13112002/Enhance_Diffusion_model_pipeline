> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INT-FIX5 attempt 1 (sonnet-intfix5, Sonnet 5.5, medium)

Branch `r3-int-fix5-20261011` on INT `41dc200a`. Tests only; no product defect found. Changes unstaged.

## Root causes (all test or environment; none a product defect)

| Failing test(s) | Root cause | Class | Fix |
|---|---|---|---|
| 4 acquisition tests (`child_environment`, `deadline_terminates`, `child_failure_code`, `run_record_removed`) | They ran against the checkout root, but `_project_python` -> `project_editor_python` requires `<root>/.venv`; a worktree has none (canonical `.venv` is reused by interpreter path). Product check since `2004ee0b` / `cfca8a07` is unchanged. With a minimal `.venv` shell all 4 passed unchanged, so the product keeps the credential-free env and owned-child termination. | test/worktree-layout | New `venv_root` fixture: test-owned root under `project_tmp` with a `.venv` that launches the running interpreter (Windows: launcher + `pyvenv.cfg` copy; Linux: symlink, untested here). `owned_run_records` follows that root. |
| `test_child_entry_point_*` teardown errors (WinError 32) | `monkeypatch.chdir(project_tmp)` is undone after `project_tmp` teardown (an autouse fixture owns the monkeypatch), so the strict `project_tmp` teardown (conftest) removed the live cwd. Introduced by `cfca8a07` tests; surfaced by the strict teardown. | test | `child_cwd` fixture depends on `project_tmp` and restores cwd first. |
| `test_cli_selects_a_capacity_one_listener...` | `cli._require_project_environment` compares `sys.prefix` with `<root>/.venv`; fails in any worktree. Not the property under test. | test/worktree-layout | Patch the gate with `monkeypatch`, precedent `tests/unit/test_cli.py:103`. |
| `test_sam_service_keeps_the_lease_when_unload_fails` fixture error | By design the product keeps the lease (open lock fd `gpu-6.lock`) after a failed unload (fail closed). The test never released it, so Windows could not remove the scratch dir. Not a product leak. | test | `RecordingLeases(SlotGpuLeases)` records the lease; `finally` releases it. Assertions unchanged. |

## Checks
- Three files: 66 passed, 1 skipped (Linux mount-table test, `not_run` locally). Before: 5 failed, 3 errors.
- `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!`. mypy: `not_run` (tests only).
- Mutants (copied src/tests tree, focused tests): M1 inject `HF_TOKEN` into child env -> credential assertion fails (killed). M2 deadline never fires -> `deadline_exceeded` assertion fails (killed, 61 s). M3 release lease on failed unload (`sam3_service`) -> `held_gpu_ids == [6]` fails (killed).
- Not run: Linux behaviour of `venv_root` (symlink branch), any broader suite.
- Known gap (pre-existing): the env test checks only `HF_TOKEN`, not other credential names.

## Configuration audit
None: no setting, schema, profile or runtime literal changed. Test-only literals are `test-only`.

## Labels
- **Current status:** ready for review; three test files modified, unstaged.
- **What was already done:** root causes found, fixes applied, mutants run, scratch removed.
- **What the next agent must do:** review the diff; PM commits; optionally run the Linux CI leg for the `venv_root` symlink branch.
- **What must not be repeated:** do not weaken the credential or termination assertions; do not add a `.venv` to worktrees to make these pass.
