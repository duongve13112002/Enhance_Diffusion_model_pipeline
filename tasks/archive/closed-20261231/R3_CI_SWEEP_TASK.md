> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-SWEEP attempt 1: tests patching shared `time`/`asyncio`/`os` modules

Requirements: CI reliability (decisions 159, 261); no R-ID behaviour change. Configuration impact: None (test-only).

## Change

- New `tests/support/module_view.py::ModuleView`, moved from `_ModuleView` in `test_auto_reference_a8_fix1.py`, which now imports it. Views stack: a view over a view forwards names it does not override.
- Form used everywhere: `monkeypatch.setattr(module, "time", ModuleView(module.time, sleep=fake))`. The modules under test use `import time`/`import os`/`import asyncio`; no `from time import sleep` site was found.

## Per-file table

| File | Sites | Form | Status |
|---|---|---|---|
| test_auto_reference_a9_fix1.py | 3 (`access.time.monotonic`) | ModuleView on `access.time` | converted |
| test_auto_reference_a9.py | 2 (same) | same | converted |
| test_auto_reference_release_gate.py | 1 | same | converted |
| test_flux2_private_http.py | 2 (`module.time` sleep + monotonic) | stacked views | converted |
| test_flux2_reference_smoke.py | 1 (`probe.time.sleep`) | view | converted |
| test_linux_process_ownership.py | 40: `time.monotonic` 13 (incl. 1 on `editor_process.time`), `time.sleep` 9, `os.waitpid` 6, `os.kill` 3, `os.getpid` 2, `os.waitstatus_to_exitcode` 1, `os.WNOHANG` 7 | views on `ownership.time`, `ownership.os`, `module.time` | converted |
| test_reviewed_placement_authority.py | 1 (string target `image_correction.placement_authority.time.monotonic`) | view on `placement_authority_module.time` | converted |
| test_r3_e2e_generation_driver.py | 1 (`asyncio.sleep`) | `run_plan` binds `sleep=asyncio.sleep` as a keyword default at definition time, so the global patch never reached it. Now patches `drv.run_plan.__kwdefaults__["sleep"]`, which is function-local. | converted |
| test_dino_service.py | 1 (`asyncio.wait_for`) | view on `dino_service_module.asyncio` | converted (sibling) |
| test_qwen_requirement_provider.py | 1 (`asyncio.timeout_at`) | view on `provider_module.asyncio` | converted (sibling) |
| test_vlm_diagnostic.py | 1 (`diagnostic_module.asyncio.wait_for`) | view | converted (sibling) |
| test_qwen21_acquisition.py | 2 (`acquisition.os.killpg`) | view | converted (sibling) |
| test_r3_precision_a2_fix1.py | 1 (`r.os.getpid`) | view | converted (sibling) |

## Residuals (not changed)

- File-race injection patches of `os.open/replace/link/rename/close/read/utime/scandir/readlink/dup2`, as `<module>.os.*` and bare `os.*` (about 40 sites in artifact, knowledge, safe-io, gpu-lease and model-artifact tests, `test_artifact_publish_race.py`, `tests/conftest.py`). They are not timing or process-identity functions, so they are outside the brief. They are still process-wide. Follow-up candidate, needs a PM decision.
- Bare `subprocess.run/Popen`, `shutil.which/rmtree` and `socket.socket` patches: outside the brief (not time, asyncio or os-process).
- `asyncio.get_running_loop().time` patches (`test_editor_service.py`, `test_images_edit_endpoint.py`): scoped to the loop instance, not shared.
- Sites that already replace the module reference with `SimpleNamespace(monotonic=...)`: unchanged.
- No runtime code changed. No site was found that a per-module view cannot intercept.

## Checks

- `ruff check` on 15 files: "All checks passed!".
- `ruff format --check`: "15 files already formatted".
- flake8 on the changed files: no output (clean).
- mypy: the project config is `files = ["src/image_correction"]`. `mypy tests/support/module_view.py` gave "Success: no issues found in 1 source file". Tests are outside the mypy gate; a strict run over the test files reports many pre-existing untyped-def errors.
- Focused pytest via `test_slot.py`, `-n 2`, all 14 changed test files: `1205 passed, 26 skipped`. The skips are the Linux real-process cases and env-dependent cases that were already skipped.

## Mutants (scratch copy, run on the converted tests; each mutant loaded, since the focused tests ran against it)

| # | Mutant | Result |
|---|---|---|
| M1 | `placement_authority.py:258` expiry check replaced by `False` | killed (`test_expiry_is_rechecked_at_boundary`) |
| M2 | `auto_reference_access.py:446` `deadline = monotonic() + x` replaced by `inf` | killed (2 failed) |
| M3 | `linux_process_ownership.py:870` `time.sleep(seconds)` replaced by `pass` | killed (`test_pause_sleeps_without_custody...`) |
| M4 | `dino_service.py:334` `wait_for(...)` replaced by a plain await | killed (close tests) |
| M5 | `flux2_private_http.py:1484/1486` deadline check and `time.sleep` removed | killed (`test_settled_service_info_waits_for_bounded_idle_teardown`) |
| M6 | `auto_reference_access.py:235` and `:407` `monotonic() >=` replaced by `False` | 8 failed on the converted tests and the same 8 on the pre-change tests (parity) |

Single-line variants of M6 (407 alone) survived. M6 killed the same tests before and after conversion, so the coverage is unchanged.

## not_run

- Linux real-process tests in `test_linux_process_ownership.py` and `test_r3_precision_a2_fix1.py` skip on Windows. They run only in Ubuntu CI. The converted ownership mock tests ran locally.
- Mutants for the `flux2_reference_smoke`, `vlm_diagnostic`, `qwen21_acquisition`, `r3_precision_a2_fix1`, `r3_e2e_generation_driver` and `qwen_requirement_provider` conversions: `not_run`. They are one-site swaps and the mutant budget (3-10) was spent on the riskier ones.
- Full suite and GitHub Actions: `not_run` (PM/CI only).

## Handoff labels

- **Current status:** conversion complete, focused tests green on Windows, uncommitted in the worktree.
- **What was already done:** helper, 13 test files converted, mutants, lint.
- **What the next agent must do:** the PM reviews the diff, commits, and confirms Ubuntu CI, which is the only place the Linux-only ownership tests run.
- **What must not be repeated:** the sweep grep and the mutants. The `os.*` file-race residuals are a separate decision.
