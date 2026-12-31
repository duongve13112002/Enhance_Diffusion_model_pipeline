> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# C7 audit fixes — approved execution (R-261)

## Approved execution record

PM approved the source Step 0 and answers 1-4; the exact copy was verified by matching SHA-256 before this annotation. Historical missing-source and approval statements below are superseded. HEAD is feadf79d227c100415cba644db1c499e9941714e. Scope is tools/agent-workflow plus this task and owned scratch; no delegation.

Configuration impact owners: worker_profiles.json/load_worker_profiles (advisor, nudge, window, loop, turn timeout); guard_config.json/guard_config.SCHEMA (hook deadline, project admission cap, structured question evidence); memory_hooks.json/SPEC (output, inbox/event, PM thresholds, retrieval); codex/agy schemas and profiles (contained home/cache/temp/native settings). No image inference or GPU settings change.

Research evidence: inspected current project-owned parsers, schema and consumers at HEAD; RegistryLock surrounds the shared start/send registry mutation for all three backends. Python stdlib APIs already used by these modules are retained. Codex admin setup and hook transport truncation are unverified: no network permitted; no claim of either is made. The supplied scout/unicode findings are the hazard catalogue; malformed structures, identity uncertainty, concurrent admission and exception paths must refuse.

## Steps

### Continuation baseline at `cf88a5cd`

- Implemented in the baseline, awaiting verification: P6-01/02/07/10/13–20/22/23 and W2-F1/F2/F5/F6/F7/F8. This records source disposition only; earlier partial test counts are historical.
- Partly implemented: P6-03/W2-F3 (review script has a malformed parameter declaration), P6-04 (shared check exists, reservation/read errors and contention still need review), P6-05 (backend examples changed, guard paths still pinned), P6-11/12/W2-F4 (home/cache changes exist, persisted identity and path validation need review), P6-08/09 (configured limits need consumer and fixture checks).
- Open evidence: P6-06 sandbox setup and P6-21 host truncation. The latter's local budget reclassification is already implemented. No cited module is missing from this supplied baseline. No runtime edits were made by the continuation before this inventory.

1. Corrected the malformed duplicate-target patch using one Update, then verified the approved plan's hash.
   Result: full approved Step 0 copied; no new approval gate, no Git writes or live workers.
2. Reconciled all 31 scout entries and migrated structured briefs/questions, worker settings, shared admission and memory budgets.
   Result: 42 new CPU contract tests passed; first broad run interrupted during fixture migration, then 243 launcher tests passed with 24 failures rooted in the old outside-root home fixture; not a passing suite.

3. Continued the held build and fixed the incomplete launcher, question-evidence, storage and native-command paths.
   Result: scoped verification and external blockers are recorded in the completion report.

## Brief header (decision 336)

- **Goal:** repair C7 tooling under decisions 628-633, R-261; no natural-language meaning rules, hidden operational defaults or weaker gates.
- **Done check:** every applicable finding/sibling has a disposition and red-before/green-after proof; each setting has override and refusal coverage; focused checks pass; full per-key audit, self-review and cleanup complete. Missing source stays unresolved.
- **Scope:** `tools/agent-workflow/`, the assigned task file, task-owned scratch. No other cluster, PM files or Git writes.
- **Run limit:** bounded foreground CPU checks through canonical test slots, at most two workers; no full suite, installs, network, providers, GPU, secrets or detached children. No wall-clock allowance specified.
- **Trivial:** no.

## Step 0 (decision 336; before any edit)

### Unknowns and failure modes

- HEAD/branch match the brief: `1636b5f18790e6e1a3c0ca1a580905421f925d7d`, `r3-afix-c7`. P6 audited `a82fd0df`, a different snapshot. Tracked inventory lacks `codex_backend.py`, `agy_backend.py`, both backend profiles, `codex_home.example.toml`, `gemini-review.ps1` and native-authority modules cited there. Never recreate or silently import them.
- Changing only named regexes would leave semantic siblings in brief Git negation/carry, question evidence parsing, recall stopwords and prose supersession detection. Structured fields must migrate together with validators, callers and tests.
- Busy count and reservation must be atomic, including resumes. Unknown process identity is not free capacity. This snapshot has only the Claude worker launcher; all-family admission needs the intended source and registry identified.
- Profiles, generated hooks, PM settings, memory hooks and test doubles all carry operational values. Missing fields must refuse; negative values must not clamp. Existing tests explicitly bless fail-open question behavior and old prose rules.
- Required task-file write failed and remains unresolved. Read/Grep tools are unavailable; scoped PowerShell reads produced router warnings. Node REPL was denied by the exact-role allowlist and not retried; `rg` is absent. An initial broad Git status warned about the secret directory; subsequent Git reads were scoped, and no secret content was read.

