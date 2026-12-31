> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 GEN-CORRECT, attempt 1 (turn 2: PM rulings applied)

Developer (`sonnet-gencorrect`, Sonnet 5.5, effort high), 2026-10-10, branch `r3-gen-correct-20261010`, base INT `1a247c26`. Risk: high (evidence binding, architecture, job lifecycle). User words Q-3: "Có nha nhưng tui cần chạy thử alone trước ra ảnh như thế nào và sau khi thêm edititing nó có ok ko nha (có option chọn nha)". Decision 227(c): `correct_when` default `not_passed`; committed profiles keep the pipeline off.

## Handoff (final, attempt 1, turn 2)

- **Current status:** implementation complete with the four PM rulings applied; CPU-verified with labelled doubles; the turn-2 changes are unstaged (the PM stages and commits); turn-1 work is still staged. Open: `not_run` items and the residuals below.
- **What was already done:** config `generation_pipeline.correction` (+ dev example, off); correction side (`FrozenBundleInput`, `PriorGenerationMaterial`, `submit_in_process`, reserved id namespace, fail-closed restart); generation side (`correcting` state, `GenerationCorrector` Protocol, `_correct`, dual output in `job_document`); adapter `generation_correction.py` and `generation_entry._corrector`; turn 2: a verified correction pass completes the job (`_terminal_for_verdict` extended, `deliverable` record), restart during `correcting` ends `failed`, the correction output nests in the generation job directory, the adapter proves a pass from the correction job's own disposition record.
- **What the next agent must do:** review both turns (PM routing: high risk, two reviewers); GEN-RESUME (resume a `correcting` job; today recovery ends it `failed`); a real-service generate-then-correct run on the user's server (`not_run`); serving the corrected image bytes to a client from the generation API (today the record names `correction_job_id` and the digest; bytes live in the correction store).
- **What must not be repeated:** the pre-mortem read, the correction-pipeline mapping, the mutant lists below (all killed).

## PM rulings applied in turn 2

| # | Ruling | Implementation | Evidence |
|---|---|---|---|
| 1 | A corrected full automatic pass completes the product request; any other outcome keeps the generation terminal | `_terminal_for_verdict` is still the only writer of `completed`; it now reads an optional `_CorrectionClaim` (built only from an echo-bound, verified, uncapped pass) and `_correction_pass_is_bound` re-checks source bytes, ledger, bundle id and digest, result digest format and empty caps. A job that `failed` its own checks is never rescued. `result.passed` is the job-level pass, `result.generation_passed` keeps the generation verdict; `deliverable` names the image and digest (`kind` `correction` or `generation`); `pass_proof` carries the correction ids. One terminal write. | stage tests: completes with deliverable, the 12-case "never completes" table, `pol02` both ways; Hypothesis property (600 examples) |
| 2 | Restart during `correcting` follows the interrupt policy | recovery ends `failed` / `correction_interrupted`, result and candidate kept, generation status untouched; no resume | `test_a_job_interrupted_during_correction_ends_failed_and_keeps_the_candidate` |
| 3 | One-shot `generation-run` keeps its explicit refusal | `correction_not_wired` surfaces as a `GenerationRunError`; residual: the 8 GB e2e must use the service path | `test_a_profile_that_needs_the_correction_service_fails_closed_with_its_code` |
| 4 | Correction output nests in the generation job's artifact tree | `output_dir = <store.artifact_root>/<job id>/correction`; `after_generation` requires `store.artifact_root` to be a safe directory below `runs` (validated at load); purge isolation proven | `test_the_nested_correction_output_is_untouched_by_the_generation_purge`; config tests |

How a pass is proven: the adapter (`_verified_pass`) accepts `completed` only with the correction job's own `automatic_disposition` record (schema, this job id, automatic review mode, gate `automatic_pass`, outcome `passed_automated_checks`, terminal `completed`, no defect reasons, no mandatory violation, unverifiable check or failed preservation, delivered digest equal to one of the job's stored final images) and no cap reason in its planning evidence. A bare `completed` state (a human review can reach it) is `passed: false`.

