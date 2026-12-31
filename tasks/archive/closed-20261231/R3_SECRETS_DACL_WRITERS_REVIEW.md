> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SECRETS-DACL-WRITERS attempt 1: Sonnet review (decisions 112, 130, 419; security, high-risk; R-135, R-198)

Reviewer: fresh Sonnet 5.5 (`claude-sonnet-5-5`), read-only. Delta `2f9b8301..4e50e84d`, worktree `r3-secrets-writers`. Reasoning effort not set by the brief; none claimed. Step 0: read-only role, so the analysis sits here: no unknowns blocked the review; the questions (Q1-Q5) were already answered by the PM.

## Verdict: READY

No P0, P1 or P2. Two P3 notes (nonblocking). Every check below was run once on the delta bytes.

## Evidence run

| Check | Result |
|---|---|
| `test_windows_acl_writer`, `test_windows_native_acl`, `test_secrets`, `test_b3_acl`, `test_powershell_path_transport`, `test_ci_failure_invariants`, `test_knowledge_curator_pin` via `test_slot.py`, `-n 2`, worktree `src` on the path, `ANTHROPIC_*` unset, `image_correction` origin asserted | `558 passed, 4 skipped` (symlink privilege, POSIX mode bits x2, symlinks on this host), the same as the author's number |
| `mypy --platform win32` on `windows_acl_adapter.py`, `b3_cluster_smoke.py`, `knowledge_curator_pin.py` | `Success: no issues found in 3 source files`, exit 0 |
| `mypy --platform linux`, same files | `Success: no issues found in 3 source files`, exit 0 |
| `grep -i powershell src`; deleted names in `src`, `scripts`, `tools`, `docs`, `configs` | no hit; the only repo hits are history (old task files, an old implementation-notes entry) and `tests/unit/legacy_*` |
| `legacy_powershell*` imported by | tests only (`test_ci_failure_invariants`, `test_powershell_path_transport`, `test_secrets`, `test_windows_acl_writer`, `test_windows_native_acl`, the two legacy modules) |
| Git state after review | clean; scratch `.tmp/writers-rev/` deleted; no process left |

Not run by me: Ubuntu run (the push's CI is canonical), the full suite (worktree rule), Hypothesis `explore` (the properties and production code did not change after the author's explore pass, per the task file; I did not rerun it).

## Mutants of my own (3, scratch copy, focused tests, all killed)

| # | Mutant | Killed by |
|---|---|---|
| R1 | `_FILE_SHARE_ALL` 7 to 3 (drop `FILE_SHARE_DELETE`) | `test_the_file_is_opened_for_exactly_the_rights_the_write_needs` |
| R2 | `b3.restrict_file_permissions` stops catching `ValueError` | `test_permission_adapter_refuses_fixed_code_on_apply_or_verify_failure[error1]`, `test_b3_maps_a_native_write_failure_to_its_fixed_code[error1]` |
| R3 | link-count check `!= 1` to `> 1` | `test_every_write_failure_is_the_fixed_refusal_and_closes_the_handle[links_zero]` |

## Probe on the real OS (files under `<worktree>/.tmp/writers-rev/probe/`, deleted)

Native writer against the legacy PowerShell writer (`tests/unit/legacy_powershell_acl_writer.py`) on three states, current standard account on NTFS:

| State | Native | Legacy | Native DACL on refusal |
|---|---|---|---|
| read-only attribute set | ok, `D:PAI(A;;FA;;;<sid>)` | ok | n/a |
| explicit `deny <me>:(WDAC)` | ok, same SDDL | ok | n/a |
| `/inheritance:r` plus only `SY` full control (user is owner, no ACE for the user) | **refused**, fixed text | ok | unchanged |

The third row is finding P3-1.

## Findings

### P3-1 (nonblocking): the handle-open tightening is "no grant", not only "deny"

