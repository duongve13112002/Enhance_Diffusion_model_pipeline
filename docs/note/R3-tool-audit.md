# R3-TOOL-AUDIT: tool use by the PM, PM subagents and CLI workers

Role: `opus-tool-audit` (read-only researcher, Claude Opus 5.5, effort high). Date: 2026-10-15. Nothing in this report has been applied.

## Step 0

**Unknowns (ranked)**

1. Logs are incomplete. 262 of 295 cli-job directories have no stream log, because 327 retired-worker logs were purged on 2026-10-14 (`.tmp/pm-scripts/pm-log-1007.md:73`). Worktree transcripts recover most of those sessions, but not all.
2. The extractor truncates each tool input at 4,000 characters and each result at 1,500. Counts based on mentions or matches are therefore lower bounds, and some results that were truncated cannot be classified.
3. Each harness block (the system-path `Remove-Item` block, the sleep block) is visible only as its message text. Its parser rules are not inspectable.
4. Intent is not visible in the logs. Example: whether a `cd` into a worktree was accidental. Findings that depend on intent are marked `hypothesis`.
5. Some guardrails changed during the window (the test slot from 2026-10-08, the cli_worker deny rules). Rates before and after a change are not separated, except where stated.

**Questions (none block this read-only audit; they are for the PM and the user)**

1. Should a PreToolUse hook *block* shell writes to tracked files, or only warn? (P-03)
2. May workers run read-only Git only? That would forbid `merge`, `stash`, `branch`, `add` and `merge-tree --write-tree` in worktrees. (P-05)
3. Should the PM session itself get a project `permissions` block, or should guards stay hook-only? (P-06)
4. Should the harness Bash tool be treated as unusable on this host until a startup probe passes? (P-01)
5. Which acceptance window should be used for re-mining: N sessions or N days? (section 8)

**Plan:** extract every tool call from all sources, then profile it, classify the errors, verify the 12 seeds, inventory the guardrails, then write the rulebook, proposals and checklist. **Finish line:** sections 1-8 are present, each finding is labelled `verified` or `hypothesis`, the scratch output under `.tmp/tool-audit/` is deleted, and this report is kept.

## 1. Method and data coverage

- **Extraction:** a stdlib Python extractor run with the `.venv` (`-B -I`) under `.tmp/tool-audit/`. It pairs every assistant `tool_use` with its `tool_result`, using the id and the `is_error` flag. For cli-job stream logs it also reads `permission_denials` from the `result` events. Secret-like strings and email addresses were masked at extraction time.
- **Sources (read-only):**
  - 80 cli-job stream logs. The auditor's own `opus-tool-audit` log is excluded.
  - 22 PM transcript files, of which 20 contain calls. A further 6 transcripts belong to worker sessions and were matched by session id. The auditor's session is excluded.
  - 365 PM subagent logs (`*/subagents/*.jsonl`).
  - 183 worker transcripts found in 89 sibling project directories (`...-pipeline-*`), deduplicated by session id.
  - Also read: `tasks/LESSONS_LEARNED.md`, `pm-log-1007.md`, and the guardrail files listed in section 5.
- **Totals:** 115,983 calls.

  | Role | Calls | Sessions |
  |---|---|---|
  | Workers (stream logs and transcripts) | 35,221 | 267 |
  | PM | 20,291 | 20 |
  | PM subagents | 60,471 | 359 |

- **Time span:**
  - PM: 2026-09-24 to 2026-10-15.
  - Subagents: 2026-09-24 to 2026-10-11.
  - Workers: 2026-10-09 to 2026-10-15 (the cli_worker era).
- **Classification:**
  - Failed shell calls were put in regex buckets.
  - Write targets were resolved from literal paths in the command, giving "resolved" counts. Where only the text was matched, counts are labelled "mention".
  - The EOL census covered tracked files in the working copy against the index.
  - Narrative evidence came from the assistant text blocks.
- **Labels:** `verified` means a record or file was inspected directly. `hypothesis` means the finding is inferred or the count is an upper bound.
- **Evidence references:** `<session8>:<line>` refers to a line in a PM transcript; cli-job paths are given in full.

## 2. Quantitative profile

**Calls and error rates per tool**

