> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# NLINK-FIX review

Task: [R3_NLINK_FIX_TASK.md](R3_NLINK_FIX_TASK.md). Fix = uncommitted worktree diff of `tools/agent-workflow/native_authority.py` and `tools/agent-workflow/tests/test_native_authority.py` on branch `r3-nlink-fix`. Reviewers: fresh Sonnet 5.5 (this file) and Gemini (`.tmp/agy-work/nlink-rev/`, result relayed by the PM).

## Review (Sonnet)

### Step 0 (read-only role)

1. Read the diff, the task file and the pre-mortem; sweep every `st_nlink` site and every caller of the two changed sites.
2. Probe the real host read-only (spellings, real descriptors of directories inside both roots), then run the changed tests once and re-run them against the HEAD `native_authority.py` in a scratch copy (red check).
3. Judge each pre-mortem class and each brief check, write findings and the coverage table, remove scratch.

### Verdict: ACCEPT

No P0, P1 or P2 finding. Three P3 notes, none blocking.

### Findings

| # | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| 1 | P3 (nit) | `native_authority.py:380` | The helper docstring states as fact that "an outside link can raise the count". The task's own Research evidence says no Microsoft page names the access right for `CreateHardLinkW` and it was not tested. The module docstring was already worded neutrally. Fix: "may raise". No behaviour change. | reasoned (task file Research evidence row 2 vs the line) |
| 2 | P3 | `guard_digest` (`agy_backend.py:367`), `TRUST_FILES` (`codex_hooks.py:84`) | `native_authority.py` is in both trust closures, hashed at runtime. No tracked digest exists (`git grep` finds only the two file lists and the runtime computation), so no tracked pin moves, but any untracked local Agy or Codex qualification record holding the old `guard_sha256` is stale after this edit and needs requalification. The task said "no tracked digest"; this is the operational consequence it did not state. | reproduced by grep: `guard_digest` is only computed, never stored in a tracked file |
| 3 | P3 (pre-existing, not caused by the fix) | `tests/test_native_authority.py:291-307` | With `AGY_PM_HOST_TESTS=1`, `test_host_native_installation_refuses_executable_shadows[git/powershell/icacls]` fails in this worktree with `ValueError: native authority path aliases/expansion refused`: the tracked `agy_profiles.json` holds placeholders such as `<absolute trusted native icacls executable>`. Untouched by the diff (`git status`: profiles unmodified). The implementer ran only the new host-gated test with the flag. The PM host needs its local profile overlay for this test. | reproduced: 3 failed, 121 passed (`test_native_authority.py` + `test_agy_round3.py`, flag set) |

### Check results by the brief's questions

- **Pre-mortem classes (2.1-2.9):** all blocked or tested; see the coverage table.
- **Worker-planted alias, and which check refuses it.**
  - Outside every root (any worker-writable directory): `_link_count_ok` returns False, so `_pin` raises "outside project" (test `test_alias_outside_the_installation_root...`). Project root: `path.is_relative_to(root)` (test `test_alias_inside_the_project_root...`).
  - Inside `C:/Windows` but in a user-writable directory: the link-count rule admits it, and the immediate-parent descriptor check (position `directory`) refuses it. The test uses a real SDDL through `descriptor_problem` and expects the message "untrusted writer", so it fails on the unfixed code, which refuses earlier with a different message.
  - Real host evidence, read-only: a scan of 25191 directories, depth 3, in both roots found 340 whose descriptor does not pass as a protected directory. All 340 are refused in the current code. Examples: `Windows/Tasks` (AU ADD_FILE: "untrusted writer"), `Windows/LanguageOverlayCache` (service SID DELETE: "untrusted writer"), `Windows/tracing` and `Windows/Vss` (`invalid Allow SID`), `Windows/Temp`, `Prefetch`, `SystemTemp` (the descriptor read itself is refused). Refusal is fail-closed in each case.
  - Protected-location link to worker content: creating the link needs ADD_FILE in the protected directory, so it needs an admin. If it exists anyway, the file descriptor is shared by every link (documented, CreateHardLinkW page, quoted in the task) and `test_multi_link_file_with_an_untrusted_writable_file_descriptor_is_refused` shows the `file` position refusing it.
