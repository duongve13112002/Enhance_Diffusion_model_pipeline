> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUDIT-NONHOOK task (decision 352)

Source: `docs/note/R3-tool-audit.md` sections 3, 6, 7. Rows: P-02, P-08, P-09, P-10, P-11, P-14, P-16. No hook, permission or `.claude/settings*.json` change.

## Step 0

### 1. Unknowns and failure modes

- **P-02:** a wrong `tools` list silently strips a role (an implementer without Edit/Write, a QA agent without PowerShell). The frontmatter `tools` syntax is not yet verified against primary docs (research gate, not started).
- **P-02:** every agent preloads `config-audit`, `gpu-live-run`, `handoff-report`. I have not read whether any of these needs Bash; "no preloaded skill that needs Bash" is unverified.
- **P-08:** the script ends in `Select-Object -Last 15`, which hides pytest's exit code. Exit 5 detection needs `$LASTEXITCODE` captured before the pipe. Pytest output must still be trimmed.
- **P-08:** PowerShell 5.1 vs 7 differ (`$IsLinux` undefined on 5.1). The test must run with `powershell -NoProfile` and skip when absent. A missing-path run must not need the venv or the slot.
- **P-10:** "commit", "merge", "branch" appear legitimately in briefs ("PM commits", "merge check") and in the footer. The lint needs allowlisting of quoted text, the footer block and negations ("do not commit"), or it will reject normal briefs.
- **P-11:** this worktree tracks one `N078` note (`docs/note/N078-generation-pipeline-design.md`). The audit says two exist. The second may be untracked, on another branch or in the main checkout. The lint must therefore also scan untracked files, and the "finds both N078 files today" proof may not reproduce here.
- **P-14:** `AGENT_BRIEF_FOOTER.md` is 3949 of 4000 characters (`doc_budgets.json`). Seven new lines plus the rule 2 restatement will exceed it, so condensing is certain.
- **P-14:** CLAUDE.md says the footer is appended verbatim to every brief; changing it changes every future brief.
- **P-16:** the live `.claude/settings.local.json` may not exist in this worktree (ignored file). The script must treat it as optional input, read-only, and report `not_run` rather than pass. The footer says the limiter allows 4, `test_slot.py` falls back to 2: which side is "fixed" (footer number or default) needs a decision. The fix is limited to the footer, template and docstring.
- **Other:** AGENTS.md and CLAUDE.md are byte-identical copies. I do not intend to edit them (rules text unchanged). A `PM_WORKFLOW_RULES.md` line must stay within its budget, which `doc_budgets.json` does not list for that file (checking).

### 2. Questions (ranked, with proposed answer)

1. **P-16 direction:** footer rule 10 says 4 slots, `test_slot.py` defaults to 2 when `max` is unknown. Proposal: change the footer wording to "4 (the limit is read from `.tmp/pm-state/test-slots/max`; 2 if unset)" and leave `test_slot.py` untouched, as it is outside scope.
2. **P-02 tool sets:** proposal: implementers get `Read, Grep, Glob, Edit, Write, PowerShell, Bash`; QA and researchers get `Read, Grep, Glob, PowerShell, Bash`, with no Write/Edit for researchers; advisors read-only. Bash stays listed because the F-01 break is a host fault, not a role need. Alternative: omit Bash everywhere. Which?
3. **P-11 N078:** if only one N078 exists here, I report the lint's behaviour on a fixture with two (test-proven) and state the real tree shows no duplicate in this worktree. Acceptable?
4. **P-10 scope of the lint:** proposal: check only imperative sentences outside blockquotes, code spans and the footer, with negations ("do not", "never", "the PM commits") allowed. Accept fixtures only for the opus-batch-test-repair wording; no scan of existing briefs in CI.
5. **Test location:** the brief says `tests/unit/`; existing agent-workflow tests live in `tools/agent-workflow/tests/`. Proposal: follow the brief, `tests/unit/test_r3_audit_*.py`.

### 3. Plan and finish checks

