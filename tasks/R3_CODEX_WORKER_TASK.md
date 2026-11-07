# T-CODEX-WORKER (decision 596)

Goal: Codex is a first-class CLI worker with the same `cli_worker.py` interface as Claude workers, plus a usage snapshot and a per-turn ledger. Brief: PM brief `t-codex-worker`. Requirements: R-261 (delivery capacity); no product behaviour changes.
Done check: fake-`codex` tests pass (command line, env, resume, session id, usage, ledger, refusals, purge, startup check); ruff clean; live Codex `not_run`.
Scope: `tools/agent-workflow/` (`cli_worker.py`, new `codex_backend.py`, `usage_snapshot.py`, `setup_codex_python.py`, `codex_profiles.json`, `codex_home.example.toml`, README section, tests), this file. Run limit: no `codex exec`, no model call, no GPU, no network.

## Step 0

PM approved the plan in the brief (not stopping). PM message 2026-11-07 (applied): the Codex home is ONE validated config value (`runtime.codex_home`, optional, absolute or root-relative, may be `~/.codex`); auth deny, session lookup, usage and purge derive from it; no containment check on it; `CODEX_HOME` is exported only when the value is present.

1. **Unknowns and failure modes**
   - A refusal that fails open: a read that fails for another reason (missing file, sandbox not started) looks like "denied". Mitigation: a control read of an allowed workspace file must succeed with the same argv shape, the denied read must exit non-zero with empty stdout, and `.secrets/README.md` must exist.
   - `.cmd` shim breaks `-c` quoting: the first element of `codex_command` must not be `.cmd`/`.bat`.
   - Windows path quoting inside `-c` TOML: basic-string escaping, refuse control characters.
   - `turn.completed.usage` is cumulative on resume (peer fact): the ledger subtracts the previous cumulative.
   - `notify` has no delivery channel for Codex (no PostToolUse hook): refused truthfully, not faked.
   - A resumed session's rollout file: the purge deletes only `sessions/**/rollout-*-<canonical id>.jsonl`.
   - The session id may be absent from `--json` (login missing, early error): the turn is recorded as an error, not resumable.
2. **Questions** (conservative choice taken, logged for the PM)
   1. Which Codex model id and effort are committed? Proposed: the PM replaces the placeholder in `codex_profiles.json`; the placeholder is refused at load, so an unedited file cannot start a worker.
   2. Absolute path of the native `codex.exe`: same, `runtime.codex_command` placeholder, machine-local override with `start --codex-config <file>`.
   3. `.codex-home/` is ignored in the PM's main checkout `.gitignore` (uncommitted there); this worktree does not touch `.gitignore` to avoid a conflict.
3. **Plan**: (a) `codex_backend.py`: config load/validate, refusals, command and env builders, deny profile, startup check, event parsing, session lookup, purge; (b) `usage_snapshot.py`: snapshot plus ledger; (c) `cli_worker.py`: `--backend codex`, backend switch in `build_command`/`run_turn`/`notify`/`retire`/`status`; (d) `setup_codex_python.py`; (e) example config and docs; (f) tests with a labelled fake codex; (g) ruff, focused tests.

## Configuration impact

Affected: Codex model, reasoning effort, web search mode, permission profile name and deny paths, Windows sandbox mode, `codex_command`, `codex_home`, scratch (TEMP/TMP) dir, project interpreter dir, per-turn timeout, cache-warning ratio, startup-check timeout. Schema and source: `tools/agent-workflow/codex_profiles.json` (`runtime` + `roles`), validated by `codex_backend.load_codex_config`; unknown keys, missing fields, placeholders and refused values are errors. No product (`src/`, `configs/`) setting changes.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| `exec` / `exec resume` / `sandbox` flags in 0.160 | `codex.exe exec --help`, `exec resume --help`, `sandbox --help` (codex-cli 0.160.0, local, no model call) | raw | `exec`: `-c -m -s -C --json -o --ephemeral --ignore-user-config --add-dir`; `resume` takes `[SESSION_ID] [PROMPT]`, has `-c -m --json`-class options, no `-s`, `-C`; `sandbox`: `-c -P -C` | source-verified |
| Config keys | learn.chatgpt.com/docs/config-file/config-reference (first 100k chars) | summary | `model_reasoning_effort` examples include `ultra`; `service_tier="fast"`; `default_permissions` cannot combine with `sandbox_mode`; `sandbox_mode` values | documented |
| `web_search` values | developers.openai.com/codex/config-sample (search result) | summary | `disabled \| cached \| live` | documented |
| Permission profile with deny, elevated sandbox, python copy, usage rows, resume cumulative usage | brief (PM measurement on 0.160, caption PM note) | summary | taken as given; the fake tests pin the command shape, not Codex behaviour | experiment (PM) / assumption for my code |
| Session rows `token_count` | `.tmp/pm-scripts/codex_sessions.py` | raw | `info.total_token_usage.*`, `rate_limits.primary.*`, `plan_type` | experiment (PM) |