### Questions (ranked, with proposed answers)

1. **Source and task-file availability:** how will PM supply the missing P6 source and make the required task-file write available? Proposed: PM resolves both in this checkout; absent-source IDs remain open. No cross-checkout edits, speculative modules or alternate write mechanism to the failed destination.
2. **Structured contract approval:** approve `Git: forbidden`, `Change: fix|other`, canonical `Test sets:` IDs, explicit environment state for `ANTHROPIC_BASE_URL`, and structured run preconditions alongside `Kind:`? Proposed: yes, with missing/duplicate/invalid fields refused and prose opaque. Questions use typed decision/rule IDs and reopening references bound to exact NFC quotations from authoritative user evidence. Freeze names/consumers before code.
3. **Capacity and external ownership:** which registry provides project-wide all-family admission, and who updates external callers/docs? Proposed: one locked reservation path, configured cap 5 per decision 613, no family exclusions, unknown identity refused; PM handles out-of-scope callers and shared docs/decision/lesson updates. Name any required outside code file and stop before changing it.

### Plan and finish checks

1. Reconcile every P6 finding against current bytes, then trace all changed values/rules through callers, profiles, hook settings and tests. Finish: exhaustive owned site table with current file:line, consumer, classification, disposition and regression.
2. Replace brief/question meaning rules with validated structured fields and exact NFC evidence binding; fix invalid-config and exception allow paths. Finish: rewritten old-rule tests, malformed/Unicode/duplicate/missing-field regressions and invariant property tests. No semantic decisions from prose.
3. Move operational advisor/deadline/window/nudge/loop/cap/output choices to existing config owners; update every committed role/example and affected fixture. Finish: every key has a consumer, non-default override test and missing/invalid refusal tests; no clamp or hidden default.
4. Enforce atomic admission for start/resume and available backend routes; make unknown identity visible. Supplied backend source must refuse absent/outside homes and contain child cache/temp paths. Finish: synchronized contention/mixed-family/resume/failure/cleanup/path tests with labelled doubles only.
5. Run focused checks and red proofs, then 3-10 changed-line mutants on scratch copies only. Self-review once, update owned README at acceptance, complete individual audit rows, remove scratch and leave no process running. Missing source prevents declaring the task complete.

**Fail-closed allowlist invariant:** a protected action proceeds only after its recognized structured contract and every required setting validate, evidence binds to authoritative data, and locked admission grants capacity. Missing, invalid, ambiguous or unverifiable data and guard exceptions never become permission, free capacity, provider/model substitution, outside-root storage or success. Prose never decides intent or authority. Exact NFC quotations bind evidence only. A broken config cannot implicitly choose warn/off.

**Sibling sweep:** inspect the entire owned tree, including JSON, PowerShell, tests and support. Search semantic word sets/regexes; model/provider/route choices; numeric defaults/caps/clamps; missing-field fallbacks; exception-to-allow; home/cache/temp fallbacks; admission/lifecycle races; tests blessing old behavior. Inspect context, not self-declared labels. Inventory each retained literal as configurable, protocol-bound, artifact-bound, safety-bound, test-only or defect with reason and test.

### Initial sites (relative to tools/agent-workflow; not exhaustive)

