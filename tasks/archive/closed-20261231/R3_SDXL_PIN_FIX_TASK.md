> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SDXL-PIN-FIX attempt 1 (Sonnet 5.5, medium)

Branch `r3-sdxl-pin-20261010` from INT `daa4904`. Tests only; no production change.

## Root cause (verified)
- `SdxlDiffusersBackend._load` calls `require_owned_torch_precision` (`src/image_correction/local_editor.py:503`) then `verify_sdxl_inpaint_snapshot` (`:507`). Since the R3-PREC merge the first needs an owned-process torch double.
- `tests/conftest.py:50-136` (`labelled_precision_unit_ownership`) supplies that only for a file-name allowlist (`:55-75`); `tests/unit/test_runtime_pins.py` was not listed, so `_load` raised `unsupported_precision_baseline: process does not own this policy` (wrapped at `local_editor.py:563`).
- Two more stale doubles sat behind it in `_SdxlLoadFixture` (`test_runtime_pins.py`): torch had no selector surface (`unsupported_precision_baseline: ... cannot be captured exactly`) and the snapshot manifest verifier was real (`SdxlArtifactError`). `test_local_editor.py` already uses `precision_backends()` and an autouse verifier double for both.
- Production code is correct (refuses an unowned policy); the ownership check is not relaxed.

## Fix
- `tests/conftest.py`: add `test_runtime_pins.py` and `test_weellm_runtime_pin.py` to the labelled-ownership allowlist.
- `tests/unit/test_runtime_pins.py`: torch double gets `backends=precision_backends()`; labelled monkeypatch of `editor_artifacts.verify_sdxl_inpaint_snapshot` (manifest binding stays tested in `test_r3_precision.py`).

## Sibling sweep
Ran every test file importing the loader modules but absent from the allowlist (listed by grep), subset run: test_editor_model_packages, test_editor_resource_admission, test_flux2_smoke, test_editor_worker, test_precision_owner_tree, test_r3_precision_a2_fix1, test_r3_precision_merge: pass.
- `test_weellm_runtime_pin.py`: 6 failures, same `process does not own this policy` cause; fixed by the allowlist entry.
- `test_sam3_worker.py`: 10 failures at the base too (6 are the same ownership error). Adding it to the allowlist does NOT fix them (child `_run_generation` returns 1; adapter not closed), so it is a different cause. Left unchanged and reported: needs its own task.
- Not individually run (`not_run`): the remaining un-allowlisted files from the grep (about 40 service/smoke/config files); none run a torch loader directly by inspection of the grep, but this is unverified.

## Configuration impact / audit
None: test-only; no setting, default, schema, profile or literal changed.

## Checks
- pytest `-n 2` via slot limiter: test_runtime_pins, test_weellm_runtime_pin, test_r3_precision, test_r3_precision_attacks: 164 passed.
- `ruff format --check`: "2 files already formatted"; `ruff check`: "All checks passed!" (conftest.py, test_runtime_pins.py).
- mypy on the test file alone is noisy at base (import-untyped/unused-ignore, config not applied to tests); not a delta. `not_run`: mutants (no production change).

# R3-SAM3-WORKER-FIX attempt 1 (Sonnet 5.5, medium)

Tests only; production code is correct. 10 failures in `tests/unit/test_sam3_worker.py`.

## Root causes (verified by traceback)
One cause for all 10 on a canonical root (INT): `_run_generation` (`src/image_correction/sam3_worker.py:90-92`) now calls the real `initialize_owned_torch_precision` (the worker is the fresh owning process). `install_doubles` (`test_sam3_worker.py`) gave a bare `ModuleType("torch")`, so it raised `TorchPrecisionError: ... selectors cannot be captured exactly` (no `backends`), then `legacy matmul getter missing`. The error is caught at `:117`, returns 1 and writes an error frame.
- "Adapter not closed" (`closed == 0`) is a consequence, not a lifecycle defect: the failure precedes `Sam3Adapter(...)` (`:94`), so `adapter` is `None` and `finally` (`:127`) has nothing to unload. With the double fixed, `closed == 1` holds on every path; no production change.
- "Ownership errors" I saw earlier were `test_weellm_runtime_pin.py` (fixed in the previous task); the allowlist cannot fix the worker tests because the worker initializes ownership itself, not via `require_owned_torch_precision` (the fixture's wrapper).
- Worktree-only extra cause: `sam3_worker.py:63-67` and `sam3_process.project_python` (`paths.resolve_project_path`) require `<root>/.venv` to be the interpreter prefix and inside the root. A worktree has no `.venv` (a junction to the canonical one is refused by containment, correctly), so these 10 tests cannot pass in a worktree whatever the doubles. Verified by an out-of-tree diagnostic plugin (scratch only, deleted) that patches `project_python` and `worker.sys` to emulate INT.

## Fix
- `test_sam3_worker.py` `install_doubles`: fake torch gets `backends=precision_backends()` and `get_float32_matmul_precision` (labelled Torch global-state double, same as `tests/conftest.py`).
- `tests/conftest.py`: add `test_sam3_worker.py` to the labelled-ownership allowlist, only for its per-test reset of process-wide `_TF32_*` state (without it 9 tests fail from leakage, verified). Ownership check not relaxed or bypassed.

## Results
- With the INT-emulating probe: `test_sam3_worker`, `test_sam3_adapter`, `test_r3_precision`, `test_weellm_runtime_pin`, `test_runtime_pins`: 214 passed (`-n 2`, slot limiter).
- Plain worktree run of `test_sam3_worker.py`: 10 failed, 7 passed (venv containment above); the PM must verify on INT. `ruff format --check`: "2 files already formatted"; `ruff check`: "All checks passed!".
- Configuration impact: none (test-only). Mutants: `not_run`, no production change.