- **Root containment, probed on the real host:** `resolve()` admits `c:\windows\system32\TASKKILL.EXE`, forward slashes, a trailing backslash (all nlink 2) and refuses `\\?\` prefixes, `..`, a trailing dot, `::$DATA`, `PROGRA~1`, `C:taskkill.exe` and `\\localhost\C$\...` in `absolute()` before any metadata is read. Called directly, `_link_count_ok` resolves first (case, `..` and 8.3 spellings give the canonical in-root result, which is correct), returns False for `\\?\...`, for the roots themselves (`C:\Windows`, `C:\Windows\`, `C:\\`) and for a missing file. Junction or reparse ancestors: `no_links` runs before the helper in both sites and is tested with a real junction. No spelling moves an outside path inside a root, because the root test runs on `resolve(strict=True)` of the file.
- **POSIX unchanged:** `links == 1` is True; any other count is False before `windows_roots()` can raise. Same truth table as `!= 1`. Tested for linux and darwin by patched `sys.platform`, and by the Hypothesis property on the three platforms. These run on the Ubuntu CI.
- **TOCTOU no worse:** `_pin` is cached and `resolve()` still compares `identity()` and re-runs `protected_installation` (descriptor loop) on every call. The helper adds one `resolve` and one `stat`, and both are covered by the pinned identity. Link count stays out of `identity()` (test `test_multi_link_identity_change_after_pinning_is_refused`; the DoS reason in the task is sound). No new window. A failure of `windows_roots()` inside the helper propagates as an exception, which is fail-closed (`cli_identity` already maps `OSError`).
- **Tests real and red:** `test_native_authority.py` with HEAD `native_authority.py` in a scratch copy: **12 failed, 35 passed, 8 skipped**, matching the implementer's claim (the failures are the admission tests, the helper tests, the property and the descriptor-message test). The refusal guards pass on both sides by design. On the fixed tree: `test_native_authority.py` + `test_agy_round3.py` 121 passed, plus the 3 pre-existing host failures of finding 3.
- **Class sweep:** `git grep st_nlink` over `*.py,*.json` finds the 2 changed sites and 18 strict ones (`agy_backend.py:178,338,702`; `agy_hooks.py:130`; `codex_hooks.py:519,560`; `hooks/agy_guard.py:70`; `hooks/codex_guard.py:112`; `hooks/shell_targets.py:1936`; `worktree_acl.py:149,193,208`; plus `src/image_correction/correction_jobs.py:4155` and `tests/fixture_cleanup.py:130`). All guard project-written state, tokens or artifacts, none an OS installation executable. No native-authority executable path goes through any of them. No missed sibling or caller. The only callers of `protected_installation` are `resolve` and `test_agy_round3.py` (the hardlink case there calls it directly and refuses before the ACL read, so site 2 has its own coverage). Not measured by the implementer, and still not measured here: the `agy_command` and `codex_command` user installations (untracked local profiles). They stay under `== 1` unless under a root.
- **Literal classes:** `1` safety-bound; `links < 1` safety-bound; `"win32"` protocol-bound; no ceiling literal; test SDDL strings test-only. Complete and consistent with the audit table. No new configuration value, so no override or refusal row is missing.
- **Not run here:** Windows-only fixtures on Ubuntu CI (skipped by design, need a Windows dispatch); mutants (the implementer's 7 are not repeated, brief allows a sample, and the two probes above reached the same coverage); no hard link to a system file was created.

### Coverage table

| Dimension / class | Result | Where checked |
|---|---|---|
| Alias in worker-writable directory outside roots | clean | `_link_count_ok` False -> `_pin` refusal; test |
| Alias in user-writable directory under `C:/Windows` | clean, refused by directory descriptor | real-SDDL test; host scan of 340 directories |
| Protected-location link to worker content | clean, file descriptor | test with writable file SDDL |
| Descriptor is per file, not per link | clean | documented (task, row 1) |
| TOCTOU, identity pin, count not pinned | clean | reasoned + identity-change test |
| Early return before descriptor loop | clean, helper only returns bool; loop unchanged | code `:410-439` |
| Case, 8.3, `\\?\`, trailing separator, drive-relative | clean | host probe |
| Reparse or junction ancestor | clean | `no_links` first; real-junction test |
| Script wrappers (`.cmd`, `.bat`, `.ps1`) | clean | `absolute()`; test |
| POSIX behaviour | clean | truth table, linux/darwin and property tests |
| Link-count ceiling / DoS by raising the count | clean (none, by ruling) | no constant; nlink 12 and 22 tests |
| Class sweep of `st_nlink` sites | clean | grep, 18 strict sites classified |
| Red on unfixed code | clean | scratch run, 12 failed |
| Literal classes, configuration audit | clean | audit table |
| Digest pins | clean for tracked pins; finding 2 for local records | grep |
| Docs | clean; no document states the old single-link rule for native authority; docs at acceptance | grep of `*.md` |
| Lifecycle, cleanup, secrets | clean | no process started; `.secrets/` not opened; scratch removed |

### Handoff

- **Current status:** review complete, verdict ACCEPT, no P0-P2; scratch `.tmp/nlink-review/` removed.
- **What was already done:** diff, sweep, host probes (no file created), changed tests run once, red check on HEAD code.
- **What the next agent must do:** combine with the Gemini review; optionally apply the wording fix of finding 1; after commit, requalify any local Agy/Codex records (finding 2); Windows dispatch for the Windows-only fixtures; decide on the pre-existing host test and its placeholder profiles (finding 3).
- **What must not be repeated:** a link ceiling or a count in `identity()`; creating hard links to system binaries; rerunning the red check or the host probes on the same bytes.

## Gemini review and PM disposition (2026-11-21 23:2x)

- Gemini `nlink-rev-1`: ACCEPT, all 7 checks clean, no finding (full text: root `.tmp/agy-work/nlink-rev/gemini-review.md`).
- Finding 1: fixed by the PM (comment only, `native_authority.py:380` "may raise").
- Finding 2: residual; requalify local Agy/Codex records at the next Codex/Agy install.
- Finding 3: residual; pre-existing host test needs the local profile overlay.
- `native_git`: stays `Git/mingw64/libexec/git-core/git.exe` (PM decision pending user review; `cmd/git.exe` passes now, kept off for the pipe-hold note in `R3_MEMORY_HOOKS_REVIEW.md:90`).
- Windows manual dispatch: pending, batched with the next feature completion (decision 118).
