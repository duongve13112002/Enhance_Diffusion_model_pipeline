> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2-P8FIX attempt 1

## Task brief

- **Task name:** R2-P8FIX attempt 1, accepted P2 findings F1 and F2.
- **Responsible role:** Implementer; PM retains triage, independent review and integration.
- **Task difficulty and assigned model:** Tier 2, GPT-6.1 Sol on Codex, assigned by the user. High risk because F2 owns process lifecycle. Host reasoning-effort setting is not independently asserted.
- **Preloaded skills:** [.claude/skills/config-audit/SKILL.md](../.claude/skills/config-audit/SKILL.md), [.claude/skills/handoff-report/SKILL.md](../.claude/skills/handoff-report/SKILL.md).
- **Objective:** Align request timeout admission with configured policy under the shared protocol ceiling; unconditionally clean up every successfully spawned operator child.
- **Current status:** REVIEWING; implementation complete, independent review pending PM.
- **What was already done:** Astra audit reproduced both defects; PM accepted F1/F2. Branch `r2-p8fix-20261007` starts at `450e2b3`. Audit supplied untracked and must be committed intact.
- **Scope and affected files:** `correction_api.py`, `wp8_live_process.py`, affected unit tests and this task record. F3 and `R2_FINAL_REPORT_DRAFT.md` belong to PM and must not be edited.
- **Expected output:** Runtime repairs, request-boundary and labelled lifecycle regressions, 3-10 focused mutants, static checks, scope inventory and local commit (or staged changes if Git is blocked).
- **Acceptance criteria:** 4,800 s works with a 4,800 s cap; above-policy input refuses clearly; 86,400 s is the protocol maximum; the default stays 3,600 s. Reader startup/poll interruption always stops the child; only a started reader is joined; unverified ownership is retained and cleanup failure takes precedence.
- **Constraints and security cautions:** Canonical `.venv` read-only; worktree source and temp; no user site/bytecode; at most two pytest workers; affected tests only; no installs, GPU, provider calls, secrets access, new real-child tests or historical evidence rebinding. No push assigned.
- **What must not be repeated:** F3 edits, full-suite testing, historic evidence qualification or deployment claims from doubles.

### Research required before code

1. Which schema and execution layers enforce the deadline, and do sibling request models contradict their configured limits?
2. What do installed Python `Thread.start` and `join` require on failed startup? Which project owners retain unverifiable cleanup?
3. Which successful spawn sites transfer ownership safely or protect fallible post-spawn work?
4. Which evidence digests include the changed runtime files?

### Configuration impact

- Deadline: `CorrectionApiLimits.max_deadline_seconds` in `correction_api.py`; factory source is `CorrectionServiceSettings.job_timeout_seconds` in `config.py`, wired by `correction_jobs_api.py`. Schema `ReviewedCorrectionExecutionEnvelope.timeout_seconds` uses `MAX_CORRECTION_JOB_TIMEOUT_SECONDS` (86,400) from `config.py`; execution continues to apply the configured cap. No profile default changes: `configs/dev.yaml` and `configs/services/correction.example.yaml` stay at 2,400 s, `configs/linux-h200.yaml` stays at 4,800 s, and the standalone API default stays at 3,600 s.
- Lifecycle: `ResourceSettings.service_stop_timeout_seconds` and `release_poll_interval_seconds` in `wp8_contracts.py`, declared by `configs/evaluation/wp8.example.yaml`; operator timeout remains its existing configured argument. Stop/join use the existing setting; no new setting or retry. The example remains stop 60 s, operator 600 s and release poll 1 s.
- Not affected: model identity/format/provider/endpoints, device topology/dtype/RAM/VRAM, worker/batch/concurrency limits, geometry/steps/guidance/strength/seed, caches/temp/output destinations. This repairs wire admission and owned-child exception handling without altering those values.

### Pre-code failure catalogue

Invariant: a request within the protocol bound reaches configured-policy admission; after spawn, any failure attempts bounded owned cleanup, and unknown tree state cannot look like success.

| Class | Attack / regression | Planned tracked coverage |
|---|---|---|
| Protocol/configuration | 4,800 accepted by policy but refused by schema; limit+epsilon; protocol+epsilon; NaN/infinity/zero | Request-boundary parameter matrix and schema maximum |
| Concurrency/lifecycle | Reader constructor/start fails; stdout property fails; polling or clock/sleeper interrupts | Labelled child/reader fault matrix |
| Failure precedence | Original exception plus verified stop; false/raising stop; join failure | Exact original exception identity, cleanup reason and retained-owner checks |
| Ownership/platform | Missing pipe; timeout; unverified Linux/Windows owner | Existing operator/owner tests and new stop-failure cases |
| Identity, Unicode, negation/quantity | No semantic parser, image or authorization changes | Not applicable; request fixtures retain existing identities |

The Astra audit is existing independent pre-code evidence, not a cross-family pre-mortem. A fresh other-family run is `not_run`: no other-family callable tool is available and the brief forbids additional real child processes. PM must arrange the high-risk independent reviews; this implementation does not claim that review gate passed.

## Completion report

- **Work completed:** Fixed F1's wire bound and added the clear `execution_deadline_exceeds_api_policy` refusal; fixed F2 with post-spawn finally cleanup, bounded started-reader join, retained owner on raised stop, and cleanup-error precedence. Added six HTTP boundary cases, a generated timeout invariant, 24 post-spawn fault/stop combinations and two join-failure cases. Preserved the supplied Astra report intact.
- **Result and evidence:** 130 affected tests passed; the existing child-import probe additionally passed once with explicit parent/child source-origin guards. Seven focused copied-source mutants killed. Ruff, formatting, flake8 and runtime strict mypy passed. Full changed-file strict mypy reports 23 inherited test errors; baseline comparison is recorded below and in `R2_P8FIX_CHECKS.json`.
- **Important changes and reasons:** Use the shared bound without widening deployment defaults; cleanup failure is stronger than a startup/polling failure because an owned tree may remain alive.
- **Problems, risks and remaining work:** Independent high-risk reviews pending PM.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Deadline layers | `correction_api.py`, `correction_jobs_api.py`, `config.py` at `450e2b3`; supplied Astra audit | Raw source and report | Envelope alone retains obsolete 3,600 bound; execution already compares configured API policy; service factory uses job timeout | source-verified |
| Field API | Installed Pydantic 2.13.5 `fields.py`, `Field` signature/source | Raw installed source/signature | `gt` and `le` constrain schema/validation; strict float with finite parent model; CPU-only value validation, no device or lifecycle allocation | source-verified |
| Reader API | CPython 3.12.10 `Lib/threading.py`, `Thread.start`, `Thread.join` | Raw installed source | Start can raise before starting; join before start raises; bounded join returns None and requires `is_alive` check; host threads, no device/dtype | source-verified |
| Ownership | `OwnedProjectChild.stop`, `spawn_owned_python`, `owned_services` at `450e2b3` | Raw source | False stop retains owner; service session uses an enclosing finally; runner lacks it | source-verified |
| Evidence scope | `test_evidence_hash_scopes.py`, scope lists and `wp8_evaluation.implementation_closure` at `450e2b3` | Raw source | Import-closure and whole-package WP8 scopes require a scope inventory; historic bytes remain frozen | source-verified |
| Generated tests | Existing `tests/conftest.py` Hypothesis `ci` profile and installed Hypothesis (version in checks JSON) | Raw repository setup and executed test | Derandomized, database-free float generation covers the positive protocol-bound invariant; no device or inference | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Wire timeout maximum | `ReviewedCorrectionExecutionEnvelope.timeout_seconds` | Strict finite positive float, shared 86,400 ceiling | Generated reviewed-correction/OpenAPI schema | `test_reviewed_request_deadline_boundary`; `test_reviewed_timeout_matches_protocol_bound` | protocol-bound |
| Effective API timeout | `CorrectionApiLimits.max_deadline_seconds`; `correction.service.job_timeout_seconds` | Existing positive <= protocol cap, execute checks requested <= configured | Existing correction profiles above; no changes | `test_reviewed_request_deadline_boundary`: 4,800/default/above-limit/86,400 | configurable |
| Stop/join bound | `ResourceSettings.service_stop_timeout_seconds` | Existing strict positive <=600 validator | `configs/evaluation/wp8.example.yaml` | `test_operator_runner_cleans_up_every_post_spawn_failure` asserts non-default 17 s for stop and join | configurable |
| Poll interval / operator deadline | `ResourceSettings.release_poll_interval_seconds`; `operator_command_timeout_seconds` argument | Existing settings/argument flow preserved | WP8 comparison example | Existing hung-child test plus polling interruption | configurable |
| Cleanup proof and retention | No user switch | Stop on every post-spawn exit; false/raising/interrupted stop retains owner | Ownership safety invariant | `test_operator_runner_cleans_up_every_post_spawn_failure`; `test_operator_runner_join_failure_respects_cleanup_precedence` | safety-bound |
| Reader-start marker (`False`, `True`, `None`) and exit-code sentinel | No user setting | Join only after successful start; incomplete result never succeeds | No deployment default added | Fault matrix; existing `test_operator_runner_captures_one_bounded_result_and_stops_its_tree` | safety-bound |
| HTTP 422, new deadline-policy error and retained operator reason codes/messages | No user setting | Fixed redacted refusal vocabulary; no raw exception details enter the wire | Generated endpoint contract, unchanged operator result protocol | HTTP matrix and stop/join fault matrix | protocol-bound |
| Existing bounded output limit, operator log label and argv vocabulary | `MAX_OPERATOR_OUTPUT_BYTES`, `_OPERATOR_ARGUMENTS` | Output remains bounded; existing command/path allowlists retained | No changed default or path | Existing bounded-result test; reader constructor asserts bound | protocol-bound |
| Fixture timeouts/IDs/messages/17 s stop override and boundary numbers | Test-owned values only | Labelled doubles and tiny existing fixtures | Tests only | New matrix and property tests | test-only |

No new artifact-bound literal or known defect literal is retained in the runtime delta. Existing service startup, shutdown, poll and output values are passed through unchanged.

### Sibling sweep

| Site / class checked | Result |
|---|---|
| Reviewed envelope, schema discovery, JSON validate and multipart execute | Fixed shared ceiling; shape validation stays independent of deployment cap; execution checks configured cap before resolver/claim/runner |
| Durable correction jobs (`correction_jobs_api` factory/runtime, `CorrectionServiceSettings`) | Factory supplies `job_timeout_seconds`; shared configuration ceiling already 86,400; transport/planning/support/candidate budgets are separate fields, not substitutes for total job budget |
| `SamRequest`, SAM service and `SegmentationSettings` | SAM wire ceiling 600 s matches explicit configured startup+inference <=600 invariant; not the correction job cap; no contradictory accepted config found |
| Editor request and worker wire contracts; service/Images Edit APIs | No request timeout field with a competing fixed 3,600 bound; editor service startup+inference has its own configured end-to-end invariant |
| `ServiceRequestMetadata`, knowledge/embedding requests, planner wire schema, verification requests, application contracts | Absolute timezone-aware deadline or no caller duration field; no contradictory request cap found |
| VLM/Gemini/verifier/embedding runtime settings; WP8/B3 settings | These are adapter or harness configuration validators, not earlier request schemas that reject an accepted deployment setting; their own bounds remain unchanged |
| WP8 `ProjectOperatorRunner.run` | Fixed all fallible post-spawn work, including pipe access, reader construction/start, clock/poll/sleep and failed stop/join |
| WP8 `ProjectServiceLauncher.launch` | Immediately transfers returned child to `ServiceSession`; no fallible post-spawn preparation in launcher |
| WP8 `ServiceSession.start` / `owned_services` | Child stored before readiness/polling; start and yield enclosed by finally stop |
| WP8 `spawn_owned_python`, Windows `spawn_project_python`, Linux `LinuxOwnedProcess.spawn` | Atomic platform launch rollback; unverified failed owners retained; factory transfers owner immediately, outer BaseException handler closes its log |
| B3 `ProductionRuntime.spawn` / launcher `run` | Owner transferred to tracked child; launch failure tracks unverified ownership; enclosing finally stops started and failed children |
| `owned_service_diagnostics._capture` | Reader startup enclosed by finally; joins only with reader identity, otherwise closes unused read descriptor |
| `qwen_service.start` | Post-spawn readiness enclosed by BaseException cleanup through `_stop_locked` |
| `editor_process._ensure_started`, `sam3_process._start` | Stored owner with BaseException startup cleanup / explicit unverified-guardian state |
| `editor_smoke` qualification and `flux2_smoke` qualification | Successful spawn and all subsequent polling/report parsing enclosed by finally close/reap |
| `embedding_live_smoke` | No direct native spawn site; owned service/session exits use finally/async context cleanup |

This is a scoped source sweep, not universal lifecycle qualification. No additional sibling code change was justified by this acquisition-without-cleanup class.

### Checks and commands

All Python commands use `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r2-p8fix/src`, `CUDA_VISIBLE_DEVICES=-1`, and worktree `.tmp/r2-p8fix` for `TMP`/`TEMP`. No install. Checked interpreter, pip and package origin before validation. Full per-check argv, versions, source hashes and mutant outcomes are in [R2_P8FIX_CHECKS.json](R2_P8FIX_CHECKS.json).

