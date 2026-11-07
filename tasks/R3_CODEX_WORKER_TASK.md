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

## Fix round 1

Base `9094c0f0`; review `.tmp/cli-jobs/c-review-1/001.result.md` (5 findings, all `reasoned`). Plan approved by the PM (no stop after Step 0).

**Step 0.** Root cause: every check trusts a value one step upstream (appended args, named paths, usage of the file mtime). Fail-closed invariants to build: (1) the whole argv is an ALLOWLIST grammar (`check_argv`): known flags, known `-c` keys with value shape, required pins present, `codex_command` is ONE executable path; (2) a denial is proven by host evidence + exit code, never by message text; (3) the host only deletes a directory it created and marked, inside a marked root; (4) a usage value is charged to the turns it covers (gap -> aggregate); (5) the newest token row wins across candidate files. Unknowns: value of `service_tier` that means Standard (documented only as `default` for `memories.consolidation_service_tier`; no model call allowed, PM live check); `agy -p /usage` output shape (pass-through JSON, command null in the tracked profile).

**Class sweep (argv sources, deleted/overwritten paths, usage attribution).** argv: config `codex_command`, role model/effort/web, `extra_deny_paths`, start flags, ambient `~/.codex/config.toml` (fast tier, pinned `-c features.fast_mode=false` and `service_tier="default"`, key verified offline: `codex features list -c features.fast_mode=false` shows `fast_mode false`), resume/sandbox heads. Deleted/overwritten: worker scratch dir (`clean_scratch`, `retire`), `setup_codex_python` `--force` tree, control/reader files in `scratch/check`, result/prompt files in `.tmp/cli-jobs`, purge (already exact id). Usage: ledger delta per turn, `codex_usage_total`, snapshot row selection, Claude rows (own usage per turn: no baseline).

Decisions: `codex_command` becomes a string (one path), the test double needs an interpreter prefix, so tests patch `cb.validate_command` (labelled seam); `-m`/values may not start with `-`; ownership marker `.codex-worker-scratch` (worker raw name, registry session id) in each worker dir and `.codex-scratch-root` in the root dir; setup tool marker `.setup-codex-python-owner`; startup check reads through `<scratch>/check/reader.py` with the project Python copy when configured (exit codes 77 PermissionError, 66 FileNotFoundError, 74 other OSError; anything else refuses) else `cmd /c type`/`cat` (rc 1..125, empty stdout; weaker, documented).

Progress (2026-11-07): code for findings 1-8 is written; ruff check clean; format applied through Edit (scratch copy under `.tmp/codex-fix1/fmt`, no diff left). Done: `codex_backend.py` (`validate_command`, `check_prefix`, `check_override`, `check_argv` with pins and no repeated flag, `validate_model`, scratch root/worker markers, `scratch_problem`/`prepare_scratch` incl. link refusal, exit-code startup check, `attribute_usage`, `load_check_timeout`), `cli_worker.py` (`clean_scratch` through markers, `codex_usage_gap`, aggregate rows, `unreported_turns_included`, no cache warning for aggregate), `usage_snapshot.py` (newest token row across files, `antigravity_snapshot` + `collect` args), `setup_codex_python.py` (`.setup-codex-python-owner` marker, `--verify-timeout-seconds` default from config), `codex_profiles.json` (string `codex_command`, `antigravity_command`, `command_timeout_seconds`), `tests/fake_codex.py` (reader emulation), `tests/test_cli_worker_codex.py` (seam + new tests), README (rules + two live facts). Open: run the test sets (6 foreground calls max), 4-6 mutants on a scratch copy, then fill Configuration impact/audit rows, Checks, Handoff, delete `.tmp/codex-fix1/`.

### Fix round 1: Configuration impact

Changed: `runtime.codex_command` is now ONE executable path (string; a list, command line, `-`-leading word or shim is refused); new `usage.antigravity_command` (null or one path, shim allowed) and `usage.command_timeout_seconds`; `runtime.check_timeout_seconds` now also bounds the setup verifier (flag `--verify-timeout-seconds` overrides it); a model may not start with `-`. New fixed behaviour with no deployment choice: fast-tier pins on every call, scratch ownership markers, exit-code startup evidence, usage gap labelling. The tracked `codex_profiles.json` carries every new key (placeholders for `codex_command` and models stay refused). No `configs/` or `src/` change.

### Fix round 1: Configuration audit (rows changed or added; the earlier table stays valid for the rest)

