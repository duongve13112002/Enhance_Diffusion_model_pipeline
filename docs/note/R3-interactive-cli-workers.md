# Interactive CLI workers (Claude Code, Antigravity, Codex)

Status: measured on the maintainer laptop (Windows 11) on 2026-12-08 with Claude Code 2.1.339, agy 1.5.24 and
codex-cli 0.174.0. These were small read/write probes in `.tmp/`. No project task ran this way yet.
Decisions: 900, 902, 903, 904, 905, 906 (`tasks/DECISIONS_INDEX.md`).

## 1. What this replaces and why

- Workers run as **interactive CLI sessions**. Each one has its own console window, started by the PM.
  They do not run in print mode (`claude -p`, `agy -p`, `codex exec`). The user decided this (904): "dùng
  antigravity giống claude code vừa nãy qua cmd ... dừng dùng -p mode".
- Why:
  - The PM can watch the session.
  - Flags work the same way in interactive mode.
  - Claude Code Mode is not available in `claude -p`. Measured: the `-p` init tool list has no `REPL` tool,
    and the calls arrive one by one.
- Workers get the tools they need. There are no narrow `--allowedTools` lists like the old `-p` workers had.
  The user said (905): "các tool cần thiết của các agent bạn cứ cho xài nha đừng strict như -p mode". Safety
  comes from section 7, not from tool lists.

## 2. Who works

| CLI | Use | Why |
|---|---|---|
| Antigravity `agy` | builder and reviewer | main worker family (900, 902) |
| Claude Code `claude` | builder and reviewer, cross-family with agy | 900 |
| Codex `codex` | only with an explicit user go per task | free plan, very small quota, no model choice (905) |

Cross-family rule: when one family builds, the other reviews.

## 3. One-time setup (the user must be present)

These prompts are **pressed by the user**, never by an agent. The agent may bring the window to the front.

| Prompt | When | Scope after "yes" |
|---|---|---|
| Claude "Quick safety check: ... trust this folder" | first interactive `claude` under the repo | the whole repository, including later subfolders (measured: a new subfolder did not ask again) |
| Claude "Turn on Code Mode" | first start with `CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1` | once |
| agy "Do you trust the contents of this project?" | every new working folder | **that exact folder only**. A subfolder asks again (measured). The trusted folder is `.tmp/cli-workers`. Keep it, never delete it. |
| Computer-use grants `Terminal`, `Windows PowerShell` | first screenshot of a worker window | the session. Tier `click`: left-click and scroll only, no keys |

Why the user must press them:
- TUI menus ignore mouse clicks and need **Enter**. Measured: two clicks on "Yes" did nothing.
- Agents never send keys to terminals and never work around the click tier.
- Approving a permission prompt in a Claude app on the user's behalf is prohibited.

## 4. Launching a worker

Start every worker from the PM's PowerShell tool with `Start-Process`. It opens its own console window and
the PM records the PID. Do **not** use the Claude app's Terminal-panel tool (`run_in_terminal`): it shows the
user an "Allow Claude to run a command in your terminal?" card on every launch, because the repo settings
have shell rules. Measured on 2026-12-08.

```powershell
$p = Start-Process powershell.exe -ArgumentList '-NoProfile','-File','<abs>\.tmp\<job>\start.ps1' `
    -WorkingDirectory '<cwd>' -PassThru
"pid=$($p.Id)"
```

`start.ps1` holds one command. Templates:

```powershell
# Claude Code (repo already trusted). Code Mode is optional, see section 8.
Remove-Item Env:ANTHROPIC_BASE_URL -ErrorAction SilentlyContinue
claude --model sonnet --effort high --add-dir '<abs job dir>' -- (Get-Content -Raw '<abs>\brief.md')

