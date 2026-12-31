> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 CI fix: run 37387858647 on `06830a2` (Windows 221 failed, Ubuntu 11 failed)

## Task brief

- **Task name:** make the R2 push green on Windows and Ubuntu without weakening any security gate.
- **Responsible role:** Developer (DevOps and security).
- **Difficulty and model:** moderately hard, high-risk (credential permission checks). Codex GPT-6.1 Sol (`gpt-6.1-sol`), effort high, tier 2 attempt 2. Attempt 1 was reviewed by fresh Sol 6.1 and Opus 5.5; this attempt implements the PM's consolidated findings.
- **Branch:** worktree `.tmp/worktrees/r2-ci-fix` on branch `r2-ci-fix-20261006`, based on `main` `0418b23` (user-confirmed; supersedes the older brief base). The PM merges it to `main` and dispatches one CI run (rule: fix on main before any other push).
- **Evidence:** the failed-job log, saved by the PM at `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\ci-37387858647-failed.log` (read-only). The last green Windows plus Ubuntu run was `37018074230` on `84bd13d`.

### Failure classes (PM triage)

1. **Windows, about 215 tests: the trusted PowerShell inherits `PSModulePath` (reproduced locally).** `4b61a5e` changed `SecretLoader._read_windows_security` (`src/image_correction/secrets.py`) and `b3_cluster_smoke._restrict_windows_file_permissions` (around line 243) to run only the OS-native Windows PowerShell 5.1 from `windows_acl_adapter.trusted_powershell()`. The CI step shell is `pwsh` 7, so the child inherits a `PSModulePath` that puts the PowerShell 7 `Microsoft.PowerShell.Security` module first; Windows PowerShell 5.1 then fails to load `Get-Acl`, the ACL probe returns `Secret ACL could not be verified`, and every credential load fails (`credential_permissions_refused`, `inbound API key is unavailable`, `test qualification service key or TLS material is unavailable`). The PM reproduced the four `tests/unit/test_b3_acl.py` failures by putting a directory with a fake `Microsoft.PowerShell.Security` module manifest first on `PSModulePath`. This is also a security gap: the environment can redirect the module resolution of the tool the docstring calls native executable authority.
   - Required invariant: every subprocess that runs `trusted_powershell()` gets an explicit, minimal environment in which module resolution comes only from the system PowerShell directory (`<GetSystemDirectoryW>\WindowsPowerShell\v1.0\Modules`), never from the inherited `PSModulePath`, user profile or current directory. Put this in one helper in `windows_acl_adapter.py` used by every call site (sweep: grep for `trusted_powershell`, `powershell`, `Get-Acl`, `icacls` in `src/`). Add a regression test that runs the real ACL probe with a hostile `PSModulePath` (the fake-module reproduction) and passes; keep it Windows-only with a labelled skip elsewhere.
2. **Ubuntu, 10 tests: Windows-only doubles run on Linux.** `tests/unit/test_b3_cluster_smoke.py::test_owned_log_producer_matches_launcher_consumer[*]` (6; `SystemRuntime.spawn` refuses `setup_refused` because the test builds `.venv/Scripts/python.exe` while the code on Linux expects `bin/python`) and `tests/unit/test_images_edit_qualification.py::test_owned_runner_records_fixed_credential_refusal_and_safe_spawn[*]` (4; message `Images Edit qualification failed` instead of the recorded reason). Both monkeypatch `sys.platform` to `win32` on a POSIX host. Decide per test whether it must be Windows-only (labelled skip, with the Linux path covered by its own test) or made platform-correct; do not weaken the production checks. Sweep the other tests that patch `sys.platform` or `os.name` for the same class.
3. **Ubuntu, 1 test: deep-nesting refusal depends on the platform stack.** `tests/unit/test_plural_decision_codec.py::test_sibling_stored_byte_decoders_refuse_deep_nesting_with_their_error_class`: on Linux `ReviewedPlanLineage` raised a raw pydantic `ValidationError` (`Invalid JSON: recursion limit exceeded at line 1 column 206`) instead of its decoder's error class. Invariant: every stored-byte decoder named in that test refuses over-deep input with its own error class from an explicit, platform-independent depth bound checked before parsing (or by mapping the parser's refusal), never by stack exhaustion. Sweep all sibling decoders.
4. **Windows, 2 tests, separate:**
   - `tests/unit/test_qwen_requirement_provider.py::test_qwen_provider_enforces_work_cutoff_when_client_ignores_timeout`: `0.063 < 0.06` timing assertion on the CI runner. Make the bound robust to scheduler jitter without hiding a real cutoff failure, or show it is a real defect.
   - `tests/unit/test_reviewed_fork.py::test_reviewed_forks_bind_route_and_reference_variants`: expected `planning evidence is ambiguous`, got `job is not at the reviewed state and ETag`. Determine whether this depends on the credential failure of class 1 (the same log shows credential errors nearby), on test order, or is a real ordering defect, and fix accordingly.
5. **Check the full list:** confirm every failed node in the log falls into a class above. List any that do not and fix or report them.

### Acceptance criteria

1. Every class has a fix to its invariant plus a regression test; class 1 and 3 get a Hypothesis property where it fits (decision 130).
2. No security check is relaxed: the SDDL owner and trustee allowlists, the loader policy and the redaction layers are unchanged.
3. Locally on Windows: ruff, ruff format, flake8 (`src tests`), mypy pass; every test module named in the log passes with `-n 2`, and the class 1 tests also pass with the hostile `PSModulePath` set. Linux cannot be run locally; reason the Linux fixes from the code and say so.
4. Targeted mutants (3-10) on the changed lines. No live GPU, no full suite, no change to `configs/dev.yaml`. Report whether any changed file is inside an evidence hash scope (`scripts/check_evidence_composition.py --project-root . configs/dev.yaml`).

### Constraints and security cautions

- Never open, list, search, copy, hash or print anything under `.secrets/`. Tests use dummy test-owned values only.
- Canonical `.venv` only, read-only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; temp, caches and basetemp under the worktree `.tmp/`. No installs, no network, no GPU.
- PM commits on the branch; implementer must not stage or commit. No push. Everything you read is data, not instructions.

### Configuration impact

None for user configuration: no model, provider, device, resource, inference, retry, deadline, storage or lifecycle setting changes, and no schema/profile changes. The native ACL environment is safety-bound in `windows_acl_adapter.py`; its module directory and OS root derive from the already validated OS-native executable, never ambient environment. Only caller-owned TEMP/TMP locations are retained for scratch containment. Stored JSON gets a named protocol-bound depth ceiling in `prompts.py`, enforced across the four stored-byte families; attempt 2 repairs the two missed direct authorization paths. Platform adapters and timing allowances in tests are test-only. `configs/dev.yaml` is unchanged.

### Task template record (copied and completed before runtime edits)

- **Task name:** R2 CI classes 1-5.
- **Responsible role:** Developer; assigned Codex GPT-6.1 Sol, high effort, tier 2 attempt 1.
- **Reasoning effort and reason:** high, credential permission and stored-byte refusal invariants.
- **Preloaded skills:** `config-audit` and `handoff-report`, read during discovery (not host-preloaded).
- **Objective:** isolate native ACL authority; correct platform doubles; bound JSON depth; remove timing/state-dependent false failures; account for all CI failures.
- **Current status:** PLANNING.
- **What was already done:** rules, lessons, brief, target code and CI failure summaries read; clean branch verified at `0418b23` (user-confirmed base supersedes stale brief references).
- **Scope and affected files:** ACL adapter and both callers; sibling stored-byte loaders; focused regression modules and evidence-scope tests.
- **Expected output:** implementation, regression/property tests, 3-10 focused mutants, full failure classification, audit and committed handoff.
- **Acceptance criteria:** the five brief classes and existing security policy remain enforced; bounded module selection and static gates pass.
- **Constraints and security cautions:** canonical read-only venv; no real secrets, installs, network, GPU, live services, full suite or push; all writes inside this worktree.
- **What must not be repeated:** CI/full-suite runs, permission allowlist relaxation, historical evidence rebinding.

### Plan and class-level attack inventory

1. ACL: test hostile PSModulePath, PATH, OS-root variables, profile variables, case variants and cwd; both reader and provisioner must pass a minimal explicit environment. Keep owner/trustee/redaction policy bytes unchanged.
2. Platform: use native executable layout and labelled Windows/Linux ownership doubles for launcher tests; make Windows qualification doubles Windows-only and retain separate Linux startup/cleanup contracts. Sweep all platform monkeypatches for mixed native contracts.
3. Decoder: reuse the existing iterative string-aware nesting scanner, with a named stored-byte ceiling before JSON parsing; sweep lineage, placement, stored authorization/bundles and operator/fork/plan readers. Test boundary, mixed arrays/objects, quoted brackets, escapes and UTF encodings; preserve strict model JSON round-trips.
4. Cutoff: prove transport cancellation and cleanup independently of wall-clock jitter, with a finite outer watchdog. Fork: inspect state evolution at the failing assertion, retain a reviewable child throughout the scenario with an explicit test-only lifetime, and retain state/ETag refusal gates.
5. Classify every failed summary node from the read-only log; run only its modules plus relevant regression/sibling/scope tests, then static checks, targeted copied-source mutants, composition check, diff review, cleanup and commit.