| Step | Work | Finish check |
|---|---|---|
| 0 | Research: `tools` frontmatter syntax from the installed Claude Code docs (Claude_Docs MCP not needed if local docs exist); read the three preloaded skills for Bash use | Rows in `Research evidence` |
| 1 | P-02: `tools:` line in 12 agent files; test parsing them | Unit test passes; probe check `not_run` |
| 2 | P-08: rewrite `int_delta_tests.ps1` | Missing-path test non-zero, pytest not started, location unchanged; skips without PowerShell |
| 3 | P-10: `brief_lint.py` plus fixtures | Opus-batch wording rejected; footer-only brief passes |
| 4 | P-11: `doc_id_unique.py` | Fixture with two N078 detected; real-tree result reported |
| 5 | P-16: `settings_drift.py`, then fix template/docstring/footer | Three drifts reported before the fix (recorded run), exit 0 after |
| 6 | P-14, P-09: footer lines (condensed to fit 4000 characters), one `PM_WORKFLOW_RULES.md` line | `doc_budgets.json` check passes |
| 7 | Docs once (`tools/agent-workflow/README.md`), ruff, ruff format, mypy, 3-6 mutants on lint/drift logic via a scratch copy | Outputs quoted; unrun items `not_run` |

Configuration impact (draft): `None` for runtime. Only agent-workflow tooling, agent definitions and documentation change; no model, provider, device, path, concurrency or inference setting is touched. Tool names in `.claude/agents` are agent-host configuration, listed for the PM.

## PM answers applied (Step 0 approved)

1 footer rule 10 states both numbers (limit file, else 2), `test_slot.py` untouched. 2 Bash kept in tool lists. 3 N078 proven on a fixture. 4 negation and footer-only tests added. 5 tests in `tests/unit/`.

## Steps

- **P-02:** `tools:` line added after `effort:` in all 12 `.claude/agents/*.md` (comma-separated form, see Research evidence). `test_p02_*` (12 parametrized) checks the key, the baseline set, `Skill` for agents with preloaded skills, advisor read-only plus web, researcher web, no Agent/Task/Workflow.
- **P-08:** `int_delta_tests.ps1` validates before any environment change (worktree exists, at least one path, every non-option token exists with a `::node` suffix ignored, interpreter exists; exit 2 each), then `Push-Location`/`Pop-Location` in `try`/`finally`, captures `$LASTEXITCODE` before the `Select-Object` pipe, reports exit 5 and returns it. Limitation: an option with a value must be written `--opt=value` (a bare `-k expr` makes `expr` a path and fails).
- **P-09:** one bullet in `tasks/PM_WORKFLOW_RULES.md` (absolute paths, no `Set-Location`/`cd`, `Push-Location` in scripts). That file has no entry in `doc_budgets.json`.
- **P-10:** `brief_lint.py` plus a footer rule 2 sentence "Denied: do not retry or reword; report it." It skips the footer block, fenced code, blockquotes, inline code, double-quoted text, and sentences with a negation or `PM` before the verb. `--require-footer` is optional.
- **P-11:** `doc_id_unique.py`; tracked and untracked listed separately; renames nothing.
- **P-16:** `settings_drift.py` (hooks template vs live, footer rule 10 vs `test_slot.py`, `cli_worker.py` docstring vs `--mcp` default). Fixed only the template side: `settings.example.json` (PreCompact timeout 60, SessionStart matcher `startup|resume|compact`), the `cli_worker.py` docstring and the footer.
- **P-14:** rule 15 added to the footer; the Gemini one-liner moved to PM_POLICY (see P-14 footer section).
- Docs once: `tools/agent-workflow/README.md` tool table (3 new rows, `int_delta_tests.ps1` row updated). `docs/agent-workflow.md` does not list these tools; unchanged.
- Found while probing: a rename of mine briefly left `@args5` undefined in the script, so pytest first ran with no test arguments. Fixed to `@pytestArgs`; the live probe below ran after the fix.

## Drift report before the fix (recorded run, live file read from the main checkout)

```
drift: hooks.PreCompact precompact_snapshot.py: timeout 30 (example) vs 60 (live)
drift: hooks.SessionStart session_context.py: matcher None (example) vs 'startup|resume|compact' (live)
drift: footer rule 10: fallback not stated vs test_slot.py fallback 2
drift: cli_worker.py docstring says "no MCP servers" but --mcp defaults to 'default'
4 drift(s)
```