| Check | Class | Actual result |
|---|---|---|
| `python -m pytest -q -p no:cacheprovider -n 2 -o pythonpath=<worktree>/src --basetemp=.tmp/r2-p8fix/pytest-initial tests/unit/test_correction_api.py tests/unit/test_wp8_live_process.py --junitxml=.tmp/r2-p8fix/initial.xml` | unit / mock_contract | 66 passed before adding property/schema assertions |
| Same command with `pytest-final`, `final.xml`, plus `tests/unit/test_evidence_hash_scopes.py` | unit / mock_contract | 130 passed, 0 skipped; 102.36 s |
| Existing `test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one`, `-n 0 -p child_origin_guard`, basetemp `pytest-origin` | unit / import probe | 1 passed, 44.90 s; explicit origin assertion injected into the existing child program; recheck justified because its original probe did not assert child origin |
| `python -m ruff check` on the four changed Python files | static | Passed |
| `python -m ruff format --check` on the same files | static | Passed; four already formatted |
| `python -m flake8` on the same files | static | Passed |
| `python -m mypy --cache-dir=.tmp/r2-p8fix/mypy-final` on the same files | static | 23 existing test-file errors; baseline verification below; no runtime error |
| Same mypy command on the two runtime files | static | Passed, two source files |
| Same strict mypy flags on isolated `450e2b3` copies of the four files, separate project-local cache | static / baseline | Same 23 error signatures as final; inherited typing debt, no new error signature |
| Seven copied-source mutations, focused pytest `-n 0`, source-origin plugin and forward-slash `-o pythonpath=<mutant>/src` | mutation / mock_contract | 7/7 killed; each origin asserted before collection; results and exact replacements in checks JSON |
| `git diff --check`; AGENTS/CLAUDE and parent rules byte hashes | static / integrity | Passed; all rules files share `7bd74e645e6d62f44f5ae280a173e3866ec60123cd6be41ed40b00cd3ab35331` |

Mutant targets: M01 restore 3,600 wire bound; M02 ignore configured API cap; M03 skip stop before successful reader start; M04 skip stop when polling is interrupted; M05 join an unstarted reader; M06 drop owner retention on raised stop; M07 ignore false stop. Only changed lines/fixed findings mutated. No broad or unchanged mutant replay.

### Evidence scope

- `correction_api.py`: top import-closure digests `gemini-reference`, `flux-http`, `qwen-http`, `served` micro-batch and `capacity-one`, plus WP8 whole-package `implementation_closure`. This changes current implementation digests and requires PM qualification decisions; old source-bound evidence cannot be rebound.
- `wp8_live_process.py`: WP8 whole-package `implementation_closure` only; none of the enumerated top/base/service editor scopes contains it. Memberships are recorded in checks JSON.
- The two changed test files and task/checks/audit documents are not members of those runtime module digests. New task/checks files were absent from historical sealed inventories; the supplied audit is an immutable report of its own older audited commit, not a current-source qualification.
- No profile, immutable evidence, freeze, packet, report binding or ledger was modified. GPU/cloud/quality/performance requalification is `not_run`.
- Supplied Astra report SHA256: `44bbb46298c8cde8ab5357adf1c60e6813f74b97ddb6e6cb9b07169b9fd94d07` (33,117 bytes).

### Self-review and not_run

Self-reviewed the complete runtime/test diff for correctness, configured-policy ordering, strict/finite boundaries, startup/interrupt/stop/join paths, ownership retention, exception precedence, resource bounds, platform-neutral flow, secrets/storage, schema exposure, source hashes, and claim limits. Two newly introduced test typing issues were corrected before final static checks. Initial shell quoting broke a research `-c` expression; a project-local script restored the intended import-origin check before runtime edits.

- `not_run`: GPU/cloud inference, visual/quality/performance acceptance, Linux native lifecycle, multi-GPU/multi-host, full suite, CI, fresh qualification, provider calls, installs, historical mutant replay and push (outside assigned scope).
- `not_run`: fresh other-family pre-mortem and independent Sol/Gemini high-risk reviews; PM must arrange them. Existing audit plus implementer catalogue is not represented as those reviews.
- PM updates shared plan/status/snapshot and current-facing docs once at acceptance under decision 113. This intermediate attempt records its plan, findings and handoff here; F3 draft remains untouched.

### Cleanup and Git delivery

Removed all owned scratch: `.tmp/r2-p8fix` (pytest basetemps, copied mutants, baseline source, mypy caches and helpers), `.tmp/hypothesis` and the two empty test-owned roots under `.tmp/tests`. Checked resolved containment and every directory/file for links and junctions before removal; none found. Reclaimed **590,621,493 file bytes (563.26 MiB)**. No scratch reports remain; the small tracked-intended `R2_P8FIX_CHECKS.json` preserves results, commands, errors and hashes. No server or worker was started by the repair tests; existing import-probe children exited successfully.

Configured Git identity verified: `duongve13112002 <71595470+duongve13112002@users.noreply.github.com>`. `git add --` for the seven intended files failed with:

```text
fatal: Unable to create 'D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r2-p8fix/index.lock': Permission denied
```

The canonical Git metadata is outside the writable root and read-only in this sandbox; approval policy is `never`. No commit, staging or push is claimed. The brief requests staged changes if commit is blocked, but staging is itself blocked here. Four modified Python files and three untracked task/checks/audit files are left intact for PM staging and commit. No unrelated files changed, and `R2_FINAL_REPORT_DRAFT.md` is untouched. Branch remains `r2-p8fix-20261007` at `450e2b3`.

## Handoff

- **Current status:** REVIEWING, implementation and scoped validation completed; independent review pending.
- **What was already done:** F1/F2 repaired; 130 affected tests and the guarded existing child probe passed; seven mutants killed; ruff/format/flake8/runtime mypy passed; all 23 test mypy error signatures matched the base. Research/configuration gates and scope inventory recorded; audit preserved; scratch removed.
- **What the next agent must do:** Arrange the fresh Sol/Gemini high-risk reviews and disposition the unavailable other-family pre-mortem; inspect the seven-file delta and inherited typing evidence; stage and commit from a Git-writable environment using the verified user identity. PM handles F3, shared records/docs at acceptance, historical-evidence disposition, integration and CI.
- **What must not be repeated:** No historical rebinding, secrets access, provider calls, full suite, new live process launches or unchanged mutant/static replay without new evidence. Do not claim release readiness, current-source live qualification, staging or a commit from this attempt.

## PM triage of attempt 1 (2026-10-07)

- Sol review READY (tasks/R2_P8FIX_REVIEW_1_SOL.md); Gemini review pending. Sol reproduced an inherited P2 in unchanged code, same class as F2: wp8_live_runtime.py:984/987 ServiceSession.stop() stops cleaning remaining children when stop() or the port-release probe raises KeyboardInterrupt. A missed sibling, so attempt 2 costs no ladder budget (AGENTS.md section 13). Attempt 2 (Sol) fixes it at class level.

## R2-P8FIX attempt 2 (2026-10-07)

### Task brief

- **Task name:** R2-P8FIX attempt 2, R1 multi-owner teardown interrupt repair.
- **Responsible role:** Implementer; PM owns independent review and integration.
- **Task difficulty and assigned model:** Tier 2, GPT-6.1 Sol on Codex, explicitly assigned by user; high-risk lifecycle work. No host effort setting independently asserted.
- **Reasoning effort and reason:** Host setting unavailable; inspect ownership and exception precedence before editing.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** Attempt every remaining owner under bounded cleanup even after a stop/probe interrupt; retain unknown ownership and defer failure until the loop completes.
- **Current status:** REVIEWING; implementation and scoped validation complete, independent review pending PM.
- **What was already done:** Attempt 1 `172fbfd` fixes F1/F2; triage HEAD `6e63a6b` assigns inherited R1. Existing research and review evidence above are reused.
- **Scope and affected files:** `wp8_live_runtime.py`, sibling `sam3_service.py` adapter-unload loop, labelled-double regression tests and this task file. Shared PM records/docs remain PM-owned at acceptance under decision 113.
- **Expected output:** Class repair, sibling inventory, focused tests, 3-10 changed-line mutants, static checks and appended handoff; working-tree delivery only.
- **Acceptance criteria:** Stop and port-probe interrupts do not skip later children; normal reverse-order stop succeeds; unverified owners remain strongly held; first interrupt identity or aggregate cleanup failure is raised only after all attempts. Attempt 1 behavior stays intact.
- **Constraints and security cautions:** Canonical `.venv` read-only; worktree source/temp, no user site or bytecode, CPU labelled doubles, at most two pytest workers; no installs, real-child additions, secrets access, GPU/provider calls, Git mutation or historical evidence rebinding.
- **What must not be repeated:** Full suite, unchanged mutant replay, F3 edits, claims of native/live lifecycle or release qualification.

### Research required before code

1. Which multi-owner teardown loops can skip remaining owners after an interrupt, including nested loops?
2. Which objects keep native ownership alive after unverified cleanup, and what happens after the context manager drops its session?
3. Which existing configured stop/poll bounds apply, and which exception identity/aggregate contracts must remain?

### Configuration impact

- WP8: existing `ResourceSettings.service_stop_timeout_seconds` (strict positive <=600) and `release_poll_interval_seconds` (strict positive <=60, cross-checked against release deadline) in `wp8_contracts.py`, profile `configs/evaluation/wp8.example.yaml` (60 s / 1 s). Both calls retain these configured values; no new bound, retry or default.
- SAM: `Sam3ServiceConfig.shutdown_timeout_seconds` and process-adapter worker shutdown/kill budgets remain unchanged; `_unload_all` only changes failure isolation across existing adapter slots. Existing adapter/lease ownership stays held on a failed unload. Profile `configs/services/sam3.example.yaml`.
- Lifecycle: process-lifetime retention for unverified WP8 sessions is a safety invariant, with no user switch. Successful cleanup removes that retention; unverified children remain in the session for explicit later cleanup.
- Unaffected: model/provider/artifact identity, endpoints, topology/dtype/RAM/VRAM, concurrency/batching, geometry/inference/seed, acquisition, cache/temp/output and all attempt 1 deadline/reader settings. No deployment values or profiles change.

### Research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Interrupt hierarchy | Installed CPython 3.12.10 built-in MRO, guarded canonical interpreter probe | Raw runtime inspection | KeyboardInterrupt and SystemExit inherit BaseException, not Exception; preserve the actual object after cleanup | experiment |
| WP8 cleanup/ownership | `wp8_live_runtime.py`, `wp8_live_process.py` at `6e63a6b`; R1 reproduction | Raw source/report | Session pops owner before proof, catches only Exception, leaves probe unguarded; leaf interrupted stop can bypass retention; session itself must stay strongly held | source-verified |
| Sibling nested loop | `sam3_service.py` at `6e63a6b`, `_unload_all`, `_release_adapter`, `close` | Raw source | Outer close catches BaseException, but inner unload catches only Exception and can skip slots; failed unload retains dirty slot and lease | source-verified |
| Other owner loops | Qwen pool, editor/SAM close, B3 run cleanup and qualification runners at `6e63a6b` | Raw source | Existing per-owner BaseException guards continue cleanup and emit aggregate failures/reports; inventory to be recorded in completion | source-verified |
| Configured bounds | `wp8_contracts.py`, `wp8.example.yaml`, `sam3_service.py` at `6e63a6b` | Raw source | Existing stop/poll and adapter lifecycle budgets reused; no external API, new model or algorithm introduced | source-verified |

### Implementation plan

1. Snapshot the WP8 pending owners; separately guard each stop and port probe with BaseException. Keep failed owners in original order and strongly retain their session; release retention only on proof. Re-raise first non-Exception interruption, otherwise the existing redacted aggregate refusal.
2. Guard every SAM `_unload_all` slot with BaseException and preserve existing aggregate/unhealthy/lease behavior.
3. Add labelled-double tests for stop/probe interrupts, ordinary failures, two interrupts, first-interrupt precedence, retained-owner retry and normal bounded multi-child stop; add nested SAM unload regression.
4. Run affected tests and attempt 1 regressions, strict static checks, 3-10 focused copied-source mutants with origin guards. Record sibling/evidence scope, self-review and scratch cleanup; append final handoff. PM updates shared plan/status/snapshot and docs once at acceptance.

### Pre-edit sibling extension: service worker joins

The final caller sweep found `ConcurrentBatchScheduler.close` in `concurrency.py` joins multiple workers without per-worker guards. A join interrupt can skip remaining joins before editor/SAM cleanup proceeds. Scope therefore also includes this shared live-service owner loop and `tests/unit/test_concurrency.py` as affected coverage.

**Configuration impact:** reuse the existing validated caller `timeout_seconds` and shared monotonic deadline. Editor and SAM `shutdown_timeout_seconds` remain derived from their configured worker shutdown/kill budgets (`configs/services/editor-sdxl.example.yaml`, other editor profiles and `configs/services/sam3.example.yaml`). Failed joins retain their workers in `_workers` and `_unverified_workers`, including across snapshots; no retry, extra budget, new default or setting.

**Research evidence:** raw `concurrency.py` at `6e63a6b` shows unguarded bounded `Thread.join` loop; raw installed CPython 3.12.10 `threading.py` Thread.start/join evidence from attempt 1 is reused. Constructor does not start threads; labelled Thread subclasses permit deterministic interrupt/failure/normal/retry tests without native launches. No dtype/device allocation.

