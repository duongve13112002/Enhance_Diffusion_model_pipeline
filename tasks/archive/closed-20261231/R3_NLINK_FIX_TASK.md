> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 NLINK-FIX: native authority and Windows installation hard links

## Brief header (decision 336)

- **Goal:** trusted Windows installation executables with more than one hard link (WinSxS, Git for Windows) pass native-authority resolution; every other file keeps `st_nlink == 1`.
- **Done check:** see the brief (red/green tests, host resolution of taskkill, powershell, icacls and `Git/cmd/git.exe`, mutants, lint, audit tables).
- **Scope:** `tools/agent-workflow/native_authority.py`, its tests, `tools/agent-workflow/guard_config.json` only per brief ruling (5), this task file, own `.tmp/` scratch.
- **Run limit:** about 120 min; no GPU, no paid calls, no installs; network only for primary Microsoft documentation.
- **Trivial:** no.

## Step 0

### 1. Unknowns and failure modes

- **What exists:** `native_authority.py:382` (`_pin`, cached, runs before descriptor checks) and `:390` (`protected_installation`, runs the file and every-ancestor `protected_file` loop) both refuse `st_nlink != 1`. `resolve()` calls both, so one shared admission helper covers both sites. `windows_roots()` returns `(SystemRoot, ProgramFilesDir)` from HKLM and refuses on non-Windows. `identity()` is `(st_dev, st_ino, st_size, st_mtime_ns)` with no link count.
- **Callers to sweep (class sweep):** `cli_identity` and `resolve` in `agy_backend.py:420,473`, `agy_hook_probe.py:165`, `codex_backend.py:625,1168`, `codex_hook_probe.py:33`, `codex_hooks.py:371`; `native_authority.run` from `hooks/tool_guard.py:549,881`, `hooks/shell_targets.py:1995`, `hooks/tool_health.py:207`; `cli_worker.py:756` (taskkill through `configured_path`); config names in `guard_config.json` (`native_git`, `native_taskkill`, tool_health `paths`). Host nlink for each is measured after approval; none is assumed.
- **Failure modes the fix must not open (pre-mortem 2.1-2.9):**
  - A worker-planted alias such as `W\alias.exe` linked to `System32\taskkill.exe` must stay refused: it is outside `windows_roots()`, so `st_nlink == 1` still applies.
  - An alias planted inside a user-writable directory under `C:\Windows` (for example `Windows\Temp`) must be refused by the immediate-parent descriptor check (a `BU`/worker ADD_FILE right), not by the link count. A test must show that.
  - Admission must never return early: the descriptor loop after the link-count check must still run for a multi-link file. A helper that returns "trusted" and skips the loop would be a bypass.
  - A reparse-point ancestor (`no_links`) and 8.3 or case spellings must fail closed. Compare the resolved path with `is_relative_to(root)`, and refuse when resolution fails.
  - POSIX keeps `== 1`, and no multi-link path is reachable when `sys.platform != "win32"`. The helper tests the platform first, because `windows_roots()` raises elsewhere.
  - No link ceiling (PM ruling 1): a source constant breaks S23, and a worker that can add a link to a system binary could push it over any ceiling.
- **Pin and DoS hazard (ruling 3):** `st_nlink` must NOT enter `identity()`. If an outside actor can raise the count of a system binary, a count in the pin would let them force "pinned native authority changed" and disable taskkill and git. WinSxS servicing already changes `st_ino`/`st_mtime_ns`, so replacement is still caught.
- **Testing on CI:** the Ubuntu CI cannot use real WinSxS links. Tests create real hard links with `os.link` under `tmp_path` and patch `windows_roots` (as `authority_world` does). The Windows-only admission tests patch `sys.platform` or are skipped on Ubuntu; the POSIX refusal is tested with `sys.platform = "linux"`.
- **Digest pins:** `native_authority.py` is listed in `agy_backend.py:374` and `codex_hooks.py:87` (hook-bundle file lists). Check whether a digest of that list is tracked and has to move. The digest-pin suites run only if it does (brief). Any `.tmp/` ignored evidence is not a pin.
- **Worktree state, not mine:** `git status` shows ` D .secrets/README.md` before any edit. I leave it alone and never open `.secrets/`.
- **Hotfix revert (ruling 5):** `Git/cmd/git.exe` is a launcher (a copy or link of `git.exe`), not the libexec binary. I only revert `guard_config.json` if `resolve()` on this host passes for it and for the real guarded git call. Otherwise the hotfix value stays.

