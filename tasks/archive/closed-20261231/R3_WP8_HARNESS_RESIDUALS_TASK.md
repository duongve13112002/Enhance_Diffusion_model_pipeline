> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-W: WP8 harness row-level refusal classification (decision 151, R3 batch)

## Assignment

- **Implementer:** Codex GPT-6.1 Sol, effort high, tier 2. It is an evaluation-harness classification fix. It is not security, authorization or lifecycle work, so it is not high-risk. Review: one fresh Sonnet 5.5 (`sonnet-qa-high`, cross-family).
- **Branch and worktree:** `r3-wp8-resid-20261006` at `.tmp/worktrees/r3-wp8-resid`, based on `main`. It merges in the R3 batch after the R2 push (decision 146), never before. `wp8-final-q` is running on `main`; nothing here touches `main`.
- **Objective:** a refusal that belongs to one row must end that row with a precise reason code and let the phase continue. Only true infrastructure failures may stop a phase.

## Evidence (wp8-final-e, recorded in `tasks/R2_FINAL_GPU_PHASE_E_TASK.md` and `tasks/STATUS.md`)

1. **Execute, SDXL vi-mug (row `diagnostic--vi-mug--N--sdxl-images-edit`).** The SDXL Images Edit listener refused the Vietnamese instruction with HTTP 422 `prompt_too_long`. Correction stored the reason as `openai_images_server_code_prompt_too_long`. The harness recorded `watchdog_triggered` / `telemetry_unavailable` with 0 steps. The editor's generation counter advanced before the refusal, so the watchdog read the telemetry as inconsistent. The whole SDXL execute phase then stopped (`phases/125-phase-stop.json`, `reason_code: watchdog_triggered`), and six rows got no receipt.
2. **Candidate review, C06 FLUX accept.** `CandidateCoordinator.review_candidate` refused the accept with `COMPOSITE_EVIDENCE_UNBOUND`, because the report declares `deterministic_composite` but a global edit has no composite. The API returned HTTP 409 `candidate_review_conflict`. `wp8_live.py` near line 2124 wraps every `JobsApiError` as `InfrastructureStopError(JOB_STATUS_UNAVAILABLE, "the candidate review was not acknowledged")`, so the whole review phase stopped and 15 later rows were not reached.

Read the code paths first: `src/image_correction/wp8_live.py` (`_watch`/dispatch loop near lines 1395-1445, `_candidate_outcome`, the review POST near 2100-2150), `wp8_live_runtime.py` (`Watchdog.observe`/`finalize`), `wp8_live_io.py` (reason constants), `correction_jobs_api.py` (409 mapping near 891) and `candidate_coordinator.py` (703-709).

## Required behaviour

1. **Stated invariant (an allowlist, fail closed).** A failure is row-level only when request-local, durable evidence proves it: the failing row's own job, read back from the store, is terminal with a stored reason code from a closed allowlist of editor input refusals, or the review POST for that row returned a typed, non-retryable conflict code from a closed allowlist. Everything else (transport errors, unreadable status, a vanished job, 5xx, unknown codes, a 409 that is retryable or stale-ETag) stays an `InfrastructureStopError`. Name both allowlists as module constants with a comment giving their source.
2. **Execute.** When the child job is terminal with an allowlisted editor refusal (at least `openai_images_server_code_prompt_too_long`; check the sibling 422 codes the listeners emit, such as `reference_too_large`, `reference_size_not_multiple`, `reference_geometry_mismatch`, and include only codes that are input refusals), the row outcome is `failed` with a precise reason (for example `editor_input_refused` plus the stored code), not `watchdog_triggered`. The watchdog must not override a stored terminal refusal. A genuine watchdog trigger on a still-running job keeps today's behaviour, including the cancel path. The phase continues to the next row. The step baseline rules from `61eecac` stay unchanged: a refused row never calibrates the baseline.
3. **Candidate review.** An allowlisted 409 (at least `candidate_review_conflict` caused by a non-waivable integrity refusal) settles the row with a durable receipt such as `review_refused` and the service code, leaves the job untouched, and lets the phase continue. A stale-ETag or concurrency 409 stays an infrastructure stop. Confirm from `correction_jobs_api.py` which error bodies distinguish the two; if the body cannot distinguish them, fail closed and report it.
4. **Report and resume.** The new reason codes must flow into `wp8_report.py` (tables and counts) without breaking existing reports; old run directories must still load. A resumed phase must skip rows settled this way, and must not re-POST or re-dispatch them.
5. **Tests.** A tracked test table covering: the vi-mug replay shape (counter advanced, terminal refused job); each allowlisted code; a non-allowlisted code staying an infrastructure stop; transport error and 5xx staying a stop; the C06 409 shape; a stale-ETag 409 staying a stop; resume skipping a refused row; the report rendering. Add a Hypothesis property: for any stored reason code outside the allowlist, the outcome is never a row-level refusal. Targeted mutants: 3-6, on changed lines only.
6. **Bug-class sibling sweep (decision 130).** List every other `InfrastructureStopError` raise in `wp8_live.py` and classify it as `infrastructure` (keep) or `row-level` (convert, with evidence). Convert only those with request-local proof; record the rest.

## Rules

- Canonical `.venv`, read-only: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to this worktree's `src`. Assert the `image_correction` import origin.
- TEMP, TMP and caches go under the worktree's `.tmp/r3wp8/`.
- No installs, network, GPU, live services, credentials or `.secrets/` access, full suite, commits or pushes. Do not read or write `runs/` on `main` except to read the cited `wp8-final-e` receipts as fixtures (copy only tiny excerpts into test fixtures, never images).
- Do not edit `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` or `tasks/IMPLEMENTATION_PLAN.md`.
- **Tests to run:** only the test files that import a changed module, with `-n 2 -p no:cacheprovider --no-cov` and the basetemp under `.tmp/r3wp8/`.
- **Static checks:** ruff check and ruff format on `src tests scripts`, flake8 on `src tests`, and mypy.
- Clean up your scratch at the end; keep only the small reports you cite.

## Configuration impact