**Plan:** guard every bounded join under BaseException, preserve unknown worker references even if the failed join's thread claims to be stopped, attempt all other joins, then raise the first interrupt or aggregate failure. Retain the existing deadline-expiry refusal when there is no join exception. Add one targeted changed-line mutant, within the 3-10 budget.

Self-review also requires the outer SAM close loop's optional-close lookup to sit inside its existing BaseException guard: lookup is fallible per owner and must not skip later adapter closes. This uses the same SAM configuration impact and ownership inventory above; a labelled property interrupt and one focused mutant cover it.

### Completion report

- **Work completed:** `ServiceSession.stop` guards each stop and port probe independently, attempts remaining children in reverse start order, retains failed children in original order and strongly retains their session. It re-raises the first non-Exception interrupt object after all attempts; ordinary/unverified failures keep `OWNED_CLEANUP_UNVERIFIED`. Successful explicit later cleanup removes session retention. SAM unload and optional-close lookup now guard each adapter under BaseException. The shared scheduler guards every join within its existing shared deadline, retains unknown workers across snapshots and explicit later cleanup, and defers first interrupt or aggregate failure until all joins were attempted.
- **Result and evidence:** 17 new labelled-double cases pass; affected runs passed 276, 73 and 24 tests, respectively, with no skips. These counts overlap and are not additive. Nine changed-line mutants killed. Ruff, format check, flake8 and strict mypy pass on all four changed Python files. Commands, failed mutant nodes, source hashes, scope memberships and cleanup accounting are in [R2_P8FIX_A2_CHECKS.json](R2_P8FIX_A2_CHECKS.json).
- **Important changes and reasons:** A failed stop/probe/join cannot establish teardown, including when an interrupted Thread.join leaves `is_alive()` false. Session retention survives context-manager exit; worker retention survives snapshots. No automatic retry or extra timeout was introduced. SAM keeps its existing aggregate-error and dirty-slot/lease contract. Attempt 1 runtime files are unchanged (`git diff --quiet HEAD -- correction_api.py wp8_live_process.py` with their full source paths passed), and their focused regressions passed.
- **Problems, risks and remaining work:** Independent review/integration pending PM. Unknown ownership intentionally remains held until explicit successful cleanup or process exit. Current source hashes stale prior bound qualification. Canonical evidence inventory is partial because 15 B3 directories deny read access; worktree has no `runs/` tree. No release/live/performance claim is made.

### Additional research evidence

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Interrupted join proof | Installed CPython 3.12.10 `Lib/threading.py`, `_wait_for_tstate_lock`; Thread.start/join evidence above | Raw installed source plus reused attempt 1 source evidence | Exception handler can call `_stop()` before re-raising; a failed join plus false `is_alive()` must not silently discard ownership | source-verified |
| Worker lifecycle and deadline | `concurrency.py`, editor/SAM service callers at `6e63a6b` | Raw source | One existing deadline bounds all joins; live thread targets retain scheduler ownership, and explicit unknown-worker set preserves failed joins across pruning/snapshots | source-verified |
| Optional adapter close | `sam3_service.py` at `6e63a6b` | Raw source | Optional close lookup was outside the per-adapter BaseException guard; lookup interruption could skip remaining adapters | source-verified |
| Class repair | `test_multi_owner_cleanup.py`, guarded canonical CPython 3.12.10; final checks JSON | Executed labelled doubles | Stop/probe/join/lookup interruptions attempt remaining owners; first interrupt identity, aggregate errors, strong retention, successful explicit later cleanup and normal bounded multi-owner stop verified | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| WP8 per-child stop and release bound | `ResourceSettings.service_stop_timeout_seconds` | Existing strict finite positive <=600; passed unchanged to both calls | `configs/evaluation/wp8.example.yaml`: 60 s unchanged | `test_session_attempts_all_children_after_cleanup_exception` observes 17.25 s on both children and probes | configurable |
| WP8 port-release poll interval | `ResourceSettings.release_poll_interval_seconds` | Existing strict positive <=60 and release-deadline cross-check | Same example: 1 s unchanged | Same test observes 0.25 s on every release probe, even after stop interruption | configurable |
| Shared worker-join deadline | `ConcurrentBatchScheduler.close(timeout_seconds=...)`, editor/SAM service shutdown configs | Existing finite non-negative caller bound; every join gets remaining time from the same deadline | `configs/services/editor-sdxl.example.yaml` and `configs/services/sam3.example.yaml`: existing worker shutdown+kill derivation unchanged | `test_scheduler_joins_all_workers_and_retains_unknown_join_state` observes 17.25 s; existing `test_scheduler_rejects_invalid_idle_and_close_timeouts` passes | configurable |
| SAM unload/close lifecycle and held slots | `Sam3ServiceConfig.shutdown_timeout_seconds`, existing adapter shutdown/kill settings; no new switch | Per-adapter BaseException isolation; failed unload leaves dirty adapter/lease ownership; outer close keeps aggregate refusal | Same SAM example; no default or profile change | `test_sam_unload_attempts_every_dirty_owner_and_retains_failed_slot`; `test_sam_close_lookup_interrupt_does_not_skip_remaining_adapters`; service closed with non-default 17.25 s | safety-bound |
| Unknown WP8 ownership and explicit later cleanup | No configurable opt-out; `_UNVERIFIED_SERVICE_SESSIONS`, retained `_started` entries | Strong session/owner references retained on false/raising stop or false/raising probe; verified later cleanup removes retention | Safety invariant, no deployment default | Stop/probe exception matrix verifies original retained child, registry and explicit later cleanup; existing false/stuck-port tests pass | safety-bound |
| Unknown worker ownership across pruning and snapshots | No configurable opt-out; `_unverified_workers` and `_workers` | Failed joins stay held even when `is_alive()` false; successful explicit join clears unknown state | Safety invariant, no deployment default | Scheduler exception/normal matrix and snapshot/retry assertions; M08 kills lost retention | safety-bound |
| Failure precedence and sentinels | Existing `OWNED_CLEANUP_UNVERIFIED`; first non-Exception interrupt; existing SAM aggregate; new scheduler aggregate | Never report success from unknown teardown; original interrupt object preserved after remaining attempts | Redacted fixed cleanup errors, no user-selected failure vocabulary | Session first-interrupt matrix, ordinary-failure cases, SAM cause identity and scheduler matrix | safety-bound |
| Fixed error messages | Existing WP8/SAM refusal messages and `service worker cleanup failed` | Fixed redacted error vocabulary; raw child exception text not added to a wire result | Existing service error contract; no new endpoint or schema | All three owner-loop regression groups check reason/type/cause or interrupt identity | protocol-bound |
| Retained zero clamp, booleans, None and empty collections | No user setting | Existing non-negative remaining-time clamp; false/None mark unknown/failure; collections hold ownership/errors | No new numeric cap, output, artifact or platform literal | Normal stop, non-default deadline, interrupted stop/probe/join and explicit-cleanup cases | safety-bound |
| Fixture bounds, clock, URLs, identifiers, fake PID, exception text and two-owner topology | Test-owned only | Labelled CPU doubles; no child/thread start, listener or inference in new tests | `tests/unit/test_multi_owner_cleanup.py` only | 17 parametrized cases | test-only |

No artifact-bound or defect literal remains in the runtime delta. Identity/provider/device/resources/concurrency capacity/inference/storage settings are unchanged and excluded with concrete reasons in Configuration impact above.

### Sibling sweep

| Owner loop / checked boundary | Result and disposition |
|---|---|
| WP8 `ServiceSession.stop`, `owned_services`, `ProjectServiceLauncher` | Fixed stop/probe interrupt isolation and process-lifetime session retention; start ownership is stored before readiness and enclosing finally remains |
| WP8 `ProjectOperatorRunner.run`, `OwnedProjectChild.stop` | Attempt 1 stop/join cleanup and unknown-owner retention unchanged; interrupted leaf stop is now also protected by session-level retention; no new native spawn path |
| SAM `close`, `_unload_all`, `_release_adapter` | Fixed nested unload and optional-close lookup loops; every remaining adapter attempted; unsuccessful unload leaves dirty adapter and lease held |
| Shared live-service `ConcurrentBatchScheduler.close`, snapshots/pruning | Fixed per-worker bounded joins and persistent unknown-worker retention; existing success/deadline refusal preserved |
| Editor `close`, `EditorBackendRegistry.unload` | Existing per-slot/per-backend BaseException guards and aggregate cleanup errors; registry/backend references stay held; shared scheduler fix applies |
| Qwen `QwenSupervisorPool.stop`, supervisor `_stop_locked` | Existing per-supervisor BaseException guards and aggregate failure; supervisor process/lease references stay held unless reaped; no change |
| B3 `run` reverse child loop, `stop_child`, cleanup lease reads and port checks | Existing per-child BaseException loop attempts all owners and reports aggregate failed cleanup; stop phases are guarded and unknown trees prevent scratch deletion; cleanup lease reads contain BaseException; no change |
| Managed embeddings close/cancel/drain | Owned-task cancellation/drain and `gather(..., return_exceptions=True)` join all worker tasks, preserve caller cancellation/cleanup error and backend ownership; distinct async lifecycle, no native child-stop loop changed |
| Editor/FLUX/Qwen qualification cleanup; service concurrency harnesses | Existing BaseException guards across owned native-child/handle/service phases, configured waits and deferred failure; no new multi-child defect found in this scoped sweep |
| Native editor/SAM process pipe loops, Linux guardian descriptor loops, owned diagnostics | Single-child handle/descriptor cleanup, rather than multi-child service owners; outer process cleanup retains unknown ownership and reports failure. OS-native lifecycle is not qualified by this source sweep |

Sweep used raw source and an AST inventory of loops containing stop/close/unload calls, then inspected indirect scheduler/adapter loops and callers. This is scoped source evidence, not universal asynchronous-signal or native lifecycle qualification.

### Checks and commands

