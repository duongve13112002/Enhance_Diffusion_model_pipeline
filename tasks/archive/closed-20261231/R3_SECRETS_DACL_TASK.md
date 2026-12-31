> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SECRETS-DACL: native Win32 ACL read replaces the per-load PowerShell probe (decisions 130, 315, 336; R-135, R-198; security, high-risk)

No requirement row names the loader's ACL policy; the owning rules are CLAUDE.md section 6 (Secrets), R-135 (Windows and Linux supported) and R-198 (credential location). Cause: [R3_CI_FIX15_TASK.md](R3_CI_FIX15_TASK.md) failure 1 (`test_b3_response_boundary`, probe hit 30 s).

## Task brief

- **Task name:** R3-SECRETS-DACL. **Role:** Sonnet implementer (Sonnet 5.5, `claude-sonnet-5-5`), fresh session. Reasoning effort not set by the brief; none claimed.
- **Worktree:** `.tmp/worktrees/r3-secrets-dacl`, branch `r3-secrets-dacl-20261017`, base `1577dfd3`. **Preloaded skills:** none in Step 0 (`config-audit`, `handoff-report` are read at build time).
- **Current status:** attempt 1 built and self-reviewed; results in [Attempt 1 results](#attempt-1-results). Waiting for PM review; nothing staged or committed.
- **What was already done:** Step 0 (approved), then the build below. Throwaway probes lived under `.tmp/secrets-dacl/` (deleted at handoff, results quoted here).
- **What the next agent must do:** review the delta; run the Ubuntu CI of the push; decide the open points in the results section. **What must not be repeated:** the Windows focused run and the mutants (run once, on these bytes).
- **Goal:** on Windows read the file SDDL, the current SID and its SDDL spelling in-process through stdlib `ctypes`; same verdict for every SDDL; POSIX unchanged; Linux imports; mypy clean on win32 and linux; no new dependency.
- **Done check:** [Finish line](#finish-line). **Scope:** `src/image_correction/secrets.py`, `src/image_correction/windows_acl_adapter.py`, tests named below, docs at acceptance; plus two import lines in the writers only if Q2 is approved. **Run limit:** no network, GPU, paid calls, Git writes. **Trivial:** no.
- **Constraints:** never read `.secrets` contents or real ACLs; scratch ACL changes only on files the test created.
- **What must not be repeated:** widening or retrying the 30 s timeout (CI-FIX15); trusting a pre-mortem verdict without running it (four are wrong, below).
- **Ignored evidence paths:** `.tmp/agy-work/secrets-dacl-pm/REVIEW.md` (pre-mortem, Git-ignored); `.tmp/secrets-dacl/` probe output (deleted; numbers quoted here).

### Research required before code

Each Win32 function: signature, ownership and free rule, error convention (table below). Python `ctypes` behaviour at 3.12.10. Behaviour that the design leans on is proven by experiment on this host, not only cited.

### Configuration impact

**No deployment or user choice is added or changed.** Removed: `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS` from `secrets.py` (no child process remains on the read path). It is still used by the two PowerShell DACL *writers*, so it moves (Q2). `SecretLoader.max_bytes` stays a validated parameter. The owner and trustee allowlists stay `safety-bound`. Literal classes are in the audit below. No profile, schema or example changes, so no override or refusal test applies; each new refusal path has a refusal test instead.

## Step 0

### 1. Unknowns and failure modes (ranked)

| # | Finding | Evidence |
|---|---|---|
| U1 | **Evidence staleness.** `secrets.py` and `windows_acl_adapter.py` are in the hashed scopes of `flux2_private_http.py:266/268`, `gemini_reference_smoke.py:456/458`, `gemini_smoke.py:859`, `images_edit_served_evidence.py:207/273`, `qwen21_qualification.py:378/380`. Changing them stales every evidence report bound to those scopes (LESSONS "Evidence binds an implementation"). The writers are not hashed. | grep |
| U2 | **The pre-mortem is wrong in places that would become false tests** (all run against the base validator): F04, F05, F28 expected ACCEPT but the base **refuses** (`S-1-5-21-500` has no three-part domain, so the `LA` alias does not bind; with `S-1-5-21-1-2-3-500` it accepts). F09 (empty DACL `D:P`) expected REFUSE but base **accepts** (no ACE grants anything, and the validator never requires a current-user grant). "Byte-for-byte SDDL equivalence" is false (see U3). "Malformed SDDL strictly returns False" is false (`O:BAG:BAD:garbage` is accepted). "`__context__` is None" is false (`raise ... from None` keeps `__context__`, sets `__suppress_context__`). "Remove the timeout" ignores the two writers. Thread-token-first conflicts with parity (D2). | probe 3 |
| U3 | **Native SDDL differs from `Get-Acl` SDDL in ACE order only.** After `icacls /grant *S-1-5-32-545:(R)` native gave `(BU)(WD)(SY)(user)` and PowerShell gave `(WD)(SY)(BU)(user)`; every other state (inherited, protected, +WD) was byte-identical, owner and group identical. The validator iterates every ACE, so order cannot change a verdict; the differential compares the ACE multiset and the verdict, not bytes. | probe 1 |
| U4 | **Validator fails open on strings the OS never emits** (unknown ACE type `ZZ` to `WD`; unparsable group `(A;FR;WD)`; text after `D:`). Pre-existing. **Fixed in attempt 1 by PM decision (Q4)**; one more fail-open that the OS *can* emit was found while building the oracle (results, "Verdict changes"). | probe 3 |
| U5 | **Test seams.** `SecretLoader._read_windows_security(path) -> (sddl, sid, token)` is patched by autouse fixtures in `test_secrets.py`, `test_b3_cluster_smoke.py`, `test_knowledge_auto_bundle_service.py`, `test_knowledge_concept_composition.py`, `test_powershell_path_transport.py:246`; `_validate_permissions(path)` by `test_b3_acl.py:108,154`. Both signatures stay. | grep |
| U6 | Not testable here: Linux import and Ubuntu run (the push's Ubuntu CI is canonical; local proxies: `mypy --platform linux`, AST and platform-patched tests); domain, gMSA, UAC-elevated identities (covered by synthetic SIDs and recorded token tables, not live). | env |
| U7 | Long paths work natively here (442-character plain path, code 0) and with the old probe, but depend on the host's long-path setting; CI is unproven. Test asserts "SDDL or the fixed refusal, never another failure". | probe 1 |
| U8 | The two writers still start PowerShell per call (`b3_cluster_smoke.py:395-431`, `knowledge_curator_pin.py:209-236`): same CI exposure, **shared bug class**, out of scope; follow-up task proposed (native `SetNamedSecurityInfoW`). | read |

### 2. Questions (at most 5, ranked, each with a proposed answer)

1. **Hash scopes (U1):** accept that merging this stales the five evidence builders until their next requalification? *Proposal: yes; I regenerate no evidence, the PM times the merge.*
2. **Timeout constant (U2/U8):** move it to `windows_acl_adapter.py` as `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS = 30.0` (`safety-bound`, writers only) and change one import and one keyword line in each of `b3_cluster_smoke.py` and `knowledge_curator_pin.py`? *Proposal: yes. Alternative: leave a misnamed constant in `secrets.py` that it no longer uses.*
3. **Docs fetch:** may attempt 1 fetch the Microsoft Learn pages in the research table (read-only, before code) to turn "documented, cited, not re-fetched" into "documented, read raw"? *Proposal: yes.*
4. **Validator fail-open (U4):** leave it (same-verdict rule) and open `R3-SECRETS-VALIDATOR` (default-deny unknown ACE type, unparsable group, text after the DACL), or tighten now? *Proposal: leave and open the follow-up; the native reader only feeds OS-generated SDDL.*
5. **Pinning (D1):** confirm Windows-only open-first pinning in `load()`; POSIX stays byte-for-byte (its mode-check-then-open window is the same class; a one-line `os.fstat` fix is a separate task). *Proposal: yes.*

### 3. Decisions

**D1. Handle versus name: open the file first, hold it, attest by name, cross-check identity (Windows only).**
- Name-only (a) leaves a gap between the ACL read and the byte read; a pure handle design (c) needs `GetSecurityInfo` plumbing that breaks the five patched seams (U5).
- Experiment: while a Python `open(path, "rb")` handle is held, `os.remove` and `os.rename` are refused (WinError 32), `os.replace` over it and renaming its parent directory are refused (WinError 5). So after the open, the name cannot be re-pointed on this host, and the name-based attest reads the same object the handle holds.
- Backstop independent of sharing semantics: after the attest, `os.fstat(handle)` and `os.stat(path)` must agree on non-zero `(st_dev, st_ino)` (verified equal on this host); otherwise refuse.
- `load()` flow on Windows: `_validate_path` (unchanged) -> open -> `_validate_permissions(path)` (seam unchanged, now native) -> identity check -> read from that handle. `validate_file` (no read; another library opens the file) stays name-based and keeps its residual window, documented.
- The `_validate_path` to open gap (name checks, then open) remains in every design; it is bounded by the attest-after-open: whatever object was opened is the one attested and read. A symlink or junction swapped in after `_validate_path` is a containment question, not an ACL one (test 3.2 records today's behaviour).

**D2. Process token, not thread token.**
- The old probe was a child process: it inherits the primary (process) token, never a thread's impersonation token, so the process token is parity.
- The loader asks "which principal is this service"; a thread token is a client's identity while impersonating, and trusting it would let the policy bless the client.
- If a thread impersonates anyway, the later read runs under that thread token; the OS denies it unless that identity is in the already allowlisted DACL, so it fails closed (`PermissionError` -> `stage=read`).
- Experiment: `OpenThreadToken` on this non-impersonating thread returns error 1008 (so thread-first would only add a branch). `OpenThreadToken` is therefore not bound at all; a test asserts it.

**D3. `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS`, PowerShell helpers, their tests.**
- Read path: no subprocess, no environment, no cwd, no PATH, no timeout. `secrets.py` loses `subprocess`, the constant and every `windows_acl_adapter` PowerShell import. `load()` stops catching `subprocess.SubprocessError`; nothing on its path raises it (the native adapter raises only `ValueError`, `OSError` from the file open, `UnicodeError` stays caught).
- Constant: moved and renamed per Q2 (value unchanged, writers only).
- Helpers `trusted_powershell*`, `encode_powershell_path`, `POWERSHELL_*` **stay**: both writers use them. Their tests stay.
- Tests tied to the deleted read: retired `test_secrets.py::test_acl_probe_resolves_native_powershell_independently_of_path`, `::test_acl_adapter_never_falls_back`, `::test_windows_acl_probe_passes_only_the_path_through_stdin`, `::test_native_acl_ignores_spoofed_environment` (its `sddl, sid = ...` unpacks three values into two, so it always returns early through `except ValueError`: it never checked anything); successors below. Edited: `test_powershell_path_transport.py` (loader parts of the unencodable-path test and of `test_every_powershell_call_site...`, the sweep drops `secrets.py` from the allowed set), `test_windows_acl_probe_failures_are_redacted` (retargeted to native failure classes).

**D4. Parity proof.** (1) Recorded fixtures: 28 pre-mortem rows re-derived against the base validator (F04, F05, F09, F28 corrected, each with the reason), and four recorded legacy SDDL states with the user SID as a placeholder. (2) Validator differential: Hypothesis builds SDDL from a structured model (owner, ACE list) and an independent oracle computes the verdict from the model, not from parsing; plus ACE-permutation invariance (the U3 reason order is irrelevant). (3) Reader differential, Windows-only: a test-only copy of the old PowerShell reader under `tests/` (120 s bound, one file, four ACL states) against the native reader: identity triple equal, owner, group, flags and ACE multiset equal, verdict equal. (4) Native owner-alias spelling versus .NET for 15 fixed SIDs: all identical (probe 2: `S-1-5-18 SY`, `-19 LS`, `-20 NS`, `S-1-5-32-544 BA`, `-545 BU`, `S-1-1-0 WD`, `S-1-3-0 CO`, `S-1-3-4 OW`, `S-1-5-11 AU`; `S-1-5-21-111-222-333-500/-501/-502/-512/-1001` and `S-1-5-80-1-2-3-4-5` stay canonical, so `LA` and `LG` bind only for the machine's own domain SID).

### 4. Research evidence

Microsoft pages were **fetched in attempt 1** (Q3, read-only, through the fetch tool's summarizer, so "summary" not "raw"); the Class column below says `documented, fetched` where the page confirmed the contract. The only page statements that differed from the host are listed under "Findings that changed the code" in the results. Experiments ran on this host (Windows 11 10.0.26200, Python 3.12.10 x64) through the project `.venv`.

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| `GetNamedSecurityInfoW`: signature, free rule, error convention | learn.microsoft.com `win32/api/aclapi/nf-aclapi-getnamedsecurityinfow` | summary (fetched) | `DWORD f(LPCWSTR, SE_OBJECT_TYPE, SECURITY_INFORMATION, PSID*, PSID*, PACL*, PACL*, PSECURITY_DESCRIPTOR*)`. Returns `ERROR_SUCCESS` (0) or a Win32 error code **directly** (not via `GetLastError`). Only `*ppSecurityDescriptor` is freed, with `LocalFree`; owner, group, DACL pointers point inside it. Probe: success 0, missing file 2. SACL needs `SeSecurityPrivilege`, so request exactly `OWNER\|GROUP\|DACL` (7). | documented, fetched + experiment |
| `ConvertSecurityDescriptorToStringSecurityDescriptorW` | `.../sddl/nf-sddl-convertsecuritydescriptortostringsecuritydescriptorw` | summary (fetched) | `BOOL f(PSECURITY_DESCRIPTOR, DWORD rev, SECURITY_INFORMATION, LPWSTR*, PULONG)`; revision must be 1; failure 0 with `GetLastError`; string freed with `LocalFree`; the length out-parameter may be NULL (probe: accepted). Probe: NULL DACL -> `D:NO_ACCESS_CONTROL`, empty DACL -> `D:`, no DACL -> no `D:`; these match the validator's keys. | documented, fetched + experiment |
| `ConvertSidToStringSidW` | `.../sddl/nf-sddl-convertsidtostringsidw` | summary (fetched) | `BOOL f(PSID, LPWSTR*)`; `LocalFree` the string; pure in-memory formatting (no DC call). Probe: current SID -> canonical text. | documented, fetched + experiment |
| `OpenProcessToken`, `GetCurrentProcess`, `CloseHandle` | `.../processthreadsapi/nf-processthreadsapi-openprocesstoken`, `...-getcurrentprocess`, `.../handleapi/nf-handleapi-closehandle` | summary (fetched) | `BOOL f(HANDLE, DWORD, PHANDLE)`; `TOKEN_QUERY` = 0x0008; `GetCurrentProcess` returns pseudo-handle -1 (no close); the token handle needs `CloseHandle` (BOOL). `restype` of `GetCurrentProcess` must be `c_void_p`. | documented, fetched + experiment |
| `GetTokenInformation(TokenUser)` | `.../securitybaseapi/nf-securitybaseapi-gettokeninformation` | summary (fetched) | `BOOL f(HANDLE, TOKEN_INFORMATION_CLASS, LPVOID, DWORD, PDWORD)`; `TokenUser` = 1; first call with size 0 fails with `ERROR_INSUFFICIENT_BUFFER` (122) and the needed length; `TOKEN_USER.User.Sid` points **into the caller's buffer**, so the buffer outlives every use of the SID. Probe: first call error 122 observed. | documented, fetched + experiment |
| `InitializeSecurityDescriptor`, `SetSecurityDescriptorOwner` | `.../securitybaseapi/nf-securitybaseapi-initializesecuritydescriptor`, `...-setsecuritydescriptorowner` | summary (fetched) | `BOOL`; revision 1; the owner SID is **referenced, not copied** (keep the token buffer alive until the string conversion returns); a 64-byte buffer holds an absolute SD (minimum is 40 on x64). Probe: alias derivation equals .NET for 15 SIDs. | documented, fetched + experiment |
| `LocalFree` | `.../winbase/nf-winbase-localfree` | summary (fetched) | `HLOCAL f(HLOCAL)`: NULL on success, the handle on failure. Probe: NULL every time. Freed roots per read: SD, SDDL string, SID string, owner SDDL string. | documented, fetched + experiment |
| `ctypes` loading, last error, pointer types | `Lib/ctypes/__init__.py` of the venv's base Python 3.12.10 | read raw (lines 343-365, 411, 482) | `CDLL.__init__(name, mode, handle, use_errno, use_last_error, winmode)`, `WinDLL` exists only on win32; `winmode` replaces `mode` (already used by `windows_acl_adapter._system_directory`). Handles and pointers use `c_void_p` (a `c_ulong` is 32-bit on Windows); an output string pointer typed `c_void_p` keeps the address for `LocalFree`. | source-verified |
| Held-handle semantics | probe 1 (Python 3.12.10, local NTFS) | experiment | delete 32, rename 32, replace-over 5, parent rename 5. NTFS local only; the identity cross-check is the backstop. | experiment |
| `os.fstat` identity | probe 1 | experiment | `(st_dev, st_ino)` equal and non-zero for handle and path. | experiment |
| Thread token | probe 1 | experiment | `OpenThreadToken` on a non-impersonating thread -> 1008. Not used (D2). | experiment |
| Native versus legacy SDDL | probe 1 (2 files x 4 ACL states, one with a non-ASCII name) | experiment | identical except ACE order (U3); identity triple identical; verdicts identical in all 8; legacy 135-170 ms warm, native two reads 0.1-0.9 ms; 200 full native reads (SDDL + identity) averaged 0.03 ms. | experiment |

Ownership summary used by the plan: **one root pointer per allocator call, freed once in `finally`; never free `ppsidOwner`/`ppDacl`; never free `TOKEN_USER.Sid`; close the token handle once.**

### 5. Fail-closed allowlist invariant

On Windows a credential is accepted only if **all** hold; anything not listed refuses with a fixed `ValueError("Secret ACL could not be verified.")` (or the unchanged `"Secret permissions are too broad."`), never carrying a path, account, SID or Win32 code:

1. `sys.platform == "win32"` and every call returned its documented success value (DWORD == 0; BOOL != 0; `LocalFree`/`CloseHandle` clean; sizing call failed with exactly 122; token length consistent between calls). Any exception class from `ctypes` is refused too.
2. The file SDDL is requested as exactly `OWNER|GROUP|DACL`, is printable ASCII, has the length the OS reported, and contains `D:` and not `D:NO_ACCESS_CONTROL`.
3. The owner is in {current identity spellings, `SY`, `BA`, `S-1-5-18`, `S-1-5-32-544`}; every allow ACE (`A`, `OA`, `XA`, `ZA`) names a trustee in that set plus `CO`, `OW`, `S-1-3-0`, `S-1-3-4` (validator unchanged).
4. The current identity is the **process-token** user SID in canonical form; an alias spelling binds only when the OS conversion of that SID produced it and the SID has the alias's fixed shape (`_current_identity_tokens` unchanged).
5. (Windows `load()`) the bytes come from the handle opened before the attest, and its `(st_dev, st_ino)` equals the attested path's, both non-zero.
6. The read path starts no process and consults no environment, PATH or working directory; importing the modules touches no Win32 name on POSIX.

### 6. Plan

**Exists:** PowerShell reader `secrets.py:165-201`; unchanged validator `:203-247`; adapter with `_system_directory` (ctypes pattern, `sys.platform` guard). **Missing:** the native binding table, the reader, the pinning in `load()`, the tests.

Steps (two task-file lines each at build time):
1. Tests first, tracked, failing against base where meaningful: fixture verdict table; Hypothesis oracle and permutation properties; seam and AST tests.
2. Adapter: declarative `_SIGNATURES` table (defined on every platform so Linux can test it), lazy lock-guarded binder behind `if sys.platform != "win32": raise`, `read_file_security(path)`, `read_current_identity()`, one `_free` helper, only `c_void_p`/`c_wchar_p`/`c_int`/`c_uint32`.
3. `secrets.py`: `_read_windows_security` composes the two, keeps the `"D:" in sddl` and `_current_identity_tokens(...) is not None` gates; `load()` pinning (D1); drop `subprocess` and the constant.
4. Move the constant (Q2); update the two writers' import lines.
5. Retire and edit the tests listed in D3; add the real-OS tests.
6. Self-review, mypy x2, ruff x3, focused pytest, 3-10 mutants, docs once (a `docs/note/` entry with the research table and its index row, plus the docs that mention the ACL probe, found by grep at acceptance), cleanup.

#### Finish line

- **F1** `rg -n "subprocess|powershell|PowerShell|_WINDOWS_ACL_PROBE" src/image_correction/secrets.py` prints nothing; `rg "_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS" src tests` prints nothing (if Q2 yes).
- **F2** `mypy` (no arguments) exit 0 with `--platform win32` and with `--platform linux`.
- **F3** Windows focused run passes: `test_secrets.py`, `test_windows_native_acl.py` (new), `test_b3_acl.py`, `test_powershell_path_transport.py`, `test_ci_failure_invariants.py`, `test_b3_cluster_smoke.py`, `test_b3_response_boundary.py`, `test_evidence_hash_scopes.py`, with the derandomized `ci` Hypothesis profile and one `--hypothesis-profile=explore` pass of the new properties.
- **F4** Differential: all recorded fixtures, the live reader differential (identity triple, owner, group, flags, ACE multiset, verdict) and the 15-SID alias table pass.
- **F5** `test_native_read_starts_no_process` (patches `subprocess.Popen` and `os.system` to raise during the read) passes; measured native read time reported next to the 135-170 ms legacy figure.
- **F6** `ruff check`, `ruff format --check` (exact output quoted), `flake8` clean on changed files.
- **F7** 3-10 mutants on changed lines, each killed by the intended assertion (candidates: `!= 0` flipped on the DWORD, SACL bit added, `LocalFree` dropped, owner pointer freed, thread token used, 122 check removed, ASCII check removed, identity cross-check removed, token buffer freed early).
- **F8** Configuration audit rows below complete; `.tmp/secrets-dacl/` removed; no process left.
- **F9** Ubuntu run: `not_run` locally (reason: Windows host); the push's Ubuntu CI is the canonical check.

### 7. Pre-mortem item to test map

| Pre-mortem item | Planned test (tracked unless noted) | Note |
|---|---|---|
| 1.1 DWORD error codes | `test_native_read_refuses_every_win32_failure` (labelled call-table double; codes 2, 3, 5, 206, 1314, high-bit value) + real missing file | |
| 1.2 pointer widths | `test_win32_signature_table_uses_pointer_wide_types` (table, all platforms) | table check, not `sizeof` |
| 1.3 `LocalFree` ownership | `test_every_root_allocation_is_freed_once_and_no_subpointer` (success and each failure point) | also covers token handle `CloseHandle` once |
| 1.4 two-stage token | `test_token_user_sizing_protocol_fails_closed` (first call succeeds, error != 122, second call fails, length 0, length grows) | |
| 1.4 struct layout | real test: `TOKEN_USER` SID round-trips to the live SID | Windows |
| 2.1 SACL trap | `test_security_information_requested_is_exactly_owner_group_dacl` | records call args |
| 2.1 missing owner | covered by fixture F08 and the owner property | |
| 2.2 NULL, empty, absent DACL | real Windows test building them with `SetSecurityDescriptorDacl`: `D:NO_ACCESS_CONTROL` refuse, `D:` accept (F09), absent refuse | recorded from probe 1 |
| 2.3 inherited, 2.4 object and callback ACEs, 2.5 deny | fixtures F20-F23 plus a Hypothesis property: any allow-type ACE with a foreign trustee refuses at any position | |
| 2.6 alias set | fixtures plus the 15-SID table | |
| 2.7 native alias derivation | `test_native_owner_alias_matches_dotnet_table` (real, Windows, 15 SIDs via test-only `ConvertStringSidToSidW`) | |
| Test 2.1 (property) | adopted, structured grammar | |
| Test 2.2 ("always False") | **replaced**: validator never raises on arbitrary text, and `True` implies the oracle's conditions | U2: original is false |
| 3.1 reparse, hard links | hard link: ACL is per object, documented, no test; reparse: see 3.2 | not applicable as a test: no ACL difference |
| 3.2 8.3 names | extra parameter in `test_rejects_non_secret_or_nested_paths` (`SECRE~1/key`) | |
| 3.3 long paths | `test_long_path_reads_or_refuses_with_the_fixed_error` | U7 |
| 3.4/3.5 TOCTOU | `test_windows_load_pins_the_file_before_the_attest` (delete, rename, replace refused while the seam runs; load still returns the original bytes); `test_identity_mismatch_refuses`; `test_zero_inode_refuses` | |
| 3.5 `validate_file` | stays name-based; documented residual window | not applicable: no read |
| junction test | `test_secrets_directory_junction_outside_root_is_refused` (real `mklink /J`, Windows) | records today's behaviour; a pass-through would be reported as a pre-existing finding |
| 4.1 UAC | not applicable as a test: `TokenUser` identical in both tokens; the BA-only DACL case is covered by a double raising `PermissionError` on open -> `stage=read` | needs an elevated session |
| 4.2 thread token first | **rejected** (D2); `test_thread_token_is_never_opened` | pre-mortem 4.1/4.2 not adopted |
| 4.3 service accounts | `test_service_account_identities_bind` (fake token for `S-1-5-18/19/20`, `S-1-5-80-...`, domain RID 500) | |
| 4.4 domain, DC outage | not applicable: SID formatting is in-memory | cited |
| 5.1 Linux import | AST test (no top-level Win32 name in the two modules); platform-patched `read_file_security` raises the fixed `ValueError`; Ubuntu CI | |
| 5.2 mypy | F2 | |
| 5.3 CI runner identity | `test_live_identity_binds_whatever_the_runner_is` (no RID assumed) | |
| 6.1 redaction at every call point | `test_failure_redaction_at_every_win32_call_point` (`caplog` + `str`/`repr`/`args`) | |
| 6.2 traceback | `test_secret_load_error_hides_its_cause` asserts `__cause__ is None and __suppress_context__` | U2: `__context__` stays set |
| 7 fixtures F01-F28 | `test_recorded_sddl_fixture_verdicts` with F04, F05, F09, F28 corrected | U2 |
| 7.3 differential fuzz | `test_validator_matches_the_oracle` (Hypothesis) + live reader differential | D4 |
| 8.1 literal classification | `test_module_literals_are_classified` (AST over both modules against a classification table in the test) | |
| 8.2 timeout removed | `test_read_path_has_no_timeout_or_process` | |
| Added: ctypes exceptions | `test_ctypes_errors_become_the_fixed_refusal` (embedded NUL, `ArgumentError`, `OverflowError`) | not in pre-mortem |
| Added: SDDL shape | `test_every_file_read_failure_is_the_fixed_refusal_and_leaks_nothing[string_longer_than_reported, non_ascii_text, length_*]` | the reported length is an upper bound (results), so the planned equality test became a bound test |
| Added: concurrency | `test_concurrent_reads_share_one_binding` (16 threads, real, Windows) | lazy binder |
| Added: no process | F5 test | |

### 8. Configuration audit (final rows are in the results section; this table is the Step 0 anticipation)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| `SecretLoader.max_bytes` | constructor argument | positive `int` (unchanged) | existing | existing | configurable |
| Win32 constants (`SE_FILE_OBJECT` 1, info mask 7, SDDL revision 1, `TOKEN_QUERY` 8, `TokenUser` 1, errors 0/122) | none (fixed by the Win32 ABI) | n/a | n/a | refusal tests above | protocol-bound |
| `_LOAD_LIBRARY_SEARCH_SYSTEM32` 0x800, `_PATH_CHARACTERS` 32768 | none | n/a | n/a | existing system-directory tests | protocol-bound |
| SDDL and SID regexes, `_WINDOWS_ALLOW_ACE_TYPES` | none | n/a | n/a | fixtures, properties | protocol-bound (patterns), safety-bound (allow types) |
| Owner and trustee allowlists, `_CURRENT_IDENTITY_ALIASES` | none (security invariant) | n/a | n/a | fixtures, alias table | safety-bound |
| DACL write timeout 30.0 s (writers only, Q2) | none (no profile for provisioning scripts) | n/a | n/a | existing `timeout == 30` test | safety-bound |
| No read timeout, no retry, no worker, no cache, no path outside the project | n/a | n/a | n/a | F1, F5 | none retained |

## Steps

PM answers (Step 0 approved): Q1 yes (list the five scopes in the handoff, regenerate nothing); Q2 yes (constant moved and renamed, writers' imports changed, no native writer); Q3 yes (learn.microsoft.com read-only); **Q4 tighten the validator now** (default-deny unknown ACE type, unparsable ACE group, text after the DACL, malformed owner; every OS-emitted string keeps its verdict; record verdict changes); **Q5 fix POSIX too** (open first, `os.fstat` mode on the held descriptor, read from it; `validate_file` stays by name; POSIX tests that run on Linux CI plus a monkeypatched one that runs everywhere). Fix rounds capped at 3. Do not stage or commit.

Progress log (attempt 1):
- Docs fetched (10 pages, read via the fetch tool's summarizer, then recorded in the Research evidence rows below as `documented, fetched`). Two findings that change the code: the converter's `StringSecurityDescriptorLen` is only an upper bound (measured 510 for a 489-char file SDDL and exactly 48 for a 48-char owner-only SDDL, so the "== len + 1" idea in the plan is wrong and the check is `len(string) <= reported`); the doc says a present-but-NULL DACL makes the converter fail with `ERROR_INVALID_ACL` while this host returned `D:NO_ACCESS_CONTROL` (the test accepts either, both refuse).
- Built: `windows_acl_adapter.py` native binding table, `read_file_sddl`, `read_current_identity`, `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS`; `secrets.py` rewritten (no subprocess/PowerShell, strict SDDL parser with the single ACE-type table, open-first `load()` on both platforms, `_require_same_file`, `_mode_is_private`); writers' import lines. Smoke: native read of a scratch file 1.16 ms including the first binding.
- Tests built: `test_sddl_policy.py` (86), `test_windows_native_acl.py` (124), `test_secret_loader_open_first.py` (21), helper `legacy_powershell_acl_reader.py`; retired and edited the existing tests as planned (D3). Step lines: (1) wrote the native tests against a labelled call-table double; (2) two fixes were to the tests, not the product (a zero token handle is never opened, `c_uint32` is legitimately 32-bit); (3) loader tests: ordering, same handle, POSIX `fstat` via a patched `os` namespace (runs everywhere), real-POSIX swap tests (gated); (4) mutants: one survivor (identity cross-check) led to three tests, then killed; (5) docs once (note plus index row, `docs/deployment.md`, `implementation-notes.md`).

## Attempt 1 results

**Result:** native read, strict validator and open-first `load()` built; no Git writes. Product files: `windows_acl_adapter.py`, `secrets.py`, and two import lines in `b3_cluster_smoke.py` and `knowledge_curator_pin.py`.

### Checks (each run once on these bytes)

| Check | Result |
|---|---|
| `mypy` (no arguments), `--platform win32` and `--platform linux` | `Success: no issues found in 377 source files` (both, on the final bytes) |
| `ruff format --check` on the 12 changed or new files | `12 files already formatted` (final bytes) |
| `ruff check` (`src` and the changed tests) | `All checks passed!` |
| `flake8` (the 12 files) | three E501 in tests were found and fixed; the final run printed nothing, exit 0 |
| `eol_check.py` | `clean` (it converted three edited test files from CRLF to LF) |
| Windows focused run, `-n 2`: `test_secrets`, `test_windows_native_acl`, `test_sddl_policy`, `test_secret_loader_open_first`, `test_windows_identity_binding`, `test_b3_acl`, `test_powershell_path_transport`, `test_ci_failure_invariants`, `test_b3_cluster_smoke`, `test_b3_response_boundary`, `test_evidence_hash_scopes` | `947 passed, 6 skipped` in 212 s (final bytes) (skips: POSIX-only tests, a POSIX symlink probe, native Linux ownership) |
| `test_b3_response_boundary` alone, warning logs on | `160 passed`; the log holds no `secret_load_refused` and no permission refusal, so the key is no longer refused for ACL-probe reasons |
| `--hypothesis-profile=explore` on `test_sddl_policy.py` | `86 passed` |
| Ubuntu run | `not_run` (Windows host); the push's Ubuntu CI is canonical. Proxies: `mypy --platform linux`, platform-patched tests, an AST test for no top-level Win32 name |
| Real-POSIX loader tests (3) | `not_run` here (skipped on Windows); they run on Ubuntu CI |

Finish line: F1 `rg` of `subprocess|powershell|PowerShell|_WINDOWS_ACL_PROBE` in `secrets.py` finds nothing; `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS` appears in `src` and `tests` only as the string in the negative guard `test_the_read_path_has_no_process_environment_or_timeout`. F2-F4, F6 above. F5 `test_a_native_read_starts_no_process` passes; native read 1.16 ms including the first binding against 135-170 ms for the old probe. F7 below. F8 below. F9 `not_run`.

### Mutants (scratch copy, focused files, 2 workers)

| Mutant | Outcome |
|---|---|
| M1 file status test flipped | killed (`test_double_happy_path_reads_both_values_and_frees_each_root_once`) |
| M2 SACL bit requested | killed (`test_file_security_is_requested_as_exactly_owner_group_dacl`) |
| M3 `LocalFree` dropped | killed (happy path) |
| M4 owner pointer freed too | killed (happy path, bad free) |
| M5 sizing error 122 check removed | killed (`sizing_error_is_invalid_handle`) |
| M6 ASCII check removed | killed (`non_ascii_text`) |
| M7 identity cross-check removed | **survived**, then three tests added (`test_the_loader_read_*`); killed on rerun |
| M8 needed-grows check removed | killed (`needed_grows_between_calls`) |
| M9 deny ACE type granted | killed (`test_ace_type_table_names_every_dacl_type_once`) |
| M10 zero inode accepted | killed (`test_windows_flow_refuses_a_swapped_or_unidentified_file`) |
| M11 POSIX mode read by name | killed (`test_posix_mode_comes_from_the_held_descriptor_not_the_name`) |
| M12 `CloseHandle` dropped | killed (happy path) |
| M13 token access mask changed | killed (real Windows DACL-state test, so a real-OS check) |

Not mutated: thread token (no `OpenThreadToken` binding exists; `test_identity_uses_the_process_token_only` asserts that), early free of the token buffer (the real round-trip and the double's owner-call check cover it; no mutant written).

### Verdict changes (Q4)

Every SDDL string the OS emitted in the tests (11 round-tripped forms, the recorded fixtures, the live real-file states) keeps its verdict. The strict validator refuses these, which the base accepted (`True` in the base; run against the base file `git show 1577dfd3:src/image_correction/secrets.py`):

| Class | Example | Base | New |
|---|---|---|---|
| unknown ACE type to Everyone | `O:BAG:BAD:P(ZZ;;FR;;;WD)` | accepted | refused |
| unparsable ACE group | `P(A;FR;WD)` | accepted | refused |
| text after `D:` or after the ACE list; trailing `S:` section | `D:garbage`, `...(A;;FA;;;U)x` | accepted | refused |
| seven fields in a plain ACE; unterminated ACE; unterminated quote; condition not one group; deny ACE with a malformed trustee | see `_VERDICT_CHANGES` in `test_sddl_policy.py` | accepted | refused |
| **emittable by Windows**: callback ACE with nested or quoted parentheses followed by a broad allow ACE | `(XA;;FA;;;SY;((@USER.a == "x") && (@USER.b == "z")))(A;;FR;;;AU)` | **accepted (fail-open)** | refused |

Unchanged refusals: malformed owner, empty owner, lowercase alias, text after `NO_ACCESS_CONTROL` (the base already refused them). The last row contradicts "every OS-emitted SDDL keeps its verdict": it is a real base defect, and the OS can emit such strings (round-trip tests prove it), so the refusal is intended. Differential over 200000 generated strings: new validator equals the independent oracle in all 200000; the base differs in 5042, all callback conditions with nested or quoted parentheses.

### Findings that changed the code

- The converter's length out-value is an upper bound (510 for a 489-character file SDDL; 48 for a 48-character owner SDDL): the check is `len(text) <= reported`, not equality.
- The page says a present-but-NULL DACL fails with `ERROR_INVALID_ACL`; this host returned `D:NO_ACCESS_CONTROL`. Both refuse; the test accepts either.
- The pre-mortem fixtures F04, F05, F09, F28 expected the opposite of the base verdicts; each is corrected in `test_sddl_policy.py` with its reason.

### Configuration impact and audit

**Configuration impact:** none. No deployment or user value is added or changed; the removed probe timeout had no profile. `SecretLoader.max_bytes` stays a validated parameter (unchanged tests).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| `SecretLoader.max_bytes` | constructor argument | positive `int` | existing | existing | configurable |
| Win32 constants (`_SE_FILE_OBJECT`, `_*_SECURITY_INFORMATION`, `_SDDL_REVISION_1`, `_SECURITY_DESCRIPTOR_REVISION`, `_TOKEN_QUERY`, `_TOKEN_USER_CLASS`, `_ERROR_INSUFFICIENT_BUFFER`) | none (Win32 ABI) | fixed text and failure matrix | n/a | `FILE_FAILURES`, `IDENTITY_FAILURES`, SACL test | protocol-bound |
| `_SECURITY_DESCRIPTOR_BYTES` 64, `_TOKEN_USER_MAX_BYTES` 256, `_MAX_SDDL_CHARACTERS` 2**20 | none | size refusals | n/a | `needed_size_*`, `length_*` | protocol-bound |
| `_KINDS`, `_SIGNATURES`, `_BIND_LOCK`, `_BOUND`, `_ACL_REFUSED`, `_ACL_UNAVAILABLE`, `_PATH_CHARACTERS`, `_LOAD_LIBRARY_SEARCH_SYSTEM32`, `POWERSHELL_PIPE_*`, `POWERSHELL_READ_PATH` | none | table and binding tests | n/a | signature-table, concurrent-binding, existing system-directory tests | protocol-bound |
| `_NATIVE_FAILURES` | none | every listed class becomes the fixed refusal | n/a | ctypes-error conversion test | safety-bound |
| SDDL grammar regexes, `_SID_PATTERN` | none | fixtures, properties, OS round trip | n/a | `test_sddl_policy.py`, round-trip test | protocol-bound |
| `_DACL_ACE_TYPES`, owner and trustee allowlists, `_CURRENT_IDENTITY_ALIASES` | none (security invariant) | one table, completeness test | n/a | fixtures, oracle properties, alias table | safety-bound |
| `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` 30.0 (writers only; reason: it only stops a hung fail-closed DACL write and a cold PowerShell start exceeded 5 s on CI) | none | existing `timeout == 30` writer tests | n/a | existing | safety-bound |
| Log stages `path`, `open`, `permissions`, `read` | none | log tests | n/a | stage tests incl. new `open` | protocol-bound |
| Read timeout, retry, worker, cache, outside-root path | n/a | none exists | n/a | F1, F5 | none retained |
| Literal classification | every module-level name of both modules is classified by `test_every_module_level_name_is_classified`; no `defect` | | | | |

### For the PM

- **Stale evidence scopes (Q1):** `secrets.py` and `windows_acl_adapter.py` are hashed in `flux2_private_http.py`, `gemini_reference_smoke.py`, `gemini_smoke.py`, `images_edit_served_evidence.py` and `qwen21_qualification.py`. Nothing regenerated. No new module was added, so no scope list changed.
- **Follow-ups proposed (not started):** native `SetNamedSecurityInfoW` writers for `b3_cluster_smoke.py` and `knowledge_curator_pin.py` (same CI exposure); `validate_file` keeps its name-based window by design (TLS stack opens the file).
- **Open points:** `.secrets/README.md` is in a directory my permissions deny, so it was neither read nor updated; check whether it mentions the ACL probe. `tasks/LESSONS_LEARNED.md` line 51 still holds the authority-subprocess rule, which stays true for the writers; no lesson added (no recurrence).
- **Cleanup:** `.tmp/secrets-dacl/` removed before handoff; no process started by this task remains.

### Polish round 1

Reviews: [Sonnet](R3_SECRETS_DACL_REVIEW.md) and Gemini, both READY, P3 only. Base `9e13aa5e`. Not staged or committed.

| Finding | Change | Test |
|---|---|---|
| Sonnet F1: flagged NULL DACL (`D:PNO_ACCESS_CONTROL`, `PAI`, `AI`, `AR`) | The base accepted these strings (probe below) and the first-round code refused them only by accident (the next character after the flags was not `(`). `_parse_sddl` now reads the flags first and then recognises `NO_ACCESS_CONTROL` explicitly (no trustees, so the caller refuses); anything after it is still refused. Fixtures F07b-d, four `_VERDICT_CHANGES` rows, the Hypothesis model writes flags before a NULL DACL and the reference grammar accepts them, the real-OS round trip includes the four NULL forms and asserts the refusal | `test_a_null_dacl_is_refused_under_every_flag_spelling` (all 40 spellings of up to three of `P`, `AI`, `AR`) |
| Sonnet F2: non-ASCII callback text | Comment in `_descriptor_text` corrected (SDDL is ASCII except string literals in callback conditions, which the adapter refuses by design); recorded in the verdict table and the note; grammar not widened | `non_ascii_callback_condition` scenario (double), `test_non_ascii_text_in_a_callback_condition_is_refused_by_design`, real-OS `test_the_os_emits_non_ascii_callback_text_and_the_adapter_refuses_it`, a `_VERDICT_CHANGES` row |
| Sonnet F3: PowerShell cold starts in the Windows suite | The legacy reader takes a list of paths and reads them in one child; a module-scoped fixture builds all 2 names x 4 ACL states (8 files, same cumulative states as before), makes the single call and resets every file at teardown. The identity test reuses that call. One child per module (was about 9). `LEGACY_PROBE_TIMEOUT_SECONDS = 120.0` stays, classified `test-only` in its comment | the same 8 differential cases and the identity test, now fed by the fixture |
| Gemini F-02: empty condition `()` | `_is_one_group` requires a non-empty group. While writing the test I found that it also accepted text that does not start with `(` (for example `a(b)`); it now refuses that too (a sibling form of the same class: "exactly one group") | `test_a_callback_condition_is_exactly_one_non_empty_group` (13 cases), `test_a_callback_ace_with_a_malformed_condition_refuses_the_descriptor`, two `_VERDICT_CHANGES` rows |

Base versus new (base file from `git show 1577dfd3`): `D:PNO_ACCESS_CONTROL`, `D:PAINO_ACCESS_CONTROL`, `D:AINO_ACCESS_CONTROL`, `D:ARNO_ACCESS_CONTROL`, the non-ASCII callback literal, `(XA;;FR;;;SY;())` and `(XA;;FR;;;SY;a(b))`: base accepted all seven, new refuses all seven. The plain `D:NO_ACCESS_CONTROL` was already refused by both.

Residuals recorded, not changed (decision: leave as is):
- **Gemini F-01:** if a `CloseHandle` fails while an earlier error is already unwinding, the `finally` sets `closed` but the active refusal propagates. The caller gets the same fixed refusal either way, so fail-closed holds.
- **Gemini F-03:** a Windows filesystem that reports `st_dev` or `st_ino` as 0 makes `load()` refuse (intentional identity cross-check; NTFS is the supported volume; covered by the zero-identity tests).

Checks (once, on these bytes):

| Check | Result |
|---|---|
| `test_windows_native_acl`, `test_sddl_policy`, `test_secrets`, `test_secret_loader_open_first`, `test_windows_identity_binding`, `test_b3_acl`, `test_powershell_path_transport` through `test_slot`, `-n 2` | `479 passed, 4 skipped` in 19.6 s (skips: POSIX-only) |
| `--hypothesis-profile=explore` on `test_sddl_policy.py` | `155 passed` |
| `ruff format` on the five changed files, `ruff check`, `flake8` | `5 files left unchanged`; `All checks passed!`; flake8 exit 0 |
| `mypy`, `--platform win32` and `--platform linux` | `Success: no issues found in 377 source files` (both) |
| `eol_check.py` | `clean` |
| Mutants (scratch copy, the two changed test files) | P1 empty-condition check removed: killed (`test_recorded_verdict_changes_are_all_refusals[empty callback condition]`); P2 NULL DACL recognised only without flags: killed (`test_a_null_dacl_is_refused_under_every_flag_spelling[PPAI]`); P3 start-with-`(` check removed: killed (`...[condition not starting with a parenthesis]`) |
| Not rerun | the full 11-file focused run, `test_b3_cluster_smoke`, `test_b3_response_boundary`, `test_ci_failure_invariants`, `test_evidence_hash_scopes` (the delta touches only `secrets.py` parser branches, one comment, and tests; no suspicion); Ubuntu CI and the real-POSIX tests stay `not_run` |

Configuration audit: unchanged (no deployment or user value, no new module-level name in `secrets.py` or `windows_acl_adapter.py`; the classification test still passes). Evidence scopes: `secrets.py` and `windows_acl_adapter.py` changed again, same five stale builders as in the results.
