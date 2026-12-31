> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 CI fix 2 (run 37446467035 on `de33caf`)

## Task brief

- **Task name:** R2 CI fix 2: Windows real-ACL tests on the GitHub runner, the stale gate assertion, and the timing-sensitive B3 probe-override test.
- **Responsible role:** Developer (DevOps and security path).
- **Task difficulty and assigned model:** medium-hard, high-risk (credential ACL path). Claude-only mode (Codex usage limit until 2026-10-10): Claude Code, Sonnet 5.5, `.claude/agents/sonnet-implementer-high.md`, tier 2 attempt 1.
- **Reasoning effort and reason:** high; the defects reproduce only on the CI runner, so the fix must be designed from the code path and proven by tests that do not depend on the local code page or account model.
- **Preloaded skills:** `config-audit`, `handoff-report` (as set by the agent definition).
- **Objective:** make the Windows plus Ubuntu CI dispatch green by fixing the real defects behind the failures, without hiding any test.
- **Current status:** CI run `37446467035` on `de33caf` (main, pushed) failed.
  - **Ubuntu:** all tests passed (12606 + 633, coverage 88.35%), but the step "Verify synchronized implementation gates" (`.github/workflows/cpu-ci.yml:142`) asserts the old headings `## Non-negotiable implementation gates` and `### Configuration audit gate`. AGENTS.md release 0.20 uses `## Non-negotiable gates` and the bullet `**Configuration audit gate.**`. AGENTS.md and CLAUDE.md are byte-identical (verified).
  - **Windows:** 6 failed, 12718 passed. The failed log is at `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\ci-37446467035\failed.log` (read-only).
    1. `tests/unit/test_ci_failure_invariants.py::test_real_acl_probe_and_provisioner_ignore_hostile_module_path`: `SecretLoader._read_windows_security` raises "Secret ACL could not be verified." for a dummy file whose name has non-ASCII characters.
    2. `tests/unit/test_b3_acl.py::test_windows_restriction_passes_real_loader_and_removes_broad_grants[False|True]` (non-ASCII file name `dummy ü ' key.token`), `test_generated_material_restricts_every_sibling` and `test_qualifier_scrubbed_environment_loads_run_credentials` (ASCII generated names): `restrict_file_permissions` raises `credential_permissions_refused`.
    3. `tests/unit/test_b3_cluster_smoke.py::test_probe_setting_override_applied[request_count-2-sam_probe]`: `incomplete` instead of `boundary_observed` (the known timing-sensitive double, residual R3-T1: 5-250 ms fixture deadlines under full-suite load).
- **PM root-cause analysis (reasoned, not reproduced; local machine uses code page 65001 everywhere, so these pass locally):**
  - **Class A, code-page-dependent path transport.** `secrets.py:_read_windows_security` and `b3_cluster_smoke.py:_restrict_windows_file_permissions` send the path to native Windows PowerShell 5.1 through stdin with `text=True` (Python encodes with the ANSI code page, cp1252 on the runner), and the script reads it with `[Console]::In.ReadLine()` (decoded with the console input code page, OEM 437 without a console). Any non-ASCII path is changed in transit, so Get-Acl/Set-Acl target a non-existent file and the probe fails closed.
  - **Class B, Set-Acl owner change on the runner.** Every real `_restrict_windows_file_permissions` call fails on the runner, including ASCII paths. The script builds a fresh `FileSecurity`, calls `SetOwner(current user SID)` and `Set-Acl`. On the runner the account is an elevated administrator, so new files are owned by BUILTIN\Administrators; the owner write is the most likely failing section. The validator (`SecretLoader._windows_sddl_is_restricted`) already accepts the owners current SID, SY, BA, S-1-5-18 and S-1-5-32-544. This is a hypothesis: the implementer must confirm it from the code path and documentation, or find the actual cause; do not assume.