Use canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src` (plus the task-owned origin plugin directory only for pytest), `CUDA_VISIBLE_DEVICES=-1`, `TMP`/`TEMP=<worktree>/.tmp/r2-p8fix-a2`. No install. Interpreter, pip, user-site state and package origin verified. The task-owned pytest plugin asserted package/runtime/SAM origin on every run and additionally scheduler origin on the final delta/mutants. All `-o pythonpath=` values use forward slashes. Full argv are preserved in checks JSON even though scratch plugins/copies are now removed.

| Check | Class | Result |
|---|---|---|
| `python -m pytest -q -p no:cacheprovider -p origin_guard -n 2 -o pythonpath=<worktree>/src --basetemp=.tmp/r2-p8fix-a2/pytest-affected tests/unit/test_multi_owner_cleanup.py tests/unit/test_wp8_live_runtime.py tests/unit/test_sam3_service.py tests/unit/test_wp8_live_process.py tests/unit/test_correction_api.py tests/unit/test_wp8_live.py` | unit / mock_contract | 276 passed, 0 skipped, 273.73 s; before scheduler extension and optional-close lookup self-review repair |
| Same flags, `pytest-scheduler`, new regression file plus `test_concurrency.py`, `test_sam3_service.py`, `test_editor_service.py`, `test_managed_service_server.py` | unit / mock_contract | 73 passed, 0 skipped, 16.05 s; after scheduler extension |
| Same flags, `pytest-sam-final`, new regression file plus `test_sam3_service.py` | unit / mock_contract | 24 passed, 0 skipped, 5.60 s; after optional-close lookup repair |
| Final new regression file alone, same origin/basetemp controls, `-n 0` | mock_contract | 17 passed, 0 skipped, 0.41 s; final test/source state |
| `python -m ruff check`, `python -m ruff format --check`, `python -m flake8`, `python -m mypy --cache-dir=.tmp/r2-p8fix-a2/mypy` on `wp8_live_runtime.py`, `sam3_service.py`, `concurrency.py`, `test_multi_owner_cleanup.py` with full paths | static | All passed; strict mypy: no issues in four files |
| Nine copied-source mutants, focused new test selection, `-n 0`, origin plugin and per-mutant worktree basetemp | mutation / mock_contract | 9/9 killed by regression assertions; no collection/setup errors; no broad replay |
| `git diff --check`; byte hashes of AGENTS/CLAUDE and parent AGENTS; unchanged attempt 1 source check | integrity | Passed; rules remain byte-identical; F1/F2 runtime files unchanged |

Mutants: M01 stop catches only Exception; M02 probe catches only Exception; M03 drop strong session retention; M04 last interrupt replaces first; M05 SAM unload catches only Exception; M06 drop pending unknown owners; M07 join catches only Exception; M08 prune unknown worker; M09 move SAM close lookup outside guard. All target changed lines or newly fixed siblings. Old unchanged attempt 1/reviewer mutants are `not_run` under decision 110.

### Evidence scope and limitations

- `wp8_live_runtime.py`: WP8 whole-package implementation closure.
- `sam3_service.py`: Gemini-reference, FLUX HTTP, Qwen HTTP, served micro-batch/capacity-one and WP8 scopes.
- `concurrency.py`: same top scopes plus editor/FLUX/Qwen service qualification scopes. Exact constant memberships and base/current SHA256 values are in checks JSON.
- No scope list, subprocess entry point, immutable report, freeze, ledger, artifact binding or profile changed. Closure-test replay is `not_run`: imports, scope definitions and entry points did not change; membership was inspected directly. Old qualification cannot be rebound to these bytes.
- Read-only old-hash search found 48 accessible canonical `runs/**/*.json` matches. Search exited 2 because 15 B3 directories deny read access; those entries were not bypassed or retried. The worktree has no `runs/`. PM must finish evidence disposition from an authorized environment; this is not an exhaustive stale inventory.
- `not_run`: native Windows/Linux lifecycle, GPU/cloud/provider calls, quality/visual/performance, multi-GPU/multi-host, full suite, CI, installs, fresh qualification, independent reviews and Git mutation/push. New regressions use only labelled doubles; existing scheduler/service tests are bounded CPU contracts. Process census through WMI was unavailable (`Access denied`); no claim of a machine-wide zero-process census.

### Self-review, lessons and cleanup

Self-reviewed all runtime/test changes, acceptance criteria and audit rows: reverse-order/all-owner attempts, bounded stop/probe/join values, first-interrupt identity, ordinary aggregate errors, unknown ownership across context exit/snapshot, explicit later cleanup, normal idempotent stop, nested adapter failures, unchanged API/operator behavior, platform-neutral flow, storage/secrets and evidence scope. This is implementer self-review, not independent QA.

Initial Ruff requested combined context managers; initial mypy could not resolve sibling test-helper imports, then inferred a selected scheduler worker as Thread. Fixed those by combining contexts, using self-contained typed doubles and narrowing the selected worker. A shell `-c` origin assertion lost quotes; moved probes into a task-owned script and verified origin before runtime edits. Prevention: use file-backed probes and type standalone labelled fixtures before full static checks; reuse the existing lessons rather than claim inherited typing errors.

Cleanup first refused to treat the three test-owned `missing-snapshot-root` fixture trees as empty. Source verification bound each tree to `test_service_factory_rejects_missing_verified_snapshot_before_process_creation`; no deletion happened on that failed check. Removed only the recorded scratch root, Hypothesis storage and those three owned fixture roots after absolute containment and no-link/junction checks. Reclaimed **232,335,518 file bytes (221.57 MiB), 1,716 files**. Removed pytest basetemps, copied mutants, mypy/cache/probe scripts and test-created empty setup trees; retained only the small task/checks reports. No server, native child or real thread was started by the new regression doubles; check subprocesses completed. Empty `.tmp/tests` parent is left, with no owned fixture tree remaining.

### Attempt 2 handoff

- **Current status:** REVIEWING. Implementation and scoped validation complete; independent review pending PM.
- **What was already done:** Fixed R1 in WP8 stop/probe cleanup and the sibling SAM unload/close-lookup and service scheduler join loops. Unknown ownership stays held; all remaining owners are attempted before the first interrupt or aggregate failure. Attempt 1 runtime files are unchanged. Seventeen labelled-double cases pass; scoped runs passed 276, 73 and 24 tests (overlapping counts), nine mutants were killed, and ruff/format/flake8/strict mypy pass. Research, sibling sweep and row-by-row Configuration audit are recorded above; no deployment settings changed. Scratch cleanup reclaimed 232,335,518 bytes.
- **What the next agent must do:** Independently review the six-file working-tree delta and [checks record](R2_P8FIX_A2_CHECKS.json), including session/worker retention and nested SAM cleanup. PM completes the partial historical-evidence disposition, shared records/docs at acceptance, integration and CI. Stage/commit only from a Git-writable environment using the user's configured identity. Branch `r2-p8fix-20261007` remains at triage HEAD `6e63a6b`; no staging, commit or push was attempted or claimed.
- **What must not be repeated:** No secrets access, provider/GPU calls, full suite, unchanged mutant replay, new native-child tests or historical evidence rebinding. Do not claim independent QA, release readiness, native/live cleanup, visual quality or performance from these CPU tests. Do not bypass inaccessible B3 evidence directories or the Git sandbox.

## PM triage of attempt 2 (2026-10-07, review round 2)

- Sol delta review FAIL (tasks/R2_P8FIX_REVIEW_2_SOL.md), both reproduced: A2-R1 P2 SAM mixed-failure aggregation reports only errors[0] and loses a later interrupt (also the optional-close lookup path); A2-R2 P2 a scheduler close() retry treats a second join() as proof after an interrupted join, clears unknown ownership and reports success while the callback is still blocked.
- Decision 130: this is the second review round and A2-R2 is not fail-closed (false success), so attempt 3 is a redesign to a stated invariant, not another instance fix.
- Invariant for attempt 3: (1) ownership of a worker, child or slot is released only on completion evidence produced by the owned work itself (for example a done event set in the worker's own finally after its callback returns, or a confirmed process exit), never on join() or is_alive() alone; without that evidence it stays retained and close() fails closed; (2) every multi-owner cleanup attempts every remaining owner within one shared bounded deadline and then raises with interrupt precedence: the first KeyboardInterrupt or SystemExit is re-raised with the other failures attached (BaseExceptionGroup or __context__ chain), otherwise all failures are aggregated. Apply both to every loop attempt 2 touched (wp8_live_runtime.py, sam3_service.py, concurrency.py); inherited unchanged aggregators (editor, registry, Qwen) are listed as residuals, not changed.

## Attempt 3 pre-code brief (template fields; 2026-10-07)

- **Task name / Responsible role:** R2-P8FIX attempt 3 implementer; PM owns review/integration.
- **Task difficulty and assigned model / Reasoning effort:** High-risk redesign, user-assigned GPT-6.1 Sol, high effort; no delegated agent run.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective / Acceptance criteria:** Owned-work completion is the only release evidence; every owner gets an attempt within one shared bounded deadline; first KeyboardInterrupt/SystemExit retains identity and every other failure; both round-2 reproductions, ordered Hypothesis mixes, attempt 1/2 regressions and 3-10 changed-line mutants pass.
- **Current status:** IMPLEMENTING.
- **What was already done:** Read task/template, attempt 2 handoff, review 2, local and canonical parent rules, start indexes, relevant code/tests and lessons. Canonical read-only Python 3.12.10, pip 25.0.1 and worktree import origin verified; no install.
- **Scope and affected files / Expected output:** `wp8_live_runtime.py`, `sam3_service.py`, `concurrency.py`, affected cleanup tests, this task file. Inherited editor/registry/Qwen aggregators remain residuals.
- **Constraints and security cautions / What must not be repeated:** No secrets, commits/pushes, full suite, provider/GPU calls, unchanged mutant replay or historical evidence rebinding. Only worktree scratch; canonical environment read-only, no user site or bytecode; affected pytest at most two workers.

### Research required before code

How can CPython 3.12.10 join bookkeeping become false after interruption? Which exception group accepts KeyboardInterrupt/SystemExit, preserves exception objects and supports attaching all failures?

### Research evidence (before code)

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Interrupted join | https://raw.githubusercontent.com/python/cpython/v3.12.10/Lib/threading.py (`join`, `_wait_for_tstate_lock`, `_stop`, `Event`) | Raw | The acquisition exception path releases a locked sentinel and calls `_stop`; later join/is_alive can say stopped while callback remains blocked. Event set/wait/is_set provide independent callback-owned completion evidence; host-only synchronization, no dtype/device. | source-verified |
| Interrupt aggregation | https://raw.githubusercontent.com/python/cpython/v3.12.10/Doc/library/exceptions.rst (Exception groups, exception chaining) | Raw | BaseExceptionGroup accepts BaseException, including both interrupts; ExceptionGroup rejects them. Constructor preserves exception objects; all-Exception input automatically yields ExceptionGroup. Attach other errors as a cause and re-raise the first interrupt object. | documented |
| SAM timeout contracts | `Sam3BatchAdapter`, `Sam3ProcessAdapter.close/unload`, service `_release_adapter` at c5dbbb6 | Raw | Existing synchronous adapter protocol accepts no timeout. Bound the caller with retained cleanup threads and their own done events; never release dirty slots/leases on join bookkeeping. | source-verified |
| Generated tests | `tests/conftest.py`, Hypothesis 6.168.3 | Raw existing profile | Reuse derandomized ci profile, database disabled; generated ordered finite outcome lists, no new dependency. | source-verified |

### Configuration impact

No new deployment setting or default. Changed deadline scope: `ResourceSettings.service_stop_timeout_seconds` (`wp8_contracts.py`, `configs/evaluation/wp8.example.yaml`) becomes one budget across child stops and port probes; polling interval unchanged. `Sam3ServiceConfig.shutdown_timeout_seconds` (`sam3_service.py`), sourced from `SegmentationSettings.worker_shutdown_seconds + worker_kill_seconds` (`config.py`; `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/sam3.example.yaml`), and explicit `close(timeout_seconds=...)` become one budget across close, unload, scheduler and verification. Scheduler existing finite nonnegative close timeout bounds joins plus completion waits. Completion/error retention are safety invariants, not configurable choices. Identity, providers/endpoints, topology/dtype/RAM/VRAM, queue/batch/admission, inference geometry/steps/guidance/seed and storage paths are unchanged because this only repairs ownership teardown.

### Implementation plan

1. Use shared failure propagation preserving exact first interrupt and all other failures, including nested causes; preserve existing ordinary wrapper vocabulary.
2. Scheduler registers per-worker Event before start, sets it only at the end of owned worker finally, and prunes only on that evidence. Retry never trusts join/is_alive; each join/wait uses remaining shared time.
3. WP8 uses one monotonic deadline across reverse stop/probe attempts and retains unknown children/session.
4. SAM starts retained cleanup operations for every adapter before waiting, handles optional-close and unload independently, serializes per-slot release without holding lifecycle lock over external work, and releases lease/state only after successful owned unload/release. One deadline covers all phases; timeout or unknown operation remains owned.
5. Track CPython injection and mixed SAM regression matrix; property-test ordered owner outcomes and no-loss exception graphs for all affected loops; targeted changed-line mutants, affected tests and static checks. Self-review siblings, record residuals and delete owned scratch. Detailed checks/audit and final one-page handoff remain only in this task file (lean-record rule).

### Attempt 3 detailed validation and self-review

Actual checkout: branch `r2-p8fix-20261007`, HEAD `ec10509873e28267a8db06dcd60ebf3872cedc85`. The three runtime files at this HEAD match review baseline `c5dbbb6` (read-only Git comparison); the brief's baseline source reference remains valid. Worktree rules are release 0.21, canonical parent rules 0.22; both require lean intermediate records. User decision 165 explicitly restricts records to this task file; no shared status/plan/context/docs were edited. AGENTS/CLAUDE remain unchanged and byte-identical.

Commands use absolute canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (`PY` below), Python 3.12.10, pip 25.0.1, pytest 9.1.1, Hypothesis 6.168.3, Ruff 0.16.7, flake8 7.3.0, mypy 2.3.1. No install. Every run disables user site and dependency bytecode, uses worktree-local TMP/TEMP/Hypothesis/tool caches, and asserts package/concurrency/SAM/WP8 import origins. Initial runs used worktree `src` plus the scratch origin-plugin path in PYTHONPATH; final runs use exactly `<worktree>/src` and a scratch entry script whose module path permits the origin plugin (also transferred to xdist workers). Mutants use exactly their copied `src` with the same origin assertion. GPU admission disabled with `CUDA_VISIBLE_DEVICES=-1`.

Define `S=<worktree>/src`, `T=<worktree>/.tmp/r2-p8fix-a3`; all pytest commands use `-q -p no:cacheprovider -p origin_guard -o pythonpath=S --basetemp=T/<name>`. Final entry script invokes `pytest.main` with these arguments. Static entry script invokes `PY -m <tool>` after setting project-local environment. These entry scripts were scratch only and are deleted after completion.

| Check / exact selection | Result | Evidence class |
|---|---|---|
| Initial new test file, `-n 0`, `pytest-new` | 28 passed, 2 failed in 3.38 s: blocked cleanup completed and cleared dirty state, leaving an unconsumed retained task. Repaired inventory to union dirty slots with retained unload operations. | unit / mock_contract / fault injection |
| Nine affected files: `test_multi_owner_cleanup.py`, `test_concurrency.py`, `test_sam3_service.py`, `test_editor_service.py`, `test_managed_service_server.py`, `test_wp8_live_runtime.py`, `test_wp8_live_process.py`, `test_correction_api.py`, `test_wp8_live.py`; `-n 2`, `pytest-affected` | 341 passed, 3 failed in 267.09 s. Legacy deadline test wrappers required no-argument `_worker`; three warnings were that signature mismatch. Completion signalling moved to `_run_worker`, preserving `_worker()` and its wrappers. All three failures then passed. | unit / mock_contract |
| Five files: new test file, concurrency, SAM, editor service, managed server; `-n 0`, `pytest-redesign-final` | 94 passed in 11.40 s, after wrapper repair and timeout/construction regressions, before final self-review additions. | unit / mock_contract / fault injection |
| Final six files: same five plus WP8 runtime; `-n 2`, `pytest-final-delta` | 197 passed, 0 skipped, no warnings, 113.70 s. Includes all 41 cleanup regressions, both CPython interrupt types, SAM mixed failures, two 100-example ci-profile properties and all final self-review regressions. Two subsequent test-only typing edits retain identical executable behavior. | unit / mock_contract / real CPython fault injection |
| Attempt 1 selection in `test_correction_api.py`, `test_wp8_live_process.py`; `-n 2`, `pytest-a1-final`, `-k "test_operator_runner_cleans_up_every_post_spawn_failure or test_operator_runner_join_failure_respects_cleanup_precedence or test_reviewed_request_deadline_boundary or test_reviewed_timeout_matches_protocol_bound"` | 33 passed, 0 skipped, 41.42 s. Other unchanged attempt 1 and WP8 tests passed in the nine-file run; no attempt 1 runtime file changed. | unit / mock_contract |
| `PY -m ruff check`, `PY -m ruff format --check`, `PY -m flake8`, `PY -m mypy --cache-dir=T/mypy` on all four changed Python files | Passed. Final test-only typing fixes use the actual subclass type and a typed lease comparison; mypy has no issues in four files. Test-only lint/format/flake8 replay passed after those fixes; runtime bytes unchanged since final static pass. | static |
| Eight copied-source mutants, `-n 0`, per-mutant basetemp, selected tracked tests only | 8/8 killed by behavioral regressions, no collection/setup failures. Origin asserted for each copy. | mutation / mock_contract / fault injection |
| `git diff --check`; AGENTS/CLAUDE identity; attempt 1 unchanged-source diff; final diff review | Passed; only three runtime files, one test file and this task record changed. Git operations remain read-only. | integrity |

Targeted mutants (no old unrelated replay): M01 prune from `is_alive` (real CPython regression); M02 signal completion before `_worker` (real CPython regression); M03 discard attached failures (six mixed SAM failures); M04 select the last interrupt (property shrank to two ordered KeyboardInterrupt owners); M05 renew WP8 per-child timeout (shared deadline test); M06 clear dirty state before unload returns (ordered property); M07 omit completed retained unload operations (blocked retry test); M08 trust teardown without done evidence (blocked cleanup test). Commands: `PY <scratch>/mutant_check.py` plus the pytest flags above, `-n 0`, `pythonpath=T/mutants/Mxx/src`, and `tests/unit/test_multi_owner_cleanup.py -k <selection>`; selections respectively `real_cpython_join_interrupt`, `real_cpython_join_interrupt`, `sam_mixed_failures`, `ordered_cleanup_outcomes`, `wp8_stop_and_probe_share`, `ordered_cleanup_outcomes`, `sam_blocked_cleanup`, `sam_blocked_cleanup`.

### Attempt 3 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| One WP8 stop/probe deadline | `ResourceSettings.service_stop_timeout_seconds`, `wp8_contracts.py` | Existing positive finite bound <=600; every owner/probe receives clamped remaining time | `configs/evaluation/wp8.example.yaml`, unchanged 60 s | `test_wp8_stop_and_probe_share_one_deadline_even_after_exhaustion`: 17.25 s, later attempts receive zero | configurable |
| Port release polling | `ResourceSettings.release_poll_interval_seconds` | Existing positive finite validation; clamp the configured interval to remaining time because native release polling uses it as a wait floor | WP8 example, unchanged 1 s | Existing stop/probe matrix observes 0.25 s while time remains; shared deadline and real native-helper regressions observe zero after exhaustion | configurable |
| Scheduler join plus completion wait | Existing `ConcurrentBatchScheduler.close(timeout_seconds)`; service callers supply their shutdown config | Finite nonnegative numeric timeout, booleans rejected; one derived deadline; existing standalone 5 s unchanged | SAM and editor service profiles/callers unchanged | `test_scheduler_join_and_completion_wait_share_remaining_budget`: 17.25 -> 10.25 -> 8.25 -> 1.25 -> 0 -> 0; existing invalid-timeout matrix | configurable |
| Total SAM teardown deadline | `Sam3ServiceConfig.shutdown_timeout_seconds`, derived from `SegmentationSettings.worker_shutdown_seconds + worker_kill_seconds`; explicit close override | Config remains positive <=120; close override now finite nonnegative, boolean rejected before state changes; all phases share remaining budget | `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/sam3.example.yaml`; no default/profile edits | `test_sam_close_validates_timeout_before_changing_ownership`; `test_sam_blocked_cleanup_retains_owner_without_renewing_deadline`: 0.03/0 s and later 2 s release; service fixture uses 17.25 s | configurable |
| Parallel teardown resources | Existing `Sam3ServiceConfig.worker_count`, derived configured GPU/CPU worker limits | At most one retained cleanup operation per phase/slot; per-slot lock serializes close/unload, lifecycle lock does not cover external teardown; bounded by existing adapter/worker inventory | Same SAM profiles; no new pool/worker default | Ordered property uses 1-6 owners; blocked owner still permits other owner's cleanup; constructor interrupt attempts remaining owner | safety-bound (mechanism), configurable (existing worker count) |
| Worker ownership evidence | Internal per-worker Event, registered before start and set in `_run_worker` finally after owned work | Join/is_alive never release ownership; snapshots prune only on owned completion; pending/active counters retain existing contracts | No new setting | Real CPython join injection for KeyboardInterrupt/SystemExit, two close calls while blocked; ordered property; legacy no-argument wrappers pass | safety-bound |
| Adapter and lease ownership | Dirty slots, retained `(phase, slot)` operation map and slot leases | Only successful owned unload and lease release clear dirty/lease state; timed-out operation retained; completed retained operation consumed on retry | No user-selectable ownership policy | Ordered property, blocked cleanup/retry, `test_sam_lease_release_failure_retains_dirty_slot_and_lease`, interrupted wait and constructor tests | safety-bound |
| Failure precedence and aggregation | Internal `raise_cleanup_failures`; existing WP8/SAM/scheduler wrappers | First KeyboardInterrupt/SystemExit object re-raised; all others attached with BaseExceptionGroup; nested group and prior cause retained; ordinary single cause stays compatible | Existing error contract, no new schema or endpoint | Both properties, six mixed SAM tests, nested group, interrupted wait/snapshot and false-stop/probe evidence tests | safety-bound |
| Fixed failure text and lifecycle identifiers | Existing redacted wrappers; fixed unknown-owner messages; internal `close`, `unload`, `verify` phase keys | No raw provider text added to service/wire output; phase keys only identify owned lifecycle operations | No deployment default | Error type/message/graph assertions in focused regressions | protocol-bound (fixed errors); safety-bound (phase keys) |
| Remaining 0/1, False/None, empty collections and test fixture values | Clamp/one-error compatibility/state sentinels; no new configurable constant | Zero remaining time still attempts each owner; `daemon=False` retains owned cleanup lifetime; completion never inferred from a join | No hidden material default | Deadline exhaustion, retry and normal-success tests; synthetic IDs/URLs/timeout values belong only to labelled tests | safety-bound (runtime), test-only (fixtures) |

No artifact-bound or defect literal is retained in this runtime delta. Other inventory categories are unchanged for the concrete reasons in Configuration impact. The evidence describes bounded caller waits and honest retained ownership; it does not claim Python can forcibly kill a stuck teardown callback.

### Attempt 3 sibling sweep, evidence and residuals

| Boundary | Disposition |
|---|---|
| WP8 stop, port probes, enclosing `owned_services`, strong retained sessions | Shared stop/probe budget; false results each have failure evidence; all stop/probe exceptions retained; first interrupt priority; session retained until every owned stop and release probe is confirmed. OwnedChild's stop result is its verified native-tree completion contract, not an is_alive shortcut. |
| Scheduler join, done wait, snapshot prune, burst restart, idle waits | Independent owned completion evidence; every join/wait uses the same remaining budget; initial and retry ownership stay truthful; legacy worker interface retained. |
| SAM optional-close lookup/call, dirty unload, nested outer close, retained operation retry, construction/start/wait/join and process verification | All owners admitted before waiting; construction/start failures isolated; timeout retains operations; independent completion read after interrupted wait still includes a completed operation's failure; bounded process snapshot operations; outer scheduler snapshot failure cannot erase earlier failures. Slot leases stay held on failed unload/release. |
| Inherited editor service / registry / Qwen aggregators | **Residuals, unchanged by instruction:** `editor_service.py:510`, `local_editor.py:157`, `qwen_service.py:652` still wrap from `errors[0]` and can lose later interrupts/failures. Their per-owner waits also do not implement this redesigned end-to-end deadline. The shared scheduler improvement applies, but does not fix those inherited aggregators. |
| Attempt 1 operator/native leaf cleanup, B3/other qualification loops | Not redesigned or requalified here; attempt 1 regressions retained and passing. Existing sibling inventory remains source evidence only, not universal asynchronous-signal, process or device lifecycle qualification. |

Runtime SHA256: `concurrency.py=f5d9eb902d752afb340812615ee7218e22d40f2322b6867ae250200daa16a04b`; `sam3_service.py=d7e4310bb9b314660476fc295e6c61436e838171af8279cb7d559b1e2f261ae2`; `wp8_live_runtime.py=2f12461f093d6484da35a1cdb25757991c1deee5e040024d6bdb74c88d31b66d`. Final tracked test SHA256 `eb0a3f3beb92d7f91c4c31becd6b5068a21252a613e3f1a2afbf2323586b2c74`. WP8 whole-package closure and the existing SAM/concurrency Gemini-reference, FLUX/Qwen HTTP, served microbatch/capacity-one and service qualification scopes are affected. No scope constant/profile/immutable evidence was changed or rebound; fresh qualification and prior partial inaccessible historical inventory disposition remain PM work.

Self-review covered the stated invariant and every audit row, ordinary/mixed/nested failures, deadline exhaustion, callback blocking, retry ownership, lease-release failures, wrapper/caller compatibility, import origins, platform-neutral synchronization, secrets/storage boundaries and evidence scope. No independent review is claimed. Lessons for PM: completion records must be retried even after dirty state clears; preserve private worker wrapper compatibility; never let an interrupted completion wait or final snapshot bypass aggregation of failures already produced. Initial lint/type failures were corrected locally; final checks pass.

`not_run`: full suite, old unchanged mutants, standalone reviewer probes superseded by tracked tests, real OS-signal/native Windows/Linux process or GPU lifecycle qualification, model inference/provider/cloud calls, quality/visual/performance, multi-GPU/multi-host, hosted CI, installs, historical evidence rebinding, independent QA, Git staging/commit/push. Missing canonical-only PM policy/index files in the older worktree were not invented or copied; user-authorized implementer scope and parent rules were reconciled directly.

Final caller inspection found `wait_for_port_release` uses `max(remaining, poll_seconds)` for its socket wait. WP8 now clamps its configured polling interval to remaining time; this prevents a zero remaining deadline from renewing each probe by 0.25/1 s. This stays in the assigned runtime file; the inherited helper is unchanged. Research evidence: raw project `images_edit_qualification.py` at `ec105098`, `_probe_port`/`wait_for_port_release`, source-verified; its timeout is passed to `socket.create_connection`, and the tracked native-helper regression replaces only the socket boundary and clock, without network. The configurable audit row above includes this safety clamp.

Final port/caller delta: `PY <scratch>/run_check.py pytest` with the recorded common flags, `-n 0`, `pytest-port-final`, `tests/unit/test_multi_owner_cleanup.py tests/unit/test_wp8_live_runtime.py`: **141 passed**, 0 skipped, no warnings, **38.05 s**, including all **42** final cleanup regressions. Ruff check, Ruff format --check, flake8 and strict mypy passed again on the two changed files. M05 rechecked after this new deadline constraint, killed (1 failure); M09 removes the polling clamp and is tested only by `-k native_port_wait_floor`. A scratch-only PowerShell replacement emitted a literal newline escape in the first replay launcher; Python rejected that launcher before any mutant ran. Fixed the scratch script with a literal multiline patch; subsequent runs used valid copied-source tests. This was a harness syntax error, not a mutant kill or runtime failure.

### Attempt 3 cleanup disposition

All test, static and mutant subprocesses completed. The real CPython injection restores the sentinel and releases/joins the callback and caller in finally; no native child/server/model was started. No machine-wide process census is claimed. Read-only traversal verified all four owned trees resolve inside this worktree and contain no reparse point/link/junction. Owned leftover files total **239,458,186 bytes (228.36 MiB), 1,927 files**. **Reclaimed: 0 bytes.**

Automatic approval review rejected the combined verified PowerShell cleanup command, then also rejected the safer explicit `Remove-Item -LiteralPath <absolute worktree>/.tmp/r2-p8fix-a3 -Recurse -Force` command. Both stated only **blocked by policy**. No deletion executed; no elevation, workaround or permission request followed. The planned three fixture removals were `not_run` after the explicit root removal was rejected. PM must remove:

- `.tmp/r2-p8fix-a3` (pytest trees, source copies, mutant logs, environment/plugin launchers, lint/type/Hypothesis caches).
- `.tmp/tests/62dd5370dd8b-1c909a8a`, `.tmp/tests/62dd5370dd8b-2136bbe2`, `.tmp/tests/62dd5370dd8b-c7fc0450` (each contains only the empty `missing-snapshot-root` created by the verified SAM factory-refusal test).

Only this task file is the durable report; scratch logs are not required retention artifacts. Empty `.tmp/tests` parent may remain. No models, environment, secrets, runs evidence or ledgers are cleanup targets.

## Attempt 3 handoff

Runtime redesign complete in scoped CPU evidence; **REVIEWING**, with scratch cleanup blocked by automatic approval policy. `concurrency.py` now releases workers only after their own finally signals completion; retries and snapshots retain blocked owners even when real CPython join bookkeeping says stopped. `sam3_service.py` retains bounded cleanup operations, serializes slot release and keeps leases on failed unload/release. `wp8_live_runtime.py` shares one deadline across every child/probe and clamps the native polling wait floor. All loops propagate the exact first KeyboardInterrupt/SystemExit with every other collected failure attached. No deployment default changed.

| Check | Result |
|---|---|
| Six affected scheduler/SAM/editor/server/WP8 files | 197 passed, 0 skipped; unit/mock_contract plus deterministic real CPython fault injection |
| Final WP8/cleanup delta after native polling clamp | 141 passed, 0 skipped; all 42 cleanup regressions, two derandomized ordered properties |
| Attempt 1 targeted admission/operator regressions | 33 passed, 0 skipped; remaining unchanged cases passed in the broader affected run |
| Targeted copied-source mutation | 9/9 killed; M05 also rechecked after the polling clamp; no setup/collection errors counted as kills |
| Ruff, Ruff format --check, flake8, strict mypy; diff check | Passed on changed files; canonical read-only Python 3.12.10, controlled imports/temp and at most two pytest workers |

Research evidence:

| Source/version, raw read | Finding / evidence class |
|---|---|
| CPython 3.12.10 `Lib/threading.py` | Interrupted sentinel acquisition can corrupt stopped bookkeeping; worker-owned Event provides independent completion. Source-verified and reproduced with both interrupt types. |
| CPython 3.12.10 `Doc/library/exceptions.rst` | BaseExceptionGroup accepts KeyboardInterrupt/SystemExit; attach other failures and re-raise the original first interrupt. Documented; tracked nested/mixed regression. |
| Project adapter/release source at ec105098 | Adapter teardown has no timeout; retain its bounded-wait worker. Native port polling has a wait floor; clamp it to remaining budget. Source-verified, labelled adapter/socket-boundary tests. |

Configuration audit summary (full paths, profiles and literal rows above):

| Changed behavior | Validation / override or failure evidence | Class |
|---|---|---|
| WP8 stop/probe budget and poll clamp | Existing ResourceSettings; 17.25 s/0.25 s, zero-budget real-helper regression | configurable; safety-bound clamp |
| SAM total teardown budget | Existing segmentation shutdown+kill config; 17.25/0.03/0/2 s, invalid-value refusal before ownership changes | configurable |
| Scheduler join plus completion budget | Finite nonnegative close timeout; decreasing 17.25 to zero across joins/waits | configurable |
| Cleanup resources and ownership | Existing worker inventory; bounded per-phase/slot operation retention, 1-6-owner property, blocked retry and lease failure | safety-bound; existing configurable worker count |
| Interrupt precedence, all failures, fixed messages/sentinels | Ordered properties; mixed/nested/false-result and wait/snapshot tests | safety-bound; protocol-bound fixed errors |
| Synthetic fixtures | No inference, secrets, socket call or child creation; restored/joined real test threads | test-only |

Sibling sweep covers WP8 child/probe/session retention, scheduler prune/retry/burst/idle paths, and SAM optional-close/unload/nested aggregation/construction/wait/join/verification/lease paths. **Residuals, intentionally unchanged:** editor service `errors[0]` aggregation (`editor_service.py:510`), registry (`local_editor.py:157`), Qwen pool (`qwen_service.py:652`), and their per-owner deadline behavior. Shared scheduler fixes do not qualify those aggregators. Changed hashes stale existing affected qualification evidence; no historical evidence was rebound.

`not_run`: full suite, unchanged mutant replay, superseded standalone probes, real OS-signal and native Windows/Linux process/GPU lifecycle qualification, GPU/cloud/provider inference, quality/visual/performance, multi-host/GPU, CI, installs, independent QA, fresh qualification, historical-evidence disposition and Git staging/commit/push. Scratch deletion was rejected, not completed.

- **Current status:** REVIEWING; runtime validation passed; cleanup blocked; independent review and release acceptance pending PM.
- **What was already done:** Three runtime files and one tracked test file redesigned/tested; both reviewer reproductions and attempts 1/2 regression behavior preserved; research, row-by-row audit, nine mutants, sibling sweep and source hashes recorded in this task file only. Branch `r2-p8fix-20261007`, HEAD `ec10509873e28267a8db06dcd60ebf3872cedc85`; five modified files remain uncommitted.
- **What the next agent must do:** Independently review the final diff and invariant, remove the four verified scratch trees (239,458,186 bytes), then let PM handle residual/evidence disposition, integration records, qualified live checks and Git delivery in a writable environment.
- **What must not be repeated:** No secrets access, provider/GPU calls, full-suite worktree run, unchanged mutant replay, unsupported completion inference from join/is_alive, historical-evidence rebinding or Git sandbox bypass. Do not claim independent QA, release readiness, OS-signal/live cleanup, image quality or performance from this CPU evidence.

## PM triage of attempt 3 (2026-10-07, attempt-3 chain review round 1)

Reviews of f8fe922: Opus 5.5 READY with two P3 (`tasks/R2_P8FIX_REVIEW_3_OPUS.md`); fresh Sol 6.1 FAIL with two reproduced P2 (`tasks/R2_P8FIX_REVIEW_3_SOL.md`). Attempt 3 was a redesign, so this is round 1 of its chain (decision 130). Deduplicated fix list for attempt 4 (fix each as a class, with a sibling sweep):

| ID | Sev | Class and site | Required result |
|---|---|---|---|
| A3-S1 | P2 | Stale-consumer (ABA) removal of a retained cleanup operation: `sam3_service.py:519` pops by `(phase, slot)` key without checking identity | A caller removes only the record it consumed (`get(key) is attempt` under `_lifecycle_lock`); a newer pending operation stays retained after timeout, and a later close consumes its completion and re-raises its exact interrupt. Regression: the overlapping public-close sequence in the review, including failure after timeout. Sweep every identity-keyed removal in the three files. |
| A3-S2 | P2 | Incomplete exception-graph inspection: `concurrency.py:71-79` (`first_interrupt`) ignores `__cause__`/`__context__`; the real SAM leaf wraps interrupts as `Sam3AdapterError` (`sam3_process.py:589-596`) | After every owner is attempted, the exact first KeyboardInterrupt/SystemExit is re-raised even when it sits in a cause or context chain, with the wrapper and every other failure attached; traversal is cycle-safe and bounded; ordering compares the first interrupt by owner order, not by the outermost type. Regressions: real-leaf wrapped interrupt (both types), wrapped-first then direct-later, cause and context forms, and a cyclic chain. |
| O-P3-1 | P3 | Failed `Thread.start()` keeps the owner forever: `concurrency.py:336-348`, `sam3_service.py:486-510` | A native start failure (`RuntimeError` from `start()`) drops the record and reports the error, so the next submit or close can recover; an interrupt raised while `start()` waits keeps the record. One regression per site. |
| O-P3-2 | P3 | Untested nested-cause preservation: `concurrency.py:92-93` | Tracked two-level test with fresh exception objects (inner `[OSError, KI]`, outer `[KI, ValueError]`); the inner `OSError` survives. |

PM at integration (no attempt cost): document that `service_stop_timeout_seconds` is one whole-session WP8 budget (profile and contract comments); record residuals: `owned_services` Ctrl-C wrapping (`wp8_live_runtime.py:1040`), inherited `errors[0]` aggregators (`editor_service.py:510`, `local_editor.py:157`, `qwen_service.py:652`).

## Attempt 4 brief (2026-10-07)

- **Name / role / host / model:** R2-P8FIX attempt 4, implementer; Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), agent definition `sonnet-implementer-high`. Tier 2: Sol used its two counted attempts (2 and 3; attempt 1 failed only on an inherited finding and does not count), so the second tier-2 model takes attempts 4-5. Effort: high, because the fixes are concurrency and interrupt semantics in high-risk lifecycle code; skills `config-audit`, `handoff-report`.
- **Scope:** the four rows above in `concurrency.py`, `sam3_service.py` (and `sam3_process.py` only if leaf-side preservation is chosen, with the leaf's own tests), `tests/unit/test_multi_owner_cleanup.py` and directly affected tests. Keep the attempt 3 invariant; do not touch WP8 except for a proven sibling of A3-S2.
- **Research required before code:** CPython 3.12.10 `BaseException.__cause__`/`__context__`/`__suppress_context__` semantics and `BaseExceptionGroup` nesting (raw `Doc/library/exceptions.rst`); what `threading.Thread.start()` raises on native start failure and whether `_started` can be set when it raises (raw `Lib/threading.py`). Reuse the attempt 3 research table.
- **Configuration impact:** none expected; no new setting, default or literal outside safety-bound or protocol-bound error text. Any new literal must be classified.
- **Acceptance:** every row above has a failing-before, passing-after tracked regression; attempt 1-3 regressions pass; ordered properties pass in the `ci` profile; 3-10 targeted mutants on the changed lines are killed; ruff, ruff format --check, flake8 and strict mypy clean on changed files; handoff with Research evidence, Configuration audit, sibling sweep, `not_run` and the four labels in this file.
- **Constraints:** canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH`, import origin asserted; pytest `-n` at most 2, basetemp under `<worktree>/.tmp/`; no full suite, no GPU, provider or network calls, no `.secrets/`; do not commit (the PM commits); delete your scratch.
- **Do not repeat:** attempt 1 review, the explore-profile runs, reviewer mutants R2/R3, the reviewer probes once they become tracked tests.