### 2. Questions (ranked; each has a proposed answer, so I proceed on it if you do not object)

1. Should admission be decided inside the shared helper called by both sites, with the descriptor loop kept as the second, conjunctive gate? **Proposed: yes**, one `_installation_link_ok(path, nlink)` that returns True for `1`, and for `!= 1` only on win32, only if the resolved file is under a `windows_roots()` root. `_pin` applies only that root test; `protected_installation` then still runs the file and ancestor descriptor loop and `no_links`.
2. Keep `st_nlink` out of `identity()` and out of `file_identity()`? **Proposed: yes**, for the DoS reason above.
3. Add a refusal when `nlink < 1` (a deleted-but-open file)? **Proposed: no**, the existing `is_file()` and `resolve(strict=True)` already refuse it; the helper treats anything other than `1` as "needs Windows root".
4. `guard_config.json` native_git back to `Git/cmd/git.exe`? **Proposed:** try it on the host after the fix and revert only on a passing `resolve()` plus a real guarded `git rev-parse` through the launcher. Otherwise keep libexec. This needs no source change either way.
5. Hooks that also read `st_nlink` elsewhere (`shell_targets.py:1936`, `codex_guard.py:112`, and the nine sites in the pre-mortem section 5) stay unchanged (ruling 4). **Proposed: confirm**; I will not touch any of them.

### 3. Plan

1. **Research (read-only, before code):** answer the three research questions from Microsoft primary documentation (NTFS security descriptor per file record, `CreateHardLinkW` access rights, CBS/WinSxS link counts) and write the Research evidence table. If an unprivileged user can link to a protected file, record that as the reason `st_nlink` stays out of the identity pin, and as the reason the ancestor/file descriptor checks (not the link count) are the real boundary.
2. **Measure baseline on this host:** one script under `.tmp/nlink-fix/` stats taskkill, powershell, icacls, `Git/cmd/git.exe`, `mingw64/bin/git.exe` and the libexec git, printing nlink and running `native.resolve` for each (shows the pre-fix refusal: the red side).
3. **Tests first (red):** add tracked tests to `tools/agent-workflow/tests/test_native_authority.py` from the pre-mortem list. Dropped: the ceiling test. Added: "link count raised by an outside link stays admitted". Fixtures use real `os.link`: taskkill-shaped (nlink 2) and git-shaped (nlink 2 and 4) under a patched installation root; nlink 1 control; alias outside the root refused; alias under the project root refused; POSIX multi-link refused; multi-link with an untrusted-writer parent refused (real `descriptor_problem` SDDL, not the `protected_file` stub); reparse ancestor refused; script wrapper refused; identity change refused; two Hypothesis properties on the admission invariant (multi-link admitted only when win32 and under a root). Run them once through `test_slot.py` to record the red state on the unfixed code.
4. **Fix (green):** add the helper in `native_authority.py` and use it at lines 382 and 390; update the module docstring's one line about hard links. No other `st_nlink` site changes.
5. **Suites, one pytest command at a time through `test_slot.py`:** `test_native_authority.py`, `test_c7_contract.py`, `test_tool_guard.py`, `test_guard_config.py`, `test_process_guard.py`, `test_worktree_acl.py`, and each test importing a changed module (found with grep). Digest-pin suites only if a pin moves.
6. **Host check:** rerun the step 2 script after the fix: taskkill, powershell, icacls and `Git/cmd/git.exe` resolve; report each with its nlink. Then the ruling-5 decision on `guard_config.json`.
7. **Mutants (3-5, on a scratch copy of `native_authority.py` only, focused tests, 2 workers at most):** remove the `win32` gate; drop the root containment test; return before the descriptor loop; add `st_nlink` to `identity()`; revert one site to `!= 1`.
8. **Lint:** ruff, `ruff format --check` and mypy once on changed files.
9. **Docs once:** fill Research evidence, Configuration audit and the literal classification in this file; clean my `.tmp/nlink-fix/` scratch, keeping a short cited report.

**Finish line (maps to the done check):** (1) new multi-link tests fail on the unfixed code and pass on the fixed code; (2) host report shows the four commands resolving with their nlink; (3) 3-5 mutants each killed by a named test; (4) ruff, format and mypy clean; (5) this file holds all three tables. Budget about 45 more tool calls.

### Configuration impact

**None as a new setting, with the reasons below.** The change adds no user or deployment value.

