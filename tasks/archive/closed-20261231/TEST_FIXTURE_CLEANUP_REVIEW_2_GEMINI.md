> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Cross-Family Review Report: Test Fixture Teardown Cleanup

**Reviewer Model:** Gemini 3.8 Flash (High)  
**Task:** Test Fixture Cleanup (Tier 2 Attempt 1, commit range `28df11b..d5c7f71`)  
**Domain:** Test-only destructive directory deletion at pytest teardown  
**Target Codebase Worktree:** [`review-fixture-a1-g`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g)  
**Primary Artifacts Inspected:**
- [`TASK_AND_REPORT.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/TASK_AND_REPORT.md)
- [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/diff.patch)
- [`files/tests__conftest.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__conftest.py)
- [`files/tests__fixture_cleanup.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py)
- [`files/tests__registry_authority_fixtures.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__registry_authority_fixtures.py)
- [`files/tests__unit__test_fixture_cleanup.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__unit__test_fixture_cleanup.py)
- [`files/tasks__TEST_FIXTURE_CLEANUP_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tasks__TEST_FIXTURE_CLEANUP_TASK.md)

---

## 1. Executive Summary & Review Scope

The change replaces an ad-hoc recursive path deletion routine in test fixtures with an allowlist-based ownership system centered around [`OwnedFixtureDirectory`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L164-L188). In earlier Tier 1 iterations, four primary defects were triaged from Review 1 (Sol 6.1):
- **F1 (P1):** Unanchored path recursion permitting deletion of outside targets via redirected bases, directory junctions, replacement races, fallback paths, or the shared root `.tmp/tests`.
- **F2 (P2):** Indiscriminate `chmod` during cleanup mutating outside files linked via hard links and breaking POSIX directory permissions.
- **F3 (P2):** Registration of directory cleanup occurring after store setup, leaking directories when setup failed.
- **F4 (P2):** Tracker teardown callback removal operating by list equality rather than object identity, causing premature unregistration of outer fixtures in nested setups.

This review verifies the Tier 2 Attempt 1 implementation across all required bug classes, platform constraints (Windows NT and POSIX), handle lifecycles, and caller contract requirements.

---

## 2. Verification by Bug Class

### 2.1 Boundary & Escape Prevention
*Can cleanup delete or modify anything outside the owned directory under `.tmp/tests`?*

1. **Junctions and Symlinks:**
   - In [`_windows_remove`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L104-L133) ([`tests/fixture_cleanup.py:113-117`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L113-L117)), entries are evaluated with `child.lstat()`. Any reparse point or link detected via [`_redirected`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L26-L29) (`stat.S_ISLNK` or `stat.FILE_ATTRIBUTE_REPARSE_POINT`) branches to `os.rmdir(child)` (for directories/junctions) or `os.unlink(child)` (for file links). No permissions are modified on redirected entries, and traversal into the link target is strictly prevented.
   - On POSIX, [`_posix_restore_directories`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L148-L162) inspects `entry.stat(follow_symlinks=False)`; symlinks have `S_IFLNK` rather than `S_IFDIR`, avoiding entry into target directories. In [`OwnedFixtureDirectory._remove_posix`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L222-L247), `shutil.rmtree` is executed with `avoids_symlink_attacks=True` using directory file descriptors, ensuring links are unlinked without target traversal.
2. **Hard Links:**
   - On Windows, if `os.unlink(child)` encounters a `PermissionError` (indicating a read-only file), lines 399–405 pin `child`, verify `current.st_nlink == 1` and `stat.S_ISREG(current.st_mode)`. If `st_nlink != 1`, it immediately raises `ValueError("Refusing chmod of shared fixture inode: ...")`, preventing permission alterations on outside hard links.
   - On POSIX, unlinking does not require write permission on the file itself (only on the parent directory); regular files are never `chmod`ded, eliminating side-effects on shared inodes.