| Site | Disposition |
|---|---|
| `brief_lint.py:66-81,138-180` | Replace Git action negation/carry meaning with structured Git policy. |
| `brief_lint.py:197,206-253,288-295,327-349,433,456` | Replace fix/set/smoke/environment wording inference with structured fields. |
| `tests/test_brief_lint.py:31-36,65-91` | Rewrite SETS/BASE_OK/SMOKE/fix-title fixtures and tests. |
| `cli_worker.py:126,129-141,309-324,1369,1418,1429,1438` | Required config for advisor/nudge/window/loop/timeout. Timeout 300 is inline in this snapshot. |
| `cli_worker.py:332,384` | Configure generated hook deadline sibling. |
| `cli_worker.py:734,1535-1638` | Atomic admission/reservation under existing registry lock; remove negative-loop clamp in this path. |
| `hooks/ctx_nudge.py:42-51` | Trace and configure inbox/events/PM compaction/loop defaults and misleading bound labels. |
| `guard_config.json:67-83`; `hooks/guard_config.py:236-253` | Migrate semantic evidence fields and validator together; retain identifier syntax only where justified. |
| `hooks/question_guard.py:139-146,201-217,255-298` | Structured decision/reopening evidence and fail-closed config/exception paths. |
| `tests/test_question_guard.py` | Rewrite tests that require invalid config/unreadable input to pass; preserve appropriate unrelated-event handling. |
| `hooks/pm_invariants.py:155-192,327,433` | Carry/report unknown identity through consumers rather than silent no-record. |
| `memory_hooks.json:21-27`; `recall.py` | Inspect configured English stopwords and prose supersession siblings; structure decides meaning. |
| `hooks/session_context.py`, `workflow_metrics.py`, `recall.py` | Inspect P6 output/analysis defaults and omissions against current bytes and config consumers. |
| Absent backend/review/platform files | P6-03/05/06/11/12 and wave-2 F3/F4 cannot be fixed against missing source; unresolved. |

## Task brief

- **Responsible role:** assigned implementer; no delegation.
- **Task difficulty and assigned model:** security/configuration/concurrency tooling; user requested Codex Luna; actual model identity not independently verified or claimed.
- **Reasoning effort and reason:** not supplied; no session/model/effort changes.
- **Preloaded skills:** none applied.
- **Current status:** Step 0 proposal; required destination write failed; waiting for PM read and source reconciliation.
- **What was already done:** template/platform/lessons/project entry reads, targeted source/config/test inspection, current/historical snapshot comparison, local recall build/search.
- **Expected output:** repaired owned tooling, class inventory, regression/config/property coverage, audit and scoped handoff.
- **Constraints and security cautions:** no secrets/auth reads, Git writes, outside-cluster edits, live workers, GPU or calls. Canonical venv only.
- **What must not be repeated:** semantic rules relocated to JSON; false safety labels; gate relaxation; missing-source invention; forbidden-tool retries; redundant/full tests.
- **Ignored evidence paths:** supplied `.tmp/afix-input/PM-VERIFY.md`, `FIX-REGISTER.md`, `AUDIT-2026-11-08-FULL.md` P6 at line 2079, classifier tables/raw rows and `unicode-review.md`; historical findings are not current live evidence.

### Research required before code

Trace all changed callers, profiles, settings and tests; identify external consumers without editing them. Resolve missing source first. Verify selected installed API/locking/lifecycle/platform behavior from source; no network authorized. P6-06 sandbox/admin claims need actual selected implementation and primary evidence. Reuse existing notes; PM owns any shared note/index changes outside scope.

### Configuration impact

Worker loader/profiles: advisor/model selection, timeouts, hook deadlines, context/window/loop and admission cap. Guard schema/profile: brief/question pass policies, structured evidence and explicit modes. Memory config/hook settings/examples: inbox/event/output/search/PM thresholds discovered by sweep. Backend profiles: contained home/cache/temp/platform values, unresolved until supplied. All seven worker roles and every affected example/fixture must carry new required keys. No image inference, model execution, geometry, device or precision changes.

## Completion report