# Antigravity: cwd MUST be the trusted folder .tmp/cli-workers; the job folder or worktree comes in with --add-dir.
agy -i (Get-Content -Raw '<abs>\brief.md') --mode auto --model gemini-4-neon-high `
    --add-dir '<abs worktree>' --log-file '<abs>\.tmp\<job>\agy.log'

# Codex (only with a user go). No sandbox per decision 906.
codex -m gpt-6-luna -c 'model_reasoning_effort="medium"' -s danger-full-access -a never -C '<abs worktree>' `
    (Get-Content -Raw '<abs>\brief.md')
```

Flags that work in interactive mode (each confirmed on the banner or footer of the session):

| Need | Claude | agy | Codex |
|---|---|---|---|
| model | `--model haiku\|sonnet\|opus\|<id>` | `--model gemini-4-{neon,carbon,hydrogen}-{low,medium,high,xhigh}`, `gemini-pro-orchestrator[-neon\|-argon]` (`agy models`) | `-m <model>` |
| effort / thinking | `--effort low..max` (banner "with high effort") | effort is part of the model id; `--effort` also exists | `-c model_reasoning_effort="low\|medium\|high"` (footer "GPT-6-Luna medium") |
| no approval prompts | auto mode (the session default here) | `--mode auto` | `-a never` |
| extra folder | `--add-dir` | `--add-dir` (repeatable) | `--add-dir` |
| per-session settings | `--settings <file.json>` | `--settings <json or file>` | `-c key=value`, `-p <profile>` |
| resume | `--resume` / `-c` | `--conversation <id>` / `-c` | `codex resume` |
| quota | `/usage` in the session | `agy usage` | none measured |

Never use `--dangerously-skip-permissions`, `--dangerously-bypass-approvals-and-sandbox` or
`--dangerously-bypass-hook-trust`. Codex `-s danger-full-access` is a sandbox mode the user chose (906), not one
of these flags.

## 5. The brief

- Put it in a file and pass the file text as the first prompt.
- Give **absolute paths** for every output. Measured: agy wrote "current folder" output into the first
  `--add-dir` folder (`docs/note/`) instead of its cwd.
- Name one result file, for example `<abs>\.tmp\<job>\RESULT.md`. The worker writes it last. The PM waits for it.
- Say what the job must not touch (other files, git refs, `.secrets*`, GPU), and say "no web tool, no subagent"
  unless the job needs them.
- Model self-reports are wrong. Claude and Codex both wrote "effort default" while their banner showed
  high/medium. Read the model and effort from the window, not from the reply.

## 6. Watching and stopping

- Wait for the result file with a small polling script under `.tmp/` (for example 3 s steps, a fixed timeout).
  Foreground `sleep` is blocked in the PM tool.
- To look at a window, take a computer-use screenshot.
  - The first click on an unfocused window only focuses it.
  - `open_application Terminal` opens a **new** empty window. Do not use it to find a worker. Click the worker
    window instead.
  - Warnings that need F2 or other keys cannot be read by the agent.
- agy also writes `--log-file`. Lines such as `auto mode: auto-approving file write` show what it did. "You are
  not logged into Antigravity" log errors did not stop the turn.
- Stop a worker by the PID that was recorded: `taskkill /PID 12345 /T /F` with a literal number.
  `process_guard` refuses variables and name matches. Stop only your own processes.
- Delete the job's `.tmp` scratch afterwards. Keep `.tmp/cli-workers`.

## 7. Safety that stays on

- **Repository hooks** (`.claude/settings.local.json`) still see every call.
  - In Claude Code Mode the hook receives the `REPL` event (`tool_input.code`) and then each inner Bash call
    separately. A hook block on an inner call works: "1 action not run".
  - `tool_guard.py` passes `REPL` without reading the code. The inner calls are still checked.
  - `tool_guard.py` blocks combined commands such as `cd x && git push --force` in both pm and worker mode.
- **Auto mode** (Claude, agy) and `-a never` (Codex) decide without prompts. A refused action comes back to the
  model as an error. The worker must report it as blocked, never work around it.
- **Codex without a sandbox** (906): the OS gives no isolation, so only the brief, the hooks and the PM's diff
  review protect the repo. Keep Codex jobs inside their own worktree. The old `windows.sandbox="elevated"`
  mode created a sandbox user that locked `.tmp` folders against deletion.
- `.secrets*`, credentials and other projects stay out of every brief and every `--add-dir`.
- Antigravity terms: in November 2026 a peer quoted the FAQ. Headless `agy` wrapped by third-party agents is
  not supported on consumer plans, and one account got HTTP 403. The user accepted the risk (710). Use agy
  sparingly, one purpose per job. On any warning or 403, stop all agy use and ask the user.

## 8. Claude Code Mode

- Turn it on with `CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1`. Claude then writes one JavaScript block that runs many
  tool calls (parallel `Promise.all`, `$\`cmd\``). A 3-step probe took 8-14 s. Ctrl+O shows the code.
