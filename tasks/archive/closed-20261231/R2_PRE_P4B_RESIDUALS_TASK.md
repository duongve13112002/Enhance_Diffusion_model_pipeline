> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 pre-P4b residual fixes (user decision 116, 2026-10-02)

## Task brief

- **Task name:** R2 pre-P4b residuals: review route binding and narrow exception handling.
- **Responsible role:** Developer.
- **Host, model and tier:** Codex CLI, GPT-6.1 Sol (`gpt-6.1-sol`), tier 2 attempt 1. Difficulty medium, with evidence-binding risk. Effort high. Reviews: a fresh GPT-6.1 Sol and a fresh Opus 5.5. Skills: `config-audit`, `handoff-report`.
- **Why now:** both files are in served-evidence hash scopes. The user chose to fix them before P4b, so the GPU requalification runs once on final code.
- **Objective and required behaviour:**
  1. **Review route binding** (Opus D6 Attempt 2 note 1, `candidate_coordinator.py` `review_candidate`, about lines 675-683). Today ACCEPT looks up the route in the live configuration by `job.candidate_index`.
     - If an operator lowers `max_edit_rounds` while a job is paused, ACCEPT raises `IndexError`.
     - If the operator switches the route from `deterministic_composite` to `native_only`, the durable integrity guard is skipped.
     - Required: decide whether the candidate is a composite from its persisted record (its stored composite provenance or recorded preservation strategy), never from the live configuration. A stored composite candidate always needs `_has_durable_composite_integrity` before ACCEPT.
     - If the live route for that ordinal is missing or no longer matches the persisted candidate's service and strategy, ACCEPT refuses with a fixed `CandidateCoordinatorError` code and moves nothing; REJECT stays possible.
     - Add tracked regressions for both config-change cases.
  2. **Narrow exception handling.**
     - `candidate_coordinator.py:566` catches `AttributeError` in the composite persistence-failure branch.
     - `correction_production.py:565` catches `AttributeError` beside `TypeError`, `ValueError` and `QwenPromptError`.
     - Remove `AttributeError` where it only hides programming errors. Keep it only where a documented, tested input shape genuinely raises it, and say why in a comment.
     - Test that programming errors propagate out of coordinator, production and budget gate code to the durable runtime, rather than becoming composite evidence or budget refusals. The durable runtime retains its designed generic settlement (`needs_review / candidate_outcome_ambiguous` or `failed / candidate_coordination_failed`) so a job never hangs.
- **Unchanged:** native routes, the D6 automatic gate, the empty-mask pause, the persistence-failure settlement to `needs_review`, every refusal code that exists today, and `configs/`.
- **Out of scope:** new modules, configuration keys, profiles, live runs.
- **Acceptance criteria:** the regressions fail on the base code and pass after the fix; the focused D6, coordinator, runtime, production and hash-scope tests pass; 3-6 targeted mutants are killed.

## Configuration impact (before runtime edits)

None. No setting, default or profile changes. The new refusal is a fixed protocol code (protocol-bound). `max_edit_rounds` and `correction.preservation.*` are only read, as today; this task adds failure tests for changing them while a job is paused.

## Attempt 1

### Task brief and Configuration impact

Implementer: Codex CLI, assigned GPT-6.1 Sol (`gpt-6.1-sol`), high effort,
tier 2 attempt 1. Branch `codex/resid-20261002`, base `4c19808`
(`4c198087c3059810c95c86cf3ad5b2d9fa02bf27`). Work remains uncommitted.
Read the checked-in `config-audit` and `handoff-report` skills before runtime edits;
no host preload or independent review is claimed. Used the agent task template
in `.tmp/resid/task-brief.md`, completing Configuration impact before runtime edits.
Detailed plan: `IMPLEMENTATION_PLAN.md`, residual Attempt 1 section.

**Configuration impact: None.** Model/provider/format, endpoints/paths, devices,
resources/concurrency/batching, inference/geometry, retry/deadline, directory and
lifecycle settings/defaults/profiles are unchanged. Existing
`CorrectionCandidatePolicySettings`, `CorrectionPreservationSettings` and the
runtime coordinator mappings remain authoritative. Live `max_edit_rounds` and
route service/strategy are read only. No `configs/` edit or new runtime module.
New refusal/diagnostic strings are protocol-bound; integrity/equality/absence
checks are safety-bound. All test rasters, counters, paths and limits are test-only.

### Completion report