- **Work completed:** continued the 36-file WIP at `cf88a5cd`. C7 tooling now parses brief fields and typed question evidence, checks all three launcher backends in one registry reservation, validates identity and configured storage, and uses explicit operational settings. Added tracked C7 contracts and migrated owned fixtures and caller examples.
- **Disposition:** P6-01/02/03/04/05/07/08/09/10/11/12/13/14/15/16/17/18/19/20/22/23 and W2-F1–F8 have source changes. P6-21's label and default budget corrected; actual PostToolUse host truncation is unverified. P6-06 remains open; offline primary evidence for Codex bootstrap privileges was unavailable. You cannot infer bootstrap requirements from a successful run on a provisioned host. No cited source was absent.
- **Initial scope:** The first build left external callers and three importers outside the owned directory. QA round 1 authorized their migration and records the remaining protected path below. The PM owns the brief generator, board writer and local installation profiles.
- **Setup:** use the canonical launcher with `--cwd`. Supply structured briefs and authoritative reopening records. Retire incompatible stored worker rows after checking ownership. Codex/Agy local profiles require validated native executable paths and Codex requires a contained home that the user provisions.

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Current contract and source | Approved C7 brief, `.tmp/c7-scout/findings.md`, `.tmp/afix-input/AUDIT-2026-11-08-FULL.md:2097`, scoped Git reads at `cf88a5cd`/parent `feadf79d` | Raw | Source available for all findings. Prose remains opaque to policy selection. | source-verified |
| Durable lock and process identity | Installed CPython 3.12.10 `msvcrt.locking.__doc__`; existing `cli_worker` PID checks; Windows owned lock contention tests | Raw | Byte-range lock can extend beyond EOF. The retained owner record preserves PID diagnostics, and a stable mutex serializes reclaims. POSIX advisory branch was inspected. | source-verified |
| Native Windows installation identity | `native_authority.py` `windows_roots` at `cf88a5cd` | Raw | Root paths come from literal HKLM installation values. Selected executable still goes through the existing link/writer/identity validation. | source-verified |
| Codex elevated bootstrap | `docs/note/R3-codex-worker-parity.md:7`, PM Codex 0.167.0 evidence; no installed Codex on PATH | Raw | The PM measured base-Python visibility after an elevated read-only grant. Vendor bootstrap requirement remains unverified. Network and live launch were outside scope. | documented / unresolved |
| Hook transport | `tasks/R3_MEMORY_HOOKS_TASK.md:56` and `:59` summarize the primary Claude hook docs | Summary | Both SessionStart and PostToolUse use a documented 10,000-character context limit. Receiver budgets and final output respect it. Current host truncation remains unmeasured. | documented |

### Configuration audit

