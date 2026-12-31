> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review 647 (worker CLI binary identity and homes), Sonnet 5.5, second reviewer

Step 0 (read-only role): unknowns = none blocking; plan = single pass (decision 112) over `git diff r3-batch-20261011 HEAD` (34 files) plus the task sections and `.tmp/merge647/peer-codex-facts.md`; finish line = this file with 6-point coverage table and verdict. No process of Codex, Claude or agy was launched; no probe or pytest was run (nothing needed reproduction; the author's 1596-pass run is not repeated); `~/.codex` and other forbidden folders were not opened (one listing of the npm folder `~/AppData/Roaming/npm`, `codex*` names only, for F1). No scratch created. Tool calls about 31.

Verdict: **FIX (one P2 that makes the committed Codex profile unusable on the measured host; the identity logic itself is ACCEPTED).** All P3 are non-blocking.

## Findings

### F1 P2 - committed `codex_command: "codex"` + npm `install_dirs` can never start on this host (shim refused) [reproduced: listing + stdlib source]
- Bug class: resolution of a bare command name picks a different candidate than the one the install layout intends (shim vs native).
- Where: `tools/agent-workflow/codex_profiles.json` (`codex_command: "codex"`, `install_dirs: ["~/AppData/Roaming/npm"]`) -> `cli_binary.py:183-205` `resolve_command` -> `shutil.which(first, path=search_path)`.
- Probe: `Get-ChildItem ~\AppData\Roaming\npm -Filter codex*` lists `codex`, `codex.cmd`, `codex.ps1` and **no `codex.exe`**; `PATHEXT=.COM;.EXE;.BAT;.CMD;...`; Python 3.12.10 `shutil.which` on Windows builds `files = [cmd + ext for ext in pathext]` (`Lib/shutil.py` ~1543), so it returns `codex.CMD`. `resolve_command` then refuses it at `cli_binary.py:201-204` ("is a shim"). The native `codex.exe` sits deep inside `npm/node_modules/@openai/...`, not on PATH.
- Observed vs expected: with the committed profile every `start`/`send` ends `Codex binary refused: ... is a shim`; expected: the committed profile starts the user-installed CLI (the stated 647 goal) or the docs name the one local override that does.
- Impact: availability only (fail closed, no security effect). The note lists the `install_dirs` as "PM to confirm" but not this failure mode; the task file says the first live start is pending, so it would be found only live.
- Minimal fix: (a) say in the profile `_comment` and README that on an npm install the local profile must set `codex_command` to the absolute native exe (inside `install_dirs`), or (b) on Windows make `resolve_command` search only the native suffixes (`.exe`, `.com`) so a bare name never lands on a shim. Add a test with a PATH folder holding `codex.cmd` + `codex.exe` (expects the exe) and one with only `codex.cmd` (expects a refusal that names the native exe).
- Sibling forms: `agy-binary.ps1:136-143` `Resolve-AgyBinary` tries the empty extension first, then PATHEXT, so an extensionless script `agy` wins over `agy.exe` (fail closed through the `#!` check, but the two twins resolve differently; `test_agy_binary_parity.py` does not cover resolution order); Claude `~/.local/bin` is a native exe layout, no issue found.

### F2 P3 - `--version` run drops the launcher-pinned `cwd` and runs un-owned for Claude [reasoned]
- Class: child started in an ambient working directory.
- `codex_backend.py:1393-1400` -> `cli_binary.identify` (`cli_binary.py:245-253`) passes no `cwd`; the removed `codex_hooks.check_version` passed `cwd=cx["project_root"]` (`owned_process_tree.run` falls back to the process cwd, `owned_process_tree.py:799`). The launcher is documented to run from the root checkout, so today it is harmless; a launcher started from a worker-writable folder would run the CLI with that cwd (Windows DLL search puts the app folder first, so low impact).
- Claude: `cli_worker.py:1100-1120` runs `claude --version` through plain `subprocess.run` (not the owned runner); a hung `--version` is killed at the timeout, descendants are not.
- Fix: add an optional `cwd` to `identify` and pass the project root from both callers.

### F3 P3 - under `binary_change=refuse` Claude and the replaced agy are not bound to the record before the `--version` run [reasoned]
- Class: identity compared after the launch instead of before.
- Codex is correct: `identify_installed` binds the native identity to the recorded one inside `trusted_run`, before the version run. Claude: `claude_identify` (`cli_worker.py:1100`) runs `--version` on the replaced binary, and only `claude_send_gate` (`:1157-1163`) then refuses. The binary is inside `install_dirs`, native, link-free, disjoint from worker-writable areas and hashed, so the run is of a host-trusted file; effect is one `--version` of a changed binary. (agy never launches for its version, no issue.)
- Fix: compare `sha256` with the recorded one inside the runner wrapper (as Codex does) when the policy is `refuse`.

### F4 P3 - probe record is keyed by (version, sha256) only, not by the hook declaration or sandbox settings it proved [reasoned]
- Class: evidence bound to part of the configuration it certifies.
- `cli_binary.py:495-515`, `codex_hook_probe.py` (record written after a pass). A later change of `windows_sandbox`, `disabled_features`, `permission_profile`, the hook fingerprint (`codex_hooks.fingerprint`) or the home keeps the record valid, so a start passes the `hook_probe_required` gate with a probe that ran another configuration.
- Fix (optional): add a digest of the rendered `hooks` table + sandbox/permission/feature settings to the record key. Per decision 112 not blocking; note in the residuals if not done.

### F5 P3 - `codex_home: "default"` leaves non-overridden keys of `~/.codex/config.toml` to the user config [reasoned; Codex config layering not verified, no CLI run]
- Class: ambient configuration inheritance.
- Hooks, permission profile, sandbox mode, disabled features, fast tier, web search and effort are all passed by `-c` (`codex_backend.py:1112-1146`, `permission_overrides` 931-942) and no hook comes from the home, so point (2) is met. Keys the launcher does not pass (`approval_policy`, `mcp_servers`, `notify`, `shell_environment_policy`, extra `hooks` of the user's own config or `hooks.json`) come from the user's home. User-added hooks are additive and the default-deny role admission of the guard covers extra tools, so no wrong authorization is shown. The peers' lists were not available to compare.
- Fix: record this as a residual; the first live turn's receipts (`hook_failure`) is the evidence already planned. Optional: pin `approval_policy` and an empty `mcp_servers` via `-c` in the argv grammar.

### F6 P3 - weakened match in one edited test [reproduced by diff]
- `tests/test_cli_worker_codex.py` `test_version_policy_pin_match_mismatch_failure_and_timeout`: the loop that used `pytest.raises(ValueError, match=r"codex_hook_probe\.py")` now uses a bare `pytest.raises(ValueError)` for the four malformed/mismatched outputs; any ValueError (for example an identity error) passes. The pin-mismatch message is asserted precisely elsewhere (`pins 0\.168\.1 but the installed codex is`), so only the malformed-output cases are loose. Fix: `match=r"pins|unexpected version output|lines"` per case.

### F7 P3 - agy twin compares protected areas by text, Python by realpath [reasoned]
- `agy-binary.ps1:28-34` (`Get-AgyComparablePath` = full path + 8.3 + lower-case, no link resolution) vs `cli_binary.canonical`. A protected area (`.tmp\agy-work`) that is itself a junction to the install folder passes the PowerShell disjointness test. Needs an operator-made junction; the binary path itself is link-checked. Fix: resolve the target of the protected areas (or refuse a reparse point on them) in the PowerShell twin.

### Residuals (listed, not findings)
- No `CREATE_NO_WINDOW` (PM decision): console popups from the venv-python redirector may appear; not tested.
- agy and Claude default to `binary_change: reverify` (user decision 647/648): a newer CLI runs after the static checks with no hook probe for it (Codex has the probe gate). This is a policy choice, noted so it is not read as proven hook behaviour.
- Probe file name `validate_probe_record` allows Windows device names (`con.json`); operator-supplied config only.

## Coverage of the six focus points

| # | Focus | Result |
|---|---|---|
| 1 | No launch of an unverified binary; `refuse`; `reverify`; the preflight merge decision | **Clean for Codex.** `identify_installed` (`codex_backend.py:1331-1370`) takes the native identity of argv[0] inside the runner wrapper before `--version`, bound to the recorded identity only under `refuse` (`:1342`), then to the hashed bytes. `binary_gate` writes `binary`/`executable`/`command` only after the pin, change policy and probe-record checks passed, and `cx` is untouched on refusal (`:1403-1423`). Under `reverify` the new bytes get the native identity (expected `None`) before they run and a passing probe record is still required, so skipping `executable_identity` in `preflight` under `reverify` (`:1304-1311`) leaves no gap: `preflight` is followed by `binary_gate` on every start and send (`cli_worker.py:3140-3146`), and `startup_check` (`:1505`), `launch_turn` (`cli_worker.py:1617`) and `verify_recorded` (`:2034`) all bind the NEW stored identity. The early return while `executable is None` is safe: `require_resolved` refuses every stored row without a binary and `stored_codex_problem` refuses a binary/executable mismatch. Decision: correct as merged. Claude: F3 (P3). |
| 2 | Hooks rendered by the launcher; Windows quoting | **Clean.** `build_command` renders `features.hooks=true` and the full `hooks=` table with `trusted_hash` under a `<session-flags>` source (`codex_hooks.py:228-249, 304-322`), `check_argv` verifies it; none reads the home. `command_line` refuses `"` and any whitespace on Windows and emits unquoted paths (`:214-225`), matching the 0.167.0 trap. Residual: F5 (user-home keys not overridden). |
| 3 | `codex_version` pin, probe record | **Clean.** Profile pins `0.171.0`; `identify_installed` refuses any other version (`:1359-1364`); `parse_version` refuses prerelease/banner; the record is keyed (version, sha256), atomic, written only by the probe after cleanup (`codex_hook_probe.py:287-291`), stored in `hooks.policy_dir`, which `trusted_paths` keeps out of every write grant. Test `test_committed_profile_pins_the_probed_codex_version_and_refuses_another` exists. F4 (P3). |
| 4 | Peers' sandbox/permission/writable/disabled-feature settings | **Clean against the peer notes**: `windows_sandbox: elevated`, `permission_profile: project-worker`, empty `extra_*`, 7 disabled features, whole-home deny added. Peer 1's per-worker project home is a deliberate difference (decision 650). F5, CREATE_NO_WINDOW residual. |
| 5 | Hardcoded values, name-based exemptions | **Clean.** `codex-cli `, `(Claude Code)`, `installed`, `default`, `PROBE_SCHEMA`, shim suffixes are protocol-bound; timeouts, install dirs, pins, change policy, probe file name, account are profile values, each required and refused when missing; no name-keyed exemption or word list found. Only F1 concerns the committed profile values. |
| 6 | No loosened assertions in edited tests | **One loosened match (F6, P3)**; the other edits move to the merged contract with exact messages (`Codex binary refused: executable not found`, `executable identity changed; retire/requalify`, `hook_probe_required`); the autouse `no_binary_checks` seam in the process-identity test file is labelled and the binary checks have their own tests. |

## Class sweep (cli_binary.py, cli_worker.py, codex_backend.py, codex_hooks.py, codex_hook_probe.py, agy scripts)
- Bare-name resolution (F1): Python which-order, PowerShell empty-extension-first; shim handled by refusal in both.
- Check-then-run order (F3): Codex before, Claude after the run, agy no run.
- Ambient cwd/config (F2, F5): `identify` and `claude_identify` have no cwd; default home inherits unpinned keys.
- Evidence granularity (F4): only the probe record; the agy install record keys local and global SHA-256 per field, consistent.
- Link/alias handling (F7): Python realpath vs PowerShell text; Python `refuse_link_components` runs before resolve in `effective_home` (merge fold), no sibling gap.
