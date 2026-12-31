> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SECRETS-DACL attempt 1: Sonnet review (decisions 112, 130; security, high-risk)

Reviewer: fresh Sonnet 5.5 (`claude-sonnet-5-5`), one of two (Gemini in parallel). Delta `1577dfd3..9e13aa5e`, read-only apart from this file. Reasoning effort not set by the brief; none claimed.

## Verdict: READY

No P0, P1 or P2 defect. Three P3 findings (nonblocking, record or fix in the acceptance pass). Every Win32, fail-closed, parity and pinning dimension held under reading, a real-OS probe and four reviewer mutants.

## Evidence run (once, on these bytes)

| Check | Result |
|---|---|
| Focused run through `test_slot`, `-n 2`, worktree `src` on the path, `ANTHROPIC_*` cleared: `test_secrets`, `test_windows_native_acl`, `test_sddl_policy`, `test_secret_loader_open_first`, `test_windows_identity_binding`, `test_b3_acl`, `test_powershell_path_transport` | `397 passed, 4 skipped` in 21.7 s (skips: POSIX-only) |
| `--hypothesis-profile=explore`, `test_sddl_policy.py` | `86 passed` |
| OS round trip (probe): 22 SDDL strings through `ConvertStringSecurityDescriptorToSecurityDescriptorW` then the adapter then `_parse_sddl` (inherited, object, callback with nested and quoted parentheses and a space after the semicolon, `XD`, `ZA`, `OW`/`CO`, `LA`, hex-free SIDs, AppContainer and capability SIDs, service SID, protected and plain NULL DACL) | every valid form parses; only the two `D:P...NO_ACCESS_CONTROL` strings are refused (F1) |
| Base versus new verdict probe (`git show 1577dfd3:...secrets.py` loaded as a scratch module), 18 strings | differences only in the refusing direction; no broad grant accepted now that the base refused |
| Reviewer mutants (scratch copy of `src`, the four focused files) | 4 of 4 killed (below) |
| Not rerun (decision 111/124): mypy, ruff, flake8, `eol_check` (author ran once on the final bytes) | `not_run`, no suspicion |
| Ubuntu run, real-POSIX loader tests | `not_run` (Windows host); the push's CI is canonical |

### Reviewer mutants

| Mutant | Outcome |
|---|---|
| A: a failed `CloseHandle` of the token no longer refuses (`windows_acl_adapter.py` end of `_current_identity`) | killed: `test_every_identity_failure_is_the_fixed_refusal_and_closes_the_token[close_handle_fails]` |
| B: a failed `LocalFree` of the file descriptor no longer refuses (`_file_sddl`) | killed: `test_every_file_read_failure_..._leaks_nothing[free_of_descriptor_fails]` |
| C: quoted text no longer protects parentheses in `_split_ace` (`secrets.py`) | killed, also by the platform-neutral `test_every_recorded_os_sddl_parses_and_gets_the_policy_verdict[OS callback, nested and quoted]`, so Ubuntu CI catches it too |
| D: `_require_same_file` ignores `st_dev` | killed: `test_windows_flow_refuses_a_swapped_or_unidentified_file[held1-named1]` |

## Findings

### F1 (P3, test and doc gap; behaviour is safe): an OS-emittable protected NULL DACL was a base fail-open, is now refused, and nothing pins or records it

- **File:** `tests/unit/test_sddl_policy.py:382` (the model of OS output) and `:54` (fixtures); `docs/note/R3-secrets-dacl.md` ("Strict validator" paragraph); task "Verdict changes" table.
- **Probe:** `ConvertStringSecurityDescriptorToSecurityDescriptorW("O:BAG:BAD:PNO_ACCESS_CONTROL")` followed by the converter returns `O:BAG:BAD:PNO_ACCESS_CONTROL` (also `PAI` and `AI` prefixes). `_windows_sddl_is_restricted(case, SID, SID)`: base `True`, new `False` for `O:BAG:BAD:PNO_ACCESS_CONTROL`, `...PAINO_ACCESS_CONTROL`, `...AINO_ACCESS_CONTROL`. The base test `"D:NO_ACCESS_CONTROL" in sddl` misses the flagged spelling, so everyone had full control and the base accepted it.
- **Observed versus expected:** the refusal is correct and comes from the new grammar (`NO_ACCESS_CONTROL` is only recognised directly after `D:`; with flags the next character is not `(`). But no fixture, no `_VERDICT_CHANGES` row and no test names it. The Hypothesis model at `:382` writes the NULL DACL without flags, so the property can never generate it; `test_null_empty_and_absent_dacls_get_the_policy_verdicts` builds only the unflagged form. The note says "Two strings that Windows can emit were accepted"; the table lists one, and this is a third. A refactor that begins to tolerate flags before `NO_ACCESS_CONTROL` would pass every test.
- **Fix:** add fixtures for `D:PNO_ACCESS_CONTROL`, `D:PAINO_ACCESS_CONTROL` (expect refuse); allow flags before `NO_ACCESS_CONTROL` in the model and oracle at `:382`; add a row to `_VERDICT_CHANGES` and the note; correct "two strings".

### F2 (P3, parity deviation unrecorded; fail-closed): the OS emits non-ASCII SDDL for callback conditions and the adapter refuses it