All JSON paths below are in `tools/agent-workflow`. `C7` refers to `tests/test_c7_contract.py`. Native command tests use runner doubles.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Auto-compact window | `worker_profiles.<role>.autocompact_window` | Protocol range or off; nudge below active window | Seven roles | `test_explicit_flags_override_the_profile`, `test_profile_loader_refuses_invalid_entries` | configurable |
| Nudge thresholds | `worker_profiles.<role>.ctx_nudge` | Increasing positive thresholds or off | Seven roles | Same profile tests and `test_nudge_text_states_the_configured_window` | configurable |
| Prompt cache TTL | `worker_profiles.<role>.cache_ttl` | Claude protocol values | Seven roles | `test_explicit_flags_override_the_profile`, `test_profile_loader_refuses_invalid_entries` | configurable |
| Advisor and Claude model | `worker_profiles.<role>.advisor`, `.model` or explicit flags | Required effective values. Advisor permits off. Refuse option-like and control-bearing identifiers before reservation and command emission. | Seven roles | C7 `test_worker_required_setting_override_and_refusal`, `test_review_claude_option_like_ids_are_refused` | configurable |
| Turn deadline | `worker_profiles.<role>.timeout_minutes` | Positive integer; resumed stored value required | Seven roles | C7 required-setting test, `test_non_default_overrides_reach_the_command_and_the_registry` | configurable |
| Worker role loop warning | `worker_profiles.<role>.loop_warning` | Nonnegative integer; zero disables | Seven roles | C7 required-setting test and `test_negative_loop_is_refused_before_entry` | configurable |
| Project active-worker cap | `guard_config.worker_runtime.project_busy_cap` | Positive int. Known quarantine occupies one slot. Other unknown identity refuses. | 5 | C7 cap override, missing and invalid cap, quarantine and contention tests | configurable |
| Generated hook deadline | `guard_config.worker_runtime.hook_timeout_seconds` | Positive integer, required | 30 s | C7 `test_hook_deadline_override_reaches_generated_hook`, `test_worker_runtime_required_setting_refuses_missing` | configurable |
| External Claude transcript source | `guard_config.worker_runtime.claude_projects` | Required deployment path for the read-only extractor and explicit retirement purge | `~/.claude/projects` | C7 `test_review_transcript_root_override_is_used_by_purge` | configurable |
| Evidence store | `guard_config.question_guard.user_evidence_file` | Required relative path, resolved inside root; strongly typed records and exact NFC | Board user-evidence JSON | C7 `test_exact_nfc_quotation_binding_and_typed_ids`, `test_question_config_failure_blocks` | configurable |
| Windows native Git | `guard_config.native_git.windows` | Trusted absolute or validated Windows installation-relative | Program Files Git executable | C7 `test_native_commands_use_configured_installation_roots`, `test_native_authority_invalid_configuration_refuses` | configurable |
| Windows native termination | `guard_config.native_taskkill.command` | Windows-only installation path or trusted absolute override | SystemRoot taskkill executable | `test_native_tree_kill_uses_configured_command_deadline_and_state`, guard config invalid native authority test | configurable |
| Windows probe shell | `guard_config.tool_broken.probe_shell.windows.paths` | Validated list; native trust retained | Program Files Git Bash | C7 rooted-command test, `test_invalid_values_are_refused` | configurable |
| Native ACL Git, PowerShell, icacls | `codex_profiles.runtime.acl.{git_command,powershell_command,icacls_command}` and `agy_profiles.runtime.acl.{git_command,powershell_command,icacls_command}` | Each required and absolute. Native installation checked by shared authority. | Explicit local profile required | `test_configured_absolute_acl_command_reaches_runner_and_invalid_is_refused` for each key, `test_acl_missing_invalid_and_nondefault_fields`. Real installation qualification is `not_run`. | configurable |
| Codex runtime home | `codex_profiles.runtime.codex_home` | Required, strictly contained and canonical on resume; credential deny bound | `.tmp/agent-state/codex` | C7 `test_home_missing_and_outside_refuse`, `test_outside_home_refuses`, `test_config_overrides_are_honoured` | configurable |
| Native temp and cache storage | Backend runtime `scratch_dir` and resolved worker binding | Contained. Linked paths refuse. Child env replaces ambient destinations. | Backend profiles | `test_configured_scratch_root_binds_temp_and_cache`, `test_runtime_path_and_environment_overrides_have_effect`, and native scratch/path refusal suites | configurable |
| Session note headings | `memory_hooks.inject_headings` | Nonempty heading list. Bad note config admits only the canonical agreement section within a valid total budget. | Committed JSON | `test_nondefault_headings_and_note_budget_limit_actual_injection`, `test_bad_note_settings_preserve_agreements_with_a_valid_total_budget`, loader per-key refusal | configurable |
| Session note budget | `memory_hooks.note_inject_chars` | Positive int, within shared output room | Committed JSON | Same SessionStart tests and note cut test | configurable |
| Session total budget | `memory_hooks.total_inject_chars` | Positive int within documented transport limit. Invalid emits diagnostics only. | 9500 | C7 `test_review_hook_budget_cannot_exceed_transport`, migrated total-budget override and refusal cases | configurable |
| Standing rules budget | `memory_hooks.standing_rules_chars` | Positive int; warns over budget | 10000 | C7 memory schema tests; `test_total_over_configured_budget_is_flagged_first` | configurable |
| PM event producer budget | `memory_hooks.inbox_max_chars` | Positive int within configured event receiver budget | 4000 | `test_producer_and_receiver_use_independent_configured_budgets`, `test_inbox_limit_is_required` | configurable |
| Worker inbox budget | `memory_hooks.worker_inbox_max_chars` | Positive int before file is claimed | 8000 | C7 context budget effect and invalid-budget retains-message tests | configurable |
| PM event receiver budget | `memory_hooks.pm_events_max_chars` | Positive int before file is claimed | 9000 | C7 context budget effect and memory setting refusal tests | configurable |
| PM compaction threshold | `memory_hooks.pm_compaction_near` | Positive int or explicit positive override | 370000 | C7 `test_review_pm_compaction_override_reaches_runtime_context` | configurable |
| Worker default loop window | `memory_hooks.worker_loop_window` | Nonnegative int | 5 | C7 memory setting refusal and `test_loop_window_is_configurable_and_can_be_disabled` | configurable |
| PM default loop window | `memory_hooks.pm_loop_window` | Nonnegative int | 4 | C7 memory setting refusal and `test_pm_loop_window_can_be_overridden_or_disabled` | configurable |
| Recall chunk size | `memory_hooks.recall_chunk_chars` | Positive int, CLI override | 1500 | C7 memory setting refusal and recall build tests | configurable |
| Recall result count | `memory_hooks.recall_limit` | Positive int, CLI override | 10 | C7 memory setting refusal and recall search tests | configurable |
| Recall excerpt size | `memory_hooks.recall_excerpt_chars` | Positive int, validated before search | 160 | C7 `test_review_recall_excerpt_setting_reaches_search_results` | configurable |
| Legacy Gemini review model | `gemini-review.ps1 -Model` | Required protocol identifier | Owned CLI guide | PowerShell AST probe; live dispatch and effect not_run | configurable |
| Legacy Gemini turn deadlines | Both wrappers `-TimeoutMinutes` | Required positive int | Owned CLI guide | PowerShell AST probe; live effect not_run | configurable |
| Legacy Gemini output and label | Launch wrapper `-ExpectFile`, `-TaskName` | Required; explicit empty output permitted; label nonempty | Owned CLI guide | PowerShell AST and Agy static contract tests; launch not_run | configurable |
| Supervisor polling | `-MaxMinutes`, `-PollSeconds`, `-StallMinutes`, `-CliStallMinutes` | All explicitly required, nonnegative minutes, positive polling seconds | Owned CLI guide | PowerShell AST; execution not_run under Start-Process restriction | configurable |
| Supervisor status timeout | `-StatusTimeoutSeconds` | Required positive seconds within signed 32-bit milliseconds | Owned CLI guide | PowerShell AST; effect not_run under Start-Process restriction | configurable |
| Supervisor companion/heartbeat | `-Companion`, `-HeartbeatFile` | Required; explicit empty companion; heartbeat JSON basename | Owned CLI guide | PowerShell AST; effect not_run under Start-Process restriction | configurable |
| Structured vocabulary | Brief fields, typed evidence identifiers, env names, state values and PowerShell output flags | Shared wire grammar | Owned README | Brief property and question contracts | protocol-bound |
| Hook context limit and mandatory agreements heading | Claude hook transport and the PM continuation note format | 10,000-character transport limit and exact canonical heading used for agreement recovery with a valid total budget | Memory settings and owned README | Boundary/refusal, note recovery and producer/receiver budget tests | protocol-bound |
| Registry and path protections | Process identity, mutex byte range, home/private-path refusal and hard-link checks | Fail closed on indeterminate state | Launcher/hook code | Tracked C7 regressions, owned process and guard tests | safety-bound |
| Provider handshake paths and wrappers | Host-owned hooks, fixture digests, owned scratch markers | Bound to existing declarations | Backend profiles | Codex/Agy fixture suites | artifact-bound |
| Synthetic data | Test fixture IDs, worker stubs and mutant inputs | Test harness only | C7/owned tests | CPU doubles | test-only |

