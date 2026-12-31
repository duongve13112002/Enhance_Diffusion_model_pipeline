> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 task: worker CLIs use the user-installed latest version and default home (decision 647, 648)

Branch `r3-cli-homes` (base r3-audit-int 78884e18), worktree `.tmp/worktrees/r3-lang-model`.

User's words (2026-11-22): "Còn về codex dung như 2 project kia kể cả antigravity và claude code nha tại để dùng version mới nhất của chúng cho ổn định ý" (647); "Ok nha miễn sao antigravity dùng version mới nhất là dc nha" (648: Antigravity keeps the agy-runner account).

Deadline: Mon 2026-11-23 18:00 (build + review).

## Step 0

R-IDs: R-261. Evidence: code inspection only (no CLI was launched, nothing under `~/.codex`, `~/.gemini`, `~/.claude`, `C:\Users\agy-runner\` was read). Decision 614 is not in this worktree's `tasks/DECISIONS_INDEX.md`; its text below is taken from the brief.

### (a) Inventory: how each CLI is launched today (code only)

| Aspect | Codex | Claude Code | Antigravity (agy) |
|---|---|---|---|
| Executable resolution | `runtime.codex_command`: one path, no list/flag/shim (`codex_backend.py:236-249`, `:296`); committed value is a placeholder refused at load (`codex_profiles.json:4`); `preflight` = `is_file` or `shutil.which` (`codex_backend.py:1071-1077`); stored in the worker row (`:589`) | Bare `"claude"` in `build_command` (`cli_worker.py:921-922`), resolved by the OS at `Popen` (`:1261`); no config key, no check that it exists | Worker jobs: `$PSScriptRoot\agy.exe`, a copy in `C:\Tools\agy` (`scripts/agy-runner/agy-job.ps1:59`, `setup.ps1:26`) copied from `%LOCALAPPDATA%\agy\bin\agy.exe` (`setup.ps1:25`, `update.ps1:18`); PM review: `(Get-Command agy).Source` on the operator's PATH (`gemini-review.ps1:35,42`); usage: `usage.antigravity_command`, `null` committed (`codex_profiles.json:37`, `codex_backend.py:259-268`) |
| Version check / pin | Exact pin `runtime.tested_codex_version` x.y.z (`codex_backend.py:293-295`, `codex_profiles.json:15`); `check_version` runs `codex --version` and demands `codex-cli <pin>` (`codex_hooks.py:332-352`) at start and every send (`cli_worker.py:2077-2087`); the pin is also a hook-probe contract (`codex_hook_probe.py:202`, help text `codex_hooks.py:336`) | None (docs only: 2.1.296 measured, `CLAUDE_CLI_SUBAGENTS.md:4`) | None. `update.ps1:44` runs `agy update` on the operator install, copies to `C:\Tools\agy`, and compares SHA-256 of global and local copy (`update.ps1:25-72`); nothing is recorded per job |
| Binary hash / trust | No hash of `codex.exe`. Only hook code/config/state must not be worker-writable (`codex_hooks.py:155`) | None | Local copy ACL: admins write, operator and `agy-runner` read+execute (`update.ps1:55-63`); global-vs-local hash equality at update time only |
| Home / config dir | `runtime.codex_home`: `null` or any path (`codex_backend.py:275-277`, `:334`); `null` = ambient `CODEX_HOME` else `~/.codex` (`:423-429`); exported only when not null (`:591`, `:1050-1051`); ambient `CODEX_HOME` is in `ENV_ALLOWLIST` (`:97`). Committed value is already `null` (`codex_profiles.json:5`); the project-contained `.codex-home` lives in local copies and test fixtures (`tests/test_cli_worker_codex.py:123`). The derived home also feeds the `auth.json` deny (`:578`, `:1117`), hook policy `home` (`codex_hooks.py:323`), session find/purge (`:1278-1317`), image receipts (`codex_hooks.py:388`) and `usage_snapshot.py:316-323` | No `CLAUDE_CONFIG_DIR` set or read: the CLI's own `~/.claude`; `child_env` strips only `ANTHROPIC*` (`cli_worker.py:879-898`); `CLAUDE_PROJECTS = ~/.claude/projects` is read for transcripts (`:48`, `:1076`) | `agy-job.ps1:39-49` writes `settings.json` under `$env:USERPROFILE\.gemini\antigravity-cli` of the account the task runs as (agy-runner's own profile) |
| Account | Operator's Windows account; Windows sandbox `elevated` (`codex_profiles.json:6`) | Operator's account | Scheduled task as `agy-runner` (`setup.ps1:22,112`, `invoke-job.ps1:53`); `gemini-review.ps1` runs as the operator |
| Sandbox / permission flags | `-c default_permissions`, `permissions.<p>.extends/filesystem`, `windows.sandbox`, `-P` on an allowlist (`codex_backend.py:733-744`, `:767-769`); `sandbox_mode`, `service_tier`, `dangerously*` keys refused (`:118-122`, `:203`) | `--permission-mode dontAsk`, `--tools`, `--disallowedTools` (`cli_worker.py:928-943`); no bypass flag | `agy -p ... --model --output-format json --print-timeout` (`agy-job.ps1:51-59`); agy permission rules written by the wrapper (`:36-49`); real boundary is the Windows account |

Finding: for Codex the default home is already the committed value. What blocks the "latest" intent is the exact version pin (every start and send refuses a newer `codex`), the missing explicit `default` value (`null` is ambiguous: ambient `CODEX_HOME` leaks in), and the lack of any recorded binary identity. Claude already runs the PATH-installed CLI in its default home but has no configuration, version or hash record. agy already updates to the latest on demand but records nothing per job.

### (b) Plan, per CLI and shared

Shared: new `tools/agent-workflow/cli_binary.py`: `resolve(command, version_policy)` finds the user-installed CLI (absolute path as given, or a bare name through `shutil.which`; no shim; never a fallback to another binary), runs `<cli> --version` once with the check timeout, and returns `{path, version, sha256}`. `verify_recorded(record)` re-hashes at each turn. Both are recorded in the worker record. Trust (decision 614): refuse a binary inside the worker's cwd or any write grant, and hash it at start; a hash pin that blocks the latest version is replaced by record-at-start plus verify-per-turn, not dropped.

| CLI | Change | Config keys (all required, no source default) |
|---|---|---|
| Codex | `codex_home` becomes `"default"` or a path; `null` is refused. `default`: `CODEX_HOME` is not exported and the ambient one is stripped from the child env, the launcher derives `~/.codex` as a path only (auth deny, sessions, usage) and never reads it. `tested_codex_version` becomes `codex_version`: `"installed"` or an exact x.y.z (exact keeps today's behaviour). `codex_command` may be an absolute path or bare `codex`. Record `resolved_command`, `resolved_version`, `binary_sha256` in `cx` (stored-row check updated, stale rows refused), verify per turn | `runtime.codex_home`, `runtime.codex_version`, `runtime.codex_command`, `runtime.binary_change` (`refuse`: a changed hash after start refuses the next `send`) |
| Claude | New validated file `tools/agent-workflow/cli_runtime.json`, block `claude`; `build_command` takes the resolved path instead of the bare name; start records path, version, hash in the registry row and every ledger row; `home` `default` leaves `CLAUDE_CONFIG_DIR` unset and strips an ambient one, a path exports it | `claude.command`, `claude.version` (`installed` or exact), `claude.home` (`default` or path), `claude.binary_change` (`refuse` or `record`) |
| Antigravity | Account stays `agy-runner` (decision 648), validated as config. The job wrapper writes `<job>.agy-version.json` (sha256 and version of the executed `agy.exe`) beside the result and refuses when its hash differs from the recorded global hash of the last `update.ps1`; `update.ps1` records version and both hashes in `.tmp/agy-jobs/agy-install.json`; `gemini-review.ps1` resolves `agy` through the same block. `agy` home is the account's own profile: `default` only; an explicit path is refused as unsupported (no documented override) | `antigravity.command`, `antigravity.account` (`agy-runner`), `antigravity.version`, `antigravity.home` (`default`), `antigravity.binary_change`; `usage.antigravity_command` stays as is |

Tests (fake CLIs only, no live launch): per key a non-default override test and a refusal test (missing key, `null`, placeholder, wrong enum, explicit agy home); `codex_home: default` with an ambient `CODEX_HOME` (stripped, `~/.codex` auth deny present, nothing read); `installed` accepts a newer fake version and records it; exact still refuses a different one; hash change after start refused on `send` (Codex) and recorded (Claude); binary inside cwd refused; shim refused; missing binary refused with no fallback; committed profiles load. Existing tests updated: `test_cli_worker_codex.py`, `test_codex_hooks.py` (version tests), `fake_codex.py`; PowerShell side through `tests/agy_lib_driver.ps1` / `test_agy_lib.py`. Docs: README Codex section, `codex_home.example.toml`, `CLAUDE_CLI_SUBAGENTS.md`, `docs/note` entry. Mutants: 3-5 on the changed lines (home strip, hash compare, `null` refusal, version policy branch, binary-in-cwd check).

Class sweep result (what changes): `codex_backend.py` (validate_runtime, validate_codex_home, effective_home, child_env, resolve_worker, stored_codex_problem, preflight), `codex_hooks.py:332-352`, `cli_worker.py` (`build_command`, `child_env`, `claude_entry`, `codex_gates`), `usage_snapshot.py:316-323`, `codex_hook_probe.py:202`, `codex_profiles.json`, `scripts/agy-runner/{agy-job,update,invoke-job}.ps1`, `gemini-review.ps1`, the tests above. Docs naming `CODEX_HOME`: README, `codex_home.example.toml`.

### (c) Configuration impact

Affected: Codex home, Codex version policy, binary resolution for Codex, Claude Code and agy, binary-change policy, Claude home, agy account, agy home. Schema and source: `codex_profiles.json` `runtime` (extended and validated by `codex_backend.load_codex_config`) and new `cli_runtime.json` (validated by `cli_binary.py`); unknown keys, missing keys, placeholders and `null` refused. Today's values are written into the committed files: `codex_home: "default"`, `codex_version: "installed"`, `binary_change: "refuse"`; `claude.command: "claude"`, `claude.home: "default"`, `antigravity.account: "agy-runner"`, `antigravity.home: "default"`. No product (`src/`, `configs/`) setting changes. Literals to classify: `--version` argument and the `codex-cli ` output prefix (protocol-bound), the x.y.z regex (protocol-bound), `agy-runner` default (configurable, moves to the profile), `C:\Tools\agy` (configurable via `antigravity.command`).

### (d) Questions (ranked, each with a proposed answer)

1. **Binary changed after start** (Codex or Claude self-updates mid-worker): refuse the next `send` or record and continue? Proposal: `refuse` for Codex (thread resume and the hook table are version-bound), `record` for Claude and per agy job (each agy job is a fresh process), configurable per CLI.
2. **Codex hooks on an unprobed newer version:** `installed` skips the PM's `codex_hook_probe.py` gate. Today a missing receipt is detected only after the turn ran (permissions still enforced by `-c`). Proposal: accept latest, mark the worker row `hook_probe: not_probed` when the version differs from the last probed one, and keep the per-turn receipt refusal. Or require a probe record per version (that re-pins in disguise)?
3. **`codex_home: null`:** refuse it (the PM's local copies must say `"default"` or a path) and strip an ambient `CODEX_HOME` under `default`? Proposal: yes to both, so the home Codex uses always equals the home the launcher derives.
4. **agy version source:** is `agy --version` supported? Unknown (no launch allowed here). Proposal: use file version info plus SHA-256 with no launch; one read-only `agy --version` under the PM's approval later, only to confirm.
5. **Decision 614 reading:** "trust by write boundary + hash" taken as: binary not under the worker's cwd or write grants, hash recorded at start and verified per turn. OK for Claude and agy too, given their install dirs (`~/.local/bin`-style, `C:\Tools\agy`)? Also: Python validation of `cli_runtime.json` only, with PowerShell reading just `account` and `command` through a minimal required-key check; acceptable?

Status: Step 0 written; no code changed; waiting for the PM to read the plan.

## PM review of Step 0

Approved with these answers. Q1 yes: `binary_change` per CLI, committed `refuse` for Codex, `record` for Claude and agy. Q2 changed: no unprobed Codex version runs; when the resolved (version, binary SHA-256) has no passing hook-probe record, `start`/`send` refuses with `hook_probe_required <version>` naming the probe command; the record is evidence keyed by version + SHA-256, not a pin, and the probe run stays a PM step. Q3 yes (refuse `null`, strip ambient `CODEX_HOME` under `default`). Q4 yes (file version info + SHA-256, no launch). Q5 yes (reading of decision 614; PowerShell reads `account` and `command` with a required-key check). Part 1 = `cli_binary.py` + Codex; part 2 (Claude, agy, Gemini pre-mortem classes) follows.

## Build part 1

Plan: (1) new `cli_binary.py` (resolve, hash, version parse, refuse shim / inside cwd or write grants / missing, verify per turn, probe-record read and write); (2) Codex: keys `codex_home`/`codex_version`/`codex_command`/`binary_change`/`hook_probe_record`, worker-row `binary` record, stale-row refusal, gates replace `check_version`, `usage_snapshot.py`, `codex_hook_probe.py` writes the record, committed profile values; (3) tests `test_cli_binary.py` + updates to the two Codex suites, 3 mutants, ruff, mypy.

Changes (all under `tools/agent-workflow/`):
- New `cli_binary.py`: `resolve_command` (absolute path as given, bare name via PATH only, no shim, no fallback), `refuse_protected_location` (cwd and write grants), `parse_version` (exact `<prefix>x.y.z`), `identify` ({command, path, version, sha256}; runs only `<binary> --version`), `same_binary`, `recorded_binary_problem`, hook-probe record (`read_probe_records` refuses a damaged file, `probe_passed`, `add_probe_record` atomic, one entry per pair).
- `codex_backend.py`: runtime keys `codex_version` (`installed` | x.y.z), `binary_change` (`refuse`|`record`), `hook_probe_record` (file name inside `hooks.policy_dir`) replace `tested_codex_version`; `codex_home` is `"default"` or a path, `null` refused; `CODEX_HOME` removed from `ENV_ALLOWLIST` and refused in `env_allow`; `effective_home(configured, root)` no longer reads the environment; worker row gains `codex_version`, `binary_change`, `binary` (null until the start gate), `probe_record`, and `tested_codex_version` is an obsolete (stale) field; new `identify_installed`, `binary_gate` (pin check, binary-change policy, `hook_probe_required <version>` gate; on refusal the row is untouched), `require_resolved`.
- `codex_hooks.py`: `check_version` and `import subprocess` removed (replaced by `binary_gate`). `cli_worker.py`: `codex_gates` calls `binary_gate`, persists a `record`-accepted identity on `send`, `run_codex_turn` requires a resolved binary. `codex_hook_probe.py`: identifies the binary without the gate, writes the probe record only after every check passed, reports `codex_binary`. `usage_snapshot.py`: home from `runtime.codex_home` only. `codex_profiles.json`: `codex_command: "codex"`, `codex_home: "default"`, `codex_version: "installed"`, `binary_change: "refuse"`, `hook_probe_record: "probe-records.json"`.
- Tests: new `test_cli_binary.py` (43); `test_cli_worker_codex.py` (default home, ambient strip, explicit home, null/env_allow refusal, recorded identity, exact pin, probe gate accept/refuse/other version/other hash/damaged record, binary change refuse/record, record still needs a probe, inside-checkout, no PATH fallback, four new stale-row keys); `test_codex_hooks.py` (identify/pin/timeout, installed policy, key-required and per-key refusal tests); `test_codex_hook_probe.py` (record written only on a pass).

Commands (foreground, through `test_slot.py`, `-n 2`, basetemp under `.tmp/cli647/`): `test_cli_binary.py` 43 passed; `test_cli_worker_codex.py` 345 passed, 1 skipped (host cannot create symlinks); `test_codex_hooks.py` + `test_codex_hook_probe.py` 211 passed; after ruff formatting one rerun of those plus `test_cli_worker.py` and `test_cli_worker_identity.py`: 724 passed, 1 skipped. `test_cli_worker.py`, `test_cli_worker_identity.py`, `test_clean_checkout.py`, `test_guard_settings.py` pass; `test_standing_rules.py` has 1 failure unrelated to this change (`tasks/USER_STANDING_RULES.md` is 6631 characters, budget 6000; the file is the PM's and was not touched). `ruff check`: All checks passed; `ruff format --check`: "10 files already formatted"; `mypy` (pyproject config) on `cli_binary.py`, `codex_backend.py`, `codex_hooks.py`, `codex_hook_probe.py`, `usage_snapshot.py`, `cli_worker.py`: Success, no issues.

Mutants (scratch copy, `.tmp/cli647/mutate.py`, focused `-k` selection, all KILLED): M1 `CODEX_HOME` back in the env allowlist; M2 `same_binary` ignoring the hash; M3 probe record never consulted; M4 `null` home not refused by name.

Configuration audit (part 1):

| Value | Key | Validation | Committed | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|
| Codex home | `runtime.codex_home` | `default` or text path; `null` refused | `default` | `test_an_explicit_home_is_exported_even_with_an_ambient_one`, `test_default_home_*` | `test_null_home_and_codex_home_in_env_allow_are_refused` | configurable |
| Version policy | `runtime.codex_version` | `installed` or x.y.z | `installed` | `test_an_exact_codex_version_pin_is_an_override_...` | `test_codex_version_profile_refusal`, required-key test | configurable |
| Binary change | `runtime.binary_change` | `refuse`/`record` | `refuse` | `test_send_records_a_changed_binary_under_record_...` | `test_binary_change_profile_refusal`, required-key test | configurable |
| Probe record file | `runtime.hook_probe_record` | plain `*.json` name, lives in `hooks.policy_dir` | `probe-records.json` | `test_hook_probe_record_name_is_an_override_inside_the_policy_dir` | `test_hook_probe_record_profile_refusal`, required-key test | configurable |
| Executable | `runtime.codex_command` | one path or bare name, no shim; resolved PATH-only, outside cwd/write grants | `codex` | `test_start_records_the_installed_binary_...` | `test_a_codex_inside_the_worker_checkout_is_refused`, `test_a_bare_name_is_resolved_on_the_path_only_...`, shim tests in `test_cli_binary.py` | configurable |

Literals: `--version` and `codex-cli ` prefix, the x.y.z regex, shim suffixes, probe schema 1, `DEFAULT_HOME`/`INSTALLED_VERSION` spellings, the 1 MiB hash chunk: protocol-bound; the probe command text in the refusal message: protocol-bound. No `defect`.

not_run / remaining: no live Codex or `codex_hook_probe.py` run (PM step: the committed profile has no probe record, so every start refuses `hook_probe_required <version>` until the probe passes on the installed binary); README lines 110 and 128 still name `tested_codex_version` (docs are updated once at acceptance, workflow rule 113); `codex_home.example.toml` unchanged (its `<CODEX_HOME>` placeholder stays valid); Claude and agy parts, Gemini pre-mortem classes: part 2. Scratch removed except `.tmp/cli647/mutate.py`.

PM commit of part 1: 5ca79bc1.

## PM fold of the Gemini pre-mortem (cli-homes-pm-1, 2026-11-22)

Source: Gemini read-only pre-mortem (copy in this worktree: `.tmp/gemini-cli-homes-premortem.md`). Each accepted item becomes a tracked test named in the pre-mortem (or an equivalent name in the existing test files). This fold supersedes the Q1 answer above.

Accepted:
- 2.1 PATH hijack: a bare command resolves only into a directory listed in a per-CLI configured `install_dirs` (validated list, no source default, today's dirs in the committed profile); outside it = refuse. An absolute `command` must also lie in `install_dirs`.
- 2.2 shims: refuse `.cmd`, `.bat`, `.ps1`, `.vbs`, `.sh` and `#!` scripts; native executable only.
- 2.3 links: refuse any symlink or reparse point on every path component (lstat), for the binary and the home path.
- 2.5 write disjointness (decision 614): binary and its parent disjoint from cwd, project root, scratch, venv and every write grant, both directions.
- 2.6 Windows aliasing: compare only canonical paths (realpath + long-path form + casefold on Windows).
- 3.1 ambient home: under `default`, remove `CODEX_HOME` / `CLAUDE_CONFIG_DIR` from the child env and from `ENV_ALLOWLIST`.
- 3.2 home divergence: the child env's `USERPROFILE`/`HOME` must equal the value the launcher derived the default home from; mismatch = refuse. Live dry-run probe of the CLI's own home is `not_run` (no live launch), a residual.
- 3.3 credential drift: the tool sandbox denies the WHOLE derived CLI home (read and write), not only `auth.json`; first check that no hook, receipt or session path the worker tools need lives inside it, and report any.
- 4.2 version grammar: `--version` with stdin DEVNULL, exit 0, configured timeout, ANSI stripped, one anchored line; anything else = refuse.
- 4.3 hook probe: as built in part 1.
- 5.2 partial file: size and mtime stable before and after hashing, else refuse as unstable.
- 5.3 stale rows: rows missing `resolved_command`, `resolved_version`, `binary_sha256` or with `codex_home: null` refused on `send` (part 1 covers part of this; complete it for Claude rows).
- 6.1 containment on normalized Path objects only.
- 6.2 PowerShell parity: `agy-job.ps1` runs the same checks, preferably by calling `cli_binary.py validate` if the agy-runner account can run the project `.venv` Python (check from code only, report); otherwise embedded checks plus a parity test over the same refusal cases.
- 7.1 no fallback; 7.2 version-call timeout from config; 7.3 unreadable binary refused before any worker row is written.

Changed:
- 5.1 (binary changed between turns): plain `record` is dropped. `binary_change` values are `refuse` or `reverify`: `reverify` re-runs every check above on the new binary (location, links, shim, disjointness, stability, version grammar, and for Codex the hook-probe gate) and records it only if all pass; else refuse. Committed: Codex `refuse`, Claude and agy `reverify`. Reason: the user wants the latest version (auto-updates happen); trust is by location + checks (decision 614), not by one fixed hash.

Rejected:
- 2.4 DACL owned by SYSTEM/Administrators: contradicts decision 614 (user-installed CLIs in the user profile are trusted by write boundary + hash) and the no-admin rule. Residual TOCTOU: hash right before exec, per-turn verify; state the window here.
- 4.1 bounded semver envelope with MIN/NEXT_MAJOR source constants: a source cap on a version is a hardcoded choice (S23, S27) and blocks "latest" (647); compatibility evidence is the hook-probe gate plus per-turn receipt refusal.
- 7.2 "timeout <= 10 s" constant: the timeout is a validated config value.

Invariant (fail-closed allowlist): a CLI binary runs only if its canonical path is inside its configured `install_dirs`, is a native executable with no link component, is disjoint from every worker-writable path, was stable while hashed, prints a valid version, and (Codex) has a passing hook-probe record for that version and SHA-256; the child sees exactly the configured home and nothing ambient.

## Build part 2

Plan (5 lines): (1) `cli_binary.py` gains the fold checks (`install_dirs`, native-only, link-free components, canonical compare, disjointness both ways, size/mtime stability, strict one-line version grammar with DEVNULL stdin and configured timeout, `binary_change` `refuse`|`reverify`, home-env equality); Codex takes `runtime.install_dirs`, the whole-home deny and `reverify` (replaces `record`). (2) `tools/agent-workflow/cli_runtime.json` (validated in `cli_binary.py`), block `claude` (command, install_dirs, version, home, binary_change, check_timeout_seconds): `build_command` uses the resolved path; start stores `cli` + `binary` in the row and the identity in every ledger row; `send` re-verifies; stale rows refused; `home: default` strips `CLAUDE_CONFIG_DIR`. (3) block `antigravity` (command, install_dirs, account, version, home `default` only, binary_change): the runner account cannot be assumed to run the project Python (the wrapper is a standalone copy in `C:\Tools\agy`), so the checks are embedded in a new `scripts/agy-runner/agy-binary.ps1` (copied beside `agy-job.ps1`), fed by `invoke-job.ps1` through `job.json`, recorded by `update.ps1` in `.tmp/agy-jobs/agy-install.json` and per job in `<job>.agy-version.json`; a parity test runs the same refusal cases through Python and PowerShell. (4) Tests per accepted fold item, override + refusal per new key, stale Claude rows, 5 mutants. (5) Docs at the end: README, `CLAUDE_CLI_SUBAGENTS.md`, `codex_home.example.toml`, one `docs/note` entry + index.

Progress log (written at the context nudge, ~60 tool calls used):
- DONE code: `cli_binary.py` rewritten (install_dirs, links, shim+`#!`, canonical/casefold/8.3, disjoint both ways, stable hash, one-line ANSI-stripped version, `reverify`, home-env equality, `verify_recorded`, `validate_block`/`load_runtime`); `codex_backend.py` (`install_dirs` key, whole-home deny `refuse_home_unsafe`, home divergence in `child_env`, protected set = cwd+root+scratch+venv+grants, startup check on home); `cli_worker.py` Claude (`claude_runtime/env/identify/start_gate/send_gate`, `stored_claude_problem`, `build_command` uses `worker["binary"]["path"]`, `run_turn` verifies hash at launch, ledger `binary`, explicit-home purge); `cli_runtime.json` (claude + antigravity blocks); `codex_profiles.json` `install_dirs` (`~/AppData/Roaming/npm` = parent of the npm shim found by `Get-Command`, host-measured, PM to confirm).
- DONE tests edited: `test_cli_binary.py` helper, `test_cli_worker.py` WORKER, `test_cli_worker_codex.py` (install_dirs, link seam `seam_links`, whole-home deny, `fake_profile`, reverify names), `test_codex_hooks.py` key list.
- TODO: run suites + fix; new tests (`test_cli_binary_checks.py`: fold items; Claude gate tests; runtime block override+refusal); agy PowerShell (`agy-binary.ps1`, `agy-job.ps1`, `invoke-job.ps1`, `update.ps1`, `setup.ps1` copy, `gemini-review.ps1`) + parity test; mutants (5); docs (README lines naming `tested_codex_version`, CLAUDE_CLI_SUBAGENTS.md, codex_home.example.toml, docs/note + index); ruff once, mypy once; scratch cleanup `.tmp/cli647b`.
- Decisions: agy checks embedded in PowerShell (runner account cannot be assumed to run the project Python; wrapper is a standalone copy); `usage.antigravity_command` (null committed, read-only usage query) keeps its validation and is not routed through `identify` (stated reason, residual). Claude tool boundary is guard hooks, no filesystem-deny profile: the whole-home deny applies to Codex only (residual).

### Result of build part 2 (final)

**Changes.**
- `cli_binary.py`: all accepted fold items (install_dirs, native-only, link-free, disjoint both ways, canonical compare, stability, strict version grammar with configured timeout and DEVNULL, `refuse|reverify`, home equality, `verify_recorded`, validated `claude`/`antigravity` blocks).
- `codex_backend.py` + `codex_profiles.json`: `install_dirs`, whole-home deny, home refusal when it holds a needed path, divergence check. Committed Codex `refuse`.
- `cli_runtime.json` (new): `claude` (reverify) and `antigravity` (reverify, `agy-runner`, home `default`). `cli_worker.py`: Claude identify/pin/gate at start and every send, `build_command` runs the recorded path, `verify_recorded` before launch, `CLAUDE_CONFIG_DIR` strip, ledger `binary`.
- agy: `scripts/agy-runner/agy-binary.ps1` (new), `agy-job.ps1` (checks before the profile is touched, hash re-check before exec, `<job>.agy-version.json`), `invoke-job.ps1` (validated block into `job.json`), `update.ps1` (copy + `.tmp/agy-jobs/agy-install.json`), `setup.ps1` (copy), `gemini-review.ps1` (same checks, `global_sha256`).
- Docs: README (Worker CLI binaries section, tools row, Codex config and hook lines), CLAUDE_CLI_SUBAGENTS, `codex_home.example.toml`, `docs/note/R3-cli-binary-identity-647.md` + index.

**Commands** (foreground, through `test_slot.py`, `-n 2`, basetemp under `.tmp/cli647b/`):
- `test_cli_binary_checks.py` 128 passed, 2 skipped (no 8.3 short names; no file symlinks on this host).
- `test_agy_binary_parity.py` 48 passed (+ wrapper refusal tests); with `test_agy_lib.py` 108 passed.
- Final combined run (test_cli_binary, _checks, agy parity and lib, test_cli_worker, _identity, _codex, _live, test_codex_hooks, test_codex_hook_probe, test_clean_checkout, test_guard_settings): 1036 passed, 3 skipped.
- Wider importer run (18 files) found 15 failures: 12 in `test_cli_worker_live.py` and 1 in `test_guard_settings.py` (stale-row fixtures, fixed), `test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes` (passed on rerun), and `test_hook_robustness.py::test_note_saved_with_a_bom_still_injects_its_first_section` (fails; it reads the host PM note listing, no changed file is involved; not mine).
- `tests/unit/test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`: 270 passed. `config_profiles` and `digest_pins` have no test file of that name in this tree: `not_run`.
- Mutants (scratch copy, focused `-k`, `.tmp/cli647b/mutate.py`): install_dirs check removed KILLED (3 failed); link-component check removed KILLED (3 failed); `refuse` policy ignored on a changed Claude binary KILLED (1 failed); ambient `CLAUDE_CONFIG_DIR` kept KILLED (1 failed); agy hash comparison always passes KILLED (1 failed). 5/5.
- Lint: `ruff check`: "All checks passed!"; `ruff format --check`: "12 files already formatted"; `mypy cli_binary.py cli_worker.py codex_backend.py`: "Success: no issues found in 3 source files". PowerShell files parse with 0 errors. `test_standing_rules.py` budget failure not mine (not rerun).

**Configuration audit** (override test and refusal test for each, in `test_cli_binary_checks.py` / `test_agy_binary_parity.py`):

| Key | Where | Config + example | Override test | Refusal test |
|---|---|---|---|---|
| `runtime.install_dirs` | Codex | codex_profiles.json | yes | missing, empty, relative, `..`, placeholder |
| `claude.command/install_dirs/version/home/binary_change/check_timeout_seconds` | cli_runtime.json | committed values | yes (each) | missing, unknown key, null, placeholder, wrong enum, bad int |
| `antigravity.command/install_dirs/account/version/home/binary_change` | cli_runtime.json | committed values | yes (PS and Python) | 15 invalid values + 6 missing, in both languages; `home` other than `default` |
| `binary_change` `reverify` | all | Codex `refuse`, Claude and agy `reverify` | reverify tests | `record` refused |

Literal classification: `SHIM_SUFFIXES`, `#!`, the `BINARY_CHANGE` enum, block key sets, the `agy-runner` account regex and the version grammar are protocol-bound; the Claude suffix ` (Claude Code)` is artifact-bound (assumed from docs); committed install dirs and `check_timeout_seconds` 30 are configurable (profile files). No `defect`.

**TOCTOU window.** Between the last hash or `verify_recorded` (right before the exec) and the process start; narrowed, not closed (no DACL, 2.4 rejected).

**Residuals / not_run.** No live Codex, Claude or agy launch; `codex_hook_probe.py` not run for the current binary (no probe record committed, so a Codex start refuses until the PM runs it); whether the CLIs honour `HOME`/`USERPROFILE`; Codex image role access to its home; `usage.antigravity_command` not routed through `identify`; no PE/ELF magic check; the Claude `(Claude Code)` suffix is assumed; committed Codex `install_dirs` is the host-measured npm folder (PM to confirm).

## Merge with r3-batch 2026-11-22

Worker: merge-647 (Opus 5.5). Status: **stopped at the 90-call budget; merge NOT complete.** Ours = c60d7743, theirs = d16ea19c, base 369f0e48.

### Hunk table (25 code/test hunks resolved; 4 doc files open)

| File | Hunk | Ours (647) | Theirs (r3-batch) | Resolution |
|---|---|---|---|---|
| codex_backend.py | validate_codex_home | `default`, null refused, + version/install_dirs/binary_change/probe_record validators | docstring: contained path | ours code; docstring names both |
| codex_backend.py | effective_home | `default` -> `~/.codex`, path anywhere | path strictly inside project, not .secrets/.git/.venv | `default` -> `~/.codex` (647/650); any path -> theirs' containment |
| codex_backend.py | resolve_worker deny | whole home denied + `refuse_home_unsafe` | auth.json + acl lease_dir denied; `native.cli_identity` at resolve | whole home + lease_dir; native identity moved to `binary_gate` (bare name resolved first) |
| codex_backend.py | export_home | `!= default` | always True | ours; stored check: True -> theirs' canonical project home, False -> must equal `~/.codex`; home in deny |
| codex_backend.py | child_env | default-home divergence refusal | `child_storage` (TEMP + caches) | both |
| codex_backend.py | binary_gate / executable_identity | identify_installed, binary_gate, require_resolved | executable_identity | both; new `native_identity` binds cli_identity to the hashed bytes; gate records `executable`; version read under `controlled_run` by default |
| cli_worker.py | turn gate | `claude_start_gate` | agy preflight, lease binding | both; Claude gate only when neither codex nor agy start |
| cli_worker.py | claude_entry | cli/binary args | loop/timeout validation, `backend`, `timeout_minutes` | both |
| codex_hooks.py | check_version / receipt_records | check_version removed | check_version (native) + HOOK-0171 `receipt_records` | receipt_records kept; check_version dropped (its native identity + owned runner now in binary_gate) |
| codex_hook_probe.py | 2 hunks | codex_binary, add_probe_record | HOOK-0171 PostModelRequest observations, receipt check, ExitStack cleanup | theirs' structure + ours' record written after cleanup and report; probe also records `executable` |
| codex_profiles.json | 2 hunks | bare `codex`, install_dirs, `default`, codex_version/binary_change/probe_record | 614 comment, project home, `acl` block | ours keys + theirs' comment and `acl`; **codex_version 0.171.0**; `tested_codex_version` gone |
| usage_snapshot.py | 2 hunks | help text | `--codex-home` validated by effective_home | theirs' code, merged help |
| validate_command (auto-merged, edited) | - | bare name allowed | `native.absolute` | bare `[A-Za-z0-9._-]` name allowed, every path through `native.absolute` |
| preflight (auto-merged, edited) | - | - | executable_identity + is_file | skipped only while `executable` is None (fresh start, gate follows) |
| tests codex (4), identity (1), live (2), probe (3) | | | | both sides kept; new `test_committed_profile_pins_the_probed_codex_version_and_refuses_another`; override test uses theirs' `alternate-home` |

Open conflicts (not touched): docs/note/README.md, implementation-notes.md, tasks/USER_STANDING_RULES.md (take r3-batch, drop AUTO PROGRESS), tools/agent-workflow/README.md.

### Tests (12 brief files + test_agy_round2): 18 failed, 1206 passed, 3 skipped (`.tmp/merge647/run3.txt`)
All 18 are fixtures meeting the merged contract, none shows a lost behaviour:
- probe tests (8): `fake_identity` returns a fake sha -> `native_identity` mismatch; add a labelled `cb.native_identity` double.
- startup_check tests (4): rows have `executable: None`; give them an identified row; one regex now `Codex binary refused: executable not found`.
- send changed-binary (2): tests mutate `binary.sha256` only; the new stored check (executable sha == binary sha) refuses first; mutate both.
- test_cli_binary_checks (3): home link test needs a project-local home; two rows/namespaces lack theirs' `backend` / `timeout_minutes`.
- test_agy_round2 (1): calls the removed `codex_hooks.check_version`; port to `binary_gate`.

### Peer differences / alignment
- CREATE_NO_WINDOW: **not set anywhere** for Codex children (only `hooks/pm_invariants.py`); `owned_process_tree.suspended_options` is the single point; not implemented (budget). Its test `test_owned_process_tree_host.py:176` asserts exact flags.
- Hooks: rendered by the launcher (`codex_hooks.declaration` -> `cx.hook_table`, `-c` overrides); no hook read from a home config found in the merged code (grep-level, not a live proof).
- Same as peer 2: `windows_sandbox: elevated`, `permission_profile: project-worker`, empty `extra_write_paths`/`extra_deny_paths`, 7 `disabled_features`; values of the peers' lists cannot be verified here.
- Peer 1 uses a per-worker project home; we keep `default` (decision 650).

### not_run (first session)
Ruff/mypy, the 3 mutants, class-sweep grep, docs conflicts, CREATE_NO_WINDOW: budget exhausted.

### Finish session (2026-11-22)
- Test setup now follows the merged rules (no assertion loosened): probe tests use the real hash of the fake CLI (4f1e4c32 native identity); 4 startup_check tests use new `identified_dict` (c60d7743 gate + 4f1e4c32 identity); missing-command start regex is now the exact `Codex binary refused: executable not found` (c60d7743); send changed-binary tests change binary and executable together; the refuse case now asserts 4f1e4c32's exact `executable identity changed; retire/requalify`; rows/namespaces gain `backend` (6e74b8bf) and `timeout_minutes` (cf88a5cd); agy_round2 ported from removed `check_version` to `identify_installed`; home-holder test asserts one exact message per holder.
- Two code fixes found by the failures (both sides' behaviour restored): (a) 647 refused a home path with a link component, the merged `effective_home` resolved links first: link check now runs before resolving; (b) r3-batch checks native trust before the binary is executed, the merged gate read `--version` first: `identify_installed` now takes the native identity on argv[0] inside the runner wrapper before the run (bound to the recorded identity under `refuse`) and binds it to the hashed bytes after.
- CREATE_NO_WINDOW (0x08000000, protocol-bound) in `owned_process_tree.suspended_options`: covers Codex turns (`start_direct`), native helpers (`run`), agy (`start` -> `start_direct`); agy_spawn's `subprocess.call` child inherits the hidden console. The only other spawn, `cli_worker.py:1638`, is the POSIX branch. Property test updated.
- Docs: USER_STANDING_RULES takes r3-batch (S32, AUTO PROGRESS dropped); note index and implementation-notes keep both sides plus one merge entry; tools README states 647 once (default home, 0.171.0 pin, `hook_probe_required`, `acl`, CREATE_NO_WINDOW).
- Ruff: 1 RUF043 and 2 format diffs fixed by Edit; mypy: 1 `index` error in `stored_codex_problem` fixed (`executable: Any`).
- **CREATE_NO_WINDOW reverted (blocked, PM decision needed).** run4 (`.tmp/merge647/run4.txt`) failed 54 times with `owned_process_tree.TreeError: owned descendants outlived the worker`. Cause (reasoned; confirm by rerun): CREATE_NO_WINDOW gives every owned child its own hidden console, so a `conhost.exe` joins the job and outlives the worker. That breaks r3-batch's exit proof (0472dd3d, zero active job accounting). Peer alignment and the tree proof conflict. Options: wait for or exempt the job's own conhost in accounting, or set the flag only on the outer launcher. Docs mention of the flag removed; implementation-notes records it as not adopted.
- Other run4 failures that are not tree errors (in sweep-hit files, not yet fixed): `test_c7_contract.py:252` calls `claude_entry(args, tmp_path, None)` (needs 647's `cli, binary`); 2 `no recorded claude binary` mismatches (rows lacking 647's `binary`); 1 startup_check test still on a fresh row (`missing Codex executable identity`); 2 `match="model"/"advisor"` cases hit by the 647 binary gate first. Each needs test setup only (647 rule c60d7743), checked case by case.
- Not run yet: rerun after the revert; the 3 mutants (harness ready: `.tmp/merge647/mutants/mutant_plugin.py`, `-p mutant_plugin`, `MUTANT_ID=m1|m2|m3`, preloads the mutated module with its original `__file__`, never writes tracked files; m1 tests test_codex_hooks.py, m2 test_cli_worker_codex.py -k probe, m3 test_owned_process_tree_v9.py + test_c7_contract.py -k recover); the new 0.167.0-refusal test result (inside run4's file set, outcome not isolated); mypy rerun after the `executable: Any` fix.
- Sweep set run: brief files + test_owned_process_tree_host + git-grep hits test_agy_config, test_agy_hook_probe, test_agy_review_fixes, test_c7_contract, test_cli_worker_agy, test_worktree_acl, test_agy_round3 (report `.tmp/merge647/run4.txt`).

## Finish 2 2026-11-22

- CREATE_NO_WINDOW: absent from the tree (grep over `tools/agent-workflow` finds nothing); stays out per the PM decision, residual for the live probe.
- Run: 23 files (run4 list + sweep hits `claude_entry(`, `binary_gate`, `startup_check`, `identify_installed`, `check_version`, `executable_identity(` + importers test_agy_hooks, test_agy_premortem, test_agy_binary_parity, test_ctx_nudge, test_guard_settings, test_hook_robustness): **1596 passed, 3 skipped (host: no file symlinks, no 8.3 names), 0 failed** (`.tmp/merge647/run6.txt`). First rerun (run5, 17 files): 5 failed, below. The 54 TreeError failures of run4 were the reverted CREATE_NO_WINDOW.
- Test setup fixes (no assertion loosened): `test_c7_contract.py` `claude_entry(args, tmp_path, None, {}, {})` (c60d7743 added `cli, binary`; the loop check runs first); `test_review_claude_option_like_ids_are_refused[model|advisor]` rows carry a recorded `binary` (c60d7743 `build_command` gate first); `test_worktree_acl.py::test_codex_precheck_precedes_every_sandbox_call` uses `identified_dict` (c60d7743 gate + 4f1e4c32 identity).
- **One code fix, lost 647 behaviour, PM please read:** `test_send_records_a_changed_binary_under_reverify_when_it_was_probed` failed because r3-batch's `preflight` bound the stored executable identity (4f1e4c32) before `binary_gate`, so `binary_change=reverify` could never accept a replaced binary (the 647 policy, c60d7743). `codex_backend.preflight` now binds it only under `refuse`; under `reverify` `binary_gate` takes the native identity of the NEW bytes before they run (`identify_installed`, expected None) and records it, and `startup_check` re-checks the recorded one. New test `test_preflight_binds_the_stored_executable_identity_only_under_refuse` (both policies).
- 0.171.0-pin refusal test `test_committed_profile_pins_the_probed_codex_version_and_refuses_another`: green.
- Mutants (harness `.tmp/merge647/mutants/mutant_plugin.py`; fixed: m3 never applied because the tests load `cli_worker.py` themselves, so the plugin now also patches `SourceFileLoader.get_code` for the mutated file): m1 killed (test_codex_hooks `test_model_request_schema_matrix`), m2 killed (`test_a_version_without_a_probe_record_is_refused_and_a_probed_one_is_accepted`), m3 killed (`test_recover_tree_refuses_without_mechanical_evidence[change10|change11]`), m4 (new: preflight check removed) first survived because `binary_gate` refuses the same change later; killed after the new direct preflight test.
- mypy (6 changed modules): `Success: no issues found in 6 source files`; `ruff format --check` 4 files already formatted; `ruff check` all checks passed.
- not_run: docs conflicts (docs/note/README.md still has unmerged index stages: the PM stages); live Codex/Claude/agy; full suite (decision 651).

## AUTO PROGRESS 2026-11-22T05:35:55+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-lang-model\tools\agent-workflow):
  - `## r3-cli-homes`
  - `M ../../tasks/R3_CLI_HOMES_647_TASK.md`
  - `M cli_binary.py`
  - `M cli_worker.py`
  - `M codex_backend.py`
  - `M codex_profiles.json`
  - `M tests/test_cli_binary.py`
  - `M tests/test_cli_worker.py`
  - `M tests/test_cli_worker_codex.py`
  - `M tests/test_cli_worker_identity.py`
  - `M tests/test_codex_hooks.py`
  - `?? ../../scripts/agy-runner/agy-binary.ps1`
  - `?? cli_runtime.json`
  - `?? tests/test_cli_binary_checks.py`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/scripts/agy-runner/agy-binary.ps1`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/tests/test_cli_binary_checks.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/tests/test_cli_worker_identity.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tasks/R3_CLI_HOMES_647_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/tests/test_codex_hooks.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/tests/test_cli_worker_codex.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/tests/test_cli_worker.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/tests/test_cli_binary.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/cli_worker.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-lang-model/tools/agent-workflow/cli_binary.py`
- last assistant text: Python tests are close. Now the PowerShell side: a new 'agy-binary.ps1' that mirrors the Python checks.

## Fix round 1 2026-11-22

Brief: 647 fix round 1 (Sonnet review `tasks/R3_CLI_HOMES_647_REVIEW_SONNET.md` F1 P2, F6, F2, F3 P3; Gemini ACCEPT). R-ID R-261. Decisions 648, 650, 651. Step 0: read-only analysis in the brief, no stop (brief said continue). No Git write, no CLI launched, no network. Listing of `~/AppData/Roaming/npm` (names only): `codex`, `codex.cmd`, `codex.ps1`, `node_modules`, `npm*`, `npx*`; no `codex.exe` (F1 confirmed).

Configuration impact: no new profile key. `NATIVE_SUFFIXES` (`.exe`, `.com`) is `protocol-bound` (Windows executable suffixes; same role as `SHIM_SUFFIXES`). The Codex `codex_command` value for the npm layout is a local-copy value (never committed); route: `cli_worker.py start --backend codex --codex-config <local copy>` (confirmed in `cli_worker.py` argparse, line 2441, and `load_codex_config(config_path)`); the committed profile holds placeholders that the loader refuses, so a local copy is needed anyway.

### Fixes
| ID | Change | Tests |
|---|---|---|
| F1 P2 | `cli_binary.find_native_on_path`: on Windows a bare name resolves only to `name.exe`/`name.com` (or `name` that already carries a native suffix), folder order kept; never the empty extension or PATHEXT. A bare name with a shim suffix is refused as a shim. With no native match the refusal appends the fix when a shim of the name exists (set the command to the absolute native exe inside `install_dirs` in the local profile copy; npm layout). `agy-binary.ps1` `Resolve-AgyBinary`: same candidate order (native suffixes only; bare shim name refused). Docs: `codex_profiles.json` `_comment`, `tools/agent-workflow/README.md` (new paragraph "Bare name or absolute path (Windows)"). | `test_cli_binary.py`: shim-only folder refused with the named fix; exe + shims folder picks the exe; bare shim names refused; absolute exe in a subfolder of `install_dirs` passes (native, link-free, disjoint; a writable area inside its folder and a stray exe outside `install_dirs` still refused). `test_agy_binary_parity.py`: exe next to extensionless `agy` + `agy.cmd` resolves the exe in both twins; only-shims folder refused by both; bare shim name refused by both. |
| F2 P3 | `cli_binary.identify(..., cwd=)` passes `cwd` to the runner; `codex_backend.identify_installed` passes `cx["project_root"]`, `cli_worker.claude_identify` passes `ROOT`. | `test_cli_binary.py` (cwd recorded), `test_codex_hooks.py` version-policy test (Codex cwd == project_root), `test_cli_binary_checks.py` (Claude cwd == `cw.ROOT`). |
| F3 P3 | `cli_binary.identify(..., expected=)` compares (path, sha256) to the recorded identity after hashing and BEFORE the runner (`BinaryError: ... differs from the recorded binary ... not run; ... (binary_change=refuse)`); `claude_identify(recorded=)`; `claude_send_gate` passes the stored identity under `refuse` only (reverify path unchanged: records the new identity after the full re-verification). | `test_cli_binary.py` (runner never called on a changed hash or path), `test_cli_binary_checks.py` (real `claude_identify` through `claude_send_gate`, runner raises if called, registry unchanged). The old refuse test keeps its `changed since it started` match (its double now takes `**kw`). |
| F6 P3 | `test_codex_hooks.py::test_version_policy_pin_match_mismatch_failure_and_timeout` (the review named an older file): each of the four cases has its exact `match` (pin mismatch, missing prefix, two lines, zero lines). | same test |

### Class sweep (every bare-name resolution and every child run before identity binding)
| Site | Result |
|---|---|
| `cli_binary.resolve_command` bare name | fixed (F1): native suffixes only on Windows; POSIX `shutil.which` (no PATHEXT) unchanged. |
| `cli_binary.identify` version run | fixed (F2, F3): cwd given, recorded identity bound before the run (Claude); Codex binds the native identity inside `trusted_run` before the run (already). |
| `cli_worker.claude_identify` (start gate) | no record at start; `cwd=ROOT`; every check runs before `--version`. |
| `cli_worker.claude_send_gate` | fixed (F3). |
| `cli_worker.kill_tree` (`native.run`) | cwd is `ROOT`, helper identity checked by `native_authority`; no change. |
| `codex_backend.identify_installed` | cwd passed (F2); native identity before run (already). |
| `codex_backend.startup_check` `read()` | `executable_identity(cx)` before the run, `cwd=str(root)`; no change. |
| `codex_hooks.py` | starts no child process in the changed path (grep: no `subprocess`/`run(`); no change. |
| `codex_hook_probe.run` | `native.cli_identity`/`bootstrap_identity` before the run, `cwd=ROOT`; no change. |
| `scripts/agy-runner/*.ps1` | `Resolve-AgyBinary` fixed (F1 sibling); no `Start-Process`, `&` call or `Get-Command` in the files (grep); agy is never launched for its version. |

### Checks (decision 651: no full suite)
- `pytest` through ROOT `test_slot.py`, `-n 2`, foreground, `-p no:cacheprovider`, basetemp under `.tmp/fix647/`: `test_cli_binary.py`, `test_cli_binary_checks.py`, `test_codex_hooks.py`, `test_agy_binary_parity.py` -> 577 passed, 2 skipped (no file symlinks; no 8.3 names). Callers and test sets: `test_cli_worker_codex.py`, `test_cli_worker_identity.py`, `test_cli_worker_live.py`, `test_agy_round2.py`, `test_codex_hook_probe.py`, `tests/unit/test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py` -> 750 passed, 1 skipped (owned file symlinks). After `ruff format`, `test_cli_binary.py` rerun: 52 passed.
- Not run: `config_profiles` / `digest_pins` / `changed_module_importers` have no separate tracked test file in this worktree beyond the files above (`git ls-files` search); the committed `codex_profiles.json` is loaded by `test_cli_worker_codex.py` (its pin test passed).
- Mutants (scratch plugin `.tmp/fix647/mut/mutant_plugin647.py`, focused files, no xdist): m1 F1 lookup falls back to `shutil.which` -> killed (`test_a_folder_with_only_shims_never_resolves_and_the_refusal_names_the_fix`); m2 F3 compare skipped in `identify` -> killed (`test_a_replaced_binary_is_refused_before_it_runs_when_a_record_is_expected`); m3 F3 send gate never passes `recorded` -> killed (`test_a_replaced_claude_binary_never_runs_under_refuse_not_even_for_its_version`); m4 F2 `cwd=None` -> killed (`test_identify_runs_the_version_read_in_the_given_cwd_only`). Tracked files untouched by mutants.
- `ruff check` (7 files): all checks passed. `ruff format --check`: `cli_binary.py` and `test_cli_binary.py` were reformatted by me (my lines); `test_codex_hooks.py:451` is reported by the check and is NOT my change (a pre-existing `for path in (...)` line, left alone). `mypy` on `cli_binary.py`, `cli_worker.py`, `codex_backend.py`: success, no issues.

### Residuals (no code, listed per the brief)
- F4: the probe record is keyed by (version, sha256), not by a digest of the rendered hooks/sandbox/permission/feature settings; an optional digest in the record key is a separate task.
- F5: `codex_home: default` leaves unpinned `~/.codex/config.toml` keys (`approval_policy`, `mcp_servers`, `notify`, `shell_environment_policy`, extra user hooks) to the user's home; the first live turn's receipts are the evidence; optional `-c` pins later.
- F7: the agy twin compares protected areas by text (no link resolution), Python by realpath; needs an operator-made junction on a protected area; fix = resolve or refuse reparse points on them in the PowerShell twin.
- Gemini F-02 (P3): preflight needs the binary at the stored path under `reverify`.
- `CREATE_NO_WINDOW` console popups: PM decision, stays out.
- New, mine: a bare name that exists only as a native exe deeper than the search folder is not found by design; the npm layout needs the absolute path in the local profile copy (documented). The absolute exe path is version-dependent (platform optional package), so a Codex update changes it; the `codex_version` pin and the path then fail together, which is the intended fail-closed behaviour.

### Cleanup
Scratch `.tmp/fix647/` removed after this section (the mutant plugin source is described above; not kept). No process was started that is still running.

### Handoff labels
- Current status: F1, F2, F3, F6 fixed with tests; targeted set green; four mutants killed; ruff/mypy clean on the changed code.
- What was already done: see Fixes, Class sweep and Checks above.
- What the next agent must do: PM re-review of the delta (the cli_binary.py, cli_worker.py, codex_backend.py, agy-binary.ps1 hunks and the new tests) and integration; the operator creates the Git-ignored local `codex_profiles` copy with the absolute native exe for the first live start.
- What must not be repeated: the full suite; re-probing the npm layout (listing recorded above); touching `r3-cli-homes`.