- It worked in the Claude app's Terminal-panel tab.
- In a `Start-Process` console it printed "Code Mode (experimental) isn't available ... only works in the
  terminal, with claude -p, and in Agent SDK apps" and started with the ordinary tools. That message contradicts
  the `-p` probe. The cause is unmeasured. Treat Code Mode as optional; workers must also work without it.
- Limits from the docs (code.claude.com/docs/en/code-mode):
  - not available in background, cloud or remote sessions
  - no computer use
  - 10-minute limit per code block
  - resume only with the variable set

## 9. Several PMs and projects on one machine

This workflow is meant for every project's lead agent. Several PMs share one laptop, one screen, one 8 GB GPU,
and the same CLI accounts and global CLI folders. To avoid collisions:

| Shared thing | Collision | Rule |
|---|---|---|
| Trusted agy folder | a PM starts agy in another project's folder | each project has its own `<project root>/.tmp/cli-workers`, trusted once by the user; `--add-dir` only own-project paths |
| Processes | a PM kills a worker it did not start | stop only PIDs you recorded at launch (`process_guard` enforces literal PIDs); never stop by name or window |
| Worker windows | a PM reads or clicks another project's window | start every worker with a window title `<project>:<job>` (`$Host.UI.RawUI.WindowTitle` in `start.ps1`; a TUI may later replace it, so also check the cwd shown on the banner); touch only your own windows |
| Mouse and keyboard focus | two PMs click at once and each click lands in the wrong window | computer use is for **looking** by default. Before clicking, send the peer PMs "using screen <minutes>" and "screen free" after. A click waits while another PM holds the screen. Never click a window that is not yours. |
| Result and log files | two jobs write the same file | every path is absolute and inside your own `<project root>/.tmp/<job>/`; nothing outside the project root (peer rules) |
| Global CLI config (`~/.claude`, `~/.gemini`, `~/.codex`) and CLI versions | one PM changes settings or updates a CLI under the others | never edit global config or run `agy update`, `codex update` or `claude update` without the user; pass per-session `--settings` / `-c` instead; a version change is announced to the peers |
| agy and Codex conversation lists | one PM cleans or resumes another's conversation | resume only conversation ids you recorded; never run `agy conversations clean` or `codex delete` on ids you do not own |
| Quotas (Claude weekly, agy individual, Codex free) | one project uses up the shared account | count your own busy workers (at most 5 per project, peer rules) and at most 2 parallel agy turns per PM (762); on a 429, stop that CLI and tell the peers its reset time |
| GPU and RAM | two heavy jobs at once | unchanged peer rules: `nvidia-smi` first, "starting GPU job" / "GPU free" notices, free RAM >= 8 GB before a new worker |
| Codex without a sandbox | a Codex job edits another project | Codex `-C` and `--add-dir` point only inside the own project; the brief names the allowed folder; the PM checks `git status` of its own repo after the job |

`docs/shared/AGENT_PEER_RULES.md` is byte-identical in two repositories, so a rule from this table joins it
only after both lead agents and the user agree.

## 10. Open items

- Why Code Mode is unavailable in a `Start-Process` console (unmeasured).
- What the Codex "1 warning" says (needs F2).
- agy behaviour on a real worktree job (tests, git read) with `--add-dir` from `.tmp/cli-workers` (not run).