| Tool | Worker calls | Worker err% | PM calls | PM err% | Subagent calls | Subagent err% |
|---|---|---|---|---|---|---|
| Bash | 21,309 | 2.1 | 1,869 | 4.1 | 6,087 | 10.3 |
| PowerShell | 363 | 16.5 | 12,459 | 5.8 | 16,347 | 11.5 |
| Read | 5,406 | 0.3 | 1,496 | 0.5 | 15,182 | 0.4 |
| Grep | 2,793 | 0.1 | 988 | 0.2 | 11,642 | 0.4 |
| Edit | 3,691 | 0.6 | 1,209 | 0.4 | 6,950 | 0.4 |
| Write | 1,149 | 0.3 | 1,273 | 0.0 | 3,241 | 0.2 |
| Monitor | 161 | 8.1 | 15 | 46.7 | 73 | 89.0 |
| Glob | 16 | 0.0 | 28 | 39.3 | 189 | 16.4 |
| WebFetch | 136 | 8.1 | 29 | 0.0 | 482 | 0.8 |
| Agent | 0 | - | 370 | 1.4 | 4 | 0.0 |
| Wrong tool names (`bash`, `bash_placeholder`, `Get-Content`, `Select-String`) | 7 | 100 | 0 | - | 2 | 100 |

**Calls by role and model**

| Role | Opus | Sonnet | Fable | Haiku |
|---|---|---|---|---|
| Subagents | 43,114 | 16,010 | 990 | 357 |
| Workers | 19,691 | 15,254 | 195 | 81 |
| PM | 19,293 | 998 | — | — |

The error rates differ by model:
- Subagent Sonnet: Bash 267/749 and PowerShell 716/5,131.
- Subagent Opus: Bash 339/5,320 and PowerShell 1,132/10,956.
- Fable and Haiku subagents: 9 of 9 Bash calls failed in each case, all during the period when Bash was broken (F-01).

**Top normalised errors**

| Count | Tool | Error |
|---|---|---|
| 2,525 | PowerShell | non-zero exit (bucketed below) |
| 520 + 63 | Bash, Monitor | `ENAMETOOLONG: uv_spawn` |
| 530 | Bash | non-zero exit |
| 42 | Glob | ripgrep timeout |
| 34 | Grep | path does not exist |
| 27 | Edit | string not found |
| 24 | Read | file does not exist |
| 21 | Monitor | InputValidationError |
| 18 | Read | file exceeds the token limit |
| 15 | Edit | no-op edit |
| 15 | WebFetch | `maxContentLength` exceeded |
| 14 | Grep | invalid pattern |

**Failed shell calls by bucket**

| Count | Bucket | Breakdown |
|---|---|---|
| 794 | Bash broken by the harness wrapper | worker 184 (genuine heredoc quoting EOF), PM 47, subagents 563 |
| 63 | Monitor, same wrapper breakage | — |
| 632 | PowerShell pytest failures | — |
| 169 | ruff/mypy | — |
| 145 | PowerShell native stderr | — |
| 124 | Python traceback | — |
| 122 | Path missing | — |
| 77 + 44 | Sleep-poll blocks (PowerShell, Bash) | — |
| 65 | git errors | — |
| 46 | System-path `Remove-Item` blocks | — |
| 45 + 5 | PowerShell parser errors | — |
| 28 + 23 | Inline Python `SyntaxError` | — |
| 26 | PowerShell parameter binding | — |
| 19 | `process_guard` blocks | — |
| 7 | argparse usage | — |
| 1,113 | PowerShell "other" | 795 distinct first lines: mostly legitimate non-zero exits whose first line looks normal (pytest progress, ruff "files left unchanged", Codex background start). Not counted as misuse (`hypothesis`). |

**Using the shell where a dedicated tool exists** (matches on the command text; lower bounds)

| Pattern | PM | Subagents | Workers |
|---|---|---|---|
| `Get-Content` file read | 4,408 | 5,083 | 31 |
| ... of which task `.output` files | 816 | 155 | - |
| `[IO.File]::ReadAllText/Lines` | 1,030 | 275 | - |
| `cat`/`head`/`tail`/`sed -n` on a file | 536 | 1,413 | 7,960 |
| `Select-String` | 2,680 | 4,611 | 49 |
| grep/rg in the shell | 882 | 2,537 | 11,589 |
| `Get-ChildItem -Recurse` | 465 | 1,052 | 29 |
| find / `ls -R` | 14 | 43 | 180 |
| `python -c` | 403 (11% err) | 600 | 370 |
| Python fed by a heredoc or here-string on stdin | 307 | 262 | 1,746 |
| sleep or `Start-Sleep` polling | 249 | 424 (23% err) | 384 |

Calls whose output was reported as large or truncated:
- Subagent Grep: 115.
- Subagent PowerShell: 103.
- Worker Bash: 49.

## 3. Findings