3. **Replaced or Renamed Directories:**
   - Before deletion, [`OwnedFixtureDirectory.cleanup`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L189-L220) checks:
     - All ancestors against their recorded `(st_dev, st_ino)` via `os.path.samestat`.
     - The target directory against its recorded `(st_dev, st_ino)` via `_directory_info`.
   - On Windows, `_windows_pin` holds directory handles denying write and delete sharing (`_FILE_SHARE_READ`) and re-validates `samestat(expected, current)` after acquisition.
   - On POSIX, directories are opened with `O_NOFOLLOW | O_DIRECTORY` and anchored by `dir_fd`s, validating `os.fstat(fd)` with `samestat`.
4. **Shared Root, Nested Roots, and Omitted Roots:**
   - In [`OwnedFixtureDirectory.create`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L173-L188), the name must be a single directory component (`Path(name).name == name` and `name not in {".", ".."}`).
   - In [`OwnedFixtureDirectory.cleanup`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L192-L194), `self.directory.parent != self.project_root / ".tmp" / "tests"` immediately raises `ValueError`, refusing nested paths or the shared root `.tmp/tests`.
   - In [`_safe_cleanup_fixture_dir`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L249-L263), invocations without a matching `ownership` instance warn and return without performing any deletion.
5. **Windows Case Aliases:**
   - `_safe_cleanup_fixture_dir` delegates to `ownership.cleanup()`, which uses the canonical `self.directory`. In Windows `pathlib`, equality comparisons for `PureWindowsPath` are case-insensitive, allowing legitimate case-alias lookups to resolve to the registered `(st_dev, st_ino)` record without arbitrary path deletion.

---

### 2.2 TOCTOU / Race Condition Defense
*Are checks and deletions race-free on both Windows and POSIX?*

1. **Windows:**
   - In [`_windows_pin`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L45-L88), `CreateFileW` opens the path with `_FILE_FLAG_BACKUP_SEMANTICS | _FILE_FLAG_OPEN_REPARSE_POINT` and sharing mode `_FILE_SHARE_READ` (no `FILE_SHARE_WRITE` or `FILE_SHARE_DELETE`).
   - If an entry was replaced prior to opening, `current = path.lstat()` detects the mismatch against `expected` (`samestat`) and raises `ValueError`.
   - While the handle is held, Windows NTFS denies concurrent renames or unlinks of the pinned directory.
   - For directory deletion, line 372 sets `FILE_DISPOSITION_INFO` directly on the open handle (`_windows_delete_handle`), ensuring the object deleted upon handle closure is identical to the one traversed.
2. **POSIX:**
   - Path resolution is anchored starting from root or parent file descriptors using `dir_fd` with `O_NOFOLLOW | O_DIRECTORY`.
   - `_remove_posix` opens `self.directory.name` via `base_fd`, then executes `shutil.rmtree(".", dir_fd=directory_fd, onexc=onexc)` where all file unlinks and sub-directory operations execute through descriptor anchors.
   - `onexc` handles `EINVAL` / `EBUSY` when `shutil.rmtree` attempts `rmdir(".")`, after which `os.rmdir(self.directory.name, dir_fd=base_fd)` cleanly removes the directory entry from the parent descriptor.

---

### 2.3 Registration & Setup Exception Safety
*Is ownership registered before store setup, and do setup exceptions clean up immediately?*