### Checks and actual commands

- All pytest commands used canonical `.venv/Scripts/python.exe -B <canonical tools/agent-workflow/test_slot.py> -- <python> -B -m pytest -q`, `-p no:cacheprovider`, worktree `pythonpath`, absolute `--basetemp` under `.tmp/c7-build`. Confirmed import origin `r3-afix-c7/src/image_correction/__init__.py`. No full application suite or application profile edits.
- First bundle (`test_c7_contract`, config key effect, hash scopes, JSON depth, knowledge digest, requirement/runtime pins): **445 passed**, 1 dependency deprecation warning.
- Broad tooling plus 3 outside importers (`-n 2 --dist loadfile --ignore .../test_pm_supervisor.py`): **4,243 passed, 193 failed, 8 skipped**. This diagnostic run overlapped the installation-path migration, so mixed-byte collection failures are not release evidence. It also captured 67 outside-scope old-contract failures and two Windows host process-list failures.
- Historical focused owned run plus transient scratch probes: **1,947 passed, 2 failed, 4 skipped**. The scratch probes were removed. The two fixture failures were corrected and passed on exact-node replay. Two Windows host process-list checks were excluded from that replay.
- Red proof list: prior prose brief lint rejects valid structured policy with opaque prose, prior question guard permits unexpected config errors, and `cf88a5cd` treats a malformed PID as available capacity. All three original-source red proofs passed by observing the tracked regression assertion fail. Their final C7 contracts passed.
- Three scratch-only changed-line mutants were killed: cap boundary comparison, worker inbox cut comparison, and exact NFC quotation comparison. Only target files were copied. Legacy mutant replays `not_run` because the relevant classes were tested by these probes. The three Windows PowerShell AST checks passed for required parameters in Gemini launch/review and the supervisor. The scripts were parsed without executing them.
- Static: `ruff format --check --no-cache <37 changed Python files>` printed exactly `37 files already formatted`. `ruff check --no-cache tools/agent-workflow` printed `All checks passed!`. Strict mypy with `--follow-imports=silent --ignore-missing-imports --no-incremental` passed on brief lint, launcher, Codex/Agy backends, metrics, recall and memory settings (**7 files**). Scoped `git diff HEAD~1 --check` passed.
- Disk: removed the C7 build scratch and all mutant copies. The second cleanup measured **0.514014 GB** reclaimed after the first pass stopped on read-only Git fixture objects. The recovery changed the mode only on single-link read-only fixture files inside the checked scratch root. Total cumulative writes were unmeasured. Supplied scout and Step 0 inputs remain.
- `not_run`: supervisor runtime (uses Start-Process), live workers/provider calls/GPU/network, Linux native run, CI, full 388-module application suite, application `configs/` sweep (no application profile changed). No project Git writes.