After the fix: `0 drift(s)`, exit 0. The audit's three items are four lines here (the hook item has two). The live `.claude/settings.local.json` was only read.

## Agent tool sets (for the PM to check)

Baseline `Read, Grep, Glob`. `IMPL` = baseline + `Edit, Write, PowerShell, Bash, Skill, ToolSearch, Monitor`.

| Agent | Tools | Reason |
|---|---|---|
| fable-advisor-high | Read, Grep, Glob, WebSearch, WebFetch | Read-only advisor (its text forbids edits and commands); `skills: []`, so no Skill |
| fable-escalation-high | IMPL | Tier-4 implementer; preloads config-audit, gpu-live-run, handoff-report; long live runs, so Monitor |
| opus-implementer-high, opus-implementer-xhigh | IMPL | Same duties and skills |
| sonnet-implementer-medium | IMPL | Live re-qualification, so Monitor; same skills |
| haiku-implementer-medium, sonnet-implementer-low, sonnet-implementer-high | IMPL without Monitor | Documentation, profile and test-only work or protocol reading; no long live commands expected; skills preloaded, so Skill |
| opus-qa-high, sonnet-qa-high, sonnet-qa-medium | IMPL | Reviewers write reports and run focused tests and mutants (long commands) |
| sonnet-researcher-medium | Read, Grep, Glob, Edit, Write, PowerShell, Bash, Skill, ToolSearch, WebSearch, WebFetch | Writes a note under `docs/note/` and reads primary sources; handoff-report skill |

No agent lists Agent, Task or Workflow. `Bash` stays listed (hook P-01 pending). Workers started by `cli_worker.py` get their own allowlist from the launcher; whether a `claude -p` session applies these project agent lists is unverified.

## Duplicate-id lint on the real tree

- Notes: N065 (`N065-dino-service.md`, `N065-explicit-model-precision.md`), N070 (`N070-claude-provider-implementation.md`, `N070-h200-vlm-candidates.md`), N072 (`N072-flux2-editing-variant-h200.md`, `N072-qwen21-images-generations.md`); all tracked, none untracked. N078 has one file in this tree, on `main` and on every local branch checked; the audit's "two N078 files" does not reproduce here. Decision ids: no duplicates. Nothing renamed; the PM decides.
- Proof for N078: `test_p11_finds_two_n078_files_and_exits_1` (fixture with two N078 files).

## P-14 footer (PM decision 353, budget kept at 4000)

- The "One-line Gemini form" paragraph moved to `tasks/PM_POLICY.md` as the subsection "One-line Gemini form (moved from the footer, decision 353)" in the Gemini section. The text is verbatim from the original footer (my earlier trim "do not guess" was restored). The PM_POLICY line that said Gemini prompts end "with the footer's one-line form" now links to it.
- Rule 15 "Tools (dec. 353)" added to the footer (422 characters, wording as given by the PM; covers R1-R3, R5, R8, R12, R13).
- Sizes in characters: `AGENT_BRIEF_FOOTER.md` 3683 of 4000; `PM_POLICY.md` 14458 of 14500 (was 13563).
- The earlier trims of footer rules 1 and 3-6, 8, 11 and the Step 0 line stay (no rule dropped); with 317 characters free they could be undone if the PM wants the original wording back.

## Duplicate note numbers (rename is a later PM task)

| Number | File 1 | File 2 |
|---|---|---|
| N065 | `docs/note/N065-dino-service.md` | `docs/note/N065-explicit-model-precision.md` |
| N070 | `docs/note/N070-claude-provider-implementation.md` | `docs/note/N070-h200-vlm-candidates.md` |
| N072 | `docs/note/N072-flux2-editing-variant-h200.md` | `docs/note/N072-qwen21-images-generations.md` |