## Facts found (code inspection, this worktree)

- Generation terminal state is immutable (trigger `generation_jobs_terminal_immutable`), so correction results must be written BEFORE the terminal write: new non-terminal state `correcting` between `verifying`/`awaiting_selection` and the terminal (store enum, `NON_TERMINAL_ORDER`, `legal_transition`, allowlist trigger is `CREATE TRIGGER IF NOT EXISTS`, so an existing file keeps the old allowlist: recreate the allowlist trigger in `_initialize`).
- The only writer of `completed` is `_terminal_for_verdict`; `_conclude` (generation_pipeline.py) is where the selected verdict becomes a terminal. Correction hooks in `_conclude`: compute the decision, then (policy allows) run correction, then `_finalize` with the SAME generation decision plus `correction` in the record. Turn 1 kept the generation verdict's terminal; turn 2 (PM ruling 1) lets `_terminal_for_verdict` take a bound correction pass into account (see the rulings table).
- `CorrectionGateInvocation.__post_init__` refuses an audit with a trusted ledger; `RequirementAuditCoordinator.run` always calls `self._planner.plan`; `AutoReferenceStage.run` calls `self._retrieve` unless explicit references.
- The dispatcher is a local inside `create_correction_jobs_app`; `ProductionAppContext` has no dispatcher. A restart re-runs `_planning_factory` for QUEUED jobs (recover), so a prior ledger kept only in memory would be lost: a job submitted with a prior must fail closed after restart (never re-plan or re-retrieve).
- A correction job needs a `CorrectionRequest` (policy, `provider_profile_id`, `output_dir` under `runs/`, `upstream_metadata`): these come from `generation_pipeline.correction` settings (new), `allow_cloud` from the generation submission.

## Design

1. `config.py`: `GenerationCorrectionSettings` (`mode`, `correct_when`, `timeout_seconds`, `provider_profile_id`, policy subset) under `generation_pipeline.correction`; `after_generation` needs `provider_profile_id`; unknown literal fails at load.
2. Correction side (no generation import): `CorrectionGateInvocation.prior` (`PriorGenerationMaterial`: trusted ledger, pre-frozen bundle bytes plus blobs); coordinator skips `planner.plan` when present; `AutoReferenceStage.run(..., frozen=...)` verifies binding and expiry, never calls `retrieve`; `DurableCorrectionDispatcher.submit_in_process`.
3. Generation side: `GenerationCorrector` Protocol in `generation_pipeline.py`; adapter in a new module outside the scopes, wired in `generation_entry.py`.
4. Store: `correcting` state; recovery of a `correcting` job ends it `failed` / `correction_interrupted` (interrupt policy, ruling 2).

## Research evidence

| Source (version) | Raw/summary | Finding | Class |
|---|---|---|---|
| `tasks/R3_GEN_CORRECT_PREMORTEM_GEMINI.md` (24 rows) | summary | Attack classes BIND/EXP/SPY/NEG/LIFE/UNI/PLAT/POL; coverage table below | PM-supplied catalogue |
| `generation_jobs.py` triggers (this tree) | code inspection | `CREATE TRIGGER IF NOT EXISTS` leaves an older file's allowlist; terminal rows immutable; hence `correcting` plus a trigger refresh | inspection, tested |
| `correction_jobs_api.py`, `correction_gate.py`, `auto_reference_stage.py` (this tree) | code inspection | planner runs in `RequirementAuditCoordinator.run`; retrieval in `AutoReferenceStage._retrieve`; a restart re-runs the planning factory | inspection, tested |
| `contracts.GeneratedImageRegistryMetadata` and pydantic `JsonValue` (venv) | experiment | a nested mapping in `upstream_metadata` fails re-validation once frozen; flat `generator_<key>` entries are used | experiment (e2e failure, fixed) |
| YAML 1.1 (PyYAML in venv) | experiment | bare `off` loads as `False`; `dev.yaml` quotes it | experiment |
| User Q-3, decision 227(c) | requirement | run alone first, with an option to choose; default `not_passed` | user/PM requirement |

## Configuration audit