**Work completed:** `candidate_coordinator.py` reads the stored final report at
ACCEPT, checks its record SHA-256 and job identity, validates the recorded strategy,
and identifies composites from stored strategy or composite provenance. The D6
shared integrity guard runs before live route matching. A missing ordinal, changed
service or changed strategy raises fixed `candidate_review_route_mismatch` with
no transition, ETag change or record change. Invalid report/composite evidence
retains `composite_evidence_unbound`; REJECT remains available.

Removed `AttributeError` from the composite persistence and production Qwen budget
input-error handlers. Tests inject the exact programming exception and assert that
it propagates. Existing D6 missing-provenance/raw-report tests initially failed
because they had relied on caught None dereferences. Explicit persistence input
validation now raises `ValueError` for those absent evidence fields, preserving
terminal NEEDS_REVIEW without absorbing unrelated programming exceptions. Route
cleanup and admission release occur before/after the propagated exception; the
direct coordinator call leaves the durable job running for recovery. Its production
caller retains the designed generic durable settlement; Attempt 1 did not test that
caller and did not yet narrow the production/gate pre-review catch-all handlers.

Added 20 tracked cases in the two existing test files. They cover both requested
config changes, changed service, unchanged-route restart, strategy-only and
provenance-only composite identity, both persistence sites, programming versus
three supported Qwen input errors, and seven report-binding/shape failures.
Updated `docs/editors.md` and `implementation-notes.md` once. D6 automatic quality,
legacy measurement identity, empty-mask pause, native unchanged-configuration
acceptance, mixed-strategy rules and real persistence-failure settlement are retained.

**Result and evidence:** REVIEWING; author CPU/unit/mock-contract checks complete.
The final selected population has **548 passing tracked cases and 21 expected
artifact-dependent skips**, assembled from the initial 13-file run and subsequent
changed-file evidence below. This is neither live inference nor release acceptance.

### Commands and results

Every Python command used the read-only canonical interpreter
`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
Environment: `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1`,
`PYTHONDONTWRITEBYTECODE=1`, TMP/TEMP/TMPDIR under `.tmp/resid/os-temp`,
Ruff cache under `.tmp/resid/ruff-cache`. Environment/pip/application origins
asserted; versions: Pydantic 2.13.5, pytest 9.1.1, mypy 2.3.1, Ruff 0.16.7,
Flake8 7.3.0. One pytest process at a time, never `-n`.

Arguments below follow that interpreter; all reports are under `.tmp/resid/`.
The task-owned wrappers/copied trees were deleted after checks. Exact copied
commands and replacements remain in `mutants.json` and base result JSON reports.

| Command / arguments | Actual result | Report |
|---|---|---|
| Environment assertions: sys.prefix/executable/pip in canonical venv, user site disabled, coordinator/production below worktree/src | passed | environment.log |
| `rg -l 'review_candidate\|_run_admitted\|_persist_candidate\|_qwen_route_budget_fits\|CANDIDATE_REVIEW_ROUTE_MISMATCH\|max_edit_rounds' tests/` | 10 files discovered and run; no cross-file omission | test-symbol-files.txt |
| Copied base source, origin assertion, first four new regression functions | 9 expected failures, 5 passes (origin + unchanged-route + 3 input-error controls), 9.11s | base-regressions.log, base-result.json |
| Copied base source, report-binding regression, origin assertion | 6 expected failures, 1 origin pass, 7.01s | base-report.log, base-report-result.json |
| Copied base source, new strategy_type report case only, origin assertion | 1 expected failure, 1 origin pass, 6.05s | base-type.log, base-type-result.json |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/resid/pytest-focused-20261002 tests/unit/test_candidate_coordinator.py tests/unit/test_config_r1_edges.py tests/unit/test_correction_runtime.py tests/unit/test_correction_jobs_api.py tests/unit/test_private_flux_evaluation.py tests/unit/test_qwen21_routes.py tests/unit/test_qwen_prompt_preflight.py tests/unit/test_qwen_prompt_mutations.py tests/unit/test_r1_local_routes.py tests/unit/test_correction_production.py tests/unit/test_deterministic_composite.py tests/unit/test_composite_pipeline.py tests/unit/test_evidence_hash_scopes.py -q` | 539 passed, 21 skipped, 2 D6 missing-field failures; 130.38s. Both failures corrected by explicit missing-evidence validation | focused.log |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/resid/pytest-coordinator-final-20261002 tests/unit/test_candidate_coordinator.py -q` | 155 passed after D6 validation fix, 37.06s | coordinator-final.log |
| Copied candidate baseline, all then-current new regressions and origin assertion | 20 passed (19 tracked + origin), 10.09s, before strategy_type addition | candidate-baseline.log, mutants.json |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/resid/pytest-coordinator-candidate-20261002 tests/unit/test_candidate_coordinator.py -q` | final 162 passed, 36.94s; includes raw-regex/type-narrowing changes and 7 new report cases | coordinator-candidate.log |
| `-m pytest -p no:cacheprovider --basetemp=.tmp/resid/pytest-hash-byte-delta-20261002 tests/unit/test_evidence_hash_scopes.py -k digest_changes -q` | 2 passed, 51 deselected, 18.81s; final runtime bytes. Unchanged import-closure/manifest tests reuse the initial passing file | hash-byte-delta.log |
| `-m flake8 src tests` | final exit 0 | flake8-candidate.log |
| `-m ruff check src tests scripts` | final passed | ruff-check-candidate.log |
| `-m ruff format --check src tests scripts` | final 383 files formatted | ruff-format-candidate.log |
| `-m mypy --platform win32 --cache-dir .tmp/resid/mypy-win32` | final no issues, 154 source files | mypy-win32-final.log |
| `-m mypy --platform linux --cache-dir .tmp/resid/mypy-linux` | no issues, 154 source files; static platform check only | mypy-linux.log |
| Scoped `git diff --check`, protected tracked paths, source/test/doc untracked query | passed; configs/runs/AGENTS/CLAUDE unchanged, no new runtime module or extra candidate file | self-review |