- The admission roots come from the existing `windows_roots()` (HKLM literal machine values), not from a new field. The executable paths stay in `guard_config.json` (`native_git`, `native_taskkill`, tool_health `paths`), already validated by `hooks/guard_config.py`. Only the `native_git` value may change, per ruling 5, and it keeps its existing schema.
- No ceiling, count, timeout or path is introduced, so there is nothing to override or refuse. The link-count rule is a security invariant (`1` for any file outside the OS installation roots), not a deployment choice.
- Retained literals in the changed path: `1` as the single-link requirement (`safety-bound`), the platform test `"win32"` (`protocol-bound`), and the Win32 constants already present (`protocol-bound`). Each is classified again in the Configuration audit at completion.

## Task brief

- **Task name:** NLINK-FIX
- **Responsible role:** implementer (Claude CLI worker `s-nlink`)
- **Task difficulty and assigned model:** high-risk security fix; Claude Sonnet 5.5 via `cli_worker.py` profile `dev-medium`
- **Reasoning effort and reason:** high (security guard, decision 513)
- **Preloaded skills:** none
- **Current status:** pre-mortem done (`.tmp/nlink-premortem.md`); PM rulings in the brief.
- **What was already done:** PM hotfix 6fc0367b (native Git path to the single-link libexec binary).
- **Expected output:** brief header above.
- **Constraints and security cautions:** never open `.secrets/`; no ACL changes; hard links only inside own `.tmp/` scratch.
- **What must not be repeated:** adding a link-count ceiling; relaxing `st_nlink` checks on project-written files.
- **Ignored evidence paths:** `.tmp/nlink-premortem.md` (Gemini pre-mortem, Git-ignored).

### Research required before code

1. Does an NTFS security descriptor belong to the file record (shared by every hard link)? Primary Microsoft documentation.
2. Which access rights does `CreateHardLinkW` need on the existing file, and can an unprivileged user link to a file under `C:/Windows/System32` or `C:/Program Files`?
3. Why do WinSxS-serviced System32 binaries carry st_nlink 2, and can servicing change it?

### Configuration impact

See `## Step 0` above: None as a new setting (no new value; roots come from `windows_roots()`).

## Steps

1. **Research:** Microsoft primary documentation read raw (table below); the access right for hard-link creation is not documented, so it stays an assumption.
2. **Baseline:** `.tmp/nlink-fix/host_check.py` before the fix: five multi-link executables refused, three single-link ones resolved (sweep table).
3. **Tests first:** 12 failed / 35 passed / 8 skipped on the unfixed code (`test_native_authority.py`); the passing ones are refusal guards.
4. **Fix:** `_link_count_ok` in `native_authority.py`, used at `_pin` and `protected_installation`; docstring line added.
5. **Green and suites:** `test_native_authority.py` 47 passed, 8 skipped; the 11-file suite run 2301 passed, 1 skipped; host-gated test 5 passed.
6. **Host check after the fix:** all eight executables resolve; `native_git` decision below.
7. **Mutants:** 7 killed, control passes. **Lint:** ruff and format clean; mypy: see Problems.

### Class sweep (every caller and config name; nlink measured on this host, Windows 11 10.0.26300)

| Caller / config name | Executable | nlink | `resolve` before | `resolve` after |
|---|---|---|---|---|
| `native_taskkill` (`cli_worker.py:756`, `configured_path`) | `C:/Windows/System32/taskkill.exe` | 2 | refused | OK |
| `powershell_command` (acl profile: `worktree_acl`, agy/codex backends) | `System32/WindowsPowerShell/v1.0/powershell.exe` | 2 | refused | OK |
| `icacls_command` (acl profile) | `System32/icacls.exe` | 2 | refused | OK |
| `git_command` (acl profile; fixtures name `Git/cmd/git.exe`) | `C:/Program Files/Git/cmd/git.exe` | 2 | refused | OK (also a real guarded `git ls-files`, rc 0) |
| Git install probe, not named in config | `Git/mingw64/bin/git.exe` | 4 | refused | OK |
| Git install probe | `Git/bin/git.exe` | 1 | OK | OK |
| `native_git` (`hooks/tool_guard.py:358,549,881`, `shell_targets.py:1995`, tool_health) | `Git/mingw64/libexec/git-core/git.exe` | 1 | OK | OK (real guarded `git ls-files`, rc 0) |
| tool_health shell path (`guard_config.json:24`) | `Git/bin/bash.exe` | 1 | OK | OK |
| `agy_command` (`agy_backend.py:420,473`, `agy_hook_probe.py:165`), `codex_command` (`codex_backend.py:625,1168`, `codex_hook_probe.py:33`, `codex_hooks.py:371`) | user installations | not measured | n/a | n/a |

