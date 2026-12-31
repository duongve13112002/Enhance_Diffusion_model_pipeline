> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-WORKER-PROFILES review (fresh Sonnet reviewer, `cb1d689c` vs parent)

Step 0 (read-only role): unknowns were the lone-override message, empty/odd `--profile` values and old registry entries. Plan: read the diff, run `test_cli_worker.py` once, probe the loader and `apply_profile` directly (no `claude` process), run 2 mutants. No question for the PM.

**Verdict: ACCEPT** (no P0-P2; two P3).

## Findings

| # | Sev | Where | Input | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| 1 | P3 | `cli_worker.py:206-212` (`nudge_window_error`), reached from start at ~1115 | `start --profile dev-large --autocompact-window 350000` (no `--ctx-nudge`) | Refused (accepted by the PM as fail-closed), but the text is `--ctx-nudge 300000,360000 must stay below --autocompact-window 350000: the nudge would fire only after compaction`. It names a nudge the user never passed and does not say to also pass `--ctx-nudge`. The README does state the rule. Brief check not met on the message text. | Append to the message, e.g. "(pass a lower --ctx-nudge too, or `off`)"; the loader's own wrapped message can keep the shorter form. |
| 2 | P3 | `cli_worker.py:296,301` | `start --profile ""` (plus model, effort, cache-ttl) | `profile = {}` because `""` is falsy, but the legacy defaults are applied only for `a.profile is None`, so `ctx_nudge` stays `None` and `validate_ctx_nudge(None)` raises `AttributeError: 'NoneType' object has no attribute 'strip'` (reproduced by the probe). Expected: a clean refusal. No registry write happens before the crash, so state is intact. | Use `if a.profile is not None:` for resolution (an empty role then fails as "unknown worker profile ''"). |

## Coverage

| Dimension | Result |
|---|---|
| Resolution order (flag > profile > legacy only without `--profile`) | Clean. Probe: `--cache-ttl 5m` wins, window `off` override accepted, no-profile defaults 170000/230000 unchanged (test). `--model/--effort/--cache-ttl` stay required when neither flag nor profile gives them (`ap.error` in `apply_profile`; test covers no-profile, committed profile without model, unknown role). |
| Loader refusals, role and field named | Clean. Probe confirmed: float window, null window, bool window/TTL, list TTL/effort/nudge, int model, nudge == window, unknown key, missing field, unknown role. String digits for the window are accepted and normalised (fine). |
| Lone-window override | Refused as accepted; message gap is finding 1. |
| Registry and status | `profile` stored (null without one), shown by `status` as `profile=<role>`. Readers use `.get` (`status_rows`) or never read the key (`workflow_metrics.py`, `supervisor_events.py`, `purge_tmp.py`, `precompact_snapshot.py`, `session_context.py`, `context_audit.py`; grep), so old entries without the key load. No test builds an old-style entry for `status`; reasoned from the `.get` call. |
| 7 committed roles | `worker_profiles.json` matches decision 379 line by line; `test_committed_profiles_match_decision_379` pins them. |
| Docs | README and `CLAUDE_CLI_SUBAGENTS.md` match the code (table, override rule, "profile value, else default"). Neither file is listed in `doc_budgets.json`, so no budget applies. `settings_drift.py` reads the docstring and the `--mcp` default only; both unchanged. |
| Configuration audit | Rows complete; `DEFAULT_*` retained for the no-profile path by decision; `PROFILES` path is next to the script. The loader validates every role on each start, so one bad role blocks all profile starts (fail-closed, acceptable). |
| Tests | 69 passed through the limiter (`test_cli_worker.py`, worktree cwd, ~1 s). |
| Mutants (2, scratch copy) | m1 profile overrides an explicit flag: KILLED (`test_explicit_flags_override_the_profile`). m2 nudge may equal window (`>=` to `>`): KILLED (loader refusal test `ctx_nudge ... below`). |
| Not run | Full suite, ruff, mypy, `doc_budgets` check (worktree rule; author reported ruff/mypy). No real `claude` process, no network. |

Scratch `.tmp/r3-review/` deleted after this report.