## Progress

PM messages applied (2026-11-07): Codex home is `runtime.codex_home` (null = CODEX_HOME if set, else `~/.codex`, never edited; no containment check; `CODEX_HOME` exported only when configured); all permissions go through `-c` on every exec/resume (inline filesystem table); child env is an ALLOWLIST (`ENV_ALLOWLIST` + `runtime.env_allow`, credential-like names refused); pre-mortem items 1,2,4-10,12-16,18-20 have tests in `tests/test_cli_worker_codex.py`.

Written so far (all under `tools/agent-workflow/`): `codex_backend.py` (config, refusals, command, env, startup check, parse, delta, purge), `usage_snapshot.py` (snapshot, ledger helpers), `setup_codex_python.py`, `codex_profiles.json` (placeholders for model and codex.exe, refused at load), `codex_home.example.toml`, `tests/fake_codex.py` (labelled double), `tests/test_cli_worker_codex.py`; `cli_worker.py`: `launch_turn` refactor, `run_codex_turn`, `record_ledger` (Claude rows too, usage windows null for Claude), `--backend/--codex-config`, gates before the registry lock, notify refused for Codex, retire purge/scratch.
Next: fix test junk, run focused tests (slot, `-n 2`), ruff, mutants, README section, cleanup `.tmp/codex-worker/`.
Decisions logged: model id and `codex.exe` path are placeholders (PM to fill in a local copy or the tracked file); startup check passes only if control read works AND each README read exits non-zero with empty stdout AND non-empty stderr (a silent failure proves nothing); `.gitignore` untouched.

## Configuration audit