The last row is `not_run`: the tracked profiles hold placeholders (`<absolute ...>`), and the real paths live in untracked local profiles I was not given. Such a file stays under `st_nlink == 1` unless it lies under a `windows_roots()` root and passes the descriptor checks.

**`native_git` decision (ruling 5): left at `Git/mingw64/libexec/git-core/git.exe`.** `Git/cmd/git.exe` passes `resolve()` and a real guarded call on this host, so a revert is allowed, but I kept the hotfix value: `tasks/R3_MEMORY_HOOKS_REVIEW.md:90` records an unproven hazard that the `cmd/git.exe` wrapper can leave a child holding the pipe past the timeout; `test_c7_contract.py:658` mirrors the libexec path. No `guard_config.json` change. The PM may still choose `cmd/git.exe`; it works.

## Completion report

- **Work completed:** `_link_count_ok(path, links)` in `tools/agent-workflow/native_authority.py` replaces `st_nlink != 1` at `_pin` and `protected_installation`. Other `st_nlink` sites are untouched (ruling 4).
- **Result and evidence:** `st_nlink == 1` is admitted everywhere; any other count only on win32 for a file strictly inside a `windows_roots()` root. It is never admitted on its own: `protected_installation` still checks the file descriptor, every ancestor descriptor and every reparse point. No ceiling, and no link count in `identity()`. Red 12 failed, green 47 passed; suites 2301 passed; host check: taskkill, powershell, icacls and `Git/cmd/git.exe` resolve; 7 of 7 mutants killed.
- **Important changes and reasons:** one shared helper so both sites cannot drift; the alias-under-`Windows/Temp` test uses a real SDDL through `descriptor_problem` (PM point a); module docstring states the link count is not the boundary for installation files (PM point c, neutral wording, see Problems).
- **Problems, risks and remaining work:**
  - Whether an unprivileged user can hard-link to a protected system binary is not documented in the Microsoft pages read (CreateHardLinkW and NtSetInformationFile name no required access), and I did not test it (that would raise the link count of a real system binary). The design does not depend on the answer: no ceiling, no count in the pin, descriptors are the boundary. The docstring line is therefore worded neutrally, not as "an unprivileged user can link".
  - mypy: `native_authority.py` has no error. `tests/test_native_authority.py` shows 66 strict-mode errors (32 existed before my change, 34 are my new untyped test functions and `native.sys` access); mypy's configured scope is `src/image_correction` only, so tools tests are not checked by the project gate. I matched the file's untyped style.
  - Windows-only fixtures skip on the Ubuntu CI; only the off-Windows refusal test and the Hypothesis property run there. A Windows dispatch is needed for the rest; the host-gated test needs `AGY_PM_HOST_TESTS=1`.
  - Before the first mutant run the scratch tree lacked `shell_targets` and every mutant showed "killed" while the control also failed; I fixed the scratch tree and the numbers above come from the valid run (control passes).
  - No tracked digest was found for `native_authority.py` (only file lists at `agy_backend.py:374`, `codex_hooks.py:87`); the digest-pin suites were not run. The pinning suites in the 11-file run passed.
  - Worktree shows ` D .secrets/README.md` from before my work; untouched.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Is the NTFS security descriptor per file or per link? | learn.microsoft.com `win32/api/winbase/nf-winbase-createhardlinkw` (ms.date 2018-12-05, updated 2025-07-01) | Raw | "The security descriptor belongs to the file to which a hard link points. The link itself is only a directory entry, and does not have a security descriptor ... You cannot give a file different security descriptors on a per-hard-link basis." So the file descriptor check covers every link. | documented |
