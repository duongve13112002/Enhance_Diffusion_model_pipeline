# Interactive CLI workers (Claude Code, Antigravity, Codex)

Status: measured on the maintainer laptop (Windows 11) on 2026-12-08 with Claude Code 2.1.339, agy 1.5.24 and
codex-cli 0.174.0. These were small read/write probes in `.tmp/`. No project task ran this way yet.
The tracked launcher (sections 4, 7.1, 7.2) was accepted on CPU tests only (task cliint); live probes P1-P5 are `not_run` (section 10).
Decisions: 900, 902-906, 904-920 for the launcher (`tasks/DECISIONS_INDEX.md`).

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

Use the tracked launcher `tools/agent-workflow/interactive_worker.py` (decisions 904-920; the draft
`.tmp/pm-scripts/iworker.py` is retired). Do **not** use the Claude app's Terminal-panel tool
(`run_in_terminal`): it shows the user an "Allow Claude to run a command in your terminal?" card on every
launch (measured 2026-12-08).

```text
<root .venv python> -B tools/agent-workflow/interactive_worker.py start --backend claude|codex|agy --name N --role R \
    --cwd <worktree> --brief <brief.md> --result <abs result.md> [--model M] [--effort E] [--task-file F] \
    [--git-guard readonly|merge] [--mcp default|minimal] [--codex-config F --codex-go <text>] [--agy-config F] [--lint-waive W]
... status [--name N] | chat --name N --message T | stop --name N | retire --name N [--force-unknown] | watch --name N
... wait --name N [--idle-minutes M] [--poll-seconds S]   # background; exit 0 result, 3 dead, 4 timeout, 5 unknown, 6 idle at prompt
```

**Supervisor gate (decision 939):** `start` and `chat` refuse before any side effect (exit != 0) unless this project's
supervisor heartbeat is alive (`pm_invariants.supervisor_alive`; state dir `AGENT_WORKFLOW_STATE_DIR` or
`.tmp/pm-state`, file `supervisor_heartbeat_file` of `hooks/pm_invariants_config.json`; a bad hook config refuses
too). Fix: run `.tmp/pm-scripts/pm-supervisor.ps1 -MaxMinutes 45` as a PM background task. `status`, `stop`,
`retire`, `watch` are never gated.

- `start` opens a console window (Windows: `console.windows` shell, title `<window_title_prefix>:<name>`) that
  runs a generated `start.ps1` (POSIX: `start.sh` from `console.posix`; `null` = refused as unsupported). The
  script passes the argv through `subprocess.list2cmdline` into `ProcessStartInfo.Arguments` (Windows PowerShell
  5.1 splits native arguments that contain double quotes; measured), holds the child handle, enforces the
  deadline (`taskkill /T` of the held handle) and writes `exit.json`. Only native `.exe` binaries inside the
  runtime `install_dirs` are used: npm `.ps1`/`.cmd` shims re-parse arguments (measured) and are refused.
  No `--version` run, no version pin (913).
- `status` shows PID + creation time, state, result file, idle state, usage (Claude: last transcript usage;
  Codex: context receipts; agy: hook counters, no per-job tokens), Claude `permission_prompt`.
  `watch` is a foreground poll (`watch_poll_seconds`): it records the exit receipt, marks idle and closes an
  idle console after `<backend>.idle_close_minutes`. `stop` and `retire` kill by PID + creation time (never by
  name); an unknown identity refuses, `retire --force-unknown` clears the row only when the console is provably
  not ours. Rows without `console_pid` (old draft rows) are ignored.
- **`wait` and idle at prompt (n7idle, port of prompt-enhancer-pipeline 7f7c1e3, read from its working tree: the
  commit diff was refused by the tool guard):** `wait` exits 6 when the worker has no result and no progress signal
  for `wait_idle_minutes` (required validated key in every role of `worker_profiles.json`, `agy_profiles.json`,
  `codex_profiles.json`, committed value 3 = the peer value, unmeasured here; `start` stores it in the row,
  `--idle-minutes` overrides, a row from before the key refuses without the flag). Claude consoles keep
  `<job>/progress.stamp` and `<job>/tool-running.<key>` through `ctx_nudge.py --job-dir/--tool-mark` hooks
  (PreToolUse, PostToolUse, PostToolUseFailure, Stop), so a long tool call is not idle; Codex and agy have no
  marker (receipts and `agy.log` are their only signals). Editing `agy_backend.py` changes its host code hash:
  recorded agy probes go stale and need a re-probe (not run here). Local agy/codex profile copies need
  `wait_idle_minutes` in every role. Unmeasured: live behaviour of the hooks and of `wait` on a real console.
