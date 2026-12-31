> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# CI fix basetemp: pytest stops at session start on every shard (R-261)

Branch `r3-ci-fix-basetemp` from 410f91d6 (r3-batch tip). CI run 44999876759 (dispatch on 450e1143): failure, 8 of 8 shards, zero tests run, coverage gate skipped.

| Where | Evidence (PM, measured from `gh run view 44999876759 --log-failed`, saved as `.tmp/pm-state/ci2-all8.log`) |
|---|---|
| all 8 shards (ubuntu and windows 1-4) | `INTERNALERROR> ValueError: Fixture paths must be absolute and contain no '..'` from `tests/conftest.py:89 pytest_sessionstart` -> `tests/fixture_cleanup.py:72 fixture_root_scope` -> `:56 _prepare_fixture_root` -> `:48 _ancestors`; e.g. log line 729 (ubuntu shard 2, after `ci_test_shard: shard 2/4 has 273 files`) |
| config | `pyproject.toml` addopts `--basetemp=.tmp/pytest` (relative); the CI step passes no other `--basetemp` (log lines 660-680) |
| origin | `pytest_sessionstart` added by 23082cf2 (audit fix C5/C6 round 4); the previous CI 44991876808 on f1740eb4 ran tests (14016 passed on ubuntu shard 2), so the code reached r3-batch between f1740eb4 and 450e1143 |
| why local runs passed (suspect, unmeasured) | local runs go through `test_slot.py` with an absolute `--basetemp` |

pytest itself resolves the given basetemp with `os.path.abspath` (`.venv/Lib/site-packages/_pytest/tmpdir.py:74`).

## Step 0 (decision 336; reproduced and read, no source edit made)

Worktree: branch `r3-ci-fix-basetemp` at 410f91d6.

### Measured

1. **Reproduction (local, deterministic).** One foreground pytest through `test_slot.py`, `-n 0`, `-p no:cacheprovider`, `--basetemp=.tmp/basetemp-fix/bt` (relative, cwd = worktree) on `tests/unit/test_fixture_cleanup.py`: exit code 3 and the CI trace: `tests/conftest.py:89 pytest_sessionstart` -> `scope.__enter__()` -> `tests/fixture_cleanup.py:72 fixture_root_scope` -> `:56 _prepare_fixture_root` -> `:48 _ancestors` -> `ValueError: Fixture paths must be absolute and contain no '..'`. Zero tests ran. The slot limiter does not rewrite `--basetemp`, so the local runs passed only because every worker command (and the slot habit) passes an absolute basetemp.
2. **pytest's own resolution** (`_pytest/tmpdir.py:74`): `self._given_basetemp = Path(os.path.abspath(str(given_basetemp)))`, i.e. relative to the process cwd and normalised (`os.path.abspath` removes `..`). `config.option.basetemp` stays the raw string, which is what `conftest.py:87` passes on. `getbasetemp()` (line 154-160) returns that `_given_basetemp` itself (after `rm_rf` and `mkdir`).
3. **The bug is only at the controller.** `conftest.py:87` reads `session.config.option.basetemp`; xdist workers get an absolute `popen-gwN` basetemp from the controller (from the xdist remote setup; `unmeasured` here, measured in the plan below with `-n 2`), so the `-n 2` CI failure is the controller's.
4. **Checks inside `_prepare_fixture_root`** (`fixture_cleanup.py:54-67`): `_ancestors(base)` (absolute, no `..`, no `.secrets`), `base.is_relative_to(root)` (inside the project root), every ancestor of the root and each created component a real directory (no link/junction). Only the absolute requirement is hit by a relative value; the others are the fail-closed checks that must stay.
5. **Class sweep (file:line, measured by grep over `tests/`, `tools/`, `scripts/`, `.github/`):**

| Reader | Value form | Relative value reaches an absolute-only check? |
|---|---|---|
| `tests/conftest.py:83-87` (`pytest_sessionstart`) | raw `option.basetemp` | **yes: the bug** |
| `tests/conftest.py:500-501` (`fixture_root_scope(..., tmp_path_factory.getbasetemp())`) | `getbasetemp()` is pytest's absolute path | no |
| `tests/support/lmf_plan_evidence.py:15` | `getbasetemp().resolve()` | no |
| `tests/unit/test_ci_stall_diagnostics.py:144`, `tests/unit/test_pytest_safety.py:67` (child pytest) | `str(tmp_path / "child-temp")`, absolute | no (and they never test a relative one) |
| `scripts/b3_launcher_mutations.py:115` | `copied / 'pytest'`, absolute by construction | no |
| `tools/agent-workflow/int_delta_tests.ps1` | passes through the caller's `--basetemp` | only when the caller passes a relative one; it is a slot wrapper, unchanged |
| `scripts/ci_test_shard.py`, `.github/workflows/cpu-ci.yml:173,176` | no `--basetemp`; CI therefore uses `pyproject.toml:28` addopts `--basetemp=.tmp/pytest` (relative) | **yes: this is how CI hits it** |

   Other session-start checks that the slot may hide: `pytest_configure` (`conftest.py:48-58`, faulthandler refusal and the optional heartbeat) takes no path; `--strict-config` and `--strict-markers` are in addopts and the slot keeps them. I found no other path-valued session-start check; the only way to be sure is the CI itself (`unmeasured` beyond the relative-basetemp run in the plan).