T = `tools/agent-workflow/tests/test_cli_worker_codex.py`, V = `codex_backend.py`, `test_config_refusals` = the parametrized refusal table.

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `codex_command` (replaces the list row) | `runtime.codex_command` string | V `validate_command` (string only, no `-` lead, no shim) and `check_prefix` at `build_command` and `startup_check` | placeholder string | override: the World seam swaps the fake in (labelled); refusals: `test_config_refusals` (list, flags in list, `-c`, empty, placeholder, shim), `test_the_command_prefix_is_exactly_one_executable_path`, `test_a_prefix_that_smuggles_a_flag_cannot_start_a_worker` | configurable |
| Fast-tier pins | none (every call) | `check_override` allows only `service_tier="default"` and `features.fast_mode=false`; `check_argv` requires both | n/a | `test_start_command_shape...`, `test_resume_uses_...` (present on exec and resume), `test_the_whole_assembled_argv_is_checked_not_only_a_part` (missing pin refused), `test_unsafe_overrides_are_refused_by_the_allowlist` | safety-bound (decision 596); value `default` awaits the PM live check |
| Argv grammar (`EXEC_FLAGS`, `RESUME_FLAGS`, `SANDBOX_FLAGS`, override keys) | none | `check_argv`, `check_override`: unknown flag, repeated key or flag, wrong value shape refused | n/a | `test_no_forbidden_flag_survives_at_any_flag_position` (Hypothesis), `test_the_whole_assembled_argv_is_checked_not_only_a_part`, `test_build_command_never_emits_a_refused_argument` | protocol-bound (Codex 0.160 flags) |
| Model id | `roles.<r>.model`, `--model` | V `validate_model`: one word, not `-`-leading | `<codex model id>` | `test_non_default_overrides...`; `test_config_refusals` (`--oss`), `test_a_model_override_cannot_be_read_as_a_flag` | configurable |
| Extra denied paths (row corrected: absolute AND project-root-relative are both valid) | `runtime.extra_deny_paths` | V list of text; `resolve_worker` keeps an absolute path, joins a relative one to the root | `[]` | `test_extra_deny_paths_accept_absolute_and_root_relative_entries`, `test_config_overrides_are_honoured`; refusal `test_config_refusals` (not a list) | configurable; `.secrets`, `<home>/auth.json` safety-bound |
| Scratch dir and ownership | `runtime.scratch_dir` (relative, strictly inside the checkout) | `resolve_worker` refuses the checkout itself; `prepare_scratch` creates and marks root and worker dir, refuses unmarked, linked or foreign ones; `clean_scratch` deletes only marked contents | `.tmp/codex-run` | `test_scratch_dir_naming_the_checkout_is_refused_and_deletes_nothing`, `test_an_existing_unmarked_scratch_directory_is_never_used_or_deleted`, `test_a_worker_directory_without_its_marker...`, `test_a_marker_naming_another_worker_is_refused`, `test_sanitized_worker_names_never_share...`, `test_clean_scratch_removes_contents...`, `test_a_linked_scratch_root_is_refused`, `test_retire_cleans_the_scratch_directory_of_the_worker`; `test_config_refusals` (absolute, `..`) | configurable; marker names `.codex-scratch-root`, `.codex-worker-scratch` safety-bound |
| Startup-check reader | `runtime.python_dir` (interpreter) / none | exit code 77 or 66 only with the interpreter (host also sees the file), 1..125 plain; control read first | `.tmp/codex-python` | `test_startup_check_fails_closed` (8 outcomes), `..._with_the_plain_reader` (6), `test_startup_check_accepts_a_denial_by_exit_code_through_the_interpreter`, `test_startup_check_with_the_plain_reader_accepts_an_ordinary_failure_code`, `test_startup_check_needs_the_host_to_still_see_the_file`, `test_startup_check_never_matches_message_text`, `test_the_reader_script_*` | protocol-bound (`READER_DENIED/MISSING/OTHER`, `CONTROL_TOKEN`, `READER_SOURCE`) |
| Setup verifier timeout (was a literal 60) | `runtime.check_timeout_seconds`, `setup_codex_python.py --verify-timeout-seconds` | `load_check_timeout`: positive int | 60 | `test_the_copy_check_timeout_comes_from_the_config_not_a_literal` (17 s override, 0/str/null/missing refused) | configurable |
| Setup tool ownership | none | `owned()`: real dir, marker file with token | n/a | `test_interpreter_copy_refusals` (generic manifest, foreign marker, plain dir refused; own marker accepted) | safety-bound (`OWNER_MARKER`, `OWNER_TOKEN`) |
| Antigravity usage command | `usage.antigravity_command` (null or path), `usage.command_timeout_seconds` | V `validate_usage` | `null`, 60 | `test_the_usage_command_settings_are_honoured`; refusals in `test_config_refusals` (missing, list, placeholder, `-`, timeout 0/True); behaviour `test_the_antigravity_usage_command_*` (fake runner) | configurable; `ANTIGRAVITY_ARGS` protocol-bound |
| Snapshot file window | none | `NEWEST_FILES` bounded scan, newest token row by timestamp | n/a | `test_the_newest_token_row_wins_across_files_not_the_newest_file`, `test_a_file_without_a_token_row_is_skipped...` | protocol-bound (parser limit) |
| Usage attribution | none | `attribute_usage`, `codex_usage_gap` | n/a | `test_attribute_usage_labels_a_row_that_follows_unreported_turns`, `test_a_failed_turn_without_usage_is_not_charged_to_the_next_turn`, `test_an_aggregate_row_never_raises_the_cache_warning` | n/a (behaviour) |

Defects: none left. Not covered (stated): the `service_tier="default"` value, the real `codex sandbox` behaviour with the reader script, and `agy -p /usage` output are `not_run` (PM live check).

### Fix round 1: Checks

- `ruff check tools/agent-workflow` (final bytes): `All checks passed!`. `mypy` on `codex_backend.py`, `usage_snapshot.py`, `setup_codex_python.py`, `cli_worker.py`: `Success: no issues found in 4 source files`.
- `ruff format --check tools/agent-workflow` (final bytes): `unformatted: File would be reformatted --> tools\agent-workflow\tests\test_brief_lint.py:98:15` / `1 file would be reformatted, 72 files already formatted`. Only the untouched `test_brief_lint.py` (same report at the base commit); every file of this round was formatted by applying the formatter's output through Edit from a scratch copy under `.tmp/codex-fix1/fmt` (never in place); `ruff format --check` of `codex_backend.py`, `cli_worker.py` and the test file after the last edit: `3 files already formatted`.
- `tests/test_cli_worker_codex.py` (slot, `-n 2`): 190 passed (116 before; 74 new rows incl. one Hypothesis test and the parametrized refusals). Final bytes: `test_cli_worker_codex.py` + `test_cli_worker.py` + `test_cli_worker_identity.py`: 315 passed.
- Other importers of the changed modules (slot, `-n 2`: `test_brief_lint`, `test_clean_checkout`, `test_cli_worker`, `test_cli_worker_identity`, `test_ctx_nudge`, `test_guard_settings`, `test_hook_robustness`, `test_pm_invariants`, `test_pm_supervisor`, `test_precompact_snapshot`, `test_process_guard`, `test_tool_guard`): 1341 passed, 2 failed, both outside this diff: `test_hook_robustness.py::test_note_saved_with_a_bom_still_injects_its_first_section` asserts `"old" not in text` while the injected session text lists the sibling worktree `r3-fold-relation` of this machine (environment-dependent; reproduced alone, no changed file involved); `test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes` is time-dependent (failed under `-n 2`, passed alone). Not run at the base commit (no second checkout): stated as unverified-at-base.
- Other sets (slot, `-n 2`, one background process, exit 0): 1138 passed, 1 warning (starlette deprecation) in 327.56 s; same seven files as round 0; no new failures.
- Foreground pytest calls: 5 (codex file x2, importers x1, the two failing tests alone x1, final cli_worker files x1) plus the background digest-pin run and the mutant harness.
- Mutants (scratch copy `.tmp/codex-fix1/mut`, `tests/test_cli_worker_codex.py`, `-x -n 2`, baseline 190 passed): 8 run, 8 killed. M1 prefix may carry flags, M2 fast_mode pin not required, M3 any non-zero code counts as denial, M4 host need not see the file, M5 cleanup ignores ownership, M6 gap not folded into the row, M7 first file with a row wins, M8 any marker proves setup ownership. Replays of the previous round's 8 mutants: `not_run` (those lines did not change).

### Fix round 1: Handoff