All tracked, none untracked; no N078 duplicate exists in this tree.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Frontmatter `tools` syntax | Installed plugin docs `claude-plugins-official/plugins/plugin-dev/skills/agent-development/SKILL.md` lines 122-134; agent files in `feature-dev/agents/` (`tools: Glob, Grep, ...`) and `hookify/agents/conversation-analyzer.md` (`tools: ["Read", "Grep"]`) | Raw | `tools` is optional; omitted means all tools; a comma-separated string and a JSON-style array both ship; least privilege advised | documented (installed plugin docs, not the Claude Code docs site) |
| Do the preloaded skills need Bash? | `.claude/skills/*/SKILL.md`, grep for bash, sh, heredoc, allowed-tools | Raw | No Bash mention and no `allowed-tools`; they tell the agent to run project Python and read `--help` | source-verified |
| Behaviour of the delta script | Live probe under Windows PowerShell 5.1 (`powershell -NoProfile`) | Experiment | missing path exits 2, exit 5 returns 5, success 0, caller location restored | experiment |
| Tool names (`PowerShell`, `Monitor`, `ToolSearch`, `Skill`, `WebFetch`) are accepted in `tools` | Names taken from this session's tool and skill list; not checked against the agent loader | n/a | Unverified | assumption |
| Each agent starts with the expected tool list | Needs live probe sessions | n/a | `not_run` | not_run |

## Configuration impact

`None` for runtime: only workflow tooling, agent-host definitions and documents change. No model, provider, endpoint, device, dtype, worker, geometry, deadline or path setting of the product is added or changed, so no profile, schema, override or refusal test applies. Tool lists in `.claude/agents` are agent-host configuration (table above). Literals kept in the new scripts: the 60 s git timeout in `doc_id_unique.py` (`safety-bound`, bounds a hang); regexes and the footer heading (`protocol-bound`, they parse repository file formats); fixtures (`test-only`). No `defect`.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `-Tests` paths for the delta script | script parameters | existence check, at least one path | usage comment in the script | `test_p08_valid_paths_pass_validation_and_no_path_is_refused`, `test_p08_missing_test_path_fails_before_pytest` | protocol-bound |
| `--root`, `--live` of the lints | argparse | file existence at read | README rows | `test_p16_repository_has_no_drift_without_live_settings`, `test_p11_finds_two_n078_files_and_exits_1` | configurable |
| Agent `tools` | agent frontmatter | `test_p02_*` | the 12 files | the test refuses a missing or insufficient list | configurable |
| git timeout 60 s | none | n/a | n/a | n/a | safety-bound |

## Checks run

- `ruff check` on the five Python files: `All checks passed!`. `ruff format --check`: `5 files already formatted`. `mypy --strict` on the three new scripts: `Success: no issues found in 3 source files`.
- Through `test_slot.py`: the new test file plus `tools/agent-workflow/tests/test_cli_worker.py` and `test_session_context.py`: 108 passed (50 in the new file after the footer-block test was added).
- Live probe of `int_delta_tests.ps1` in a scratch root with a junction to the canonical `.venv` (junction removed with `rmdir`, not recursively): a file without tests exits 5 with the message; a passing file exits 0; a mix exits 0; a missing path exits 2 naming it; the caller location unchanged in all four.
- `settings_drift.py` with the live file: before 4 drifts, after 0, exit 0. `brief_lint.py` on the footer: exit 0. `doc_id_unique.py`: see above.
- Hypothesis property on the lint: quoted text and a trailing footer never change the result.

## Fix round 1 (Gemini review RETURN, decision 112; whole list in one round)

