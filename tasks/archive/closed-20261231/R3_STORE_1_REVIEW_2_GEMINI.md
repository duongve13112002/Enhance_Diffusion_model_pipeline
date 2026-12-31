> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Independent Review: R3-STORE-1 Content-Addressed Artifact Publish Race (Attempt 1)

**Reviewer:** Gemini (Independent single-pass review)  
**Target Commit:** `r3-store-publish-race-20261007` (base `4dda173`)  
**Scope:** `src/image_correction/safe_artifact_io.py`, `src/image_correction/correction_jobs.py`, `src/image_correction/audit_service.py`, `tests/unit/test_artifact_publish_race.py`, `tasks/R3_STORE_1_PUBLISH_RACE_TASK.md`

---

## 1. Executive Summary

This high-risk change addresses an concurrency race condition (CI run 37556172005) in `CorrectionJobStore.add_artifact` and `QwenAuditService._write_private_file_once` where two concurrent writers of an identical content-addressed artifact both observed the destination as non-existent and then performed a clobbering replacement (`os.replace` or `os.link` without conflict tolerance). 

The implementer introduces `safe_artifact_io.publish_no_clobber`, providing platform-tailored, atomic, no-clobber primitives:
1. **POSIX:** `os.link(staging, target, follow_symlinks=False)` leveraging atomic `linkat(2)` with `EEXIST` rejection and post-publish staging cleanup.
2. **Windows:** `os.rename(staging, target)` leveraging `MoveFileExW` without `MOVEFILE_REPLACE_EXISTING`, raising `ERROR_ALREADY_EXISTS` (`FileExistsError`) on collision.

Both publication sites now treat an existing destination as a race loss: they verify the existing destination's containment, non-link status, size, and SHA-256 digest, accepting identical bytes while failing closed on any discrepancy.

Based on detailed source reasoning across all review dimensions, **no blocking issues (P0/P1)** were found. All acceptance criteria are met, and fail-closed integrity guarantees are preserved.

---

## 2. Review Dimension Coverage Table

| Dimension | Scope / Component Evaluated | Findings | Status |
|---|---|---|---|
| **1. Correctness** | Platform publish primitives (`os.link`, `os.rename`), loser content verification, race outcomes, SQLite serialization | None (Blocking) | PASS |
| **2. Edge & Failure Paths** | Non-hardlink filesystems, missing `linkat`, cross-device mounts, pre-existing corrupted blobs, pre-existing directory collisions | None (Blocking) | PASS |
| **3. Security & Secrets** | Containment verification, symlink/junction redirection attacks, credential exposure, file permissions (`0o600`) | None (Blocking) | PASS |
| **4. Fail-Closed Behaviour** | Error propagation (`NoClobberPublishUnsupportedError`, `CorrectionJobStoreError`), staging file cleanup, unlinking unsealed previews | None (Blocking) | PASS |
| **5. Configuration Audit** | Literals classification (`_NO_HARD_LINK_ERRNOS`, `_NO_CLOBBER_PUBLISHERS`, error constants, test timeouts), impact assessment | None (Blocking) | PASS |
| **6. Tests & Mutation Coverage** | Forced-barrier race tests, Hypothesis property tests, 11 implementer mutants, reviewer mutant probes | None (Blocking) | PASS |
| **7. Docs & Contract Consistency** | Function docstrings, module exports (`__all__`), hash scope impacts, proposed lesson | None (Blocking) | PASS |

---

## 3. Detailed Dimension Analysis

### 3.1 Correctness
- **POSIX Link Semantics:** On POSIX, `os.link(staging, target, follow_symlinks=False)` delegates to `linkat(AT_FDCWD, staging, AT_FDCWD, target, 0)`. If `target` exists, POSIX mandates that `link` fails with `EEXIST` without modifying `target`. CPython maps `EEXIST` to `FileExistsError`. `publish_no_clobber` intercepts `FileExistsError` and returns `False`.
- **Windows Rename Semantics:** On Windows, `os.rename` invokes `MoveFileExW(src, dst, 0)` without `MOVEFILE_REPLACE_EXISTING`. When `target` exists, `MoveFileExW` fails immediately with `ERROR_ALREADY_EXISTS` (183), which CPython maps to `FileExistsError`. `publish_no_clobber` catches this and returns `False`. Staging remains untouched on collision, and is cleaned up by the caller's `finally` block.
- **Race Interleaving:** In `CorrectionJobStore.add_artifact`, when two writers race on identical data:
  - Writer 1 wins the publish race (`target_created=True`), binds `expected_identity=staging_identity` during `_read_stable_artifact`, and unlinks `staging` in `finally`.
  - Writer 2 loses the publish race (`target_created=False`), reads `target` with `expected_identity=None`, validates destination path containment, size, and SHA-256 match, and unlinks its own `staging` in `finally`.
  - In the subsequent SQLite `BEGIN IMMEDIATE` write transaction, whichever writer commits first inserts the row and returns `(record, True)`; the second writer fetches the existing row via `SELECT`, validates metadata consistency, and returns `(record, False)`.
  - Exactly one DB record is created, exactly one blob resides on disk, and no temporary staging files remain.

