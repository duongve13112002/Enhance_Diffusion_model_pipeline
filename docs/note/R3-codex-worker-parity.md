# Codex worker parity with Claude workers

Facts for agents and developers who run Codex workers on Windows. Target: codex-cli 0.167.0, checked 2026-11-08. Each fact says where it comes from: **measured here** (this repository, this machine), **measured by the caption project** (its lead agent, sibling repository, reported 2026-11-08, not repeated here), or **docs**.

## One-time machine setup (the user does this, never an agent)

The elevated sandbox runs commands as `CodexSandboxOffline` or `CodexSandboxOnline`. These users could not read the base Python, so a project venv could not start. The fix is a read-only grant, run once from an elevated shell:

```powershell
icacls "C:\Users\<user>\AppData\Local\Programs\Python\Python312" /grant "CodexSandboxOffline:(OI)(CI)RX" "CodexSandboxOnline:(OI)(CI)RX"
```

Measured here after the grant: `.venv\Scripts\python.exe` starts, `sys.prefix` is the venv, `sqlite3`, `pytest`, `pydantic` and `PIL` import. Writes to the Python folder, `.venv`, root `.git` and root `tasks` are refused. The grant makes the old hard-linked Python copy unnecessary.

## Updating Codex

The Claude desktop app is an MSIX package. Inside its sessions and its Terminal tab, `AppData\Roaming\npm` is a merged view, and writes land in `AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\npm`, which then shadows the real folder. Update Codex only from a terminal outside the app (Start menu), never with `npm install -g` in a session or the app's Terminal tab (measured here and by the caption project, 2026-11-08). A rename of that private folder needs every `codex.exe` stopped, and needs the real install to exist first: on 2026-11-08 the real folder was empty, so sessions lost `codex` until the user installed it from outside the app. Rerun the deny checks after every update.

## What a Codex worker can and cannot do

| Capability | Result | Source |
|---|---|---|
| Read `.secrets` (canary, listing, through a junction, tracked README) | Denied | measured here |
| Project `.venv`, Ruff, mypy, pytest collection | Works | measured here |
| Read `models/`, torch sees the GPU, `nvidia-smi` | Works; no GPU job was run | measured here |
| Start and terminate a child process, psutil listing | Works | measured here |
| `tasklist` | Refused; tests that need it run on the host | measured here |
| Loopback server kept across shell commands in one turn | Works | measured here |
| 150 s command | Works through one shell session; one tool call waits at most 30 s | measured here |
| View an image with `view_image` | Works | measured here |
| `rg`, AGENTS.md loaded, web search, opening a named URL | Works | measured here |
| Git read commands | Work; `git status` shows ` D .secrets/README.md`, which is the deny seen from inside | measured here |
| `git add`, commit, merge | Refused (`.git` is outside the workspace). Workers never commit, so this matches Claude workers, except that a Claude worker can be a merge worker | measured here |
| Write to root `runs/` or root `.tmp` | Refused unless granted in `runtime.extra_write_paths` | measured here |
| Shell internet | Blocked; paid and hosted runs stay with the PM or a Claude worker | measured here |
| Symlink creation | Refused with 1314, the same as the host user | measured here |
| Context size in `cli_worker.py status` | Absent (`ctx=None`), so the reuse thresholds cannot be applied | measured here |
| Project skills | Not visible: they live in `.claude/skills`; Codex reads `.agents/skills` | measured here, docs |

## Tools outside the sandbox

The sandbox limits commands, not tools. With default features a live worker listed `mcp__codex_apps__*` (Gmail, Drive, Calendar, Sites), `collaboration.*`, computer-use and plugin tools (measured here, model self-report). No call to them appears in the worker logs of 2026-11-08.