Config path `tools/agent-workflow/codex_profiles.json` (tracked, placeholders refused at load; a local copy is passed with `start --codex-config`). Tests: `tools/agent-workflow/tests/test_cli_worker_codex.py` (T), validator `codex_backend.py` (V). Refusal tests are the parametrized `test_config_refusals` (one case per missing field, wrong type, placeholder, refused value) unless named.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Codex model id | `roles.<r>.model`, `start --model` | V `validate_role`: non-empty text, placeholder refused | `codex_profiles.json` (`<codex model id>`) | `test_non_default_overrides_reach_the_command_and_the_registry`; `test_config_refusals` (empty, placeholder), `test_start_refuses_an_effort_ultra_from_a_send_and_a_placeholder_model` | configurable (no id in source) |
| Reasoning effort | `roles.<r>.effort`, `start --effort` | V `validate_effort`: name pattern, `ultra` refused | `high` / `medium` | same override test; `test_config_refusals` (ultra, bad name); `REFUSED_EFFORTS=("ultra",)` | safety-bound (decision 596) |
| Web search mode | `roles.<r>.web_search` | V: one of `WEB_SEARCH` | `disabled`/`cached`/`live` per role | `test_config_overrides_are_honoured` (`live` reaches `-c web_search`); refusal in `test_config_refusals` | protocol-bound (Codex values `disabled\|cached\|live`) |
| Per-turn timeout | `roles.<r>.timeout_minutes`, `--timeout-minutes` | V positive int | 240/120/60 | `test_non_default_overrides...` (7), `test_config_overrides_are_honoured` (5); `test_config_refusals`; `test_timeout_stops_the_whole_process_tree` | configurable (`DEFAULT_TIMEOUT_MINUTES=300` is the pre-existing Claude default, unchanged: configurable) |
| `codex_command` (native exe) | `runtime.codex_command` | V non-empty list, placeholder and `.cmd`/`.bat` shim refused; `preflight` checks the file | placeholder | `test_preflight_names_missing_files`; `test_committed_profiles_are_refused_until_the_placeholders_are_replaced`; `test_config_refusals` | configurable |
| Codex home | `runtime.codex_home` (optional) | V `validate_codex_home`: null or text; no containment check by design (PM) | `null` (CODEX_HOME if set, else `~/.codex`) | `test_child_env_is_an_allowlist_and_exports_the_configured_home`, `test_without_a_configured_home_codex_home_is_not_exported`, `test_an_ambient_codex_home_is_kept_and_its_auth_file_is_denied`; `test_config_refusals` | configurable |
| Windows sandbox mode | `runtime.windows_sandbox` | V null or one of `WINDOWS_SANDBOX` | `elevated` | `test_config_overrides_are_honoured` (null drops the key); `test_config_refusals` | protocol-bound (Codex values) |
| Permission profile name | `runtime.permission_profile` | V custom name, no `:` built-ins | `project-worker` | `test_config_overrides_are_honoured` (`other-profile`); `test_config_refusals` | configurable |
| Extra denied paths | `runtime.extra_deny_paths` | V list of relative paths inside the checkout (`_relative_dir`) | `[]` | `test_config_overrides_are_honoured` (`extra/dir` in `-c`); `test_config_refusals` (not a list); the path rules are the same function as `scratch_dir`, whose absolute and `..` refusals are in `test_config_refusals` | configurable; `.secrets` and `<home>/auth.json` are fixed denies: safety-bound |
| Scratch (TEMP/TMP) dir | `runtime.scratch_dir` | V relative dir inside the checkout | `.tmp/codex-run` | `test_scratch_left_in_the_sandbox_is_cleaned_inside_the_workers_own_dir_only`; `test_clean_scratch_refuses_a_directory_outside_the_checkout`; `test_config_refusals` | configurable |
| Project interpreter dir | `runtime.python_dir` (null off POSIX) | V null or relative dir; `preflight` checks it | `.tmp/codex-python` | `test_child_env_is_an_allowlist...` (PATH, PYTHONPATH); `test_interpreter_copy_reads_the_base_and_skips_site_packages`, `test_interpreter_copy_refusals`; `test_config_refusals` | configurable; `SKIP=("site-packages","__pycache__")` artifact-bound |
| Startup-check timeout | `runtime.check_timeout_seconds` | V positive int | 60 | `test_startup_check_refuses_when_the_codex_command_cannot_start` (timeout path); `test_config_refusals` | configurable |
| Extra child env names | `runtime.env_allow` | V list of names, credential-like refused | `[]` | `test_child_env_is_an_allowlist_and_exports_the_configured_home`; `test_config_refusals` | configurable; `ENV_ALLOWLIST` and `CREDENTIAL_NAME` safety-bound (fail closed) |
| Usage staleness | `usage.stale_minutes` | V positive int | 60 | `test_a_window_past_its_reset_counts_as_zero_and_one_without_reset_needs_a_fresh_row`, `test_collect_reports_claude_from_the_pm_file_and_antigravity_unknown`; `test_config_refusals` | configurable |
| Cache-warning ratio | `usage.cache_warn_ratio` | V float in (0, 1] | 0.5 | `test_ledger_subtracts_cumulative_usage_and_warns...` (config 0.5 vs row 10%), `test_cache_warning_uses_codex_field_names...`; `test_config_refusals` (0, 1.5) | configurable |
| Role set / `--profile` | `roles` keys, `start --profile` | V role must exist; unknown key or missing field refused | five roles | `test_start_command_shape...` (`codex-dev`); `test_an_unknown_role_is_refused_before_anything_is_registered`; `test_config_refusals` (unknown key) | configurable |
| Backend choice | `start --backend claude\|codex` | argparse `choices=BACKENDS`; Claude-only flags refused with codex | `claude` default | `test_start_refuses_flags_a_codex_worker_cannot_honour`; `test_status_shows_the_backend` | protocol-bound (`BACKENDS`) |
| Ledger path | none (fixed `.tmp/pm-state/worker-ledger.jsonl`) | n/a, inside the root | n/a | `test_record_ledger_writes_claude_rows_and_never_hides_a_ledger_failure` | protocol-bound (PM state dir, like `REGISTRY`) |
| Startup-check literals | none | `CONTROL_TOKEN`, `reader_argv` build the read of the tracked `.secrets/README.md` | n/a | `test_startup_check_probes_through_codex_sandbox_with_the_job_permissions`, `test_startup_check_fails_closed` | protocol-bound (probe) / safety-bound (the one allowed `.secrets` file) |
| Parser limits | none | `TAIL_BYTES`, `NEWEST_FILES`, `THREAD_ID`, `ROLLOUT`, `USAGE_FIELDS`, `WEEKLY_MINUTES` | n/a | `test_windows_are_named_by_window_minutes...`, `test_purge_session_refuses_a_non_canonical_id_and_never_follows_links` | protocol-bound (Codex session and event formats) |
| Fake-codex plan values | test-only | n/a | `tests/fake_codex.py` | `test_the_fake_codex_double_is_labelled_and_never_real` | test-only |

Defects: none left. Not covered (stated, not hidden): the `-c` permission table, `windows.sandbox` and the stderr text of a real denial were measured by the PM on 0.160, not by this task; the fake tests pin the command shape only.

## Checks

