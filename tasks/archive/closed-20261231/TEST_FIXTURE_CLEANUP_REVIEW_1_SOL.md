> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿Found **four blocking bug classes** in `450e2b3..46334f3`. Tracked files remain unchanged.

1. **P1 — Cleanup does not bind deletion to the owned directory.**  
   [tests/conftest.py:271](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/fixture-cleanup/tests/conftest.py:271), also lines 228–244 and 288–295. **Reproduced on Windows.**

   Scratch-only sibling sweep:

   | Steps/input | Observed | Expected |
   |---|---|---|
   | Junction synthetic `.tmp/tests` to an outside directory; clean its `victim` child | Outside victim deleted | Refuse redirected base |
   | Make the fixture root a junction to a sibling fixture directory | Sibling deleted; dangling junction remains | Remove only the junction |
   | Replace a child directory with a junction between link inspection and `is_dir()` | Outside sentinel deleted | Never traverse replacement |
   | Omit `project_root`; clean `.tmp/unrelated/tests/victim` | Victim deleted | Require exact authorized `.tmp/tests` containment |
   | Omit `project_root`; clean `.tmp/tests` itself | Shared root deleted | Refuse shared root |

   **Root cause:** resolving the deletion target loses link identity; resolving the authorized base accepts redirected storage. Recursive pathname operations remain vulnerable to replacement, and the optional-root fallback checks unrelated component names.

   **Minimal fix:** require a trusted root, bind the allocated directory’s identity, reject redirected ancestors, inspect links before resolution, and use deletion operations that cannot follow replacements. Delete root links themselves. Remove the component-membership fallback. Merely adding another `resolve()` check does not close the race.