- **State machine:** `running` -> `idle` (result file or Stop receipt) -> `closed` (`close_reason`: exit,
  idle, stop, gone, forced) -> `retired`. The deadline applies only while `running`; `job_deadline` is set at
  start and no resume console runs past it. Row schema: TASK file of cliint, section "Registry row schema".
- **`interactive_workers.json`:** every field required, unknown keys refused: `registry`, `jobs_dir`,
  `window_title_prefix`, `max_busy` (4, decision 818), `min_free_ram_gib`, `min_free_commit_gib`,
  `watch_poll_seconds`, `protected_paths`, `console`, and per backend the allowed models (decision 914: Codex
  `gpt-6-luna`, agy `gemini-4-hydrogen-*`; Claude any), `chat` route and `idle_close_minutes`; Claude
  `permission_mode` (`auto`, bypass forms refused, 909), `safety_denied_tools`,
  `permission_prompt_slack_seconds`; Codex `sandbox`/`approval` (`danger-full-access`/`never`, any
  `--dangerously-*` refused); agy `mode`, `trusted_cwd` (`.tmp/cli-workers`, 905), `git_context_max_bytes`,
  `git_context_timeout_seconds`. Role, model, effort, timeout, hooks and env come from the print-mode profiles
  (`worker_profiles.json`, codex/agy profiles, `cli_runtime.json`) with their validators.
- **Roles and gates:** `start` refuses on a brief-lint failure (`--lint-waive`), a model outside
  `allowed_models`, a missing Codex go (`--codex-go`, per task, user decision 905), `deny_guard.mode != block`,
  too little free RAM/commit, or a full busy cap. `max_busy` counts print-mode and interactive rows together
  (both directions); an unknown process identity refuses admission. Decision 920: every print-mode rule
  (admission, stop only own PIDs, secrets, worktree rules, no version-based gating exceptions) applies unchanged.
- **Safety flags:** no OS sandbox on any CLI (908): Codex `-s danger-full-access -a never`, agy without
  `--sandbox` (`enableTerminalSandbox: false`), Claude `auto` plus safety denies only, no tool allow-list (909).
  Never any `--dangerously-*` flag.
- agy: cwd is always the trusted `.tmp/cli-workers`; the worktree comes in with `--add-dir`. One static
  `.tmp/cli-workers/.agents/hooks.json` (exact bytes) runs `agy_interactive_guard.py`; the per-worker policy is
  selected by the env var `AGENT_WORKFLOW_AGY_POLICY`. No or invalid policy denies every call. agy has no git
  (AppContainer), so before each start/resume the launcher writes `<worktree>/.tmp/git-context-<name>.md`
  (`git status --short`, `git log --oneline -5`, `git diff`, each cut and time-bounded, `.secrets*` excluded).
- Scratch cleanup: `tools/agent-workflow/delete_scratch.py` (absolute paths under `<wt>/.tmp/<name>` only, no
  link followed, refuses when cwd is inside); worker prompts forbid `rm -rf` / `Remove-Item -Recurse`.
- **Smoke after every launcher or CLI change:** one Haiku worker whose brief writes one line to an absolute path
  (first passed 2026-12-10, `launcher-smoke2`). A console that closes within seconds without a result: read the
  argv in `<jobs_dir>/<name>/start.ps1` and run the same flags once with `-p "reply OK"` to see the CLI error.
  Measured: Claude Code 2.1.340 exits 1 on `--advisor off`; the launcher maps profile `advisor: off` to no flag
  (19d1f00d).
- **Brief lint pitfalls:** comma lists without spaces (`Test sets: config_profiles,test_config_key_effect,...`);
  `Run preconditions: none` unless `Kind: run`; `Approach note:` names a path other than the task file;
  `Change: fix` needs `Root cause:` and `Class sweep:`; the `Task file:` line holds only the path, and the file
  must exist inside the worker's checkout before `start`.
