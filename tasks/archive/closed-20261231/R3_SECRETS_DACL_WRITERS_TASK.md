> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SECRETS-DACL-WRITERS: native Win32 DACL writer replaces the two PowerShell writers (decisions 130, 315, 336; R-135, R-198; security, high-risk)

No requirement row names the DACL writers; the owning rules are CLAUDE.md section 6 (Secrets), R-135 (Windows and Linux supported) and R-198 (credential location). Follow-up named in [R3-secrets-dacl](../docs/note/R3-secrets-dacl.md) ("Not proven"); reader task: [R3_SECRETS_DACL_TASK.md](R3_SECRETS_DACL_TASK.md).

## Task brief

- **Task name:** R3-SECRETS-DACL-WRITERS. **Role:** Sonnet implementer (Sonnet 5.5, `claude-sonnet-5-5`), fresh session. Reasoning effort not set by the brief; none claimed.
- **Worktree:** `.tmp/worktrees/r3-secrets-writers`, branch `r3-secrets-writers-20261017`, base `2f9b8301`. **Preloaded skills:** none in Step 0.
- **Current status:** Step 0 written; **no product code, test or doc outside this file changed**. Waiting for the PM to read the plan.
- **What was already done:** read the pre-mortem (`.tmp/agy-work/secrets-writers-pm/REVIEW.md`), both writers and callers, `SecretLoader`, the reader, the existing tests; three scratch probes under `.tmp/secrets-writers/` (outputs quoted below; deleted at handoff); read-only learn.microsoft.com fetches.
- **What the next agent must do:** after approval, build steps 1-7 of the plan.
- **What must not be repeated:** the old-writer SDDL capture and the native-route probes (numbers below); the Win32 research (reader note reused).
- **Goal:** on Windows the B3 credential provisioner and the curator PIN file get a protected, current-user-only DACL through in-process `ctypes`, no child process, no new dependency; the result is byte-identical in SDDL to the old writers; POSIX unchanged; Linux imports; mypy clean on win32 and linux.
- **Done check:** [Finish line](#finish-line). **Scope:** `src/image_correction/windows_acl_adapter.py`, `b3_cluster_smoke.py`, `knowledge_curator_pin.py`, the tests named in the plan, the docs listed in step 7. **Run limit:** no network beyond read-only learn.microsoft.com, no GPU, paid calls or Git writes. **Trivial:** no.
- **Constraints:** never read `.secrets` or real ACLs; ACL changes only on files a test created under `<worktree>/.tmp/`.
- **Ignored evidence paths:** `.tmp/agy-work/secrets-writers-pm/REVIEW.md` (pre-mortem, Git-ignored); `.tmp/secrets-writers/` probes (deleted at handoff).

### Research required before code

Each new Win32 function: signature, error convention, ownership, size rule (table in section 4). Behaviour the design leans on is proven by experiment on this host (section 3), not only cited.

### Configuration impact

**No deployment or user choice is added or changed.** Removed: `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` (no child process remains on a production path). The grantee (the process-token user), the access (full control of one's own file) and the protected DACL are security invariants, not choices. New literals are Win32 ABI values or security invariants; each is classified in section 8. No profile, schema or example changes, so no override test applies; each refusal path gets a refusal test.

## Step 0

### 1. Unknowns and failure modes (ranked)

| # | Finding | Evidence |
|---|---|---|
| U1 | **Handle open needs more than WRITE_DAC.** `CreateFileW` adds `SYNCHRONIZE` and `FILE_READ_ATTRIBUTES` itself. A file whose DACL denies `SYNCHRONIZE` to the user (`icacls /deny *S-1-1-0:(W)` emits `0x100116`) fails to open (error 5, also with `FILE_FLAG_OVERLAPPED`), while `SetNamedSecurityInfoW` on the same file succeeds. A handle-based writer is therefore stricter than the old name-based one (fail-closed, fixed refusal). | probe 2, probe 3 |
| U2 | **A control-only handle does not pin the name.** With `READ_CONTROL\|WRITE_DAC` and share read+write (no delete), `os.unlink` of the file was allowed (a handle without data access takes no part in sharing checks). The pre-mortem's "hold the handle to block delete/rename (32/5)" is wrong for this handle; only a handle with data access pins, and it would add a failure cause (no read right). | probe 3 |
| U3 | **`(st_dev, st_ino)` cannot be compared with `GetFileInformationByHandle`:** `st_ino` matched, `st_dev` did not (Python 3.12 builds `st_dev` another way). The pre-mortem's "verify st_dev/st_ino before and after" would false-refuse. | probe 3 |
| U4 | **`INVALID_HANDLE_VALUE` with `restype=c_void_p`** arrives as `18446744073709551615`, not `None`; `if not handle` would pass it on to `SetSecurityInfo`. | probe 2 (observed) |
| U5 | **Owner and group stay untouched** only if the call passes `OWNER/GROUP` bits neither in `SecurityInfo` nor as pointers; both writers' docstrings depend on it (elevated: owner `BA`). | `b3_cluster_smoke.py:396-407` |
| U6 | **ACL sizing**: `sizeof(ACL)` 8 + (`sizeof(ACCESS_ALLOWED_ACE)` 12 - 4) + `GetLengthSid`, DWORD aligned; SID 8-68 bytes. `GetLengthSid` on an invalid SID is undefined, so `IsValidSid` first. | InitializeAcl page |
| U7 | **Reparse point / hard link / directory** as the final component. A symlink could not be created on this host (no privilege), so only a double and the directory/junction (error 5) are real here. `nNumberOfLinks` 2 was seen after `os.link`. | probe 2, 3 |
| U8 | **Exclusive holder / sharing violation** with another process: expected not to matter (no data access requested) but unmeasured. | assumption, tested in attempt 1 |
| U9 | **Circular import:** the adapter cannot call `SecretLoader` (`secrets.py` imports the adapter). The exact read-back must live in the adapter; the loader policy check stays in both callers. | `secrets.py:15` |
| U10 | **Evidence staleness:** `windows_acl_adapter.py` is in the hashed scopes of `flux2_private_http.py:268`, `gemini_reference_smoke.py:458`, `images_edit_served_evidence.py:207`, `qwen21_qualification.py:380` (same builders the reader task staled; `gemini_smoke.py` reaches it through them). `b3_cluster_smoke.py`, `knowledge_curator_pin.py` and `secrets.py` (unchanged here) are in no scope list (grep). | grep |
| U11 | Tests that exercise the PowerShell helpers (`test_b3_acl`, `test_powershell_path_transport`, `test_ci_failure_invariants`, `test_secrets:50`, `legacy_powershell_acl_reader.py`) must be moved or retired with them. | grep |
| U12 | Elevated, domain, gMSA and service-account tokens are covered only by synthetic SIDs (same limit as the reader). | note |

### 2. Questions (at most 5, ranked, each with a proposed answer)

1. **Handle-based write despite U1/U2?** Handle-based closes the final-component redirect between check and write and makes the target the object just inspected, but fails closed on a file that denies `SYNCHRONIZE`/`READ_ATTRIBUTES` to the user (a state a fresh file in `.secrets/` does not have unless its parent *inherits* such a deny). *Proposal: yes, handle-based; a name-based `SetNamedSecurityInfoW` is the fallback the PM can pick, same SDDL (probe 2).*
2. **Stricter than the old writers on the final component:** refuse a reparse point, a directory and `nNumberOfLinks != 1`. The callers create the file themselves (`O_EXCL` / `"xb"`), so a link count above 1 means something linked it in between. *Proposal: yes, refuse, fixed message, file untouched.*
3. **Exact read-back inside the adapter,** stronger than the loader allowlist (which would also accept an extra `SY` ACE): after the write, `read_file_sddl(path)` must be `O:..G:..D:` + `P` (+ optional `AI`) + exactly one `(A;;FA;;;<SID or its OS alias>)`. The callers keep their `SecretLoader` check. *Proposal: yes.*
4. **PowerShell helpers:** nothing in `src` uses them after the change. *Proposal: move them verbatim to a test-only `tests/unit/legacy_powershell.py` (the legacy reader and the new legacy writer harness need them for the differential), delete them and `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` from `src`, repoint the four test files; the tests whose subject was the production hardening of that tool are repointed, not weakened.*
5. **Stale evidence (U10):** accept that merging stales the four builders until requalification. *Proposal: yes; I regenerate nothing, the PM times the merge.*

### 3. Decisions (with the evidence that decided them)

Old writers' real output (probe 1, current account S-1-5-21-…-1002, non-elevated, NTFS; owner = user, group = `…-513`): from four starting DACLs (fresh inherited, explicit `SY`+`BA`, explicit `BU` read plus `WD` deny, and the second application) both writers, `b3` and `pin`, always left

`O:<owner>G:<group>D:PAI(A;;FA;;;<user SID>)`

with no `SY`, no `BA`, no deny, no flags on the ACE; re-applying changed nothing. The two writers' scripts are identical.

| Decision | Choice | Reason / evidence |
|---|---|---|
| D1 ACL source | **Build the ACL** (`InitializeAcl` + `AddAccessAllowedAceEx` into a Python buffer) from the token's SID bytes. Not SDDL-string conversion. | The grantee is the SID the token holds, with no text round trip or alias parse; no OS allocation, so no `LocalFree` path (the SDDL route needs `ConvertStringSecurityDescriptorToSecurityDescriptorW` + `GetSecurityDescriptorDacl` + exactly one free, with a use-after-free window); the one ACE is checkable byte for byte. Cost: sizing, covered by a Hypothesis property (U6). |
| D2 Write call | **Handle-based:** `CreateFileW(READ_CONTROL\|WRITE_DAC\|FILE_READ_ATTRIBUTES, share read+write+delete, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT)`, then `GetFileInformationByHandle` (refuse directory, reparse point, links != 1), then `SetSecurityInfo(handle, SE_FILE_OBJECT, DACL\|PROTECTED_DACL, NULL, NULL, acl, NULL)`, then close. Share mode is not exclusive (an exclusive mode only adds failures; U2). No `FILE_FLAG_BACKUP_SEMANTICS` (a directory then fails to open: probe 2, 3). | Probe 2: `SetSecurityInfo` and `SetNamedSecurityInfoW` leave the same SDDL as the old writers in all three states. |
| D3 What is verified after the write | `read_file_sddl(path)` (the R3 native reader, by name) while the handle is still open, matched exactly (question 3); the caller then runs the unchanged `SecretLoader` check. No `(st_dev, st_ino)` comparison (U3) and no claim that the handle pins the name (U2). A swap between write and read can only make the read fail or read a file that is itself restricted; it cannot make an unrestricted file pass the exact match. | The loader's own `load()` pin (R3) is the consumption-time check. |
| D4 Access mask | `FILE_ALL_ACCESS` = `0x001F01FF`, which Windows spells `FA` (probe 2). Not `GENERIC_ALL`. | Same value as `FileSystemRights.FullControl` in the old script. |
| D5 ACE flags / revision | `AceFlags` 0 (no `OI`/`CI`/`ID`); `ACL_REVISION` 2. | Old ACE has no flags (probe 1). |
| D6 SYSTEM / Administrators | **Not granted.** Parity: the old writers removed pre-existing explicit `SY` and `BA` grants too (probe 1). The loader still accepts `SY`/`BA` as owner or trustee; the writer never adds them. | probe 1 |
| D7 Identity | Process token only (`OpenProcessToken`); `OpenThreadToken` stays unbound. The token buffer is refactored out of `_current_identity` into a shared helper that keeps the buffer alive until the ACE is added. | R3 note, `test_identity_uses_the_process_token_only` |
| D8 Owner / group | `psidOwner`/`psidGroup` NULL and the bits absent; SACL never touched. | U5 |
| D9 Failure mapping | Every failure, including every `ctypes` exception, is `ValueError("Secret ACL could not be verified.")` (`_NATIVE_FAILURES`, as the reader). Callers drop `subprocess.SubprocessError` from their `except` tuples; their fixed `LauncherError("credential_permissions_refused")` / `CuratorPinError` are unchanged. A failed pin write still unlinks the file (existing code). | pre-mortem 6 |
| D10 Public API | `restrict_file_to_current_user(path)` in the adapter (Windows only; off Windows `ValueError("Windows ACL adapter is unavailable.")`). POSIX branches in both callers stay byte for byte (`chmod(0o600)`). | |
| D11 Timeout constant | **Deleted** from `src` (no remaining `src` user; test-only copy lives in the legacy harness). Also leaving `src`: `POWERSHELL_PIPE_*`, `POWERSHELL_READ_PATH`, `encode_powershell_path`, `trusted_powershell*`, `_system_directory`, `_PATH_CHARACTERS`, and the `base64`/`Path` imports if then unused. | grep, section 1 U11 |
| D12 Hash-scoped evidence | Stales the four builders in U10. No scope list changes (no new module). | grep |

### 4. Research evidence (new Win32 functions only; reader functions: [R3-secrets-dacl](../docs/note/R3-secrets-dacl.md))

Fetched 2026-10-17 through the fetch tool's summarizer (learn.microsoft.com, read-only) unless marked; host: Windows 11 10.0.26200, Python 3.12.10 x64, project `.venv`.

| Question | Source | Raw or summary | Finding | Class |
|---|---|---|---|---|
| `SetSecurityInfo`: signature, return, NULL owner/group, NULL DACL meaning | learn.microsoft.com `aclapi/nf-aclapi-setsecurityinfo` (updated 2024-02-22) | summary | `DWORD` (0 = `ERROR_SUCCESS`, else the error code; not `GetLastError`). Owner/group pointers may be NULL when their bits are absent. A NULL `pDacl` with the DACL bit grants everyone full access, so the DACL pointer must be the built ACL, never NULL. | documented; return convention also observed (status 5 returned directly) |
| `PROTECTED_DACL_SECURITY_INFORMATION` through `SetSecurityInfo` | same page links `SECURITY_INFORMATION`; probe 2 | summary + experiment | With `DACL\|0x80000000` the SDDL read back as `D:PAI(A;;FA;;;<sid>)` from three starting states, equal to the old writers. | experiment |
| `AddAccessAllowedAceEx` | `securitybaseapi/nf-securitybaseapi-addaccessallowedaceex` (2025-07-01) | summary | `BOOL`; revision `ACL_REVISION` (2) or `_DS`; `AceFlags` are inheritance bits; the SID is copied into the ACL; failures include `ERROR_ALLOTTED_SPACE_EXCEEDED`, `ERROR_INVALID_SID`. | documented |
| `InitializeAcl` and size rule | `securitybaseapi/nf-securitybaseapi-initializeacl` (2025-07-01) | summary | `BOOL`; buffer length must be DWORD-aligned and hold the header plus each ACE minus its `SidStart` DWORD plus the SID length: `(8 + (12 - 4) + sidlen + 3) & ~3`. An empty ACL denies all access. | documented |
| `GetLengthSid` / `IsValidSid` | `securitybaseapi/nf-securitybaseapi-getlengthsid` | summary | Undefined for an invalid SID; call `IsValidSid` first. Live SID: valid, 28 bytes. Maximum 68 bytes (8 + 15 sub-authorities x 4) is the structure limit, not read from this page. | documented + experiment; the 68 is assumption (standard SID layout) |
| `CreateFileW` | `fileapi/nf-fileapi-createfilew`; probes 2, 3 | summary (page too large for the summarizer; only the "desired access 0" text was recovered) | Documented: `dwDesiredAccess` 0 lets an app query metadata. **Measured** (not found in the recovered text): failure is `INVALID_HANDLE_VALUE` read back as `0xFFFFFFFFFFFFFFFF` with `c_void_p`; a directory or junction without `BACKUP_SEMANTICS` fails with 5; the call fails with 5 on a file denying `SYNCHRONIZE` (also with `OVERLAPPED`); missing file 2; a control-only handle does not block delete. `FILE_FLAG_OPEN_REPARSE_POINT` semantics for a real file symlink are **not measured** (no privilege to create one). | experiment; reparse behaviour assumption, covered by an attributes double |
| `GetFileInformationByHandle` / `BY_HANDLE_FILE_INFORMATION` | `fileapi/ns-fileapi-by_handle_file_information` (2024-02-22) | summary | Fields in order: attributes, 3 FILETIME (each two DWORDs), volume serial, size high/low, links, index high/low = 13 DWORDs = 52 bytes. `nNumberOfLinks` may exceed 1 on NTFS. Measured 1 for a plain file and 2 after `os.link`. | documented + experiment |

### 5. Fail-closed allowlist invariant

On Windows the writer succeeds only if **all** hold; anything else raises the fixed `ValueError("Secret ACL could not be verified.")` (or the unavailable text off Windows), carrying no path, account, SID or Win32 code:

1. `sys.platform == "win32"`, the path is non-empty text without NUL, and every call returned its documented success value (`DWORD == 0` for `SetSecurityInfo`; `BOOL != 0` otherwise; a handle that is neither `None`, `0` nor `INVALID_HANDLE_VALUE`). Any `ctypes` exception is refused too.
2. The handle is closed exactly once on every path, including `CloseHandle` failure (a failure is a refusal).
3. The object is a regular file: not a directory, not a reparse point, link count exactly 1.
4. The grantee is the process-token user SID, passing `IsValidSid`, length 8..68; the ACL holds exactly one `ACCESS_ALLOWED_ACE` with mask `0x001F01FF`, flags 0, built in a DWORD-aligned buffer sized from `GetLengthSid`.
5. `SecurityInfo` is exactly `DACL | PROTECTED_DACL`: no owner, group or SACL bit and no owner, group or SACL pointer; the DACL pointer is non-NULL.
6. The read-back by the R3 reader is `O:<..>G:<..>D:` + `P` or `PAI` + one `(A;;FA;;;<current SID or its OS alias>)`, and nothing after it. Success is never reported from a status code alone.
7. No process is started; importing the module touches no Win32 name on POSIX.

### 6. Plan

**Exists:** native reader and signature table (`windows_acl_adapter.py`), `FakeWin32` double, differential harness pattern (`legacy_powershell_acl_reader.py`), both PowerShell writers, the loader. **Missing:** the writer, the helper refactor, the migrated callers, the tests.

Steps (two task-file lines each at build time):
1. Tests first, tracked, failing against base where meaningful: double-based refusal table, signature and ABI tests, Hypothesis sizing and refusal properties, AST seam tests (section 7).
2. Adapter: add the seven functions to `_SIGNATURES`, the `_BY_HANDLE_FILE_INFORMATION` structure, a shared `_process_user_sid` helper reused by `_current_identity`, `_build_dacl`, `_open_for_dacl`, `restrict_file_to_current_user`.
3. Callers: `_restrict_windows_file_permissions` (b3) and `_restrict_windows_permissions` (pin) call the adapter; drop their PowerShell imports and `subprocess.SubprocessError` where unused.
4. Move the PowerShell helpers to `tests/unit/legacy_powershell.py`; add `tests/unit/legacy_powershell_acl_writer.py`; repoint `legacy_powershell_acl_reader.py`, `test_b3_acl.py`, `test_powershell_path_transport.py`, `test_ci_failure_invariants.py`, `test_secrets.py`; delete the constant and helpers from `src`; update `_CLASSIFIED`.
5. Real-OS tests (`nt_only`): purge, owner/group untouched, differential against the legacy writer in the four starting states (fresh, `SY`+`BA`, explicit `BU`+deny, already restricted), idempotence, `SecretLoader` accepts, directory/junction refused, hard link refused, exclusive holder (U8), cost measured.
6. Self-review, mypy x2 (win32, linux), ruff x3, focused pytest, 3-10 mutants, cleanup.
7. Docs once: `docs/note/R3-secrets-dacl.md` ("Not proven" paragraph) plus its index row, a new research table section for the writer, the docs that name the PowerShell writers (found by grep at acceptance), `implementation-notes.md`, this file's results.

#### Finish line

- **F1** `rg -n "powershell|PowerShell|subprocess" src/image_correction/windows_acl_adapter.py` prints nothing; `rg "POWERSHELL_|trusted_powershell|encode_powershell_path" src` prints nothing; neither writer starts a process (`subprocess.Popen`/`os.system` patched to raise during a real write: passes).
- **F2** `mypy` exit 0 with `--platform win32` and `--platform linux`; Linux import test passes.
- **F3** Windows focused run (`-n 2`, derandomized `ci` Hypothesis profile plus one `--hypothesis-profile=explore` pass of the new properties): `test_windows_native_acl`, new writer tests, `test_secrets`, `test_secret_loader_open_first`, `test_b3_acl`, `test_powershell_path_transport`, `test_ci_failure_invariants`, `test_knowledge_curator_pin`, `test_b3_cluster_smoke`, `test_evidence_hash_scopes`.
- **F4** Differential: for each of four starting states, legacy writer vs native writer give an identical SDDL string (owner, group, DACL flags, ACE), both accepted by `SecretLoader`; idempotent on re-run.
- **F5** `test_every_module_level_name_is_classified` passes with the new names and without the deleted ones; no name is `defect`.
- **F6** `ruff check`, `ruff format --check` (exact output quoted), `flake8` clean on changed files.
- **F7** 3-10 mutants on changed lines, each killed by the intended assertion (candidates: `status != 0` flipped, owner bit added, `PROTECTED` dropped, `AceFlags` 1, mask `GENERIC_ALL`, `IsValidSid` skipped, invalid-handle value accepted, close dropped on a failure path, link-count check removed, exact read-back loosened to the loader allowlist, thread token used, ACL sized without alignment).
- **F8** Configuration audit complete; `.tmp/secrets-writers/` removed; no process left.
- **F9** Ubuntu run: `not_run` locally (Windows host); the push's Ubuntu CI is canonical.

### 7. Pre-mortem item to test map

Verdicts were checked against the real base and the probes; deviations are marked **corrected**.

| Pre-mortem item | Planned test (tracked unless noted) | Note |
|---|---|---|
| 2.1.1 DWORD convention | `test_restrict_refuses_every_win32_failure` (double: `SetSecurityInfo` returns 5, 2, 1307, 0x80000000; `CreateFileW`, `GetFileInformationByHandle`, `InitializeAcl`, `AddAccessAllowedAceEx`, `CloseHandle` each failing) with the fixed message and no path or code in `str`, `__cause__`, `__context__` | |
| 2.1.2 64-bit truncation | extend `test_the_win32_signature_table_uses_pointer_wide_types_only` to the seven new rows | **corrected:** the table legitimately uses `wstr`/`int`/`uint32`; the assertion is "every handle, pointer and SID parameter is `void_p`/`void_pp`, never `uint32`/`int`", not "only void_p" |
| 2.1.3 ACL sizing | `test_acl_size_is_dword_aligned_and_holds_the_ace` plus Hypothesis `test_acl_sizing_property` (SIDs of 1-15 sub-authorities, valid binary SIDs, real `InitializeAcl`/`AddAccessAllowedAceEx` on Windows; arithmetic-only on Linux): size = 8 + aligned ace, `% 4 == 0`, ACE fits | |
| 2.1.4 LocalFree on a Python buffer | `test_writer_frees_nothing` (double: `LocalFree` never called by the writer, no `LocalFree` in the writer's AST) | **corrected:** pre-mortem's "exactly once per Convert..." applies to the SDDL route, which is not chosen (D1) |
| 2.1.5 SID lifetime | `test_token_buffer_outlives_the_ace_add` (double records SID address live at `AddAccessAllowedAceEx`; freed only after) + mutant | |
| 2.3.5 Hypothesis | covered by the sizing property; plus Hypothesis refusal property: any sequence of one failing call refuses with the fixed text and closes the handle once | |
| 3.1.1 protected flag | `test_security_info_is_exactly_dacl_plus_protected` (double asserts the `SecurityInfo` value) and real `test_purges_inherited_rules` (no `BU`/`AU`/`WD`/inherited ACE) | |
| 3.1.2 owner / group | double asserts owner, group, SACL pointers NULL and bits absent; real `test_owner_and_group_unchanged` | |
| 3.1.3 access mask | `test_ace_mask_is_file_all_access_and_reads_back_fa` (double: mask `0x001F01FF`; real: SDDL `FA`) | `GA` claim untested by design; we never pass `GENERIC_ALL` |
| 3.1.4 ACE flags | double + real: ACE flags 0, no `OI`/`CI`/`ID` | |
| 3.1.5 SY / BA | real `test_no_system_or_administrators_grant_even_when_previously_explicit` (probe 1 state) | parity verified true |
| 3.1.6 deny ACEs | real: pre-existing deny wiped (probe state `deny`); exactly one ACE | |
| 4.1.1 symlink / junction | double: attributes with `0x400` refused and handle closed; real: junction path refused (error 5 seen); real file symlink `skipif` unprivileged, recorded `not_run` | **corrected:** `OPEN_REPARSE_POINT` opens the link itself, so the attribute check, not the open, is the refusal |
| 4.1.2 TOCTOU | `test_target_is_the_inspected_handle` (double: `SetSecurityInfo` receives the handle that `GetFileInformationByHandle` inspected) | name-based re-check is not claimed (U2/U3) |
| 4.1.3 exclusive share / hold | **not applicable as written** (`dwShareMode=0` adds failures and does not pin, U2); replaced by real `test_exclusive_holder_does_not_block_the_write` (U8) | **corrected** |
| 4.1.4 hard link | double (`links` 2) and real `os.link` case: refused, DACL unchanged | policy per question 2 |
| 4.1.5 directory / device | real directory refused; `\\.\NUL`, `CON`: refused with the fixed text (opened handle is a device, not a regular file) | |
| 4.3.4 `os.stat` identity | **not applicable:** no stat comparison (U3) | **corrected** |
| 5.1.1 process token | extend `test_identity_uses_the_process_token_only` to the writer; `OpenThreadToken` absent from the table | |
| 5.1.3 SID lengths | double parameterized on 1, 4, 5, 15 sub-authorities (12-68 bytes): ACL valid, ACE length right; invalid SID (`IsValidSid` 0) refused | |
| 5.3.3 live identity | real: the single ACE's trustee equals `read_current_identity()` | |
| 6.1.1 partial write / cleanup | pin: a failing write unlinks the file and raises `CuratorPinError` (existing path, test repointed); b3: `LauncherError("credential_permissions_refused")` | |
| 6.1.2 mandatory read-back | `test_success_is_never_reported_from_a_status_code` (double: write returns 0, read-back shows an extra `SY` ACE / `WD` ACE / unprotected DACL / no `FA` / trailing text: all refuse) | **corrected:** exact match in the adapter, not `SecretLoader` (U9 circular import); callers keep the loader check |
| 6.1.3 redaction | `test_failures_never_carry_the_path_or_a_win32_code` pattern for the writer, inputs: missing file, `\x00`, lone surrogate, bytes path, empty path, long path, locked | |
| 7.2 differential | `legacy_powershell_acl_writer.py` + real-file differential, four starting states plus the native-then-legacy order | one legacy PowerShell child per module, as in the reader task |
| 8.1.1 Linux import | `test_no_win32_name_is_touched_at_import_time` (existing) extended; mypy x2 | |
| 8.2.2 Linux refusal | `test_off_windows_the_adapter_refuses_without_touching_win32_names` extended to the writer | |
| 8.2.3 POSIX chmod | existing `test_posix_permission_adapter_keeps_owner_only_mode` and the pin POSIX tests; AST test that both POSIX branches still call `chmod(0o600)` | |
| 9.1 / 9.2 constants | `_CLASSIFIED` update, `test_every_module_level_name_is_classified`; AST test that no module under `src` references `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` | **corrected:** `_MAX_ACL_BYTES = 1024` is replaced by a SID-length check (8..68) and the 16-bit ACL ceiling is not needed (largest ACL is 84 bytes) |
| (new, mine) U4 invalid handle | `test_invalid_handle_value_is_refused` for `None`, `0` and `0xFFFFFFFFFFFFFFFF` | not in the pre-mortem |
| (new, mine) U1 | real `test_file_denying_synchronize_is_refused_with_the_fixed_error` (documents the stricter behaviour; decided by question 1) | |
| (new, mine) struct layout | `ctypes.sizeof(_BY_HANDLE_FILE_INFORMATION) == 52` | |

### 8. Configuration audit (final rows go in the results; this is the Step 0 anticipation)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Grantee, access, protected DACL | none: security invariant (the owner of a secret file, nothing broader) | the invariant above | none | refusal tests (section 7); no override by design | safety-bound |
| `_FILE_ALL_ACCESS = 0x001F01FF` | none | read-back `FA` | none | mask test | safety-bound (the policy "full control of one's own file"); value is an ABI constant |
| `_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000`, `_ACL_REVISION = 2`, `_READ_CONTROL`, `_WRITE_DAC`, `_FILE_READ_ATTRIBUTES`, `_FILE_SHARE_*`, `_OPEN_EXISTING`, `_FILE_FLAG_OPEN_REPARSE_POINT`, `_FILE_ATTRIBUTE_DIRECTORY`, `_FILE_ATTRIBUTE_REPARSE_POINT`, `_INVALID_HANDLE_VALUE` | none | the Win32 ABI | none | signature and value tests | protocol-bound |
| ACL/SID size constants (`_SID_MIN_BYTES`, `_SID_MAX_BYTES`, ACL header 8, fixed ACE part 8) | none | structure layout | none | sizing property, refusal on out-of-range length | protocol-bound |
| `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` | removed from `src` | n/a | n/a | AST test: no `src` reference | removed; test-only copy in the legacy harness (`test-only`) |
| 30 s bound of the legacy harness, PowerShell framing constants | none | n/a | n/a | legacy tests | test-only (moved) |

## Approval and steps (attempt 1)

PM approved the plan: Q1-Q5 all yes (record the SYNCHRONIZE tightening with a test; add a finish-line check that `src`, `scripts` and `tools` name none of the deleted names; list the stale scopes at handoff). No staging or commit. Fix rounds capped at 3.

- **Step 1-2 (adapter), done:** `windows_acl_adapter.py` now has `restrict_file_to_current_user`, `_process_user_sid` (shared token helper; `_current_identity` uses it), `_build_current_user_dacl`, `_require_plain_file`, `_write_current_user_dacl`, `_written_dacl_is_exact`, seven new signature rows and `_ByHandleFileInformation`; the PowerShell helpers and the timeout constant are gone. Real smoke on a scratch file: 0.26 ms, SDDL `D:PAI(A;;FA;;;<sid>)`, second run identical, directory and missing file refused.
- **Step 3 (callers), done:** `b3_cluster_smoke._restrict_windows_file_permissions` and `knowledge_curator_pin._restrict_windows_permissions` call the adapter; `SubprocessError` left both `except` tuples (the pin tuple gained `ValueError`, because the native writer refuses with it and the file must still be unlinked); the POSIX branches are untouched.
- **Step 4 (tests moved), in progress:** new `tests/unit/legacy_powershell.py` (helpers moved verbatim, plus the 30 s constant), `legacy_powershell_acl_writer.py` (one batched legacy child), `legacy_powershell_acl_reader.py` repointed; `FakeWin32` and `_CLASSIFIED` in `test_windows_native_acl.py` updated; `test_b3_acl.py` rewritten for the native writer. Still to repoint: `test_powershell_path_transport.py`, `test_ci_failure_invariants.py`, `test_secrets.py`; pin tests to extend.
- **Step 5:** new `tests/unit/test_windows_acl_writer.py` written (double table of 70 refusal scenarios, properties, AST seams, real-OS tests, four-state differential); not yet run.
- **Progress at the 360K nudge (all done unless marked):** steps 4 and 5 complete; focused Windows runs green (see results); ruff check/format, flake8, mypy win32 + linux clean; 14 mutants killed (M01 survived once because the read-back masked a bad status; the double now applies the DACL on an error so only the status check can refuse, then killed). **Remaining:** docs (`deployment.md` and the note index done; still `docs/note/R3-secrets-dacl.md` writer section + "Not proven", `implementation-notes.md` entry), final focused run on final bytes, cleanup of `.tmp/secrets-writers/`, results section below.
- **Probe facts (deleted, for the record):** `NUL`, `\\.\NUL`, `CON`, `\\.\CON`, `\\.\PhysicalDrive0`, `C:` all fail the open with 5, `COM1` with 2: a device is refused at the open, before any write.

## Attempt 1 results

Docs done once: `docs/note/R3-secrets-dacl.md` (writer section, "Not proven"), its index row, `docs/deployment.md`, `implementation-notes.md`. Nothing staged or committed.

### Checks (final bytes, Windows, project `.venv`, `-n 2`, through `test_slot.py`)

| Check | Result |
|---|---|
| Writer, native ACL, secrets, b3 ACL, path transport, CI invariants, curator pin | 558 passed, 4 skipped (no symlink privilege x2, POSIX mode bits x2) |
| Open-first, SDDL policy, identity binding, b3 smoke, b3 response boundary, evidence hash scopes, b3 correction setup | 758 passed, 5 skipped (POSIX modes, symlink probe, linux ownership), 1 warning |
| Hypothesis `explore` profile | passed on the previous bytes; only the double and tests changed since, the properties did not; not rerun |
| `ruff check` (13 changed Python files) | `All checks passed!` |
| `ruff format --check` | `13 files already formatted` |
| `flake8` | exit 0, no output |
| `mypy` win32 and linux | clean on the adapter and callers, run before the test-only edits; the adapter is unchanged since; not rerun |
| Full suite, Ubuntu CI | `not_run`: worktrees never run the full suite; the push's CI is canonical |

### Mutants (scratch copy, focused tests only)

14 of 14 killed after one strengthening: M01 status check (survived once, because the read-back masked a bad status; the double now applies the DACL on an error, so only the status check can refuse; then killed), M02 protected flag dropped, M03 owner bit added, M04 generic-all mask, M06 `IsValidSid` skipped, M07 `INVALID_HANDLE_VALUE` accepted, M08 link count unchecked, M09 reparse point unchecked, M10 read-back loosened to a prefix, M11 ACL not DWORD aligned, M12 close failure ignored, M13 structured alias accepted, M14 read-back skipped, M19 pin ignores `ValueError`. The numbers are the runner's labels (M05 and M15-M18 were never defined); the list is every mutant run. Scratch removed.

### Configuration audit (final)

| Value | Config path | Validation | Profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Grantee (process-token SID), access, protected DACL | none: security invariant | exact read-back, `D:P`/`D:PAI` and one ACE | none | refusal table in `test_windows_acl_writer.py`; no override by design | safety-bound |
| `_FILE_ALL_ACCESS = 0x001F01FF` | none | read back as `FA` | none | mask test, M04 | safety-bound (ABI value) |
| Flag, share, disposition, attribute and revision constants, `_INVALID_HANDLE_VALUE`, `_SID_MIN_BYTES`/`_SID_MAX_BYTES`, ACL header 8, ACE fixed part 8, `_ByHandleFileInformation` (52 bytes) | none | Win32 ABI | none | signature, value, sizing-property and invalid-SID tests | protocol-bound |
| `_WRITTEN_DACL_FLAGS` (`P`, `PAI`), the fixed refusal messages | none | read-back | none | refusal tests | safety-bound |
| `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` | deleted from `src` | AST and grep tests | n/a | `test_the_adapter_module_names_no_powershell_and_the_deleted_helpers_are_gone` | test-only copy in `tests/unit/legacy_powershell.py` |
| Legacy 30 s bound, PowerShell framing | none | n/a | n/a | legacy differential and reader tests | test-only (moved) |

No `defect` literal; no user or deployment choice added. `_CLASSIFIED` in `test_windows_native_acl.py` carries the new names.

### Deviations and stale evidence

- **Stale scopes (Q5, not regenerated):** the four builders that hash `windows_acl_adapter.py`: `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`.
- **Finish-line grep:** `src` has no `powershell` (any case); no deleted name appears in `src`, `scripts` or `tools`. `scripts/` and `tools/` still name PowerShell in unrelated agent-workflow tooling (tool guard and monitor tests, `agy-runner` scripts, the `r3_e2e` README snippets, `settings.example.json`), none a DACL writer, so none was changed.
- **Tightenings (Q1, Q2, pending user review):** `SYNCHRONIZE` denied to the own user, a reparse point, a directory or a link count other than 1 now fail closed.

### `not_run`

Ubuntu CI import and run (canonical on the push); a real file-symlink refusal (no privilege here, attributes double used); elevated, domain and gMSA tokens (synthetic SIDs only); full Windows suite (worktree rule); Hypothesis `explore` and mypy rerun on the last test-only edits (unchanged production code).

### Handoff

- **Current status:** attempt 1 complete and self-reviewed; ready for review. No fix round used.
- **What was already done:** adapter writer, both callers, legacy harness moved to tests, new writer tests with a four-state differential, 13 mutants, docs once.
- **What the next agent must do:** review the delta (`windows_acl_adapter.py`, the two callers, `test_windows_acl_writer.py`), run the Ubuntu CI on the push, commit (the PM), requalify the four stale evidence scopes when their owners next run.
- **What must not be repeated:** the probes (device names, `SYNCHRONIZE` deny, name pinning, `st_dev` mismatch, `INVALID_HANDLE_VALUE`) and the mutant sweep; the results above stand unless the adapter changes.
