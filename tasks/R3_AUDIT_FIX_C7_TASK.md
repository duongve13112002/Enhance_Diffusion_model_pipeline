# C7 audit fixes — approved execution (R-261)

## Approved execution record

PM approved the source Step 0 and answers 1-4; the exact copy was verified by matching SHA-256 before this annotation. Historical missing-source and approval statements below are superseded. HEAD is feadf79d227c100415cba644db1c499e9941714e. Scope is tools/agent-workflow plus this task and owned scratch; no delegation.

Configuration impact owners: worker_profiles.json/load_worker_profiles (advisor, nudge, window, loop, turn timeout); guard_config.json/guard_config.SCHEMA (hook deadline, project admission cap, structured question evidence); memory_hooks.json/SPEC (output, inbox/event, PM thresholds, retrieval); codex/agy schemas and profiles (contained home/cache/temp/native settings). No image inference or GPU settings change.

Research evidence: inspected current project-owned parsers, schema and consumers at HEAD; RegistryLock surrounds the shared start/send registry mutation for all three backends. Python stdlib APIs already used by these modules are retained. Codex admin setup and hook transport truncation are unverified: no network permitted; no claim of either is made. The supplied scout/unicode findings are the hazard catalogue; malformed structures, identity uncertainty, concurrent admission and exception paths must refuse.

## Steps

1. Corrected the malformed duplicate-target patch using one Update, then verified the approved plan's hash.
   Result: full approved Step 0 copied; no new approval gate, no Git writes or live workers.
2. Reconciled all 31 scout entries and migrated structured briefs/questions, worker settings, shared admission and memory budgets.
   Result: 42 new CPU contract tests passed; first broad run interrupted during fixture migration, then 243 launcher tests passed with 24 failures rooted in the old outside-root home fixture; not a passing suite.

Required destination: `tasks/R3_AUDIT_FIX_C7_TASK.md`. The patch write failed; the seed remains unchanged. This small report preserves the proposal for PM review. No runtime, configuration or test changes were made.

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

- **Work completed:** discovery and Step 0 proposal only; required task file unchanged after failed write.
- **Result and evidence:** source gaps and initial sites recorded; no runtime/config/test changes or completion claim.
- **Important changes and reasons:** this temporary report preserves reviewable work after the task-file write failed.
- **Problems, risks and remaining work:** resolve ranked questions and PM plan gate, then implement and verify.

### Research evidence

| Question | Source/version | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Current bytes/source availability | Scoped Git reads, HEAD 1636b5f1 | Raw | Correct checkout; cited newer backend modules absent. | source-verified |
| Historical audit applicability | Supplied P6 at lines 2079-2238 and classifier rows | Raw selections | P6 used a82fd0df; recheck each finding on current source. | documented |
| Current consumers/defaults | Owned brief/worker/question/guard files, JSON profiles and tests at HEAD | Raw targeted reads | Semantic rules, defaults and fail-open behavior remain; full closure pending. | source-verified |
| Plan approval | Template and PM_WORKFLOW_RULES.md:19-23, assignment | Raw | PM reads/responds before build. | documented |
| Environment/recall | Canonical venv pip --version; recall --help/build/search | Raw output | Python 3.12, pip 25.0.1; recall indexed 242 files/6260 chunks. Searches 632/613 returned unrelated hits; assignment remains authority. | experiment |

### Configuration audit

All rows are planned, **not_run**. Before acceptance replace grouped rows with every concrete key and its actual test evidence.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Advisor/model choices | Worker schema; keys pending | Explicit configured IDs | All roles | not_run, plan gate | configurable |
| Turn/hook deadline | Worker/tool schema; keys pending | Valid required duration | All affected roles/examples | not_run, plan gate | configurable |
| Context/window/loop | Worker/PM config | Types and cross-field invariants; no clamp | All affected profiles/settings | not_run, plan gate | configurable |
| Project busy cap | Shared config/locked admission, source pending | Positive integer; atomic reservation; unknown refused | Explicit 5 | not_run, override/refusal/contention/resume planned | configurable |
| Output/search/inbox/events | Existing memory/tool owners | Required values; real consumers | All affected configs | not_run, sweep pending | configurable |
| Brief/question pass policies | Guard/tool schema and structured fields | Missing/invalid refused; exact NFC evidence binding | README/examples | not_run, schema/property/error tests planned | configurable |
| Backend paths/platform | Absent schemas/profiles | Containment after link resolution; no home fallback | Source missing | not_run, unavailable implementation | configurable |
| Parser identities/integrity | Per-site inventory pending | Syntax only; reason required | Schema vocabulary | not_run, sweep pending | protocol-bound |
| Synthetic fixtures | Owned tests | Labelled test-only data | Test fixtures | not_run, red/green pending | test-only |

### Checks and actual commands

- Actual: scoped Git/source reads; canonical `.venv/Scripts/python.exe -B -I -m pip --version`; `recall.py --help`; `build --db <worktree>/.tmp/c7-step0/recall.sqlite`; search 632 and 613 with `--limit 3 --db` that path. No application import probe or tests yet.
- After approval: assert candidate `image_correction` origin through the limiter; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, PYTHONPATH and pytest `-o pythonpath` at absolute candidate `src` with forward slashes; task-local absolute TEMP/TMP/basetemp/scratch.
- Every test/probe/mutant via `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- <canonical-interpreter> -m pytest ... -q -n 2 -o pythonpath=<candidate-src> --basetemp=<task-path>`. Scratch roots for red proofs/mutants. Foreground, labelled doubles only.
- Selection: test_config_key_effect, test_evidence_hash_scopes, test_json_depth, digest-pin suites, every changed-module importer, configs sweep if profiles change, and affected owned suites. Inventory exact paths before running. No full suite.
- Ruff/format/mypy/tests/red proofs/mutants/live/platform checks: **not_run**, Step 0. Quote exact format-check output when run. No GPU/quality/performance claim.

## Handoff

- **Current status:** waiting for PM plan read; task destination write and source gaps unresolved.
- **What was already done:** scoped discovery, initial class inventory and configuration impact.
- **What the next agent must do:** read proposal, resolve questions, place approved template in required task file, then implement. PM arranges fresh security/lifecycle pre-mortem/review; worker spawns no sub-agents.
- **What must not be repeated:** no code before approval, treating historical findings as current proof, credential access, outside-owner changes, live launch or claiming unrun checks passed.

## Worker completion

- [x] **Changes:** saved the Step 0 proposal in this report only; the required task-file write failed and its seed remains unchanged. No runtime, configuration or test edits.
- [x] **Checks:** confirmed assigned HEAD/branch and inspected scoped source/config/test evidence. Scoped Git status shows no changes under `tools/agent-workflow/`; the seed task file is untracked. Tests, lint, format checks and mutants are `not_run` because PM has not read the plan.
- [x] **Cleanup:** removed the owned 12,312,576-byte recall database; `Test-Path .tmp/c7-step0/recall.sqlite` returned `False`. Kept this cited report. No workers or background processes were started.
- [x] **Remaining:** PM must resolve the task-file write failure, identify/supply absent P6 source and review the structured-contract/admission plan. All implementation, regression proofs, per-key configuration audit and acceptance checks remain pending; this checklist records Step 0 status, not task completion.