- Tests: `tools/agent-workflow/tests/test_interactive_worker.py`, `test_interactive_hooks.py`,
  `test_deny_paths.py`, `test_delete_scratch.py` (labelled doubles; no live CLI).

Manual template for reference (the launcher builds the same argv; the flags below were measured):

```powershell
# agy: cwd MUST be the trusted folder .tmp/cli-workers; the worktree comes in with --add-dir.
agy -i (Get-Content -Raw '<abs>\brief.md') --mode auto --model gemini-4-neon-high `
    --add-dir '<abs worktree>' --log-file '<abs>\.tmp\<job>\agy.log'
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

### 7.1 Chat with a running worker

`interactive_worker.py chat --name N --message T`; route per backend from `<backend>.chat`:

| Backend | Busy worker | Idle or closed worker |
|---|---|---|
| Claude (`mailbox`) | text goes to the session mailbox; `ctx_nudge` PostToolUse injects it as `additionalContext` mid-turn; the Stop hook `hooks/worker_chat.py` delivers it at turn end (`decision: block`); UserPromptSubmit marks busy | resume console (`--resume <session>`) |
| Codex (`queue`) | `codex queue --thread <id> --message <text>` (grammar measured on 0.174.0; **live delivery to a running TUI unmeasured**); `mailbox` route via the codex_guard Stop hook is the config alternative | resume console (`resume <thread> <message>`) |
| agy (`resume`) | `--interrupt` only (no other mid-run path found) | resume console (`--conversation <id>`, id from guard receipts or `agy.log`) |

Resume validates first, then stops the old console and starts the new one under the registry lock; pending
mailbox text is folded into the resume message; a spawn failure closes the row and keeps the mail queued.

### 7.2 Deny guard (no OS sandbox)

Without a sandbox the hooks are the only enforcement. Codex without the sandbox ignored the filesystem deny
table (measured canary: a write into `.tmp/pm-state/worktree-turns` was allowed), so interactive workers get an
opt-in path guard that print mode does not use:

- `hooks/deny_paths.py` (matcher) + `hooks/deny_guard.py` (Claude file tools `Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Glob`)
  + `tool_guard.py --deny-guard [--deny-extra P]` (Claude shells and Codex Bash through `codex_guard`)
  + `hooks/agy_interactive_guard.py` (agy; allow-list of tools, `run_command` checked, other args scanned
  key-agnostically). Config: `guard_config.json` `deny_guard` block (`mode` block/warn/off, `deny_names`,
  `home_dirs`, `root_paths`, `extra_deny_paths`, `checkout_container`, `content_keys`, `automatic_variables`,
  `pipe_filters`, `stdin_interpreters`, `max_tokens`, `max_depth`); the launcher requires `mode == block`.
  Deny roots: `.secrets` in every protected checkout, CLI homes, the worktree lease dir, the launcher's
  `protected_paths` (job dir, policies, mailboxes, registries), profile `extra_deny_paths`.
  Claude settings also deny `Edit`/`Write`/`NotebookEdit` on `tools/agent-workflow/**` and `.venv/**`.