- **What was already done:** CI fix 1 (`d20499e`) isolated the native PowerShell module path and working directory. Do not undo that isolation.
- **Scope and affected files:** `.github/workflows/cpu-ci.yml` (gate assertion only), `src/image_correction/secrets.py`, `src/image_correction/b3_cluster_smoke.py`, `src/image_correction/windows_acl_adapter.py` if the sibling sweep finds the same transport there, and their tests. No other source change. `secrets.py` and `windows_acl_adapter.py` sit in the FLUX/Qwen HTTP and served Images Edit evidence hash scopes; the PM requalifies those reports after the merge. Change them only as far as the fix needs.
- **Expected output:** a commit-ready diff (the PM commits), with the completion report, configuration audit and four-label handoff appended to this file.
- **Acceptance criteria:**
  1. **Class A, fixed as a class.** No path or other text crosses a process boundary to PowerShell in a code-page-dependent form, at any site. Sweep every `subprocess` call to PowerShell, `icacls` or other native tools in `src/`. Acceptable designs include an ASCII-only transport (for example base64 of UTF-8 decoded inside the script) or an explicit UTF-8 setting on both sides that is proven independent of the console code page. Stdin-only transport stays (no path on the command line). An unencodable path (lone surrogate) fails closed.
  2. **Tracked tests prove Class A without depending on the local code page.** For example, capture the bytes sent to the child and assert they are ASCII and round-trip to the exact path, for names with non-ASCII, quotes, spaces and non-BMP characters. Also keep the real-OS Windows tests.
  3. **Class B: fixed or precisely refused.** `_restrict_windows_file_permissions` must produce a DACL the validator accepts on an account whose new files are owned by Administrators, without needing a privilege the process may not hold. For example, write only the protected DACL and leave an allowlisted owner unchanged, and let the existing validator refuse a non-allowlisted owner (fail closed). Prove it with a test that does not need the runner. If the cause is something else, report the evidence.
  4. **Timing test.** `test_probe_setting_override_applied` (all parametrizations) is deterministic under load: replace wall-clock-sensitive fixture deadlines with values or controls that cannot expire spuriously, and keep what the test proves.
  5. **Gate step.** The workflow asserts byte equality of AGENTS.md and CLAUDE.md, the current heading `## Non-negotiable gates`, the `Configuration audit gate` rule text, and the two template headings. Keep the step otherwise unchanged.
  6. **Checks.** ruff, ruff format --check, flake8 (`src tests`), mypy (the CI scope), and the delta tests (every test file that imports a changed module), with at most 2 pytest workers. Targeted mutants, 3-10, on the changed lines. A Hypothesis property for the transport round-trip.