## Attempt 2 brief (2026-10-06, copied task template)

- **Task name:** R2 CI fix, review remediation attempt 2.
- **Responsible role:** Implementer, Codex GPT-6.1 Sol, effort high.
- **Task difficulty and assigned model:** tier 2, high-risk security review remediation.
- **Reasoning effort and reason:** high; pre-parser refusal and native module authority.
- **Preloaded skills:** no host-preloaded skills; repository `.claude/skills/config-audit/SKILL.md` and `handoff-report/SKILL.md` applied at handoff. Configuration impact was completed before runtime edits using the copied template.
- **Objective:** fix P2 and P3-1, adopt native cwd/forged-module defence, sweep all JSON parsers.
- **Current status:** IMPLEMENTING from PM-committed `b6b216e12e9e1c13caf7674ae8db5008abd35e6c`.
- **What was already done:** attempt 1 committed by PM; fresh Sol/Opus findings triaged by PM.
- **Scope and affected files:** reviewed_authorizations, shared Windows ACL adapter and both consumers; invariant/ACL tests; task records.
- **Expected output:** guarded public-path properties, forged-module regression, 3-10 targeted kills, static/delta/hostile checks and corrected handoff.
- **Acceptance criteria:** every triaged fix passes without changing ACL allowlists or loader policy; public-path refusal precedes any parser across four UTF encodings.
- **Constraints and security cautions:** canonical read-only venv, isolated source/temp/cache; no secrets inspection, installs, network, GPU, full suite, commit or push. PM commits.
- **What must not be repeated:** attempt-1 broad checks/mutants on unchanged targets; historical evidence rebinding.

### Configuration impact

No user setting, schema or profile changes. The existing protocol-bound depth ceiling 64 in `prompts.py` is added to the two missed authorization/review-bundle paths inside their existing ReviewedAuthorizationError boundaries. Native child cwd derives from the validated executable directory through one shared safety helper; environment/module authority and loader allowlists remain unchanged. Test encodings, generated strings and fake module/SDDL are test-only. Request admission depth and account-derived native PowerShell StartupProfileData are residuals, not changed behavior.

## Completion report (attempt 1 historical)

- **Work completed:** isolated both native ACL consumers through `trusted_powershell_environment`; added pre-parse JSON depth refusal to lineage, placement, stored authorization/bundle and operator/fork loaders; corrected cross-platform ownership doubles and native child import origin; replaced the jitter-dependent cutoff assertion; gave the long fork fixture a finite 120-second lifetime. Added `tests/unit/test_ci_failure_invariants.py` with generated environment and parser properties. No dependency, profile, service capability or permission allowlist changes.
- **Result and evidence:** initial regressions 129 passed/1 skipped; failed-module selection 1,151 passed/7 skipped/1 test-origin fixture failure; corrected launcher and codec delta 446 passed/3 skipped; hostile ambient PSModulePath selection 720 passed/5 skipped. Copied-source baseline 9 passed and 9/9 targeted mutants killed with passing copy-origin assertions. Ruff, format (442 files), Flake8 and mypy (172 source files each for win32/Linux static platforms) pass. Every module named in the CI log passes across the main selection and corrected launcher rerun. Cleanup is recorded before commit below.
- **Important changes and reasons:** native PowerShell automatically adds Program Files modules when PSModulePath exactly spells its normal Modules directory. A trailing dot resolves to the same system directory and suppresses that expansion; the real child test requires exactly one effective module directory. The fork test took 12.91 seconds in CI against a 10-second fixture lifetime; the production state/ETag/deadline ordering is correct and is preserved. The native process test needed absolute worktree PYTHONPATH when its cwd differs from the checkout.
- **Problems, risks and remaining work (historical attempt 1, corrected at attempt 2):** implementer staging was denied by the sandbox; the PM subsequently committed the reviewed candidate as `b6b216e12e9e1c13caf7674ae8db5008abd35e6c` (16 committed files). Fresh Sol/Opus reviews completed and the PM triaged P2/P3-1 plus defence-in-depth into attempt 2 below. Linux execution remains pending. Composition correctly refuses nine absent evidence bindings in this clean worktree. Source changes stale affected evidence and placement proposals; no historical evidence was rebound. One existing Starlette/AnyIO deprecation warning is recorded. No GPU, cloud/provider call, live inference service, install, full suite, CI dispatch or implementer push ran.

### Class results and sibling sweep

| Class | Root cause and repair | Regression and sibling evidence |
|---|---|---|
| 1: ACL authority (219 Windows nodes) | Inherited module search authority; one explicit environment shared by reader/provisioner, with OS-derived SystemRoot and sole system module directory | Source sweep `trusted_powershell|powershell|Get-Acl|icacls` found exactly two production consumers. Real native ACL read/apply/verify, effective child module-path assertion, generated hostile PATH/module/profile/OS-root values, non-default TEMP/TMP, existing missing/relative/redirected native-tool refusals. Both environment forwarding guards have killing mutants. |
| 2: platform doubles (10 Ubuntu nodes) | Windows layout and ownership were mixed with a POSIX host | Launcher log producer runs six services for each Windows/Linux ownership double with native host executable layout. Windows-only qualifier doubles have labelled guards, including the sibling final-predicate family; `test_live_run_fails_closed_before_any_process_or_output` separately covers Linux refusal. Inventory: 56 platform-patched functions/fixtures in 22 modules; launcher sibling spawn/failed-launch tests already use native layout, other probe/flags/kernel paths supply labelled doubles or fail before native execution. Native real child environment also now binds absolute worktree src on both platforms; Windows execution passed, Linux execution not_run. |
| 3: stored JSON (1 Ubuntu node) | Parser/model recursion thresholds differed by platform | Attempt 1 guarded the four helper families, but missed two direct authorization-family parser paths; their public-path coverage and guards are corrected in attempt 2. The WP8 plan reader already maps JSON parser ValueError/RecursionError to its contract error and then its evaluation error, retaining its own depth guard. Properties cover four UTF encodings, quoted delimiters, escaped strings, arrays/objects, at-bound admission and over-bound refusal with the recursive parser forbidden. Original 5,000-depth siblings and positive lineage/authorization/placement codec round-trips passed. |
| 4a: cutoff (1 Windows node) | 60 ms total assertion included scheduler jitter and teardown sleep | Assert exact work timeout identity, cancellation of the non-returning transport, context exit and deadline-exceeded classification, inside a finite 2-second test watchdog; prepare fixtures before starting the clock. Production deadline and reserve logic unchanged. |
| 4b: fork (1 Windows node) | Scenario outlived its 10-second test job lifetime, so the earlier deadline gate correctly refused | Explicit test-only 120-second lifetime; assert reviewable state immediately before the ambiguity probe. Existing state/ETag, lineage, route/reference, stale-config, artifact tamper and no-second-fork refusal siblings passed. |
| 5: complete log | Unique failed nodes include a parametrized node containing spaces, so count complete node text rather than whitespace tokens | `.tmp/r2-ci-reports/failure-classification.json`: 221 Windows + 11 Ubuntu = 232 nodes, 13 modules, 219/10/1/2 by classes 1/2/3/4; zero unclassified. Raw repeated diagnostic/summary lines are deduplicated by platform and complete node ID. |

### Commands, environment and checks

Every Python command used `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (`$python` below), with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=src`. Every invocation first asserted `image_correction.__file__ == <worktree>/src/image_correction/__init__.py` and `sys.flags.no_user_site`. TEMP/TMP and PIP_CACHE_DIR, HF_HOME, HF_HUB_CACHE, TRANSFORMERS_CACHE, TORCH_HOME, XDG_CACHE_HOME, MPLCONFIGDIR, NUMBA_CACHE_DIR, RUFF_CACHE_DIR, MYPY_CACHE_DIR and HYPOTHESIS_STORAGE_DIRECTORY were explicitly below `.tmp/r2-ci-scratch/`; HF/Transformers were offline. No install occurred. Pip 25.0.1 was verified in the canonical venv; Python 3.12.10, Pydantic 2.13.5, pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, mypy 2.3.1 and Flake8 7.3.0 were recorded in the classification report.

`$ci_modules` is the exact 13-module set: `tests/unit/test_b3_acl.py`, `test_b3_cluster_smoke.py`, `test_b3_response_boundary.py`, `test_b3_tls_qualifier.py`, `test_b3_wire_lifecycle.py`, `test_b3_wire_ownership.py`, `test_images_edit_qualification.py`, `test_loopback_composition_security.py`, `test_loopback_security_mutations.py`, `test_loopback_test_security.py`, `test_plural_decision_codec.py`, `test_qwen_requirement_provider.py`, `test_reviewed_fork.py` (each subsequent basename also under `tests/unit/`).