All eight values live in `generation_pipeline.correction` (`config.py` `GenerationCorrectionSettings`; every field must be declared when the block exists; example in `configs/dev.yaml`; committed profiles keep it off). Override and failure tests: `test_generation_correction_config.py` (non-default for each, missing, invalid, profile needed, service block needed, dump changes), `test_generation_correction_adapter.py::test_the_request_binds_...` (policy from settings reaches the request), `test_generation_correction_stage.py` (mode, `correct_when`, `timeout_seconds` behaviour).

| Value | Config path / location | Validation | Literal class |
|---|---|---|---|
| mode | `generation_pipeline.correction.mode` | `off` or `after_generation`; unknown fails at load | configurable |
| correct_when | `...correct_when` | `not_passed` or `always` | configurable |
| timeout | `...timeout_seconds` | 1..86400, separate from the job deadline | configurable |
| provider profile | `...provider_profile_id` | RegistryId pattern; required for `after_generation` | configurable |
| preservation | `...preservation_mode` | `semantic` or `pixel_exact` | configurable |
| edit rounds | `...max_edit_rounds` | 0..100 | configurable |
| reference images | `...max_reference_images` | 0..64 | configurable |
| extra VLM calls | `...max_extra_vlm_calls` | 0..100 | configurable |
| correction service block | existing `correction` | `after_generation` refused without it | configurable (existing) |
| heavy-stage slots | existing `admission.max_concurrent_heavy_stages` | wraps the correction stage | configurable (existing) |
| `IN_PROCESS_JOB_ID` and the `-correction` id suffix | `correction_jobs_api.py` | reserved namespace; HTTP `submit` refuses it | protocol-bound |
| `_POLL_SECONDS` 0.25 | `generation_correction.py` | bounded by `timeout_seconds` | protocol-bound |
| codes `frozen_bundle_expired`, `frozen_bundle_absent`; cap `bundle_expired` | `auto_reference_evidence.py` | closed vocabulary | protocol-bound |
| `"0"*64` request digest for an absent bundle | `generation_correction.py` | placeholder never matches a real bundle | protocol-bound |
| `allow_global_edit`, `allow_pose_change`, `allow_partial_result` = False, `enhanced_prompt=None` | adapter request | edit permissions stay closed; the original prompt is the contract | safety-bound |
| `correction` leaf of the output directory (`_OUTPUT_LEAF`) | `generation_correction.py` | `<store.artifact_root>/<job id>/correction`; `generation_correction_output_root` validates the root at load (below `runs`, safe segments) | protocol-bound |
| `store.artifact_root` as the output root | existing `generation_pipeline.store.artifact_root` | `after_generation` needs it below `runs` (load-time refusal, override and refusal tests); no new setting | configurable (existing) |
| reason code `corrected_checks_passed`, `correction_interrupted`, `correction_pass_unverified` | `generation_pipeline.py`, `generation_jobs.py` | closed reason vocabulary | protocol-bound |
| disposition field names and values (`automatic_pass`, `passed_automated_checks`, schema) | `generation_correction._verified_pass` | the correction side's own record schema (`automatic_review.AUTOMATIC_DISPOSITION_SCHEMA`) | protocol-bound |

Turn 2 adds no setting (rulings 1-3 are behaviour; ruling 4 reuses `store.artifact_root`, so the sibling-directory literal is gone). No `defect` and no unclassified literal. No hidden default: an absent block means off and is left out of the dump, so existing profile hashes are unchanged (only the dev pin moved, because dev now declares the block).

## Pre-mortem coverage (ATK rows)