### Unknowns

- Whether CI hits a second session-start failure that the INTERNALERROR hid (collection never started). Planned measurement: after the fix, one local run with the relative basetemp through collection to the end of a small file, `-n 0` and `-n 2`.
- `base.is_relative_to(root)` compares an unresolved path with `Path(__file__).resolve().parents[1]`; if a CI checkout path contains a link, the fixed relative path could still fail there. Not measured (the CI workspace is a plain directory in the earlier green runs, 44991876808).

### Questions (ranked)

1. **`..` handling.** pytest accepts `--basetemp=.tmp/a/../b` (abspath normalises it); the fixture contract refuses `..` today for absolute paths. Proposal: refuse any `..` in the given value, relative or absolute, before joining (fail closed, one rule, no normalisation that could hide an escape such as `../../x`); `.` components are harmless (`Path` drops them). Right?
2. **Base directory.** Resolve against `session.config.invocation_params.dir` (public API), not `os.getcwd()`. They are equal at session start (both are the process cwd at pytest start); pytest itself used `os.path.abspath` at configure. Proposal: also assert after `factory.getbasetemp()` that the scope's base equals that returned path and raise `UsageError` otherwise, so the two can never silently diverge. Add the assertion?
3. **Where.** A pure helper `resolve_configured_basetemp(given, invocation_dir) -> Path` in `tests/fixture_cleanup.py` (absolute `invocation_dir` required; `..` refused; absolute given unchanged; relative given joined), called from `conftest.py`. `fixture_root_scope` and `_ancestors` stay untouched. OK?
4. **Do not change `pyproject.toml`.** Leave the relative default `--basetemp=.tmp/pytest` in addopts (CI and local default); a static file cannot hold an absolute path. OK?
5. **Subprocess test.** One child pytest in the project root with a relative basetemp computed as `os.path.relpath(tmp_path / "child-temp", ROOT)` (inside ROOT, no `..`), running one trivial node to the end; and a child with `--basetemp=../outside` exits with the usage/refusal error before collecting. OK?

### Plan (about 14 more tool calls)

1. `tests/fixture_cleanup.py`: add `resolve_configured_basetemp` (above). `tests/conftest.py` `pytest_sessionstart`: `fixture_root=resolve_configured_basetemp(Path(option.basetemp), session.config.invocation_params.dir)`; wrap the helper's `ValueError` as `pytest.UsageError` like the other refusals; optional equality assertion (Q2).
2. Tests in `tests/unit/test_fixture_cleanup.py` (or `test_c56_round4.py` beside the existing root refusals): relative resolves to `invocation_dir / given` inside the project root and passes `fixture_root_scope`; absolute given unchanged; `..` refused (relative `../x`, `a/../b`, absolute with `..`); outside-root relative/absolute still refused by `fixture_root_scope` (existing tests kept; one added for the resolved relative case); child pytest with a relative basetemp reaches the end of a node (exit 0, one passed); child with `../outside` exits non-zero without collecting; Hypothesis property over generated relative parts: result is absolute, inside the invocation dir, and has no `..`, or the call raises.
3. Mutants (3-5, scratch copy of the changed files): M1 `..` check dropped (killed by the `..` tests); M2 relative joined to the wrong base (e.g. project root instead of the invocation dir; needs the test to use a different invocation dir); M3 absolute given joined as well (`invocation_dir / given` still absolute: caught by an absolute-unchanged assertion on a different invocation dir); M4 helper bypassed in conftest (killed by the child-pytest test); M5 `_ancestors` absolute check dropped (killed by the existing refusal tests).
4. Checks: `test_fixture_cleanup.py`, `test_c56_round4.py` and 2-3 small files (`test_pytest_safety.py`, `test_ci_stall_diagnostics.py`, `test_json_depth.py`) once with a relative basetemp and once with an absolute one, each one slot-limited command, `-n 2`; one `-n 0` run with the relative basetemp; Ruff and mypy on the changed files; scratch removed.

### Progress (PM rulings 1-5 approved; done so far)