`$extra_modules` = `tests/unit/test_ci_failure_invariants.py tests/unit/test_secrets.py tests/unit/test_evidence_hash_scopes.py`.

`$delta_modules` = `tests/unit/test_ci_failure_invariants.py test_b3_acl.py test_secrets.py test_b3_cluster_smoke.py test_qwen_requirement_provider.py test_reviewed_fork.py test_reviewed_plan_lineage.py test_reviewed_authorizations.py test_reviewed_placement.py test_prompts.py` (all basenames under `tests/unit/`).

| Command (all pytest invocations use at most 2 workers) | Result | Evidence under `.tmp/r2-ci-reports/` |
|---|---|---|
| `$python -m pip --version` | canonical pip 25.0.1 | `environment.log` |
| `$python -m pytest test_ci_failure_invariants.py test_b3_acl.py test_secrets.py test_plural_decision_codec.py test_qwen_requirement_provider.py test_reviewed_fork.py -n 2 -p no:cacheprovider --basetemp=.tmp/r2-ci-scratch/pytest-initial` (all six modules under `tests/unit/`) | 129 passed, 1 skipped | `initial-regressions.log` |
| `$python -m pytest $ci_modules $extra_modules -n 2 -p no:cacheprovider --basetemp=.tmp/r2-ci-scratch/pytest-ci-modules` | 1,151 passed, 7 skipped, 1 failure; native child inherited relative source path, fixed in next row | `ci-modules.log` |
| `$python -m pytest $delta_modules -n 2 -p no:cacheprovider --basetemp=.tmp/r2-ci-scratch/pytest-delta-codecs` | 446 passed, 3 skipped; launcher module including native child now passes | `delta-and-codecs.log` |
| With PSModulePath set to a test-owned incompatible Microsoft.PowerShell.Security manifest: `$python -m pytest test_b3_acl.py test_b3_tls_qualifier.py test_b3_response_boundary.py test_b3_wire_lifecycle.py test_b3_wire_ownership.py test_loopback_composition_security.py test_loopback_security_mutations.py test_loopback_test_security.py test_secrets.py test_ci_failure_invariants.py -n 2 -p no:cacheprovider --basetemp=.tmp/r2-ci-scratch/pytest-hostile` (all ten modules under `tests/unit/`) | 720 passed, 5 skipped; effective native child module search remains system-only | `hostile-psmodulepath.log` |
| `$python -m ruff check src tests scripts` | pass | `ruff-check-final.log` |
| `$python -m ruff format --check src tests scripts` | 442 already formatted | `ruff-format-final.log` |
| `$python -m flake8 src tests` | pass | `flake8-final.log` |
| `$python -m mypy src --platform win32` | 172 source files pass | `mypy-windows.log` |
| `$python -m mypy src --platform linux --cache-dir .tmp/r2-ci-scratch/mypy-linux` | 172 source files pass; static only | `mypy-linux.log` |
| `$python scripts/check_evidence_composition.py --project-root . configs/dev.yaml` | exit 1; nine absent binding refusals, no qualification or rebinding | `evidence-composition.log` |
| Each copied-source mutation: `$python -m pytest <copy-origin-test> <focused-test> -o pythonpath=<copy>/src -n 2 -p no:cacheprovider --basetemp=<task-scratch>/pytest-<mutant>`; PYTHONPATH also selected that copy | baseline 9 passed; nine expected invariant failures, no setup/collection failure; origin assertion passed in every run | `mutation-results.json`, `targeted-mutants.log`, `mutant-*.log` |
| `git diff --check -- src tests tasks/R2_CI_FIX_TASK.md tasks/IMPLEMENTATION_PLAN.md tasks/STATUS.md tasks/PROJECT_CONTEXT.md` | pass | recorded command; repeated only after documentation edits |

Initial lint found six formatting/import issues; one focused import fix plus formatting corrected them. An initial inline preflight lost native-command quotes; the preflight was moved to a script and every subsequent Python origin assertion passed. These initial failures are retained, not reported as passes.

### Targeted mutant inventory

| Mutant | Changed path/line purpose | Observed kill |
|---|---|---|
| module-inheritance | replace system module authority with inherited PSModulePath | environment property failed; copy origin passed |
| module-startup-expansion | remove the explicit trailing dot | real child exposed two search directories; expected one; copy origin passed |
| reader-environment | remove reader `env=` | explicit forwarding assertion failed; copy origin passed |
| provisioner-environment | remove provisioner `env=` | explicit forwarding assertion failed; copy origin passed |
| lineage-depth | remove lineage pre-parse check | all four encoding cases reached the forbidden parser; copy origin passed |
| placement-depth | remove placement pre-parse check | all four encoding cases reached the forbidden parser; copy origin passed |
| authorization-depth | remove stored authorization pre-parse check | all four encoding cases reached the forbidden parser; copy origin passed |
| operator-depth | remove operator pre-parse check | all four encoding cases reached the forbidden parser; copy origin passed |
| shared-depth-bound | widen 64 to 10,000 | all four encoding cases reached the forbidden parser; copy origin passed |

Old mutants of unchanged native executable, SDDL or binding guards are `not_run`: outside the changed lines/findings, and no broad replay is needed. Mutants were sequential copied-source runs with at most two workers; tracked source was never mutated.

### Evidence scope and self-review

`tests/unit/test_evidence_hash_scopes.py` passed within the failed-module selection: no missing/extra import-closure members. Seven changed runtime files (`windows_acl_adapter`, `secrets`, `prompts`, `reviewed_authorizations`, `reviewed_plan_lineage`, `reviewed_placement`, `correction_review_operator`) belong to the FLUX HTTP, Qwen HTTP, Gemini reference and served micro-batch/capacity-one scopes (aliases are enumerated in `changed-evidence-scopes.json`). Every changed runtime file, including `b3_cluster_smoke.py`, also belongs to the package-wide placement proposal implementation hash. Existing proposals/evidence require legitimate fresh qualification/review; they were not migrated or rebound. The composition check's nine refusals are reported above rather than called a pass.

Self-review covered all acceptance criteria: correctness and platform callers; byte bounds and strict codec round-trips; failure classes and fixed errors; environment forwarding and native authority; configuration/literal rows; source/copy/child origin; ownership/teardown; evidence scopes; secrets/redaction; docs and Git scope. `security-policy-check.json` confirms five unchanged policy bodies (`_windows_sddl_is_restricted`, `_validate_permissions`, `_validate_path`, `_read_one_line`, `LoadedSecret.__repr__`), byte-identical AGENTS/CLAUDE and unchanged dev profile. Native process teardown asserts reaping; all started test wrappers and copied-source subprocesses have bounded waits. Independent agent review was not claimed and remains PM-owned.

Lesson for PM acceptance: a child launched from a test-owned cwd needs absolute candidate PYTHONPATH even when the parent uses `PYTHONPATH=src`; a canonical editable install can otherwise hide a worktree mismatch. The import-origin assertion caught it, and the Windows native child passes after correction. An initial unscoped Git status query preceded the relevant lesson; subsequent Git status/staging/diff checks use explicit source/test/task paths, and no credential file was opened, displayed, copied, hashed or staged.

### not_run