None expected. The allowlists are protocol-bound (they name wire codes emitted by this project's services). No new setting. If one turns out to be a deployment choice, stop and report it.

## Handoff

Append "Attempt 1" here with: the result, the invariant, the sibling sweep table, the checks table and mutants, the hash-scoped files changed (WP8 implementation closure covers all `src`; list any evidence hash scope file touched), the Configuration audit (literal classes), not_run, and the four labels.

## Attempt 1

**Historical record, corrected by attempt 2:** The original claim that coordinator refusals share the stale-ETag 409 mapping was wrong. The actual API maps `CandidateCoordinatorError` to 422 `candidate_review_invalid`; conflicts map to 409. That 422 is a catch-all and proves no specific cause. The PM triage below supersedes the original acceptance interpretation and stop-site classification.

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R3-W.
- **Responsible role:** Implementer; PM owns review and Git delivery.
- **Task difficulty and assigned model:** Tier 2, Codex GPT-6.1 Sol per assignment; no additional agents.
- **Reasoning effort and reason:** High per assignment, for fail-closed refusal classification.
- **Preloaded skills:** Repository `config-audit` and `handoff-report`, read manually in this host.
- **Objective:** Classify only durably proven editor input refusals as row failures.
- **Current status:** REVIEWING (completed checks below).
- **What was already done:** Read rules, lessons, brief, relevant dispatch/store/watchdog/report and API paths. Attempt 1 misread the candidate-review exception hierarchy; the corrected 422/409 distinction is documented above and implemented in attempt 2.
- **Scope and affected files:** `wp8_live.py`, `wp8_report.py`, focused tests, this brief.
- **Expected output:** Implementation, tracked test table, property test, 3-6 changed-line mutants and scoped evidence.
- **Acceptance criteria:** Stored terminal allowlisted refusals bypass inconsistent final telemetry, preserve debit/baseline rules, settle and resume once, render and count correctly. Unknown codes and ambiguous review conflicts fail closed.
- **Constraints and security cautions:** Canonical interpreter read-only; source and scratch owned by this worktree. No network, GPU, services, credentials, installs, full suite or Git delivery. Do not modify PM state documents.
- **What must not be repeated:** Do not infer an integrity refusal from generic `candidate_review_conflict`, calibrate a refused generation, or mutate tracked source for probes.

### Configuration impact

None. This changes harness classification of existing service protocol codes, not model/provider/path/device/resource/concurrency/inference/timeout/lifecycle settings. Existing `WP8Settings` generation/resource settings and profiles remain unchanged. Protocol codes and receipt reasons are protocol-bound. Attempt 1's empty review allowlist reflected the incorrect hierarchy interpretation; attempt 2 replaces it with the verified 422/code admission pair and unchanged-job proof. The API and authorization policy remain unchanged.

### Plan

1. Add named allowlists and a durable-terminal refusal classifier. Read the child job from the store before final watchdog telemetry; retain running-job cancellation, teardown/resource gates and baseline rules.
2. Propagate the exact stored code in a bounded `editor_input_refused:<stored-code>` receipt reason and explicitly admit only these reasons in report terminal accounting. Retain old schema/readability.
3. Track all allowlisted codes, vi-mug-shaped telemetry, unknown/mismatched/nonterminal evidence, infrastructure errors, ambiguous C06/stale-ETag 409s, resume and report behavior. Generate outside-allowlist property cases.
4. Run only importer test files with two workers and required flags; run permitted static gates. Run 3-6 focused copied-source mutants with origin assertions. Inspect diff, classify every stop site, remove owned scratch and finish this handoff.

### Completion report

**Historical result:** Implemented durable execute-refusal classification, phase continuation, single-settlement resume and report accounting. Candidate-review continuation was omitted on a wrong wire-contract assumption. The review confirmed F1/F2; attempt 2 implements the existing API's distinguishable 422/code pair with unchanged-job proof, and restores unknown terminal-failed settlement. No API change is required. The recorded live C06 409 remains unexplained by a coordinator integrity refusal and is not relabelled as one here.

**Invariant:** Only the row's own durable terminal job and an exact member of `EDITOR_INPUT_REFUSAL_CODES` produce `failed / editor_input_refused:<stored-code>`. Status alone, another job, open jobs, unknown listener codes, transport errors, 5xx and ambiguous 409s cannot prove this classification. Final telemetry does not override a stored refusal. A real running-job watchdog still cancels and stops. Teardown, artifact integrity and resource-release failures still stop independently. A refusal cannot freeze or recover a calibration, including when its durable code is first confirmed after teardown. Existing generation debits are retained; no refused row dispatches or reviews twice.

**Changes:** `wp8_live.py` names both allowlists and receipt reasons, validates durable child identity before bypassing final telemetry, classifies the stored refusal, prevents calibration/recovery, and stops unproven dispatch HTTP/transport failures. `wp8_report.py` explicitly includes only the derived closed refusal reasons in terminal accounting and adds an editor-input-refusal count/label. Schema versions and existing reason semantics remain readable. The two unit files add labelled CPU doubles/reconstructions and a derandomized Hypothesis property. This brief contains the configuration gate, evidence, sweep and continuation record. No PM state file, API/coordinator policy, evidence-scope definition or service implementation changed.

**Self-review:** Checked every acceptance item, durable identity/terminal/code boundaries, genuine watchdog/cancel and cleanup paths, debit/resume behavior, calibration/recovery, unknown-code failure, old-report readability, literals/configuration, local storage, source imports and scoped diff. Self-review added the final post-teardown refusal/calibration latch; the final delta covers that change. No runtime dependency or external API was introduced. Source inspection, synthetic reconstruction and live evidence remain distinct.

### Tracked test table

| Requirement / class | Tracked test (in `tests/unit/`) | Evidence / expected result |
|---|---|---|
| vi-mug advanced counter, zero-step stored refusal; each of four codes | `test_wp8_live.py::test_editor_input_refusal_outranks_final_telemetry_and_resumes_once` | 24 combinations of code, frozen/absent baseline and advanced/unavailable/completed final telemetry; exact failed reason, debit retained, no cancel, no repeat dispatch/review |
| own durable job, missing/unreadable/sibling/open/unknown stored evidence | `test_api_refusal_requires_own_durable_terminal_evidence` | six store variants; infrastructure stop, including persistent read failure |
| unknown code with inconsistent or completed telemetry | `test_unknown_terminal_code_keeps_inconsistent_telemetry_stop` | unknown listener code remains a stop; unrelated historical job reasons retain their existing mapping |
| generated outside-allowlist invariant and harness-prefix collision | `test_outside_allowlist_never_classifies_as_editor_input_refusal` | Hypothesis plus explicit unknown/prefixed examples; never emits an admitted refusal reason |
| allowlisted code on open job | `test_allowlisted_code_on_open_job_never_proves_refusal` | running and pending-review jobs refuse classification |
| phase continuation | `test_editor_refusal_continues_to_next_independent_row` | first row failed, next row reached candidate review under an imported baseline |
| refused row cannot calibrate/recover even with complete history | `test_editor_refusal_never_calibrates_or_recovers_completed_telemetry` | baseline stays unusable; no recovered freeze |
| code first confirmed after teardown | `test_editor_refusal_confirmed_after_teardown_still_prevents_calibration` | failed receipt and unusable baseline despite complete telemetry |
| execute unknown 409, 503 and transport | `test_a_debited_dispatch_that_did_not_start_is_a_failed_generation` | durable failed receipt plus infrastructure stop; ambiguous dispatch retains bounded cancel |
| C06 integrity, stale-ETag and concurrency 409 body | `test_indistinguishable_candidate_review_409_stops_and_leaves_job_untouched` | source-pinned collapsed mapping and identical synthetic wire bodies; no job mutation or review receipt |
| review 500/503/422/unknown 409 and transport | `test_candidate_review_unknown_protocol_and_transport_failures_stop` | stop, unchanged job, execute receipt remains pending |
| exact report reason, count, terminal accounting and reload | `test_wp8_report.py::test_editor_input_refusal_renders_exact_code_and_counts_as_processed` | all four codes render, count one refusal, count no acceptance, reload sealed run |
| unknown report reason | `test_unknown_refusal_reason_never_closes_report_accounting` | cannot close accounting |
| existing cancellation, teardown, release, baseline and historical report contracts | seven direct importer files below | retained regressions; CPU doubles only |

### Checks and commands

Every Python invocation used `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` via a task-owned environment wrapper. It set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, TEMP/TMP and Ruff/mypy/Hypothesis/Hugging Face/Torch/XDG/pip cache roots under `<worktree>/.tmp/r3wp8/`. The environment probe asserted the worktree `image_correction` origin and disabled user site; it printed canonical Python and pip paths. No install occurred.

| Check | Result | Evidence class / report |
|---|---|---|
| Interpreter, pip and worktree import origin | passed | environment probe; canonical Python 3.12.10 |
| Seven direct importer files | 440 passed in 329.16 s, no skips | unit / mock_contract; `.tmp/r3wp8/importers.log`; before final one-line latch and test-definition wrapping |
| Final classification/calibration/report delta | 45 passed in 54.11 s, no skips | unit / mock_contract; `.tmp/r3wp8/final-delta.log` |
| Unmutated copied-source mutation control | 8 passed | unit / mock_contract; `.tmp/r3wp8/control.log` |
| Targeted mutants | 6/6 killed, copied-origin assertions passed | unit / mock_contract; `.tmp/r3wp8/mutants.json`, `M1-membership.log` through `M6-report.log` |
| `python -m ruff check src tests scripts` | passed | `.tmp/r3wp8/ruff-check-final.log` |
| `python -m ruff format --check src tests scripts` | passed, 442 files | `.tmp/r3wp8/ruff-format-final.log` |
| `python -m flake8 src tests` | passed | `.tmp/r3wp8/flake8-final.log` |
| `python -m mypy` | passed, 172 source files | `.tmp/r3wp8/mypy-final.log` |
| Scoped `git diff --check` | passed | final scoped inspection |

Importer command (the wrapper only supplies the environment and canonical interpreter):

```text
python -m pytest tests/unit/test_support_preview_wp8.py tests/unit/test_wp8_dependencies.py tests/unit/test_wp8_live.py tests/unit/test_wp8_live_process.py tests/unit/test_wp8_grounding.py tests/unit/test_wp8_review_classes.py tests/unit/test_wp8_report.py -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/r3wp8/pytest-importers --tb=short
python -m pytest tests/unit/test_wp8_live.py tests/unit/test_wp8_report.py -k 'editor_input_refusal or outside_allowlist or allowlisted_code or api_refusal or unknown_terminal_code or editor_refusal or unknown_refusal' -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/r3wp8/pytest-final --tb=short
```

Development checks remain explicit: the first 51-test selection had 41 passes and 10 fixture failures (reused generation counter, an invalid execute-to-execute receipt transition and a misplaced assertion). Those fixtures were corrected; 11 focused checks passed before the importer run. One 542-item selection erroneously included the unchanged `test_wp8_live_io.py`; it was interrupted and gets no acceptance credit (`.tmp/r3wp8/delta.log`). Initial flake8 found one 101-character test definition, corrected by wrapping it; final flake8 passed. A first PowerShell `-c` origin probe failed because native quoting removed a string delimiter; the file-based probe passed. PM lesson: enumerate exact imported module names, use file-based probes on this Windows shell, and inspect receipt transitions/counter identity before fixture reuse.

### Mutants (changed lines only)

Each run used a fresh copy of `src/image_correction` under `.tmp/r3wp8/mutants/<id>/src`, canonical Python, two workers, no pytest cache/coverage, its own basetemp, `-o pythonpath=<copy>/src` and an explicit passing `image_correction`/`wp8_live` copied-origin test. Full node IDs and commands are in `mutants.json`. No tracked source was mutated. The final latch did not change any of these mutation targets; unchanged targets were not replayed.

| ID | Mutation | Killing test / failure |
|---|---|---|
| M1 | remove exact code membership | outside-allowlist property admits an unknown reason |
| M2 | remove terminal-state requirement | open-job classification test fails |
| M3 | remove durable refusal's final-telemetry bypass | vi-mug advanced-counter reconstruction stops as watchdog |
| M4 | remove own-job identity comparison | sibling durable job no longer stops |
| M5 | remove refusal from calibration interruption | complete-history refusal freezes baseline |
| M6 | remove refusal reasons from report terminal set | exact-code report accounting is unprocessed |

### Sibling sweep

Every explicit `raise InfrastructureStopError` in final `wp8_live.py` is inventoried below. None of the other sites has request-local proof of an editor input or non-retryable review refusal, so they remain infrastructure. The row-level conversion is the new durable guard before watchdog finalization: line 2038 remains a real watchdog stop, but a proven terminal refusal no longer reaches it merely because final telemetry is inconsistent. The generic review POST raise at 2196 stays infrastructure because its body is ambiguous. Additional constructed-and-later-raised stops at 1403/1410 now keep dispatch HTTP/transport failures fail closed. Re-raises `state.stop` at 1923, 1928, 1971 and 2026 and `artifact_error` at 2028 preserve infrastructure failures and cleanup priority.

| Line(s) | Function | Reason / evidence | Classification |
|---|---|---|---|
| 485 | `_status` | `JOB_STATUS_UNAVAILABLE`: unreadable API status | infrastructure (keep) |
| 517 | `_single` | caller reason: duplicate artifacts | infrastructure (keep) |
| 533 | `_copy_artifact` | caller reason: artifact byte bound | infrastructure (keep) |
| 537 | `_copy_artifact` | caller reason: existing copy differs | infrastructure (keep) |
| 542 | `_copy_artifact` | caller reason: unreadable artifact | infrastructure (keep) |
| 544 | `_copy_artifact` | caller reason: digest/size differs | infrastructure (keep) |
| 610 | `_settle_unit` | `JOB_STATUS_UNAVAILABLE`: unacknowledged submission | infrastructure (keep) |
| 617 | `_settle_unit` | `OWNED_SERVICE_EXITED` | infrastructure (keep) |
| 623 | `_settle_unit` | `PLANNING_UNRESOLVED`: deadline | infrastructure (keep) |
| 627 | `_settle_unit` | `JOB_STATUS_UNAVAILABLE`: vanished planning job | infrastructure (keep) |
| 648 | `_revalidate_bundle` | `PLAN_BUNDLE_INVALID`: revalidation failure | infrastructure (keep) |
| 652 | `_revalidate_bundle` | `PLAN_BUNDLE_INVALID`: another job | infrastructure (keep) |
| 666 | `_record_unit_plan` | `JOB_STATUS_UNAVAILABLE`: observation/store mismatch | infrastructure (keep) |
| 783 | `run_plan_phase` | `RUNTIME_BUDGET_EXHAUSTED` | infrastructure (keep) |
| 830 | `run_plan_phase` | `RESOURCE_RELEASE_UNVERIFIED` | infrastructure (keep) |
| 981 | `run_fork_phase` | `RUNTIME_BUDGET_EXHAUSTED` | infrastructure (keep) |
| 988 | `run_fork_phase` | `OPERATOR_COMMAND_UNRESOLVED` | infrastructure (keep) |
| 1084 | `run_support_preview_phase` | `RESOURCE_RELEASE_UNVERIFIED` | infrastructure (keep) |
| 1096 | `run_support_preview_phase` | `OPERATOR_COMMAND_UNRESOLVED` | infrastructure (keep) |
| 1342 | `_dispatch_and_watch` | `STEP_TELEMETRY_UNAVAILABLE`: initial idle telemetry | infrastructure (keep) |
| 1365 | `_dispatch_and_watch` | `JOB_CHANGED_AFTER_REVIEW`: unverified deadline/ETag | infrastructure (keep) |
| 1428 | `_dispatch_and_watch` | `JOB_STATUS_UNAVAILABLE`: store read error | infrastructure (keep) |
| 1432 | `_dispatch_and_watch` | `JOB_STATUS_UNAVAILABLE`: missing/foreign child | infrastructure (keep) |
| 1509 | `_candidate_outcome` | `JOB_STATUS_UNAVAILABLE`: unknown listener/harness-prefixed stored reason | infrastructure (keep) |
| 1531 | `_candidate_copies` | `CANDIDATE_ARTIFACT_INVALID`: media type | infrastructure (keep) |
| 1863 | `_execute_row` | `RUNTIME_BUDGET_EXHAUSTED` | infrastructure (keep) |
| 1887 | `_execute_row` | `OPERATOR_COMMAND_UNRESOLVED`: registration | infrastructure (keep) |
| 1930 | `_execute_row` | `RESOURCE_RELEASE_UNVERIFIED`: no-debit release | infrastructure (keep) |
| 1936 | `_execute_row` | `JOB_STATUS_UNAVAILABLE`: final store read | infrastructure (keep) |
| 1940 | `_execute_row` | `JOB_STATUS_UNAVAILABLE`: final child identity | infrastructure (keep) |
| 2030 | `_execute_row` | `JOB_STATUS_UNAVAILABLE`: vanished dispatched child | infrastructure (keep) |
| 2032 | `_execute_row` | `RESOURCE_RELEASE_UNVERIFIED` | infrastructure (keep) |
| 2034 | `_execute_row` | `OWNED_SERVICE_EXITED` | infrastructure (keep) |
| 2036 | `_execute_row` | `WATCHDOG_ESCALATED`: unacknowledged cancellation | infrastructure (keep) |
| 2038 | `_execute_row` | `WATCHDOG_TRIGGERED`: genuine observed trigger | infrastructure (keep); proven terminal input refusal bypasses false finalization |
| 2196 | `_settle_candidate_review` | `JOB_STATUS_UNAVAILABLE`: POST error / ambiguous 409 | infrastructure (keep) |
| 2200 | `_settle_candidate_review` | `JOB_STATUS_UNAVAILABLE`: rejection not recorded | infrastructure (keep) |
| 2208 | `_settle_candidate_review` | `DURABLE_CANDIDATE_RESUME_PENDING`: would generate again | infrastructure (keep) |
| 2213 | `_settle_candidate_review` | `OWNED_SERVICE_EXITED` | infrastructure (keep) |
| 2215 | `_settle_candidate_review` | `JOB_STATUS_UNAVAILABLE`: did not settle | infrastructure (keep) |
| 2221 | `_settle_candidate_review` | `JOB_STATUS_UNAVAILABLE`: vanished job | infrastructure (keep) |
| 2286 | `run_candidate_review_phase` | `JOB_STATUS_UNAVAILABLE`: absent job | infrastructure (keep) |
| 2295 | `run_candidate_review_phase` | `RUNTIME_BUDGET_EXHAUSTED` | infrastructure (keep) |
| 2313 | `run_candidate_review_phase` | `JOB_STATUS_UNAVAILABLE`: not awaiting this ETag/review | infrastructure (keep) |
| 2318 | `run_candidate_review_phase` | `JOB_STATUS_UNAVAILABLE`: unsettled durable job | infrastructure (keep) |

### Configuration audit

No user-controlled setting, schema or profile changed. No model identity/provider/path/device/dtype/RAM/VRAM/workers/concurrency/batch/geometry/steps/guidance/strength/seed/retries/deadline/cache/temp/output/lifecycle setting is introduced or overridden. Existing configured values keep their validators and importer regression coverage. Every added runtime literal is classified below; test values are test-only.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `openai_images_server_code_prompt_too_long` | none: existing listener wire code | exact closed membership + own terminal store job | existing profiles unchanged | four-code telemetry/resume table | protocol-bound |
| `openai_images_server_code_reference_too_large` | none: existing listener wire code | same | unchanged | four-code table | protocol-bound |
| `openai_images_server_code_reference_size_not_multiple` | none: existing listener wire code | same | unchanged | four-code table | protocol-bound |
| `openai_images_server_code_reference_geometry_mismatch` | none: existing listener wire code | same | unchanged | four-code table | protocol-bound |
| `editor_input_refused:<stored-code>` and derived reason set | none: harness receipt protocol | exact derived members; existing bounded reason grammar | unchanged receipt schema | report reload/count and property prefix-collision tests | protocol-bound |
| empty `REVIEW_REFUSAL_CODES` | none: available review wire protocol | no current 409 distinguishes integrity from retryable/stale conflict | API unchanged | C06/stale/concurrent identical-body table | protocol-bound |
| durable own-job and terminal checks; `editor_input_refused` latch, `True`/`False` | none: fixed refusal invariant | unreadable/foreign/open evidence never authorizes telemetry bypass; final classification latches calibration refusal | unchanged | durable evidence table and post-teardown calibration test | safety-bound |
| live/recovered calibration refusal checks | existing baseline identity/rules unchanged | refused row never freezes or recovers complete history | unchanged generation profile | no-calibration/no-recovery test | safety-bound |
| `openai_images_server_code_` prefix | none: existing adapter reason protocol | unknown listener code never becomes admitted row refusal; harness-prefixed stored codes also refuse | unchanged | unknown-code and Hypothesis tests | protocol-bound |
| new fixed diagnostic strings; existing dispatch reason constants | none: harness failure protocol | unproven HTTP/transport/store/identity outcome stops | unchanged | dispatch 409/503/transport and store table | protocol-bound |
| report terminal-set inclusion | none: receipt accounting invariant | only derived allowlisted reasons discharge accounting | unchanged schema | each-code processed and unknown-reason unprocessed tests | safety-bound |
| report `editor_input_refused` key and `editor input refused` label | none: report presentation protocol | exact failed reason membership; no acceptance credit | unchanged report configuration | exact-code report count/render tests | protocol-bound |
| new fixtures, parameter strings, small numbers and synthetic telemetry/report/store variants | none: labelled test inputs | exercised only in tests | not a deployment profile | tracked test table | test-only |

### Hash-scoped files changed

The WP8 implementation closure covers all `src`. Only these two runtime members changed; no `IMPLEMENTATION_FILES`, import-closure/evidence scope file, subprocess entry point, artifact manifest or qualification report was edited. Existing main-run evidence was neither rewritten nor rebound. `inventory.json` retains final SHA-256 values and all explicit stop sites.

| File | Final SHA-256 |
|---|---|
| `src/image_correction/wp8_live.py` | `d06aad90365f11df43eab5a44df8856e9646d1215a29ad712635e30c728c5f83` |
| `src/image_correction/wp8_report.py` | `34218d6193ebef196818db9af63154a55a17da1124132aa59d0b66c21ae83843` |
| `tests/unit/test_wp8_live.py` | `b8c8c423f07dceea165fc18d79e60783d20bd665f4466f3997c51ed69aa977df` |
| `tests/unit/test_wp8_report.py` | `cfadd70c8740d6250490eb690907247dd7e9ed5307ce2bddb256b6355ed495d7` |

The 440-pass importer and six mutants used runtime `wp8_live.py` SHA-256 `20c5e68d73f9e488bcea0863933814c42b780e5bfbdeba7c739fcc048883d00a`; the final difference is the refusal latch in `_candidate_outcome`, covered by the final delta. `wp8_report.py` runtime bytes are unchanged between those checks and the final candidate. Test-only changes add that regression and wrap one long definition.

### not_run and limits

- Full suite, GPU/cloud/CPU live inference, live services, network/provider calls, quality review and performance: not_run by the brief. These tests are unit/mock_contract evidence; reconstructions are synthetic, not replayed live artifacts.
- Successful row-level candidate-review refusal/continuation: not_run in attempt 1 because of the incorrect API interpretation; implemented and checked in attempt 2. No API or integrity-policy change made.
- Main-run receipt reads, images, evidence rebinding, installation, credentials, commits and pushes: not_run; no need for them in this reconstruction.
- Linux execution, PM integration and fresh Sonnet review: not_run; pending PM.
- Unchanged mutant targets after the final latch: not_run replays under decision 110.
- System-wide process census: not_run (CIM returned Access denied). No listener, model worker or GPU process was started. The launched check sessions completed, apart from the explicitly interrupted selection; no system-wide absence claim.

### Cleanup and Git

Owned scratch was removed with absolute-path containment and a no-follow inventory before recursive deletion. Reclaimed **221,820,919 bytes** (1,524 files, 69 directories); retained **18 reports / 42,466 bytes**, with zero scratch subdirectories or fixture roots remaining. This includes the control/mutant copies, pytest basetemps, mypy/Ruff/Hypothesis caches, environment and probe helpers, and three exact fixture roots matched to the selected test-node hashes (two interrupted fixtures and the grounding fixture without teardown). The shared `.tmp/tests` parent was not deleted. See `.tmp/r3wp8/cleanup.json` for the byte/file inventory; only cited small reports remain. No models, canonical environment, credentials, main run, ledger evidence or active task tree was deleted. Final runtime/test hashes match `inventory.json`.

Branch remains `r3-wp8-resid-20261006`; no commit or push. Intended diff is two runtime files, two tracked test files and this brief. Scoped Git status lists exactly those five paths. `git diff --name-only -- AGENTS.md CLAUDE.md tasks/STATUS.md tasks/PROJECT_CONTEXT.md tasks/IMPLEMENTATION_PLAN.md` is empty; PM state documents remain untouched.

### Handoff

- **Current status:** Historical attempt 1 was NOT READY after the Sonnet review, despite passing its tests. Scratch cleanup was complete; attempt 2 below supersedes its readiness and candidate-review residual.
- **What was already done:** Durable execute classification, exact reasons, continuation/resume, baseline guards, report rendering/accounting, tracked table/property, sibling sweep, six mutation kills, importer and static checks described above.
- **What the next agent must do:** Review attempt 2 against the authoritative PM triage; PM owns integration, state documents and Git delivery. The unexplained live C06 409 must not be promoted to proof of an integrity refusal.
- **What must not be repeated:** Never classify generic `candidate_review_conflict` as non-retryable, recalibrate/refund/re-dispatch refused rows, rebind historical evidence, broaden tests to non-importers, inspect credentials, touch main's active run or replay unchanged mutants.

## PM triage of the Sonnet 5.5 review of attempt 1 (2026-10-06)

The review is `.tmp/r3-wp8-io/review-sonnet.md` (main repo). Both P2s are confirmed. Fix this whole list in attempt 2, in one pass, with a sibling sweep for each class.

1. **F1 (P2): the candidate-review refusal is distinguishable.**
   - `CandidateCoordinatorError` is a plain `RuntimeError`, so `correction_jobs_api` maps a coordinator refusal (including `composite_evidence_unbound`) to **422 `candidate_review_invalid`**. Only a stale ETag or a conflict maps to 409 `candidate_review_conflict`.
   - Implement requirement 3 on that basis. A 422 `candidate_review_invalid` settles the row only after a store re-read shows the job unchanged: same job ID, same state `awaiting_candidate_review`, same ETag as the request. The row then gets a durable receipt (for example `review_refused`, keeping the service code) and the phase continues.
   - Any other outcome stays an infrastructure stop: a 409, a changed job, a failed re-read, 5xx, or a transport error.
   - 422 is also the API catch-all, so the receipt must not claim a specific cause. It records only the code and the unchanged-job proof.
   - Replace the tautological test with tests against the real `create_correction_jobs_app`: a coordinator refusal gives 422 and the row settles; a stale ETag gives 409 and the phase stops; a 422 with a changed job gives a stop.
   - Correct the wording in the code comments and the handoff. Remove `REVIEW_REFUSAL_CODES = frozenset()` (N4).
2. **F2 (P2): no stop before the durable receipt after a debit.**
   - A terminal `failed` job whose stored code is not in the allowlist keeps the pre-R3-W row-level mapping: `failed` with its raw stored reason, never labelled `editor_input_refused`. This removes the N1 asymmetry.
   - Sweep every post-debit stop so that the receipt is written before the raise, and so that `_recover_debited` settles the row on resume.
   - Add the two-run regression from the review: an `unsupported` code; the first run settles; the second run skips.
3. **N3 (P3):** when a genuine watchdog trigger happened, keep the watchdog label. Record the stored refusal code as secondary evidence, not as the row reason.
4. **N2 (P3):** add a test for the transport-ambiguous branch where the dispatch did land. Keep the conservative cancel-and-stop behaviour only if the test shows that the receipt is written and the stop is truthful.
5. **N5 (P3):** strengthen the property's strategy with near-miss strings: case variants, the prefix only, a suffix, Unicode confusables and whitespace. Exercise the dispatch-loop path, not only the classifier.
- **Not changed:** the allowlist contents and the baseline rules. Do not resume or touch any `runs/` tree.

## Attempt 2

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R3-W, attempt 2.
- **Responsible role:** Implementer; PM owns independent review and Git delivery.
- **Task difficulty and assigned model:** Tier 2, Codex GPT-6.1 Sol per assignment; no additional agents.
- **Reasoning effort and reason:** High per assignment; durable settlement and exact protocol classification.
- **Preloaded skills:** Repository `config-audit` and `handoff-report`, read manually.
- **Objective:** Fix the entire authoritative PM triage: F1/F2 and N1-N5, with sibling sweeps.
- **Current status:** REVIEWING; scoped checks, mutations and cleanup completed below.
- **What was already done:** Read section 13, the complete task and review, startup documents, lessons, and relevant runtime/API/store/test paths. Verified branch and HEAD; initial working tree clean.
- **Scope and affected files:** `wp8_live.py`, `wp8_report.py`, their tracked tests, this brief.
- **Expected output:** Reviewable uncommitted changes, bounded importer checks, 3-6 changed-line mutants, configuration audit delta and cleanup evidence.
- **Acceptance criteria:** Exact 422/code plus own unchanged awaiting-review job settles once; 409/changed/unreadable/transport/5xx stop. Unknown terminal failed codes retain raw mapping. Every post-debit infrastructure stop has a receipt and resume skips it. Genuine watchdog labels survive, with secondary refusal evidence. Near misses exercise dispatch.
- **Constraints and security cautions:** Canonical interpreter read-only; two CPU workers; no GPU, network, installs, commits/pushes, credentials, `runs/` access or PM state-document edits.
- **What must not be repeated:** Do not infer a 422 cause from the catch-all, admit 409s, re-dispatch/refund a debit, or rebind old runs.

### Configuration impact

None. Existing `WP8Settings` schemas/profiles, model/provider/path/device/resource/concurrency/inference/retry/deadline/lifecycle settings stay unchanged. This delta changes harness settlement and presentation of existing wire states. The review admission pair (422, `candidate_review_invalid`), receipt reason, hashed `operator_output` observation fields and report count are protocol-bound. Same-job/state/ETag checks and receipt-before-stop ordering are safety-bound. Existing row/artifact schemas suffice; no hidden default is introduced.

### Plan

1. Admit only the real API's 422/code pair and unchanged durable job; bind its proof to a review receipt, preserve teardown, and continue/skip on resume.
2. Restore raw terminal-failed mapping outside the unchanged editor allowlist; move final store/identity failures behind durable settlement, including recovery. Preserve genuine watchdog priority and attach secondary stored evidence.
3. Replace the synthetic contract assertion with real ASGI API tests; cover changed proof siblings, dispatch-landed transport ambiguity, two-run unknown-code settlement and generated near misses through the loop.
4. Run exact importer files and static gates, 3-6 focused copied-source mutants, self-review all classes/audit rows, then clean only owned scratch and append the completion evidence here.

### Completion report

**Work completed:** `wp8_live.py` implements F1/F2 and N1-N5; `wp8_report.py` admits and counts only the exact review-refusal reason. The two tracked test files cover the real API distinction, unchanged-job proof, phase continuation, one-time settlement, secondary watchdog evidence, landed transport ambiguity and generated near misses through dispatch. No service/API/coordinator implementation, schema, profile, dependency, evidence-scope definition or PM state document changes.

**Invariant:** An execute input-refusal label requires the row's own terminal stored job and exact membership in the unchanged four-code allowlist. Unknown terminal-failed codes retain their existing raw bounded reason mapping. A genuine watchdog trigger retains its watchdog reason. Review continuation requires exactly HTTP 422 `candidate_review_invalid`, a store re-read proving the same job ID, awaiting-candidate-review state and request ETag, and an unchanged second read after teardown. The receipt binds the code and proof through a hashed `operator_output` JSON artifact; it infers no coordinator cause. Conflicts, unknown wire codes, changed/unreadable jobs, 5xx and transport failures remain infrastructure stops.

**Durability:** Post-debit dispatch stops are latched until the execute receipt. Final store/identity and release-probe failures now follow that ordering too. Recovery tolerates unreadable/missing/foreign job evidence by writing a failed interrupted receipt; it never re-dispatches. Cleanup failure keeps its priority and copy prohibition. Artifact errors, vanished jobs, resource return failures, exits, escalation and genuine watchdog triggers retain their stop behavior after receipt. A persistence failure itself cannot promise a written receipt; no storage bypass is added.

### Tracked delta test table and sibling sweeps

| Class / triage | Sibling sweep and result | Tracked tests (`tests/unit/`) |
|---|---|---|
| Wire-contract assumption (F1/N4) | Inspected real `candidate-review` exception hierarchy and dispatcher/coordinator; compared `plan-review`, `cancel` and `reviewed-authorizations` route exceptions. Only candidate review's 422/code pair has authorized row admission. 409 remains infrastructure. Removed empty placeholder; no specific 422 cause claimed. | `test_real_candidate_review_api_distinguishes_refusal_from_conflict`: real FastAPI ASGI route, dispatcher and coordinator method; coordinator 422 settles, stale ETag 409 stops, coordinator 422 after job change stops |
| Durable proof identity/state/version (F1) | Own job, missing, sibling identity, changed state, changed ETag, unreadable store and change after teardown; all unproven forms stop. Success preserves job and skips a second POST. | `test_review_422_requires_unchanged_durable_proof`; real API test; `test_review_refusal_continues_to_next_row` |
| Non-settling post-debit failure (F2/N1) | Swept dispatch raises, final store read/identity, teardown, resource probes, artifact copy, late watchdog/exit/escalation and recovery. Unknown terminal failure is row-level; all remaining explicit stop sites remain infrastructure, with post-debit receipts preceding propagation. | `test_unknown_terminal_code_keeps_inconsistent_telemetry_stop`; `test_api_refusal_requires_own_durable_terminal_evidence`; `test_debit_recovery_settles_store_failure_and_unknown_code_once`; `test_post_debit_probe_stop_writes_receipt_before_raise`; existing teardown/artifact/watchdog tests |
| Watchdog/refusal precedence (N3) | Distinguishes false terminal-finalization inconsistency from a trigger already observed while running, cancel probe and unacknowledged escalation. Genuine trigger wins; stored refusal is secondary hashed evidence; refusal latch still forbids calibration. | `test_real_watchdog_retains_label_and_secondary_refusal`; existing four-code/telemetry/baseline table and open-job/watchdog regressions |
| Transport ambiguity (N2) | Both dispatch-not-started and dispatch-landed/reply-lost are bounded cancel-and-stop; durable reason is ambiguous dispatch, terminal cancellation is separately evidenced, resume skips. HTTP 409/503 remain dispatch refusal stops. | `test_transport_ambiguous_dispatch_that_landed_cancels_receipts_and_skips`; `test_a_debited_dispatch_that_did_not_start_is_a_failed_generation` |
| Near-miss admission (N5) | Strategy mixes arbitrary text with every code's upper/capitalized variants, prefix only, added suffix, Cyrillic confusable and leading/trailing whitespace. All terminal classifiers and the real dispatch loop are exercised. A 28-case tracked table guarantees each form, independently of random sampling. | `test_outside_allowlist_never_classifies_as_editor_input_refusal`; `test_near_miss_codes_take_dispatch_finalization` |
| Presentation/old schema | Exact refusal reason counts as processed, renders its service code, counts no pipeline/visual acceptance and reloads a sealed synthetic run. Unknown reason cannot close accounting. | `test_review_refusal_renders_counts_and_reloads`; existing editor-refusal and historical-report tests |

### Configuration audit delta

No user-controlled value changes; all existing `WP8Settings` configuration and profiles retain their validators and importer coverage. No model/provider/artifact/path/device/topology/dtype/RAM/VRAM/worker/concurrency/batch/geometry/steps/guidance/strength/seed/retry/deadline/cache/temp/output/lifecycle default is added. Literal classes below cover every added runtime value; no `defect` literal is retained.

| Operational value or behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `REVIEW_REFUSAL_RESPONSES`: status 422 | none: existing API protocol | exact status/code pair | unchanged | real API distinction and unknown-response tests | protocol-bound |
| `candidate_review_invalid` | none: existing API code | exact pair; never cause inference | unchanged | real API, changed/unreadable proof and unknown code tests | protocol-bound |
| `review_refused:candidate_review_invalid` | none: receipt protocol | existing bounded reason schema; exact report membership | unchanged row/report schema | review receipt/skip and render/count/reload tests | protocol-bound |
| Same job ID, awaiting-review state and request ETag; second post-teardown read | none: evidence invariant | all checks mandatory; failed reads stop | unchanged | six proof variants; real 422 changed-job test | safety-bound |
| Unknown failed reason / forged harness-prefix collision | none: durable protocol | legacy bounded reason mapper; stored harness label is not service proof | unchanged | unsupported two-run regression; generated classifier/dispatch property | protocol-bound |
| Receipt before propagation, missing/foreign/unreadable recovery, cleanup priority | none: debit invariant | no refund/re-dispatch; failed receipt preserves consumed call | unchanged | store/release/recovery/cleanup tests | safety-bound |
| Watchdog-first row reason and refusal calibration latch | none: existing watchdog invariant | observed trigger retained; refusal cannot calibrate | unchanged | genuine watchdog plus secondary code; existing baseline table | safety-bound |
| `observation-<code>.json`, `operator_output`, JSON media type | none: artifact protocol | existing contained immutable hashed ArtifactRef | unchanged artifact schema | review proof and watchdog observation tests | protocol-bound |
| Observation fields `job_id`, `state`, `etag`, `stored_reason_code`, `service_code` | none: evidence protocol | copied from validated stored job and admitted response; digest-bound to row | unchanged | exact review proof equality; secondary refusal test | protocol-bound |
| Report key `review_refused` / label `candidate review refused` | none: presentation protocol | failed outcome plus exact reason; no acceptance credit | unchanged | sealed report count/render/reload test | protocol-bound |
| New fixture variants, fake context values and tiny arrays/numbers | none: labelled test data | tests only; no live/provider inference | none | tracked delta table | test-only |

### Final explicit stop-site inventory

Each line below is an explicit `InfrastructureStopError` raise or a latched stop re-raise in final `wp8_live.py`. The exact expressions are retained in `.tmp/r3wp8/a2-inventory.json`. The deleted unknown-code stop is row-level for terminal failed jobs with ordinary bounded stored codes. The review POST's exact 422 admission is row-level only with the proof above; every remaining exception remains infrastructure.

| Function | Final line(s) | Classification / ordering |
|---|---|---|
| `_status` | 485 | infrastructure (keep); execute caller latches post-debit errors |
| `_single` | 517 | infrastructure (keep); artifact multiplicity |
| `_copy_artifact` | 533, 537, 542, 544 | infrastructure (keep); execute/recovery copy failures settle failed receipt |
| `_settle_unit` | 610, 617, 623, 627 | infrastructure (keep); planning, no generation debit |
| `_revalidate_bundle` | 648, 652 | infrastructure (keep); planning evidence |
| `_record_unit_plan` | 666 | infrastructure (keep); planning evidence |
| `run_plan_phase` | 783, 830 | infrastructure (keep); budget/release, no generation debit |
| `run_fork_phase` | 981, 988 | infrastructure (keep); budget/operator, no generation debit |
| `run_support_preview_phase` | 1084, 1096 | infrastructure (keep); pre-debit release/operator |
| `_dispatch_and_watch` | 1342, 1365, 1428, 1432 | infrastructure (keep); first two pre-debit; latter two latched until execute receipt |
| `_candidate_copies` | 1536 | infrastructure (keep); execute/recovery caller writes artifact-failure receipt |
| `_execute_row` | 1892, 1916, 1953, 1958, 1960, 2007, 2071, 2073, 2075, 2077, 2079, 2081, 2083 | infrastructure (keep); through 1960 no debit; 2007 cleanup receipt first; all late stops follow execute receipt |
| `_settle_candidate_review` | 2251, 2261, 2265, 2269, 2277, 2282, 2284, 2290 | infrastructure (keep); generation already has execute receipt, ambiguous review stays open |
| `run_candidate_review_phase` | 2356, 2366, 2383, 2390, 2394, 2399, 2406 | infrastructure (keep); existing execute receipt retained; failed proof never invents a settled review |

### Self-review and lessons for the PM

Checked all triaged findings, same-job/state/ETag identity, receipt/debit/phase-resume behavior, exact allowlist and near misses, genuine watchdog precedence, calibration gates, cancel/teardown/resource release, source import origins, artifact hashing, report accounting and old schema loading, configuration rows and every stop site. Self-review preserved the historical `None` reason on a failed job and made secondary watchdog `service_code` name the actual stored code; both final lines have focused passing checks. No external library API was added to production; real ASGI tests exercise local HTTPX 0.28.1/FastAPI 0.141.1 factories with no listener or network.

Development evidence is retained separately from acceptance: `.tmp/r3wp8/a2-delta.log` had 32 fixture failures / 19 passes; `.tmp/r3wp8/a2-delta-fixed.log` had 3 fixture failures / 48 passes. Missing fake profile identity and the real API runtime type check caused the first failures; the composed-runtime fixture's expected project-local parent caused the remaining three. Corrected before the 484-pass importer run. Initial formatting exposed fixture `F811` comment placement, fixed before final static checks. This repeats attempt 1's fixture-assumption class: inspect the helper's ownership and required constructor fields first, and use the fixture's actual project root; do not count setup failures as semantic evidence. Per intermediate-attempt policy, PM owns any later `LESSONS_LEARNED.md` update.

Initial full mypy found two local optional-type inference errors (`release` and review `reason`), retained in `.tmp/r3wp8/a2-mypy.log`. Explicit local annotations fixed both without behavioral changes; final full mypy passed in `.tmp/r3wp8/a2-mypy-final.log`.

### Checks and actual commands

Every invocation used `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src` (copied `src` for mutants), TEMP/TMP and Ruff/mypy/Hypothesis/Hugging Face/Torch/XDG/pip cache environment roots under `<worktree>/.tmp/r3wp8/a2-scratch/`. OMP/MKL thread limits were 1. The probe verified canonical Python 3.12.10 and pip paths, disabled user site/bytecode and the worktree import origin. No install occurred.

| Check | Result | Evidence / class |
|---|---|---|
| Canonical interpreter/pip, user-site and source origin | passed | environment probe; unit |
| Seven exact importer files, two workers | 484 passed, no skips, 336.42 s | `.tmp/r3wp8/a2-importers.log`; unit / mock_contract |
| Final legacy-null/secondary-code delta | 16 passed, no skips, 19.94 s | `.tmp/r3wp8/a2-final-delta.log`; unit / mock_contract |
| Ruff check on `src tests scripts` | passed | `.tmp/r3wp8/a2-ruff-check.log`; static |
| Ruff format check on `src tests scripts` | passed, 442 files | `.tmp/r3wp8/a2-ruff-format.log`; static |
| flake8 on `src tests` | passed | `.tmp/r3wp8/a2-flake8.log`; static |
| Full mypy | passed, 172 source files | `.tmp/r3wp8/a2-mypy-final.log`; static |
| Unmutated copied-source control | 7 passed, 16.17 s | `.tmp/r3wp8/a2-control.log`; unit / mock_contract |
| Six targeted changed-line mutants | 6/6 killed; origin passed in all runs | `.tmp/r3wp8/a2-mutants.json` and individual logs below; unit / mock_contract |
| `git diff --check` | passed | scoped final inspection |

The 484-pass run preceded only the final null-reason/secondary-service-code changes (covered by the 16-pass delta), a three-case null/raw legacy mapping test (in that delta), and runtime-neutral local type annotations (covered by final mypy). No broader re-run was needed under the bounded-check rule.

```text
<canonical-python> -m pytest tests/unit/test_support_preview_wp8.py tests/unit/test_wp8_dependencies.py tests/unit/test_wp8_live.py tests/unit/test_wp8_live_process.py tests/unit/test_wp8_grounding.py tests/unit/test_wp8_review_classes.py tests/unit/test_wp8_report.py -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/r3wp8/a2-scratch/pytest-importers --tb=short
<canonical-python> -m pytest tests/unit/test_wp8_live.py tests/unit/test_wp8_report.py -k 'failed_job_preserves or unknown_terminal_code or outside_allowlist or real_watchdog_retains or real_candidate_review_api or review_refusal_renders or debit_recovery_settles' -n 2 -p no:cacheprovider --no-cov --basetemp=.tmp/r3wp8/a2-scratch/pytest-final --tb=short
<canonical-python> -m ruff check src tests scripts
<canonical-python> -m ruff format --check src tests scripts
<canonical-python> -m flake8 src tests
<canonical-python> -m mypy
```

### Hash-scoped changes

The WP8 implementation closure covers all `src`. Only `wp8_live.py` and `wp8_report.py` runtime members changed; no hash-scope/closure declaration changed. Old frozen runs must not be resumed or rebound to this branch. Final source/test hashes and all explicit stop expressions are recorded in `.tmp/r3wp8/a2-inventory.json`.

| File | Final SHA-256 |
|---|---|
| `src/image_correction/wp8_live.py` | `0403c92d477fb623ad020d0037dfc16e9ff34938c05bd3e46943f2e42ddca3ab` |
| `src/image_correction/wp8_report.py` | `f8b4695e3fb0957140e1dfbbd6614dfb51d7bc45408294ad1be98c34e9673d65` |
| `tests/unit/test_wp8_live.py` | `1d9bbac969cec79870c0f0b726636ace9703a1325a0cfd3d8d2e7396bbb732bc` |
| `tests/unit/test_wp8_report.py` | `135ddb829e2e566f7225a3b4dfacf9a7cd7bd84d00943c4c53f87baee60530c5` |

### Targeted mutants (final changed lines only)

Unmutated copied-source control: **7 passed in 16.17 s**. All **6/6 mutants killed**, with a passing copied `image_correction`/`wp8_live`/`wp8_report` origin test in every run. Each used a fresh package copy, canonical interpreter, `-o pythonpath=<copy>/src`, exactly its focused test and the origin check, `-n 2 -p no:cacheprovider --no-cov`, and an owned basetemp. No tracked source was mutated. Commands, node IDs and mutations are in `.tmp/r3wp8/a2-mutants.json`; runner output is `.tmp/r3wp8/a2-mutation-run.log`. Only actual assertion/expected-stop failures receive kill credit; logs were inspected individually.

| ID | Changed-line mutation | Killing test / observed failure | Report |
|---|---|---|---|
| M1 | Admit review HTTP 422/409 regardless of code | unknown-protocol `[422]` expected stop did not raise | `.tmp/r3wp8/a2-M1-wire-pair.log` |
| M2 | Remove request-ETag check from durable proof | proof `[etag]` expected stop did not raise | `.tmp/r3wp8/a2-M2-review-etag.log` |
| M3 | Restore pre-receipt stop for an unknown terminal failed code | unsupported completed-telemetry two-run test stopped instead of settling | `.tmp/r3wp8/a2-M3-unknown-failed.log` |
| M4 | Stored refusal overrides a genuine watchdog trigger | row reason became editor refusal instead of watchdog | `.tmp/r3wp8/a2-M4-watchdog-priority.log` |
| M5 | Raise immediately on the final post-debit store read failure | latest receipt remained `plan`, expected `execute` | `.tmp/r3wp8/a2-M5-store-receipt.log` |
| M6 | Remove exact review-refusal reason from report terminal accounting | sealed row no longer processed | `.tmp/r3wp8/a2-M6-report-accounting.log` |

The control evidence is `.tmp/r3wp8/a2-control.log`. Prior-attempt and reviewer mutants whose targets did not change were not replayed (decision 110).

### not_run and remaining limits

- Full suite, other non-importer test files, Linux execution, GPU/CPU/cloud live inference, live listeners/services, network/provider calls, quality review and performance: **not_run**, prohibited or outside this bounded Windows CPU assignment.
- Existing `runs/` evidence, real credentials, installations, dependency changes, commits and pushes: **not_run**. No main-run evidence was read, rewritten or rebound.
- Independent re-review, PM integration and delivery: **not_run**, pending PM. This is implementer self-review plus unit/mock_contract evidence.
- The recorded live C06 409 remains unexplained by a coordinator 422 refusal. Establish its actual cause in a separate authorized live investigation; this attempt does not relabel historical evidence.
- A 422 catch-all is not proof of a specific integrity refusal. The receipt states only its service code and unchanged-job proof.
- Old frozen runs cannot be resumed under this changed all-`src` implementation closure. This work is for the R3 integration after R2 seals.
- A failure of receipt persistence itself cannot be turned into durable success. No overwrite, rebinding or evidence repair is implemented.

### Handoff (four labels)

- **Current status:** REVIEWING; scoped implementation, self-review, checks and mutation gates passed. PM owns independent acceptance and delivery.
- **What was already done:** Entire F1/F2/N1-N5 triage addressed, sibling sweeps and row-by-row configuration audit delta recorded; 484 importer passes, 16 final-delta passes, 7 control passes and six mutation kills, plus all static checks. Final hashes are in `a2-inventory.json`.
- **What the next agent must do:** Review only this attempt's delta against the authoritative triage and cited final hashes/reports; PM then handles acceptance, shared docs/state and integration. Keep the historical C06 cause and live qualification separate.
- **What must not be repeated:** Do not admit generic 409, infer a 422 cause, recalibrate/refund/re-dispatch a refused row, rebind or resume an old frozen run, inspect credentials, touch active main evidence, broaden tests or replay unchanged mutants.

### Cleanup and final Git state

Removed owned `a2-scratch` (pytest basetemps, all seven copied-source control/mutant trees, redirected TEMP/TMP and tool caches), helper scripts, uncited development-format/inventory logs and the surviving test-owned grounding fixture root. Absolute containment and every descendant's no-link/no-junction status were verified before deletion; the serialized inventory remains in `.tmp/r3wp8/a2-cleanup.json`. Reclaimed **220,435,880 bytes**, **1,399 files** and **46 directories**. `.tmp/r3wp8` now has no scratch subdirectory; only small report files remain. Prior-attempt reports were preserved.

Retained **21 attempt-2 reports / 136,716 bytes**, including the raw cleanup transcript `.tmp/r3wp8/a2-cleanup.log`. The JSON's post-cleanup report list is authoritative; the raw transcript records the inventory before deletion.

The fixture root `.tmp/tests/ea5e2a9fdbfc-e278a26d` remains because attempt-2 ownership is unproven. It was not opened or deleted; the shared `.tmp/tests` parent remains. No canonical environment, model, credential, `runs/` evidence, ledger or active task tree was deleted. All check sessions completed; no agent-owned subprocess remains running. No system-wide absence claim is made.

Final source/test hashes match `a2-inventory.json`. Branch remains `r3-wp8-resid-20261006`, HEAD **043eea0**, with exactly five intended modified paths: the two runtime modules, two tracked tests and this brief. No commit or push. `git diff --check` passes; the scoped diff for `AGENTS.md`, `CLAUDE.md`, `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `tasks/IMPLEMENTATION_PLAN.md` is empty.

## PM acceptance (2026-10-06)

- **Accepted at `76a9f4e`.** Round 2 of the Sonnet 5.5 review found one P2 (R1): a blanket failed-state branch bypassed the contract map for rejected and timed-out codes. The PM applied the reviewer's minimal fix plus a table test: 246 passed; ruff, format, flake8 and mypy clean. The reviewer verified that delta as READY: the five-code table matches the pre-change mapping, and the two-run `unsupported` probe settles once and then skips.
- **Residuals (non-blocking, fail-closed):**
  - N6: a transient store read failure at the final execute read settles a permanent failed receipt.
  - N7: a stop raised in the dispatch loop overrides a candidate that was awaiting review.
  - N8: the "real API" test wraps the real coordinator method over a namespace store.
  
  None of these can produce a false accept, and each writes a receipt.
- **Merge:** in the R3 batch after the R2 push. The WP8 implementation hash covers all of `src`, so never resume a frozen R2 run from this code.
