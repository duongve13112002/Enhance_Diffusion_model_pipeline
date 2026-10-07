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