An initial PowerShell wrapper invocation misbound `-p` to PipelineVariable; no pytest
started. Switched to explicit CheckArgs arrays. Initial Ruff found 3 non-raw regex
literals; corrected and reran lint/format/Flake8 after test-byte changes. Initial
win32 mypy found nullable enum input; added explicit string validation and its
base-failing tracked case, then reran win32 and ran Linux once. Historical failures
are retained in ruff-check.log/mypy-win32.log, not presented as final passes.
No whole focused-suite replay: subsequent runs target changed coordinator behavior
and the final source-byte digests. No failed acceptance check remains.

### Configuration audit

No changed operational setting, default or profile. The rows audit changed safety
and protocol behavior, using existing validated settings and failure/override tests.

| Operational value or behavior | Validated configuration path / source of truth | Validation | Example/profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| No operational setting/default change | Existing config.py correction/service/provider/path/resource/inference/lifecycle schemas and runtime mappings | Existing validators unchanged | All existing profiles unchanged | Discovered config_r1_edges, qwen21_routes, r1_local_routes and runtime files run | configurable, unchanged values |
| Final report equals candidate-record hash | CandidateAttemptRecord.result_sha256/result_artifact_id; existing artifact store | read_artifact validates stored bytes; SHA-256 compared to candidate record | Existing profiles unchanged; no user override | test_review_accept_requires_bound_persisted_report[hash], [missing]; existing corrupted composite report tests | safety-bound hash equality; protocol-bound SHA-256/report field names |
| Report root, job and strategy are valid persisted identity | Existing final report job_id/preservation_strategy and PreservationStrategyName | JSON dict, same job, explicit string and enum validation; missing/bad evidence refuses | Existing profiles unchanged | report[job], [root], [json], [strategy], [strategy_type] | safety-bound identity/type/absence; protocol-bound schema names, enum and fixed diagnostics |
| Composite integrity cannot depend on live strategy | Stored strategy or stored composite, existing D6 reason/integrity helper | Either persisted indicator requires durable integrity before route matching | Existing composite routes; no profile edit | test_review_accept_identifies_composite_from_persisted_evidence[both/strategy_only/provenance_only]; existing human integrity and legacy quality tests | safety-bound evidence obligation; protocol-bound composite_evidence_unbound |
| Current ordinal must exist before ACCEPT | correction.candidate_policy.max_edit_rounds -> CandidateCoordinatorSettings.max_edit_rounds | Bounds checked before tuple indexing; existing positive-int validation retained | Existing profiles; test reduces 2 to 1 | test_review_accept_binds_persisted_route_after_configuration_change[max_edit_rounds]; REJECT/state/ETag assertions | configurable existing round limit; safety-bound bounds; protocol-bound candidate_review_route_mismatch |
| Live service must match persisted candidate | Existing ordered_service_ids / CandidateRoute.service_id / CandidateAttemptRecord.service_id | Exact equality before transition | Existing profiles; fixture switches later to replacement | same test[service], [unchanged] | safety-bound equality; protocol-bound refusal |
| Live strategy must match stored strategy | Existing correction.preservation.<service>.strategy -> CandidateRoute | Exact enum identity before transition | Existing profiles; test switches deterministic_composite to native_only | same test[strategy], [unchanged] | configurable existing strategy; safety-bound equality; protocol-bound refusal |
| Missing composite provenance/raw technical evidence retains D6 settlement | Existing CompositeOutcome and automatic persistence settlement | Explicit None rejection with ValueError before artifact writes | Existing profiles unchanged | test_automatic_composite_missing_or_mismatched_evidence_pauses[composite_provenance_missing/raw_technical_missing]; existing store-failure tests | safety-bound absence; protocol-bound diagnostic and composite_evidence_unbound |
| Persistence programming AttributeError propagates | Existing persistence exception contract; no user option | Only store/ValueError/TypeError/OSError input failures settle | Existing profiles unchanged | test_composite_persistence_programming_error_propagates[record/composite_artifact]; exact exception identity, cleanup/admission assertions | safety-bound programming/input distinction; protocol-bound exception contract |
| Qwen budget programming AttributeError propagates | Existing _qwen_route_budget_fits contract and configured budget | TypeError/ValueError/QwenPromptError still refuse | Existing profiles/budgets unchanged | test_qwen_budget_programming_error_propagates_but_input_errors_refuse[programming/type/value/prompt] | safety-bound programming/input distinction; protocol-bound exception contract |