| What access does `CreateHardLinkW` need on the existing file; can an unprivileged user link to a protected system file? | Same page; `windows-hardware/drivers/ddi/ntifs/nf-ntifs-ntsetinformationfile` (updated 2025-10-08) | Raw | Neither page names a required access right for creating a link (the second lists `FileLinkInformation` with none, while naming DELETE for rename and FILE_WRITE_ATTRIBUTES for basic info). Not tested here (it would change a real system file's link count). Design assumes an outside actor may raise the count: no ceiling, no count in the pin. | assumption (absence documented) |
| Is there a link limit? | CreateHardLinkW page, Return value | Raw | "The maximum number of hard links ... is 1023 per file." The OS bounds it, so no source constant is needed. | documented |
| Why do System32 binaries carry nlink 2? | `windows-hardware/manufacture/desktop/determine-the-actual-size-of-the-winsxs-folder` (ms.date 2021-10-12, updated 2022-06-24) | Raw | "there's usually only one copy of the file and the rest of the copies are actually hard links"; "Shared with Windows" = files hard linked so they appear in the component store and other locations. | documented |
| Can servicing change the count? | Same page (silent) | Raw | Not stated. A servicing replacement changes inode, size or mtime, so the existing identity pin refuses it; no count is pinned, so a count change alone cannot refuse. | assumption for servicing; experiment for the pin (`test_multi_link_identity_change_after_pinning_is_refused`) |
| Do hard links keep the same file id and reparse state? | Same CreateHardLinkW page; Python `os.link`, `_winapi.CreateJunction` (installed 3.x stdlib) | Raw + run | A hard link is a directory entry, not a reparse point; `no_links` still refuses a junction ancestor (`test_multi_link_file_behind_a_junction_is_refused`, real junction). | documented + experiment |
| Real link counts on this host | `.tmp/nlink-fix/host_check.py`, run before and after the fix | Run | taskkill, powershell, icacls, `cmd/git.exe` = 2; `mingw64/bin/git.exe` = 4; `bin/git.exe`, libexec git, `bash.exe` = 1. Matches the PM measurements. | experiment |
| Pre-mortem claims (Git installer creates the links; `descriptor_problem` refuses writers) | `.tmp/nlink-premortem.md` (Gemini) | Summary | Descriptor behaviour re-verified by tests with real SDDL; the installer claim is not needed by the fix. | source-verified (descriptors); assumption (installer) |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Installation roots that may hold multi-link files | None new: `windows_roots()` (HKLM `SystemRoot`, `ProgramFilesDir`, literal REG_SZ, `no_links`) | Existing registry validation | n/a (machine values) | Override: fixtures patch `windows_roots` to another root (`test_installation_file_with_several_links_is_admitted`); refusal: `test_alias_outside_the_installation_root_is_refused_while_the_original_stays_admitted`, `test_alias_inside_the_project_root_is_refused` | safety-bound |
| Single-link requirement for everything else (`links == 1`) | None; invariant | n/a | n/a | Refusal: outside-root and project-root alias tests; property test | safety-bound |
| Link ceiling | None by PM ruling 1 | n/a | n/a | Absence proven by nlink 12 and 22 admitted; mutant M4 killed | n/a (no literal) |
| Platform test `"win32"` | None | n/a | n/a | `test_multi_link_is_refused_off_windows_even_inside_a_root[linux,darwin]`, property test; mutant M1 killed | protocol-bound |
| Native executable paths (`native_git`, `native_taskkill`, tool_health paths, acl profile commands) | `tools/agent-workflow/guard_config.json` via `hooks/guard_config.py`; acl profiles | Existing validators (unchanged); `test_guard_config.py` passed | `guard_config.json` unchanged | Existing override and refusal tests unchanged and passing | configurable (unchanged) |
| Win32 SDDL and access constants | None | Existing | n/a | Existing descriptor tests | protocol-bound (unchanged) |
| Test SDDL strings `TRUSTED_SDDL`, `USER_WRITABLE_SDDL` | None | n/a | n/a | n/a | test-only |

Retained literals in the changed lines, one class each: `1` (single link) safety-bound; `2`/`< 1` count bounds in `_link_count_ok` safety-bound; `"win32"` protocol-bound. No `defect`.

## Handoff

- **Current status:** fix, tests, host check and mutants done; nothing committed (Git forbidden); scratch under `.tmp/nlink-fix/` is removed except the cited host report.
- **What was already done:** `_link_count_ok` in `native_authority.py` (3 edits), 14 new test functions (40-odd cases with parameters) in `tests/test_native_authority.py`, this file; `guard_config.json` unchanged. Host report kept at `.tmp/nlink-fix-host-report.txt`.
- **What the next agent must do:** two reviewers; Windows manual-dispatch CI run for the Windows-only fixtures; PM decides whether `native_git` returns to `Git/cmd/git.exe` (works, see sweep) and whether a Microsoft statement on hard-link access rights is worth chasing.
- **What must not be repeated:** adding a link ceiling or a link count in `identity()`; relaxing `st_nlink` at any other site; creating hard links to real system binaries to test access.