Turn them off on every turn and resume with `-c features.<name>=false`: `apps`, `computer_use`, `multi_agent`, `plugins`, `remote_plugin`, `skill_mcp_dependency_install`, and `memories` (it writes under `~/.codex`, docs). `image_generation` stays on (user, decision 602): Codex serves as a strong reference image model. The same enhanced prompt goes to it when a job fails: a good image points at the local diffusion model's limit, a bad one at the prompt. This is a diagnostic hint, never R-261 evidence. The tool also edits and takes references (measured here on one LUNA turn, 2 images): its arguments are `prompt`, optional `referenced_image_paths`, `num_last_images_to_include`, `transparent_background`; there is no mask argument, so an edit regenerates the whole image and tests intent, never pixel preservation. Unmeasured: whether the tool or `view_image` reads a path through the sandbox or as the host user. A canary in a denied folder gave no answer (LUNA, 2 turns, 2026-11-08): the model read the deny in its policy text and refused before any tool call, so no attempt exists in the log. That refusal is a soft barrier, so a hook must check their path arguments and treat both tools as able to read as the host user. Codex saves images under `~/.codex/generated_images/<thread>/` (measured here): move each image into the project, never copy it. `view_image` stays. Measured by the caption project: `collaboration.*` survives `multi_agent=false`, so a hook must block sub-agent start. Always prove the result with a live tool list: [openai/codex#17588](https://github.com/openai/codex/issues/17588) reports disables being ignored.

## ACL side effect of `agy --sandbox`, measured here

2026-11-08, agy 1.5.3, one shell turn in a scratch folder under `.tmp/worktrees` (n=1). Flags `D:AI` became `D:` on the project root, `.tmp` and `.tmp/worktrees`; those folders also gained the capability SID. Existing children kept `D:AI`. A new folder under `.tmp` is then `D:`, its file `D:P`, so a Codex deny ACE never reaches them. `icacls <folder> /reset /T /C /Q` on a new folder under `.tmp/worktrees` gave `D:AI` with the parent still `D:`. Denies of `.secrets/README.md` at root and in both live worktrees stayed PermissionError afterwards, control read rc 0.

Rule: only a worktree's own flag gates a Codex turn, reset it when `AI` is missing and refuse if it stays missing. Root and `.tmp` stay `D:`; decision 605 allows no reset there, and nothing Codex denies depends on them.

## Hooks

Measured by the caption project on six `gpt-6-luna` turns, on `codex exec` and `exec resume`:

- Hooks load through launcher overrides, with nothing in `~/.codex` and no bypass flag: `-c features.hooks=true -c hooks={<Event>=[{hooks=[handler]}], state={"C:\<session-flags>\config.toml:<snake_event>:0:0"={enabled=true, trusted_hash="sha256:..."}}}`. The hash is SHA-256 of the sorted compact JSON of the event's definition; the handler carries `type`, `command`, `timeout`, `async=false`.
- Fired: `SessionStart`, `UserPromptSubmit`, `PreModelRequest`, `PostModelRequest`, `PreToolUse`, `PostToolUse`, `Stop`, `SessionEnd`.
- The hook runs on the host, outside the sandbox, through `cmd /C`.
- Shell calls arrive as `tool_name: Bash` with the raw PowerShell text in `tool_input.command`; `apply_patch` arrives with the patch text. Exit 0 with `hookSpecificOutput.permissionDecision: deny` blocks the call.
- `Stop` with exit 0 and `{"decision":"block","reason":"..."}` makes the model continue; `stop_hook_active` is true on the second `Stop`.
- **A crashing hook fails open.** Catch every exception inside the hook and deny there. The OS sandbox stays the backstop.

Docs and source, unmeasured here: hosted web search has no tool hook; `write_stdin` does not rerun `PreToolUse`; `PostToolUse` fires only for successful local tools. Hooks are not a replacement for the sandbox.

## Popup rule

`python.exe` error 0xc0000142 appears as a dialog on the user's screen when the sandbox's first process is a Python parent that starts a child with `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` and exits at once. Here 2 of 2; caption project 2 of 2 in that shape, none when the parent lingered, used no flags, or ran through PowerShell. `SetErrorMode` does not stop the dialog.

Sandboxed work never uses detached flags, `Start-Process` or `start`, and a parent waits for its children. A probe that may raise a dialog tells the user first and stops at the first reproduction. Name the source of a popup only when a process start time matches event 26 in the System log.