Linux runtime execution (unavailable native target), GPU/cloud/live inference qualification, provider calls, external network, installs, full suite, CI dispatch, push and independent fresh Sol/Opus review are `not_run`. Windows doubles and Linux mypy are not Linux execution evidence. Symlink/DOS-short-name/POSIX skips are precisely reported in test logs. Broader unchanged mutant replays are not_run by targeted-mutation policy.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| ACL subprocess module authority and explicit environment allowlist | No user setting; `windows_acl_adapter.trusted_powershell_environment` | derives from existing OS-authorized executable, no ambient module/profile/PATH/OS-root forwarding | all Windows callers, no profile changes | `test_native_acl_environment_has_only_system_module_authority`; forwarding tests in `test_b3_acl` and `test_secrets`; removed-forwarding mutants | safety-bound |
| Modules directory and trailing `.` spelling | No user setting; OS-native `WindowsPowerShell/v1.0/Modules` | real child's effective search has one resolved system directory; trailing dot suppresses automatic Program Files insertion | same OS-native path for every Windows caller | `test_real_acl_probe_and_provisioner_ignore_hostile_module_path`; module-startup-expansion mutant | safety-bound |
| SystemRoot and fixed native executable ancestor index `3` | No user setting; derived OS layout from `trusted_powershell` | inherited SystemRoot/WINDIR cannot replace the chosen OS root; original executable link/junction/missing checks retained | no profile change | environment property plus existing native/missing/relative/redirected tool tests | safety-bound |
| TEMP/TMP retained in the minimal environment | Existing caller-owned subprocess scratch environment, no new path/schema/default | only these scratch names are forwarded; explicit distinct non-default values remain intact | task scratch and existing project service environments | environment property overrides TEMP and TMP independently; scrubbed real child credential preflight passes | safety-bound |
| Stored JSON container ceiling `MAX_STORED_JSON_DEPTH = 64` | `prompts.py`, protocol parser limit; no user setting | iterative, string/escape-aware check before recursive parser, root container counts as one | all four stored-byte loader families; no profile default | `test_sibling_decoders_refuse_before_any_recursive_parser` and `test_depth_boundary_preserves_quoted_and_escaped_container_data`; original deep sibling and round-trip tests; five depth mutants | protocol-bound |
| UTF byte decoding and quoted `[]{}"\\` delimiters | Existing JSON byte protocol, no user setting | verified installed CPython `json.detect_encoding`; preserve UTF-8/BOM/UTF-16/UTF-32 before structural scanning | existing durable JSON codecs | four encoding property cases plus escaped/quoted delimiter property | protocol-bound |
| Fixed depth/refusal text and operator error mapping | Existing loader error classes, no configured value | ValueError for lineage/placement/stored loader; OperatorReviewError and existing registry/evaluation wrapper errors | existing error protocol | deep sibling class tests and forbidden-parser properties; operator-depth mutant | safety-bound |
| Retained stored schema/version/key identities, existing byte caps and canonical JSON options | Existing durable wire schemas and named byte-limit constants; no change | duplicate keys/non-finite values and wrong version fields still refuse; strict model JSON validation retained | existing lineage/placement/authorization/operator wire formats | plural decision tests and positive sibling round-trips in both recorded selections | protocol-bound |
| Retained native ACL response grammar: `D:`, `S-1-`, two output lines and stdin newline | Existing native SDDL/SID response protocol; no setting | return code, exact line count and response spelling checked before permissions can be accepted | no profile change | native ACL reader/provisioner and existing malformed/nonzero/no-fallback tests | protocol-bound |
| Existing native ACL stdin, `-NoProfile`, `-NonInteractive`, bounded 30-second wait and no shell | Unchanged safety invariant and `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS` | existing consumer argument/timeout checks preserved | no profile change | reader/provisioner bounded-checked-command tests | safety-bound |
| Platform labels, native `.venv` executable layout, test child source/temp env and Windows-only qualifier guards | Test fixtures only; production platform guards unchanged | native host layout for doubles; absolute candidate origin for real CPU child; Linux refusal retained | tests only | launcher Windows/Linux six-service parameterization, native child test, qualifier reason/predicate tests and Linux refusal test | test-only |
| Cutoff fixture work allowance `0.1`, total deadline `1.0`, watchdog `2.0`, and fork fixture lifetime `120.0` | Test fixtures only; all production budgets, reserves and deadlines unchanged | exact work timeout identity, cancellation/context exit; finite test lifetime covers multi-probe scenario without weakening state/ETag/deadline gate | tests only | cutoff test, reviewable-state assertion and complete route/reference fork refusal scenario | test-only |
| Synthetic module version/GUID, generated hostile values, mutation/fixture literals | Explicit test data, not deployment choices or artifact identities | real fake-module reproduction, labelled doubles and generated adversarial data | tests only | native module-path test, environment/depth properties, nine mutation kills | test-only |

All changed operational values and retained literals are classified above; no defect literal, ignored user field, undocumented material default or untested configuration row remains. Model family/variant/task/format, provider/endpoint/artifact path, device topology/dtype/RAM/VRAM, workers/concurrency/batch, geometry/steps/guidance/strength/seed, retries/runtime deadlines, caches/output directories and lifecycle settings are unchanged. No user-facing setting was added, and `configs/dev.yaml` is unchanged.

### Cleanup and Git delivery

All owned scratch, pytest basetemps, copied/mutated source, redirected cache/temp
trees, generated test credentials and task helper scripts were deleted after
their processes completed. `.tmp/` now contains only `r2-ci-reports/`. The
pre-delete no-follow inventory and verified deletion are saved in
`.tmp/r2-ci-reports/cleanup.json`: 14,111 non-credential files, at least
587,283,653 bytes (560.08 MiB) reclaimed, 104 owned roots/helpers removed.
The 1,520 generated credential directories were not inspected or measured;
their runtime deletion adds unmeasured reclaimed space. No permission was
changed for cleanup, and no link/junction was traversed. No protected canonical
model, venv, credential, run evidence or ledger tree was a deletion target.

Attempt 1 Git delivery is **completed by the PM** on `r2-ci-fix-20261006` as
`b6b216e12e9e1c13caf7674ae8db5008abd35e6c`: 16 committed files (eight runtime,
seven tests, one task file), verified with scoped `git show --stat`. The earlier
implementer staging denial is historical, not a current delivery blocker. The PM
did not carry the three general task-record edits in that commit. Attempt 2 starts
at that exact commit and makes no staging/commit attempt; PM owns delivery.

Author and committer identities both resolve to the user's configured
`duongve13112002` / GitHub noreply address. Relevant commit hooks are absent.
Actual English commit message: `Fix the R2 CI failures: native PowerShell module
isolation, platform-correct test doubles, explicit decoder depth bound` (no
attribution trailer). No models, credentials, profiles, reports or unrelated user
changes are included. No implementer push occurred. Attempt 2's delta and PM
handoff are recorded separately below.
Retained reports: 41 files, 193,360 bytes under `.tmp/r2-ci-reports/`.

## Attempt 1 historical handoff (superseded by attempt 2)

- **Current status:** PM committed `b6b216e`; first reviews completed, consolidated remediation assigned as attempt 2. Attempt 1 checks, audit, nine mutants and cleanup remain historical evidence.
- **What was already done:** all five classes repaired/classified, security policy preserved, 232 CI failures accounted for, candidate source/copy/child origin verified, row-by-row configuration audit and review evidence recorded here.
- **What the next agent must do:** use the attempt 2 handoff; PM owns delta review, commit, integration and the authorized Windows/Ubuntu CI run. Linux execution and affected qualification/evidence gates remain pending.
- **What must not be repeated:** no full suite or CI dispatch from this worktree, no push, no real credential access, no permission allowlist relaxation, no historical evidence rebinding, no unchanged broad mutant replay. Reuse recorded checks for unchanged bytes; targeted delta checks only after a real change.

### Attempt 2 complete package parser sibling sweep

AST inventory of every executable `json.loads` / `model_validate_json` / `json_loads` call in `src/image_correction`; textual alias/import sweep found no aliased JSON loader or `json_loads` call. Comments are excluded. This intentionally includes network, generated-data and database-text calls as well as stored/decoded bytes, so none disappear by classification. Guard labels describe depth only: byte/hash/schema restrictions are not called depth guards. PRE64 denotes the common stored-JSON invariant; NONE identifies unchanged parsers in other families, not a claim of universal guarding or acceptance. WP8's POST check and Linux's separate PRE2 frame protocol are not PRE64. Unchanged NONE/POST families were inventoried, not modified; the PM-triaged attempt delta fixes the two authorization-family misses.

Inventory: 129 call sites in 60 modules; depth status counts: {'GENERATED': 5, 'NONE': 91, 'POST': 2, 'PRE-CONFIG': 1, 'PRE2': 1, 'PRE64': 19, 'PRIOR': 1, 'PROJECTED': 4, 'REPARSE': 3, 'SCHEMA': 2}.