### 3.2 Edge and Failure Paths
- **Filesystem Without Hard Links:** On POSIX filesystems lacking hard link support (e.g., FAT32, SMB, certain network mounts), `link(2)` yields `EPERM`, `EOPNOTSUPP`, `ENOTSUP`, or `ENOSYS`. All four are captured in `_NO_HARD_LINK_ERRNOS` and raised as `NoClobberPublishUnsupportedError`. `CorrectionJobStore.add_artifact` intercepts this and raises `CorrectionJobStoreError("correction artifact filesystem cannot publish without replacing a name")`. It never falls back to clobbering replacement.
- **Platforms Lacking `linkat`:** If `follow_symlinks=False` raises `NotImplementedError`, it is translated to `NoClobberPublishUnsupportedError(errno.ENOSYS, ...)`.
- **Corrupted / Foreign Content Collision:** If `target` exists with different content or wrong size, `publish_no_clobber` returns `False`. The post-publish validation either triggers a size mismatch in `_read_stable_artifact` or fails the SHA-256 digest comparison in line 1254, raising `CorrectionJobStoreError("existing correction artifact content does not match its identity")`. The caller's staging file is unlinked, and no DB record is created.
- **Support Preview Conflict:** In `CorrectionJobStore.add_artifact` (lines 1266-1276), if a `SUPPORT_PREVIEW` is already sealed with a different `artifact_id`, the store unlinks `target` *only* if `target_created=True`. If `target_created=False`, the existing winner's blob is left intact.

### 3.3 Security and Secrets
- **Destination Validation (`_validate_artifact_destination`):** Both new and existing target names pass through `_validate_artifact_destination` (line 1247), which enforces strict project root containment and asserts `resolved_target == target` and `resolved_target.parent == artifact_directory`. Any attempt to place a symlink, reparse point, or junction at the target path is rejected with `CorrectionJobStoreError("correction artifact destination changed during its write")`.
- **Safe Read Protocol:** `_read_stable_artifact` opens descriptors with `O_NOFOLLOW | O_RDONLY`, checks `stat.S_ISREG`, verifies `samestat(opened, current.lstat())`, and enforces chunked bounded reads.
- **Secrets & Permissions:** No credentials or confidential identifiers are handled or logged. Staging files are created with private mode `0o600`.

### 3.4 Fail-Closed Behaviour
- In all error branches (unsupported filesystem, destination changed, digest mismatch, metadata collision, or SQL rollback), unhandled exceptions abort the transaction, staging files are cleaned up in `finally` via `_unlink_artifact_if_owned`, and no invalid or partial artifacts are registered.

### 3.5 Configuration Audit
- **Configuration Impact:** Properly assessed as `None`. No runtime settings, YAML profiles, or environment variables were added or altered.
- **Literal Classification:**
  - `_NO_HARD_LINK_ERRNOS` in `safe_artifact_io.py`: Classified as `protocol-bound` (POSIX / Linux man-pages `link(2)` errno specification).
  - `_NO_CLOBBER_PUBLISHERS` keys (`"nt"`, `"posix"`): Classified as `safety-bound` (explicit platform dispatch avoiding silent POSIX `os.rename` clobber).
  - Error messages and SQLite query schemas: Classified as `protocol-bound`.
  - Barrier timeouts and test iteration counts: Classified as `test-only`.
  - No literals disguised as deployment options; no unclassified literals remain.