- **Current status:** findings 1-8 are implemented in this worktree with tracked tests; nothing is committed (the PM commits). Live runs (`codex exec`, a real `codex sandbox` denial, `agy -p /usage`, the `service_tier="default"` value) are `not_run`.
- **What was already done:** (1) `codex_command` is one path, the whole argv passes `check_argv`, both fast-tier pins ride on every exec/resume; (2) the startup check proves a denial by host evidence plus the reader's exit code (77/66 with the project Python copy, 1..125 with the plain reader, documented as weaker), never by message text; (3) scratch and the `setup_codex_python.py` output are deleted only when marked by the tool (`.codex-scratch-root`, `.codex-worker-scratch`, `.setup-codex-python-owner`), `scratch_dir` may not be the checkout, names carry a digest; (4) a failed turn without usage is counted (`codex_usage_gap`) and the next row is `aggregate` with `unreported_turns_included`; (5) the snapshot takes the newest token row across files; (6) the setup verifier timeout comes from config; the `extra_deny_paths` audit row is corrected; (7) `usage.antigravity_command` (null in the tracked profile) runs `-p /usage --output-format json` from an argument list, tested with a fake runner, no model turn made; (8) the README records the two live facts.
- **What the next agent (PM) must do:** (1) one live check of `service_tier="default"` (a `codex exec` start with the pins and a look at the reported tier); (2) one live `agy -p /usage --output-format json` from Python to confirm it costs no tokens and its JSON shape, then set `usage.antigravity_command` in the local copy; (3) one live `start` to see the startup check with the interpreter reader (exit 77 or 66) and, on POSIX, accept or reject the weaker plain-reader path; (4) accept the two environment-dependent failures listed under Checks or have them looked at in their own task; (5) commit.
- **What must not be repeated:** do not run `ruff format` in place or replay the 16 killed mutants; do not put arguments into `runtime.codex_command`; do not match error text in the startup check; do not delete any scratch directory without its marker; do not read `auth.json` or `.secrets`.
- **Known limits:** the plain reader cannot tell a denial from another failure with code 1..125; `auth.json` deny is checked structurally only; the `claude` usage input is still a PM-written file; Antigravity stays `unknown` until the command is configured.

## AUTO PROGRESS 2026-11-07T21:55:47+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker):
  - `## r3-codex-worker`
  - `M tasks/R3_CODEX_WORKER_TASK.md`
  - `M tools/agent-workflow/README.md`
  - `M tools/agent-workflow/cli_worker.py`
  - `M tools/agent-workflow/codex_backend.py`
  - `M tools/agent-workflow/codex_profiles.json`
  - `M tools/agent-workflow/setup_codex_python.py`
  - `M tools/agent-workflow/tests/fake_codex.py`
  - `M tools/agent-workflow/tests/test_cli_worker_codex.py`
  - `M tools/agent-workflow/usage_snapshot.py`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tasks\R3_CODEX_WORKER_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\tests\test_cli_worker_codex.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\codex_backend.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\.tmp\codex-fix1\run_mut.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\setup_codex_python.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\usage_snapshot.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\cli_worker.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\README.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex_worker_placeholder`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-codex-worker\tools\agent-workflow\tests\fake_codex.py`
- last assistant text: Waiting for the digest-pin run to finish.

## Fix round 2

### Brief and Step 0 (R-261; decisions 596, 597)

- **Goal:** close F2, F5 and the stale resolved-registry-row class without changing stored model, effort or deny paths.
- **Done check:** tracked regressions cover typed denial evidence, restored/coarse mtimes, stale-row refusal before side effects, retirement and failed-start retry; scoped checks and 3-6 changed-line mutants are reported truthfully.
- **Scope:** `tools/agent-workflow/{codex_backend.py,usage_snapshot.py,cli_worker.py,codex_profiles.json,README.md,tests/test_cli_worker_codex.py}` and this task file. Existing earlier-round changes stay intact.
- **Run limit:** at most six foreground pytest calls, each under four minutes and `-n 2`, through the test-slot limiter; no live Codex, network, paid calls, GPU, installs, Git writes, private-file reads or PM-owned document edits. **Trivial:** no.
- **Current status:** PM approved Step 0; implementation is complete, executable verification is blocked by the required shared test-slot lock. Not accepted as tested.

1. **Unknowns and failure modes:**
   - F2: the plain reader accepts unrelated errors; missing or unusable typed interpreters must refuse before a worker starts. Cover Windows copy and POSIX project-venv selection without probing private files.
   - F5: restored/coarse mtimes invalidate the early-exit assumption. Inspect all bounded candidates, including timestamp-less rows; expose the candidate bound as validated configuration rather than retaining `NEWEST_FILES = 8` as a deployment choice.
   - Stale rows: partial resolved `codex` blocks can reach environment creation, command construction, status, cleanup or ledger reads. Validate required shape/types before process or registry changes; keep retirement usable and skip cleanup whose ownership cannot be proved.
   - Failed preparation can leave a directory without a usable marker; preserve ownership checks while making failed-start retry safe. The canonical venv launcher reportedly cannot start here; verify the supplied project Python and limiter before tests, never substitute system Python.
   - Broad importer/digest checks and mutants must fit the call/time cap; group focused selections once, with no redundant reruns. Unavailable platform/live evidence remains `not_run`.
2. **Questions (ranked, proposed answers):**
   1. Approve this plan? Answered: PM explicitly approved the plan in the next brief; `usage.session_file_limit` is required, example 8, and PM alone updates local configs. No unresolved product-semantic question.
3. **Plan and finish checks:**
   1. Audit every denial-decision branch, mtime-ordered exit and stored-`codex` read before code changes; inventory required resolved keys and existing test doubles. Record the invariant and sibling sweep here.
   2. Require one typed-reader path on both platforms; add explicit stale-row validation at all operational entry points, preserve retirement, and make owned scratch preparation recoverable after failure. Remove the snapshot early break, thread a required configured candidate bound through consumers, and update the local-profile guidance.
   3. Add tracked regressions for the brief's exact counterexamples plus missing/invalid key types and failure-before-side-effect assertions. Run the specified importer, configuration, evidence/depth and digest-pin selections within the six-call cap; reserve calls for 3-6 changed-line mutants on a scratch copy.
   4. Run Ruff check, Ruff format check and mypy once on changed modules; quote exact format output. Self-review all three classes, fill audit/test/mutant results and the four handoff labels, then remove owned scratch and report scoped Git status. No staging or commit.

### Research required before code and evidence

No new external API or algorithm is proposed: this round repairs project-owned validation, reader invocation and snapshot selection. Reuse the earlier research table for Codex 0.160; no live behaviour is inferred from doubles.

