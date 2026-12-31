> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 Vast scrub fix review (commit `b602535e`)

- Reviewer: `opus-scrubrev` (`opus-qa-high`), Claude Opus 5.5, effort high. Single pass (decision 112), 2026-10-12.
- Scope: `scrub_paths` in `src/image_correction/vast_host.py:3756-3809` and its tests in `tests/unit/test_vast_host_remote.py`. Requirements R-198, R-212; CLAUDE.md section 6.
- **Verdict: RETURN.** Probes reproduced three wrong-deletion classes. One of them (F1) is a Windows regression that this commit introduced.

## Current status / done / next / do not repeat

- **Current status:** review complete. Verdict RETURN with 3 blocking findings (P2) and 3 nonblocking ones (P3).
- **Already done:** focused tests, 3 mutants and 24 path probes. The probes used real directory junctions on a scratch copy. Scratch files are deleted.
- **Next agent:** fix F1-F3 as one class (link or drive escape on the delete path). Add the junction-based tests from F4. The re-review covers only that delta.
- **Do not repeat:** the lexical sibling probes. All of them failed closed or stayed in scope (table below).

## Checks run

- Import origin: `D:\...\r3-scrubrev\src\image_correction\__init__.py`.
- Focused tests: `test_slot.py -- .venv/Scripts/python.exe -B -m pytest tests/unit/test_vast_host_remote.py -q -n 2 -p no:cacheprovider -o pythonpath=<wt>/src --basetemp=<wt>/.tmp/scrubrev/bt0 -rs`. Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_*` unset, `TEMP`/`TMP` under `.tmp/scrubrev`.
  - Result: **158 passed, 2 skipped**. The two skips are the symlink tests at lines 507 and 524 ("symbolic links are not available here"; `os.symlink` gives WinError 1314 on this host).
- Probes ran on a scratch copy (`.tmp/scrubrev/copy/src`) with Python 3.12.10.
  - Windows junctions were created with `cmd /c mklink /J`, inside the scratch tree only.
  - The drive-relative probe (F) patched `Path.exists`, `Path.is_file` and `Path.unlink` to record the call instead of deleting, so nothing outside the project was touched.
- Mutants: scratch copy, `-k test_scr_scrub`. Baseline on the copy: 24 passed, 2 skipped.

| Mutant (new lines) | Result on Windows | Linux CI (reasoned) |
|---|---|---|
| M1: drop `or ".." in parts` (3766) | killed (2 failures: `refuses_parent_segments...[False/True]`) | killed |
| M2: containment check -> `if False:` (3774) | **survived** (only killer is the symlink test, which skips) | killed by `test_scr_scrub_refuses_a_file_behind_a_link_out_of_the_root` |
| M3: `len(parts) > 1` -> `> 2` (3771); `runs/x` becomes `<root>/x` | **survived** | killed by the same test (`runs/link` is no longer removed) |

Ruff and mypy: `not_run`. The reviewer reruns them only on concrete suspicion (decision 111), and none of the findings below is a lint or type issue.

## Probe results

| Input / layout | Observed | Fail-closed? |
|---|---|---|
| `.`, `''`, `RUNS/x`, `.TMP`, `C:x`, `//server/share`, `\\?\C:\x`, `runs/..`, `runs/../models` | `VastHostError` "scrub is limited" | yes (case variants are refused, not matched) |
| `runs/`, `runs/./x`, `runs//x`, `runs\x`, `runs/x/`, `./runs/x` | removes only `runs` or `runs/x` (lexical normalisation by `PurePosixPath`) | yes, stays in scope |
| D: middle-segment junction `runs/j -> models`, scrub `runs/j/w.bin` | "resolves outside its scrub root" | yes |
| **A**: last segment is a junction, `runs/j -> models`, scrub `runs/j` | `models/w.bin` deleted, and `models/` itself removed | **no** (F3) |
| **B1**: scrub root is a junction, `runs -> models`, scrub `runs/w.bin` | `models/w.bin` deleted | **no** (F2) |
| **B2**: scrub root is a junction, `runs -> models`, scrub `runs` | `models/` content deleted | **no** (F3; on Linux a symlinked `runs` is unlinked) |
| **C**: nested junction `runs/sub/j -> models`, scrub `runs` | `models/w.bin` deleted by `os.walk` | **no** (F3) |
| **E**: `.secrets` is a junction to `models`, `--secret w.bin` | `models/w.bin` deleted | **no** (F2) |
| **F**: `runs/C:scrubrev_probe_w.bin` (root on `D:`) | `unlink()` called on `C:scrubrev_probe_w.bin` (a file on another drive, outside the project) | **no** (F1) |
| G: last segment is a link to a file or a directory (Linux) | not runnable here (WinError 1314). Reasoned: `is_symlink()` is checked first, so the link itself is unlinked | yes (reasoned) |