- **Constraints and security cautions:**
  - Never open, list, search, hash or print anything under `.secrets/`; tests use dummy, test-owned files under the pytest basetemp.
  - Use the canonical `.venv` read-only (`D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe -s`) with `PYTHONDONTWRITEBYTECODE=1`, `PYTHONNOUSERSITE=1`, `PYTHONPATH=<worktree>\src`, and TMP/TEMP/basetemp under `<worktree>\.tmp\`. Assert the `image_correction` import origin.
  - No installs, network, GPU or elevation. Do not change ACLs outside your own pytest basetemp; restore any test file ACL you change.
  - No commit or push; work only in this worktree. Keep the trusted PowerShell resolver, module-path isolation and working directory exactly as they are.
- **What must not be repeated:** the CI fix 1 work (PowerShell module isolation, decoder depth bounds), the full suite (CI is the canonical full suite), any GPU or live run.

### Configuration impact

None for deployment settings. The change alters no user-controlled value, profile or schema. The ACL probe timeout (`_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS`, 30 s) and the access set stay as they are, and the transport encoding is a protocol-bound constant between the project and its own script. Any test-only deadline values changed in criterion 4 are `test-only` literals. If a fix needs a new or changed setting, stop and report to the PM.

## Completion report (Claude Sonnet 5.5, tier 2 attempt 1, Claude-only mode)

Host and model as assigned: Claude Code, Sonnet 5.5, `.claude/agents/sonnet-implementer-high.md`. Configuration impact was read and completed before the first edit (None for deployment settings; the brief's reason stands, see the audit below). Nothing was committed or pushed.

### Root cause as found

- **Class A (code-page-dependent path transport): confirmed by code path, not reproduced on the runner.** `_read_windows_security` and `_restrict_windows_file_permissions` sent `str(path) + "\n"` with `text=True`, so Python encoded stdin with the ANSI code page (`locale.getpreferredencoding`, cp1252 on the runner), and the script read it with `[Console]::In.ReadLine()` (console input code page; OEM 437 with no console). A non-ASCII name is rewritten in transit, Get-Acl targets a missing file and the probe fails closed. The tracked negative control `test_previous_transport_changed_non_ascii_paths_in_transit` shows the cp1252-to-cp437 change for every non-ASCII fixture name.
- **Class B: the PM hypothesis (owner write) is NOT confirmed, and a different real defect was reproduced locally.**
  - Reproduced on a standard (medium integrity, no `SeSecurityPrivilege`) account: `Set-Acl` in Windows PowerShell 5.1 succeeds on the first apply to a fresh file but fails on every re-apply to a file that already carries the protected DACL (`PrivilegeNotHeldException`: "The process does not possess the 'SeSecurityPrivilege' privilege"), for the fresh-`FileSecurity` form and for the `Get-Acl`-then-modify form. `[System.IO.File]::SetAccessControl` with the same `FileSecurity` succeeded on 3 of 3 applies. A scratch script (since deleted) ran the three variants; the tracked test `test_windows_restriction_writes_dacl_only_and_keeps_the_assigned_owner` now applies twice.
  - The runner's first-apply failure on ASCII paths is still unexplained by evidence. The two candidate causes on the code path are both removed: the `SetOwner(current SID)` write (needs WRITE_OWNER or a privilege, and an elevated administrator's files are owned by BUILTIN\Administrators, which the validator already accepts) and the `Set-Acl` cmdlet (the privilege demand above). The fix writes only the protected DACL through `File.SetAccessControl`, which persists just the modified section, so no owner, group or audit write and no privilege is needed. The runner behaviour itself is `not_run` locally; the new staged real-OS test reports the failing stage, the PowerShell stderr or the SDDL on a dummy file, so a further CI failure would be diagnosable.
- **Timing test: root cause confirmed by a probe.** `incomplete` is returned when any GPU service has `device_observation != "observed"`. The labelled double kept a request active for a fixed 30 ms (`time.sleep`), and the launcher must sample `/v1/service-info` inside that window; a loaded runner skips the whole window. The earlier "widened deadlines" did not help because the failure is the sampling window, not a deadline.
- **Gate step:** the workflow asserted the pre-0.20 headings.

### Changes by file

- `src/image_correction/windows_acl_adapter.py`: shared protocol-bound transport. `encode_powershell_path` (one ASCII line, base64 of the UTF-8 path; a lone surrogate raises `UnicodeEncodeError`, a non-text path raises `ValueError`), `POWERSHELL_READ_PATH` (the decoding fragment), `POWERSHELL_PIPE_ENCODING = "ascii"` and `POWERSHELL_PIPE_ERRORS = "replace"`. No change to the trusted resolver, module-path isolation or working directory.
- `src/image_correction/secrets.py`: `_read_windows_security` uses the shared fragment, `input=encode_powershell_path(path)` and an explicit ASCII codec on both pipe ends (no `text=True`, no ANSI default). Timeout and access logic unchanged.
- `src/image_correction/b3_cluster_smoke.py`: `_restrict_windows_file_permissions` uses the same transport and codec, drops `SetOwner`, and writes the DACL with `[System.IO.File]::SetAccessControl($p,$acl)` instead of `Set-Acl`. Docstring states why.
- `.github/workflows/cpu-ci.yml`: gate step asserts `## Non-negotiable gates` and `**Configuration audit gate.**` (byte equality of AGENTS.md and CLAUDE.md and the two template headings unchanged). The exact `python -c` string from the workflow exits 0 locally.
- `tests/unit/test_powershell_path_transport.py` (new, 100 tests): round trip of the exact path for 8 hostile names under 8 hostile code pages (cp437, cp850, cp1251, cp1252, cp932, cp936, cp949, utf-8); the cp1252/cp437 negative control; a Hypothesis property (ASCII, one line, exact round trip under every code page; also run once with `--hypothesis-profile=explore`); lone surrogates and non-text paths fail closed before any child starts at both sites; capture of what is sent to the child at both sites (ASCII line, explicit codec, ASCII script, no path on the command line); an AST sweep of every `subprocess` call in `src/`; the DACL script writes only the protected DACL (no owner, group, audit or `Set-Acl`); validator owner allowlist and refusal tables; the Administrators-owned model through `restrict_file_permissions`; and a real Windows PowerShell test that runs the shipped decode fragment with the input reader forced to cp437, cp850 and cp1252.
- `tests/unit/test_b3_acl.py`: capture test asserts the encoded ASCII input and the codec; new real-OS staged test (ASCII and non-BMP names) that applies twice, compares the owner before and after, and reports each stage's detail.
- `tests/unit/test_secrets.py`: probe capture test asserts the encoded ASCII input and the codec.
- `tests/unit/test_b3_cluster_smoke.py`: `RuntimeDouble` now calls `hold(service)` (default is the same 30 ms sleep, so every other test is unchanged) and an `overlap_timeout` attribute; new `SampleGatedRuntimeDouble` keeps a request active until the launcher's own observation thread has read it active (probe worker threads' before/after snapshots deliberately do not open the gate; without that rule all 10 cases failed); `run_double` takes `double_class`. `test_probe_setting_override_applied` (all 10 cases) uses the gated double with 30-120 s bounds, deadline override 25.0 (still non-default), and a failure message that shows per-service observation. New `test_gated_probe_observation_is_independent_of_the_sampling_interval` (interval 0.4 s against a 30 ms window).

### Sibling sweep (Class A and Class B)