## QA round 1 (R-261)

1. Replayed the reviewer and importer cases on `8aec9330` (C7 plus separate HOOK-0171).
   Result: 67 failed and 195 passed in the importers. The focused C7 review run had 23 red cases and 3 controls. The model case first used an incomplete fixture and was rechecked against the old argv builder.
2. Fixed the reproduced classes, migrated all three importers and added consumer evidence for the configuration gaps.
   Result: the table records root causes, sibling checks and dispositions for both reviews.
3. Verified the affected suites, exact replay, mutants and static checks.
   Result: the importer files and the final delta passed. Check counts and remaining restrictions follow.

| Finding | Disposition and sibling sweep |
|---|---|
| C7R-01 | Fixed. Metrics now replay only Claude and isolate bad rows. Exercised a task-file-only Agy row, a Codex row, valid Claude, missing hook config and a malformed timestamp. |
| C7R-02 | Fixed. Scope classification uses the configured collection and inherited or explicit batch targets. Unknown in-scope operations follow mode. Tested out-of-scope operations, unknown single and batch operations in warn/block, and existing set/update/read paths. |
| C7R-03 | Fixed. An unverified owned tree is a quarantined slot. Its row cannot run or retire until PM recovery. Tested capacity across three backends, existing malformed PID, missing PID and reservation contention. Legacy rows still need explicit retirement and native stale leases retain their ownership proof. |
| C7R-04 | Fixed owned supervisor text and expectation. The PM-owned orchestration path was denied by the worker path guard. |
| C7R-05 | Fixed. Restored the documented 10,000-character transport limit. Swept SessionStart total, PM and worker PostToolUse receivers, and standing rules output. The deployment budgets remain configurable. |
| C7R-06 | Fixed the index status disclosure. Decision 630 keeps every row searchable. Tested ordinary, partial, suffix and punctuation references with no prose-driven removal. |
| C7R-07 | Fixed the evidence trust disclosure. Exact NFC and typed IDs bind the PM-written record. Independent authentication against an original message remains outside this record format. |
| C7R-08 / G-5 | Fixed. Checked the six profile keys against launcher help and the Claude guide. Updated PM profile and Gemini timeout documentation. |
| C7R-09 | Fixed the stale scratch-test citation. The reviewer-reported private-path status was outside the diff and is for the PM to verify. This worker did not inspect that path. |
| C7R-10 | Fixed. Enforcing PreToolUse guards refuse malformed input and retain valid unrelated tool behavior. PostToolUse emits a visible config diagnostic and preserves pending inbox data. Read-only monitor consumers retain observer semantics. |
| C7R-11 | Fixed. Refuse option-like Claude model and advisor values in profiles, explicit start and stored resume command paths. The native backend model validators are separate and already reject option-like values. |
| C7R-12 | Fixed. A bad note setting preserves the canonical agreements within the valid total budget. Tested each note field, missing total and unreadable settings. |
| C7R-13 | Fixed the missing consumer evidence in the configuration audit above. Native Git, PowerShell and icacls overrides were tested at the shared runner seam. |
| G-1 | Not reproduced. The committed rule regex already has one capture containing the `S` prefix. The control exercised `S03` and suffixed decision `201a` through the actual shared config. Other guard regexes use full matches or ungrouped search and do not participate in ID comparison. |
| G-2 | Fixed the raw Unicode word class. Reviewed the question normalizer, recall query split, ticked-term pattern and the decision row regex for the same escape. |
| G-3 | Fixed empty and whitespace footer checks and applied the same canonical test to `--require-footer`. Other empty-string guards in the brief parser check field presence or value before use. |
| G-4 | Fixed slice checks to inspect the footer-stripped body. Header rows and brief-marker checks were compared with the same boundary. |