| Row | Pinned by |
|---|---|
| BIND-01 swapped bundle id/digest | `test_auto_reference_frozen_bundle.py` swapped/foreign cases; adapter `..._foreign_or_incomplete_frozen_bundle...`; stage `test_bind_a_corrector_that_echoes_other_digests...` and the Hypothesis four-digest property |
| BIND-02 foreign job/principal | frozen-bundle tests (job, principal, ledger, keyword); adapter `other_job`, `other_ledger`, `other_bundle_id` |
| BIND-03 ledger vs prompt | `test_correction_gate_prior.py` (prompt mismatch, untrusted, enhanced prompt never matches); `PriorGenerationMaterial` digest tests |
| BIND-04 candidate bytes | stage `test_bind04_tampered_bytes_or_ledger...`; adapter `test_bind04_bytes_that_do_not_match...` |
| EXP-01 expiry | frozen-bundle expiry tests (past, exclusive boundary); adapter e2e `test_exp01_...` (text-only, `bundle_expired` cap, not passed, no retrieval) |
| EXP-02 naive clock | `test_a_naive_clock_fails_closed_instead_of_raising` |
| SPY-01/02/03 no retrieve, planner or download | adapter e2e `test_spy01_spy02_spy03_...` (planner calls 0, client factory 0, service requests 0, same bundle and ledger digests on both sides); gate-prior e2e; zero-call asserts in the frozen-bundle tests |
| NEG-01/02 negation, counts | not separately testable here: the same ledger object is handed over unchanged (`test_the_handoff_binds_...`; gate test asserts identity); the semantics belong to the auditor and its existing suites |
| LIFE-01 cancel keeps generation | stage `test_life01_...`; adapter `test_life01_cancelling_the_wait...`, `test_release_cancels...` |
| LIFE-02 failure, timeout, lease | stage `test_life02_...`, `test_a_correction_timeout...`, `test_a_service_closing...` (release always runs) |
| LIFE-03 purge (hook point 5) | stage `test_life03_generation_artifacts_survive_the_correction`; `test_the_nested_correction_output_is_untouched_by_the_generation_purge` (the generation purge unlinks recorded candidate files only; the nested `correction/` output stays) |
| UNI-01 Vietnamese | stage `test_uni01_...`; frozen-bundle `test_a_prompt_digest_is_over_the_exact_utf8_bytes` |
| UNI-02 bidi, zero-width | not applicable: prompt and ledger bytes travel unchanged (digest-bound, never normalized); no new text parser |
| PLAT-01 backslash paths | adapter request test (forward-slash `output_dir`); entry wiring test (`runs\gen/./jobs` becomes the output root `runs/gen/jobs`; the request carries `runs/gen/jobs/<job id>/correction`) |
| PLAT-02 file lock | not applicable: candidate bytes are carried in memory, no file is re-read |
| POL-01/02/03 | stage `test_pol01_...`, `test_pol02_...`, `test_pol03_...`; config tests for unknown values |

## Tests and checks

Command shape (slot limiter, `-n 2`; env `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<wt>/src`, TEMP/TMP `<wt>/.tmp/gc`):
`<py> -B tools/agent-workflow/test_slot.py -- <py> -m pytest -o pythonpath=<wt>/src -p no:cacheprovider --basetemp=<wt>/.tmp/gc/bt -n 2 -q <files>`