None means absent evidence, never permission or measured success. No ignored setting,
hidden material default, unclassified runtime literal or untested audit row remains.

### Targeted mutants

Six mutants, one at a time, on the task-owned copied src/tests tree only. Each command
uses the canonical interpreter, copied CWD, `-p no:cacheprovider`, explicit
`-o pythonpath=<copy>/src`, a unique `.tmp/resid/pytest-<id>` basetemp and only the
target regression plus `test_resid_import_origin`. Origin asserts both coordinator
and production below copy/src. Baseline passed. Exact command arrays and literal
replacements are preserved in `mutants.json`; detailed failure logs remain beside it.

| Mutant | Changed-line target and focused test | Result |
|---|---|---|
| route-bounds | Disable ordinal bounds; config-change[max_edit_rounds] | killed: 1 intended IndexError failure, 1 origin pass |
| route-service | Disable stored/live service equality; config-change[service] | killed: 1 intended refusal assertion failure, 1 origin pass |
| route-strategy | Disable stored/live strategy equality; config-change[strategy] | killed: 1 intended refusal assertion failure, 1 origin pass |
| persisted-composite-identity | Disable both stored composite indicators; persisted identity cases | killed: 3 intended integrity-refusal failures, 1 origin pass |
| persistence-attribute-error | Restore removed broad AttributeError catch; persistence programming[record] | killed: 1 intended propagation failure, 1 origin pass |
| qwen-attribute-error | Restore removed broad AttributeError catch; Qwen programming case | killed: 1 intended propagation failure, 1 origin pass |

No setup/import failure is counted as a kill. Later raw-regex and enum string-narrowing
changes leave every mutant target unchanged; these six runs are not repeated.
The string guard also makes the existing enum constructor's malformed-input failure
explicit for mypy; final report tests cover it. Earlier D6/Qwen mutants and whole
runners are not_run, unchanged targets. The discovered tracked Qwen mutation file
was invoked once and skipped because its required processor artifact is absent.

### Single-pass self-review

| Dimension | Evidence and conclusion |
|---|---|
| Correctness / acceptance criteria | Both requested defects reproduced on copied base and fixed; changed service and matching restart covered; all 16 negative new cases fail on base; 4 positive controls retained |
| Edge / failure / replay / resume | Later ordinal under reduced limit, switched service/strategy, both stored composite indicators independently, 7 report failures, intact legacy composite human acceptance, REJECT after every refusal and exact unchanged job/ETag/records |
| Evidence binding | Stored bytes/record hash/job/strategy checked before live routes; shared durable artifact helper unchanged; D6 final checks/measurement identity/raw evidence preserved; no editor-preservation or live claim |
| Security / authorization / secrets | Same-job candidate checks and existing authorization logic retained; fixed refusals omit supplied data; synthetic fixtures only; no real credential inspection, network call or historical evidence edit |
| Configuration / literals | No key/default/profile change; complete audit above; all new literals are protocol/safety-bound or test-only; max_edit_rounds and strategy failure overrides exercised |
| Lifecycle / concurrency / cleanup | Existing route cleanup precedes persistence; admission finally releases on programming errors; no new resources/servers; serial pytest and mutants; all started processes exited; owned cleanup succeeded |
| Platform / dependencies / APIs | Canonical isolated environment and copied import origins asserted; existing stdlib/store APIs only; win32 and linux mypy pass; Linux execution remains not_run |
| Tests / scope / mutation | All 10 grep-discovered files plus D6 primitive/pipeline/hash scopes invoked; 548 tracked cases with passing evidence, 21 declared skips; 6 valid focused kills; no full suite, new runtime module, profile/runs edit or broad status |
| Docs / handoff / publication | Editor docs and implementation notes updated once; task/plan/status/report/manifest complete; independent fresh Sol/Opus review pending; branch/HEAD unchanged and work uncommitted |