- **Where:** `src/image_correction/windows_acl_adapter.py:441-451` (`CreateFileW` with `READ_CONTROL | WRITE_DAC | FILE_READ_ATTRIBUTES`; the OS adds `SYNCHRONIZE`). Documented as a "deny" case in `tasks/R3_SECRETS_DACL_WRITERS_TASK.md` (Q1), `docs/note/R3-secrets-dacl.md` (CreateFileW row), `implementation-notes.md` (Tightening) and `tests/unit/test_windows_acl_writer.py:793`.
- **Probe (reproduced):** a file whose DACL is only `SY` full control, owned by the user, with no ACE for the user or their groups: native `restrict_file_to_current_user` raises `ValueError("Secret ACL could not be verified.")` and leaves the DACL unchanged; the legacy writer succeeds (the owner holds `WRITE_DAC` implicitly but not `SYNCHRONIZE` or `FILE_READ_ATTRIBUTES`).
- **Observed vs expected:** the refusal condition is "the DACL does not grant the user `SYNCHRONIZE` and `FILE_READ_ATTRIBUTES`", a wider set than "denies `SYNCHRONIZE`". It is still fail-closed with a fixed message and the file untouched, so this is a documentation and test gap, not a wrong result. The Q1 statement that a fresh file in `.secrets/` is unaffected "unless its parent inherits such a deny" understates it: a parent whose inheritable ACEs do not name the user (for example only `CI` add-file rights) gives the same state. Callers: the pin vault unlinks the file and raises `CuratorPinError`; B3 raises `credential_permissions_refused`.
- **Minimal fix:** reword the four places to "does not grant (or denies) `SYNCHRONIZE`/`FILE_READ_ATTRIBUTES` to the user", and add a real test for the no-grant state next to `test_real_write_refuses_a_file_that_denies_synchronize_to_its_user` (the probe above is the recipe). No code change needed.

### P3-2 (observation, nonblocking): the post-write read-back resolves the name a second time

- **Where:** `windows_acl_adapter.py:470-472`, `_file_sddl(functions, path)` after the handle write.
- **Reasoning (full path):** the write is by handle, and the refusals (directory, reparse point, link count) are judged on that same handle with no name check before it, so there is no check-to-use gap on the write. The read-back goes through the name, so a rename or swap of the path after `SetSecurityInfo` makes it read another file. That can only produce a refusal, or a pass on a file that is itself exactly the protected current-user DACL; an unrestricted file cannot match the exact string. The task file (D3) states this and the loader's `load()` pins at consumption. Not a defect.
- **Optional hardening:** reading the descriptor back through the held handle (`GetSecurityInfo`) would remove the second name resolution. It needs a new binding and the author's claim already holds, so it is not required.

## Coverage table