| Question | Source (version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What permits false denial evidence? | `codex_backend.py:789-892`, working tree at round-2 start | raw | `reader_argv` selects shell readers; the untyped branch accepts codes 1..125 after a control read. | source-verified |
| Why can the newer observation be hidden? | `usage_snapshot.py:132-178`, same tree | raw | The loop breaks when a candidate mtime precedes the best row time; row timestamps need not be bounded by restored mtimes. | source-verified |
| Where can a stale row mutate state or fail? | `codex_backend.py:677-749`; `cli_worker.py:1788-1860,2047-2082`, base `442b50c8` | raw | Scratch checks partly tolerate missing ownership fields, but preparation indexes them; send runs gates before the registry lock, and retirement saves before cleanup. Completed sibling inventory is under Steps. | source-verified |

### Configuration impact

- `runtime.python_dir`: Windows requires a usable configured Python copy; POSIX uses the project venv interpreter for the typed reader. Missing interpreters refuse; no plain-reader fallback. Existing timeout and permission settings remain enforced.
- Snapshot candidate count: `usage.session_file_limit` replaces `NEWEST_FILES`; it is required, positive, validated by `validate_usage` and `codex_snapshot`, and forwarded by snapshot CLI/collect and both ledger snapshots. Committed example: 8; non-default values are allowed. PM must add this exact key to `.tmp/pm-state/codex.local*.json`; none of those files was read or changed.
- Stored resolved `codex` fields: validate the current required keys/types without silently rebuilding them from today's profile. Incompatible rows require retirement and restart; retirement must remain available without unproved cleanup.
- Scratch path/ownership lifecycle: no new deployment value; retain configured directories and marker authority, with failure/retry coverage. Model/provider/device/concurrency/inference settings are unchanged because no model execution path is added.

### Configuration audit (implemented; every executable test below is `not_run`)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Windows reader copy path | `runtime.python_dir` | `validate_runtime`, `resolve_worker`, `reader_interpreter`; missing copy/null refused on Windows | `.tmp/codex-python`; README local guidance | `test_windows_typed_reader_honours_a_non_default_copy_directory`; `test_missing_typed_reader_is_refused_before_processes_or_registry_changes`, existing config-refusal table | configurable |
| POSIX interpreter identity | Project `.venv/bin/python` | Required project venv, never a PATH/plain-reader fallback | README POSIX guidance | `test_posix_without_a_copy_accepts_only_a_typed_denial`; missing-reader test, both platform cases | artifact-bound (project interpreter layout; Windows `python.exe` also artifact-bound) |
| Denial verdict / reader argv | No deployment choice | Same typed reader/control path; only `READER_DENIED` or `READER_MISSING`, empty output and host existence attest | Both platform instructions | `test_posix_without_a_copy_refuses_untyped_failures_after_a_good_control` includes rc 74; existing typed-reader exception-class, control, host-existence and no-text-match tests | protocol-bound (reader codes, argv and Python platform tag) |
| Snapshot candidate count | `usage.session_file_limit` | Positive int; missing, bool, string and non-positive refused; no source ceiling/default | `codex_profiles.json`: 8 | `test_session_file_limit_changes_selection_and_is_forwarded_by_all_consumers` (1 vs 2 and CLI/ledger forwarding); config-refusal table and `test_snapshot_refuses_an_invalid_candidate_limit` | configurable |
| Stored resolved-row shape | Registry `codex` block | All 16 required fields checked for current types; null permitted only on the two nullable fields | `resolve_worker` output | `test_stale_codex_fields_refuse_before_side_effects_and_retire_still_works` (missing/wrong type for every key); non-object-block test; Hypothesis `test_incomplete_resolved_rows_are_never_accepted` | protocol-bound (field names/types, bool/int distinctions) |
| Incompatible-row admission / retirement | Stored row, no configuration migration | Typed `StaleWorkerError` before send/status/turn/ledger effects and before post-turn registry update; retire skips unproved cleanup/purge | Newly resolved rows remain unchanged | Same stale-field cases; `test_backend_sibling_entrypoints_refuse_stale_rows_before_scratch_creation`; `test_turn_completion_rechecks_the_stored_row_before_registry_or_ledger_writes` | safety-bound |
| Scratch path and failure/retry lifecycle | `runtime.scratch_dir`; stored ownership fields | Existing containment/markers; failed marker write rolls back only the just-created directory with matching identity | `.tmp/codex-run` | `test_failed_scratch_marker_write_does_not_block_the_next_start` uses `.tmp/retry-owned-scratch`; failed-startup/replacement-directory tests and existing foreign/unmarked/link refusal tests | configurable (path); safety-bound (marker tokens and identity/rollback invariant) |

Other retained changed-path literals: error text is diagnostic only; comparison zeroes and `None`/boolean sentinels enforce schema/reader contracts (protocol-bound), marker identity `root` is safety-bound, and regression timestamps, percentages, paths and example counts in tests are test-only. No new cost, quality, resource or deployment default remains in source. Unchanged operational values retain the earlier audit rows. Audit acceptance is blocked until tests run.

### Steps

1. Sweep: `startup_check` has one untyped decision branch; `codex_snapshot` has one mtime early exit; `newest_sessions` only bounds/orders candidates. Stored-key consumers are permission/argv builders, scratch/environment/preflight/startup helpers and CLI gates, turn, retirement and ledger; status also needs compatibility admission before process inspection.
   Invariant: only typed reader denial codes with successful control and host-existence evidence attest; every bounded candidate competes by row time; incompatible stored rows cause typed refusal before operational side effects, except retirement which skips unproved cleanup. Approved by PM in the implementation brief.
2. Implemented: typed-only `reader_argv` and platform interpreter selection; required configurable session bound and complete bounded scan; shape/type admission at stored-key entry points, retirement without unproved cleanup, and marker-write rollback bound to the created directory identity.
   Added tracked regressions and local-config guidance; no model, effort or deny path is silently rewritten. No changes under `src/` or `configs/`; original-round files outside this brief remain unchanged.
3. Verification: required slot acquisition failed before the environment assertion could execute. No pytest invocation or mutant was launched; no provider/GPU/live process was started.
   Ruff and mypy each ran once; the one format-check difference was applied verbatim without a repeat. Self-review covered correctness, typed failure paths, configuration, ownership/cleanup, both platform branches, scope and docs; executable evidence remains absent.

### Checks, tests and mutants

- Interpreter: `Get-Command python` = project `.tmp/codex-python/python.exe`; `python -B -m pip --version` = pip 25.0.1 in canonical `.venv/Lib/site-packages` (Python 3.12). The canonical `.venv/Scripts/python.exe ... test_slot.py --help` cannot create its base-Python process. No interpreter/package substitution or install.
- Environment/slot command: `python -B .tmp/codex-fix2/run_checks.py env`, which launches the absolute canonical `test_slot.py -- <project-copy-python> -B <task>/origin.py`. Exit 1: `PermissionError: [Errno 13] Permission denied: 'D:\\Project_github\\Enhance_Diffusion_model_pipeline\\.tmp\\pm-state\\test-slots\\slot-0.lock'`. No retry or alternate limiter. Import-origin assertion: `not_run` because the child never started.
- Planned test environment (not exercised): source first in `PYTHONPATH`, followed by canonical venv packages needed by the supplied interpreter copy; `pytest -o pythonpath=<worktree>/src`; no user site/bytecode; owned task-local temp/cache/basetemp paths; `ANTHROPIC_BASE_URL` removed. The driver records owned PIDs and enforces a 225 s foreground bound with tree cleanup, but no pytest path reached it.
- `python -B .tmp/codex-fix2/run_checks.py lint`: runs `python -B -m ruff check` on the three changed runtime modules and the test file once: `All checks passed!`; `python -B -m mypy` on those three runtime modules once: `Success: no issues found in 3 source files` (unused-config-section note only). These precede the final two test-only additions, a comment edit and the exact format correction; no repeat was made.
- Exact `python -B -m ruff format --check` output on the same four files (once):

```text
unformatted: File would be reformatted
    --> tools\agent-workflow\cli_worker.py:1863:72
     |
1862 |                         if problem
     -                         else "\n".join(f"deleted {p}" for p in deleted) or "no Codex session file found"
1863 +                         else "\n".join(f"deleted {p}" for p in deleted)
1864 +                         or "no Codex session file found"
1865 |                     )
     |

1 file would be reformatted, 3 files already formatted
```

That exact line-wrap fix is applied; final format check is `not_run` (once-only instruction). Initial formatting used scratch copies under `.tmp/codex-fix2/format` and applied their diffs with Edit, never a tracked-file shell write.

- **Required tests: all `not_run`, shared slot lock denied (0 of 6 pytest calls used).** Workflow files: `test_cli_worker_codex`, `test_cli_worker`, `test_cli_worker_identity`, plus every other importer: `test_cli_worker_live`, `test_guard_settings`, `test_tool_guard`, `test_ctx_nudge`, `test_clean_checkout`, `test_brief_lint`, `test_process_guard`, `test_pm_invariants`, `test_precompact_snapshot`, `test_pm_supervisor`, `test_hook_robustness`. Application files under `tests/unit/`: `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`, `test_vlm_provider_neutral`; source-origin test also unrun. Extra `configs/` sweeps: not applicable, no profile under that directory changed. Live Windows/POSIX sandbox, real Codex, network, GPU, quality/latency and paid calls: `not_run`, prohibited by scope.
- New regressions are the `test_posix_without_a_copy_*`, `test_missing_typed_reader_*`, `test_windows_typed_reader_*`, `test_stale_codex_fields_*`, `test_a_non_object_resolved_block_*`, `test_turn_completion_*`, `test_incomplete_resolved_rows_*`, `test_backend_sibling_entrypoints_*`, `test_failed_scratch_marker_write_*`, `test_failed_startup_check_*`, `test_failed_marker_rollback_*`, `test_restored_or_coarse_mtime_*`, `test_session_file_limit_*`, `test_snapshot_refuses_*` functions plus required-key/type cases in the existing configuration-refusal table. F5 contains B mtime 120/row 100 expired, A mtime 90/row 110 active 40%, and a tied/coarse-mtime sibling.

| Changed-line mutant proposed for a scratch copy | Focused tracked regression | Result |
|---|---|---|
| M1: accept any code 1..125 instead of the two typed denial codes | `test_posix_without_a_copy_refuses_untyped_failures_after_a_good_control` | `not_run`: limiter blocked; not created or claimed killed |
| M2: restore the mtime-based break inside the bounded scan | `test_restored_or_coarse_mtime_cannot_hide_the_newest_active_row` | `not_run`: same blocker |
| M3: omit `scratch_root` from the resolved text-key contract | `test_stale_codex_fields_refuse_before_side_effects_and_retire_still_works` (missing scratch_root) | `not_run`: same blocker |

No earlier mutants replayed. Baseline and mutant execution must wait for a PM session able to use the shared limiter; do not infer regression or mutation adequacy from this source review.

### Result and self-review

| Finding | Implementation | Evidence / limit |
|---|---|---|
| F2 P1 | `codex_backend.py:872,891,977`: typed reader required, shell-reader branch removed, only reader denial codes count | Source-verified; regressions tracked but unrun |
| F5 P2 | `usage_snapshot.py:146-168`: all configured bounded candidates compared; row time wins independently of mtime | Exact counterexample tracked; unrun |
| Stale row | `codex_backend.py:482`; `cli_worker.py:1183,1333,1419,1486,1843,1934,2068,2100`: typed refusal before effects; retirement skips unproved cleanup | Missing/wrong types across every stored key, sibling entry points and post-turn reload covered in tracked tests; unrun |
| Failed-start scratch | `codex_backend.py:770-825`: failed marker writes roll back only the newly created directory with matching identity | Root/worker marker failure, next-start retry and foreign replacement regressions tracked; unrun |

Configuration rows have no known missing implementation or hidden default; their test gate remains open. Static review found no remaining instance of the three reported trust gaps. This is source/static evidence, not test acceptance or quality/performance qualification.

Git: base/HEAD remains `442b50c8`; only the six authorized workflow files plus this task file are modified. No staging, commit, push or other Git write. `git diff --check -- tools tasks` is the final whitespace check. Cleanup was rejected by execution policy in the Step 0 turn; per the PM's no-retry instruction, all owned `.tmp/codex-fix2/` remains (recall DB, driver, scratch formatting copies and small check logs). No processes remain; reclaimed space: 0.

### Handoff

- **Current status:** all requested code fixes implemented; test/mutation acceptance blocked by the shared test-slot permission denial. No claim of passing tests.
- **What was already done:** sibling sweep, typed reader, configurable bound, stale-row admission/retirement, ownership-bound failure rollback, tracked regressions, docs and one Ruff/mypy/format pass; exact commands and limitations above.
- **What the next agent must do:** PM adds `usage.session_file_limit: 8` to local JSON configs, runs the named tests and 3-6 changed-line mutants through the shared limiter within the six-call/time cap, reviews the diff, and performs permitted scratch cleanup/integration. PM owns Git actions.
- **What must not be repeated:** no retry of the denied lock or cleanup from this worker; no earlier-round mutants, broad suite, live Codex, secret/auth/run reads, silent profile substitution, extra Ruff/mypy runs on the same bytes, Git writes or PM-owned file edits.

### Finish continuation: Step 0 (new brief; R-261)

- **Goal / done check:** eliminate the Windows console-interrupt class, add validated write grants for the shared limiter, and execute the outstanding scoped checks and changed-line mutants with exact results. **Trivial:** no. PM explicitly approved this continuation; implementation and six direct pytest calls are complete below.
- **Scope:** existing round-2 files, `tools/agent-workflow/test_slot.py` and `tests/test_cli_worker_live.py` for the explicitly named sibling sites; a focused limiter test may be added if no existing test owns that contract. No PM-owned files, local configs or Git writes. Preserve earlier round-2 fixes.
- **Run limit:** this brief explicitly waives the limiter requirement for this continuation: direct `python -m pytest`, one foreground call at a time, `-n 2`, each below four minutes, six pytest calls total including mutant calls. No live Codex, private files, network, GPU, installs or paid calls. Existing denied cleanup/lock operations are not retried.

1. **Unknowns and failure modes:**
   - Source-confirmed hazard: `test_cli_worker_codex.py:805,831,843,856` mutates `cb.sys.platform`, which is the process-global imported `sys` module; `cli_worker.pid_alive` branches on that same attribute and can reach real `os.kill(pid, 0)` on Windows. The native console interruption and rc `0xC000013A` are PM live evidence, reproduced 3/3; no unsafe reproduction is needed here.
   - `test_cli_worker_live.py:716,777` also mutates global platform state, although its kill calls are doubled. Audit both process-check production sites (`cli_worker.py:524`, `test_slot.py:42`) and replace mutable-global host detection without changing normal Claude-worker behavior.
   - Write grants could escape the project through absolute paths, traversal or links, or overlap a denied file/directory in either ancestor direction. Validate lexical overlap before touching protected paths, then resolved containment/overlap; never open a private file to validate a grant. New resolved-row fields must join stale-row validation, not receive silent defaults.
   - Broad importer/digest sets must fit the six-call/time cap alongside three proposed mutants. Existing unrelated/environment failures must be reported rather than retried away. Source-origin assertion, local temp paths and isolated process ownership remain required.
2. **Questions (ranked; proposed answers):**
   1. Approve this continuation plan? Answered: PM approved it explicitly and instructed implementation to the end. The direct-pytest waiver overrides footer item 10 only for this continuation; the PM updates local configs.
3. **Plan / finish checks:**
   1. Add a module-local reader-platform seam and remove global `sys.platform`/`os.name` patches from the named tests. Use native Windows detection independent of those mutable names for both production signal-zero sites; keep POSIX process simulations behind explicit doubles. Add a regression that raises immediately if the platform-test path calls `os.kill`, so failure cannot signal a console.
   2. Add required `runtime.extra_write_paths` (tracked `[]`), resolve root-relative entries, refuse outside-root and denied-path overlap in both directions before admission, persist validated grants and emit `"write"` entries in the existing inline filesystem table. Cover non-default limiter-folder grants, missing key, traversal/absolute/outside-link paths, direct/ancestor/descendant denies, and link aliases with owned fixtures.
   3. Update README/local-config guidance, factory/row fixtures, research/audit rows and this continuation's two-line step entries. Run the prescribed importer/config/evidence/depth/digest sets in at most three normal calls, reserving three calls for the existing M1-M3 scratch mutants; include delta mutants only if they fit the same six-call cap without weakening coverage. Every call is foreground, `-n 2`, bounded below four minutes, with explicit source selection and task-local basetemp.
   4. Self-review once; run Ruff check, Ruff format check and mypy once after final code/test bytes. Record exact counts, intended mutant assertion failures, unrun checks, scoped Git status and remaining scratch. Do not repeat the console crash or denied cleanup.

#### Research evidence and Configuration impact (before runtime edits)

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Can the reader-platform test select the wrong real process API? | Current `codex_backend.py:872-889`, `cli_worker.py:497-531`, named Codex/live test sites; base `442b50c8` plus current round-2 delta | raw | Modules import the shared `sys` module; tests mutate its platform string, and the launcher selects its signal-zero branch from that mutable string. | source-verified |
| Is the zero-signal primitive appropriate on Windows? | Project Python 3.12 copy `Lib/subprocess.py:1660-1663`; PM's 3/3 console interruption report | raw / PM report | Windows subprocess code deliberately routes console control events through `os.kill`; PM observed the unsafe zero-signal path. Avoid all real zero-signal probes on Windows. | source-verified / experiment (PM) |
| How are writes currently granted? | `codex_backend.py:393-468,538-544`, current tree | raw | Resolved rows persist deny entries only; the inline filesystem table has workspace access and denied paths, no configurable extra write grants. | source-verified |

`runtime.extra_write_paths` is a new required list of root-relative paths; committed value `[]`, PM-local example `[".tmp/pm-state/test-slots"]`. Validation must resolve links, preserve root containment and refuse equality/ancestor/descendant overlap with every deny. Store resolved grants without rebuilding an existing worker from a changed profile. Platform selection is a test seam/native invariant, not a new user setting. No model, effort, device, inference, timeout or concurrency choice changes.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Extra write grants | `runtime.extra_write_paths`; persisted `write` and `project_root` | Required list; relative paths; normalized/resolved containment and no overlap with any deny; aliases/streams refused; changed stored targets refused | Tracked `[]`; PM-local limiter folder example above | Passed N1: `test_extra_write_paths_grant_only_the_configured_limiter_folder`, automatic missing-runtime-key cases, `test_extra_write_paths_reject_wrong_types_and_non_relative_paths`, `test_extra_write_paths_refuse_every_denied_overlap_direction`, `test_extra_write_paths_refuse_link_escapes_and_denied_aliases`, `test_stored_write_grants_are_rechecked_after_a_path_becomes_a_link`, auth-parent refusal and Hypothesis descendant invariant. Passed N2: private-deny-leaf case-fold/no-resolution regression | configurable (path values); artifact-bound (`project_root` identity) |
| Filesystem access token / argv authority | Existing inline permission table and `check_argv`/`check_override` allowlist | Only the validated grant list permits `"write"`; unknown write overrides still refused; all deny entries retained | Same Codex profile | Passed N1 non-default grant test parses exec and sandbox TOML and refuses an unrelated write override; existing argv grammar/property tests passed | protocol-bound (`write` token, TOML/argv); safety-bound (empty default grant allowlist) |
| Windows process API selection | Native host identity, independent of mutable platform strings | `NATIVE_WINDOWS = hasattr(sys, "getwindowsversion")`; `READER_PLATFORM` affects reader/preflight selection only | No deployment setting | Passed N1: `test_simulated_posix_reader_never_reaches_os_kill_on_windows`, `test_native_windows_process_checks_ignore_module_local_platform_strings`, labelled POSIX signal-zero double. Passed N2: corrected POSIX lock owner/boot double | safety-bound |

Source shape literals `write`/`project_root` are protocol-bound field names; `.secrets`/`auth.json`, overlap rules and Windows path-alias/stream refusal are safety-bound. The new committed empty list is an explicit configurable value, not a source deployment default. Diagnostic strings are never authorization evidence. Unchanged model/effort/timeout/resource values retain the earlier audit.

#### Continuation steps

1. Confirmed and fixed the shared-platform class: `READER_PLATFORM` is local to the backend; real process liveness uses `NATIVE_WINDOWS`, derived from a Windows builtin. The six named tests use narrow seams/local proxies or process doubles; no shared platform string changes.
   Added traps for `os.kill` on the simulated-reader and both native-Windows process-check paths. PM approved this continuation; the direct-pytest waiver supersedes the earlier limiter blocker for these checks.
2. Implemented required `runtime.extra_write_paths`, persisted `write`/`project_root`, root/link/deny overlap validation, and matching argv-grammar authority. Missing resolved keys stay incompatible, never silently filled.
   Added non-default limiter-folder, missing/type/path/overlap/link/property regressions and local-config guidance. New safety literals are native-host identity and path ambiguity/overlap rules; `write` is the Codex permission wire token, not a material default.
3. Executed six sequential foreground pytest commands under the explicit waiver, all `-n 2`, each below four minutes. All three original mutants were killed by their intended tracked regressions; no console interruption occurred.
   Corrected the lock test's owner/boot double after its first failure and proved it in N2. The copied harness caused long-path Git fixture errors and an empty tracked-profile set; N3 used the actual worktree and exercised the four profile/digest suites. Other failures and limitations are preserved below, not retried away.
4. Self-reviewed the full delta for platform isolation, permission authority, stale-row handling, failure paths, configuration, lifecycle and docs. Final Ruff check, format check and mypy each ran once and passed.
   No live Codex/provider/GPU/network operation, install, user config edit or project Git write. Existing cleanup denial was not retried; retained verification paths are listed below.

#### Continuation checks and exact results (supersedes earlier `not_run` execution entries)

Driver: `.tmp/codex-fix2/finish_checks.py`; each pytest child uses the project Python copy with `-B -X faulthandler -m pytest -q -n 2 -o pythonpath=<tested src> --basetemp=<tested root>/.tmp/f2/<label>`. One child at a time, a 225 s bound, recorded owned PID and return code; no delayed faulthandler timers. `ANTHROPIC_BASE_URL` is removed; no user site/bytecode; all temp/cache paths are project-local. Source first in `PYTHONPATH`, canonical venv packages second (the supplied copy needs them). Parent import-origin assertions passed before every call; N1 also passed `test_b3_best_effort::test_source_origin`.

Normal and mutant invocation: `python -B .tmp/codex-fix2/finish_checks.py <label>`. The driver expands the following exact selections; these are six pytest calls total, not a full suite. N1/N2 and mutants use a 3,775-file tracked-only copied tree under `.tmp/codex-fix2/finish/tree`; the six changed Python files are hash-bound in `finish/source-manifest.json`. No `.git`, `.secrets` or `runs` is copied. N3 runs in the actual worktree so Git-backed profile enumeration uses the correct index. Code/test deltas after N1 were the corrected lock double, import ordering and private-deny-leaf case-fold handling; N2 covered those and the unmutated M1-M3 targets before mutations. Each mutant restores the exact original scratch bytes in `finally`.

| Call | Selection | Exact result / elapsed | Evidence |
|---|---|---|---|
| N1 | Source-origin test; workflow `test_cli_worker_codex`, `test_cli_worker`, `test_cli_worker_identity`, `test_cli_worker_live`, `test_guard_settings`, `test_tool_guard`, `test_ctx_nudge`, `test_clean_checkout`, `test_brief_lint`, `test_process_guard`, `test_pm_invariants`, `test_precompact_snapshot`, `test_pm_supervisor`, `test_hook_robustness` | **1629 passed, 8 failed, 32 errors**, 144.55 s; exit 1 | `.tmp/codex-fix2/finish/N1.log` |
| N2 | `tests/unit/test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_object_fit_config.py`; corrected POSIX lock test; private-deny-leaf regression; unmutated M1 target (4 cases), M2 target (2), stale-field target (36) | **357 passed, 4 failed, 1 skipped**, 1 warning, 187.50 s; exit 1 | `finish/N2.log` |
| N3 | Actual-worktree `tests/unit/test_object_fit_config.py`, `test_call_limit_null.py`, `test_auto_reference_off_golden.py`, `test_vlm_provider_neutral.py` | **844 passed, 23 failed**, 2 warnings, 104.78 s; exit 1 | `finish/N3.log` |
| M1 | Changed `conclusive` to accept any code 1..125; focused `test_posix_without_a_copy_refuses_untyped_failures_after_a_good_control` | **3 failed, 1 passed**, 3.18 s; killed: `DID NOT RAISE SystemExit` for 1, 3 and 74 | `finish/M1.log` |
| M2 | Restored the mtime-based early break; focused `test_restored_or_coarse_mtime_cannot_hide_the_newest_active_row` | **1 failed, 1 passed**, 1.74 s; killed: `assert 100.0 == 110` | `finish/M2.log` |
| M3 | Removed `scratch_root` from the changed resolved text-key contract; focused missing-scratch_root stale-field case | **1 failed**, 1.91 s; killed: `KeyError: 'scratch_root'` instead of typed refusal | `finish/M3.log` |

Normal-call aggregate: **2830 passed, 35 failed, 32 errors, 1 skipped** (includes the two failures subsequently resolved below; no all-green claim). Mutants: **3/3 killed**, only changed lines mutated on the scratch copy. Optional extra delta mutants: `not_run`, six-call cap exhausted; earlier unrelated mutants were not replayed. No crash, `KeyboardInterrupt` or rc `0xC000013A` occurred in these six calls.

Failure inventory and disposition:

- **Resolved during this continuation:** N1 `test_a_posix_lock_of_a_live_owner_survives_even_when_rename_would_succeed` initially doubled `pid_alive`, but `lock_owner_holds` actually needs `process_start`/`boot_time`; corrected to labelled owner/boot doubles and passed in N2. N2 `test_the_profile_set_under_test_is_not_empty` and its one empty-parameter skip were caused by Git-backed enumeration from an untracked copied subtree; the complete object-fit suite ran in the actual worktree in N3 with no object-fit failures.
- **32 N1 setup errors:** every error is the fixture's local Git push failing with `Filename too long` under the copied-tree basetemp. This is a verification-harness path choice, not proof of a production defect. Shorter `.tmp/f2` basetemps were used afterwards; the 32 setups were not replayed under the six-call cap.
- **Three N1 lifecycle failures:** `test_cli_worker_identity::test_the_same_pid_and_creation_time_is_ours_within_the_tolerance`, `test_cli_worker_live::test_kill_tree_ends_only_the_given_process` timed out waiting after the existing Windows `taskkill` path; `test_cli_worker_codex::test_timeout_stops_the_whole_process_tree` still saw its recorded 120 s dummy descendant alive. Normal Win32 termination logic was unchanged by this continuation. These are failed managed-sandbox lifecycle evidence, not a claimed proven permission diagnosis or a pass; no retry. Popen fixture teardown owns the first two children. Final read-only `Get-Process -Id 8668` found the recorded 120 s descendant absent; no signal/kill was sent by that check.
- **Other four unresolved N1 failures:** `test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes` (missing result warning; already recorded as timing-sensitive in round 1), `test_real_busy_worker_without_supervisor_end_to_end` (empty stdout, JSON decode failure), `test_process_listing_finds_a_real_child_by_its_command_line` (no host process list), and `test_hook_robustness::test_note_saved_with_a_bom_still_injects_its_first_section` (the real sibling name `r3-fold-relation` contains `old`, as recorded in round 1). No out-of-scope fix or attribution to an unchanged base test without evidence.
- **25 SQLite setup refusals:** N2 `test_stored_review_bundle_with_audit_receipt_depth[claude|gemini]` plus all 23 N3 failures in `test_call_limit_null` report `SqliteSetupError: selected pysqlite3 is outside the active project environment`. The canonical venv package location is outside the supplied interpreter copy's `sys.prefix`. No prefix spoofing, SQLite validator bypass or dependency install was used. Full N3 failure names are in its cited log.
- **One N2 child-import failure:** `test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one`: the control import returned `import_error`; its `source_environment()` sets child `PYTHONPATH` to source only, losing the canonical package directory needed by this interpreter copy. This does not qualify import/evidence scope correctness on a working canonical venv. No weakening of the test.
- App warnings are the existing Starlette/AnyIO deprecation. Extra `rg -l "configs/" tests` sweeps are not applicable: no profile under `configs/` changed. Live Codex grant enforcement, POSIX-host execution, provider/network calls, GPU, quality and latency remain `not_run` (outside authorization).

Static commands: `python -B .tmp/codex-fix2/finish_checks.py lint` expands `python -B -m ruff check` and `python -B -m ruff format --check` over `codex_backend.py`, `cli_worker.py`, `usage_snapshot.py`, `test_slot.py`, `tests/test_cli_worker_codex.py`, `tests/test_cli_worker_live.py`, and `python -B -m mypy` over the four runtime files. Each ran once on final code/test bytes. Exact outputs:

```text
All checks passed!
6 files already formatted
pyproject.toml: note: unused section(s): module = ['defusedxml.*', 'surya.*', 'transformers', 'yaml']
Success: no issues found in 4 source files
```

#### Continuation result / next-agent setup

- Console-interrupt class fixed at `codex_backend.py:26,945`, `cli_worker.py:40,501`, `test_slot.py:20,32`; native signal traps passed on Windows. Shared global platform mutation is absent from the named test paths; POSIX process simulations are explicit doubles. Real Claude-worker host selection remains the native Windows path.
- Write-grant class fixed at `codex_backend.py:405-452,517-518,614-624,663-708`; required key is **`runtime.extra_write_paths`**, tracked `[]`. PM-local value for the limiter: **`[".tmp/pm-state/test-slots"]`**. Keep the earlier required **`usage.session_file_limit: 8`**. PM alone edits `.tmp/pm-state/codex.local*.json`; no local config was read or edited. Existing rows lacking `write`/`project_root` must retire/restart, not migrate silently.
- F2/F5/stale-row fixes remain implemented and have targeted passing baseline tests plus the three killing mutants. Broad acceptance remains open because the normal runs above are not all green. Required follow-up needs a usable canonical venv (including child imports and SQLite prefix), host termination/process-list support, and shorter Git-fixture paths; these environment boundaries were not altered in production code.
- Scratch retained: previously denied `.tmp/codex-fix2/` (including copied baseline and small cited logs) was not retried. New harness cache/basetemp `.tmp/f2/` also remains: its generic root was not ownership-marked before creation, so it is not blindly deleted. Future harnesses must bind a unique owned task root before writing. Reclaimed space: 0. No project Git writes; nine intended files modified, nothing staged. The final whitespace check uses `git diff --check -- tools tasks`.
- Final integrity: all six changed Python-file SHA-256 values match the frozen manifest in both the worktree and the restored scratch tree; no mutant remains applied. All recorded runners completed, the recorded dummy descendant is absent, and no owned process remains. Final `git diff --check -- tools tasks` passed.

#### Continuation handoff

- **Current status:** requested code/configuration changes complete; six direct checks executed without console interruption; all three required mutants killed. Broader verification is failed/limited as recorded, not accepted as all passing.
- **What was already done:** narrow platform seam and native guards, write grants/deny preservation/argv authority, tracked regressions and property test, corrected owner/boot double, exact check/mutant evidence and final passing Ruff/format/mypy; no staging.
- **What the next agent must do:** PM adds the two named local config keys, retires/restarts stale rows, reviews the diff and remaining failed/errored checks, arranges usable host/venv verification and safe retained-temp cleanup, then owns integration/Git actions.
- **What must not be repeated:** no extra pytest beyond this brief's six-call cap, global platform mutation around real process code, unsafe interrupt reproduction, SQLite-prefix spoofing, denied limiter/cleanup retry, private-file access, project Git writes or provider/GPU calls.