## Findings

### F1. P2 (blocking: wrong deletion; regression in this commit). Drive-relative last segment escapes the project on Windows

- **Location:** `src/image_correction/vast_host.py:3778` (`target = parent / parts[-1]`).
- **Input:** `scrub_paths(root_on_D, ["runs/C:w.bin"], [])`.
- **Observed:** `Path("D:/proj/runs") / "C:w.bin"` is `C:w.bin`, a path relative to the current directory of drive C:. It is unlinked when it exists (probe F).
  - The old code joined `base / PurePosixPath(*parts)` and gave `D:\proj\runs\C:w.bin`, which stays inside the root.
  - On Linux the join gives `/root/runs/C:w.bin`, which is harmless.
- **Expected:** refusal.
- **Impact:** a file on another drive is deleted on Windows hosts. The Vast host (Linux) and the real caller (`vast_remote_session.py:1699`, which passes only `.tmp` and `runs`) are unaffected.
- **Fix:** refuse any part with a drive or a `:`. For example, `PureWindowsPath(part).drive or ":" in part` raises. Alternatively, build the target with `base.joinpath(PurePosixPath(*parts))`.
- **Bug class:** platform path-join semantics (protocol/platform).
- **Siblings probed:** `C:x` and `\\?\C:\x` as the first part (refused), and a UNC path (collapses to plain parts).

### F2. P2 (blocking: wrong deletion, platform-neutral including Linux). A link at the scrub root or at `.secrets` redirects deletion into another in-root directory

- **Location:** `vast_host.py:3772-3775` and `3801-3806`.
- **Input:** `runs -> models` (a Linux symlink, or the Windows junction in probe B1), then scrub `runs/w.bin`. Or `.secrets -> models` (probe E), then `--secret w.bin`.
- **Observed:** `models/w.bin` is deleted.
  - `scrub_root` and `parent` both resolve to `<root>/models`, so `parent == scrub_root` passes.
  - `resolve_in_root` only checks containment in the project root, and `models/` is inside the root.
- **Expected:** refusal. The scrub roots and `.secrets` must be real directories at their lexical place.
- **Impact:** deletes from `models/`, `.venv/`, or `runs/` evidence (for example `.tmp -> runs`), which violates CLAUDE.md section 6.
  - It needs an operator-made in-root link, so the trigger is unlikely. Links that leave the project already fail closed.
- **Fix:** require resolved == lexical for the scrub root, for every middle segment and for `.secrets`:
  - `resolve_in_root(root, "/".join(parts[:-1])) == base.joinpath(*parts[:-1])`
  - `resolve_in_root(root, ".secrets") == base / ".secrets"`

  `PureWindowsPath` equality is case-insensitive, so a case-only difference on Windows still passes. This also subsumes the current `is_relative_to(scrub_root)` check.
- **Bug class:** identity/binding (the resolved base is compared against itself instead of against the lexical root).
- **Siblings probed:** a middle-segment link (refused), and links leaving the root (refused by `resolve_in_root`).

### F3. P2 (blocking: wrong deletion; Windows only). Junctions are not treated as links on the delete path

- **Location:**
  - `vast_host.py:3781`: `is_symlink()` is False for a junction.
  - `3785`: `resolve_in_root(root, "/".join(parts))` follows the last segment and checks only the project root.
  - `3787`: `os.walk(followlinks=False)` descends into junctions. Python 3.12 `os.py:401-414` excludes only `entry.is_symlink()`.