**Important changes and reasons:** integrity runs before route matching so corrupt
composite artifacts still receive the existing D6 refusal even when an operator also
changed the route. Explicit missing-field validation avoids weakening D6 while
narrowing exceptions. New report checks are necessary to trust the persisted
strategy rather than treat unreadable/invalid evidence as native. No external
library/provider API was added. No recurring runtime mistake needed a new lesson;
the D6 input/exception distinction and command failures are recorded here.

### not_run and Handoff

**not_run:** full suite (forbidden); old D6/other whole mutant runners and unchanged
mutant replays; installs/network/GPU/provider/cloud calls; Linux runtime/CI; live
quality/performance/P4b qualification; independent fresh Sol/Opus reviews; commit/push.
Qwen processor-dependent cases: 21 skipped, artifact absent in this worktree; no
download, canonical model copy or qualification inference from synthetic evidence.

- **Current status:** REVIEWING; implementer CPU/source candidate complete and uncommitted.
- **What was already done:** scoped fixes, base proofs, all required checks, 6 mutants,
  self-review, audit, documentation, `.tmp/resid/candidate-manifest.json` and
  `.tmp/resid-final.md`; owned scratch cleanup complete.
- **What the next agent must do:** verify base/manifest hashes, perform fresh Sol 6.1
  and Opus 5.5 independent review of this delta, then PM integrates and separately
  authorizes P4b/served-evidence requalification. Do not certify skipped artifact tests.
- **What must not be repeated:** D6/mixed-strategy decisions, old reviewer probes,
  unchanged passing checks/mutants, full suite in this worktree, provider/GPU calls,
  secret inspection, stale evidence rebinding, implementer publication.

### Cleanup outcome

Containment-checked native PowerShell deletion succeeded for **498 owned paths**:
copied source/tests, all unique basetemps, win32/Linux mypy and Ruff caches, redirected
OS temp, helper scripts and task-created `.tmp/tests/<id>` fixtures. Reclaimed
**420,797,612 bytes (401.30 MiB)**; **0 paths could not be deleted**. Metadata inventory
and exact targets: `.tmp/resid/cleanup.json`. The initial inventory needed an absent
preexisting-directory-list check; corrected before deletion. No private directory
or reparse target was traversed for size inventory. Small cited logs/JSON reports and
handoffs remain; no development server/worker was started. No automatic approval
rejection occurred. No models, canonical venv, runs evidence or ledger was deleted.

## Attempt 2

### Task brief and Configuration impact

Implementer: Codex CLI, assigned `gpt-6.1-sol`, high effort, tier 2 attempt 2;
medium difficulty with evidence-binding risk. Same branch `codex/resid-20261002`,
HEAD/base `4c198087c3059810c95c86cf3ad5b2d9fa02bf27`; uncommitted. Both complete
reviews/probe steps and section 13 lean delivery read. Checked-in config-audit and
handoff-report used as checklists; no delegation or independent review claimed.
The copied agent template and completed pre-edit Configuration impact are retained
in `.tmp/resid2/task-brief.md`; detailed plan is in IMPLEMENTATION_PLAN.md.

**Configuration impact / audit delta: None.** No operational model/family/variant/
format/task, provider/endpoint/path, device/GPU/dtype, RAM/VRAM, worker/concurrency/
batch, geometry/steps/guidance/strength/seed/quality, retry/deadline, cache/temp/output
or lifecycle value/default/profile changes. Existing config.py schemas and runtime
mappings remain authoritative; configs are unchanged. Report interpretation,
exception classification and redacted logging are safety/protocol behavior only.

### Completion report and fix-by-fix table