- New files: `test_generation_correction_config.py`, `test_auto_reference_frozen_bundle.py`, `test_correction_gate_prior.py`, `test_correction_in_process_submit.py`, `test_generation_correction_stage.py` (with the Hypothesis property of the four-digest binding), `test_generation_correction_adapter.py`. Changed: `test_generation_run.py` (+1), `test_auto_reference_off_golden.py` (dev pin), `r3_depth_inventory.json` (+1 row).
- Delta run (scope test `test_evidence_hash_scopes.py` unchanged and passing, new files, `test_generation_run`, golden, config, json_depth, correction jobs api and production, gate, auto-reference stage, generation pipeline and jobs families): 1170 passed, 1 failed (`test_json_depth` inventory missing the adapter row; fixed, rerun 148 passed). The adapter e2e then ran after the metadata fix (15 passed).
- `ruff format --check` on the 20 changed Python files: `20 files already formatted`. `ruff check`: `All checks passed!`. `mypy` (project config, `src/image_correction`): `Success: no issues found in 250 source files`.
- Turn 2 delta (same command shape): scope test, config, frozen-bundle, gate-prior, in-process submit, stage, adapter, `test_generation_run`, golden, `test_config`, `test_json_depth` (two inventory rows for the adapter's bounded reads) and the generation pipeline/jobs families: 1037 passed, 1 failed (`test_json_depth` inventory row for `_verified_pass`; fixed, rerun 148 passed). Stage file 39 passed, adapter 30 passed, config 56+ passed.
- Turn 2 lint: `ruff format --check` on the 20 changed Python files `20 files already formatted`; `ruff check` `All checks passed!`; `mypy` `Success: no issues found in 250 source files`.
- Seen once under `-n 2`, passes alone, unrelated file: `test_generation_jobs_api.py::test_a_timed_out_submit_still_owns_its_job` (timing).

## Mutants

Copied allowlist tree (`src tests prompts configs contracts scripts tasks`) under `.tmp/gc/mut`, the six new test files, `-n 2`, `-x`, one mutant at a time, original restored after each.

| # | Mutation | Result (first failing test) |
|---|---|---|
| M1 | expiry boundary <= to < | KILLED (`test_the_expiry_boundary_is_exclusive`) |
| M2 | prior-ledger prompt check removed | KILLED (`test_a_ledger_for_another_prompt_is_refused_before_the_auditor`) |
| M3 | correct_when inverted | KILLED (`test_pol01_not_passed_skips_correction_for_a_passing_candidate`) |
| M4 | echo comparison disabled | KILLED (`test_bind_a_corrector_that_echoes_other_digests_is_not_trusted[source_sha256]`) |
| M5 | corrector.release skipped | KILLED (`test_life02_a_backend_failure_is_recorded_released_and_keeps_the_generation`) |
| M6 | reserved namespace refusal removed | KILLED (`test_the_http_submit_refuses_the_reserved_namespace`) |
| M7 | allowlist trigger not refreshed | KILLED (`test_a_store_made_by_an_older_build_gains_the_correcting_state`) |
| M8 | reserved job without prior re-plans | KILLED (`test_a_reserved_job_without_its_prior_fails_closed_after_a_restart`) |
| M9 | bundle_expired cap dropped | KILLED (`test_an_expired_frozen_bundle_is_text_only_capped_bundle_expired_and_not_retrieved`) |
| M10 | after_generation without profile accepted | KILLED (`test_after_generation_needs_a_provider_profile`) |
| M11 | adapter cancel does not cancel the job | KILLED (`test_life01_cancelling_the_wait_cancels_the_running_correction_job`) |

11 of 11 killed; 0 survived.

Turn 2 (new lines; stage, adapter and config test files, same copied tree, `-n 2`, `-x`):

| # | Mutation | Result (first failing test) |
|---|---|---|
| N1 | a failed generation can be rescued by a correction | KILLED (property) |
| N2 | a capped correction can pass | KILLED (property) |
| N3 | source digest not compared | KILLED (property) |
| N4 | bundle id not compared | KILLED (property, after raising it to 600 examples and one deliberate break per side) |
| N5 | ledger digest not compared | KILLED (property, same) |
| N6 | an unproven `completed` recorded as corrected | KILLED (`...never_completes[unverified...]`) |
| N7 | deliverable always `generation` | KILLED (`test_pol02_always_delivers_the_corrected_image_only_when_it_also_passes`) |
| N8 | restart during `correcting` ends `needs_review` | KILLED (`test_a_job_interrupted_during_correction_ends_failed...`) |
| N9 | a human-review completion counts as a pass | KILLED (`test_a_completed_state_alone_is_never_a_pass[human_review]`) |
| N10 | delivered digest not tied to a stored image | KILLED (`...[foreign_digest]`) |
| N11 | output location unchecked at load | KILLED (`test_after_generation_refuses_an_artifact_root...`) |
| N12 | correction output not nested | KILLED (`test_the_request_binds_the_candidate_the_policy_and_the_reserved_job_id`) |

First run: N1-N5 survived the original property (too few bound-claim examples); the strategy was rewritten (one deliberate break per side, 600 examples) and they were killed. 23 of 23 mutants killed in total. Scripts are under `.tmp/gc` (removed at cleanup).

## not_run

Live generate-then-correct against real services or a GPU; Windows+Ubuntu CI; the full suite (CI is canonical); reading back a real nested `output_dir` layout on a server (the nested path is validated by the request contract and the purge test only); multi-GPU and H200; GEN-RESUME of a `correcting` job; Gemini pipeline wiring and Claude generation escalation (out of scope).

## PM decisions

Turn-1 items 1, 2 and 4 were overruled by the PM and are implemented as above; item 3 was kept. Remaining for the PM: none new.

## Residuals

Priors live in memory only (a restart fails closed, by design). The one-shot `generation-run` cannot do generate-then-correct (use the service path). With `correct_when: always`, a restart during the stage fails a job whose generation candidate had passed (interrupt policy); the candidate and verdict stay in the record. The corrected image's bytes are not copied into the generation store: the record names the correction job and the digest, and a client fetches the bytes from the correction job. The correction stage uses the existing heavy-stage semaphore, so on the 8 GB profile a correction and a generation never overlap.

## Attempt 2 (both reviews, PM-deduplicated)

### Findings fixed, as bug classes

| Finding | Bug class and root cause | Fix | Sibling sweep (start paths and forms probed) |
|---|---|---|---|
| F1 blocking: correction task not owned | Lifecycle ownership: the task started inside `_conclude` was registered nowhere, so `cancel()` and `aclose()` could not reach it and a graceful stop took the generation verdict's terminal | `_concluding` registry covers the whole `_conclude` call; `aclose` cancels `_tasks`, every `run.correction_task` and the timers, awaits them, awaits every conclusion, then `corrector.aclose()`, then `stages.aclose()`; shutdown during `correcting` maps to `failed` / `correction_interrupted` (decision 253), the same terminal as a crash restart | Paths: automatic selection (`_run`), manual `select()`, selection timer. Other forms: stop before the stage starts (the stage is never entered, `correcting` never written), cancel before the stage starts (record `cancelled`, no call), job deadline (never reaches `_conclude`), restored waits (skip correction), dispatcher close (lifespan order: service first) |
| F2 blocking: stale reply on cancel | Caller cancel returned while the conclusion was still writing | `cancel()` awaits the job's concluding event, then reads the terminal row; the single writer still writes once | Same three paths x `correct_when` modes |
| F3 pin | Mutants R2, R3 survived | `outcome.state == "completed"` and the FAILED skip (`generation_not_deliverable`) pinned by tests incl. `review_pause_claims_a_pass` | Every non-completed adapter state; `handoff_material_unavailable` |
| F4 | Adapter digest fell back to the final report's digest | Only `delivered_candidate.candidate_sha256`, which must be a stored image; precise `unverified_reason` (`disposition_missing`, `disposition_unreadable`, `not_an_automatic_pass`, `delivered_digest_missing`, `delivered_digest_not_stored`, `capped`) recorded | All proof fields of the disposition; ranking `result_sha256` |
| F5 | An unreadable cap record was skipped | Counts as capped (`cap_record_unreadable`), fail closed | Missing, non-JSON and depth-guard failures on every cap record kind |
| F6 | Planning factory raised after the prior was stored | Prior popped on any start failure; `close()` clears all priors | Failure in factory, in start, in close |
| F7 | Orphan child correction after restart | `start()` calls `corrector.abandon(job_id)` for recovered `correction_interrupted` jobs; the adapter reads the actor from the child's own row, cancels, waits idle; the record keeps the `correction_job_id` link through recovery | Missing child, terminal child, abandon raising (logged by type, start continues) |
| F8 | Stale docs | `configs/README.md`, `TERMINAL_STATES` comment, `aclose` docstring, PLAT-01 row updated | grep for "nest", "correction_interrupted", "aclose" in docs |

### Rulings applied

- Chosen consistently: a graceful shutdown ends the job `failed` / `correction_interrupted` (not left `correcting`); the crash path maps to the same terminal in `_recover_one`.
- Configuration audit: no setting added or changed. New literals: `_CAP_RECORD_UNREADABLE` (`safety-bound`, fail-closed marker), reason codes `correction_interrupted`, `service_closing`, `cancelled_by_caller` and the unverified-reason codes (`protocol-bound`).

### Pre-mortem rows touched

LIFE-01 (cancel now reaches a correction started by any path and replies terminal), LIFE-02 (shutdown: cancel, drain, release, close; no correction survives `aclose`), LIFE-03 (unchanged; nested output still outside the purge), PLAT-01 (row text corrected), BIND/pass proof (no digest fallback), RESTART (orphan child stopped, link kept).

### Tests

- New `tests/unit/test_generation_correction_lifecycle.py` (33 cases): matrix {auto, manual, timer} x {shutdown, cancel, crash} x {`not_passed`/fail, `always`/fail, `always`/pass} checking the terminal mapping, link and result kept, no `pass_proof`/`deliverable`; shutdown asserts the double saw one cancel, the release and one close, and `_concluding`, `_runs`, `_tasks` are empty; cancel replies terminal; pre-stage shutdown (`correcting` never advanced) and cancel; restart abandons (incl. a failing `abandon`), no-op start.
- Extended: stage (`StubCorrector` gained `abandon`, `aclose`, `job_id_for`; graceful-stop expectation now `failed`), adapter (causes, unreadable cap, abandon, release waits idle, `aclose` drains, link id), in-process submit (prior released, `close()` drops priors, `wait_job_idle`).
- Regression (affected families, `-n 2`): 1212 passed, including `test_evidence_hash_scopes.py` (unchanged), `test_json_depth.py`, golden/config tests, `test_generation_run.py`, `test_correction_jobs_api.py`, pipeline/jobs families.
- `ruff format --check` (8 files already formatted), `ruff check` (all checks passed), `mypy` (no issues in 250 source files).

### Mutants (14, changed lines, copied tree, focused tests)

A1 aclose does not cancel the correction task; A2 aclose does not wait for conclusions; A3 aclose does not drain the corrector; A4 shutdown takes the generation terminal; A5 shutdown reported as caller cancel; A6 cancel replies before the conclusion; A7 restart abandons nothing; A8 unreadable cap record skipped; A9 report-digest fallback; A10 release does not wait idle; A11 prior kept after a failed start; A12 recovery drops the link; A13 stage starts after shutdown; A14 conclusion not registered. 14 of 14 killed. A13 first survived (`_run_correction` also handles shutdown); the pre-stage test now spies on `_advance` and asserts `correcting` is never entered, which kills it.

### not_run

Live generate-then-correct (real services, GPU); Windows+Ubuntu CI; the full suite (CI is canonical); a real server reading back the nested `output_dir`; GEN-RESUME interplay (separate task); Hypothesis `explore` profile (the matrix is parametrized, not a property).

### Handoff labels

- **Current status:** attempt 2 complete, unstaged in `r3-gen-correct2` (branch `r3-gen-correct-20261010`); ready for the PM to stage, commit and send to a delta-only re-review.
- **What was already done:** all F1-F8 fixes with tests, 14/14 mutants killed, affected regression green, ruff and mypy clean, docs and this section updated, `.tmp/gc` cleaned.
- **What the next agent must do:** re-review only the delta (lifecycle registry, `aclose` order, shutdown mapping, adapter `abandon`/`aclose`, dispatcher `wait_job_idle`); the PM integrates and reads CI once; GEN-RESUME must keep the `correction_interrupted` mapping and the `correction_job_id` link.
- **What must not be repeated:** do not re-add a report-digest fallback; do not let any path write a terminal other than through `_terminal_for_verdict` / the shutdown override in the one conclusion; do not start a correction outside `_conclude` (it must stay registered); do not rerun the full suite in the worktree.

## Attempt 3 (delta re-review: D1)

### Ruling fixed, as a bug class

| Finding | Bug class and root cause | Fix | Sibling sweep |
|---|---|---|---|
| D1 (P2, reproduced): cancel or graceful stop landing while the `correcting` row is written, before `run.correction_task` exists | Lifecycle ownership: a flag checked before an await was not re-checked after it, and `cancel()`/`aclose()` cancelled the owner task at an arbitrary await inside the single-writer conclusion (manual+cancel: correction still ran and the job `completed`; auto+cancel: terminal record left correction `running`; auto+stop: `failed`/`interrupted` instead of `correction_interrupted`) | A job registered in `_concluding` never has its owner task cancelled: `cancel()` sets `run.cancel`, cancels the correction task if it exists, and waits for the conclusion (then for the owner task to unwind); `aclose()` skips owner tasks of concluding jobs (flag, correction task, wait for conclusions). `_run_correction` checks `run.shutdown or run.cancel.is_set()` right after registering the task, so a flag set in the window cancels the task before the corrector is ever called | Await points between the pre-stage checks (`run.shutdown`, `run.cancel`) and the task registration: only the `_advance(CORRECTING)` write (the build of the handoff and the reads precede the checks; `ensure_future` and the registration are synchronous). Start paths: automatic, manual `select()`, selection timer (no owner task, never cancelled by either call). Other owner-cancel sources: the job deadline wraps stage calls and never reaches `_conclude`; restored waits skip correction. A flag set before the stage (reads, early returns such as `skipped`/`refused`) now lets the conclusion write the generation verdict's terminal instead of an owner-cancel mapping (the verdict is already decided; the cancel is recorded in `cancel_requested`) |

Configuration audit: no setting added or changed; no new literal.
Pre-mortem rows touched: LIFE-01 (cancel in the window), LIFE-02 (stop in the window: no corrector call, release runs, corrector closed).

### Tests

- `test_generation_correction_lifecycle.py` (51 cases): new `test_a_cancel_or_stop_in_the_window_before_the_correction_task_exists_takes_effect` over {auto, manual, timer} x {cancel, shutdown} x three `correct_when` modes (18). It parks the `correcting` write (deterministic window), asserts the request waits for the conclusion and never cancels the owner, the corrector is never called, the correction record is never `running` (cancel: `cancelled`, generation terminal, `cancel_requested`, runner task gone at the reply; stop: `failed`/`correction_interrupted`, no `pass_proof`/`deliverable`), and the registries are empty. Opus's four probes (manual and automatic x cancel and stop) are the (`always`, pass) and (`always`, fail) cells of this test; `.tmp/rv-claude-report/test_probe_review_claude_a2.py` is deleted.
- Regression (`-n 2`): all `test_generation*.py` plus `test_evidence_hash_scopes.py` (unchanged) 2527 passed; after the last test edit lifecycle, stage, hash-scopes and attempt3 files 214 passed.
- `ruff format --check` ("2 files already formatted"), `ruff check` ("All checks passed!"), `mypy` ("Success: no issues found in 250 source files").

### Mutants (6, copied allowlist tree, focused tests)

B1 aclose cancels a concluding owner task, B2 cancel takes the old owner-cancel branch, B3 stage re-checks shutdown only, B4 stage re-checks cancel only, B5 concluding cancel leaves the correction task: all KILLED. B6 cancel does not wait for the owner task: SURVIVED the first run; the added "runner task gone at the reply" assertion still does not kill it because the stage doubles' `release` returns instantly, so the owner has unwound by the time the waiter resumes (equivalent under the doubles; kept because a real stage release takes time and the old code also waited). 5 of 6 killed, 1 equivalent.

### not_run

Live generate-then-correct (services, GPU); Windows+Ubuntu CI; the full suite (CI is canonical); a real database write timing for the window (the window is widened by a parked double); the Hypothesis `explore` profile.

### Handoff labels

- **Current status:** attempt 3 done, unstaged in `r3-gen-correct2`; last review round of the chain.
- **What was already done:** D1 class fix (owner task never cancelled mid-conclusion; flags re-checked after the `correcting` write), window tests on all paths, 5/6 mutants killed (B6 equivalent), regression, ruff and mypy clean, probe file deleted.
- **What the next agent must do:** the PM stages and commits; integrate and read CI once; GEN-RESUME keeps the `correction_interrupted` mapping and the link.
- **What must not be repeated:** do not cancel the owner task of a concluding job; do not check a stop or cancel flag only before an await; do not rerun the full suite in the worktree.