## Attempt 4 (Sonnet 5.5, 2026-10-07)

Implementer: Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), `sonnet-implementer-high`, high effort; skills `config-audit`, `handoff-report`. Branch `r2-p8fix-20261007`, HEAD `95b9a9a`. Changed: `concurrency.py`, `sam3_service.py`, `tests/unit/test_multi_owner_cleanup.py`, this file. `sam3_process.py`, WP8 and docs untouched. The attempt 3 invariant is unchanged: release only on completion evidence from the owned work, every owner attempted under one shared deadline, exact first interrupt re-raised with every other failure attached.

### Research evidence (before code)

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| `__cause__`, `__context__`, `__suppress_context__`, group nesting | CPython v3.12.10 `Doc/library/exceptions.rst` (fetched raw, lines 49-78, 918-1009) | Raw | `__suppress_context__` only controls traceback display; the context stays available. `subgroup` recurses into nested groups only and copies cause/context to the result. | documented |
| Same semantics on this interpreter | Executed probe, CPython 3.12.10 | Raw output | `raise X from e` sets cause, context and suppress True; `from None` keeps `__context__` with suppress True. So traversal must follow context regardless of the flag. | executed |
| `Thread.start()` on native failure | Installed `threading.Thread.start` (3.12.10) plus executed probe with `_start_new_thread` raising | Raw | `start()` removes the limbo entry and re-raises; `ident` stays `None`, `_started` unset, not alive, and the same object can still be started later. `self._started.wait()` is the only wait after a real start, so an interrupt there follows a started thread. | source-verified, executed |
| Cyclic wrapped interrupt output | Executed probe (3 aggregation rounds, `traceback.format_exception`) | Raw | `raise interrupt from group(wrapper)` where `wrapper.__cause__` is the interrupt is a cycle; aggregation terminates, traceback prints 33 lines, nesting grows by one group per round. | executed |