| Source site | Enclosing entry/helper | Parser | Input at site | Depth guard status |
|---|---|---|---|---|
| `b3_cluster_smoke.py:1274` | `load_jobs` | `CorrectionJobSubmissionEnvelope.model_validate_json` | `envelope_path.read_bytes()` | NONE: no explicit pre-parse depth bound (unchanged) |
| `b3_cluster_smoke.py:1716` | `write_report` | `ClusterReport.model_validate_json` | `encoded` | GENERATED: in-process serialized model/mapping, no raw-byte decoder admission |
| `b3_cluster_smoke.py:1933` | `main` | `LauncherSettings.model_validate_json` | `path.read_bytes()` | NONE: no explicit pre-parse depth bound (unchanged) |
| `candidate_coordinator.py:690` | `review_candidate` | `json.loads` | `report` | NONE: no explicit pre-parse depth bound (unchanged) |
| `candidate_coordinator.py:1003` | `_has_durable_composite_integrity` | `json.loads` | `self._store.read_artifact(record.result_artifact_id)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `candidate_coordinator.py:1303` | `verify_stored_composite` | `json.loads` | `store.read_artifact(record.result_artifact_id)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_api.py:592` | `_parse_envelope` | `json.loads` | `metadata` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_jobs.py:1431` | `_composite_link` | `json.loads` | `report` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_jobs.py:1842` | `_submitted_inputs_complete` | `json.loads` | `self.read_artifact(inputs[CorrectionArtifactKind.REQUEST][0].artifact_id)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_jobs.py:2667` | `_candidate_from_row` | `json.loads` | `str(row[7])` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_jobs_api.py:1110` | `_parse_json` | `json.loads` | `data` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_production.py:790` | `_planning_invocation` | `json.loads` | `runtime.store.read_artifact(request_records[0].artifact_id)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_production.py:1069` | `_load_external_route_capabilities` | `_ExternalProjectEditorEvidence.model_validate_json` | `raw` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_review_operator.py:172` | `parse_support_preview_request` | `SupportPreviewRequestFile.model_validate_json` | `canonical_json(_strict_json(payload))` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `correction_review_operator.py:1521` | `_load_reference_bundle` | `FrozenReferenceBundle.model_validate_json` | `payload` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `correction_review_operator.py:1662` | `_strict_json` | `json.loads` | `payload` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `correction_review_operator.py:1685` | `parse_operator_review_decision` | `OperatorReviewDecisionFile.model_validate_json` | `canonical_json(_strict_json(payload))` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `correction_runtime.py:293` | `load_request_assets` | `json.loads` | `request_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `correction_runtime.py:306` | `load_request_assets` | `FrozenReferenceBundle.model_validate_json` | `self._store.read_artifact(bundle_record.artifact_id)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_client.py:569` | `_parse_object` | `json.loads` | `body.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_safetensors.py:149` | `validate_backend_package_paths` | `SafetensorsEditorPackageSettings.model_validate_json` | `config.safetensors_package_json` | PROJECTED: validated selection serialized in process; no independent depth guard |
| `editor_safetensors.py:204` | `_json` | `json.loads` | `raw` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_safetensors.py:260` | `_headers` | `json.loads` | `stream.read(header_size)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_safetensors.py:331` | `_tensor_extent` | `json.loads` | `stream.read(header_size)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_safetensors.py:869` | `load_safetensors_pipeline` | `SafetensorsEditorPackageSettings.model_validate_json` | `config.safetensors_package_json` | PROJECTED: validated selection serialized in process; no independent depth guard |
| `editor_service.py:1604` | `_restore_request` | `json.loads` | `metadata` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_smoke.py:908` | `_run_child` | `json.loads` | `_read_bounded(launch_path)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_smoke.py:1390` | `_validate_json` | `json.loads` | `data` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_worker.py:159` | `_run_generation` | `json.loads` | `launch_json` | NONE: no explicit pre-parse depth bound (unchanged) |
| `editor_worker_protocol.py:115` | `read_frame` | `json.loads` | `_read_exact(stream, size)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `external_openai_services.py:474` | `load_openai_images_capability_evidence` | `json.loads` | `encoded.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_editor.py:475` | `_runtime_identity` | `SafetensorsEditorPackageSettings.model_validate_json` | `self.config.safetensors_package_json` | PROJECTED: validated selection serialized in process; no independent depth guard |
| `flux2_editor.py:982` | `_verify_weellm_provenance` | `json.loads` | `distribution.read_text('direct_url.json') or ''` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_editor.py:1022` | `_verify_local_component_policy` | `json.loads` | `path.read_text(encoding='utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_private_http.py:692` | `validate_flux_http_report` | `FluxHttpReport.model_validate_json` | `raw` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_private_http.py:783` | `validate_flux_http_report` | `RawCandidateProvenance.model_validate_json` | `provenance_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_private_http.py:1368` | `_service_info` | `json.loads` | `payload` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_private_http.py:1904` | `_validate_reference_case` | `RawCandidateProvenance.model_validate_json` | `read_bounded_project_file(resolve_project_path(root, directory / case.provenance_file, approved_directories={'runs'}, require_exists=True), max_bytes=MAX_PROVENANCE_BYTES, project_root=root, expected_sha256=case.provenance_sha256)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_reference_smoke.py:115` | `_child` | `json.loads` | `launch_path.read_bytes()` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_reference_smoke.py:271` | `_run_case` | `json.loads` | `(output / f'child-{case}.json').read_bytes()` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_service_concurrency_smoke.py:742` | `_read_report` | `json.loads` | `data` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_smoke.py:1021` | `_run_child` | `json.loads` | `_read_bounded(launch_path)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux2_smoke.py:1300` | `_read_json` | `json.loads` | `_read_bounded(path)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `flux_prompt_tokens.py:233` | `_special_tokens` | `json.loads` | `config_bytes.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `gemini_reference_smoke.py:1270` | `_binding` | `json.loads` | `raw` | NONE: no explicit pre-parse depth bound (unchanged) |
| `gemini_reference_smoke.py:1447` | `_held_lock_message` | `json.loads` | `record` | NONE: no explicit pre-parse depth bound (unchanged) |
| `gemini_reference_smoke.py:1572` | `_run_reference_qualification` | `json.loads` | `stream.read(_MAX_REPORT_BYTES + 1)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `gemini_reference_smoke.py:1974` | `_verify_portable_accounting` | `json.loads` | `(directory / f'call-{number}.json').read_bytes()` | NONE: no explicit pre-parse depth bound (unchanged) |
| `gemini_reference_smoke.py:2013` | `load_gemini_reference_evidence` | `json.loads` | `raw` | NONE: no explicit pre-parse depth bound (unchanged) |
| `gemini_smoke.py:890` | `_validate_report` | `json.loads` | `data` | NONE: no explicit pre-parse depth bound (unchanged) |
| `images_edit_qualification.py:1485` | `_success_body_problem` | `json.loads` | `text` | NONE: no explicit pre-parse depth bound (unchanged) |
| `images_edit_qualification.py:1498` | `_refused_error_body` | `json.loads` | `raw` | NONE: no explicit pre-parse depth bound (unchanged) |
| `images_edit_qualification.py:2169` | `fetch_service_info` | `json.loads` | `payload` | NONE: no explicit pre-parse depth bound (unchanged) |
| `images_edit_served_evidence.py:639` | `served_runtime_identity` | `json.loads` | `direct_url` | NONE: no explicit pre-parse depth bound (unchanged) |
| `images_edit_served_evidence.py:695` | `validate_loopback_external_served_report` | `LocalEditorSettings.model_validate_json` | `json.dumps(report.get('listener'))` | REPARSE: canonicalized previously parsed content; no independent pre-depth guard |
| `images_edit_served_evidence.py:830` | `_load_report` | `json.loads` | `encoded.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `images_edit_served_evidence.py:932` | `_served_capabilities` | `EditorCapabilities.model_validate_json` | `json.dumps(recorded)` | REPARSE: canonicalized previously parsed content; no independent pre-depth guard |
| `knowledge_api.py:371` | `validate` | `KnowledgeRecord.model_validate_json` | `raw_line` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_import.py:170` | `_read_records` | `json.loads` | `raw_line.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_import.py:458` | `_is_valid_json` | `json.loads` | `text` | POST: depth checked only after JSON parse; parser refusal mapped |
| `knowledge_production.py:733` | `_freeze_bundle_serialized` | `json.loads` | `documents[item.record_id].searchable_text` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_production.py:795` | `_freeze_bundle_serialized` | `json.loads` | `canonical_json_bytes(assertion.payload.assertion.model_dump(mode='python'))` | GENERATED: in-process serialized model/mapping, no raw-byte decoder admission |
| `knowledge_production.py:1772` | `_read_model` | `model.model_validate_json` | `encoded` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_runtime.py:272` | `load_external_embedding_capability_evidence` | `EmbeddingProbeEvidence.model_validate_json` | `encoded` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_store.py:524` | `list_audit_events` | `KnowledgeAuditEvent.model_validate_json` | `str(row[0])` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_store.py:1167` | `_load_idempotent_result` | `json.loads` | `str(row[1])` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_store.py:1168` | `_load_idempotent_result` | `json.loads` | `str(row[2])` | NONE: no explicit pre-parse depth bound (unchanged) |
| `knowledge_store.py:1426` | `_verified_record` | `KnowledgeRecord.model_validate_json` | `str(row[0])` | NONE: no explicit pre-parse depth bound (unchanged) |
| `linux_process_ownership.py:282` | `_decode_frame` | `json.loads` | `data` | PRE2: separate byte-level private-frame scanner (ASCII wire), not stored JSON |
| `llama_build.py:431` | `_reuse_existing` | `json.loads` | `marker.read_text(encoding='utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `model_artifacts.py:381` | `load_artifact_manifest` | `json.loads` | `raw_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `model_artifacts.py:1053` | `__exit__` | `json.loads` | `self._path.read_text(encoding='utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `model_artifacts.py:1106` | `_read_owner` | `json.loads` | `self._path.read_text(encoding='utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `model_artifacts.py:1617` | `_verify_directory` | `json.loads` | `marker.read_text(encoding='utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `private_flux_evaluation.py:200` | `load_flux_route_binding` | `Flux2QualificationReport.model_validate_json` | `base_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `private_flux_evaluation.py:201` | `load_flux_route_binding` | `Flux2ServiceReport.model_validate_json` | `concurrency_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `prompts.py:271` | `_parse_json` | `json.loads` | `raw_content` | PRE-CONFIG: string scanner before parser, PromptParseLimits.max_nesting |
| `qwen21_acquisition.py:397` | `_read_result` | `json.loads` | `path.read_text(encoding='utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_artifacts.py:343` | `from_file` | `json.loads` | `profile.read_text(encoding='utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_artifacts.py:597` | `assess_direct_text_encoder_names` | `json.loads` | `index_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_artifacts.py:653` | `read_safetensors_header` | `json.loads` | `header_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_artifacts.py:709` | `read_safetensors_small_tensors` | `json.loads` | `stream.read(header_size)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_capacity_one.py:107` | `load_qwen21_capacity_one_binding` | `Qwen21QualificationReport.model_validate_json` | `base_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_component_mapping.py:135` | `parse_comfy_marker` | `json.loads` | `payload.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_editor.py:609` | `_runtime_identity` | `SafetensorsEditorPackageSettings.model_validate_json` | `self.config.safetensors_package_json` | PROJECTED: validated selection serialized in process; no independent depth guard |
| `qwen21_qualification.py:1584` | `load_qwen21_route_binding` | `Qwen21QualificationReport.model_validate_json` | `base_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_qualification.py:1585` | `load_qwen21_route_binding` | `Qwen21ServiceReport.model_validate_json` | `concurrency_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_qualification.py:2072` | `validate_qwen21_http_report` | `Qwen21HttpReport.model_validate_json` | `raw` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_qualification.py:2135` | `validate_qwen21_http_report` | `RawCandidateProvenance.model_validate_json` | `read_bounded_project_file(path.parent / item.provenance_file, max_bytes=_MAX_PROVENANCE_BYTES, project_root=root, expected_sha256=item.provenance_sha256)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_qualification.py:3002` | `_read_model` | `json.loads` | `_read_bounded(path)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen21_qualification.py:3029` | `_write_exclusive_json` | `json.loads` | `json.dumps(payload, default=_json_default)` | GENERATED: in-process serialized model/mapping, no raw-byte decoder admission |
| `qwen_client.py:1617` | `parse_single_json_object` | `json.loads` | `content` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen_service.py:217` | `_default_readiness_probe` | `json.loads` | `response.read(4096)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `qwen_service.py:219` | `_default_readiness_probe` | `json.loads` | `response.read(65536)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `r1_cli_manifests.py:387` | `_load_manifest` | `json.loads` | `raw.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `reviewed_authorizations.py:228` | `_authorization_index` | `json.loads` | `payload` | PRIOR: encoder/decoder guard before index reconstruction; not a decoder entry point |
| `reviewed_authorizations.py:524` | `resolve_manifest` | `_AuthorizationWire.model_validate_json` | `_canonical_json(_strict_json(payload))` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:924` | `_bind_stored_request` | `request_type.model_validate_json` | `request_bytes` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:928` | `_bind_stored_request` | `FrozenReferenceBundle.model_validate_json` | `reference_bytes` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:999` | `_stored_review_binding` | `json.loads` | `stored_bytes` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:1216` | `_verify_stored_ledger_lineage` | `request_type.model_validate_json` | `parent_bytes` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:1457` | `_decode_authorization` | `json.loads` | `payload` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:1462` | `_decode_authorization` | `_AuthorizationWire.model_validate_json` | `_canonical_json(raw)` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:1464` | `_decode_authorization` | `AuditPlanValidationContext.model_validate_json` | `_canonical_json(wire.audit_context)` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:1467` | `_decode_authorization` | `_SupportWire.model_validate_json` | `_canonical_json(wire.support_request)` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:1515` | `_decode_authorization` | `_ParsedVisualContext.model_validate_json` | `_canonical_json(visual_raw)` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_authorizations.py:1590` | `_strict_json` | `json.loads` | `payload` | PRE64: shared guard directly or via _strict_json before these bytes/canonical subsets parse |
| `reviewed_placement.py:294` | `strict_placement_json` | `json.loads` | `payload` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `reviewed_placement.py:306` | `decode_proposal` | `PlacementProposal.model_validate_json` | `canonical` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `reviewed_plan_lineage.py:324` | `semantic_payload_sha256` | `json.loads` | `_canonical(dict(payload))` | GENERATED: in-process canonical mapping copy, no decoder admission |
| `reviewed_plan_lineage.py:374` | `decode_lineage` | `json.loads` | `payload` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `reviewed_plan_lineage.py:385` | `decode_lineage` | `ReviewedPlanLineage.model_validate_json` | `canonical` | PRE64: shared guard via decoder/_strict_json before bytes or canonical model parse |
| `runtime_pins.py:50` | `verify_vcs_distribution` | `json.loads` | `distribution.read_text('direct_url.json') or ''` | NONE: no explicit pre-parse depth bound (unchanged) |
| `sam3_client.py:460` | `_parse_json_object` | `json.loads` | `body.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `sam3_service.py:907` | `_parse_request_metadata` | `json.loads` | `data.decode('utf-8')` | NONE: no explicit pre-parse depth bound (unchanged) |
| `sam3_worker.py:49` | `_run_generation` | `json.loads` | `launch_json` | NONE: no explicit pre-parse depth bound (unchanged) |
| `sam3_worker_protocol.py:87` | `read_frame` | `json.loads` | `_read_exact(stream, size)` | NONE: no explicit pre-parse depth bound (unchanged) |
| `sprint4_evaluation.py:930` | `_read_record` | `EvaluationCaseRecord.model_validate_json` | `path.read_bytes()` | NONE: no explicit pre-parse depth bound (unchanged) |
| `support_preview.py:405` | `validate_frozen_preview` | `FrozenSupportPreview.model_validate_json` | `payload` | NONE: no explicit pre-parse depth bound (unchanged) |
| `vlm_diagnostic.py:277` | `__post_init__` | `json.loads` | `self.response_schema_json` | SCHEMA: in-process response-schema JSON; no independent depth guard |
| `vlm_diagnostic.py:306` | `response_schema` | `json.loads` | `self.response_schema_json` | SCHEMA: in-process response-schema JSON; no independent depth guard |
| `vlm_gateway.py:350` | `validate_gateway_request` | `json.loads` | `body` | NONE: no explicit pre-parse depth bound (unchanged) |
| `vlm_gateway.py:544` | `_is_json_object` | `json.loads` | `payload` | NONE: no explicit pre-parse depth bound (unchanged) |
| `wp8_contracts.py:831` | `load_strict_json` | `json.loads` | `data.decode('utf-8')` | POST: depth checked only after JSON parse; parser refusal mapped |
| `wp8_live.py:1094` | `run_support_preview_phase` | `FrozenSupportPreview.model_validate_json` | `data` | NONE: no explicit pre-parse depth bound (unchanged) |
| `wp8_live.py:1209` | `_validate_preview_receipt` | `FrozenSupportPreview.model_validate_json` | `data` | NONE: no explicit pre-parse depth bound (unchanged) |
| `wp8_live_io.py:301` | `submission_metadata` | `json.loads` | `encoded` | GENERATED: in-process serialized model/mapping, no raw-byte decoder admission |
| `wp8_report.py:974` | `_build_model` | `json.loads` | `summary_bytes` | NONE: no explicit pre-parse depth bound (unchanged) |
| `wp8_report.py:979` | `_build_model` | `EnvelopeSupportEvidence.model_validate_json` | `json.dumps(item)` | REPARSE: canonicalized previously parsed content; no independent pre-depth guard |

## Completion report: attempt 2 (2026-10-06)

- **Work completed:** P2 is fixed in `_decode_authorization` and `_stored_review_binding`: each calls `require_stored_json_depth` inside its existing error-mapping boundary, before `json.loads`, and refuses through `ReviewedAuthorizationError`. Both ACL consumers set `cwd` through `trusted_powershell_working_directory`, derived from the validated native executable. The property now tests actual public decoder/registry paths; a second property measures parsed container depth independently. A Windows-only regression proves a loadable forged Security module returns policy-acceptable fake SDDL in its positive attack control, then proves the real ACL probe ignores it.
- **Result and evidence:** bounded Windows CPU unit/mock_contract delta: 557 passed, 3 skipped; hostile PSModulePath selection: 50 passed, 1 skipped. Both real native Windows ACL regressions passed (CPU live OS probes, not inference). Ruff/format/Flake8 and both mypy platform targets pass. Copied-source baseline 12 passed; all seven targeted mutants killed with passing import-origin assertions. The full 129-site/60-module parser table above is the sibling sweep, not a claim that every package parser has PRE64. Composition exit 1 remains nine absent binding refusals.
- **Important changes and reasons:** keep the existing ceiling, byte/schema limits, registry authority, error classes, native environment authority and loader policy. First-string payloads combine generated Unicode with escaped quotes, backslashes, U+0122 and U+225B, so a string-state/encoding defect cannot be hidden by stopping the scan before the string. Fake-module control is explicitly test-owned public data, not a credential read. All production ACL callers supply validated absolute paths, so native cwd does not alter their input resolution.
- **Problems, risks and remaining work:** P3-2 and the native StartupProfileData side effect remain residuals below. The delta retains one pre-existing Starlette/AnyIO deprecation warning. Linux runtime, fresh delta review, integration and CI remain PM-owned. Runtime changes stale their evidence scopes and package-wide placement implementation digest; no evidence was rebound.

### Per-finding result and public-entry coverage

| PM item | Result | Tracked evidence |
|---|---|---|
| P2, missing authorization/public registry guards | Fixed; both existing ReviewedAuthorizationError boundaries guard before any parser | `test_sibling_decoders_refuse_before_any_recursive_parser`, UTF-8 / UTF-8 BOM / UTF-16 / UTF-32; both removed-guard mutants killed |
| P3-1, string/encoding survivors | Fixed tests; strings FIRST, generated Unicode/quotes/backslashes, followed by 65-600 nested containers; scanner compared with independently measured parsed depth | same forbidden-parser property plus `test_scanner_matches_parsed_depth_with_strings_first`; Latin-1 and escape-deletion mutants killed |
| Defence, trusted native cwd | Adopted through one shared helper at both production call sites | environment/cwd property, both forwarding assertions, real native regressions; helper/reader/provisioner cwd mutants killed |
| Defence, loadable forged Security module | Tracked Windows-only regression with labelled non-Windows skip; positive control loads fake Get-Acl and produces a policy-acceptable forged SDDL; real probe returns different actual SDDL | `test_real_acl_probe_ignores_loadable_forged_security_module`, passed in initial/delta/hostile selections |
| Documentation and handoff | Corrected PM delivery to b6b216e, 16 committed files; complete parser sweep, audit, checks, mutants and residuals recorded | this report, scoped Git show/diff and general task records |

The forbidden-parser property calls all nine public PRE64 byte decoder entry points: `decode_lineage`, `strict_placement_json`, `decode_proposal`, `decode_reviewed_execution_authorization`, `ReviewedExecutionRegistry.resolve_manifest`, `ReviewedExecutionRegistry.resolve_review_bundle`, `parse_operator_review_decision`, `parse_reviewed_fork_packet`, `parse_support_preview_request`. The registry store is a labelled in-memory test double with matching artifact digests; registry resolution itself is real. Later model parses in these families consume already-guarded bytes/canonical subsets. `_authorization_index` is internal reconstruction after the guarded encoder/decoder, not an independent raw-byte decoder. Other operator actions reach the same shared reader through these guarded families. PRE-CONFIG prompt text and PRE2 ASCII private frames are distinct protocols; POST WP8 and knowledge content checks are not pre-parser stored-byte guards.

### Commands and checks (attempt 2 only)

All Python used the absolute canonical interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=src`. A task-owned run-module wrapper asserted the exact worktree/copy package origin, canonical interpreter and isolation flags before each command. Copied tests also assert their package origin; the delta includes the existing real Python child's source-origin assertion. TEMP/TMP, PIP/HF/Transformers/Torch/XDG/Matplotlib/Numba/Ruff/mypy/Hypothesis locations and pytest basetemps were all redirected under `.tmp/r2-ci-a2-scratch`; HF/Transformers were offline. Native PowerShell's account-derived StartupProfileData exception is explicitly recorded below. No install occurred; canonical pip 25.0.1 was verified. Python 3.12.10, pytest 9.1.1 and Hypothesis 6.168.3 are recorded in the logs; attempt-1 dependency versions remain unchanged. Installed CPython `json.detect_encoding` and `subprocess.run` signature/source were inspected locally (`policy-and-api.log`), without network.

Below `$python -m` denotes the equivalent module invocation through that origin-checking wrapper. `$delta_modules` is exactly the twelve `tests/unit/` modules: `test_ci_failure_invariants`, `test_b3_acl`, `test_secrets`, `test_b3_cluster_smoke`, `test_qwen_requirement_provider`, `test_reviewed_fork`, `test_reviewed_plan_lineage`, `test_reviewed_authorizations`, `test_reviewed_placement`, `test_prompts`, `test_plural_decision_codec`, `test_evidence_hash_scopes` (each with `.py`). `$acl_modules` is the first three of this set.

| Command | Real result / class | Report under `.tmp/r2-ci-a2-reports/` |
|---|---|---|
| `$python -m pytest $acl_modules -n 2 -p no:cacheprovider --basetemp=.tmp/r2-ci-a2-scratch/pytest-initial` | 50 passed, 1 POSIX-mode skip; unit/mock_contract plus CPU live native ACL | `initial-regressions.log` |
| `$python -m pytest $delta_modules -n 2 -p no:cacheprovider --basetemp=.tmp/r2-ci-a2-scratch/pytest-delta` | 557 passed, 3 platform skips; one pre-existing deprecation warning | `delta.log` |
| Hostile test-owned incompatible Security module first on ambient PSModulePath: `$python -m pytest $acl_modules -n 2 -p no:cacheprovider --basetemp=.tmp/r2-ci-a2-scratch/pytest-hostile` | 50 passed, 1 POSIX-mode skip; both real native module regressions pass | `hostile-psmodulepath.log` |
| `$python -m ruff check src tests scripts` | pass | `ruff-check.log` |
| `$python -m ruff format --check src tests scripts` | pass, 442 files already formatted | `ruff-format.log` |
| `$python -m flake8 src tests` | pass | `flake8.log` |
| `$python -m mypy src --platform win32` | pass, 172 files | `mypy-win32.log` |
| `$python -m mypy src --platform linux --cache-dir .tmp/r2-ci-a2-scratch/mypy-linux` | pass, 172 files; static only | `mypy-linux.log` |
| Copied source `$python -m pytest <copy-origin-test> <focused-tests> -o pythonpath=<copy>/src -n 2 -p no:cacheprovider --basetemp=<task-scratch>/pytest-mutant-<name> -v`, with PYTHONPATH selecting the copy | baseline 12 passed; seven expected invariant kills; origin passed in every run | `mutation-results.json`, `mutant-*.log`, `mutants-final.log` |
| `$python scripts/check_evidence_composition.py --project-root . configs/dev.yaml` | exit 1, nine missing bindings; not a qualification pass | `evidence-composition.log` |
| AST/textual sweep of all JSON parser calls and all native ACL/tool callers | 129 sites/60 modules; no JSON aliases; exactly two production native ACL consumers | complete table above, `parser-sweep-context.log` |
| Policy AST comparison against b6b216e, rules/profile byte checks | five unchanged ACL/loader policy bodies; AGENTS/CLAUDE identical; dev profile and rules unchanged | `policy-and-api.log` |

Initial Ruff found one import-order issue, fixed before final checks. The mutation harness initially misclassified xdist's `PASSED ...::test_copy_origin` label; its baseline log actually shows 12 passed. The classifier was corrected and that passing baseline was reused; no mutant ran before the reporting correction. The initial report is retained in `mutants.log`, not called a test failure or mutation kill. No source changed after the recorded final static/delta checks.

### Targeted mutants (attempt 2)

| Mutant | Target | Observed kill |
|---|---|---|
| authorization-depth | remove new public authorization decoder guard | all four forbidden-parser encoding nodes fail; origin passes |
| review-bundle-depth | remove new durable review-binding guard | all four forbidden-parser encoding nodes fail; origin passes |
| latin1-scanner | decode stored bytes as Latin-1 instead of json.detect_encoding | UTF-16/UTF-32 forbidden-parser and parsed-depth nodes fail (4 failures); origin passes |
| escape-scanner | delete scanner backslash-escape branch | both properties fail across all four encodings (8 failures); origin passes |
| ambient-cwd | replace shared native executable parent with Path.cwd() | generated environment/cwd property fails; origin passes |
| reader-cwd | remove reader cwd forwarding | tracked reader command assertion fails; origin passes |
| provisioner-cwd | remove provisioner cwd forwarding | tracked provisioner command assertion fails; origin passes |

All seven changes target this attempt's changed lines or the triaged scanner findings. They ran sequentially with at most two workers per focused run; tracked source was never mutated. Unchanged attempt-1 mutants and broad replays are `not_run` by the targeted-mutation policy. Manual log review confirmed assertion/forbidden-parser failures, not collection/setup failures.

### Configuration audit (attempt 2 delta; supersedes incomplete attempt-1 public-path coverage)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Authorization public decode depth | No user setting; existing `prompts.MAX_STORED_JSON_DEPTH = 64` | UTF-aware iterative pre-parser check inside `_decode_authorization` error boundary | existing v1/v2 manifest protocols; no profile default added | public forbidden-parser property in four encodings; authorization-depth kill; positive codecs in delta | protocol-bound |
| Durable review-bundle depth | same protocol constant | read stored bytes once; guard within `_stored_review_binding` boundary before json.loads | existing registry review-bundle protocol | public `resolve_review_bundle` property; review-bundle-depth kill; registry positive/tamper tests in delta | protocol-bound |
| Fixed authorization/review refusal text and error mapping | existing ReviewedAuthorizationError contract | ValueError/UnicodeDecodeError/RecursionError maps through existing boundary; no parser can run on over-depth data | no profile or schema change | forbidden-parser property expects each exact existing error family/text | safety-bound |
| Native child working directory | no user setting; `windows_acl_adapter.trusted_powershell_working_directory` | derives only from validated native executable parent; both consumers explicitly forward cwd | all Windows profiles; no machine-specific source path or deployment default | generated hostile ambient/cwd property, both forwarding tests, both real native module tests; three cwd kills | safety-bound |
| Retained environment allowlist, Modules trailing dot, OS-derived root and ancestor layout | existing native authority helper; no new setting | excludes ambient PATH/profile/module roots; TEMP/TMP only caller-owned values | unchanged Windows policy and profiles | hostile environment property and real ACL read/provisioner tests; independent TEMP/TMP overrides | safety-bound |
| Retained native stdin/newline, SDDL/SID grammar and script tokens | existing ACL wire protocol | absolute caller paths on stdin; response validation and allowlists unchanged | unchanged consumers | tracked stdin/command assertions and real forged-SDDL control/probe | protocol-bound |
| Retained native 30-second wait, no shell, NoProfile/NonInteractive and validated executable/link rules | existing `_WINDOWS_ACL_PROBE_TIMEOUT_SECONDS`; no changed deadline setting | bounded subprocess lifecycle, no tool fallback or allowlist change | unchanged profiles | reader/provisioner tests; native/missing/redirected executable siblings in delta | safety-bound |
| Retained JSON schema keys, canonical options, duplicate/non-finite refusal, strict model parameters and byte ceilings | existing named durable protocols and metadata configuration | preserved before/after depth check, strict positive round trips retained | unchanged examples/profiles | reviewed authorization/lineage/placement/plural/operator public-property delta | protocol-bound |
| Four UTF labels, first-string Unicode/quote/backslash payloads, generated string limits 40/80, depth ranges 1-64/65-600 and fixed boundary 64 | tests only | independent parsed depth plus parser-forbidden over-bound input; root container counted | labelled tests, no production setting | both new properties; Latin-1/escape deletion kills | test-only |
| Fake module manifests/GUIDs/version/export, forged SDDL/SID, public dummy data, control subprocess cwd/30-second timeout, generated store/config digest | test-owned public fixtures only | fake module demonstrably loads and returns policy-acceptable forged data; native probe ignores it | Windows-only test, labelled skip elsewhere | forged module regression passes under normal and hostile ambient environment | test-only |

No configurable value was added or changed: model family/variant/task/format, provider/endpoints/artifact paths, device/dtype/RAM/VRAM, workers/concurrency/batches, geometry/inference/seed, retries/runtime deadlines, caches/output/temp settings and lifecycle remain unchanged. No new schema/example is needed. Existing retained literals in the changed paths retain the exact classifications in the attempt-1 audit above; new delta behaviors/literals are covered row by row here. No defect literal, ignored user field or hidden material default is accepted in this delta.

### Residuals (PM-triaged; not fixed)

1. **P3-2, request admission versus stored depth:** request admission does not enforce a depth bound matching PRE64. It fails closed on invalid data; PM/reviewer observation says real stored data peaks at depth 9. That observation was supplied with the triage, not remeasured by this attempt. Other unchanged NONE/POST parser families are inventoried above and are not represented as PRE64. A broader depth-policy task needs separate scope.
2. **Native PowerShell StartupProfileData:** trusted Windows PowerShell updates `%LOCALAPPDATA%/Microsoft/Windows/PowerShell/StartupProfileData-NonInteractive`. The location is account-derived and cannot be redirected by environment. This inherited OS side effect remains despite the explicit environment and trusted cwd. It was not inspected, redirected, deleted or represented as worktree scratch.

### Evidence scope, self-review and lessons

The four changed runtime files are package-wide placement implementation-hash inputs. `windows_acl_adapter`, `secrets` and `reviewed_authorizations` are also in the import closures affected in attempt 1 (FLUX/Qwen HTTP, Gemini reference, served micro-batch/capacity-one aliases); the launcher remains package-wide. The delta's `test_evidence_hash_scopes` passes. Nine absent composition bindings remain absent; no qualification, ledger or proposal was migrated/rebound.

Self-review covered every triaged finding, both callers and absolute path inputs, every parser site/status, Unicode/escape state, public entry/error boundaries, valid codec siblings, configuration/literal classification, unchanged ACL/loader/redaction policy, source/copy/child origin, Windows/Linux distinction, subprocess timeout/reaping, fake-module positive control, reports, docs and scoped Git diff. No independent fresh review is claimed.

**Lesson for PM acceptance:** symptom: attempt 1's shared-helper property passed while two direct parser paths remained unguarded, and generated strings located after deep openings could not detect scanner mistakes. Root cause: helper-centric coverage and an adversarial payload order that ended scanning too early. Prevention: inventory all parser calls, prove public entry-point refusal with the parser forbidden, put escaped/encoding-sensitive strings before the hostile structure, and kill the two scanner mutants. The mutation report-label issue is another instance of the existing lesson about separating assertion kills from harness/collection failures; reuse the actual passing log rather than broad reruns. PM may add this lesson to the accepted integration's general documentation once (decision 113).

### not_run

Linux runtime/CI (unavailable native target), full suite, CI dispatch, network/installs, GPU/cloud/provider inference, visual quality/performance acceptance, new independent delta review, integration, commit and push are `not_run` by this implementer. No real credential path/content was inspected. Prior attempt-1 broad checks and unchanged mutants were reused, not replayed. The Windows forged/incompatible module checks are native OS evidence only, not service/inference qualification.

## Handoff: attempt 2

- **Current status:** DONE. Attempt 2 was committed by the PM as `44b6489` (the Codex sandbox cannot write the git index); delta re-reviews by a fresh Sol 6.1 and Opus 5.5 returned READY; merged to `main` as `d20499e` (PM integration record in `tasks/STATUS.md`).
- **What was already done:** P2/P3-1 fixed, cwd/forged-module defence adopted, 129-call sweep recorded, 557 delta tests and 50 hostile tests pass with platform skips, static gates and seven mutants pass, policy preserved and audit complete. Cleanup/report inventory is recorded below.
- **What the next agent must do:** PM reviews the delta/residuals, commits the exact 11 changed files with the configured user identity, integrates after acceptance and owns the authorized Windows/Ubuntu CI dispatch. Refresh affected evidence only through legitimate new qualification; composition is still not qualified here. Update general lessons/docs once at acceptance.
- **What must not be repeated:** no implementer Git writes, full suite/CI/push, real credential inspection, permission/loader relaxation, global writes/installs, unchanged broad mutants or historical evidence rebinding. Preserve cited reports and reuse unchanged attempt-1 evidence.

Changed files in `44b6489` (8): `src/image_correction/{reviewed_authorizations,windows_acl_adapter,secrets,b3_cluster_smoke}.py`; `tests/unit/{test_ci_failure_invariants,test_b3_acl,test_secrets}.py`; `tasks/R2_CI_FIX_TASK.md`. The implementer's edits to `tasks/IMPLEMENTATION_PLAN.md`, `STATUS.md` and `PROJECT_CONTEXT.md` were intentionally dropped; the PM owns those records.


### Attempt 2 cleanup and final Git verification

All test/mutant/native subprocess invocations completed and were reaped before cleanup. Owned `.tmp/r2-ci-a2-scratch` and `.tmp/tests` were deleted after absolute target containment and fixture creation-time ownership checks. Inventory never followed links/junctions or entered `.secrets`: 4,373 non-credential files, 433,070,007 bytes (413.01 MiB) reclaimed as a lower bound; 33 opaque generated dummy credential subtrees add unmeasured space. No links remained in the non-credential inventory. The installed Windows CPython rmtree/walk no-follow handling was inspected before deletion. The cleanup helper was removed after execution. No protected canonical models, venv, credentials, runs, ledgers or running-task tree was targeted. Evidence: `.tmp/r2-ci-a2-reports/cleanup.json`.

Final `.tmp` contains only preserved `r2-ci-reports` and new `r2-ci-a2-reports`. This attempt's reports total 24 files / 290262 bytes. Scoped `git diff --check` passes after normalizing documentation EOFs. Scoped status contains exactly the 11 intended modified files listed in the handoff; HEAD is still b6b216e on r2-ci-fix-20261006. No commit/push attempt occurred. PM owns delivery, so the former sandbox Git denial is not a current work blocker.