- Source: `resolve_configured_basetemp` in `tests/fixture_cleanup.py`; `tests/conftest.py` `pytest_sessionstart` resolves with `invocation_params.dir`, wraps `ValueError` as `UsageError`, and raises `UsageError` if `factory.getbasetemp()` differs from the bound root. `fixture_root_scope`, `_ancestors`, `pyproject.toml` untouched.
- Tests added to `tests/unit/test_c56_round4.py`: relative resolves against the invocation dir and passes `fixture_root_scope`; absolute unchanged; 5 `..` forms refused (relative and absolute); relative invocation dir refused; resolved relative path outside the project root still refused by `fixture_root_scope`; Hypothesis property; child pytest with a relative basetemp (1 passed, no INTERNALERROR); child pytest with `../outside-basetemp` and `child-temp/../escape` stops with the `..` refusal.
- Measured: relative `--basetemp`, `-n 2`: `test_c56_round4` + `test_fixture_cleanup`: 78 passed, 8 skipped, 1 failed. The failure, `test_fixture_cleanup.py::test_real_pytest_pass_failure_and_setup_errors_are_finalized`, is a nested child pytest through the slot limiter that hits its own 60 s `subprocess.run` timeout; it fails identically alone (`-n 0`, 64 s) and with the HEAD copies of `conftest.py`, `fixture_cleanup.py` and `test_c56_round4.py` in a scratch root (69.9 s): pre-existing, not caused by this change (cause of the timeout itself `unmeasured`; nested slot wait is the suspect).
- Second-failure check (the Unknown): relative basetemp through collection to the end: `test_c56_round4` + `test_json_depth` + `test_pytest_safety` + `test_ci_stall_diagnostics`, `-n 2`: 257 passed, 2 skipped (74.09 s); the same files with an absolute basetemp: 257 passed, 2 skipped (79.48 s); `test_json_depth.py` alone, relative, `-n 0`: 150 passed (62.08 s). No second session-start failure surfaced.

### Checks and handoff

- One more test added: `test_a_fixture_root_that_differs_from_pytests_basetemp_is_refused` (fake session whose factory returns another path: `UsageError`, no scope left registered, binding restored). Final `test_c56_round4.py`, relative basetemp, `-n 2`: 43 passed, 1 skipped (the bash-executable contract test, environment).
- Mutants on a scratch copy (new tests only, `-k "basetemp or differs or invocation"`): M1 `..` check dropped: killed (`test_a_dotdot_basetemp_is_refused_before_joining[../x]`); M2 relative joined to the project root: killed (`test_a_relative_basetemp_resolves_against_the_invocation_directory`); M3 relative invocation dir accepted: killed (`test_a_relative_invocation_directory_is_refused`); M4 conftest bypasses the helper: killed (`test_pytest_started_with_a_relative_basetemp_reaches_collection_and_passes`); M5 equality check dropped: killed (`test_a_fixture_root_that_differs_from_pytests_basetemp_is_refused`); M6 absolute given re-joined to the start directory: the scratch pytest stopped at session start (rc 3, no test ran), so it is killed by the session itself, not by a named test. 6 of 6 killed. Two earlier mutant runs were invalid (a baseline failure of an unrelated test in the scratch copy, then a `-k` that deselected the M3 test); both fixed and rerun.
- Ruff: `ruff format --check`: `3 files already formatted`; `ruff check`: `All checks passed!` (after a RUF043 raw-string fix). mypy: the three files are not annotated test modules; the new helper (`fixture_cleanup.py:50-64`) has no mypy error, and `conftest.py:90` (`_tmp_path_factory`) is a line this change kept. The new test functions in `test_c56_round4.py` add `no-untyped-def` notes in the file's existing unannotated style plus one `arg-type` (`SimpleNamespace` as `Session`, line 232), so mypy is not clean on that test file (the file already reported such errors on untouched lines; before-count `unmeasured`).
- `not_run`: the full suite (decision 651), CI (PM), the 8 symlink-privilege skips on this machine. Pre-existing failure kept out of scope: `test_fixture_cleanup.py::test_real_pytest_pass_failure_and_setup_errors_are_finalized` (60 s nested-child timeout, same on HEAD files).
- Current status: relative `--basetemp` (the CI default `.tmp/pytest`) now resolves; session starts, collects and passes; `..`, outside-root, redirected ancestors and `.secrets` refusals untouched; left uncommitted; scratch removed.
- What the next agent must do: PM commits and reruns CI on all 8 shards; decide the nested-child test timeout (pre-existing).
- What must not be repeated: the reproduction, the class sweep and the mutant runs; no check was weakened.

### Finish line

A pytest run with a relative basetemp collects and passes (counts quoted); `..` and outside-root refusals tested; `_ancestors` and the containment checks untouched; Ruff and mypy clean; mutants quoted; change left in the worktree; scratch removed.