- **Inputs:** probes A, B2 and C above.
- **Observed:** `models/` contents are deleted. In probe A, `models/` itself is also removed by `resolved.rmdir()`.
- **Expected:** a junction is removed as a link (`os.rmdir` on the junction), and nothing under its target is touched.
- **Impact:** this contradicts the commit's stated invariant ("only the last component may be a link, removed without touching its target") on Windows, a supported platform (CLAUDE.md section 4).
  - The walk part is pre-existing, unchanged code, but it is the same class and on the same delete path.
- **Fix:**
  - Treat `is_symlink() or is_junction()` as a link at the last segment.
  - For a directory target, also require `resolve_in_root(...) == lexical target`, contained in the lexical scrub root.
  - Replace the walk with `shutil.rmtree`, or a top-down walk that prunes and removes links and junctions before descending. In 3.12, `shutil.rmtree` does not descend into junctions (`shutil.py:514`, `611`), and on Linux it is fd-based (`rmtree.avoids_symlink_attacks`, `shutil.py:785`).
- **Bug class:** platform link semantics.
- **Siblings probed:** a middle-segment junction (refused), and a junction at the scrub root (B1/B2).

### F4. P3. Windows has no test for the new containment lines

- M2 and M3 survive on Windows because the only killer is a symlink test that skips there.
- There is no positive test that a nested `runs/sub/x` removes only that file, and no junction test.
- **Fix:** add junction-based siblings of the link tests (`mklink /J` or `_winapi.CreateJunction`, skip elsewhere). Also add tests for F1-F3 and a positive nested-file test.

### F5. P3. TOCTOU between validation and unlink or walk

- A concurrent local writer could replace `runs/x` with a link after the checks.
- On a single-tenant Vast host that runs only the kit and is destroyed afterwards, no other actor can race. The scrub docstring already names destruction as the real guarantee (`vast_host.py:3813`).
- **Hardening:** `shutil.rmtree` (fd-based on Linux) closes most of the walk window.

### F6. P3. Validation is interleaved with deletion

- A later invalid `--path` or `--secret` raises after the earlier entries were already deleted. Deleting entries that were requested and valid is not a wrong deletion, but the batch does not fail closed.
- **Fix:** validate every entry, and resolve `.secrets`, before the first unlink.

## Coverage

| Dimension | Result |
|---|---|
| `..`, `.`, empty, trailing slash, `./`, `//`, mixed separators | clean |
| Drive, UNC and `\\?\` as the first part | clean (refused) |
| Drive-relative name as the last part | **F1** |
| Case variants of the root names | clean (refused; a case-insensitive filesystem resolves `runs` to `Runs` and equality is case-insensitive) |
| Scrub root or `.secrets` as an in-root link | **F2** |
| Middle-segment link or junction | clean (refused) |
| Last segment: link to a file or directory (Linux) | clean (reasoned; symlink tests skip here) |
| Last segment: junction (Windows) | **F3** |
| `os.walk` branch with nested links (Linux) / junctions (Windows) | clean (reasoned) / **F3** |
| Secret-name branch (pattern `^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`, line 3568) | name check clean; directory link **F2** |
| TOCTOU | F5 (P3; does not matter on the destroyed single-tenant host) |
| Batch atomicity | F6 (P3) |
| Tests and mutants | F4 (Windows gap); Linux CI kills M2 and M3 (reasoned) |
| Configuration impact | none, as the brief states; `SCRUB_ROOTS` is correctly classed `safety-bound` (line 3577) |
| Secrets and lifecycle | no secret read; no process started; scratch removed |
| Docs | not affected by this delta |

## not_run

- Linux symlink tests: no Linux host available, and this Windows host lacks the symlink privilege. They were reasoned, and the junction probes cover the shared `resolve()` path.
- Ruff and mypy: see above.
- `--hypothesis-profile=explore`: `scrub_paths` has no property test to run.
