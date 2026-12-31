> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-WORKER-PROFILES: per-role CLI worker settings (decision 379)

User: "tui khuyến khích cho agent dev context cỡ từ 200k-400k tùy theo task nha và thời gian promp caching phù hợp nha ... nói chung ko dc harcode linh hoạt để tiết kiệm usuage".

## Goal

`tools/agent-workflow/cli_worker.py start --profile <role>` takes compaction window, context-nudge thresholds and cache TTL (and optionally model and effort) from `tools/agent-workflow/worker_profiles.json`; any explicit flag overrides the profile value; no single hardcoded default for these settings remains in `cli_worker.py` for a start that names a profile.

## Profiles (decision 379)

| Role | autocompact | ctx-nudge | cache TTL |
|---|---|---|---|
| dev-large | 400000 | 300000,360000 | 1h |
| dev-medium | 300000 | 220000,270000 | 1h |
| dev-small | 200000 | 150000,180000 | 1h |
| review | 250000 | 180000 | 1h |
| spike | 300000 | 220000 | 1h |
| scout | 150000 | 120000 | 5m |
| helper | 150000 | 120000 | 5m |

## Done looks like

- `worker_profiles.json` holds the 7 roles; the loader validates each field with the existing validators (`validate_autocompact_window`, `validate_ctx_nudge`, TTL choices) and refuses an unknown role, a missing field, an unknown key and a nudge not below the window, naming the role and field.
- `start --profile dev-large` with no window/nudge/TTL flags records 400000 / 300000,360000 / 1h in the worker registry; `start --profile dev-large --autocompact-window 350000` records 350000 (override test); `status` shows the profile name.
- Behaviour without `--profile` is unchanged for this task (decision: keep compatibility; a later change may require it), but `--help` and the README say profiles are the normal path.
- `tools/agent-workflow/README.md` and `CLAUDE_CLI_SUBAGENTS.md` (the CLI subagent doc) list the roles and the override rule; `tasks/PM_POLICY.md` CLI-worker section points to the file (PM edits PM_POLICY at integration; you only propose the line in the task file).
- Tests in the existing cli_worker test module(s) (find them with Grep): load, refusal per invalid case, override, registry content; no real `claude` process is started (use the module's existing doubles).

## Step 0 (decision 336)

Unknowns, at most 5 ranked questions, short plan with the finish line above; then continue unless a question changes behaviour the user sees (then stop and ask in the task file).

### Step 0 (implementer, Sonnet dev-small; read from `cli_worker.py` 125-134, 807-857, 947-996 and `tests/test_cli_worker.py`)

**Unknowns and failure modes**
- `--cache-ttl`, `--model`, `--effort` are `required=True` in argparse; with `--profile` they must become optional, yet stay required when no profile is given (compatibility). Failure: a start with neither profile nor flag must still be refused, naming the flag.
- `--ctx-nudge` / `--autocompact-window` default to `DEFAULT_*` constants, so "flag given" cannot be told from "default". Fix: argparse default `None`; resolve flag, else profile, else (no profile) the old constants. Those constants stay for the no-profile path only (classified `configurable`, compatibility).
- Nudge-below-window check exists at start (line 991) but only after the registry entry is built; the loader needs the same rule per role (last nudge value < window, unless either is `off`), with role and field in the message.
- The profile file is read by the CLI at start only; it must stay inside the root (`tools/agent-workflow/`), be valid JSON (BOM tolerated like other reads) and be rejected for unknown top-level keys or unknown role keys. Whether `model`/`effort` in the file are mandatory or optional is not given by the task.
- Other readers of the registry (`status`, workflow_metrics, hooks) must tolerate a new `profile` key; docs budgets (`doc_budgets.json`) may cap README / CLAUDE_CLI_SUBAGENTS size.

**Questions (ranked, each with proposed answer; none changes user-visible behaviour beyond the task text, so I continue after your read unless you object)**
1. Are `model` and `effort` optional per role? Proposed: optional keys in the JSON schema (absent = flag required, as today); the 7 committed profiles omit them because the table fixes none, so `--model` and `--effort` stay required flags.
2. `--profile` plus `--cache-ttl 5m` override: allowed (explicit flag wins), recorded as 5m. Proposed: yes.
3. Is a nudge value for `review`/`spike`/`scout`/`helper` single-valued (as in the table)? Proposed: yes, store as given, "180000" etc.
4. `status` shows profile: add `profile` to the registry entry (`null` when none) and print it in the status output. Proposed: yes.
5. Keep `DEFAULT_*` for the no-profile path with `--help` stating profiles are the normal path. Proposed: yes (per Done check).

**Plan**
1. Add `worker_profiles.json` (7 roles; keys `autocompact_window`, `ctx_nudge`, `cache_ttl`, optional `model`, `effort`).
2. Add `load_worker_profiles()` / `resolve_profile(role)` in `cli_worker.py` reusing `validate_autocompact_window`, `validate_ctx_nudge`, TTL choices, EFFORTS; refuse unknown role, missing field, unknown key, nudge >= window, each naming role and field. Path configurable via a module constant plus an env-free function argument for tests.
3. Wire `start --profile`: flags default `None`; flag > profile > legacy default; store `profile` in the registry; `status` shows it; `--help` and docstring recommend profiles.
4. Tests in `test_cli_worker.py` (existing doubles, no real `claude`): load all 7 values vs the table, one refusal per invalid case, `dev-large` records 400000 / 300000,360000 / 1h, override `--autocompact-window 350000`, TTL override, no-profile unchanged, status shows profile.
5. Docs: README, `CLAUDE_CLI_SUBAGENTS.md` (roles + override rule); proposed `PM_POLICY.md` line recorded here only.
6. Checks: targeted pytest through the limiter, `ruff format --check`/`ruff check`/mypy once on changed files, 3-5 mutants on a scratch copy, configuration audit and literal classes.

**Finish line** = the "Done looks like" list above, each item mapped to a test or doc line in the report.

**Stop:** per brief footer and CLAUDE.md section 2, I stop here for plan approval; no edit has been made apart from this section.

## Steps

1. `worker_profiles.json` (7 roles); `load_worker_profiles`/`resolve_profile`/`nudge_window_error` in `cli_worker.py` reuse the existing validators and wrap their errors with role and field.
2. `start --profile`: flags default `None`; `apply_profile` resolves flag > profile > legacy default (no profile only); `profile` stored in registry and shown by `status`; `--help`/module docstring name profiles as the normal path.
3. 24 new tests in `test_cli_worker.py` (no `claude` process; existing registry/`run_turn` doubles); README and `CLAUDE_CLI_SUBAGENTS.md` list roles and the override rule.

## Report

- **Result:** all "Done looks like" items met, with one deviation: `--profile dev-large --autocompact-window 350000` alone is **refused** (profile nudge 360000 is not below 350000; the existing fail-closed rule, now `nudge_window_error`). The override test passes `--ctx-nudge 300000` with it and records 350000; a second assertion pins the refusal. PM decision needed only if a lone window override should win (it would need the nudge to be rescaled or dropped; I did not invent that).
- **Checks:** `test_cli_worker.py` 69 passed (through the limiter). `ruff format --check`: "2 files already formatted" (after `ruff format` on my two files); `ruff check`: "All checks passed!"; mypy on `cli_worker.py`: "Success: no issues found in 1 source file". Full suite and `doc_budgets` check: `not_run` (worktree rule; PM/CI).
- **Mutants (scratch copy, all KILLED):** flag no longer overrides profile; nudge may equal window; unknown keys accepted; `profile` not stored; missing field accepted.
- **Changed files:** `tools/agent-workflow/cli_worker.py`, `worker_profiles.json` (new), `tests/test_cli_worker.py`, `README.md`, `CLAUDE_CLI_SUBAGENTS.md`, this task file.
- **Proposed `tasks/PM_POLICY.md` line (CLI-worker section, PM edits):** "Start workers with `cli_worker.py start --profile <role>` (dev-large, dev-medium, dev-small, review, spike, scout, helper): window, nudge and cache TTL come from `tools/agent-workflow/worker_profiles.json` (decision 379); an explicit flag overrides; change values in the file, not in code." (Note the existing PM_POLICY line 47 still says `--ctx-nudge 120000,150000`; stale vs. code defaults.)

### Configuration audit

| Operational value | Validated config path | Validation | Profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| autocompact window per role | `worker_profiles.json` `autocompact_window` | `validate_autocompact_window` (documented 100k-1M range) | all 7 roles | `test_explicit_flags_override_the_profile`; refusal 50000, bool, missing | configurable |
| ctx nudge per role | `ctx_nudge` | `validate_ctx_nudge` + below-window rule | all 7 roles | override test; refusals "5,3", int type, 200000 >= 150000..., missing | configurable |
| cache TTL per role | `cache_ttl` | `CACHE_TTLS` | all 7 roles | `--cache-ttl 5m` override; refusal "2h", missing | configurable |
| model / effort | optional `model`, `effort` | non-empty string / `EFFORTS` | none set (flags required) | `test_profile_supplies_model_and_effort_when_present`; refusals "ultra", "" | configurable |
| profile file location | `PROFILES` constant (next to the script) | unreadable/non-JSON/empty refused | n/a | `test_profile_loader_refuses_unknown_role_and_bad_files` | protocol-bound |
| legacy `DEFAULT_CTX_NUDGE` 170000, `DEFAULT_AUTOCOMPACT_WINDOW` 230000 | module constants, no-profile path only | validators | n/a | `test_start_without_a_profile_is_unchanged...` | configurable (compat, retained by decision) |
| `AUTOCOMPACT_MIN/MAX`, `CACHE_TTLS`, `PROFILE_REQUIRED/OPTIONAL` | source | documented CLI range / schema | n/a | existing range test | protocol-bound |

Scratch `.tmp/r3wp/` removed at handoff.

## Limits

No network, no GPU, no paid calls, no installs. Targeted tests only through the limiter. No git writes.