| Dimension (brief item) | Result | Evidence |
|---|---|---|
| 1 Win32 binding: argtypes/restype, 64-bit | clean | `_SIGNATURES` rows (`:111-134`): handles, pointers and SIDs are `void_p`; `SetSecurityInfo` returns `uint32` and is checked `!= 0`; `CreateFileW` returns `void_p`, compared with `None`, `0` and `_INVALID_HANDLE_VALUE` (`c_void_p(-1).value`); `GetFileInformationByHandle` struct is 52 bytes (tested) |
| 1 ACL buffer size/alignment, inputs | clean | `(8 + 8 + len + 3) & ~3` after `IsValidSid` and `8 <= len <= 68` (`:409-423`); argument order of `InitializeAcl` and `AddAccessAllowedAceEx` matches the documented prototypes; byte-exact ACE test and sizing properties pass |
| 1 SID lifetime, handle release | clean | SID read inside `_process_user_sid` and used only while its token buffer lives; token closed exactly once (failed close is a refusal); file handle closed once in `finally`; close order token-inner, file, token-outer asserted; no `LocalFree` of the Python ACL buffer (AST test) |
| 1 Linux import | clean | `ctypes.WinDLL` only inside `_functions()`; module-level `ctypes.c_void_p(-1).value` and `POINTER` are portable; mypy linux clean; existing import test passes |
| 2 Write semantics | clean | `DACL | PROTECTED` only, owner/group/SACL bits and pointers absent (AST test on the call arguments), one ACE, mask `0x001F01FF`, flags 0; probe shows `D:PAI(A;;FA;;;<sid>)` with owner unchanged, equal to the legacy writer in the three states I ran and the author's four |
| 2 Read-back exactness | clean | `_written_dacl_is_exact` (`:389-403`): head must start `O:` and hold `G:`, DACL text is a member of a closed set of `P`/`PAI` + one `(A;;FA;;;sid-or-alias)`; I checked the `D:` partition against owner/group aliases ending in `D` (`ED`, `DD`, `DA`): the first `D:` is always the DACL marker; structured alias refused |
| 3 Refusals before write, by handle | clean | directory, reparse point and links `!= 1` are judged from `GetFileInformationByHandle` on the opened handle before `SetSecurityInfo`; junction/directory/devices fail the open; `SYNCHRONIZE`-less case refused (see P3-1 for the wider condition); no name-based check precedes the write |
| 4 Fail-closed invariant, no leakage | clean | every failure is a fresh `ValueError(_ACL_REFUSED)` raised outside the `except`, so `__cause__` and `__context__` are `None` (asserted for 70+ scenarios and 6 ctypes exception types x 8 functions); no logging in the module; a partial write is a refusal, never success (status-0-then-bad-read-back scenarios refuse) |
| 5 Callers | clean | both call `restrict_file_to_current_user` only (AST test); POSIX `chmod(0o600)` branches untouched in the diff; `subprocess.SubprocessError` dropped from both tuples; pin tuple gained `ValueError` and still unlinks the file; B3 keeps `ValueError` and maps to `credential_permissions_refused` (mutant R2) |
| 6 Deletions (419) | clean | no `powershell`, `POWERSHELL_*`, `trusted_powershell*`, `encode_powershell_path` in `src`, `scripts`, `tools`; legacy helpers live in `tests/unit/legacy_powershell*.py`, imported by tests only |
| 7 Literals (315) | clean | every new module-level name is in `_CLASSIFIED` (protocol-bound ABI values, safety-bound mask/flags/`_WRITTEN_DACL_FLAGS`); no `defect`, no clamp, no deployment choice; `test_every_module_level_name_is_classified` passes |
| 8 Tests | clean | each new behaviour has a test that fails without it (mutants R1-R3 and the author's 14); the file-symlink path is a labelled double on the handle attributes (`file_attributes = 0x400`), not a name check, and the real symlink test is `skip`ped here (`not_run`, honestly reported); the differential against the legacy writer is real |
| 9 Docs | one P3 | note, `deployment.md`, index row and implementation-notes match the code; the Q1 wording is narrower than the real condition (P3-1); an older implementation-notes entry (`:3668`) still says the writers use PowerShell, which is history |
| Configuration audit | clean | `Configuration impact` states no choice added; audit rows classify each retained literal; the removed timeout has an AST test |
| Lifecycle/cleanup | clean | no process or server started by the writer or by my checks; scratch removed |

## Reviewer notes for the PM

- Stale evidence: the four hash-scoped builders named in the task file (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) go stale on merge, as the PM accepted in Q5.
- `not_run`: Ubuntu import and run, a real file-symlink refusal (no privilege here), elevated/domain/gMSA tokens, Hypothesis `explore` rerun.

READY

## Gemini review (second reviewer for high-risk work, CLAUDE.md section 13)

Gemini (workspace `.tmp/agy-work/secrets-writers-rev`, delta `2f9b8301..4e50e84d`): no P0-P3 findings; every dimension clean (Win32 binding and 64-bit ABI, ACL sizing and SID lifetime, handle rights and flags, refusals on the held handle, write semantics and exact read-back, fail-closed with no leak, callers, Linux import and mypy, no PowerShell in `src`, decision 315 literals, tests and mutants, docs). Verdict: READY.

## PM integration

- P3-1: doc wording widened by the PM in `docs/note/R3-secrets-dacl.md` and `implementation-notes.md` (any DACL that does not grant the user `SYNCHRONIZE` is refused); the extra real-state test stays a residual.
- P3-2 (read-back resolves the name again): residual; optional `GetSecurityInfo` hardening, not required.
