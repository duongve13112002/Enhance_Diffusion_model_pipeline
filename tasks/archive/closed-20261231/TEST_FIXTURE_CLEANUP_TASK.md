> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Test fixture cleanup (2026-10-07)

- **Problem:** `tests/conftest.py` `project_tmp` and `tests/registry_authority_fixtures.py` `review_registry` created directories under `.tmp/tests/` and never removed them; 23,204 directories (about 5.5 GB) accumulated.
- **Implementer:** Gemini 3.8 Flash high via agy-runner (tier 1, easy/medium, not high-risk), attempts 1-2 (attempt 1 had an order-dependent xdist failure). PM applied the result, fixed ruff/flake8 findings (import order, `contextlib.suppress`, line length) and committed `9976786`.
- **Change:** `project_tmp` and `review_registry` register their directory for teardown cleanup on pass and failure; cleanup refuses paths outside `.tmp/tests`, never follows links or junctions, and restores write permission before deleting read-only files. `review_registry` returns a tuple subclass that also supports `with` and `.close()`.
- **Checks:** `tests/unit/test_fixture_cleanup.py` (7 tests) plus `tests/unit/test_reviewed_placement.py`: 38 passed with `-n 2` (PM rerun); no directory left in `.tmp/tests` afterwards; ruff, ruff format and flake8 clean (mypy covers `src/` only). Gemini also ran test_paths, test_local_first_model_paths, test_wp10_requalification_script and test_visual_composition -k test_qa4 (all passed).
- **Configuration impact:** none (test-only code; `.tmp/tests` is the existing test-only location).
- **not_run:** full suite (CI is the canonical full suite); mutants (review samples them); symlink cases needing elevation (junction cases ran).
- **Next:** one fresh cross-family review (Sol 6.1).

## Review 1 and PM triage (2026-10-07 21:00)

- Sol review FAIL (tasks/TEST_FIXTURE_CLEANUP_REVIEW_1_SOL.md), all reproduced: F1 P1 deletion not bound to the owned directory (redirected base, root junction, replacement race, optional-root fallback, shared root); F2 P2 permission restoration changes outside hard-link modes and breaks POSIX traversal; F3 P2 registry setup exceptions leak before cleanup registration; F4 P2 tracker removal by equality. The task record lacked Research evidence and Configuration audit tables.
- Ladder: Gemini used both tier-1 attempts; attempt 3 is tier 2, Sol 6.1 attempt 1. Invariant to design to (allowlist): cleanup deletes only a directory this process created directly under the real, non-redirected `<project_root>/.tmp/tests`, identified by its recorded (st_dev, st_ino), never follows or changes anything reached through a link, junction or shared inode, and never deletes the shared root.

## Tier 2 attempt 1: design and research

- **Scope/plan:** introduce a test-only allocation/ownership helper; keep `project_tmp`'s yielded Path and `review_registry`'s tuple/context/close interfaces. Bind directory identity immediately after exclusive creation, register before store setup, and clean on setup exceptions. Remove tracker lists by identity. Replace pathname recursion with anchored POSIX `rmtree` and a Windows no-replacement handle adapter (Windows `rmtree` is not attack-resistant). Add labelled F1-F4 regressions, sample every existing registry caller, run 3-10 focused mutants and changed-file lint; remove scratch. Intermediate records stay here (decisions 113/165).
- **Configuration impact:** None: only tests/helpers change; no `src`, schema, runtime profile, dependency, model/provider/device/resource setting changes. `.tmp/tests` remains the existing test-only boundary. Setup/deletion failure is visible as an exception/warning; unauthorized paths are refused.

### Research evidence (read before code)