| PM item | Change and reason | Tracked evidence / outcome |
|---|---|---|
| Opus F1, P3 | Missing preservation_strategy infers native_only only with null composite; a present non-string still refuses. Hash/job binding and every persisted composite integrity obligation retained. | test_review_accept_legacy_strategy_requires_null_composite[native/provenance/composite]: native completes without composite guard; provenance/composite refuse without job/ETag change and still allow REJECT. Existing strategy_type control passes. |
| Sol F2, PM P3 | Production pre_review_check and RequirementAuditCoordinator.run catch TypeError, ValueError and FluxPromptTokenizerError only. QwenPromptError is a ValueError subclass. Unexpected AttributeError/RuntimeError propagate rather than becoming a budget refusal. | test_production_pre_review_budget_preserves_programming_error: real captured production callback, counter/asset boundaries, 12 cases; test_pre_review_budget_input_errors_refuse_and_programming_errors_propagate: real gate, 6 cases. Expected TypeError/ValueError/Qwen/FLUX controls retain refusal. |
| Sol F1, rejected as defect | Preserve the designed runtime catch-all and all settlement/cancellation transitions. It previously had no exception log; add one ERROR event candidate_coordination_exception with only extra.exception_class, no exception text/traceback/stack/job/path payload. Correct task/docs to describe propagation to generic durable recovery. | test_persistence_programming_error_reaches_generic_runtime_recovery converts the Sol runtime probe to the PM-approved NEEDS_REVIEW/candidate_outcome_ambiguous result, no candidate record, exact cleanup and zero admission/routes/domain leases. It asserts one AttributeError-only event without exception text or job ID. Existing queued/running/cancelled settlement controls pass. |
| Opus notes 1/2 | docs/editors.md states both coordinator refusals map over HTTP to 422 candidate_review_invalid, and missing/corrupt native reports fail closed with composite_evidence_unbound. Contradictory implementation-notes/task wording corrected. | Existing jobs API and report-failure tests run; refusal codes unchanged. |

**Result:** implementation complete for the triaged list; REVIEWING for delta QA.
Focused acceptance is **not all green**: one unchanged CLI environment test fails.
No live inference, provider, quality, performance, release or P4b acceptance claim.

### Actual commands and evidence

