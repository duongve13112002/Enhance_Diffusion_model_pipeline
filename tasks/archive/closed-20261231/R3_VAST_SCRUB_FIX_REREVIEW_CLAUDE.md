> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 Vast scrub fix: delta re-review, round 2 (`b602535e..cca403e1`)

- Reviewer: `opus-scrubrev` (`opus-qa-high`), Claude Opus 5.5, effort high. Delta-only re-review (decision 112, step 4), 2026-10-12.
- Scope: `scrub_paths`, `_is_link` and `_remove_without_following` (`src/image_correction/vast_host.py:3756-3826`), plus the test delta in `tests/unit/test_vast_host_remote.py`.
- **Verdict: ACCEPT.** F1, F2, F3 and F6 are fixed as a class, and no probe or mutant found a wrong deletion. Three new findings are P3 and nonblocking.

## Current status / done / next / do not repeat

- **Current status:** re-review complete, ACCEPT. The scratch tree is deleted.
- **Already done:** focused tests, 3 mutants on the new lines, and 25 probes of the delta. Windows probes used real junctions on a scratch copy.
- **Next agent:** optionally handle N1-N3 as hardening, recorded as residuals (none blocks).
- **Do not repeat:** round-1 lexical probes, or round-2 normalisation, `.secrets` and no-op probes (tables below).

## Checks run