- `ruff check tools/agent-workflow` (final bytes): `All checks passed!`
- `ruff format --check tools/agent-workflow` (final bytes): `unformatted: File would be reformatted --> tools\agent-workflow\tests\test_brief_lint.py:98:15` / `1 file would be reformatted, 72 files already formatted`. The files of this task were formatted by applying the formatter's output through Edit (never run in place); `test_brief_lint.py` is not touched by this task and fails the same way at the base commit.
- Focused suites (slot, `-n 2`, final bytes): 420 passed (`test_cli_worker`, `test_cli_worker_codex`, `test_cli_worker_identity`, `test_pm_invariants`, `test_pm_supervisor`).
- Other sets (slot, `-n 2`, one process): 1138 passed, 1 warning (starlette deprecation) in 405.97 s: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`. It ran past the 240 s foreground limit and the shell tool moved it to the background (exit 0, single process, no second copy). No `configs/` or `src/` change was made.
- Foreground pytest calls: 6 plus the mutant harness (8 focused runs of one file, scratch copy, `-x -n 2`).
- Mutants (scratch copy, focused file, `-x -n 2`): 8 run, 8 killed. M1 (`readable with output but rc!=0` accepted) first survived; fixed by the `readable-rc1` fake mode and a test row; replayed: killed. Others: silent failure accepted, delta adds, non-cumulative undetected, purge accepts non-canonical id, allowlist off, resume without thread gate, cache warning from turn 1. Replays of unchanged mutants: `not_run`.

## Handoff

- **Current status:** implementation, tests and the README section are done in this worktree; nothing is committed (the PM commits). Live Codex runs, a real `codex sandbox` denial and the Windows sandbox itself are `not_run`.
- **What was already done:** `codex_backend.py` (config, refusals, `-c` permission table, allowlist env, fail-closed startup check, event parsing, cumulative-usage delta, exact-session purge); `usage_snapshot.py` (snapshot and ledger helpers; PM note applied: an idle provider is not stale by row age, a window past `resets_at` counts as 0%, one failing provider reports `unknown` and the rest still print); `setup_codex_python.py`; `codex_profiles.json` (roles dev, review, research, docs, scout; model and `codex.exe` are refused placeholders); `codex_home.example.toml`; `cli_worker.py` (`--backend codex`, `--codex-config`, `launch_turn`, `run_codex_turn`, ledger rows for Claude and Codex turns, notify refused, retire cleanup and purge); `tests/fake_codex.py` (labelled double) and `tests/test_cli_worker_codex.py` (116 tests incl. the pre-mortem set); README "Codex workers". Ruff check clean; format clean for all files of this task.
- **What the next agent (PM) must do:** (1) copy `codex_profiles.json` to a local file under `.tmp/`, set the native `codex.exe` path and the model ids, run `setup_codex_python.py`, then ONE live `start` of a read-only job and look at the startup check; (2) confirm on that live run that `codex sandbox` prints a message to stderr when `.secrets/README.md` is denied (the check relies on it) and that `-c` permissions hold on `resume`; (3) decide the Antigravity usage source (`agy -p /usage` from a Python argument list); (4) fix the unrelated `ruff format` report of `tests/test_brief_lint.py:98` (base commit) or accept it; (5) commit.
- **What must not be repeated:** do not run `ruff format` in place or re-run the 8 mutants (all killed; replays are `not_run`); do not pass `-s`/`--sandbox` (it replaces `default_permissions`); do not use the `.cmd` shim; do not read `auth.json` or any `.secrets` file other than the tracked README; do not treat the fake tests as Codex evidence.
- **Known limits:** `auth.json` deny is checked structurally, never probed; a `service_tier=fast` set in the user's own `~/.codex/config.toml` cannot be detected or neutralised; the `claude` usage input is a PM-written file (no collector); Antigravity is always `unknown`.

## AUTO PROGRESS 2026-11-07T21:01:07+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-codex-worker`
  - `M tools/agent-workflow/cli_worker.py`
  - `?? tasks/R3_CODEX_WORKER_TASK.md`
  - `?? tools/agent-workflow/codex_backend.py`
  - `?? tools/agent-workflow/codex_home.example.toml`
  - `?? tools/agent-workflow/codex_profiles.json`
  - `?? tools/agent-workflow/setup_codex_python.py`
  - `?? tools/agent-workflow/tests/fake_codex.py`
  - `?? tools/agent-workflow/tests/test_cli_worker_codex.py`
  - `?? tools/agent-workflow/usage_snapshot.py`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\codex_profiles.json`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\codex_backend.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\usage_snapshot.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\tests\test_cli_worker_codex.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\cli_worker.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tasks\R3_CODEX_WORKER_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\tests\fake_codex.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\codex_home.example.toml`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\setup_codex_python.py`
- last assistant text: Status: the implementation is in place. I'm writing the fake-codex test file now.
