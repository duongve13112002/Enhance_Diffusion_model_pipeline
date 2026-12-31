> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Round 2 Re-Review: Vast Scrub Delete-Path Class Fix (`b602535e` -> `cca403e1`)

- **Reviewer:** Independent Second Reviewer (`gemini-3.8-flash`)
- **Review Round:** Round 2 of 2 (Delta Only)
- **Target Delta:** `b602535ec453208652c6d63f94212f9c453afff0` -> `cca403e1`
- **Component:** `src/image_correction/vast_host.py` (`scrub_paths`, `_is_link`, `_remove_without_following`, `_cmd_scrub`)
- **Test Suite:** `tests/unit/test_vast_host_remote.py`
- **Relevant Requirements:** R-198, R-212; AGENTS.md sections 6 & 13
- **Methodology:** Static semantic verification across Windows (NTFS / Win32) and Linux (POSIX) runtime semantics
- **Verdict:** **ACCEPT** (All round-1 blocking findings resolved as a complete class; no new blocking defects or regressions)

---

## 1. Executive Summary

Commit `cca403e1` resolves all blocking findings from Round 1 (Gemini Finding 1 [P0]; Opus F1, F2, F3 [P2]; and nonblocking F4, F6 [P3]) by implementing a comprehensive architectural class fix:

1. **Strict Lexical Validation & Segment Parsing:** All segments are parsed via `PurePosixPath` after standardizing separators (`\\` -> `/`). Any empty, `.`, or `..` segments, or segments containing `:` (preventing drive-letter escapes like `C:w.bin` and NTFS Alternate Data Streams like `x:stream`) are rejected upfront. The base scrub root is strictly constrained to `SCRUB_ROOTS` (`.tmp`, `runs`).
2. **Universal Reparse Point / Link Detection (`_is_link`):** Evaluates `path.is_symlink() or path.is_junction()`, properly identifying both POSIX symlinks and Windows NTFS directory junctions (which return `False` under Python's `is_symlink()`).
3. **No-Link-Follow Invariant Across Middle Segments & Roots:** For every nested scrub path, every prefix segment from `depth = 1` (the scrub root itself) up to `len(parts) - 1` is verified to not be a link or junction. If `.secrets` is a link or junction, secret scrubbing is rejected.
4. **Non-Traversing Safe Recursive Deletion (`_remove_without_following`):** Replaces `os.walk` with an explicit `os.scandir` recursion that treats any symlink or junction as a terminal leaf. A link or junction is unlinked directly, with a platform-specific `os.rmdir` fallback on Windows for directory reparse points that reject `unlink()`. The target of any link is never traversed or deleted.
5. **Validate-Before-Delete:** All `relatives` and `secret_names` are validated, and targets accumulated, before any filesystem deletion is performed. If any entry is invalid, the entire operation fails closed without modifying disk state.

No regressions were identified across Windows and Linux platforms. The delta is fully sound.

---

## 2. Verdict Table for Round-1 Findings

| Round 1 Finding | Severity | Description | Status in Delta (`cca403e1`) | Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **Gemini Finding 1** | **P0** | Scrub root as an in-tree symlink/junction (`runs -> models`) followed into protected directories (`runs/w.bin` deletes `models/w.bin`). | Fixed by `depth` check in `range(1, len(parts))` (`base.joinpath(*parts[:1])` checked with `_is_link`) and `_remove_without_following`. Tested by `test_scr_scrub_root_that_is_a_link_is_never_followed`. | **RESOLVED** |
| **Opus F1** | **P2** | Windows drive-relative last segment (`runs/C:w.bin`) escapes project root when joined with `parent / parts[-1]`. | Fixed by `any(":" in part for part in parts)` rejecting all drive letters and stream names, and uniform `base.joinpath(*parts)`. Tested by `test_scr_scrub_refuses_drive_and_stream_parts`. | **RESOLVED** |
| **Opus F2** | **P2** | Scrub root or `.secrets` as an in-root link redirects deletion into another project directory (`models/`). | Fixed by `_is_link` prefix loop on scrub paths and `_is_link(secrets_dir)` guard on `.secrets`. Tested by `test_scr_scrub_root_that_is_a_link_is_never_followed` and `test_scr_scrub_refuses_a_secrets_directory_that_is_a_link`. | **RESOLVED** |
| **Opus F3** | **P2** | Windows directory junctions not recognized by `is_symlink()`, causing `os.walk(followlinks=False)` to descend and delete junction targets. | Fixed by `_is_link` checking `is_junction()`, and replacing `os.walk` with `_remove_without_following` which unlinks/rmdirs junctions as leaves without recursing. Tested by `test_scr_scrub_never_deletes_through_a_middle_link` and `test_scr_scrub_does_not_follow_links_out_of_the_roots`. | **RESOLVED** |
| **Opus F4** | **P3** | Windows test gap: symlink tests skipped under WinError 1314; no Windows junction coverage. | Fixed by `_dir_link` test helper falling back to `cmd /c mklink /J` on Windows, ensuring active junction execution in unit tests on Windows without symlink privileges. | **RESOLVED** |
| **Opus F5** | **P3** | TOCTOU race between validation and unlinking. | Accepted residual (P3): Vast host is single-tenant and destroyed after run. Mitigated further by `_remove_without_following` checking `_is_link(path)` at removal time. | **ACCEPTED** (Residual) |
| **Opus F6** | **P3** | Validation was interleaved with deletion; later invalid entries left earlier entries deleted. | Fixed by strict two-phase execution: complete validation and target collection precedes all deletions. Tested by `test_scr_scrub_validates_every_request_before_deleting_anything`. | **RESOLVED** |

---

## 3. Class & Sibling Verification

### 3.1 Lexical & Syntactic Path Sibling Probes
- **Drive Letters & Windows NT Prefixes (`C:x`, `C:/x`, `runs/C:w.bin`, `runs/a/C:`, `\\?\C:\x`):**
  - First part checked against `SCRUB_ROOTS = (".tmp", "runs")`.
  - All parts checked via `any(":" in part for part in parts)`.
  - Result: All drive prefixes and colons raise `VastHostError("scrub is limited to...")`.
- **NTFS Alternate Data Streams (`runs/file:stream`):**
  - Detected and rejected by `":" in part`. Raises `VastHostError`.
- **UNC Paths (`//server/share`, `\\\\server\\share`):**
  - Normalized slashes yield `parts[0]` as `'//server'` or `'/'`. Rejected by `parts[0] not in SCRUB_ROOTS`.
- **POSIX Root & Absolute Paths (`/runs`, `//runs`, `/tmp`):**
  - Yields `parts[0]` as `'/'` or `'//runs'`. Rejected by `parts[0] not in SCRUB_ROOTS`.
- **Empty & Dot Segments (`""`, `"."`, `".."`, `"runs/.."`, `"runs/../models"`, `"runs/./x"`):**
  - `""` and `"."` yield `parts == ()`. Caught by `not parts`. Raises `VastHostError`.
  - `".." in parts` caught by `any(part in ("", ".", "..") for part in parts)`. Raises `VastHostError`.
  - `"runs/./x"` normalizes cleanly to `('runs', 'x')` via `PurePosixPath`.
- **Case Sensitivity & Case Variants (`RUNS`, `.TMP`, `Runs/x`):**
  - Exact tuple membership `parts[0] not in SCRUB_ROOTS` rejects case variants on all operating systems.

### 3.2 Reparse Point, Symlink, and Junction Sibling Probes
- **Scrub Root as Link/Junction (`runs -> models`):**
  - Nested request (e.g. `["runs/w.bin"]` or `["runs/sub"]`): `depth = 1` checks `base.joinpath(*parts[:1])` -> `_is_link(base / "runs")` is `True`. Raises `VastHostError("scrub path crosses a link or junction")`. `models/` untouched.
  - Root request alone (e.g. `["runs"]`): `range(1, 1)` is empty. `_remove_without_following` unlinks/rmdirs the `runs` link/junction itself as a leaf. `models/` untouched.
- **Middle Segment Link/Junction (`runs/link/file` where `link -> models`):**
  - `depth = 2` checks `base / "runs" / "link"`. `_is_link` returns `True`. Raises `VastHostError`.
- **Leaf Link/Junction (`runs/link` where `link -> models`):**
  - Validated as a target. In `_remove_without_following`, `_is_link` returns `True`. Link is unlinked or rmdir'd. Target `models` is untouched.
- **Nested Links/Junctions Inside Scrubbed Tree (`runs/sub/link -> models` when scrubbing `runs`):**
  - `_remove_without_following` traverses `runs` via `os.scandir`.
  - When encountering `runs/sub/link`, `_is_link` evaluates to `True`.
  - Link is removed as a leaf; `scandir` is not called on the link target; `models/` is untouched.
- **Dangling Links/Junctions (`runs/broken -> nonexistent`):**
  - `Path.is_symlink()` and `Path.is_junction()` inspect directory entry attributes and reparse tags; both return `True` for broken links.
  - Unlinked safely without error.
- **Secret Directory as Link/Junction (`.secrets -> models`):**
  - If `secret_names` is non-empty and `_is_link(secrets_dir)` is `True`, raises `VastHostError("scrub path crosses a link or junction")`. No files deleted.

---

## 4. Regression Analysis on Changed Lines

1. **Windows Directory Link / Junction Removal Fallback:**
   - In `_remove_without_following`:
     ```python
     if _is_link(path):
         try:
             path.unlink()
         except OSError:
             if os.name != "nt":
                 raise
             os.rmdir(path)
         counts["removed_files"] += 1
         return
     ```
   - On Windows, `Path.unlink()` on a directory junction or directory symlink raises `OSError` (typically `PermissionError` WinError 5).
   - The handler catches `OSError` and falls back to `os.rmdir(path)` on Windows NT. Under Windows NT semantics, `RemoveDirectory` deletes the reparse point without traversing or touching target contents.
   - On non-Windows platforms, non-link directory removal via `unlink()` is not masked (`if os.name != "nt": raise`).
2. **`os.scandir` Resource Management & Recursion Safety:**
   - `with os.scandir(path) as entries:` eagerly materializes child paths (`children = [Path(entry.path) for entry in entries]`) inside the context manager.
   - The directory handle is closed prior to descending into child deletions or calling `path.rmdir()`. This avoids Windows sharing violation / access denied errors (`ERROR_SHARING_VIOLATION`) during recursive directory cleanup.
   - Standard directory recursion depth is bounded by normal project nesting and does not risk stack exhaustion.
3. **Missing-Tree No-Op Contract:**
   - If `relatives` contains missing trees (e.g. `[".tmp", "runs"]` when neither directory exists), paths pass validation, and `_remove_without_following` encounters `if not path.exists(): return`.
   - Returns `{"removed_files": 0, "removed_dirs": 0}` with exit code 0, maintaining CLI compatibility.
4. **Accounting & Deletion Counts:**
   - Individual files, file links, directory links, and junctions increment `removed_files`.
   - Physical directories emptied and removed increment `removed_dirs`.
   - Verified by `test_scr_scrub_does_not_follow_links_out_of_the_roots` (`removed_files: 3, removed_dirs: 2`).
5. **Secrets File vs Directory Invariants:**
   - `_SECRET_NAME_PATTERN` enforces alphanumeric start and length 1–128 characters (`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`).
   - Line 3790 checks `if _is_link(path) or path.is_file(): _remove_without_following(path, counts)`.
   - Plain subdirectories inside `.secrets/` (if any exist) are not deleted as files.

---

## 5. New Findings

No new findings (P0–P3) were identified in the delta.

---

## 6. Review Verdict

**Verdict: ACCEPT**

The delta commit `cca403e1` successfully eliminates the data-loss vulnerability present in `b602535e`, handles all sibling edge cases across Windows and Linux, introduces robust test coverage for Windows junctions, and preserves all contractual invariants.
