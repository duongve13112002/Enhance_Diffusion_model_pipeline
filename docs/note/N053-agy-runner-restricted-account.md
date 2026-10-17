# N053: Restricted Windows account for Antigravity (agy) implementation

Status: set up and probed on the operator's Windows 11 laptop on 2026-10-03 (agy 1.2.16, `gemini-3.8-flash-high`). Linux: `not_run`. User decisions 133 (Gemini as a third family) and 134 (Gemini implements easy and medium work at tiers 1-2).

## Why a separate account

Antigravity's `agy` CLI has no working containment on Windows:

- In headless mode (`agy -p`) under the default policy, file reads are allowed only inside the working directory. Reads outside it, writes and commands are auto-denied, and the turn ends.
- `permissions.allow` rules in `~/.gemini/antigravity-cli/settings.json` are honoured for `read_file(<dir>)` and `write_file(<dir>)`. Upstream issue google-antigravity/antigravity-cli#548 says `-p` ignores them; that did not reproduce on 1.2.16.
- A `command(...)` allow rule lets the agent run code with the operator's full rights. Code that the agent writes and then runs through pytest can read any file the operator can, including `.secrets/` and other tools' tokens.
- `--sandbox --dangerously-skip-permissions` wrote and read outside the workspace in the safety trial. The documented sandbox presets apply to macOS and Linux; Windows still uses the older permission system.

Codex is safe here because it runs as a separate sandbox user that Windows denies access to `.secrets/`. N053 applies the same idea to `agy`: the containment boundary is a Windows account and its folder permissions, not the agent's own rules.

## Design

| Piece | What it does |
|---|---|
| Local standard account `agy-runner` | Not an administrator. Its password is typed only by the machine owner and stored only by Task Scheduler. |
| "Log on as a batch job" right | Needed by a scheduled task with a stored password. Without it the task fails with `0x80070569` (`ERROR_LOGON_TYPE_NOT_GRANTED`). |
| Folder rules (`icacls`) | Full deny on the operator-chosen `-DenyAllRoots`, for example the projects parent and personal data folders. A write deny on the drive root itself. Read-only on the project. Full deny on `.secrets/`. Modify on `.tmp/agy-work/` only. Read and execute on the `.venv` base interpreter (`home=` in `pyvenv.cfg`), which usually sits in the operator's profile. Explicit rules on a closer folder take precedence over inherited denies, which is what re-opens the project and the workspace. |
| `<SystemDrive>\Tools\agy` | A copy of `agy.exe` plus the job wrapper, with inheritance removed. Administrators and SYSTEM have full control; the operator and `agy-runner` can only read and execute. The account therefore cannot plant code that the operator later runs. |
| Scheduled task `AgyRunner` | Runs the wrapper as `agy-runner` at limited run level, one instance at a time, for at most 2 hours by default. Its security descriptor lets the operator's non-elevated account start and read it. |
| `.tmp/agy-jobs/` | Holds `job.json` and the prompt. The operator writes them; the account can only read them. |
| `.tmp/agy-work/<workspace>/` | The job's copy of the sources and tests. Gemini edits files and runs tests here. |
| `.tmp/agy-work/_results/` | `<id>.json` holds agy's reply. `<id>.stderr.txt` holds agy's stderr, `<id>.error.txt` is written when the wrapper refused the job, and `<id>.done` holds the exit code. |

On every run, the wrapper validates each job field against a closed pattern and points TMP, TEMP and TMPDIR into the workspace. It sets `PYTHONNOUSERSITE` and `PYTHONDONTWRITEBYTECODE`, then writes the account's own agy `settings.json`: read and write on the workspace root, `command(*)`, and a read deny on `.secrets/`. `command(*)` is acceptable only because the Windows account is the boundary.

## Setup (machine owner, once)