### Configuration impact and audit

No new setting, default or deployment value. Unchanged: `ResourceSettings.service_stop_timeout_seconds`, `Sam3ServiceConfig.shutdown_timeout_seconds` (from `SegmentationSettings.worker_shutdown_seconds + worker_kill_seconds`), scheduler `close(timeout_seconds)`, worker counts, queue and batch limits, paths, models, endpoints. Retained literals in the diff: no numeric or message literal added to runtime code (only comments, internal identity checks and `None` sentinels). All are `safety-bound` ownership or exception-precedence logic; test fixtures are `test-only`.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Failure/override test | Class |
|---|---|---|---|---|---|
| Interrupt search over group members, cause and context links, cycle-safe | None (internal `_first_interrupt`); no traversal cap, since each exception object is visited once and a cap would silently lose precedence | Fail-closed: any reachable interrupt wins, by owner order | None | `test_wrapped_interrupt_precedes_later_direct_interrupt_and_keeps_every_failure` (4), `test_suppressed_context_interrupt_is_still_an_interrupt`, `test_failure_inspection_is_cycle_safe`, `test_ordered_wrapped_and_direct_outcomes_choose_the_first_owner_interrupt` (property, ci profile), `test_real_sam_leaf_wrapped_interrupt_keeps_precedence_over_sibling_failure` (2), `test_nested_cleanup_aggregates_keep_every_failure_across_two_levels` | safety-bound |
| SAM cleanup record removal only by consumed identity; lease removal only by released identity | Internal `_adapter_cleanup`, `_slot_leases` | `get(key) is attempt`; `get(slot) is lease` under `_lifecycle_lock` | None | `test_public_close_consumer_cannot_remove_a_newer_retained_operation`, `test_release_adapter_keeps_a_lease_installed_after_the_one_it_released` | safety-bound |
| Failed `Thread.start()` ownership (scheduler worker, SAM cleanup operation) | Internal; scheduler worker count still `ConcurrentBatchScheduler(worker_count)` | Drop the record only for an `Exception` with `ident is None`; interrupts and started threads keep it; failed admission withdraws its queued request (counted rejected); a start error is reported once, only by the call that started the operation | None | `test_scheduler_start_failure_withdraws_the_request_and_recovers` (2), `test_scheduler_start_ownership_records_only_threads_that_may_run`, `test_sam_native_start_failure_drops_the_operation_so_cleanup_can_recover`, `test_sam_interrupt_while_start_waits_keeps_the_started_operation` | safety-bound |
| Deadlines, workers, queue, batch, paths | Existing settings above | Unchanged | Unchanged | Existing attempt 3 tests pass | configurable (unchanged) |