| # | Finding | Fix | Proving tests (`tests/unit/test_r3_audit_nonhook.py`) |
|---|---|---|---|
| 1 | `int_delta_tests.ps1` split items on whitespace and treated option values as paths | each `[string[]]` item is one argument; `-k -m -o -p -c --override-ini --deselect --rootdir --basetemp` take the next item; `--opt=value` is one token; a node id checks only its path part; exit 5 and location restore kept | `test_p08_valid_arguments_pass_validation` (`-k "a or b"`, `-m smoke`, `-k=a or b`, spaced path, node id), `test_p08_no_path_is_refused`, `test_p08_missing_test_path_fails_before_pytest` (incl. `-k` plus missing path) |
| 2 | plain-English verbs flagged | flag only `git <verb>`, a branch phrase, or the verb followed by a Git object in the clause | `test_p10_accepts_negations_quotes_and_nouns` ("Merge the masks", "Push onto the queue", "Commit the transaction", "Stash the file") |
| 3 | negation per clause; bare `PM` dropped as negation | clauses split on commas and but/and/then/so/or/nor; the PM allows only before the verb; allowance carries along a list of Git verbs, not across but/then/so | rejects: "Do not edit config files, but commit the code changes locally.", "If the PM agrees, commit locally.", "Never merge, but commit ...", "Commit the changes for the PM."; accepts: "The PM commits." |
| 4 | single quotes, wrapped lines, negation after the verb | single-quoted text masked; wrapped lines of a paragraph joined; a negation anywhere in the clause counts | accepts "Committing is forbidden.", "Pushing is not allowed.", "Merging to main is denied.", wrapped "Never merge,
stash or push."; rejects a wrapped "commit the changes
locally" |
| 5 | footer wording lost in condensing | restored links/junctions, subprocess/multi-process, diagnose and report, unless the brief allows, details in task file; rule 11 adds reviewers' full findings index (dec. 353); rule 15 shell writes only under `.tmp/` (run logs: `runs/`) | `test_p14_footer_within_character_budget`; footer now 3,826 characters (budget 4,000) |
| 6 | `N078a-` note names ignored | `NOTE_NAME = ^N(\d+)([a-z]?)-`; id key is digits plus letter (`"078a"`) | `test_p11_letter_suffixed_note_names_are_distinct_ids`, `test_p11_tracked_and_untracked_are_reported_separately` |

Out of scope (PM residuals): F6 settings_drift parser fragility, F7 PM_POLICY headroom (14,485 of 14,500 by `wc -m`; the PM condenses at merge), F8 exit-code 2 choice.

Checks: ruff check and format clean; `mypy --strict` clean on `brief_lint.py`, `doc_id_unique.py` and the test file; the new test file through `test_slot.py`: 78 passed; `settings_drift.py` 0 drifts; `brief_lint.py` on the footer exit 0; `doc_id_unique.py` still lists only N065/N070/N072. Live probe of the delta script (junction to the canonical `.venv`, removed non-recursively): `-k "alpha or beta"` with a spaced path ran 2 tests, exit 0; `-k nomatch` on a node id exit 5; location restored.

Mutants (focused `-k p10`, base green first): M8 comma not a clause separator killed; M9 negation carried across but/then/so killed (first run survived, tests M9/M10 added); M10 bare PM counted as negation killed (first run survived, `Commit the changes for the PM.` added).

An earlier draft of the clause regex consumed the comma before `but`, so "Never merge, but commit..." passed; the tests above caught it and the separator now takes the word after the comma.

## Mutants (scratch copy, focused tests only)

| Mutant | Result |
|---|---|
| M1 lint ignores negation | killed |
| M2 lint checks text after the footer heading | survived at first; added `test_p10_text_after_the_footer_heading_is_not_checked`; killed on rerun |
| M3 duplicate notes need three files | killed |
| M4 drift ignores hook timeout | killed |
| M5 footer fallback comparison inverted | killed |
| M6 missing test path not fatal (`.ps1`) | killed |
| M7 exit code swallowed (`.ps1`) | killed |

## not_run

- Probe briefs per agent type to check the tool list in the `init` event (needs live sessions).
- Full test suite (worktree rule; Ubuntu CI is canonical). The PowerShell tests skip on a machine without `powershell`/`pwsh`; run here with Windows PowerShell 5.1 only.
- Pester tests; mypy on `cli_worker.py` and the test file (project mypy config covers `src/image_correction` only).
- Hooks P-01, P-03, P-04, P-05, P-07, P-12, P-13, P-15 and settings changes: out of scope.

## Handoff

- **Current status:** all seven rows delivered; changes are uncommitted in the worktree.
- **What was already done:** see Steps, tables and checks above.
- **What the next agent must do:** the PM decides the N065/N070/N072 renames and the commit.
- **What must not be repeated:** the probes and mutants above; never edit the live `.claude/settings.local.json`.