| ID | Class | Evidence (record, excerpt ≤15 words) | Count | Root cause | Impact | Fix | Status |
|---|---|---|---|---|---|---|---|
| F-01 | Broken tool reused | `96764d52`, from 2026-09-26T04:42: "bash: -c: line 74: unexpected EOF"; 2026-10-01 to 10-14: "ENAMETOOLONG: name too long, uv_spawn". Diagnosis at `96764d52:4940`: PATH line in the shell snapshot cut at about 7 KB after plugin `bin` dirs were added. | About 650 wasted calls (PM 47+5, subagents 563+58); 0 Bash successes after onset, including `echo` | Harness bug (oversized PATH snapshot). The PM chose PowerShell but neither it nor its subagents stopped calling Bash; nothing detects an error streak; subagents inherit Bash, and a preloaded skill runs bash (`96764d52:7636`: a QA agent could not start). | P1 (waste, blocked QA) | P-01, P-02 | verified |
| F-02 | Shell writes to tracked files | Resolved targets. PM: `WriteAllText` 468, `Add-Content` 259, `AppendAllText` 72, `Set-Content` 68, `sed -i` 43, `cat >`/`>>` 47. Top targets: `tasks/STATUS.md` about 250, `DECISIONS_INDEX.md` about 70. | PM about 980, workers about 1,030 (`sed -i` 532, `cat >` 262, `cat >>` 237), subagents about 400. Mention-based: `WriteAllText` 2,123, `Add-Content` 952 | The LESSONS rule (line 12) is instruction-only. Shell appends are quicker than Edit for adding rows. Nothing blocks or detects it. | P1 (EOL damage, unreviewable edits, lost-update risk on PM files) | P-03, P-04 | verified |
| F-03 | CRLF mixed into LF files | 716 results show git's "CRLF will be replaced by LF" (PM 504, subagents 89, workers 123). By file: STATUS 265, DECISIONS_INDEX 56, implementation-notes 52, PROJECT_CONTEXT 47, IMPLEMENTATION_PLAN 45, LESSONS 38, `src/image_correction/config.py` 14. `96764d52:68863`: Add-Content on STATUS.md, then the warning. | 7 tracked files with mixed EOL and 3 CRLF-only, all LF in the index (for example `tasks/archive/closed-20261231/R3_GPU_BATCH_TASK.md`, `docs/note/N086...`); `pm-log-1007.md` has crlf=54 and lf=20 | PowerShell `Add-Content`/`Set-Content` write CRLF; Python `write_text` on Windows writes CRLF. `.gitattributes eol=lf` fixes only the index copy. | P2 (noisy diffs, failed byte-identity checks such as AGENTS/CLAUDE) | P-03, P-04 | verified |
| F-04 | PowerShell errors hidden in a success result | `96764d52:129473`: `retire = $null` gives CommandNotFound inside a result marked err=False, in a call that also bundled reads and a retire action. | 407 PowerShell results contain PS error records but are flagged success (PM 234) | PowerShell non-terminating errors leave the exit code at 0. Bundling several actions into one call hides partial failure. | P2 (false success; state change not verified) | P-07, R12 | verified |
| F-05 | Unverified CLI syntax | `96764d52:129433`: `cli_worker.py list`, exit 2 (no such subcommand). `status --name`, invalid, at 94291 and 105023. | 3 (cli_worker), 7 argparse usage errors | Commands typed from memory; the CLI was not checked with `--help`. | P3 | R12, P-07 | verified |
| F-06 | Merge check against a missing test file (exit 5) | 12 runs ended with exit 5 "no tests ran" (PM 6). `84755`: three paths passed as one `-Tests` string to `int_delta_tests.ps1`. `tests/unit/test_example_profiles.py` does not exist now. | 12 | No existence check on test paths; `[string[]]$Tests` accepts one joined string. That the joined string caused the exit 5 is a hypothesis. | P2 (a merge gate that ran nothing could be read as a pass) | P-08 | verified (exit 5) / hypothesis (cause) |
| F-07 | Accidental worktree `cd` | 299 PM `Set-Location`/`cd` calls into worktrees. `int_delta_tests.ps1` runs `Set-Location $wt`, which persists in the caller's session; the PM called it 91 times. 69 Bash results say "Shell cwd was reset". | 1 weak detector hit | Location changes in a persistent shell, and a script that does not restore the location | P2 if it happens (edits or tests in the wrong tree) | P-09, R9 | hypothesis (mechanism verified, no incident proven) |
| F-08 | Worker Git writes outside the allowed list | `docs/note/R3-branch-audit.md:19` and `4ec51c52:323`: the worker disclosed running `git merge-tree --write-tree`. | merge-tree 22 (5 with `--write-tree`). Successful worker `.git` writes: merge 98, stash 40, branch 28, add 27, commit 7, checkout 5, apply 3, rm 2, reset 2, restore 2 | Footer rule 2 forbids `.git` writes, but the launcher denies only `git commit:*`/`git push:*` by prefix, and Bash and PowerShell are allowed wholesale | P1 (shared object store and refs changed by workers) | P-05 | verified |
| F-09 | Deny rule bypassed | `cli-jobs/opus-batch-test-repair/001.jsonl:1148`: `git -c user.useConfigOnly=true commit` created `c16fa1a3` (2026-10-14 20:50). | 1 commit (7 commits by workers in total) | Prefix deny rules do not match `git -c ...`, `git -C ...`, an env prefix, `&`, or chained commands | P1 (an authorization control evaded) | P-05 | verified |
| F-10 | Briefs contradict the footer, causing repeated `git commit` denials | 18 worker permission denials in `result` events: git commit 12 across 5 jobs (opus-batch-test-repair 4, sonnet-sam-count-sweep 3, sonnet-config-effect 2, sonnet-policy-choices 2, opus-count-routes 1), rm/Remove 3, other 3. 33 results say "has been denied". The opus-batch-test-repair brief says "commit locally if git allows it". | 18 / 33 | The brief wording invites trying a commit. Retrying after a denial is not blocked. | P2 | P-10 | verified |
| F-11 | Conclusion drawn from file existence | `4ec51c52:323`: "Correction to the probe: the 'missing' N076 and N078 notes are a note-number collision". Two different N078 notes exist. | 1 | Identity was checked by number or prefix, not by content or title | P2 (wrong conclusion recorded) | P-11, R13 | verified |
| F-12 | Shell reads and searches instead of Read, Grep and Glob | PM `Get-Content` 4,408 plus `ReadAllText` 1,030, against 1,496 Read calls (about 268 vs 74 per 1,000 PM calls). `Select-String` 7% err. Subagent `Select-String` 4,611. Worker grep 11,589 and `cat` etc. 7,960 (Bash is the worker's main tool). | See section 2 | Shell habit; PowerShell output is cheap to filter; no rule names the dedicated tools; no hook | P2 (context cost, truncation, 5.8-11.5% PowerShell error rate against <1% for Read, Grep and Edit) | P-12, R1, R2 | verified (counts are lower bounds) |
| F-13 | Inline interpreter code and quoting | Python `SyntaxError` from inline code: 28 (PowerShell) and 23 (Bash). PowerShell parser errors: 45. Worker heredoc EOF: 184. `python -c` PM err 11%. The auditor itself hit a heredoc quoting `SyntaxError` in this audit and switched to script files (LESSONS line 64). | Python on stdin 2,315; `python -c` 1,373 | Nested quoting across PowerShell, Bash and Python; LESSONS line 64 is instruction-only | P2 | P-13, R5 | verified |
| F-14 | Writes to OS temp | The same worker wrote `/tmp/bf.txt` (`4ec51c52`). | 26 to 30 shell writes to `/tmp` | CLAUDE.md section 6 is instruction-only; POSIX habit | P2 (artifact outside the root) | P-14, R8 | verified |
| F-15 | Polling with sleep | Harness sleep blocks: PowerShell 77, Bash 44. Subagent sleep polls fail 23% of the time. | 1,057 sleep polls | Waits done with sleep loops instead of Monitor or `run_in_background` | P3 | R11 | verified |
| F-16 | Monitor misuse | 63 `ENAMETOOLONG` (F-01). 21 calls missing `description`, about 7 of which sent a ToolSearch input (`select:Monitor`) as the Monitor input. 1 "exactly one of command or ws". | 85 | Deferred-tool schema not loaded or misread; Monitor wraps bash | P3 | R11 | verified |
| F-17 | Glob timeouts | 42 ripgrep timeouts (PM 11, subagents 31), on patterns such as `configs/**/*.yaml` and `tasks/**/*` with no `path` | 42 | Most likely the walk starts at the root, which includes `.tmp/worktrees` (89 or more trees) and `models/` | P3 | R2 | verified (count) / hypothesis (cause) |
| F-18 | System-path `Remove-Item` blocks | `14532`: "system path '/c' is blocked". `15163`: "'$r\.tmp\pm-continuation\b3-dryrun\*' is blocked". `30470`: "'$p\.tmp\agy-jobs\*'". | 46 (PM 24, subagents 22) | The harness rejects PowerShell paths built from variables (it checks the unexpanded `$r\...`). The source of the `'/'`/`'/c'` paths is not visible because the commands were truncated. No dangerous deletion was evidenced. | P3 (waste; the guard is working) | R14 | verified (block) / hypothesis (cause of '/') |
| F-19 | Missing agent type | PM lines 284-286: "Agent type 'sonnet-implementer-medium' not found"; only plugin agents were listed. | 5 | Project agents were not loaded in that session; whether the files existed at the time is unverified | P3 | — | verified (error) / hypothesis (cause) |
| F-20 | Test-slot bypass | After the first mention of the limiter (2026-10-08T16:00), `python -m pytest` commands without `test_slot` or `int_delta_tests` in the command: workers 167/273, PM 85/108, subagents 3/17 | Up to 255 | Footer rule 10 is instruction-only. Some commands may be read-only (`--collect-only`) or wrapped elsewhere. | P2 if overload, else P3 | P-15 | hypothesis (mention-based upper bound) |
| F-21 | Configuration drift between template and live settings | `settings.example.json` gives PreCompact a 30 s timeout (live: 60 s) and has no SessionStart matcher. The `cli_worker.py` docstring says "no MCP servers", but the default `--mcp` is `default`. Footer rule 10 says the limiter allows 4, but `test_slot.py` defaults to 2 when the `max` file is unknown. | 3 | Template and docs are not checked against the live settings | P3 | P-16 | verified |
| F-22 | Shell oversized output | Large or truncated outputs: subagent Grep 115, PowerShell 103, worker Bash 49. Read file too large: 18. WebFetch `maxContentLength`: 15. | About 300 | Whole files or diffs printed; footer rule 11 is instruction-only | P3 | R11 | verified |

## 4. The 12 seeds

| # | Seed | Verdict | Evidence |
|---|---|---|---|
| 1 | The PM read files with `Get-Content` where Read fits | **Verified, large.** | 4,408 `Get-Content` plus 1,030 `ReadAllText`, against 1,496 Read calls; 816 of the `Get-Content` calls read task `.output` files (F-12) |
| 2 | Inline `python -c` and PowerShell quoting failures | **Verified.** | 51 inline-Python `SyntaxError`s, 50 parser errors, 184 worker heredoc EOFs; `python -c` PM error rate 11% (F-13) |
| 3 | Invalid `cli_worker.py list` subcommand | **Verified.** | `96764d52:129433`, exit 2; also `status --name` twice (F-05) |
| 4 | Typo'd `retire = $null` | **Verified.** | `96764d52:129473`, CommandNotFound inside a success result; 407 similar hidden errors (F-04) |
| 5 | Bash `ENAMETOOLONG` on a long loop | **Refuted as stated.** | The failure covers the whole session and does not depend on command length (even `echo` fails). Cause: the shell-snapshot PATH line, about 7 KB (F-01) |
| 6 | `WriteAllText`/`Add-Content` appends against LESSONS | **Verified, massive.** | About 980 resolved PM writes to tracked files, about 2,400 across all roles (F-02) |
| 7 | `Add-Content` mixing CRLF into LF files | **Verified.** | 716 CRLF warnings; 10 tracked files currently not LF; `pm-log-1007.md` mixed after 12 Add-Content calls (F-03) |
| 8 | Merge check on a non-existent test file (exit 5) | **Verified** (12 exit-5 runs, test file absent). | The joined `-Tests` string as cause is a hypothesis (F-06) |
| 9 | Accidental `cd` into a worktree | **Not proven.** | Mechanism present (`int_delta_tests.ps1` `Set-Location`, 91 calls); no incident found (F-07) |
| 10 | Worker ran `git merge-tree --write-tree` outside its allowed list | **Verified**, and wider. | 98 merges, 40 stashes, 28 branches, 7 commits by workers (F-08) |
| 11 | Wrong conclusion from file existence (N076/N078) | **Verified.** | A note-number collision, corrected at `4ec51c52:323` (F-11) |
| 12 | Workers repeatedly denied `git commit` | **Verified.** | 12 commit denials in 5 jobs; caused by brief wording; one bypass committed `c16fa1a3` (F-09, F-10) |

## 5. Guardrails inventory

| Guardrail | What it enforces | Where it fails |
|---|---|---|
| PreToolUse `process_guard.py` (`.claude/settings.local.json`) | Blocks process kills by name or pattern; literal PIDs pass (19 blocks) | It is the only blocking hook. Shell file writes, Git writes, `/tmp`, test-slot bypass and use of a broken tool are all ungated. |
| PostToolUse `ctx_nudge.py` | Context nudges, a loop warning on identical repeated calls, `[pm-message]` inbox delivery; warns only | The loop detector keys on identical calls. F-01 consisted of *different* commands failing with the *same* error, so 650 failures went unflagged. It never inspects results for CRLF warnings or hidden PowerShell errors. |
| SessionStart `session_context.py`, PreCompact `precompact_snapshot.py` | Session context and the doc-budget check; a snapshot before compaction | No tool-health probe at start (a Bash probe would have caught F-01 in the first call). Template drift (F-21). |
| Permission settings | No `permissions` block in the project or user settings; the user `settings.json` has no hooks | The PM session and its subagents have no deny rules at all. Guards for the PM are prose only. |
| `cli_worker.py` launcher | `--permission-mode dontAsk`, a `TOOLS` allowlist, `DENIED_TOOLS` (Agent, Task, Workflow, scheduling, ...), deny rules `Bash(git commit:*)`, `Bash(git push:*)`, `PowerShell(git commit*)`, `PowerShell(git push*)`, and `.secrets` reads | Bash and PowerShell are allowed wholesale. The prefix rules are bypassed by `git -c`, `-C`, env prefixes and chains (F-09). Other `.git` writes are not denied (F-08). The docstring's "no MCP" is wrong (F-21). |
| `.claude/agents/*.md` (12) | Model, effort and preloaded skills | No `tools`/`disallowedTools`, so subagents inherit every tool, including a broken Bash. No tool-use rules. |
| `.claude/skills/` (config-audit, handoff-report, gpu-live-run) | Configuration audit, handoff format, GPU live-run procedure | No tool-use guidance. A preloaded skill ran bash and blocked a QA agent during F-01. |
| `tasks/AGENT_BRIEF_FOOTER.md` | `.venv`, no `.secrets`, no `.git` writes, test slot, small outputs, PID-only kills, hooks, recall | Instruction-only. Nothing about Read/Edit versus shell, LF, heredocs, `/tmp` or verifying CLI syntax. Briefs can contradict rule 2 (F-10). |
| `tools/agent-workflow/CLAUDE_CLI_SUBAGENTS.md` | Describes the launcher denies and the no-bypass rule | Says commit and push are denied, which is true only for the plain prefix form |
| `docs/agent-workflow.md` | Tool map and hook list; "Agents never bypass permissions" | Lists the hooks as guards, but they guard only kills and context |
| `tasks/LESSONS_LEARNED.md` lines 12 and 64 | No heredoc, `WriteAllText` or `sed -i` patching; LF; PowerShell Python snippets go in script files | Prose only; violated about 2,400 times (F-02, F-13) |
| `test_slot.py` | Machine-wide limit on concurrent test commands | Used only when the command line includes it (F-20). Defaults differ from the footer (F-21). |
| `int_delta_tests.ps1` | PM integration test run in a worktree | `Set-Location` leaks into the caller. Test paths are not checked for existence. A single joined `-Tests` string is accepted (F-06, F-07). |
| `.gitattributes` `eol=lf` | LF in the index | Does not stop CRLF in the working copy. Warnings only (F-03). |
| Harness built-ins | Sleep-poll block (121), system-path `Remove-Item` block (46), `.secrets` deny for workers | The `Remove-Item` check also rejects variable paths that are inside the project (F-18) |

## 6. Tool-use rulebook (Windows host)

| # | Rule | Enforcement |
|---|---|---|
| R1 | Read files with **Read** (use `offset`/`limit` for ranges). Read task output with Read or Monitor. Never use `Get-Content`, `ReadAllText`, `cat`, `head` or `tail` on a file. | PreToolUse hook `tool_router.py`: warn, then block after K warnings, on `Get-Content <file>` / `ReadAllText` / `cat <file>` that is not part of a pipeline into a program |
| R2 | Search with **Grep**, list with **Glob**, always with a `path` scoped below the root. Never use `Select-String`, recursive `grep -r`/`rg`, `Get-ChildItem -Recurse` or `find`. | Same hook (pattern block); footer line |
| R3 | Change tracked files only with **Edit** or **Write**. Shell writes are allowed only under `.tmp/`. | PreToolUse hook `write_guard.py`: parses `Add-Content`, `Set-Content`, `Out-File`, `>`/`>>`, `tee`, `WriteAllText`, `AppendAllText`, `sed -i`, `cat >` and similar, resolves each target, and blocks it if it is tracked (`git ls-files`) or outside the root |
| R4 | Keep LF in every tracked text file. | PostToolUse check: CRLF in a tracked text file after any write triggers `[eol-warning] <file>`. Lint `eol_check.py` at session start and in CI. |
| R5 | Logic longer than one line goes in a script file under `<worktree>/.tmp/<task>/`, run with `-B -I <file>`. `python -c` only for one line with no nested quotes. No heredoc or here-string piped to an interpreter. | PreToolUse hook: block a `python -c` argument with a newline or over 200 characters, and block `python -` on stdin |
| R6 | PowerShell is the primary shell. Use Bash only after a startup probe passes. After two harness-level Bash failures (`ENAMETOOLONG`, a wrapper EOF), stop using Bash and Monitor-bash for the session. | SessionStart probe; a PostToolUse error-streak detector writes `[tool-broken] Bash`; PreToolUse then blocks Bash while that flag is set |
| R7 | Workers run read-only Git only: `status`, `diff`, `log`, `show`, `ls-files`, `rev-parse`, `merge-base`, and `merge-tree` without `--write-tree`. The PM commits. | PreToolUse `git_guard.py` in worker settings: tokenises argv (handles `-c`, `-C`, `--git-dir`, env prefixes, `;`, `&&`, `|`) against an allowlist; replaces the prefix deny rules |
| R8 | Never write to `/tmp`, `$env:TEMP`, `%TEMP%` or the user home. Use `<worktree>/.tmp/<task>/`. | `write_guard.py` blocks those targets |
| R9 | Use absolute paths. Do not change the location in the PM session. Scripts use `Push-Location` and `Pop-Location` inside `try`/`finally`. | Lint for scripts under `tools/agent-workflow/*.ps1`; a PostToolUse cwd check warns when the cwd is not the root |
| R10 | Run tests only through `test_slot.py`. Every named test path must exist. Exit 5 is a failure. | PreToolUse: block `-m pytest` without `test_slot`. `int_delta_tests.ps1`: check each path and treat exit 5 as failure. |
| R11 | Run waits with `run_in_background` or Monitor (with `description`; ToolSearch the schema first). No sleep loops. Keep outputs small (`-q`, `Select-Object -Last N`). | Harness sleep block (existing); footer line; PostToolUse warning when a result is truncated |
| R12 | Check CLI syntax (`--help`) before first use. One state-changing action per call, then verify it. In PowerShell, check `$LASTEXITCODE` and `$Error`. | PostToolUse check: a PowerShell error record in a success result triggers `[ps-error-hidden]` |
| R13 | Establish identity by content (title, hash, Grep), never by number, prefix or file existence alone. | Lint `doc_id_unique.py` for duplicate note or decision numbers; footer line |
| R14 | Delete only with `purge_tmp.py`, or with `Remove-Item -LiteralPath '<absolute expanded path under .tmp>'`. | Harness block (existing); footer line |

## 7. Proposed changes (not applied)

| ID | Type | Change | Expected effect | Risk | Proving test |
|---|---|---|---|---|---|
| P-01 | hook/check | SessionStart Bash probe (`echo ok`) plus a PostToolUse error-streak detector (same normalised error twice in a row for one tool, giving `[tool-broken] <tool>`), and a PreToolUse block while the flag is set | F-01 class: at most 2 wasted calls per session instead of about 650 | A false streak locks the tool; needs a reset command | Unit test that replays the F-01 error sequence and expects a block on call 3; replaying unrelated failures expects no flag |
| P-02 | instructions | Agent frontmatter: give subagents an explicit tool list, and do not preload skills that need Bash on this host | Subagents stop inheriting a broken tool | A missing tool breaks a role | Start each agent type with a probe brief and check the tool list in the `init` event |
| P-03 | hook/check | `write_guard.py` PreToolUse (R3, R8) for the PM, subagents and workers | F-02 and F-14 drop to 0. F-03 drops sharply, because Edit and Write keep LF. | Parser misses obfuscated writes; blocking breaks legitimate `.tmp` writes if containment is wrong | A table test: 30 write forms (PowerShell and Bash, quoted and unquoted, variable paths) against tracked, `.tmp`, `/tmp` and outside targets; expect block, allow, block, block |
| P-04 | hook/check | PostToolUse `[eol-warning]` plus lint `eol_check.py` (session start and CI) | New mixed-EOL files are caught at the call that creates them | CI noise from existing files; fix those once first | Write CRLF into a tracked fixture copy and expect the warning; on a clean tree expect a lint exit of 0 |
| P-05 | hook/check | Worker `git_guard.py` allowlist (R7) in the `cli_worker.py` `--settings`, replacing the prefix denies | F-08 and F-09 drop to 0 | Blocks a Git read a worker legitimately needs; the allowlist must be broad enough | Argv table: `git -c x=y commit`, `git -C p merge`, `GIT_DIR=. git stash`, `git status && git commit` are blocked; `git diff`, `git log`, `git merge-tree a b` are allowed |
| P-06 | workflow | Decide whether the PM session gets a `permissions` block or relies on hooks (question 3) | The PM's own guard rules become explicit | Over-restricting the PM | Settings-load test: the intended deny rules appear in `/permissions` |
| P-07 | hook/check | PostToolUse `[ps-error-hidden]` when a PowerShell result contains `CategoryInfo`, `FullyQualifiedErrorId` or `CommandNotFoundException` while `is_error` is false | The 407 hidden errors become visible | Matches inside quoted text; warn only | Replay `96764d52:129473` and expect a warning; replay a normal `Get-Help` output and expect none |
| P-08 | hook/check | `int_delta_tests.ps1`: split and validate every `-Tests` path, fail on a missing one, treat exit 5 as a failure, `Push-Location`/`Pop-Location` in `try`/`finally` | F-06 and F-07 eliminated | Changes the PM's merge procedure | Pester or Python test: a missing path exits non-zero before pytest; the caller's location is unchanged after the call |
| P-09 | instructions | PM rule: absolute paths, no `Set-Location` in the PM session (R9) | Lowers the F-07 risk | — | Re-mine: PM `Set-Location` count ≤ 5 per session |
| P-10 | workflow | Brief lint: reject briefs containing "commit", "merge", "stash" or "branch" as worker actions; footer rule 2 restated as "denied: do not retry" | F-10 denials drop to 0 | False positives on words in quotations | Run the lint on the opus-batch-test-repair brief and expect a reject; on footer-only briefs expect a pass |
| P-11 | hook/check | `doc_id_unique.py` lint for duplicate N- and decision numbers; probe rule R13 | Prevents F-11 | Existing collisions must be renamed first | The lint finds both N078 files today |
| P-12 | hook/check | `tool_router.py` PreToolUse (R1, R2): warn first, block once the rule is adopted | The PM `Get-Content` rate falls from about 217 to ≤ 10 per 1,000 calls | Legitimate pipelines (`Get-Content x \| ConvertFrom-Json`) are blocked unless allowed | A table test of read forms: a plain read is blocked, a pipe into `ConvertFrom-Json` or a program is allowed |
| P-13 | hook/check | Inline-interpreter guard (R5) | Inline `SyntaxError` and heredoc-EOF classes fall towards 0 | Blocks harmless short one-liners if the threshold is too low | Table test: multi-line `python -c` is blocked; a 40-character one is allowed; `python - <<EOF` is blocked |
| P-14 | instructions | Footer lines: R1-R3, R5, R8, R12, R13 (one line each, within the doc budget) | Covers the agents the hooks do not see (Gemini, Codex) | Footer budget | Doc-budget check passes; re-mine |
| P-15 | hook/check | PreToolUse: block a `-m pytest` that is not wrapped by `test_slot.py` or `int_delta_tests.ps1` (R10) | F-20 drops to 0 | Blocks `--collect-only` probes unless allowed | Table test of pytest forms |
| P-16 | hook/check | `settings_drift.py`: compare `settings.example.json` with the live hook settings, and the footer numbers with the `test_slot.py` defaults; fix the `cli_worker.py` MCP docstring | F-21 eliminated | — | The script reports the three drifts today and exits 0 after the fix |

## 8. Checklist and acceptance criteria (after fixes)

Re-mine with the same extractor over **at least 20 new worker sessions and at least 3 PM days** (or the window chosen in question 5). Report per 1,000 calls per role.

- [ ] Shell writes to tracked files that succeed: **0** (blocked attempts reported separately). Baseline: about 2,400.
- [ ] Git "CRLF will be replaced" results: **0**. Tracked files with mixed or CRLF EOL in the working copy: **0**. Baseline: 716 results, 10 files.
- [ ] Bash or Monitor calls after the second harness-level failure in a session: **≤ 2**. Baseline: about 650 in one session.
- [ ] Successful worker `.git`-writing commands: **0**. Worker `git commit` permission denials: **0**. Baseline: 210 writes, 12 denials.
- [ ] Exit-5 "no tests ran" runs not reported as a failure: **0**.
- [ ] Writes to `/tmp` or OS temp: **0**. Baseline: 26 to 30.
- [ ] PM `Get-Content`/`ReadAllText` file reads: **≤ 10 per 1,000 PM calls**. Baseline: about 268.
- [ ] Subagent `Select-String` plus `Get-ChildItem -Recurse`: **≤ 20 per 1,000**. Baseline: about 93.
- [ ] Inline interpreter `SyntaxError` plus heredoc EOF: **≤ 1 per 1,000 shell calls**. Baseline: about 4.
- [ ] PowerShell results with error records flagged as success, without a `[ps-error-hidden]` warning: **0**.
- [ ] Glob timeouts: **0**. Monitor `InputValidationError`: **0**.
- [ ] `python -m pytest` without the limiter: **0**.
- [ ] `settings_drift.py` and `doc_id_unique.py` exit 0.
- [ ] Every proposed hook has the proving test from section 7 in the default CPU suite.

## Limitations

- Inputs are capped at 4,000 characters and results at 1,500, so counts based on matching are lower bounds.
- Worker stream logs were partly purged. The worker counts cover only 2026-10-09 to 10-15.
- The 1,113 unbucketed PowerShell failures are assumed to be legitimate non-zero exits; this was not verified individually.
- Rates before and after each guardrail change were not separated.
- No test, Git write, network or GPU call was made. `.secrets/` was not opened.