Migrated `tests/unit/test_r3_audit_nonhook.py`, `tests/unit/test_r3_memory_hooks_session.py` and `tests/unit/test_r3_memory_hooks_tools.py`. Updated the contracts consumed by `tasks/PM_POLICY.md`, `tasks/PM_WORKFLOW_RULES.md` and `tasks/USER_STANDING_RULES.md`. `.agents/ORCHESTRATION.md:308,313,314,318` still needs PM edits for the typed brief, explicit Gemini options, configured cap reference and obsolete PID flag. The worker path guard denied the patch as a protected target. `scripts/agy-runner/invoke-job.ps1` is the legacy wrapper's callee. It receives the job's configured deadline and does not consume the old launcher defaults.

HOOK-0171 and C7 both touch `tools/agent-workflow/README.md` in different sections. HOOK-0171 also adjusted checklist formatting in this task file for the session's Stop hook. No HOOK-0171 implementation, fixture or test was edited in this round.

### QA verification

- One pytest invocation at a time, through the canonical `test_slot.py`, with worktree `src` asserted and the venv's Python 3.12.10. Parallel runs used `-n 2 --dist loadfile` with separate absolute basetemps under `.tmp/c7-fix-round`.
- The first combined C7/importer run passed 337 and found one outdated index-count assertion. After that fixture fix, the 42-suite importer run passed 3,550, skipped 2 and found 3 migration or test-fixture failures. All three outside importers passed in that run (78, 90 and 96 tests). The final affected delta passed **222**, including all three failure replays. The subsequent test annotation delta passed **22**. Skips were owned file symlinks and installation ACL access.
- Five single-file mutants killed: absent canonical footer accepted, footer-only slice accepted, quarantined row frees its slot, unknown question action blocks in warn mode, and invalid note setting loses agreements. Scratch replays also proved the baseline forwarded both option-like values and the supervisor still parsed under PowerShell without execution.
- Ruff printed `All checks passed!`. Exact format output: `24 files already formatted`. Scoped strict mypy: `Success: no issues found in 11 source files` for all changed runtime Python. An explicit strict run on all 13 changed test files leaves 187 old diagnostics in 11 files, with zero on edited or added lines. The project default mypy scope is application source.
- `not_run`: `test_pm_supervisor.py` runtime uses the disallowed `Start-Process`; its remedy text and PowerShell syntax passed offline. Two pre-existing Windows process-list cases were deselected for the sandbox. Live workers/providers, Linux host checks, real ACL qualification, GPU, CI and the full application suite were outside this run. The application configs sweep and config/digest/depth bundle were not applicable because no application profile or pinned digest changed.
- Removed **0.238767 GB** of apparent QA verification file bytes. Cumulative writes were not instrumented. Retained the supplied Gemini report and earlier source evidence. No owned process remains and no project Git writes occurred.

## Handoff

- **Current status:** QA fixes are ready for delta review. Acceptance still needs the protected orchestration caller update, PM host evidence and disposition of legacy test typing debt.
- **What was already done:** Reproduced the reviewer cases and importer failures, fixed the deduplicated findings where reproduced, migrated the three importers and closed the named configuration test gaps.
- **What the next agent must do:** Migrate `.agents/ORCHESTRATION.md` as PM and verify the reviewer-reported private-path status before recording the revision. Obtain offline primary P6-06 bootstrap evidence and qualify host transport and process ownership separately.
- **What must not be repeated:** Rerun unchanged suites, infer policy from prose, override unverified process ownership, or report doubles as live evidence.

## Worker completion

- [x] Changes: Fixed the C7 QA findings and migrated the three external test importers. The findings table records the already-fixed G-1 control and protected caller.
- [x] Checks: All 264 importer tests, 222 final delta tests and 22 annotation checks passed. Five mutants were killed. Runtime mypy and all changed-file Ruff checks passed.
- [x] Cleanup: Removed 0.238767 GB of QA verification scratch and retained the supplied reports. No owned process remains.
- [x] Remaining: PM-owned orchestration migration, live host qualification, P6-06 evidence and existing test typing diagnostics.