| Question | Source/version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Recursive deletion and junction races | [CPython v3.12.10 shutil.py](https://raw.githubusercontent.com/python/cpython/v3.12.10/Lib/shutil.py), raw installed `Python312/Lib/shutil.py` and `os.py`; [3.12 docs](https://docs.python.org/3.12/library/shutil.html#shutil.rmtree) | Raw | POSIX fd traversal checks lstat/open/fstat; `dir_fd` and `onexc` supported. Windows skips static junction contents but `avoids_symlink_attacks=False`; no concurrent-replacement guarantee. Use pinned Windows directory handles and atomic unlink/rmdir instead of its unsafe walk. | source-verified |
| Identity, permissions and path resolution | [3.12 os docs](https://docs.python.org/3.12/library/os.html#os.lstat), [chmod](https://docs.python.org/3.12/library/os.html#os.chmod), [pathlib](https://docs.python.org/3.12/library/pathlib.html#pathlib.Path.resolve) | Raw | `lstat` examines links/junctions, identity is dev/ino; resolve follows redirects; chmod follows links by default, Windows only changes read-only, POSIX directory traversal needs execute. Retain lexical paths; reject reparse ancestors; no chmod of shared files. POSIX open/fstat/fchmod use anchored fds. | documented |
| Windows pin lifecycle | [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew), [CloseHandle](https://learn.microsoft.com/en-us/windows/win32/api/handleapi/nf-handleapi-closehandle), Win32 API | Raw | OPEN_EXISTING + BACKUP_SEMANTICS + OPEN_REPARSE_POINT opens the entry itself; omitting write/delete sharing blocks incompatible writes/renames. Validate after opening; close every handle in finally. | documented |
| Delete the pinned Windows directory | [SetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle), [FILE_DISPOSITION_INFO](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_disposition_info), Win32 API | Raw | DELETE access plus FileDispositionInfo (4), a one-byte BOOLEAN, marks the open object for deletion on CloseHandle. This avoids releasing its pin before deleting its name. | documented |
| Setup errors and finalization order | Installed pytest **9.1.1**, `.venv/Lib/site-packages/_pytest/fixtures.py`, `call_fixture_func`, `FixtureDef.finish` | Raw | Yield finalizer is added only after first next succeeds; finalizers pop LIFO and remaining finalizers run despite exceptions. Register ownership before setup and use explicit exception cleanup before yield. | source-verified |

### Verification details

Canonical environment: Python **3.12.10**, pytest **9.1.1**, pip **25.0.1**; user site disabled; `image_correction.__file__` verified under this worktree's `src`. Child pytest, normal-exit and mutant processes assert their selected source origins. No installs or canonical-environment writes.

```powershell
$python = 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe'
$worktree = (Get-Location).Path
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$worktree\src"
$env:TMP = "$worktree\.tmp\fixture-cleanup-sol\temp"
$env:TEMP = $env:TMP
$env:RUFF_CACHE_DIR = "$worktree\.tmp\fixture-cleanup-sol\ruff"
New-Item -ItemType Directory -Force -Path $env:TMP | Out-Null
& $python -m pytest tests/unit/test_fixture_cleanup.py tests/unit/test_reviewed_placement.py tests/unit/test_paths.py tests/unit/test_local_first_model_paths.py tests/unit/test_wp10_requalification_script.py tests/unit/test_visual_composition.py tests/unit/test_gemini_correction_route.py tests/unit/test_openai_images_correction_route.py -n 2 --basetemp=.tmp/fixture-cleanup-sol/final-affected -o cache_dir=.tmp/fixture-cleanup-sol/cache -q
& $python -m pytest tests/unit/test_fixture_cleanup.py -k 'symlink or ambiguous_root' -n 2 --basetemp=.tmp/fixture-cleanup-sol/final-skip-policy -o cache_dir=.tmp/fixture-cleanup-sol/cache -q
& $python -m pytest tests/unit/test_fixture_cleanup.py -k 'pin or readonly' -n 2 --basetemp=.tmp/fixture-cleanup-sol/named-constants -o cache_dir=.tmp/fixture-cleanup-sol/cache -q
& $python -m ruff check tests/conftest.py tests/fixture_cleanup.py tests/registry_authority_fixtures.py tests/unit/test_fixture_cleanup.py
& $python -m ruff format --check tests/conftest.py tests/fixture_cleanup.py tests/registry_authority_fixtures.py tests/unit/test_fixture_cleanup.py
& $python -m flake8 tests/conftest.py tests/fixture_cleanup.py tests/registry_authority_fixtures.py tests/unit/test_fixture_cleanup.py
git diff --check
```

Mutants ran serially in `.tmp/fixture-cleanup-sol/mutant`, with copied `src`, test helpers and the cleanup/support/visual test modules. Command for each row (the origin plugin asserts both `image_correction` and cleanup-helper paths under the copy):

```text
<canonical-python> -m pytest tests/unit/test_fixture_cleanup.py -p mutation_origin -k <selection> -n 0 -o pythonpath=<copy>/src -o cache_dir=<copy>/.tmp/cache --basetemp=<copy>/.tmp/<mutant> -q
```

| Mutant | Changed-line mutation | Focused `-k` selection | Result |
|---|---|---|---|
| M1 | Ownership helper: disable direct-child boundary | `no_pathname_or_shared_root` | killed |
| M2 | Ownership helper: accept reparse ancestors | `allocation_refuses_redirected` | killed |
| M3 corrected | Windows pin: remove `samestat(expected, current)` check | `pin_rechecks_identity` | killed |
| M4 | Windows repair: remove `st_nlink != 1` refusal | `readonly_hardlink` | killed |
| M5 | Windows repair: remove file chmod | `pass_and_readonly_tree` | killed |
| M6 | Registry: skip tracker registration, use atexit only | `registry_tracker_lifecycle` | killed |
| M7 | Registry: remove immediate setup-exception cleanup | `internal_setup_error` | killed |
| M8 | Tracker: change identity comparison to equality | `equal_empty_trackers` | killed |
| M9 | Windows removal: omit `_windows_delete_handle(handle)` | `pass_and_readonly_tree` | killed |

All nine valid kills were inspected regression failures, not collection/import errors. Initial M3 evidence was discarded because the newly expanded race probe had not passed baseline; the corrected completed-replacement probe passed baseline and killed M3. Unchanged mutants were not replayed after the Windows deletion delta; M3 and the new M9 cover that delta.

## Tier 2 attempt 1 handoff (2026-10-08)

**Result:** F1-F4 fixed at class level; READY for independent review in Windows CPU scope. New `tests/fixture_cleanup.py` records exclusive allocation/ancestor identities, refuses redirected or replaced storage and the shared root, anchors POSIX deletion to fds, and pins Windows traversal/deletion. Registry ownership precedes store setup; setup exceptions clean immediately. Trackers remove by identity; manually driven generators close in `finally`. Existing Path, tuple indexing/unpacking, context and close callers pass.

| Checks | Result |
|---|---|
| Eight affected modules, `-n 2` | **158 passed, 8 skipped** (46.00 s) |
| Cleanup regressions, `-n 2` | **37 passed, 7 skipped**; Windows junction cases executed |
| Final skip-policy / named-constant deltas | **2 passed, 7 skipped** / **4 passed** |
| Real child pytest / normal-exit fallback | Expected **1 failed, 1 passed, 2 setup errors**, all synthetic directories removed / passed |
| Focused copied-source mutants, `-n 0` | **9/9 killed**; source origins asserted |
| Ruff / format check / Flake8 / diff check | passed |
| Scratch | **15,919,876 file bytes**, 726 files and 262 directories removed; `.tmp/tests` empty; pre-existing `.tmp/pt` preserved |

### Research evidence

| Source/version | Read | Finding / class |
|---|---|---|
| [CPython 3.12.10 source](https://raw.githubusercontent.com/python/cpython/v3.12.10/Lib/shutil.py); [3.12 os](https://docs.python.org/3.12/library/os.html#os.lstat), [chmod](https://docs.python.org/3.12/library/os.html#os.chmod), [pathlib](https://docs.python.org/3.12/library/pathlib.html#pathlib.Path.resolve) | Raw | POSIX fd-safe `rmtree`; Windows walk is not race-safe; lstat preserves entry identity, resolve/chmod can follow links. Source-verified/documented; native POSIX execution not_run. |
| [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew), [SetFileInformationByHandle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle), Win32 | Raw | Non-following pins deny incompatible replacement; disposition deletes the pinned object. Documented plus Windows experiments. |
| Installed pytest 9.1.1 `_pytest/fixtures.py` | Raw | Yield cleanup is registered after successful first next; finalizers run LIFO. Source-verified; real failure/setup-error probe confirmed cleanup. |

### Configuration audit

Configuration impact: **none**; this diff changes tests only, with no runtime schema/profile/dependency changes. Full API research and commands are above.

| Changed value/behavior | Config path; validation | Example/profile | Override/failure evidence | Literal class |
|---|---|---|---|---|
| Existing `.tmp/tests` ownership boundary | N/A; direct child, recorded dev/ino and ancestor identities | N/A | F1 root/base redirects, ordinary replacements, shared/nested/outside/fallback paths, generated paths, case aliases | safety-bound |
| Link/junction and pinned deletion | N/A; lstat/reparse refusal, fd/handle binding | N/A | F1 race, pin identity/rename/release, descendant links; M2/M3/M9 | safety-bound |
| Win32 flags, disposition and filesystem tokens/errors | N/A; named documented API constants | N/A | Native junction, handle and read-only tests | protocol-bound |
| Permission repair | N/A; pinned regular file with nlink=1; POSIX fd directory mode preserves bits and owner traversal | N/A | F2 ordinary read-only tree and outside hard-link mode; M4/M5 | safety-bound |
| Registration, exception cleanup, tracker identity, tuple lifecycle | N/A; allocation before setup, callback identity, finally/close | N/A | Four F3 stages, real pytest failure/setup errors, F4 nested empty lists, atexit; M6-M8 | test-only |
| Fixture names/digests, synthetic store values/payloads, child deadlines (30/60 s), 30 property examples, worker selections | N/A; labelled bounded synthetic tests | N/A | Tracked regressions and caller suite | test-only |

**Sibling sweep:** F1 covers project-root/.tmp/tests redirects at allocation and deletion, ordinary directory replacement, root junctions/symlinks, descendant links, completed or blocked replacement, unauthorized/shared/nested roots, omitted-root fallback and generated pathnames. F2 covers read-only files/directories, file/directory links and shared hard-link modes. F3 covers store/create_job/add_artifact/resolve failures, pass/failure/outer setup error and atexit. F4 covers equal nested trackers, callback ownership and generator closure. All four existing registry caller modules ran. Self-review checked ownership, platform APIs, lifecycle, failure paths, security, configuration/literals, tests and diff scope.

**not_run / limits:** Native POSIX, full suite/CI, GPU/cloud/quality/performance and independent review are not_run. Seven cleanup symlink cases skip only for Windows privilege error 1314; junctions run. Windows read-only shared inodes, lost ownership, unsupported fd platforms and other OS deletion failures warn/refuse rather than mutate outside data. Abrupt process termination is outside atexit's guarantee. Recursive PowerShell scratch removal was policy-rejected; containment-checked, no-link per-entry removal succeeded. No `.secrets`, model, provider or runtime changes; no commit/push.

- **Current status:** REVIEWING; five changed/new files on `test-fixture-cleanup-20261007`, base HEAD `28df11b`; changes remain uncommitted as instructed.
- **What was already done:** Implementation, regressions, affected callers, nine valid mutants, lint, self-review and scratch cleanup.
- **What the next agent must do:** Review this delta; PM runs native POSIX/CI and integrates after acceptance.
- **What must not be repeated:** Tier-1 instance fixes, invalid initial M3 evidence, unchanged mutation replays, full-suite worktree runs, credential inspection or sandbox Git commits.

## Review round 2 and PM triage (2026-10-08 01:40, PM decision pending user review)

- Gemini READY ([REVIEW_2_GEMINI](TEST_FIXTURE_CLEANUP_REVIEW_2_GEMINI.md)); Sol FAIL ([REVIEW_2_SOL](TEST_FIXTURE_CLEANUP_REVIEW_2_SOL.md)) with two P1 findings of one class (check-then-use identity on a pathname):
  - R2-F1: a directory renamed into place between exclusive `mkdir()` and identity capture is adopted and later deleted (reproduced on Windows with a monkeypatched `mkdir`).
  - R2-F2: on POSIX, a replacement between the final `lstat` and `rmdir(name, dir_fd=...)` is removed (reasoned; Windows model of the POSIX flow; native POSIX `not_run`).
- Sol's other evidence: 37 passed, 7 skipped (symlink privilege), 3/3 reviewer mutants killed; F1-F4 of review 1 confirmed fixed against every non-concurrent form (pre-existing, redirected, junction, shared, nested, completed replacement).
- Process deviation: the Sol reviewer made two documentation web calls despite the no-network instruction and disclosed them; no project data was sent.
- **PM analysis.** Both findings need another process to rename entries inside `<project_root>/.tmp/tests` within a sub-millisecond window during a test session. No project process does that; an actor with that write access can delete the data directly. The same pathname-based teardown exists in CPython `tempfile.TemporaryDirectory.cleanup` and pytest `tmp_path` retention cleanup. Closing the class fully needs an atomic identity-bound create-and-remove primitive that neither platform offers through the standard library; the reviewer's own minimal fix is to refuse automatic deletion where it is missing, which restores the 5.5 GB leak this task fixes. This is the second review round of this chain (decision 130: the PM decides).
- **PM decision pending user review:** accept in Windows CPU scope with a stated threat model. The cleanup guarantees cover accidental and configuration hazards (pre-existing, redirected, linked, shared, nested, completed-replacement trees). Concurrent adversarial same-user renames inside `.tmp/tests` during a run are out of scope and recorded as residual R2-F1/R2-F2. At integration the PM adds that threat-model sentence to the `tests/fixture_cleanup.py` module docstring. The alternative is a redesign attempt (tier 2 attempt 2) that refuses automatic deletion without atomic binding and accepts the leak. The branch stays held for the R3 batch merge either way, so the user's choice on return costs nothing to apply.