All Python commands used the read-only canonical
`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
PYTHONPATH selected worktree/src (copy/src for mutants), PYTHONNOUSERSITE=1,
PYTHONDONTWRITEBYTECODE=1; TMP/TEMP/TMPDIR=.tmp/resid2/os-temp; Ruff/mypy caches
under resid2. Canonical interpreter/prefix/pip, disabled user-site and all four
application import origins asserted. Versions: pytest 9.1.1, Pydantic 2.13.5,
Flake8 7.3.0, Ruff 0.16.7, mypy 2.3.1. No installs, network, providers or GPU.
One pytest process at a time, no -n; no regression-suite replay.

| Command (arguments after canonical interpreter unless noted) | Result / label | Report under .tmp/resid2 |
|---|---|---|
| Environment assertions | pass / environment | environment.log |
| rg -l 'review_candidate\|pre_review_check\|RequirementAuditCoordinator\|run_candidates\|correction_production_from_settings' tests/; logging event/field grep | 11 Python files plus non-executable R1_TEST_REPORT.md; runtime logging symbols add no further file | test-symbol-files.txt |
| -m ruff format (four changed src and four changed unit files) | 3 reformatted, 5 unchanged, before tests/static checks | format-edits.log |
| -m pytest -p no:cacheprovider --basetemp=.tmp/resid2/pytest-focused-20261002 tests/unit/test_candidate_coordinator.py tests/unit/test_correction_gate.py tests/unit/test_correction_jobs_api.py tests/unit/test_correction_production.py tests/unit/test_correction_review_operator.py tests/unit/test_correction_runtime.py tests/unit/test_openai_images_correction_route.py tests/unit/test_openai_images_production_and_geometry.py tests/unit/test_qwen_prompt_mutations.py tests/unit/test_qwen_prompt_preflight.py tests/unit/test_wp12_service_boundary.py tests/unit/test_evidence_hash_scopes.py -q | **463 passed, 21 skipped, 1 failed**, 148.06s; unit/mock_contract/replay; one Starlette deprecation warning | focused.log |
| -m flake8 src tests | exit 0, no diagnostics | flake8.log |
| -m ruff check src tests scripts | pass | ruff-check.log |
| -m ruff format --check src tests scripts | 383 files formatted | ruff-format.log |
| -m mypy --platform win32 --cache-dir .tmp/resid2/mypy-win32 | pass, 154 source files | mypy-win32.log |
| -m mypy --platform linux --cache-dir .tmp/resid2/mypy-linux | pass, 154 source files; static only | mypy-linux.log |
| Exact unchanged CLI _require_project_environment with worktree ProjectPaths | .venv absent; ProjectPathError reproduced without registration/provider work | env-blocker.log |
| Copied baseline: -m pytest -p no:cacheprovider -o pythonpath=<copy>/src --basetemp=<copy>/.tmp/pytest-copied-baseline (4 new test functions plus origin) -q; PYTHONPATH=<copy>/src | **23 passed**, 6.95s (22 new tracked cases + origin) | copied-baseline.log, mutants.json |
| Scoped git diff --check, protected-path diff, source/test/doc/task untracked query | pass; no configs/runs/rules tracked delta, no new module/untracked candidate file | final integrity checks |

**Unchanged failure:**
`test_correction_review_operator.py::test_operator_review_registers_only_current_exact_evidence`
expects CLI return 0, receives 2. `_correction_review_register` calls
`_require_project_environment` before registration; that unchanged guard requires
`<worktree>/.venv`, which does not exist, while this task mandates canonical venv
reuse. Direct guard execution confirms ProjectPathError. No bypass, copied venv,
installation, test weakening or replay. PM must reconcile this test/environment.

**Constraint deviation:** the grep-discovered operator test was run without first
checking its artifact paths. It wrote a synthetic source and scripted audit response
under `runs/operator-tests/771501ac1117-cccbe5fa/`; its decision JSON was removed by
its teardown. This was avoidable and violates the no-runs-edits boundary despite
being test-only. The two remaining files (1188 bytes) are listed by metadata only in
`runs-fixture-inventory.json`; no contents were inspected or hashed, and no further
runs edits/deletion were made. Other protected tracked paths remain unchanged.
Prevention for PM acceptance: inspect fixture output paths before expanding a
symbol-discovered test run under a protected-directory constraint; use an approved
test-owned project root or report dependent cases not_run before they execute.

### Configuration audit delta

| Operational value or behavior | Configuration path / source of truth | Validation | Example/profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| No operational setting/default/profile delta | Existing config.py CorrectionCandidatePolicySettings, CorrectionPreservationSettings and runtime mappings | Existing validators unchanged | Existing profiles unchanged | Existing route/settings override and failure cases in coordinator/runtime/production files pass | configurable, unchanged |
| Legacy strategy inference only for missing key plus null composite | Persisted final report preservation_strategy/composite; PreservationStrategyName | Existing SHA/job/type/enum checks; provenance/invalid strategy fail closed | No new profile or user override | legacy_strategy[native/provenance/composite]; existing bound_report[strategy_type] | protocol-bound field/enum names; safety-bound absent/null checks |
| Expected budget input failures retain refusal; unexpected failures propagate | Existing Qwen/FLUX prompt contracts and pre_review_check callback | TypeError/ValueError (QwenPromptError subclass)/FluxPromptTokenizerError only | Existing budgets/profiles unchanged | production callback[counter/assets] and gate cases for programming/unexpected/type/value/Qwen/FLUX | safety-bound exception boundary; protocol-bound existing refusal codes |
| Generic runtime recovery emits class-only event | Existing run_candidates D6 recovery contract; Python logging | Exactly one event; no exc_info, stack_info, exception text, job or supplied paths | No logging setting/default added | persistence_programming_error_reaches_generic_runtime_recovery; existing state-appropriate recovery controls | protocol-bound event/exception_class field; safety-bound redaction/class selection |

All raster/counter/ID/error-text/geometry/budget literals in new fixtures are test-only.
No unclassified runtime literal, hidden material default, ignored setting or missing
operational override remains. Existing Attempt 1 audit remains applicable.

### Targeted mutants and superseded probes

Five changed-line mutants ran sequentially on one disposable copied tree, with both
PYTHONPATH=<copy>/src and `-o pythonpath=<copy>/src`, explicit unique basetemps,
no cacheprovider and an origin assertion for all four changed runtime modules in
every run. Each used only its focused target test plus origin. Exact argument arrays,
replacements and original hashes are in mutants.json; all runs exit 1 with exactly
one intended regression failure and one origin pass. No setup/import failure is a kill.

| Mutant | Target test | Outcome |
|---|---|---|
| legacy-disabled: remove native strategy inference | legacy_strategy[native] | killed; CandidateCoordinatorError |
| legacy-null-guard: infer native despite composite provenance | legacy_strategy[provenance] | killed; forbidden composite-integrity path reached |
| production-catch-all: restore Exception caller catch | production_pre_review[programming-counter] | killed; DID NOT RAISE |
| gate-catch-all: restore Exception gate catch | pre_review_budget[programming] | killed; DID NOT RAISE |
| log-message-leak: use str(error) instead of its class | persistence_programming_runtime_recovery | killed; redacted class assertion |

Old Opus legacy probe and both Sol production/runtime probes: **not_run, superseded**
by the tracked cases above (runtime expected outcome corrected by PM triage).
Attempt 1/D6/reviewer mutants: **not_run, unchanged targets**; no broad replay.
Full suite, Linux execution/CI, processor-dependent Qwen live work, P4b/GPU/cloud/
provider/quality/performance, installs/network, secret inspection, commit/push:
**not_run, outside authorization or prerequisites absent**.

### Single-pass self-review and cleanup

Correctness/edge/failure: all PM items mapped to tracked tests; present invalid
strategy and composite provenance fail closed; REJECT remains possible. Evidence:
report/hash/job binding, D6 automatic gate, measured quality rules and persistence
settlement unchanged. Security: only fixed diagnostics plus exception class;
synthetic/dummy data, no real secrets/providers. Configuration: every delta literal
classified above, no profiles changed. Lifecycle/concurrency: real runtime test
confirms cleanup/admission/domain release; all started processes exited, no server
or worker started. Portability/dependencies: existing Python logging/stdlib APIs,
canonical isolated imports, both static platforms pass. Documentation and Git:
contradictory claims corrected, scoped diff whitespace/protected-path checks pass,
no publication. Limits: focused CLI failure and runs-fixture deviation explicitly
reported; no independent review or live/evidence qualification claimed.

Containment-checked native PowerShell cleanup succeeded: **319 owned .tmp targets,
397165404 logical bytes reclaimed (~378.77 MiB), 0 undeleted .tmp paths**. Inventory
does not follow reparse targets or inspect private directory contents. Copy, unique
basetemps, redirected temp, caches, helper scripts and newly created project_tmp
trees removed; pre-existing review/test trees retained. Exact inventory/result:
cleanup-targets.json and cleanup-result.json. The two runs files listed above remain
under the explicit no-runs-edits restriction; PM owns any later cleanup decision.
Small cited reports, task brief, manifest and handoff retained. No approval rejection.

### Handoff

- **Current status:** REVIEWING; triaged implementation complete, scoped acceptance has one unchanged environment failure and the documented test-path deviation.
- **What was already done:** four runtime fixes/behaviors, 22 tracked regressions, 463 focused passes/21 skips, five mutants, passing static checks, audit/self-review and owned .tmp cleanup. Chained manifest: .tmp/resid2/candidate-manifest.json; short handoff: .tmp/resid2-final.md.
- **What the next agent must do:** verify chained manifest; review only Attempt 2 delta; PM reconciles CLI environment and runs-fixture boundary, then owns integration and separately authorized P4b qualification on final bytes. No historical evidence rebinding.
- **What must not be repeated:** old probes, unchanged mutants/passed checks/full suite here, runtime catch-all semantic changes, secret/provider/GPU/network/install work, runs edits or implementer publication.

## PM fix after the Attempt 2 delta review (2026-10-02)

The reviews disagreed. The fresh Sol 6.1 review was READY with no findings. The fresh Opus 5.5 review was FAIL, with one P2 regression and one wording P3. The PM checked both Opus findings against the code and confirmed them.

- **OPUS2-F1 (P2, reproduced): fixed by the PM directly** (a one-line catch plus a tracked regression, so economical delegation applies). `correction_production.py`'s pre-review closure catches `CorrectionRuntimeError` again. That error is how `load_request_assets` refuses one route's inputs: a cloud route the policy disallows, an unusable reference bundle, or a binding deadline. The closure therefore tries the next route, or returns `qwen_prompt_budget_unsupported`. Programming errors (`AttributeError`, plain `RuntimeError`) still propagate.
- **Tracked regressions** in `tests/unit/test_correction_production.py`:
  - the pre-review harness is extracted into `_pre_review_budget_check`;
  - a `refused` case is added at the counter and assets sites;
  - new test `test_production_pre_review_skips_route_whose_inputs_the_runtime_refuses`: cloud then local returns `True`; cloud only returns the budget code.
  - The Opus probe is superseded (`not_run`).
- **Results.** Focused tests: 20 passed. Ruff, format, flake8 and mypy are clean on the changed files. Mutant: restoring the Attempt 2 narrowed catch on a copied tree (import origin asserted) failed 4 of 16 tests, so it was killed.
- **OPUS2-W1 (P3, wording): fixed by the PM** in `docs/editors.md` and `implementation-notes.md`. A planning pre-review programming error settles as `needs_review / planning_outcome_ambiguous` through the generic planning recovery, which writes no class log; the candidate-path recovery is the one that logs.
- **Configuration audit delta: None.** No operational value, profile or dependency changed. The only retained literal is the exception tuple, classified as protocol-bound (the documented refusal types of the loader and helpers).
- **Review.** A P2 fix needs two fresh reviewers. They are folded into the final integration review: a fresh Sol 6.1 and a fresh Opus 5.5, scoped to this delta plus the PM's operator-test hygiene fix on main.