1. Install `agy` for your own account and sign in once. The PM never runs the remote installer.
2. In an elevated Windows PowerShell, choose the deny roots for your machine and run the setup script:
   `powershell -ExecutionPolicy Bypass -File scripts\agy-runner\setup.ps1 -DenyAllRoots 'D:\Projects','D:\Personal'`
   - The first run rewrites permissions on every file under those roots and can take many minutes.
   - Reruns skip folders that already carry a rule. They also re-register the task, so type the account's current password.
3. Sign the account in to Antigravity once: `runas /user:agy-runner "<ToolDir>\agy.exe"`.
   - The `runas` console does not support Ctrl+C copy. Select the sign-in URL with the mouse and press Enter to copy it.
   - Open the URL in any browser on the same machine. The OAuth callback reaches the account's loopback listener.
   - Finish the sign-in, then type `/exit`.
   - Alternatively, sign in to Windows as `agy-runner` once and run `agy` there.
4. Optional history for diagnosis: `wevtutil set-log Microsoft-Windows-TaskScheduler/Operational /enabled:true`.

Undo with `scripts\agy-runner\undo.ps1`, passing the same `-DenyAllRoots`.

## Use (PM or any agent on the operator account)

1. Create `.tmp/agy-work/<workspace>/`. Copy in only the files the job needs; never copy `.secrets/`.
2. Run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\agy-runner\invoke-job.ps1 -Workspace <workspace> -PromptPath <prompt.md> -JobId <id> [-Conversation <uuid>] [-TimeoutMinutes 30]`.
   - Pass `-Conversation` to continue an earlier job with review feedback.
   - The script refuses to submit while the task is already running.
3. Read `ResultPath`. Gemini's code changes are in the workspace.
4. The required reviewer reviews the change, and only then does the PM copy it into a worktree (decision 134 review row).
5. Delete the workspace and the result files when done (decision 109).

The job prompt should give the exact test command, for example `& '<project>\.venv\Scripts\python.exe' -m pytest -q -p no:cacheprovider <tests>`. The account has no write access to the project's `.git`, so Gemini cannot commit.

## Verified on 2026-10-03

A PM probe ran as `agy-runner` inside a job and printed only `ALLOWED` or `DENIED`, never names or contents.

| Check | Result |
|---|---|
| List `.secrets/` | DENIED |
| List the operator's `.codex` and `.gemini` folders | DENIED |
| List another project | DENIED |
| List a personal data folder | DENIED |
| Write to the project root, `.tmp/`, `models/`, the drive root or the tool folder | DENIED; no file appeared |
| Read the project README | ALLOWED |
| Write in the workspace | ALLOWED |

In the same jobs Gemini fixed seeded bugs and ran the `.venv` pytest itself: 2 passed, then 1 passed through `invoke-job.ps1`.

## Known limits and gotchas

- **Network:** the account keeps network access, because Gemini needs it. Nothing secret is readable to it, but its own Antigravity sign-in token is.
- **Other writable places:** the account can still write to its own profile and to the usual world-writable places on the system drive.
- **Password reset:** an administrator reset (`net user agy-runner *`) destroys the account's stored Antigravity sign-in (Windows DPAPI), so sign in again afterwards. To change the password without losing the sign-in, change it while logged in as `agy-runner`, then rerun setup.
- **Updates:** the tool-folder copy of `agy.exe` does not self-update. Run `scripts\agy-runner\update.ps1` in an elevated Windows PowerShell (same Windows account that installed agy): it refuses while a job or `agy` process runs, runs `agy update` on the operator's install, copies `agy.exe` and `agy-job.ps1` into the tool folder, reapplies the folder rule with the files inheriting it, and checks the hashes. No password is asked and the sign-in is kept. Verified 2026-10-17 by the user's run (agy 1.4.0 -> update; local and global hashes equal; files inherit the folder ACL).
- **Weak password:** the password was typed by the user and must be strong. The account is local and not an administrator, but a weak password matters if remote logon is enabled on the machine.
- **Linux:** not qualified. Use agy's own sandbox there only after a separate trial.