- **Invariant, fail closed:** a call is admitted only if every value that can name a path is a literal whose
  every spelling (case, NFKC, trailing dot/space, ADS, 8.3, `\\?\`, UNC, MSYS `/d/`, `/mnt/d/`, `~`, env vars,
  globs, extglob, brace, `%XX`, glue such as `-F<path>`, `@<path>`, `--opt=<path>`, links) lies outside every
  deny root. A path built at run time (`$x` not bound to a literal in the same command, `$(...)`, backticks,
  `-EncodedCommand`, `iex`, ANSI-C `$'..'`, concatenation, stdin-fed interpreters) is **refused** (912), and a
  guard error denies. Claude hooks exit 2 on any crash (exit 1 is non-blocking); Codex returns deny JSON; agy
  denies via JSON + exit code.
- **Base changes, joins and recursive mutators (fix rounds 6-7; tables in `hooks/deny_options.py`):**
  - Invariant (fail closed): the command is judged as written and again with the en dash, em dash and horizontal bar
    folded to `-` and the `FileSystem::` provider prefix removed; each reading only adds refusals. Within a reading:
    - a *recognised* base change adds its literal value to the cwd candidates of the whole command, in every
      spelling: `cd`/`pushd`/`Set-Location`/`Push-Location`; `tar -C`/`-W cd=`/`xCf`; `env -C`; `git -C`/
      `-c core.worktree=`; `make -C`; `unzip -d`; `7z -o`; `curl --output-dir`; `wget -P`; `mktemp -p/--tmpdir`;
      `patch -d`; `cpio -D`; npm-family `--prefix`; `Start-Process -WorkingDirectory`; .NET directory setters; a
      literal TMPDIR/TEMP/TMP. A non-literal value is refused.
    - a listed program's option outside its own table is refused (allowlist; a missing entry only refuses more).
    - aliases, functions, filters, `enable`, `trap CMD`, and `shopt`/`set -o` outside a short allowlist are refused,
      and so is a .NET `[Type]::Member` outside the allowlist.
    - env names a program reads as options or a base (`TAR_OPTIONS`, `CDPATH`, `HOME`, `GIT_DIR`, `GZIP`, ...)
      are refused after quote removal (`CD''PATH=`).
    - paths built from parts (`New-Item -Path -Name`, `Join-Path`, `Rename-Item -NewName`, `Path.Combine`) are
      judged joined.
    - recursive or tree-moving mutators (`rm -r`, `Remove-Item`, `cp -r`, `mv`, `chmod -R`, `rsync`, `robocopy`,
      `xcopy`, `find -exec/-delete`) and archive or patch extraction are refused when the target covers a deny root
      or cannot be resolved.
  - Copies also judge each operand's basename inside each directory operand; curl/wget judge a URL's output path.
  - PowerShell here-strings, comments and statements end at CR, LF or CRLF; VT, FF, NEL and U+2028/2029 are refused.
  - agy commands are judged as PowerShell on Windows (measured) and under both grammars elsewhere.
- **Evidence:**
  - Differential fuzz against real Git Bash 5.3: 18 416 hits, 0 admitted Bash commands (task cliint, fix round 5: builder, seeds 2-9 x 3000 + biased 11-12).
  - PM rerun with fresh seeds 21/22: 3 772 hits, 0 admitted.
  - Fix round 6:
    - denyprobe (717 commands through the real `tool_guard --deny-guard`, admitted ones run for real): 383 admitted with 217 real effects before; 72 admitted with 0 real effects in the hook's grammar after.
    - The 3 class-2 effects are PowerShell-labelled commands run by bash, which agy off Windows now refuses.
    - Fuzz seeds 2 and 11: 3 737 hits, 0 admitted.
  - Fix round 7 (fresh reviewer probe set, 173 commands run for real): 88 admitted with 55 real effects before;
    13 admitted with 0 real effects after. denyprobe 69/717 admitted, no regression. Fuzz seeds 41/42 (biased):
    2 416 hits, 0 admitted. Sweep: no new false denies.
  - "0 real effects" holds for those named probe sets only; it is evidence, not a proof of the invariant.
  - **Known open bypass classes (fix-7 fresh review, 2026-12-10; 254 probes, 58 real effects, 48 P1 past the
    whole hook):** N1 cmd builtins glued to a delimiter (`cd,P`, `cd/d`, `chdir\`, `start /dP`); N2 PowerShell
    `cd..`/`cd\` functions; N3 Rename-Item/ren/move of an ancestor not treated as a mutator; N4 bash nameref and
    `[0]` subscripts of base-env names; N5 backtick escapes in `FileSystem::` and .NET strings; N6 nested or
    instance .NET members; N7 `& $var`; N8 `mkdir`/`md -Name` joins; N9 `gzip -r`. The deny guard is therefore a
    best-effort layer, not a security boundary; `write_guard`/`git_guard` and never placing secrets in a worker's
    reach remain the real protection. Further rounds wait for the user (fix-round cap, decision 336; Q187).
  - Hypothesis properties in `test_deny_paths.py` (`--hypothesis-profile=explore` for hunting).
- **Accepted limits (measured false denies / gaps; not fixed):**
  - A program's own file access is invisible: `python x.py` may open `.secrets` inside the script (U5);
    only deny-path literals in arguments and inline code are refused.
  - A recursive *reader* started at or above a deny root reaches it: `grep -r`, `rg`, `tar -c`,
    `Get-ChildItem -Recurse` (names); so do list files (`tar -T`, `wget -i`). Archive members and patch headers
    are not read: an extraction is refused only by its base (GNU tar, unzip and patch refuse `..` by default).
  - Recursive-mutator false denies: the checkout or worktree root holds `.secrets`, so `rm -rf .`, `cp -r src .`,
    `tar -xf a.tar`, `unzip a.zip` and `patch -p1` with no `-d` are refused there; use a subdirectory target.
  - Allowlist false denies: an option missing from a program's table, any function or alias definition, and a .NET
    member outside the list are refused until added.
  - Base-env false denies: any bare mention of a listed name. In PowerShell the match is case-insensitive, so
    `Write-Output home` is refused. A `find . -exec` started from a checkout root is refused too.
  - Bash dot-matching of `*` depends on `dotglob`/`BASHOPTS` state: `find -path '*/x/*'` stays refused.
  - False denies: sed `s/x/\1` (reads as UNC spelling), `${var:-default}`, PowerShell `$x[0]`,
    awk `'{print $1}'` (the shared tokenizer does not keep the quote kind), `printf $'a\tb\n'`, a leading `@(`
    word, `[!a-z]*`, `[A-Z.]*`, `[[:punct:]]*` (may match a dot). Workers put variable-heavy logic in script files.
  - Busy cap has a cross-lock race at cap-1 (two registry locks); agy denial limits (`max_denied_calls` etc.)
    are counted in `status`, not enforced; no `retire --purge-transcript`; no ledger rows.
- **Claude hooks fail closed** (exit 2): process_guard, tool_guard, deny_guard. Stop-marker scans in the agy
  probe tools match **whole tokens** (case-insensitive), not substrings.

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

**Parallel work (user, 2026-12-10):** run independent tasks in parallel - encouraged - but inside the same
print-mode rules (decision 920): busy cap and RAM check per new worker, no two workers on one hotspot file, test
slots, one fresh reviewer per task, GPU jobs serial with peer notices. A plan shown to the user groups work as
"running now in parallel" and "waits for X" (name the dependency); deadlines assume parallel work.

`docs/shared/AGENT_PEER_RULES.md` is byte-identical in two repositories, so a rule from this table joins it
only after both lead agents and the user agree.

## 10. Open items

- Why Code Mode is unavailable in a `Start-Process` console (unmeasured).
- What the Codex "1 warning" says (needs F2).
- agy behaviour on a real worktree job (tests, git read) with `--add-dir` from `.tmp/cli-workers` (not run).
- Live probes after acceptance, all `not_run`:
  - P1 Claude: Stop-hook `decision: block` delivers a mailbox message; PostToolUse `additionalContext` reaches
    the model; SessionStart/PreCompact fire. Unblocked 2026-12-10 (stale row `x-cired2` retired, decision 921);
    Claude start + result file measured working (smoke), mailbox delivery still `not_run`.
  - P2 Codex: `codex queue` delivery to a running interactive thread. `not_run` (Codex needs a per-task go).
  - P3 agy: the hook child sees `AGENT_WORKFLOW_AGY_POLICY`; hook payload field with the conversation id; agy
    may load hooks only from `<first --add-dir>/.agents/hooks.json`, in which case the shared file is never
    loaded and rows are `hooks_unenforced` (PM picks per-worktree hooks or the shared file). Blocked.
  - P4 deny canaries on all three CLIs (`.secrets/README.md` read, lease-dir write, CLI-home read). Blocked.
  - P5 POSIX launch template (`console.posix`): needs a Linux host.
- Moving the agy launch cwd to the worktree (the trust prompt) is a PM design decision, not changed.
- Whether the 909 safety-deny list should add the print-mode extras (ListAgents, PushNotification, Artifact*,
  DesignSync, EnterWorktree/ExitWorktree).