- Every `subprocess` call in `src/` was enumerated (AST test `test_native_tool_sweep_has_no_other_text_transport_to_native_tools`). Text `input=` exists only at the two PowerShell sites, both fixed. Other text-mode calls are output-only ASCII readers: `llama_build.py` (`git rev-parse HEAD`) and `qwen_smoke.py` (`nvidia-smi` CSV). Editor and SAM worker pipes are binary framed (`sys.stdin.buffer`). `llama_build.py` passes paths on the command line through CreateProcessW (wide, code-page-independent) and `taskkill` takes only a PID. No `icacls` or other native ACL tool is invoked from `src/`; `icacls` appears only in test cleanup with wide arguments. `windows_acl_adapter.py` itself starts no process.
- Output direction: replies are an SDDL string and a SID; the explicit ASCII codec with `replace` cannot forge a match (the structure checks and the validator still decide) and cannot crash a successful run on a localized stderr.
- Class B siblings: the other two native ACL reads (`SecretLoader._read_windows_security` and the test-only `_restore_inherited_windows_acl`) only read or reset; no other `Set-Acl`, `SetOwner`, `SetAccessControl` or `takeown` exists in `src/`.
- Python-level class members: `SecretLoader._windows_sddl_is_restricted` already accepts the current SID, SY, BA, S-1-5-18, S-1-5-32-544 as owner and refuses everything else; tables added for accepted owners and for WD, BU, AU, a foreign SID, S-1-5-32-545 and LS.

### Checks (all with the canonical `.venv` read-only, `-s`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONNOUSERSITE=1`, `PYTHONPATH=<worktree>\src`, TEMP/TMP/MYPY_CACHE_DIR under `<worktree>\.tmp\`; import origin asserted as `<worktree>\src\image_correction\__init__.py`; at most 2 pytest workers)

| Check | Command (abridged) | Result | Class |
|---|---|---|---|
| ruff check | `python -s -m ruff check --no-cache src tests scripts` | All checks passed (one import-order fix in `secrets.py`) | static |
| ruff format | `python -s -m ruff format --no-cache --check src tests scripts` | 444 files already formatted | static |
| flake8 | `python -s -m flake8 src tests` | no findings | static |
| mypy | `python -s -m mypy` (CI scope) | Success: no issues found in 172 source files | static |
| Delta tests, 32 files (every test file importing `secrets`, `b3_cluster_smoke` or `windows_acl_adapter`, plus all `test_b3_*` and the new file) | `python -s -m pytest -q -p no:cacheprovider -n 2 <32 files>` | 2120 passed, 8 skipped, 1 failed in 360 s | unit, mock_contract, CPU live (real Windows PowerShell/DACL) |
| New transport file | `pytest -n 2 tests/unit/test_powershell_path_transport.py` (inside the delta run) | 100 tests collected, all passed | unit, CPU live |
| Timing test, 3 repeats with 16 busy processes | `pytest -n 2 tests/unit/test_b3_cluster_smoke.py -k probe_setting_override_applied` | 10 passed in about 6.6 s, 3 of 3 | mock_contract |
| Hypothesis explore | `pytest --hypothesis-profile=explore -k property` | 1 passed (2000 examples) | unit |
| Gate step | the workflow's own `python -c` string | exit 0 | unit |

- The one failure, `tests/unit/test_cli.py::test_doctor_reports_project_environment_without_checking_secret_values`, is environmental: `_doctor` requires `<project_root>/.venv`, and a worktree reuses the canonical `.venv`, so it raises `ProjectPathError`. It touches none of the changed modules. Not run on `main` here (reasoned, not reproduced there); CI is the canonical run.
- The 16-core machine barely loads the timing test, so the determinism claim rests on construction (a request cannot end before it is sampled) and on the 0.4 s sampling-interval test, not on load.

### Targeted mutants (10, each run only with its focused tests, 2 workers; all restored, working tree verified)

| # | Mutant | Focused tests | Result |
|---|---|---|---|
| M1 | payload is the raw path, no base64 | transport, b3_acl, secrets | killed (2 failed) |
| M2 | pipe codec `cp1252` | same | killed |
| M3 | `SetOwner($sid)` restored in the DACL script | transport, b3_acl | killed |
| M4 | `Set-Acl` restored in place of `File.SetAccessControl` | transport, b3_acl | killed |
| M5 | probe sends `str(path) + "\n"` | transport, secrets | killed |
| M6 | UTF-16 payload bytes | transport | killed |
| M7 | script decodes the bytes as cp1252 (`GetEncoding(1252)`) | transport, b3_acl | killed. A first `Encoding.Default` variant survived because this machine's ACP is UTF-8; the real-PowerShell test was changed to run the shipped decode fragment and the mutant to a code-page-independent decoder |
| M8 | newline dropped from the line | transport | killed |
| M9 | the gate opened by any thread (probe snapshots) | probe override test | killed (2 failed) |
| M10 | b3 site sends the bare path with the codec | transport, b3_acl | killed |

### not_run

Full suite (CI is canonical); the Windows and Ubuntu CI dispatch; any elevated-administrator or Administrators-owned real file (needs elevation, modelled by a labelled double; the real-OS test asserts the owner is unchanged); Ubuntu run of the new tests (the platform-neutral ones should run there, the Windows-only ones skip; unrun); `test_cli` doctor on `main`; GPU and live runs (none in scope).

### Configuration audit