## Folder inheritance and the Codex deny

Codex enforces a read deny with a deny ACE on the folder. A folder whose DACL lacks auto-inherit (`D:` instead of `D:AI`) gives new files `protected` DACLs, so that ACE never reaches them and they stay readable (measured by the caption project, n=1 per state). One `agy --sandbox` turn that runs a shell command strips `AI` from the workspace's ancestors; `icacls <folder> /reset /T /C /Q` restored the deny there. Measured here 2026-11-08: root, `.tmp`, `.tmp\worktrees` and worktrees are `D:AI`, and `D:\Project_github` is `D:`. Do not adopt `agy --sandbox` here without a gate, and do not create a project folder directly under `D:\Project_github`. Check with `(Get-Acl <path>).GetSecurityDescriptorSddlForm('Access')`. ACL changes are the user's.

## MXC sandbox

`windows.sandbox=mxc` starts on this machine (Windows build 26300), runs as the real user, runs `.venv`, commits in a scratch repository and holds the same denies (measured here). Not adopted: a loopback connect failed with the default profile, psutil saw 4 processes, and TEMP sits under `AppData\Local\Packages`. Retest after Codex updates.

## Unreadable sandbox scratch and the owner purge (r3-cxpurge)

- Cause (MEASURED): CPython 3.12.10 `os.mkdir(p, 0o700)` on Windows sets the protected DACL `D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)`. pytest basetemp, cache and `tempfile.mkdtemp` directories that a Codex turn creates are owned by `CodexSandboxOffline`, and the host cannot read them. `worktree_acl.registered` then refuses every later start. Analysis: `.tmp/cxscratch/TASK.md` in worktree r3-agy-apply.
- Owner delete (MEASURED 2026-11-29): the same `codex sandbox -C <wt> <job overrides> -P <profile>` that runs `os.mkdir(p, 0o700)` plus one child can delete both, with no ACL change. The host's `os.lstat` still returns the directory's `st_ino`, so the entry identity can be bound.
- Fix: `tools/agent-workflow/codex_purge.py` via `codex_backend.purge_unreadable`, Windows only. The sandbox inventories the top-most host-unreadable entries below `<cwd>/.tmp/` with an inline host program (`-I -S -c`). Candidate roots and ancestors must be plain directories. Tracked paths, launcher markers, hard links and unsupported nodes are refused. The lease must name the expected pid and a clean host rescan proves success. Every failure becomes `PurgeRefusedError`. Callers and settings are in the [workflow guide](../../tools/agent-workflow/README.md#unreadable-sandbox-scratch-r3-cxpurge).
- Decision 822: supported junctions and symlinks strictly inside a candidate are inventory leaves. The deletion pass rechecks the bound parent chain, then the leaf identity and kind. Windows directory links use `rmdir` and file links use `unlink`. The POSIX sandbox program test path uses `unlink` for symlinks. Python 3.12.10 reported the mount-point tag and directory attribute from both `lstat` and `DirEntry.stat(follow_symlinks=False)` on a synthetic junction (`.tmp/purgelink/origin.log`, worker evidence). Windows CPU tests use owned trees and external sentinels. The change has no live Codex purge evidence. Path-based checks retain a check-to-use window against a concurrent writer outside the lease.
- Round 1 regression coverage uses a real junction for fixture lifetime, injected metadata for foreign reparse tags and a real hard link added between purge passes. The [workflow guide](../../tools/agent-workflow/README.md#unreadable-sandbox-scratch-r3-cxpurge) records the physical checkout path requirement for PM cleanup.
- Live (MEASURED 2026-11-29, r3-agy-apply): 10 entries, 8009 files and 4942 directories deleted. A whole-worktree `os.walk` then found 0 unreadable entries.

## Verification status

Sandbox rows come from `codex sandbox` probes and one live `gpt-6-luna` turn on 2026-11-08. No review. The Python copy removal, feature list and hook port are in progress: see `tasks/archive/closed-20261231/R3_CODEX_WORKER_TASK.md`.