1. **Registration Timing:**
   - In [`tests/registry_authority_fixtures.py:195-212`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__registry_authority_fixtures.py#L195-L212), [`OwnedFixtureDirectory.create`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L173-L188) creates the directory, followed immediately by:
     ```python
     if not register_test_cleanup(owned.cleanup):
         atexit.register(owned.cleanup)
     ```
     This occurs before instantiating [`CorrectionJobStore`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__registry_authority_fixtures.py#L200-L210) or invoking `create_job`, `add_artifact`, or `resolve_review_bundle`.
2. **Setup Exception Handling:**
   - The entire store setup is enclosed in `try: ... except BaseException: owned.cleanup(); raise` ([lines 197–248](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__registry_authority_fixtures.py#L197-L248)).
   - Any failure during setup immediately triggers `owned.cleanup()`.
   - Subsequent teardown tracker execution invokes `owned.cleanup()` a second time; line 200 of `cleanup()` catches `FileNotFoundError` and returns cleanly (`# Repeated close/teardown is harmless`).
   - Covered comprehensively across all setup stages (`store`, `create_job`, `add_artifact`, `resolve_review_bundle`) in [`test_f3_registry_internal_setup_error_is_owned_before_setup`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__unit__test_fixture_cleanup.py#L115-L147).

---

### 2.4 Tracker Identity & Teardown Lifecycle
*Do teardown trackers remove by object identity?*

1. In [`tests/conftest.py:203-206`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__conftest.py#L203-L206):
   ```python
   for index, active in enumerate(_CURRENT_TEST_CLEANUPS):
       if active is cleanups:
           del _CURRENT_TEST_CLEANUPS[index]
           break
   ```
2. The comparison `active is cleanups` checks object identity (`is`), resolving F4 where `_CURRENT_TEST_CLEANUPS.remove(cleanups)` removed the first matching empty list `[]` by value equality.
3. Verified by [`test_f4_equal_empty_trackers_remove_only_their_own_identity`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__unit__test_fixture_cleanup.py#L149-L169).

---

### 2.5 Windows Handle Lifecycle & Leak Prevention
*Is every Windows handle closed on every execution path?*

1. In [`_windows_pin`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L45-L88):
   - `create` returns a handle; if `-1`, `ctypes.WinError` is raised immediately.
   - The acquisition is wrapped in `try: ... finally: if not close(handle): raise ctypes.WinError(...)`.
   - If `current = path.lstat()` fails or raises `ValueError`, the `finally` block executes and closes the handle.
2. In [`_windows_remove`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L104-L133):
   - Evaluated within `with _windows_pin(...) as handle, os.scandir(path) as entries:`.
   - Child read-only repairs enter `with _windows_pin(child, info):`, releasing the handle before `os.unlink(child)`.
   - Recursion enters new `with _windows_pin` contexts for each sub-directory.
   - At the end of the `with` block, `entries` closes via `__exit__`, and `_windows_pin` closes `handle`.
3. In [`OwnedFixtureDirectory.cleanup`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L189-L221):
   - Managed via `with contextlib.ExitStack() as stack:`.
   - All ancestor pins entered into `stack` are guaranteed closed upon context exit.

---

### 2.6 Refusal vs Deletion Elsewhere Policy
*Do error paths warn or refuse rather than proceeding with unverified deletion?*

1. Any validation failure in [`OwnedFixtureDirectory.cleanup`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L189-L221) raises `ValueError`.
2. All exceptions in `cleanup()` are caught at the root boundary:
   ```python
   except Exception as exc:
       warnings.warn(f"Fixture cleanup refused or failed: {exc}", stacklevel=2)
   ```
3. At no point does a failure branch fall back to deleting parent paths, fallback directories, or unverified targets.

---

### 2.7 Caller API Compatibility
*Are existing fixture interfaces preserved for callers?*

1. [`project_tmp`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__conftest.py#L224-L234): Yields `owned.directory` directly (a standard `pathlib.Path`).
2. [`review_registry`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__registry_authority_fixtures.py#L171-L250):
   - Returns [`RegistryAuthorityResult`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__registry_authority_fixtures.py#L129-L169), which subclasses `tuple` containing `(registry, authority)`.
   - Supports tuple indexing (`result[0]`, `result[1]`), tuple unpacking (`reg, auth = review_registry(...)`), context manager entry (`with result as (reg, auth):`), `.directory` property, and explicit `.close()`.
3. Verified by [`test_registry_close_context_and_tuple_compatibility`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__unit__test_fixture_cleanup.py#L101-L113) and the 158 passing tests across affected modules.

---

### 2.8 Regression & Negative Test Efficacy
*Would each newly introduced test fail without its corresponding fix?*

1. `test_project_tmp_pass_and_readonly_tree`: Fails on Windows without `st_nlink` read-only permission repair (PermissionError on `unlink`).
2. `test_f3_registry_internal_setup_error_is_owned_before_setup`: Fails without early registration and `except BaseException: owned.cleanup()`.
3. `test_f4_equal_empty_trackers_remove_only_their_own_identity`: Fails if using `list.remove` by equality.
4. `test_f1_f2_descendant_links_never_delete_or_chmod_the_target`: Fails if deletion traverses links or chmods link targets.
5. `test_f1_redirected_ancestors_are_refused`: Fails if ancestors are resolved through links/junctions.
6. `test_f1_replaced_owned_root_is_refused`: Fails if deletion relies solely on pathname without `samestat` identity validation.
7. `test_f1_replacement_between_inspection_and_traversal`: Fails if `_windows_pin` / `_posix_open_directory` omits identity re-checking after opening.
8. `test_f2_readonly_hardlink_never_changes_outside_mode`: Fails if `st_nlink != 1` files have permissions altered.
9. All 9 focused mutants (M1–M9) documented in TASK_AND_REPORT.md were verified killed by specific regression probes.

---

## 3. Findings and Non-Blocking Notes

### 3.1 Severity Findings (P0–P3)
**None.** There are zero blocking functional, security, or platform-boundary defects in this diff.

### 3.2 Non-Blocking Notes (Style, Platform & Operational Awareness)

#### Note 1 (Informational / Platform Constraint)
- **Topic:** POSIX verification scope.
- **File & Context:** [`tests/fixture_cleanup.py:222-247`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L222-L247)
- **Observation:** Native POSIX execution was not run on this Windows host runner (`image_correction` was verified under local Windows environment). The POSIX logic is source-verified against CPython 3.12 `shutil.py` and POSIX `dir_fd` specifications.
- **Action for Next Agent:** PM / CI will validate on native Ubuntu runners during standard workflow dispatch.

#### Note 2 (Informational / Concurrency Characteristic)
- **Topic:** Ancestor directory pin sharing modes under heavy multi-process contention.
- **File & Context:** [`tests/fixture_cleanup.py:68-77`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L68-L77)
- **Observation:** `_windows_pin` opens ancestors with `_FILE_SHARE_READ` (without write or delete sharing) to strictly prevent concurrent ancestor replacement during teardown. If another process concurrently attempts to create entries in that exact ancestor directory during the microsecond window of cleanup, Windows will report `WinError 32` (sharing violation). In pytest-xdist (`-n 2`), all 158 tests passed because tests operate in isolated sub-directories under `.tmp/tests`.
- **Action:** No code change required; the security invariant intentionally favors replacement-resistance over concurrent modification of test base directories.

#### Note 3 (Informational / Windows Symlink Elevation)
- **Topic:** Skip behavior on Windows privilege error 1314.
- **File & Context:** [`tests/unit/test_fixture_cleanup.py:37-39`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__unit__test_fixture_cleanup.py#L37-L39)
- **Observation:** In unprivileged Windows environments, symlink creation raises WinError 1314 and tests correctly skip with `pytest.skip("Symlink creation privilege unavailable")`. Directory junctions do not require elevation on Windows and executed completely.

---

## 4. Coverage & Invariant Matrix

| Requirement / Bug Class | Implementation Mechanism | Regression / Probes | Status |
|---|---|---|---|
| **F1: Base/Ancestor Redirects** | [`_redirected`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L26-L29), [`_directory_info`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L32-L36) on all ancestors | `test_f1_redirected_ancestors_are_refused`, `test_f1_allocation_refuses_redirected_storage`, M2 | **PASS** |
| **F1: Root Junctions / Symlinks** | `_directory_info` on target; `_windows_pin` with `FILE_FLAG_OPEN_REPARSE_POINT` | `test_f1_replaced_owned_root_is_refused`, `test_f1_f2_descendant_links_never_delete_or_chmod_the_target` | **PASS** |
| **F1: Directory Replacement Races** | Handle pinning (Win32) & `dir_fd`s (POSIX); `samestat` check inside pin | `test_f1_replacement_between_inspection_and_traversal`, `test_f1_pin_rechecks_identity_after_plain_replacement`, M3 | **PASS** |
| **F1: Fallback & Omitted Roots** | [`_safe_cleanup_fixture_dir`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L249-L263) requires recorded `ownership` | `test_f1_no_pathname_or_shared_root_authority`, `test_f1_generated_pathnames_cannot_transfer_ownership` | **PASS** |
| **F1: Shared Root Protection** | [`OwnedFixtureDirectory.cleanup`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py#L192-L194) requires `self.directory.parent == base` | `test_f1_no_pathname_or_shared_root_authority[shared]`, M1 | **PASS** |
| **F2: Hard Link Permission Mutation** | Windows checks `st_nlink == 1` before `chmod`; POSIX never chmods regular files | `test_f2_readonly_hardlink_never_changes_outside_mode`, M4 | **PASS** |
| **F2: Read-Only Fixture Trees** | Windows repairs pinned regular files; POSIX restores directory traversal bits | `test_project_tmp_pass_and_readonly_tree`, M5 | **PASS** |
| **F3: Setup Exception Cleanup** | `OwnedFixtureDirectory.create` & register before setup; `try...except BaseException` | `test_f3_registry_internal_setup_error_is_owned_before_setup`, M7 | **PASS** |
| **F3: Registry Teardown Lifecycle** | Registered with `_CURRENT_TEST_CLEANUPS` or `atexit`; idempotent on repeat calls | `test_registry_tracker_lifecycle`, `test_registry_atexit_fallback_without_active_tracker`, M6 | **PASS** |
| **F4: Tracker Identity Removal** | `active is cleanups` check in `_test_teardown_tracker` finally | `test_f4_equal_empty_trackers_remove_only_their_own_identity`, M8 | **PASS** |
| **Windows Handle Lifecycle** | All Win32 handles closed in `finally` of `_windows_pin` | `test_f1_windows_pin_blocks_rename_and_releases_handle`, M9 | **PASS** |
| **Failure Safety Policy** | Failures warn with `warnings.warn` rather than deleting outside | `test_f1_no_pathname_or_shared_root_authority`, `test_f1_redirected_ancestors_are_refused` | **PASS** |
| **Caller Compatibility** | Preserves `Path` yielding, `(registry, authority)` tuple, context manager & `.close()` | `test_registry_close_context_and_tuple_compatibility`, 158 caller tests passing | **PASS** |

---

## 5. Review Completion Details

### Current status
REVIEWED: All review findings (F1–F4) and regression classes verified clean from the patch and post-change files. Zero blocking defects identified.

### What was already done
Tier 2 Attempt 1 implemented [`tests/fixture_cleanup.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__fixture_cleanup.py) with descriptor/handle-anchored directory verification, refactored [`tests/conftest.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__conftest.py) and [`tests/registry_authority_fixtures.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-fixture-a1-g/files/tests__registry_authority_fixtures.py), added labelled regression tests and killed all 9 focused mutants.

### What the next agent must do
The PM can proceed with integrating `test-fixture-cleanup-20261007` (base `28df11b`), commit the changes without co-author trailers, and dispatch standard Ubuntu CI.

### What must not be repeated
Do not re-introduce pathname-only recursion, unanchored `shutil.rmtree` on Windows, indiscriminate `chmod` on shared inodes or links, or list deletion by equality for teardown trackers.

VERDICT: READY