- Import origin: `D:\...\r3-scrubrev\src\image_correction\__init__.py`.
- Focused tests: `test_slot.py -- .venv/Scripts/python.exe -B -m pytest tests/unit/test_vast_host_remote.py -q -n 2 -p no:cacheprovider -o pythonpath=<wt>/src --basetemp=<wt>/.tmp/scrubrev2/bt0 -rs`. Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_*` unset, `TEMP`/`TMP` under `.tmp/scrubrev2`.
  - Result: **170 passed, 0 skipped**. The link tests now run on Windows, because `_dir_link` falls back to a junction.
- Probes and mutants ran on a scratch copy (`.tmp/scrubrev2/copy/src`) with Python 3.12.10.
  - `Path.is_junction` is new in 3.12. The pin `requires-python = ">=3.12,<3.13"` (`pyproject.toml:10`), CI 3.12 and the Vast bootstrap 3.12 all cover it.
- Ruff and mypy: `not_run`. The reviewer reruns them only on concrete suspicion (decision 111), and no finding concerns lint or types.

| Mutant (new lines) | Result |
|---|---|
| Baseline, `-k test_scr_scrub` | 36 passed |
| M1: drop `or ":" in part` (3772) | killed (3 cases of `refuses_drive_and_stream_parts`) |
| M2: `range(1, ...)` -> `range(2, ...)`, so the scrub root is not checked (3776) | killed (`root_that_is_a_link_is_never_followed[runs/.tmp]`) |
| M3: `_is_link(path)` -> `path.is_symlink()` in `_remove_without_following` (junctions followed) | killed (5 tests, including `does_not_follow_links_out_of_the_roots`) |

## Round-1 findings

| Finding | Status | Evidence |
|---|---|---|
| F1: drive-relative or stream part | **fixed (class)** | Any part containing `:` is refused (3772), and the target is built with `base.joinpath(*parts)` after validation. Tests: `runs/C:w.bin`, `runs/x:stream`, `runs/a/C:`, `C:runs`. M1 is killed. |
| F2: scrub root or `.secrets` as an in-root link | **fixed (class)** | Every lexical prefix from depth 1 (the scrub root) to the parent of the target is `_is_link`-checked (3776-3778). `.secrets` is checked whenever secrets are named (3783-3785). A junction or symlink at `runs`, `.tmp` or `.secrets` is refused. A scrub root named alone is unlinked itself (test). M2 is killed. Gemini's P0 is the same class. |
| F3: junctions not treated as links | **fixed (class)** | `_is_link` = `is_symlink() or is_junction()` is used at the last segment, at each recursion child, and at secret names. The `os.walk` call is replaced with a `scandir` recursion that checks every child before descending into it. Probe: a secret name that is a junction to `models` removes only the link. M3 is killed. |
| F4: Windows test gap (P3) | **fixed** | Junction-backed `_dir_link`; 0 skips. |
| F5: TOCTOU (P3) | residual, unchanged | The window is now slightly wider, because all validation runs first. It still does not matter on the single-tenant Vast host that is destroyed after use. |
| F6: validation interleaved with deletion (P3) | **fixed** | All paths, secret names and the `.secrets` link check run before the first removal. Test: `validates_every_request_before_deleting_anything`. |

## Regression checks on the changed lines

| Item | Result |
|---|---|
| `rmdir` fallback (3808-3813) | Safe. It runs only on `nt` and only for a path `_is_link` already reported. `RemoveDirectoryW` on a link or junction removes the link, not its target. On POSIX the error is re-raised. A file symlink whose `unlink` fails would raise a chained `NotADirectoryError`; nothing is deleted wrongly. |
| `scandir` recursion: links | Every child goes through `_is_link` first. A nested junction (`.tmp/sub/deep-link`) is removed, its target is kept (test), and counts are `{"removed_files": 3, "removed_dirs": 2}` (test). |
| `scandir` recursion: depth | A 1050-deep tree raises `RecursionError`. Nothing was deleted outside scope, and in the probe nothing at all. See **N2**. |
| `scandir` recursion: error mid-tree | A read-only file under Windows raises `PermissionError`, and the partial removal stays in scope. Behaviour is unchanged from the `os.walk` version (N3). |
| `.secrets` is a file | No-op, `{0, 0}` (probe). |
| `.secrets` contains a junction as a secret name | The link alone is removed (probe). |
| Missing tree, missing nested parent, missing secret | No-op, `{0, 0}` (probe). |
| CLI | `main(["scrub", ..., "--path", ".tmp", "--path", "runs"])` returns 0 and prints `{"removed_dirs": 3, "removed_files": 1}`, which matches the fixture. The keys are unchanged. |

## Win32 normalisation siblings (new class probed)

Win32 trims trailing dots and spaces from the last path segment (`GetFullPathNameW`).

| Input | `abspath` | `scrub_paths` result |
|---|---|---|
| `runs/.. `, `runs/. `, `runs/...`, `runs/.. .`, `runs/ ..` | `...\runs\` (the scrub root itself, never its parent) | `FileNotFoundError` (WinError 3) from `scandir`, before any deletion |
| `runs/x/.. `, `runs/x/. ` | `...\runs\x\` | same `FileNotFoundError`, nothing deleted |
| `.tmp/.. ` | `...\.tmp\` | same |
| `runs/.. /x` (middle segment) | kept literally | no-op |
| `runs/x.` | `...\runs\x` | removes `runs/x`, which is in scope |

In every probe the sentinel above the project root, `models/w.bin` and the project root survived.

## New findings (all P3, nonblocking)

### N1. Last segments with a trailing dot or space escape the exception contract on Windows

- **Location:** `vast_host.py:3768-3774` validation and `3819` `scandir`.
- **Input:** `--path "runs/.. "` (also `runs/...` and `runs/x/. `).
- **Observed:** `exists()` is True for the normalised directory, then `scandir` on the literal path raises `FileNotFoundError`. The CLI prints a traceback and exits 1, not the safe one-line `VastHostError` with exit 2. `runs/x.` silently aliases `runs/x`.
- **Expected:** a `VastHostError` refusal.
- **Impact:** no wrong deletion. Normalisation never climbs above the segment's own parent, and the failure comes before any removal. Linux is unaffected.
- **Fix:** also refuse any part where `part != part.rstrip(". ")`.
- **Bug class:** platform path normalisation, a sibling of F1.

### N2. Recursion depth is a regression from the iterative `os.walk`

- **Location:** `_remove_without_following` (3819-3822).
- **Observed:** a tree deeper than about 990 levels raises `RecursionError` with a traceback, and the scrub is incomplete.
- **Impact:** no wrong deletion. Run trees are not that deep, and destroying the host is the real guarantee.
- **Fix:** an explicit stack, or convert `RecursionError` and `OSError` into `VastHostError`.

### N3. An `OSError` mid-tree loses the counts and the safe error line

- This is pre-existing (round-1 code behaved the same) and recorded as a residual.

## Coverage

| Dimension | Result |
|---|---|
| F1/F2/F3/F6 classes and siblings | fixed |
| Win32 trailing dot/space normalisation | N1 (P3, fail-closed by accident; no deletion) |
| `rmdir` fallback, recursion links, counts | clean |
| Depth and errors mid-tree | N2, N3 (P3) |
| `.secrets` file, directory, link, junction-named secret | clean |
| Missing-tree no-op | clean |
| CLI output | clean |
| Python version for `is_junction` | clean (3.12 pinned) |
| Tests | 170 passed, 0 skipped; 3 of 3 mutants killed |
| Configuration impact | none (no setting added; `SCRUB_ROOTS` stays `safety-bound`) |
| Secrets and lifecycle | no real `.secrets` touched; no process left; scratch deleted |

## not_run

- Linux symlink execution: no Linux host was available. The Windows runs used junctions; the symlink branch was reasoned, and Ubuntu CI is the canonical check.
- Ruff and mypy: see above.
- `--hypothesis-profile=explore`: `scrub_paths` has no property test.