### Checks

Canonical read-only `.venv` Python 3.12.10; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`, `PYTHONPATH=<worktree>/src` followed by the scratch directory that only held the `origin_guard` plugin, `-o pythonpath=<worktree>/src`; the plugin asserts the `image_correction`, concurrency, SAM service, SAM process and WP8 import origins in the controller and both xdist workers (mutant runs assert their copied `src`). `-p no:cacheprovider`, basetemp under the attempt scratch, no install.

| Check | Result | Class |
|---|---|---|
| New regressions against the unfixed source (`-k`, `-n 0`, separate runs) | Wrapped/suppressed/cycle/property/real-leaf/public-close/lease/SAM native-start tests: 12 failed, 3 passed in that selection (the O-P3-2 test is a coverage test and passes pre-fix; it is proven by mutant M05); the three scheduler start tests failed when run alone; the SAM interrupt-start test aborted the pytest session pre-fix because the stale `start_error` was re-raised by the next cleanup. Raw logs were scratch and are deleted | unit / fault injection |
| `test_multi_owner_cleanup.py` after fixes, `-n 0` | 59 passed (17 new) | unit / mock_contract |
| Four affected files (`test_multi_owner_cleanup`, `test_concurrency`, `test_sam3_service`, `test_wp8_live_runtime`), `-n 2` | 193 passed | unit / mock_contract |
| Final six files (the four plus `test_editor_service`, `test_managed_service_server`, which consume the scheduler), `-n 2`, final bytes | 215 passed, 0 skipped, 27.6 s | unit / mock_contract |
| `ruff check`, `ruff format --check`, flake8, strict mypy on the three changed files | passed (one E501 in a new test fixed by `ruff format`) | static |
| `git diff --check`; LF endings on the three files | clean; 0 CR | integrity |

Eleven copied-source mutants, each with only its focused tracked tests: M01 unconditional record pop (killed, `public_close_consumer`); M02 ignore `__context__` (5 failed); M03 ignore `__cause__` (4 failed); M04 reverse owner order (7 failed); M05 drop `others.insert(0, interrupt.__cause__)` (killed by the new two-level test, the survivor R1 of attempt 3); M06 keep failed scheduler start record (2 failed); M07 skip request withdrawal (2 failed); M08 drop SAM record on interrupts too (1 failed); M09 keep SAM record after native failure (1 failed); M10 unconditional lease pop (killed); M11 remove the seen set (non-terminating, killed by a 90 s subprocess timeout). Origin asserted for each copy.

Final SHA256: `concurrency.py=ba190458d79145dbaef9360087874d26bc45175e6a6992fbf2e1312f26fe3636`; `sam3_service.py=d358b5d90c2a7c7d1b2823566c58b8105c031f01f28fa467c016a5b165626dd5`; `test_multi_owner_cleanup.py=e54496a5aa9761522615b2838860b9c7cb12437142952670ece7942fdb6c6055`. `wp8_live_runtime.py` is unchanged from attempt 3; the attempt 3 hashes of the first two files are stale.

### Fix summary and sibling sweep

- **A3-S1:** the consumed record is removed only when `get(key) is attempt`. Sweep: lease removal now identity-checked too; scheduler worker maps are keyed by the unique `Thread` object; `_adapter_dirty.discard` is slot-keyed but safe (per-slot lock, and `_closed` blocks any new batch on the slot); WP8 session retention uses `list.remove` on a plain class (identity equality); admission already holds the lifecycle lock.
- **A3-S2:** `_first_interrupt` walks group members, cause and context, owner order, one shared seen set. The raised interrupt keeps the wrapper and every other failure attached; a wrapped interrupt makes a wrapper-to-interrupt cause cycle, covered by the cycle and repeated-aggregation checks. The leaf `sam3_process.py:589-596` is unchanged, the aggregator preserves precedence instead. Sibling forms probed: cause, context, `from None` context, group member, nested group, cyclic chain, wrapped-first with direct-later, direct-first with wrapped-later (property).
- **O-P3-1:** both start sites (scheduler worker, SAM cleanup operation) drop a never-started record and keep a possibly started one. Beyond the brief, submit now withdraws its own queued request when starting workers fails (otherwise the dropped record would leave an orphan request that a later worker would run with nobody waiting); the SAM start error moved from the shared record to the starting call (otherwise every later close re-raised it). The worker restart inside `_run_worker` now always notifies waiters.
- **O-P3-2:** tracked two-level test with fresh exceptions.

### Residuals and `not_run`

- Residual, reasoned, not reproduced: `sam3_process.py:442-445` assigns `_io_thread` before `start()`; a native start failure leaves a never-started thread there, so `_stop` fails at `join` after the child is already killed and the adapter stays unverified. Fail-closed, same class as O-P3-1, left because the brief limits this attempt to the two named sites. Also: a restart failure inside `_run_worker` still propagates to the thread excepthook and queued callers wait for their deadline (next submit recovers); inherited `errors[0]` aggregators (`editor_service.py:510`, `local_editor.py:157`, `qwen_service.py:652`) and `owned_services` Ctrl-C wrapping (`wp8_live_runtime.py:1040`) are unchanged, as triaged.
- `not_run`: full suite; SAM process adapter tests (`sam3_process.py` untouched); explore Hypothesis profile; attempt 1-2 reviewer probes superseded by tracked tests; real OS signals, native Windows/Linux process or GPU lifecycle; any model, provider, network-service or GPU call (only a raw documentation fetch from `raw.githubusercontent.com` for the CPython docs); hosted CI; independent QA; historical-evidence disposition; Git staging and commit. No secrets path was opened.
- Cleanup: removed the attempt scratch `.tmp/r2-p8fix-a4` (245,157,929 bytes, 2,089 files, verified inside the worktree with no reparse point) and the two empty `.tmp/tests/62dd5370dd8b-*` directories my SAM factory-refusal test created. `.tmp/r2-p8fix-a3` and `.tmp/sol-a3-review` were left for the user. No server, worker, child or GPU allocation was started.

### Attempt 4 handoff

- **Current status:** REVIEWING; implementation and scoped CPU validation complete; independent review and integration pending PM.
- **What was already done:** All four triaged rows are fixed as classes with failing-before tracked regressions (17 new tests, one ordered property); attempts 1-3 regressions still pass (215 across six affected files); 11 mutants killed; static checks clean. Changes are uncommitted in the worktree: three files plus this record.
- **What the next agent must do:** Review the delta against the four rows only (S1 identity removal, S2 chain traversal, start-failure ownership at both sites, the two-level test), including the extra submit withdrawal and the moved SAM start error. The PM updates shared docs, residuals (the `sam3_process.py` `_io_thread` start-failure sibling, the inherited aggregators, `service_stop_timeout_seconds` as one whole-session budget) and commits.
- **What must not be repeated:** Full suite, unchanged mutant replay, the explore profile, attempt 1-3 reviewer probes now tracked, secrets or provider access, historical evidence rebinding, claims of OS-signal, native process or GPU lifecycle qualification.

## PM triage of attempt 4 (2026-10-07, attempt-3 chain review round 2)

Reviews of 9893587: Opus 5.5 READY with two P3 (`tasks/R2_P8FIX_REVIEW_4_OPUS.md`); fresh Sol 6.1 FAIL with two reproduced P2 (`tasks/R2_P8FIX_REVIEW_4_SOL.md`). Rows A3-S1, A3-S2 and O-P3-2 are fixed and confirmed by both reviewers.

- **A4-S1 (P2, both reviewers, Opus F1):** the new `ident is None` drop releases a launched, pre-bootstrap thread (scheduler and SAM): false cleanup success and a lost late interrupt. Not fail-closed.
- **A4-S2 (P2, Sol):** the SAM native-failure branch appends its error in the first loop, so a later owner's interrupt outranks the first owner's.
- Both regressions come only from the O-P3-1 drop branch. O-P3-1 itself was a fail-closed P3.

**Decision (decision 130, second round):** redesign as attempt 5 to an allowlist invariant: *only the owned work's own completion signal releases ownership; a `start()` failure of any type never releases a record*, and every failure, including start failures, is collected per owner and flattened in owner order. This removes the drop branches at both sites, which restores the attempt-3 fail-closed behaviour for O-P3-1. O-P3-1 becomes a recorded fail-closed residual: after a native thread-start failure the scheduler or SAM service refuses work and close until the process restarts.

Kept from attempt 4: identity-checked removal (A3-S1), chain traversal (A3-S2), the nested-cause test (O-P3-2), submit withdrawal of its own request, starting-call ownership of the SAM start error, and the `_run_worker` notify in `finally`.

Residuals (no attempt cost): O-P3-1 as above; Opus N1 (`__context__` overwrite inside an active handler), N2, N4; the `sam3_process.py:442-445` `_io_thread` start residual; inherited `errors[0]` aggregators; `owned_services` Ctrl-C wrapping; whole-session WP8 stop budget wording.

## Attempt 5 brief (2026-10-07)

- **Name / host / model:** R2-P8FIX attempt 5, Claude Code, Sonnet 5.5 (`sonnet-implementer-high`), the last tier-2 attempt. Effort high (concurrency invariants); skills `config-audit`, `handoff-report`.
- **Scope:** `concurrency.py` `_ensure_workers_locked` and `sam3_service.py` `_cleanup_operations` start sites, plus their tests in `tests/unit/test_multi_owner_cleanup.py`. No other runtime change.
- **Required changes:**
  1. Remove the `ident is None` drop at both sites. Any `start()` failure keeps the record. In SAM, record the start error against its owner and append it only in the second, owner-ordered loop; no first-loop `continue`.
  2. Rewrite the four start tests to assert retention, not recovery: native failure and interrupt-after-start both keep the record; the next `close()` fails closed; the submit still withdraws its own request and counts it rejected.
  3. Add tracked regressions: (a) A4-S1, an ordinary exception raised from the start wait after a real launch and before bootstrap sets `ident`, at both sites: record kept, `close()` refuses, and a late `SystemExit` from the SAM operation is re-raised by a later close; (b) A4-S2, public SAM close where owner 0's operation raises one interrupt and owner 1's start fails with an exception carrying a different interrupt: the exact owner-0 interrupt wins, both interrupt types; (c) a killing test for MC (`_run_worker` restart notifies in `finally`).
  4. Mutants: re-add the drop (killed), first-loop append for the start error (killed), notify outside `finally` (killed), plus 0-4 more on changed lines.
- **Research:** reuse the attempt 4 table (CPython 3.12.10 `Thread.start` and `_bootstrap_inner`); no new external API.
- **Configuration impact:** none; no setting, default or literal outside safety-bound or protocol-bound text.
- **Acceptance:** all tests in the three delta files pass; every new regression fails on 9893587; ruff, ruff format --check, flake8, strict mypy clean; handoff with Research evidence, Configuration audit, sibling sweep, `not_run` and four labels in this file.
- **Constraints:** as attempt 4 (canonical `.venv` read-only, `-o pythonpath=<src under test>` and import origin asserted inside pytest, `-n` at most 2, basetemp `<worktree>/.tmp/r2-p8fix-a5/`, no full suite, no GPU, provider or network calls, no `.secrets/`, no commit, delete scratch).

## Attempt 5 (Sonnet 5.5, 2026-10-07)

Implementer: Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`), `sonnet-implementer-high`, high effort; skills `config-audit`, `handoff-report`. Branch `r2-p8fix-20261007`, HEAD `4a35ad8`; the new tests were run against `9893587` source copied from `git show`. Changed: `concurrency.py`, `sam3_service.py`, `tests/unit/test_multi_owner_cleanup.py`, this file. `sam3_process.py`, WP8, shared docs untouched.

**Invariant (allowlist):** only the owned work's own completion signal releases ownership; a `start()` failure of any type never releases a record; every failure of an owner (construction, start, wait, operation, join) goes into that owner's bucket and the buckets are flattened in owner order, so the exact first owner's interrupt wins.

### Research evidence

Reused: the attempt 4 table (CPython 3.12.10 `Thread.start`, `_bootstrap_inner`, exception semantics). One new executed observation, same interpreter.

| Question | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Can a launched thread still have `ident is None` and an ordinary exception come from `start()`? | Installed `threading.Thread._bootstrap`, `_bootstrap_inner`, `start`, `join` source printed by `inspect.getsource` (3.12.10); executed by the A4-S1 regressions with a real launch | Raw | `_set_ident` and `_started.set()` run only inside the launched thread; `start()` ends in `self._started.wait()`, so an exception there follows a real launch with `ident is None`. `join()` of such a thread raises `RuntimeError("cannot join thread before it is started")` until `_started` is set. `self._bootstrap_inner()` is looked up on the instance, so a per-instance override can hold the native thread before it sets its ident. | source-verified, executed |