### 3.6 Tests and Mutation Coverage
- **Race Interleaving Tests:** `test_identical_writers_that_both_decide_before_either_publishes_all_succeed` and `test_audit_raw_response_loser_accepts_identical_bytes_only` use a deterministic two-phase threading barrier (`_PublishBarrier`) intercepting `replace`, `link`, and `rename`. Both writers arrive before either publishes, ensuring reproduction and regression immunity.
- **Property-Based Testing:** `test_property_n_concurrent_identical_writers_bind_one_record` tests 2 to 5 concurrent writers with dynamic binary payloads across both adapters.
- **Targeted Mutants:** All 11 implementer mutants (M1-M11) were killed.
- **Reviewer Mutation Probes (Reasoned):**
  1. *Probe R-M1:* In `correction_jobs.py:1252`, muting `expected_identity` check on `target_created=True` (`expected_identity=None`) allows an in-place inode swap by an external actor to pass undetected; killed by `test_publish_no_clobber_never_replaces_an_existing_name` and `test_artifact_write_rejects_same_size_staging_replacement_after_close`.
  2. *Probe R-M2:* In `safe_artifact_io.py:50`, broadening `except FileExistsError:` to `except OSError:` treats real I/O failures (e.g. `EXDEV`, `EACCES`) as collision; killed by `test_add_artifact_fails_closed_when_no_clobber_publication_is_unavailable[cross-device]`.
  3. *Probe R-M3:* In `audit_service.py:689`, omitting `require_same_content()` on publication loss allows a writer with different bytes to falsely succeed; killed by `test_audit_raw_response_loser_accepts_identical_bytes_only`.

### 3.7 Documentation and Hash Scopes
- All 5 affected top-level hash scopes (`gemini-reference`, `flux-http`, `qwen-http`, `served`, `capacity-one`) are properly computed and listed for PM requalification. Unaffected scopes remain unchanged.
- Function docstrings accurately document POSIX vs. Windows behavior and cleanup responsibilities.

---

## 4. Findings (Non-Blocking Notes)

### Finding 1: Unbounded In-Memory Read in Audit Response Collision Check
- **Severity:** P3 (Non-blocking observation)
- **File and Line:** [`audit_service.py:671`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-store1-a1/files/src__image_correction__audit_service.py#L671)
- **Bug Class / Root Cause:** Resource bounding / Pre-existing pattern retained during race fix.
- **Sibling Sweep:** Checked `_read_stable_artifact` in `correction_jobs.py` (which uses chunked bounded reads) and `read_bounded_project_file` in `safe_artifact_io.py`.
- **Reasoning / Probe:** In `QwenAuditService._write_private_file_once`, `require_same_content()` executes `target.read_bytes()` to compute SHA-256 for comparison. While `target` resides in a private run directory (`output_dir / "vlm"`) and contains VLM text responses (typically small), `read_bytes()` reads the file into memory without a byte limit.
- **Observed vs. Expected:** `target.read_bytes()` loads arbitrary destination bytes into memory vs. using a bounded chunked read.
- **Minimal Fix:** In a future audit service cleanup, wrap `target.read_bytes()` with `safe_artifact_io.read_bounded_project_file` using the audit payload max byte limit.

### Finding 2: Residual R1 Manifest Marker Replacement Concurrency
- **Severity:** P3 (Non-blocking observation)
- **File and Line:** `src/image_correction/model_artifacts.py:1638`
- **Bug Class / Root Cause:** Sibling sweep finding noted in handoff report.
- **Sibling Sweep:** Audited in implementer sibling sweep table.
- **Reasoning / Probe:** In `model_artifacts._adopt_exact_local_files`, marker writes run outside `InterProcessArtifactLock`. Under simultaneous first-time adoption on Windows, a transient `PermissionError` could occur.
- **Observed vs. Expected:** Handled fail-closed as documented in Residual R1 for follow-up by the PM.
- **Minimal Fix:** Adopt under `InterProcessArtifactLock` in a dedicated `model_artifacts.py` change.

---

## 5. Reviewer File Availability Statement

Only post-change source files for the modified modules were provided under `files/`:
- `files/src__image_correction__safe_artifact_io.py`
- `files/src__image_correction__correction_jobs.py`
- `files/src__image_correction__audit_service.py`
- `files/tests__unit__test_artifact_publish_race.py`
- `files/tasks__R3_STORE_1_PUBLISH_RACE_TASK.md`

Unchanged sibling files referenced in the brief and sweep (e.g. `model_artifacts.py`, `flux2_private_http.py`) were not present under `files/`. Their behavior and classification were verified against the handoff report, the patch diff, and primary Python 3.12 / POSIX specifications.

---

## 6. Verdict

VERDICT: READY