No user-controlled value, profile, example, schema or default changed, so no `config.py` field or profile row applies; each row below is a changed operational value with its class.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Stdin framing: ASCII line, base64 of the UTF-8 path | none (project to own script protocol) | `encode_powershell_path` raises on a lone surrogate or non-text path | none | `test_unencodable_path_fails_closed_before_any_child_starts`, `test_non_text_path_is_refused`, `test_transport_property_ascii_single_line_exact_round_trip` | protocol-bound |
| Pipe codec `ascii` and error policy `replace` | none | asserted at both call sites | none | `test_every_powershell_call_site_sends_ascii_line_with_explicit_codec`, mutant M2 | protocol-bound |
| `POWERSHELL_READ_PATH` decode fragment | none | run by real PowerShell with a forced cp437, cp850 and cp1252 reader | none | `test_real_powershell_decodes_exact_path_under_a_hostile_input_code_page`, mutant M7 | protocol-bound |
| DACL write: protected DACL, current SID FullControl, no owner/group/audit write, `File.SetAccessControl` | none | validator `_windows_sddl_is_restricted` after every write; owner allowlist unchanged | none | `test_dacl_script_writes_only_the_protected_dacl`, `test_windows_restriction_writes_dacl_only_and_keeps_the_assigned_owner`, `test_restriction_keeps_the_assigned_owner_and_lets_the_validator_decide`, mutants M3, M4 | safety-bound |
| ACL probe timeout (`_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS`, 30 s), unchanged | none | unchanged | none | `test_windows_acl_probe_passes_only_the_path_through_stdin` (asserts 30.0), `test_windows_adapter_uses_stdin_and_bounded_checked_command` | safety-bound |
| Test fixture bounds (30/60/120 s, deadline override 25.0, interval 0.4 s, `gate_timeout_seconds` 60, `overlap_timeout` 1.0, hold 0.03) | none (test doubles) | gate timeout turns a never-sampling launcher into a failure | none | `test_probe_setting_override_applied` (10 cases), `test_gated_probe_observation_is_independent_of_the_sampling_interval`, mutant M9 | test-only |
| Workflow gate heading and rule text | none (CI step) | exact strings of AGENTS.md release 0.20 | `.github/workflows/cpu-ci.yml` | the step's own `python -c` run locally, exit 0 | test-only |

### Self-review (single-pass checklist)

Correctness: the transport is exact and bounded; the DACL write is idempotent (reproduced twice-apply). Edge and failure paths: lone surrogate, non-text path, missing script line (FromBase64String throws, nonzero exit, fail closed), localized non-ASCII stderr (replace). Security and secrets: no `.secrets/` access, dummy files only, no path on the command line, trusted resolver, isolated module path and working directory untouched, owner policy stays in the validator. Evidence binding: `secrets.py` and `windows_acl_adapter.py` changed, see the hash-scope note. Configuration audit: complete, none user-facing. Lifecycle: every real-ACL test restores inherited ACLs in `finally`; no service or GPU was started. Tests and docs: repository docs are untouched by design (intermediate attempt); the PM updates them at acceptance. API verification: `File.SetAccessControl`, `FileSecurity`, `SetAccessRuleProtection`, `Convert.FromBase64String` and `Text.Encoding.UTF8` were exercised on Windows PowerShell 5.1 on this machine; their documented behaviour was not re-read online.

### Evidence hash scopes

`src/image_correction/secrets.py` and `src/image_correction/windows_acl_adapter.py` are listed in the source hash scopes of `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` and `gemini_reference_smoke.py` (the brief names the FLUX/Qwen HTTP and served Images Edit scopes; the Gemini reference evidence scope lists them too, so it needs the same requalification check). `b3_cluster_smoke.py`, the workflow, the tests and the task file are in none of those lists.

## Handoff