- **File:** `src/image_correction/windows_acl_adapter.py:164-168` (comment "SDDL from the OS is printable ASCII" and the `isascii()` test).
- **Probe:** a descriptor built from `O:BAG:SYD:(XA;;FR;;;SY;(@User.Title=="Über"))` converts with the OS converter to `O:BAG:SYD:(XA;;FR;;;SY;(@USER.Title == "Über"))` (success). `_descriptor_text` then raises the fixed refusal. The base (PowerShell, `errors="replace"`) parsed the string.
- **Impact:** a secret file with a conditional ACE holding a non-ASCII literal is refused (`stage=permissions`), where the base accepted it if the trustees were allowlisted. Safe, extremely rare, but the comment is false and the verdict-change table omits this class. The test named `non_ascii_text` pins the refusal, so it is deliberate; only the claim is wrong.
- **Fix:** correct the comment ("SDDL is ASCII except string literals in callback conditions, which are refused by design") and add the class to the verdict-change table and the note. Do not widen the grammar.

### F3 (P3, test-only exposure): the real-OS differential tests bring the PowerShell cold start back into the Windows suite

- **File:** `tests/unit/legacy_powershell_acl_reader.py:21,36-47`; callers `tests/unit/test_windows_native_acl.py:593` and `:695` (2 parametrised files, 4 ACL states each, plus the identity test: about 9 PowerShell starts).
- **Observed versus expected:** the task removes the PowerShell dependency from the loader precisely because a cold start hit 30 s on a starved Windows runner (R3-CI-FIX15). These tests start it again with a 120 s bound. A starved runner now fails them with `TimeoutExpired` or `CalledProcessError`, which reads as a product failure. No effect on the Ubuntu CI that runs on every push; the Windows run is manual dispatch.
- **Fix (optional):** keep them (they are the parity proof) but mark them with a distinct marker or an opt-in environment switch for the starved-runner case, or note the exposure in the test docstring. Not blocking.

## Coverage table

| Dimension (brief item) | Result | Evidence |
|---|---|---|
| 1 Win32 binding: argtypes, restype, 64-bit pointers | clean | `_SIGNATURES` uses only `c_void_p`, `c_wchar_p`, `c_int`, `c_uint32`; `GetCurrentProcess` and `LocalFree` return `c_void_p`; own `WinDLL` instances with `use_last_error=True`, `winmode=0x800`, so no shared `windll` pollution; signature test checks the live bound table |
| 1 DWORD versus BOOL | clean | `GetNamedSecurityInfoW` tested with `!= 0` on a `c_uint32` return, BOOL calls with truthiness, `GetTokenInformation` sizing needs `_last_error() == 122` read immediately after the call |
| 1 Frees: once, never a sub-pointer | clean | `_release` clears the pointer before `LocalFree` and checks its return; roots are the SD, SDDL text, SID text, owner SDDL text; owner, group, DACL, SACL pointers never freed; token closed once; mutants A and B killed |
| 1 Token buffer lifetime | clean | `buffer` is a local alive until return; `SetSecurityDescriptorOwner` references the SID and the conversion runs inside the same `try` |
| 1 Linux import | clean by reading | the module imports `ctypes` only; `WinDLL`, `get_last_error` are used behind `sys.platform` checks; AST test for no top-level Win32 name; author's `mypy --platform linux` (not rerun) |
| 2 Fail-closed, fixed message, no leak | clean | every native failure class converts to the fixed `ValueError` outside the `except` block, so `__context__` is `None`; `load()` logs only stage, class and elapsed; path, SID and Win32 code never enter a message (tests with `caplog`) |
| 3 Verdict parity, tightened grammar | clean apart from F1, F2 | probe above: no OS-emitted valid DACL form refused except non-ASCII callback text (F2) and the NULL DACL forms (F1, refused by design); no broad grant newly accepted |
| 3 Callback-ACE fail-open claim and its oracle | confirmed | base `True`, new `False` for `(XA;;FA;;;SY;((@USER.a == "x") && (@USER.b == "z")))(A;;FR;;;AU)`; quoted `)`, `(`, `;` variants are refused by both; mutant C kills the nested/quoted fixture on every platform |
| 4 TOCTOU, Windows | clean | open, name attest, `(st_dev, st_ino)` match, read from the same handle; delete and rename return `PermissionError` while held (real test); mutant D and the zero-inode tests kill identity weakening; the `_validate_path`-to-open gap is bounded by the owner allowlist (a replacement written by a low-privilege user has the wrong owner) |
| 4 TOCTOU, POSIX | clean | mode from `os.fstat` on the descriptor; patched-`os` tests run everywhere, real swap tests run on Ubuntu CI |
| 4 `validate_file` window documented | clean | docstring in `secrets.py`, the note, implementation notes |
| 5 Process versus thread token | clean | only `OpenProcessToken` is bound; test asserts it |
| 6 Literals (decision 315), moved writer timeout | clean | all retained literals classified by `test_every_module_level_name_is_classified`; `POWERSHELL_DACL_WRITE_TIMEOUT_SECONDS` used by both writers; tested for the B3 writer (`test_b3_acl.py:128`); the curator-pin writer had no timeout test in the base either (observation, not a regression) |
| 7 Tests fail without the behaviour | clean apart from F1 | mutants A-D killed; open-first ordering, identity check, verdict changes, redaction each have a failing-without test; legacy reader is under `tests/unit`, imported by one test, nothing in `src` imports it |
| 7 Retired tests have successors | clean | probe-resolution and fallback tests were loader-only; the writers keep their coverage in `test_b3_acl.py`, `test_powershell_path_transport.py`, `test_ci_failure_invariants.py`, `test_secrets.py` (system directory) |
| 8 Docs match code | clean apart from F1 count, F2 | note, deployment line, implementation notes agree with the code on pinning, process token, upper-bound length and the writers still using PowerShell |

Out-of-scope observations (no action): `load()` still raises `SecretLoadError ... from None` inside an `except`, so `__context__` of an open failure (for example `PermissionError` with a filename) stays reachable, as in the base. The curator-pin writer and both writers keep the PowerShell CI exposure (follow-up already proposed).

**READY**