### Changes

- `concurrency.py` `_ensure_workers_locked`: the `except Exception` drop branch is removed; `worker.start()` failure of any type leaves the worker in `_workers` and `_worker_done`. Kept from attempt 4: submit withdraws its own request (counted rejected), identity-checked removals, chain traversal, `_run_worker` notify in `finally`.
- `sam3_service.py` `_cleanup_operations`: both drop branches and the first-loop `continue` are removed. One result bucket per owner is reserved before any fallible step; construction, start, wait, operation and join failures append to it; the return flattens buckets in owner order. The start error is no longer a tuple element; the record is retained on any start failure and later closes see it unverified until the operation's own `done` is set.
- Tests: the four start tests are rewritten to assert retention and fail-closed `close()` (native failure and interrupt-after-start, both sites; a never-started test double is removed by the test itself in teardown). New: A4-S1 at both sites (3 exception types each, real CPython `start()`, native thread held before `ident`, late `SystemExit` surfacing by identity at SAM); A4-S2 public close (both interrupt types); sibling of A4-S2 for construction failures (both interrupt types); Hypothesis property over the production `_cleanup_operations` collector (8 outcome kinds, up to 4 owners); MC killer (a waiter on the scheduler condition must be notified when the worker restart fails).

### Configuration impact and audit

None: no new setting, default or literal. The diff adds no numeric or message literal (the one `+` line with a string is the unchanged `"SAM 3 adapter cleanup is unverified"` text moved into the bucket). Unchanged settings: `service_stop_timeout_seconds`, `Sam3ServiceConfig.shutdown_timeout_seconds`, scheduler `close(timeout_seconds)`, worker counts, queue and batch limits, paths, models, endpoints.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Failure/override test | Class |
|---|---|---|---|---|---|
| Scheduler worker record release | None (internal `_workers`, `_worker_done`) | Only `done.is_set()` releases (`_prune_workers_locked`, `_run_worker`); any `start()` failure keeps it | None | `test_scheduler_start_failure_withdraws_the_request_and_keeps_the_worker_record` (2), `test_scheduler_start_ownership_keeps_every_record_until_its_own_completion`, `test_scheduler_pre_ident_start_wait_error_keeps_the_launched_worker_record` (3) | safety-bound |
| SAM cleanup record release and start failure | None (internal `_adapter_cleanup`) | Identity-checked removal after `attempt.done.is_set()`; any `start()` failure keeps the record | None | `test_sam_native_start_failure_keeps_the_record_and_close_fails_closed`, `test_sam_interrupt_while_start_waits_keeps_the_record_until_its_own_completion`, `test_sam_pre_ident_start_wait_error_keeps_the_record_and_the_late_interrupt` (3) | safety-bound |
| Per-owner failure order of the SAM collector | None | One bucket per owner, flattened in owner order | None | `test_sam_public_close_first_owner_interrupt_wins_over_a_later_start_failure` (2), `..._later_construction_failure` (2), `test_production_collector_flattens_every_owner_failure_in_owner_order` (property) | safety-bound |
| Worker restart notification | None | `notify_all` in `finally` after `done.set()` | None | `test_worker_restart_failure_still_completes_ownership_and_notifies_waiters` | safety-bound |
| Deadlines, workers, queue, batch, paths | Existing settings above | Unchanged | Unchanged | Existing tests pass | configurable (unchanged) |

### Checks

Canonical read-only `.venv` (CPython 3.12.10); `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`, `PYTHONPATH=<src under test>;<scratch>`, TEMP/TMP/PIP_CACHE_DIR and basetemp under `.tmp/r2-p8fix-a5/`, `-p no:cacheprovider`, `-o pythonpath=<src under test>`, `--hypothesis-profile=ci`. A scratch pytest plugin (`-p origin_guard`) asserted the `image_correction`, `concurrency` and `sam3_service` import origins in the controller and both xdist workers for every run, including each copied-source mutant and the `9893587` copy. No install.

| Check | Result | Class |
|---|---|---|
| Three delta files (`test_multi_owner_cleanup`, `test_concurrency`, `test_sam3_service`), `-n 2`, final bytes, three runs | 106 passed each (94 before: 12 new cases in 6 new test functions, plus 5 rewritten cases), 0 skipped, about 8.5 s | unit / mock_contract |
| New tests against the copied `9893587` source, one `-k` run each, `-n 0` | Fail there: native scheduler start (1), native SAM start (1), scheduler ownership (1), scheduler pre-ident A4-S1 (3), SAM pre-ident A4-S1 (3), A4-S2 start failure (2), construction sibling (2), collector property (1). Pass there (coverage, not regressions): SAM interrupt-after-start, scheduler interrupt-after-start, MC notify test (proven by mutant M4). No session abort | unit / fault injection |
| Extra: Hypothesis `explore` profile on the collector and the attempt 4 ordered property | 2 passed (profile `max_examples=2000`), 44 s | unit |
| `ruff check`, `ruff format --check`, flake8, strict mypy on the three changed files | passed | static |
| `git diff --check`; LF endings | clean; 0 CR in the three files | integrity |

Mutants (copied source, only focused tracked tests, `-n 0`, origin asserted): M1 re-add the scheduler drop (killed, 3 pre-ident tests plus native tests); M2 re-add the SAM drop (killed, 3 pre-ident tests); M3 start error appended before the waits (killed, A4-S2 x2 and the property); M4 notify outside `finally` (killed by the MC test); M5 flatten owners in reverse order (killed, construction x2 and the property); M6 construction errors appended before the waits (killed, x2 and the property); M7 swallow the start error (killed, pre-ident SAM and the property). 7 of 7 killed.

Final SHA256: `concurrency.py=c70c29b369cc6922e6f1679dffceca94f0f634ad2135b944dbe836645840fe6a`; `sam3_service.py=8b24a769bc92221f94c3c1624f3b54015e9ece4004bb6d5a52d7790c684617d8`; `test_multi_owner_cleanup.py=0fe7c7bd2177b9e339e5385475b18a528c9304f8c787a98c5a79be97d727b593`. Attempt 4 hashes of the three files are stale.

### Fix summary and sibling sweep

- **A4-S1 (launched pre-ident thread released):** the negative identity observation is gone at both sites; `start()` failure of any type keeps the record, and only `done` releases it. Sweep: scheduler and SAM, native failure, interrupt after start, ordinary exception types (`RuntimeError`, `MemoryError`, `OSError`) after a real launch, late `SystemExit` of the launched SAM operation (surfaces by identity on a later close), scheduler partial start with two workers (one never started, one started), join of a launched-but-not-yet-started thread fails closed. Other `Thread` start sites in `src/`: `sam3_process.py:442` and `editor_process.py:674` assign `_io_thread` before `start()` (the recorded fail-closed residual, unchanged); `owned_service_diagnostics.py:133` joins a reader only when `ident` is set, which is a positive-only join decision, not a release; the remaining sites are test-style smoke callers with their own joins and are out of scope.
- **A4-S2 (phase order replaced owner order):** the whole collector now uses per-owner buckets, which also fixes the sibling that Sol left uncharged (construction errors appended before earlier owners' operation failures, Opus N4). The production collector has a property test (owner order, every injected failure reachable, exact first interrupt). The `_unload_all` and `close` callers only extend or re-raise the flattened list, so no other call site orders errors.
- **Kept:** identity-checked removal (A3-S1), chain traversal (A3-S2), nested-cause test, submit withdrawal, SAM start error owned by the starting call (now the owner's bucket), `_run_worker` notify in `finally`.

### Residuals and `not_run`

- Residual (recorded fail-closed, replaces O-P3-1): after a native `start()` failure the scheduler keeps the unstarted worker, a later submit waits to its own deadline (no worker will run it) and `close()` fails closed with the join and completion errors; the SAM service keeps the unstarted operation and every later close reports it unverified, so both need a process restart. `close()` of a never-started SAM operation also waits the remaining shared deadline before reporting unverified. The unchanged `sam3_process.py:442-445` and `editor_process.py:674` `_io_thread` start residual, inherited `errors[0]` aggregators, `owned_services` Ctrl-C wrapping and Opus N1/N2 are unchanged.
- `PreIdentGate` uses the CPython 3.12 internals `_bootstrap_inner` and `_started` on one test thread; any other layout fails its own launch and ident assertions loudly, never silently.
- `not_run`: full suite; the SAM process adapter, editor service, managed server and WP8 test files (no delta there); real OS signals, native Windows/Linux process or GPU lifecycle; any model, provider, network or GPU call; hosted CI; independent QA; Git staging and commit. No secrets path was opened.
- Cleanup: removed `.tmp/r2-p8fix-a5` (228,279,483 bytes, 1,407 files, no reparse point), the three empty-root `.tmp/tests/62dd5370dd8b-*` directories my SAM factory-refusal test created (25a66163, 50c14c10, 67cf60cf; `4211222b` is Sol's and was left) and the empty `.tmp/hypothesis` directory my first run created. `.tmp/r2-p8fix-a3`, `.tmp/sol-a3-review` and `.tmp/sol-a4-review` were left untouched. No server, worker, child or GPU allocation was started; every test gate thread was released and joined.

### Attempt 5 handoff

- **Current status:** REVIEWING; implementation and scoped CPU validation complete; independent review and integration pending the PM.
- **What was already done:** both `ident is None` drop branches are removed; the SAM collector uses per-owner buckets; the four start tests assert retention; A4-S1 (both sites), A4-S2, a construction-order sibling, a production-collector property and the MC killer are tracked; 106 tests pass in the three delta files; the new regressions fail on `9893587`; 7 of 7 mutants killed; static checks clean. Changes are uncommitted in the worktree: three files plus this record.
- **What the next agent must do:** review only the delta against `4a35ad8` (the two source sites and the test file): confirm retention at both sites, owner-order flattening, no regression of A3-S1/A3-S2/O-P3-2. The PM records the O-P3-1 residual above, updates shared docs once and commits.
- **What must not be repeated:** full suite, explore-profile runs (one extra run passed), unchanged mutant replay, attempt 1-4 reviewer probes now tracked, secrets or provider access, historical evidence rebinding, claims of OS-signal, native process or GPU lifecycle qualification.

## PM fix of Opus final-review F1 (2026-10-08, PM Claude Opus 5.5; P3 fix under decision 168)

- **Decision:** the user-approved behaviour (decision 168) is "a thread-start failure keeps ownership and the service refuses work until restart"; Opus F1 reproduced that work was admitted until its deadline and health stayed true. Fixed in code rather than rewording the residual.
- **Change:** `ConcurrentBatchScheduler` sets `_restart_required` when `Thread.start()` raises an `Exception` (native failure; an interrupt during the start wait still propagates and its launched worker releases its own record, so the scheduler recovers as before). It then fails every queued request at once with `ServiceBusyError("... requires a process restart")` (counted as rejected) and refuses every later `submit`. The flag is exposed as the lock-free, monotonic `restart_required` property (no new lock-order edge from service health snapshots). `Sam3ManagedService` and `EditorManagedService` `lifecycle_snapshot()["healthy"]` now include `not scheduler.restart_required`. The worker-restart path (`_run_worker`) shares `_ensure_workers_locked`, so it gets the same refusal.
- **Configuration impact / audit:** none; no setting. New literal: the refusal message (`protocol-bound` error text). `ConcurrencySnapshot` is unchanged (evidence shape kept). Hash scopes: `editor_service.py` is in every scope that already contains `concurrency.py`, so no additional scope is invalidated.
- **Tests:** updated `test_scheduler_start_failure_withdraws_the_request_and_keeps_the_worker_record` (native: immediate `ServiceBusyError`, `restart_required`; interrupt: recovers, flag false); new `test_scheduler_with_a_live_worker_still_refuses_work_after_a_failed_start`, `test_scheduler_start_failure_refuses_every_queued_request_at_once`, `test_sam_health_reports_a_scheduler_that_needs_a_restart`, and `test_editor_service.py::test_health_reports_a_scheduler_that_needs_a_restart`.
- **Checks:** `test_multi_owner_cleanup.py`, `test_editor_service.py`, `test_concurrency.py`, `test_sam3_smoke.py`, source-origin test: 130 passed (`-n 2`, worktree `PYTHONPATH` and `-o pythonpath`). Ruff check and format clean on the 5 files; mypy (configured scope, 172 files) clean. Mutants on copied src (script `.tmp/pm-scripts/p8fix-f1-mutants.ps1`): M1 no submit refusal, M2 flag never set, M3 queued not refused, M4 SAM health ignores flag: 4/4 killed.
- **Residuals recorded (Opus notes):** N1 group-only interrupt drops the group's own links (unreachable today); N2 concurrent closes share one interrupt object (diagnostics only); N3 pre-existing: `SystemExit`/`KeyboardInterrupt` raised by a processor inside a scheduler worker ends the worker silently and the caller sees `work_continues=True`; N4 unbounded `Thread.start()` bootstrap wait under a lock (theoretical); N5 "owner order" definition belongs in the docs at acceptance; N6 CPython async-interrupt limit (fail closed); N7 property does not generate wait/join-phase failures.
- **Next:** one fresh cross-family reviewer (Sol 6.1) of this delta only; then R2-P8FIX is accepted and R2 close-out proceeds.