2. **P2 — Permission restoration modifies outside files and breaks POSIX traversal.**  
   [tests/conftest.py:221](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/fixture-cleanup/tests/conftest.py:221), called before link detection at line 227.

   **Reproduced:** create a read-only scratch file outside `.tmp/tests`, hard-link it inside the fixture, then clean the fixture. The outside file survives, but its mode changes from `0444` to `0666`.

   **Reasoned POSIX sibling:** every directory is changed to `0600`. An unprivileged process then lacks directory traversal permission; child inspection/removal fails, the exception is suppressed, and cleanup leaves the nonempty tree behind. File and directory symlinks also expose their targets to the preceding `chmod`, whose default follows links. These semantics are documented in [Python’s chmod API](https://docs.python.org/3.12/library/os.html#os.chmod).

   **Expected:** outside permissions remain unchanged; ordinary nonempty POSIX fixture directories are removed.

   **Minimal fix:** classify links before changing permissions, preserve existing mode bits, ensure owner traversal permission on directories, and avoid changing shared hard-link inodes. Refuse safely where deleting a read-only shared inode would require modifying an outside alias.

3. **P2 — Registry setup exceptions bypass cleanup registration.**  
   [tests/registry_authority_fixtures.py:242](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/fixture-cleanup/tests/registry_authority_fixtures.py:242). **Reproduced.**

   Inject `RuntimeError` independently into store initialization after directory creation, `create_job`, `add_artifact`, and `resolve_review_bundle`; then finish the active teardown tracker. **Every case leaves one registry directory.** Neither tracker nor `atexit` registration has been reached.

   A real two-worker pytest probe confirmed the distinction: successful allocation cleaned up after pass, test failure, and an outer fixture setup error; an internal registry setup failure leaked.

   **Expected:** every allocation is covered even when setup raises.

   **Minimal fix:** establish cleanup ownership before constructing/populating the store, with exception cleanup covering every subsequent setup operation.

4. **P2 — Tracker removal uses equality instead of identity.**  
   [tests/conftest.py:203](/D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/fixture-cleanup/tests/conftest.py:203). **Reproduced.**

   Start outer and inner tracker generators while both callback lists are empty; finish the inner tracker; register a callback; finish the outer tracker.

   **Observed:** the inner teardown removes the equal outer list. The callback attaches to the remaining inner list, never runs, and one stale stack remains.

   **Expected:** each tracker removes only its own list and executes its callbacks.

   **Why it matters:** the new tests manually nest trackers. An early failure before registration can corrupt cleanup ownership and affect later tests.

   **Minimal fix:** remove by object identity, or assert identity and pop the stack top. Close manually driven generators in `finally`.

Verification used canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, and project-local temp/cache paths. No `.secrets` access occurred.

| Coverage dimension | Evidence/result |
|---|---|
| New file and caller sample | **68 passed, 1 skipped**, `-n 2`: cleanup, reviewed placement, paths, local-first paths, WP10 |
| Reversed order and remaining registry callers | **10 passed**, `-n 2`: cleanup file plus visual, Gemini and OpenAI route samples |
| All existing `review_registry` callers | Grepped all `tests`, `src`, `scripts`; four existing call sites use `[1]` or unpacking. Tuple subclass remains compatible |
| Conftest imports/registration | Instrumented controller/workers: one conftest plugin and one active tracker per test. Imported fixture aliases do not cause duplicate execution |
| Pass, failure, setup error | Real pytest lifecycle probe: expected **2 passed, 1 deliberate failure, 1 deliberate setup error**; successful allocations removed |
| Internal setup failures | Four stages reproduced leaks: finding 3 |
| Junctions, ownership and replacement | Reproduced finding 1 |
| `..`, root equality, Windows case | Escape refused; shared root refused when root supplied; case alias cleaned correctly |
| Drive/platform semantics | Windows/POSIX path-flavour probes checked case and foreign-drive containment; native POSIX execution `not_run` |
| Read-only handling | Windows ordinary files pass; outside hard-link permissions fail. POSIX failure reasoned |
| Symlinks | Native file-symlink creation unavailable; skipped. POSIX link behavior source-backed |
| `atexit` | Normal-exit fallback removed its directory. Abrupt exits remain outside its guarantee, per [Python documentation](https://docs.python.org/3.12/library/atexit.html) |
| Mutation sample | Exactly three mutants: containment bypass, link traversal, permission restoration removal. **All killed by regression failures** |
| Security/evidence scope | Test-only diff; no runtime, model, provider, credential or evidence-file changes |
| Documentation | Task record lacks required research-evidence/audit tables; its unconditional cleanup-safety claim contradicts findings |

The main affected-test command was:

```text
<canonical-python> -m pytest tests/unit/test_fixture_cleanup.py tests/unit/test_reviewed_placement.py tests/unit/test_paths.py tests/unit/test_local_first_model_paths.py tests/unit/test_wp10_requalification_script.py -n 2 --basetemp=<worktree>/.tmp/sol-fixture-review/baseline -o cache_dir=<worktree>/.tmp/sol-fixture-review/cache -q
```

Configuration impact is test-only; no runtime settings or profiles changed.

| Changed value/behavior | Validation and test | Profile | Literal class |
|---|---|---|---|
| `.tmp/tests` deletion boundary | Ordinary refusal passes; redirected-root/fallback probes fail | N/A | Safety-bound intent; defective implementation |
| Link/junction deletion | Static junction tests pass; root/replacement probes fail | N/A | Safety-bound intent; defective implementation |
| Permission restoration | Windows read-only tests pass; hard-link/POSIX findings | N/A | Defect |
| Per-test callback ownership | Worker instrumentation passes; nested-empty probe fails | N/A | Test-only |
| Registry registration timing | Four setup-failure probes fail | N/A | Test-only |
| Tuple close/context and exit fallback | Existing callers, close/context tests, normal-exit probe pass | N/A | Test-only |

Research used Python 3.12 documentation for [resolution](https://docs.python.org/3.12/library/pathlib.html#pathlib.Path.resolve), chmod and `atexit`, plus raw installed pytest **9.1.1** source for conftest registration and fixture-name deduplication.

Scratch and the deliberately leaked registry directory were removed: **27,618,170 file bytes reclaimed**, `.tmp/tests` empty, Git status clean. Reviewed branch: `test-fixture-cleanup-20261007`, HEAD `46334f3`. No commit or push performed.

VERDICT: FAIL

Codex session ID: 01a1169a-06d7-7363-a050-fb715faa90d8
Resume in Codex: codex resume 01a1169a-06d7-7363-a050-fb715faa90d8