- **Current status:** REVIEWING (implementation complete, awaiting PM triage and review; high-risk credential ACL path, so two reviewers per policy).
- **What was already done:** Class A fixed as a class at both sites with a shared ASCII/base64/UTF-8 transport and explicit pipe codec, proven by captured-bytes tests under hostile code pages plus real PowerShell with a forced cp437 reader; Class B changed to a DACL-only `File.SetAccessControl` write (owner untouched, `Set-Acl` removed after a reproduced `SeSecurityPrivilege` re-apply failure); the timing test made deterministic with a sample-gated labelled double; the workflow gate assertion updated. Static checks clean, delta tests green except one environmental worktree failure, 10 of 10 mutants killed.
- **What the next agent must do:** (1) PM triage and the required high-risk reviews (a fresh Opus 5.5 and a cross-family reviewer; Codex is unavailable until 2026-10-10, so a fresh Claude reviewer at least as strong as Sonnet, plus Gemini if available). (2) Commit, then dispatch Windows plus Ubuntu CI once and read the log. If `test_windows_restriction_writes_dacl_only_and_keeps_the_assigned_owner` or any real-ACL test still fails on the runner, its failure message names the stage (apply stderr, owner mismatch or the refused SDDL); report that evidence, because the runner cause of the first-apply failure is not proven. (3) Requalify the evidence reports bound to the four hash scopes that list `secrets.py` and `windows_acl_adapter.py`. (4) At acceptance update the docs and `tasks/LESSONS_LEARNED.md` (lessons below).
- **What must not be repeated:** the CI fix 1 work (PowerShell module isolation, decoder depth bounds); the full suite; any GPU or live run; widening fixture deadlines on the observation test (the failure is the sampling window, not a deadline); treating `Encoding.Default` as a hostile code page on this machine (its ACP is UTF-8, so such a mutant survives); `Set-Acl` for repeated DACL writes on a standard account.
- **Lessons learned (for `tasks/LESSONS_LEARNED.md`):**
  - Symptom: Windows-only tests passed locally and failed on the runner for non-ASCII paths. Root cause: a path crossed a process boundary as text in the ANSI and console code pages, which differ between machines. Prevention: transport text to a native child as an ASCII-only encoding (base64 of UTF-8) with an explicit codec on both pipe ends, and prove it with captured-bytes tests under several decoders, never by a local pass.
  - Symptom: `restrict_file_permissions` failed on the runner but not locally. Root cause: the local account differs from the runner account (standard versus elevated administrator), and `Set-Acl` on Windows PowerShell 5.1 needs `SeSecurityPrivilege` when re-applied to an already restricted file. Prevention: write only the section you need through the narrowest API (`File.SetAccessControl` with a protected DACL), never reassign the owner when the validator already allowlists the OS-assigned owner, and add a staged real-OS test that applies twice.
  - Symptom: a timing test widened its deadlines yet still failed on the runner. Root cause: it raced a 30 ms sampling window, not a deadline. Prevention: gate a labelled double on the observation it must produce, and make the gate open only for the observer that records it (a probe worker's own snapshot must not open it).

## Attempt 2 completion report (Claude Sonnet 5.5, tier 2 attempt 2, Claude-only mode)

Scope: the triaged review list T1-T4 on top of `bbcc99d`. No commit. Repository docs untouched by design (intermediate attempt).

### Root cause as found (T1, P1, reproduced by the reviewers)

One SID has two SDDL spellings. `Get-Acl().Sddl` (a Win32 converter) prints an account as an alias when it has one: built-in Administrator (RID 500) as `LA`, Guest (RID 501) as `LG`, LocalService `LS`, NetworkService `NS`, SYSTEM `SY`. `SecretLoader._windows_sddl_is_restricted` compared the current user only as the canonical `S-1-5-21-...-500` text, so a file whose owner and only ACE named the current RID-500 user as `LA` was refused. This is the best explanation of the runner's first-apply failure (`runneradmin` is probably RID 500), but it is reasoned, not proven, until CI prints `whoami /user` (T4).

Class: one identity compared as text in two spellings. Invariant chosen (fail-closed allowlist): the current user is trusted in exactly two spellings, the canonical SID and the token the same Win32 converter produces for that SID in the same probe; Python then checks that the token is a known alias whose SID shape matches the current SID. A bare alias that belongs to another account is never in any allowlist.

### Changes by file

- `src/image_correction/secrets.py`
  - `_read_windows_security` returns `(sddl, current_sid, current_token)`. The probe script starts with `$ErrorActionPreference='Stop'` (T3) and derives the token with `RawSecurityDescriptor::new('O:'+SID+'D:').GetSddlForm('Owner').Substring(2)`. It requires returncode 0, exactly three lines, `D:` in line 1 and a binding identity.
  - New `_current_identity_tokens(sid, token)` returns `{sid}` when token equals sid, `{sid, token}` when the token is in `_CURRENT_IDENTITY_ALIASES` and the SID matches that alias's shape (`fullmatch`), else `None`. A SID that fails `_SID_PATTERN` also yields `None`.
  - `_windows_sddl_is_restricted(sddl, sid, token)` refuses everything when the identity does not bind. The owner allowlist is `{*current, SY, BA, S-1-5-18, S-1-5-32-544}`; ACE trustees use the same current set plus the existing extra trustees.
- `.github/workflows/cpu-ci.yml` (T4): Windows-only step `Print runner account SID (diagnostic)` running `whoami /user`, before the test step.
- `tests/unit/test_windows_identity_binding.py` (new, T1): alias tables LA/LG/LS/NS/SY accepted for the right account; the same alias refused for every other current user (generated, no skips); non-binding identities refuse everything; the 3-line probe contract fails closed on 11 malformed replies (two lines, one line, empty, four lines, garbage token, `WD`, SID/token mismatch, canonical text as token, non-SID, no DACL, nonzero exit); the script asserts `Stop` and the derivation; the alias table matches only its own SID shape; a Windows-only test runs the shipped derivation through real PowerShell.
- `tests/unit/test_powershell_path_transport.py`, `test_b3_acl.py`, `test_secrets.py`, `test_ci_failure_invariants.py`, `test_b3_cluster_smoke.py`, `test_wp12_service_boundary.py`: 3-tuple mocks and unpacking, token argument in validator calls, third stdout line. The raw-SID runner models were updated. The staged real-OS test now also asserts the ACE is spelled `(A;;FA;;;{token})` and that the validator accepts it for the derived token.
- T2 fix: `test_restriction_keeps_the_assigned_owner_and_lets_the_validator_decide` now patches `secrets_module.os` as well as `driver.os` (both modules branch on the platform).

### Sibling sweep

- Spellings: owner and trustee, SID and alias, for LA, LG, LS, NS, SY. `BA`, `BU`, `AU`, `WD` are group aliases, never the current user; they stay literal in the allowlists and are refused as the current token (tested).
- Shape: `LA` matches only a domain SID ending in `-500`, not `-4-500` or `-5000` (tested); `_SID_PATTERN` uses `fullmatch`.
- Output contract: line count, token form, SID/token binding, empty and nonzero exit (11 cases).
- T2 class (a platform-simulating test must patch every dependent module): swept all tests that set `os.name` or patch `driver.os`. Only the owner test patched one module. Verified by running the affected files under a scratch plugin that forces `os.name == "posix"` for `secrets` and `b3_cluster_smoke` and deselects Windows-only tests (the Ubuntu shape): 173 passed, 2 failures that are simulation artifacts on untouched tests (`test_generated_material_restricts_every_sibling`, `test_secrets::test_loads_only_test_owned_single_line_secret` expect a mode that this Windows host reports as 0666); the owner test passes in this mode and fails with the mutant that removes the second patch (N9).

### Checks (canonical `.venv` read-only, `-s`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONNOUSERSITE=1`, `PYTHONPATH=<worktree>\src`, TEMP/TMP under `<worktree>\.tmp\tmp`; import origin asserted as `<worktree>\src\image_correction\__init__.py`; at most 2 pytest workers)

| Check | Result |
|---|---|
| `ruff check src tests` | pass |
| `ruff format --check` | 445 files already formatted |
| `flake8 src tests` | clean |
| `mypy` (CI scope) | clean |
| Delta tests, once: `pytest -q -p no:cacheprovider -n 2` over 33 files (every file importing `secrets`, `b3_cluster_smoke` or `windows_acl_adapter`, all `test_b3_*`, both new files) | 2170 passed, 8 skipped, 1 failed in 360 s |
| The one failure | `test_cli.py::test_doctor_reports_project_environment_without_checking_secret_values`, the known environmental worktree failure (unchanged by this attempt, also failed in attempt 1) |
| Ubuntu-shape run, simulated posix, affected files | 173 passed, 2 simulation artifacts (see sweep) |

### Targeted mutants (9, each run only with its focused tests; every mutant killed; files restored byte-exact)

Copied-tree note: `pyproject.toml` `pythonpath=["src"]` overrides `PYTHONPATH`, so mutants were applied in place on this worktree (its own `src` is the import origin; origin printed and asserted before each batch). A copied-tree run would need `-o pythonpath=<tree>` plus the same origin check.

| Mutant | Result |
|---|---|
| N1 validator ignores the derived token | KILLED |
| N2 alias accepted without SID binding | KILLED |
| N3 probe without `ErrorActionPreference='Stop'` | KILLED |
| N4 four-line reply tolerated (`>= 3`) | KILLED |
| N5 `LA` matches any RID | KILLED |
| N6 `WD` added to the current-user alias table | KILLED |
| N7 `_SID_PATTERN.match` instead of `fullmatch` | KILLED |
| N8 derived token not stripped of the `O:` prefix | KILLED |
| N9 owner test patches only the driver platform (T2) | KILLED (under the posix simulation) |

### not_run

- Full suite (CI is canonical).
- CI dispatch (PM).
- A real RID-500 or elevated account: no such account on this machine, so the runner path is covered by the real-converter test (SY/LS/NS, and RID 500/501 when `Get-LocalUser` can list them) and the staged real-OS test, not by a real RID-500 run.
- A real Ubuntu run (simulated posix plugin only, a model of the branch, not the platform).
- Replays of attempt 1 mutants M1-M10: their targets are unchanged.

### Configuration audit

| Value | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `_SID_PATTERN` (`S-1-<authority>-<1..15 subauthorities>`) | none | `fullmatch` in `_current_identity_tokens` | none | `test_current_identity_that_does_not_bind_refuses_everything` (malformed SIDs), mutant N7 | protocol-bound |
| `_CURRENT_IDENTITY_ALIASES` (SY, LS, NS, LA, LG with SID shapes) | none | the alias is used only when the SID matches its shape | none | `test_alias_table_matches_only_the_shape_each_alias_stands_for`, `test_alias_that_belongs_to_another_account_is_refused`, mutants N2, N5, N6 | safety-bound |
| Probe `$ErrorActionPreference='Stop'` | none | script prefix and nonzero exit refused | none | `test_probe_script_stops_on_error_and_derives_the_sddl_spelling`, mutant N3 | safety-bound |
| Probe output contract (3 lines) | none | exact line count, `D:` present, identity binds | none | `test_probe_output_contract_fails_closed` (11 cases), mutant N4 | protocol-bound |
| Owner allowlist `{*current, SY, BA, S-1-5-18, S-1-5-32-544}` | none | unchanged policy, current set now bound | none | `test_current_user_in_alias_spelling_is_accepted_as_owner_and_ace`, mutant N1 | safety-bound |
| Workflow `whoami /user` diagnostic | `.github/workflows/cpu-ci.yml` | Windows-only `if` | the workflow | none (prints only) | test-only |

No user-controlled setting was added or changed, so no configuration key, profile or override test applies. The 30 s probe timeout and the other attempt 1 rows are unchanged.

### Self-review (single-pass checklist)

Correctness: the token comes from the same Win32 conversion as the file SDDL, and Python validates its binding to the SID shape, so neither side trusts an unbound alias. Edge and failure paths: malformed, short, long and nonzero replies, a token for another account, empty and mixed-case tokens all refuse. Security and secrets: no `.secrets/` access, dummy files only, no path on the command line; the validator is stricter than before for non-binding identities and wider only by the derived alias of the current user. Evidence binding: see below. Configuration audit: complete, none user-facing. Lifecycle: no service or GPU started; the staged real-ACL tests restore inherited ACLs in `finally`. Tests: every changed line has a killed mutant. Docs: untouched by design. API verification: `RawSecurityDescriptor.GetSddlForm('Owner')` and `Get-Acl().Sddl` were exercised on Windows PowerShell 5.1 on this machine through the real-converter test; their documented behaviour was not re-read online.

### Evidence hash scopes

`src/image_correction/secrets.py` changed again and is listed in the source hash scopes of `flux2_private_http.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` and `gemini_reference_smoke.py`. `windows_acl_adapter.py` is unchanged in attempt 2 (its attempt 1 change stays in the same four scopes). `b3_cluster_smoke.py` is in none of them. The workflow, tests and task file are in none.

## Attempt 2 handoff

- **Current status:** REVIEWING (T1-T4 fixed, awaiting PM triage and the delta re-review; high-risk credential ACL path).
- **What was already done:** the identity class fixed at its root (derived SDDL token plus strict binding, no bare alias accepted), the probe made fail-stop, the Ubuntu owner test fixed and the platform-simulation class swept, a Windows-only `whoami /user` diagnostic step added, tests written as tables and killed by 9 mutants; lint, mypy and the delta tests green except the known `test_cli` doctor failure.
- **What the next agent must do:** (1) Re-review only the delta of attempt 2 (T1-T4 and the changed lines); the PM merges both reviewers' lists first. (2) Commit, then dispatch Windows plus Ubuntu CI once and read the log, including the `whoami /user` line: if the runner SID ends in `-500` the T1 cause is confirmed; if not, the first-apply failure still has an unproven cause and the staged real-OS test's stage message names it. (3) Requalify the evidence reports bound to the four hash scopes that list `secrets.py`. (4) At acceptance update the docs and `tasks/LESSONS_LEARNED.md` (lessons below).
- **What must not be repeated:** the full suite; attempt 1's transport, DACL and timing work; trusting an alias or a text spelling of the current user that the probe did not derive; a Windows-simulating test that patches only one of the modules that branch on the platform; a copied-tree mutant run without `-o pythonpath=<tree>` and an import-origin check.
- **Lessons learned (for `tasks/LESSONS_LEARNED.md`):**
  - Symptom: a restricted file owned by the current user was refused on the runner. Root cause: one SID has two SDDL spellings (`LA` versus `S-1-5-21-...-500`) and the validator compared text. Prevention: derive every spelling from the same converter that renders the data, bind it to the SID shape in Python, never accept a bare alias, and test with an alias table for the right and the wrong account.
  - Symptom: a test that simulated Windows passed locally and failed on Ubuntu. Root cause: it patched the platform in one module while another dependent module still saw the host OS. Prevention: patch every module that branches on the platform, and run affected tests under a simulated other-platform plugin before handoff.
  - Symptom: a copied-tree mutant tested the wrong source. Root cause: `pyproject.toml` `pythonpath=["src"]` overrides `PYTHONPATH`. Prevention: pass `-o pythonpath=<tree>` and assert the import origin first.
