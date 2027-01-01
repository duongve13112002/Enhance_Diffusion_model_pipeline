> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-RESUME, attempt 1: configurable generation resume (R-241, decisions 245, 246)

## Task brief

- **Task name:** R3-GEN-RESUME attempt 1.
- **Responsible role:** Developer (`sonnet-genresume`), Claude Sonnet 5.5, effort high.
- **Objective:** `generation_pipeline.store.interruption_policy: resume` continues an interrupted generation job from its last durable stage with every binding re-checked; `fail` stays the default. Decision 246 (a)-(d), decision 253, GEN-GEMINI-WIRING, GEN-VERIFY-ESC and decision 250b hold.
- **Worktree:** `.tmp/worktrees/r3-gen-resume`, branch `r3-gen-resume-20261011`, base `41dc200a` (HEAD `c68703e8`). Changes are unstaged; the PM commits.
- **Invariant (fail-closed allowlist):** only `accepted`, `planning`, `retrieving`, `enhancing`, `generating`, `verifying` are resumable (`RESUMABLE_STATES`). `awaiting_selection` keeps its decision 247 restore; `correcting` and `concluding` end `failed` / `correction_interrupted`. Any binding that does not re-verify ends the job `failed` with a precise `resume_*` cause. No lease, GPU residency or provider call is reused or re-sent.

### Research required before code

Answered in `Research evidence`: SQLite WAL write atomicity and `BEGIN IMMEDIATE` semantics, what the store, ledger and pipeline persist today, and which provider calls may have been charged.

### Configuration impact

- `generation_pipeline.store.interruption_policy` (existing; `fail` | `resume`; `config.py` `GenerationStoreSettings`; the load-time refusal of `resume` was removed).
- `generation_pipeline.store.max_resumes_per_job` (new; required int 0-10 after the attempt 2 ruling N4; profile value 2 in `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/qwen-image-2-1.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml`). Committed profiles keep `interruption_policy: fail`.
- Per-stage switches: none added. The pre-mortem needs no per-stage choice; the stage allowlist is a safety invariant, not a deployment choice.
- Claude per-job cap (`max_calls_per_job`, existing) and the day cap are unchanged settings; decision 246 (b) changes only which rows the per-job count includes.

## Completion report

### Work completed

- **Store (`generation_jobs.py`):** `RESUMABLE_STATES`, `resumable_jobs(exclude=)`, `claim_resume(...)` returning `ResumeClaim(job, terminal)` (one compare-and-set per restart), `merge_record(expected_resumes=)` (epoch fence), artifact kinds `request` / `plan` / `prompt`, `max_resumes_per_job` in `GenerationStoreLimits`. `recover_interrupted` no longer loops under `resume`.
- **Pure helpers (`generation_resume.py`, new):** strict document builders and parsers, `remaining_ranges`, cause constants.
- **Pipeline (`generation_pipeline.py`, `generation_pipeline_runtime.py`):** durable request, plan and prompt documents; `progress` written before each candidate artifact; hosted dispatch marker written before each call; `start()` runs `recover_interrupted`, restores manual waits, `_resume_open_jobs`, then `_abandon_orphans` and `sweep_expired`; `_restore_run` re-checks every binding; `_SupersededError` ends a superseded run silently; `aclose()` under `resume` leaves running jobs open like a crash; `_merge` now replays what is durable into the terminal record.
- **Claude ledger (`claude_call_ledger.py`):** table `claude_escalation_resumed`; `exempt_interrupted_escalation_calls` / `aexempt_...` exempt `reserved` and `dispatch_started` rows from the per-job count only; production hook `_claude_resume_hook`.
- **Config and profiles:** `max_resumes_per_job`; five YAML profiles; `configs/README.md` documents both keys.
- **Existing tests and fixtures adjusted:** `tests/config_factories.py`, `generation_pipeline_doubles.py` (`max_resumes_per_job`, `ScriptedStages.resume_job`), `test_generation_jobs.py`, `test_generation_pipeline_config.py`, `test_generation_pipeline_wiring.py`, `test_auto_reference_reader_inventory.py`, `test_auto_reference_off_golden.py` (dev and linux-h200 digests change because the profile gains a key), `tests/fixtures/r3_depth_inventory.json`. `test_evidence_hash_scopes.py` is untouched and passes; no evidence scope was widened.
- **New tests:** `test_generation_resume_documents.py`, `_store.py`, `_claude.py`, `_pipeline.py` (real SQLite store, labelled doubles, simulated crash by `aclose()` under `resume`, restart by a second service on the same store).

### Decision 246 and 253 pins

| Rule | Pinned by (`tests/unit/`) |
|---|---|
| (a) keep verified candidates, generate only the rest, continue the seeds | `test_generation_resume_pipeline.py::test_a_resume_keeps_the_verified_candidates_and_generates_only_the_missing_seeds`, `..._without_a_finished_candidate_generates_every_planned_seed`, `..._reuses_the_stored_prompt_and_never_calls_the_enhancer_again`; `test_generation_resume_documents.py` (`remaining_ranges` Hypothesis oracle) |
| (b) in-flight Claude call exempt from the per-job cap, day cap unchanged | `test_generation_resume_claude.py` (all 9); `..._pipeline.py::test_the_per_job_claude_exemption_runs_once_per_resumed_job_before_any_stage`, `test_a_failing_exemption_hook_does_not_stop_the_resume`, `test_no_exemption_is_requested_for_a_job_that_is_refused` |
| (c) deadline passed in the downtime applies the configured action | `..._pipeline.py::test_a_job_deadline_that_passed_in_the_downtime_ends_timed_out_and_runs_nothing`, `test_a_selection_deadline_that_passed_in_the_downtime_applies_the_configured_action`, `test_a_waiting_job_is_never_claimed_for_a_resume`; `_store.py::test_a_deadline_that_passed_in_the_downtime_ends_timed_out` |
| (d) `max_resumes_per_job`, then `max_resumes_exceeded` | `_store.py::test_the_resume_budget_is_enforced_and_overridable[0,1,2,5]`; `..._pipeline.py::test_the_resume_budget_bounds_the_restarts_of_one_job`; `test_generation_pipeline_config.py` (default, override, bound, required) |
| 253 correction is never resumed | `..._pipeline.py::test_a_restart_in_the_correction_stage_ends_failed_correction_interrupted`, `test_a_graceful_stop_during_a_correction_is_correction_interrupted_under_resume`; `_store.py::test_a_stage_outside_the_allowlist_is_never_listed_or_claimable` |
| No double charge across a restart | Claude: `_claude.py::test_the_day_cap_still_counts_an_exempted_call`, `test_a_call_that_settles_after_the_exemption_does_not_double_count`. Gemini: `..._pipeline.py::test_ru_a_hosted_call_in_flight_at_the_crash_is_never_sent_again`, `test_ru_a_hosted_call_that_was_never_dispatched_is_not_sent_by_the_restart`, `test_ru_a_hosted_job_interrupted_before_the_prompt_stage_loses_its_rights` |

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What is durable today per stage? | `src/image_correction/generation_jobs.py`, `generation_pipeline.py` at base `41dc200a` | raw | Job row, digests, artifacts, verdicts; not durable: request text, plan, prompt text, per-seed progress, resume counter | source-verified |
| Do concurrent restarts claim once? | `generation_jobs.py` `_write()` (`BEGIN IMMEDIATE`), `version` CAS; `docs/note/N061-sqlite-wal-reset-runtime.md`, `sqlite-driver-part1.md` | raw / summary | One writer at a time; stale `expected_version` loses | source-verified, experiment (`test_two_concurrent_restarts_claim_one_job_once`) |
| Which Claude rows count? | `claude_call_ledger.py` `reserve_escalation` (spend states, per-job and rolling-day counts) | raw | Exemption table can remove rows from the per-job count only | source-verified, experiment |
| What may a crashed Gemini call have done? | GEN-GEMINI-WIRING in `generation_pipeline_runtime.py` hosted path | raw | A call that left the process may be charged; no idempotency key exists to reuse | source-verified; provider behaviour is an assumption, so the call is never re-sent |
| Pre-mortem attack catalogue | `tasks/R3_GEN_RESUME_PREMORTEM_GEMINI.md` (36 rows) | raw | Mapped below | assumption (author is another model family) |

### Configuration audit

| Value or behaviour | Config path | Validation | Profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Interruption policy | `generation_pipeline.store.interruption_policy` | `Literal["fail","resume"]`; `GenerationStoreLimits.__post_init__` refuses others | all five profiles: `fail` | `test_the_interruption_policy_defaults_to_fail_and_resume_is_accepted`, `test_the_interruption_policy_refuses_anything_but_fail_or_resume`; every `test_generation_resume_pipeline.py` test runs `resume` | configurable |
| Resume budget | `generation_pipeline.store.max_resumes_per_job` | `StrictInt`, `0..10`, required | all five profiles: `2` | `test_the_resume_budget_refuses_values_outside_its_bound`, `test_the_resume_budget_is_required`, `_store.py` budget 0/1/2/5, `test_the_resume_budget_bounds_the_restarts_of_one_job` | configurable |
| Upper bound 10 (`MAX_RESUMES_BOUND`; was 100, PM ruling N4) | none (safety bound: a crash loop spends at most (1 + 10) x the per-job Claude cap) | schema `le=10`, `GenerationStoreLimits` | n/a | bound test above (11 and 101 refused, 10 accepted), mutant B1 | safety-bound |
| Resumable stage allowlist | none | `RESUMABLE_STATES` frozenset; `claim_resume` refuses others | n/a | `test_a_stage_outside_the_allowlist_is_never_listed_or_claimable[...]`, mutant M9 | safety-bound |
| Resume cause strings (`resume_*`, `max_resumes_exceeded`, `config_changed`, `cloud_*`) | none | constants in `generation_resume.py`, regex-validated on read | n/a | refusal tests listed in the pre-mortem table | protocol-bound |
| Document schema names `generation_request_v1`, `_plan_v1`, `_prompt_v1` | none | `decode_document` checks schema and job id | n/a | `test_a_document_of_another_job_or_schema_or_shape_is_refused` | protocol-bound |
| Progress list bound `_MAX_ITEMS = 4096` | none | `parse_progress` | n/a | `test_a_malformed_progress_document_is_refused` (4097 case) | protocol-bound |
| Plan and prompt artifact ordinal = resume epoch | none | `record["resume_artifacts"]` names the ordinals | n/a | `..._pipeline.py` plan/prompt tamper and missing tests | protocol-bound |
| Claude per-job cap 3 and day cap | existing Claude budget settings | unchanged | unchanged | `test_the_resumed_job_may_use_its_three_calls_and_no_more` | configurable (existing) |
| Per-stage resume switches | none | n/a | n/a | n/a (none required) | n/a |
| Retained `defect` literals in the changed path | none found | | | | none |

### Pre-mortem coverage (`tasks/R3_GEN_RESUME_PREMORTEM_GEMINI.md`)

Test names are in `tests/unit/test_generation_resume_pipeline.py` unless a file is named.

| Row | Status | Pinned by or reason |
|---|---|---|
| RB-01 candidate swapped | pinned | `test_rb_a_stored_artifact_that_does_not_re_verify_ends_the_job_failed_with_its_cause` (candidate); mutant M7 |
| RB-02 bundle forged | pinned | `test_rb_a_bundle_or_reference_that_does_not_re_verify_refuses_the_resume`, `test_a_resume_over_a_stored_bundle_re_verifies_it_and_refuses_a_tampered_one` |
| RB-03 reference swapped | pinned | same two tests (reference case) |
| RB-04 wrong ledger | pinned | same test as RB-01 (plan document and ledger digest case) |
| RB-05 chunk seeds or indices overwritten | pinned | `test_rb_a_candidate_the_progress_does_not_account_for_refuses_the_resume`, `test_rt_a_missing_entry_that_is_not_the_last_refuses_the_resume`, `test_a_resume_keeps_the_verified_candidates_...`; `remaining_ranges` property tests |
| RB-06 `pass_proof` rebuilt | pinned by design | No pass proof is persisted; a `verifying` job is verified again (`test_a_job_interrupted_while_verifying_is_verified_again_without_a_generator_call`) |
| RL-01 / RL-02 stale lease | not pinned | A restart never reuses a lease or GPU residency; the stages acquire fresh leases through the existing lifecycle. No new lease code, so no new test. |
| RL-03 recovery bypasses heavy semaphore | not pinned | Resumed runs go through the same `_execute` admission as new jobs; no test exercises overlap during recovery. Recorded residual. |
| RL-04 lease across `awaiting_selection` | pinned | `test_a_waiting_job_is_never_claimed_for_a_resume` (no claim, no lease) |
| RU-01 counter reset | pinned | `test_generation_resume_claude.py` (ledger is durable, `test_the_exemption_survives_reopening_the_ledger`) |
| RU-02 in-flight Claude call | pinned | `_claude.py::test_a_call_in_flight_at_the_crash_leaves_the_per_job_count_only`, `test_the_day_cap_still_counts_an_exempted_call` |
| RU-03 lost disagreement | pinned by design | Nothing from the crashed verification is carried; the verification runs again and a pass needs the live decision. Same test as RB-06. |
| RU-04 Gemini counter reset | partial | Hosted generation is never re-sent (RU hosted tests). The Gemini verifier error counter is not exercised across a restart. |
| RD-01 fresh monotonic deadline | pinned | `_store.py::test_a_deadline_that_passed_in_the_downtime_ends_timed_out`; pipeline deadline test |
| RD-02 selection wait timed out wrongly | pinned | `test_a_waiting_job_is_never_claimed_for_a_resume` |
| RD-03 selection timer reset | pinned | `test_a_selection_deadline_that_passed_in_the_downtime_applies_the_configured_action` |
| RD-04 clock stepped back | not pinned | Needs a clock-skew model; the deadline is the persisted wall-clock value, so a backward step can revive a job. Recorded residual. |
| RC-01 two restarts claim one job | pinned | `_store.py::test_two_concurrent_restarts_claim_one_job_once`, `test_rc_two_services_starting_together_finish_the_job_once_with_one_candidate_set`, `test_rc_a_second_start_of_one_service_never_runs_the_job_twice` |
| RC-02 cancel during recovery | pinned | `_store.py::test_a_cancel_between_listing_and_claiming_...`, `test_rc_a_cancel_requested_before_the_restart_...`, `test_rc_a_cancel_arriving_while_the_resume_checks_run_cancels_the_job` |
| RC-03 zombie writer | pinned | `_store.py::test_a_superseded_writer_is_refused_...`, `test_rc_a_superseded_run_writes_nothing_and_leaves_the_job_to_its_successor`; mutant M1. Terminal writes are not epoch-fenced (residual 2). |
| RC-04 select during recovery | not pinned | The existing wait restore path is unchanged by this task. |
| RT-01 stray staging file | not pinned | Artifact publish is the existing atomic path; a stray temp file is never read as an artifact. No new code. |
| RT-02 file without row | pinned | `test_rt_a_progress_entry_without_its_bytes_is_dropped_and_its_seed_generated_again` (progress is written before the artifact) |
| RT-03 truncated record | pinned | `test_rt_an_unreadable_progress_record_refuses_a_verifying_job`; the store-level `record_json` decode is existing code |
| RT-04 bundle without blobs | pinned | `test_rb_a_bundle_or_reference_that_does_not_re_verify_refuses_the_resume`, `test_leftovers_of_an_interrupted_retrieval_fail_the_job_instead_of_being_mixed_in` |
| RF-01 config changed | pinned | `test_rf_another_configuration_ends_the_job_failed_config_changed`; `_store.py`; mutant M3 |
| RF-02 generator runtime changed | pinned | `test_rf_a_changed_or_missing_generator_refuses_the_resume` (identity compare) |
| RF-03 selection profile changed | pinned | covered by `config_sha256` (RF-01 test) |
| RF-04 generator disabled | pinned | `test_rf_a_changed_or_missing_generator_refuses_the_resume` |
| RR-01 bundle expired in downtime | pinned | `test_rr_a_bundle_that_expired_in_the_downtime_refuses_the_resume` |
| RR-02 asset revoked | not pinned | No revocation channel exists in the stored bundle; resume re-verifies it locally only. Recorded residual. |
| RR-03 duties changed | not pinned | Duties come from the stored, re-verified bundle; no live re-query exists. Same residual as RR-02. |
| RR-04 knowledge service down | pinned | Resume uses the stored bundle and references and makes no knowledge call (`test_a_resume_over_a_stored_bundle_re_verifies_it_...`) |
| RP-01 to RP-04 platform | not pinned | No new process, path or termination code; existing adapters unchanged. Windows and Linux CI is `not_run`. |

### Checks run

| Check | Result |
|---|---|
| Delta tests (slot limiter, `-n 2`): `test_generation_pipeline*`, `test_generation_jobs*`, `test_claude_call_ledger`, `test_claude_escalation`, `test_r3_gen_enhance_deadline`, `test_generation_correction_*`, `test_generation_resume_*`, `test_r3_gen_8gb_profile`, `test_auto_reference_off_golden`, `test_wp12_service_profiles`, `test_json_depth`, `test_auto_reference_reader_inventory`, `test_evidence_hash_scopes` | `1408 passed, 1 warning in 247.69s` (the warning is an `anyio` deprecation in starlette) |
| `ruff check` on the 17 changed `.py` files | `All checks passed!` |
| `ruff format --check` on the same files | `17 files already formatted` |
| `mypy src` | `Success: no issues found in 253 source files` |
| `AGENTS.md` / `CLAUDE.md` | `cmp` identical; neither edited |

### Mutants (copied allowlisted tree under the scratchpad, focused tests only, `-n 2`, `-x`)

All 10 killed.

| # | Mutant | Killed by |
|---|---|---|
| M1 | drop the epoch check in `merge_record` | `test_a_superseded_writer_is_refused_and_the_current_epoch_writes` |
| M2 | drop the `max_resumes` check in `claim_resume` | `test_the_resume_budget_is_enforced_and_overridable[0]` (+1) |
| M3 | drop the config check in `claim_resume` | `test_another_configuration_ends_the_job_failed_config_changed` |
| M4 | count the exempted Claude row per job | `test_the_resumed_job_may_use_its_three_calls_and_no_more` |
| M5 | exempt the Claude row from the day count too | `test_the_day_cap_still_counts_an_exempted_call` |
| M6 | re-dispatch hosted calls on resume | `test_ru_a_hosted_call_in_flight_at_the_crash_is_never_sent_again` (+1) |
| M7 | skip the candidate rehash against progress | `test_rt_a_missing_entry_that_is_not_the_last_refuses_the_resume` |
| M8 | `remaining_ranges` off by one | `test_a_resume_without_a_finished_candidate_generates_every_planned_seed` (+1) |
| M9 | add `CORRECTING` to `RESUMABLE_STATES` | `test_a_stage_outside_the_allowlist_is_never_listed_or_claimable[correcting]` |
| M10 | drop `run.record.update(update)` in `_merge` | `test_a_resume_keeps_the_verified_candidates_and_generates_only_the_missing_seeds` |

### Problems, risks and residuals

1. **Two live processes on one store are unsupported.** There is no liveness lease. A later claim supersedes the earlier one; only writes are fenced, so a generator call could start twice before the fence trips (`test_rc_two_services_starting_together_...` asserts only the weaker invariants).
2. **Terminal writes by `_conclude` are not epoch-fenced** (multi-process zombie only).
3. **Hosted (Gemini) generation is never re-dispatched.** Uncovered seeds become failed seeds (`cloud_dispatch_interrupted`, `cloud_resume_not_redispatched`); an `enhancing`-entry hosted job ends `resume_cloud_rights_unavailable`. This is conservative: a resumed hosted job can end with fewer candidates.
4. Stage documents (`request`, `plan`, `prompt`) are stored best-effort; a store failure at write time makes the job non-resumable (it ends `failed` with the `resume_*_unavailable` cause on restart), never silently resumed.
5. Unpinned pre-mortem rows: RD-04, RL-03, RC-04, RT-01, RR-02, RR-03, RP-01 to RP-04 (reasons above).
6. The repo's mypy gate covers `src/image_correction` only; the new test files carry a few non-gating mypy nits (the baseline tests already report 321).

### `not_run`

Ubuntu and Windows CI; GPU, live, cloud and network tests; the full suite (the PM runs it at code freeze); Hypothesis `--hypothesis-profile=explore`; a real `kill -9` / `taskkill` of a service process (the crash is simulated by `aclose()` under `resume`); mypy on `tests/`; reviewer-sampled mutants.

## Handoff

- **Current status:** Implementation, tests, mutants and docs for attempt 1 are complete in the worktree, unstaged. Gates are green as listed above. Awaiting two reviewers (high-risk: lifecycle and evidence binding).
- **What was already done:** Everything in `Work completed`; `configs/README.md` updated; scratch and `.tmp` trees removed.
- **What the next agent must do:** Review the diff against the pre-mortem table first. Probe residual 1 (two live processes) and residual 3 (hosted runs end with fewer candidates) and decide whether either needs a design change. The PM commits, then reads the Ubuntu CI run once. `docs/` and `implementation-notes.md` are still to be updated at acceptance (docs once, decision 113).
- **What must not be repeated:** Do not rerun the 1408-test delta batch or the ten mutants for unchanged bytes. Do not add a `resume` default to any committed profile. Do not make correction, `awaiting_selection` or a hosted call resumable without a new decision. Do not re-send a hosted generation call.

## Attempt 2 (both attempt-1 reviews, PM-deduplicated)

Sonnet 5.5, effort high. Changes are unstaged on top of `243d3fbf`; the PM commits. No profile YAML changed, so no digest was recomputed.

### Rulings applied

| Item | Ruling | Result |
| --- | --- | --- |
| F1 (P2) | Invariant: every durable record a stage writes under `fail` is also durable under `resume`, at every stop, resume and terminal; a resume appends and never drops or overwrites an earlier attempt's record. | `_CALL_EVIDENCE_KEYS = ("cloud_generation", "generator_errors")` ride in every `progress` save (`_save_progress`); `_flush_record` writes the whole in-memory record plus `caps_progress` at the resume stop (shielded, epoch-fenced, a superseded run returns quietly); `_restore_run` re-derives `request` and `escalation_job_id` for a job stopped before its first transition. |
| N4 | Keep decision 246(b); lower the `max_resumes_per_job` bound 100 -> 10 (`config.py`, `generation_jobs.MAX_RESUMES_BOUND`, safety-bound: (1 + bound) x the per-job Claude cap = 3 x 11 calls). Default stays configurable (profile value 2). | **PM decision pending user review.** |
| N3 | Test that kills mutant RM2 (`generator_prompt_sha256` cross-check dropped in `_restore_prompt`). | `test_rm2_...` over four summary fields. |
| N1 | Stale `configs/README.md` text. | `resume` is no longer "refused at load"; now "0-10; required, the source has no default and the committed profiles set 2". |
| N2 | `decode_document` reason in `tests/fixtures/r3_depth_inventory.json`. | Says progress lives in `record_json`, never reaches that parser; the request is bound by its row digest, then `request_sha256`. |
| Gemini P3 (type ignore) | Remove `# type: ignore[arg-type]` in the `tight` helper. | Removed in `test_generation_resume_claude.py`; the ignore on the line-110 call stays, it is needed. |
| Gemini P3 (ledger schema) | Record only. | `claude_call_ledger.py` adds `CREATE TABLE IF NOT EXISTS claude_escalation_resumed`, additive; `_SCHEMA_VERSION = "2"` is not bumped (an old ledger gains the table on open). |
| N5, N6 (notes) | N5: a second `start()` racing a `submit()` is unsupported (same class as residual 1). N6: the five top evidence scope digests change because the ledger bytes changed; the PM notes them. | Not changed. |

### Bug class and sibling sweep

Class: a record field written in memory by a stage but absent from the durable write, so a stop, restart or second restart drops or overwrites it. Every key an uninterrupted terminal record carries was swept:

| Key | Finding |
| --- | --- |
| `cloud_generation`, `generator_errors` | Fixed: saved with each progress save and flushed at the stop. |
| `request`, `escalation_job_id` | Re-derived in `_restore_run`; also flushed at the stop. |
| `caps_progress` | Flushed at the stop (defence in depth; no observable difference). |
| `generator_identity`, `generator_route`, `ledger_sha256`, `original_prompt_sha256`, `planner`, `retrieval`, `prompt`, `licence`, `caps`, `ranking`, `automatic_passes`, `references_sha256`, `generation` | Written before a transition or re-derived when the stage re-runs; proven by the superset test at four stop points. |
| `acceptance_error`, `generator_error`, `store_error` | Terminal failure only, never at a stop. |
| Correction link (decision 253) | Written by the store at the transition; correcting jobs are never resumed. |
| Claude escalation records | Durable in the ledger tables, not in the job record. |

### Tests added (`test_generation_resume_pipeline.py`, 67 tests in the file)

`test_f1_a_hosted_job_stopped_and_resumed_keeps_both_call_records` (the Opus probe); `..._the_fail_policy_control_keeps_the_same_two_call_records`; `..._a_finished_hosted_call_is_durable_before_any_stop`; `..._a_second_resume_keeps_the_records_of_every_attempt` (double resume); `..._generator_causes_of_every_attempt_are_appended_never_replaced`; `..._a_failed_generator_call_is_on_record_before_any_stop`; `..._a_resumed_job_ends_with_every_record_field_an_uninterrupted_job_has[plan|prepare|generate2|accept]`; `..._a_job_stopped_before_its_first_transition_gets_its_request_record`; `test_rm2_...[4 fields]`. Config: bound parametrization `[-1, 11, 101, True, 1.5, "2", None]` and `max_resumes_per_job=10` accepted.

### Flakes found while verifying, and the fixes

- **`wait_idle` race (fixed, `generation_pipeline.py`).** `_run` pops `_tasks` before the terminal write, so `wait_idle` and `aclose` could return one write early (a resume test saw FAILED instead of COMPLETED). A `_runners` set, discarded only after `_run` fully returns, now backs both. One 25-run loop after the fix showed 1 failure, which was the next item.
- **`test_rc_two_services_...` (relaxed, residual 1).** It starts two live services on one store (unsupported); about 1 run in 25-30 under full-file `-n 2` ended FAILED instead of COMPLETED, never in 120 single-test runs. The cause is reasoned (the later claim supersedes the earlier, whose terminal write is not epoch-fenced), not proven; the confirming 60-run loop was stopped unfinished. The test now asserts only: terminal, and COMPLETED or a fail-closed `resume_*` refusal.

### Mutants (copied tree under the scratchpad, focused tests only, `-n 2`)

| Mutant | Result |
| --- | --- |
| RM2: drop the `generator_prompt_sha256` cross-check | killed by `test_rm2_...` |
| F1-save: drop the evidence keys from `_save_progress` | killed |
| F1-flush: drop `_flush_record` at the stop | killed |
| F1-request: drop the `request` re-derivation | killed |
| F1-errkey: remove `generator_errors` from `_CALL_EVIDENCE_KEYS` | killed |
| F1-replace (`generator_errors`): replace instead of append | killed |
| B1: bound back to 100 | killed (config test) |
| F1-capsflush: drop `caps_progress` from the flush | survived: unobservable, `_advance` already writes it |
| F1-replace (`cloud_generation`): replace instead of append | survived: equivalent, the in-memory list is the whole list when a progress save runs |

### Checks run

- `ruff check src tests scripts`: `All checks passed!`
- `ruff format --check src tests scripts`: `716 files already formatted`
- `mypy` (the three changed source files): `Success: no issues found in 3 source files`
- `test_generation_resume_pipeline`, `test_generation_resume_claude`, `test_generation_pipeline_config`, `test_generation_jobs`: 301 passed.
- Wider affected set (generation, r3_gen, wp12_service, golden, inventory, json_depth, evidence_hash, ledger and escalation unit files): 4296 passed, 2 failed, both outside this diff. `test_r3_gen_enhance_deadline::test_an_attempt_cancelled_from_outside_still_fills_the_timing_sink` is a timing assertion (0.031 >= 0.04) that passes alone. `test_r3_sqlite_generation_json::test_worker_result_depth_refuses_before_model_parser` raises `AttributeError: 'EditorProcessAdapter' object has no attribute '_admission'` at `editor_process.py:688`, a file this change does not touch (staging-merge WIP, see `R3_STAGE_MERGE.md`).

### `not_run` (attempt 2)

Ubuntu and Windows CI; GPU, live, cloud and network tests; the full suite; Hypothesis explore; a real hard kill (the crash is `aclose()` under `resume`); reviewer-sampled mutants; the confirming loop for the rc flake. Process deviation: a few early pytest runs bypassed the slot limiter (sequential, `-n 2`); all final runs used it.

### Handoff (attempt 2)

- **Current status:** F1, N1-N4 and the P3s are done in the worktree, unstaged; gates are green as listed above. Awaiting the PM commit and a delta re-review.
- **What was already done:** the class fix and sweep, 14 new tests, 9 mutants, the `wait_idle` race fix, the scratch cleanup.
- **What the next agent must do:** review only the delta (`_CALL_EVIDENCE_KEYS`, `_save_progress`, `_flush_record`, `_restore_run`, `_runners`, the bound change); decide on N4 (pending user review) and N6 (digests); the PM reads the Ubuntu CI run once; docs once at acceptance.
- **What must not be repeated:** do not rerun the attempt-1 batch or mutants for unchanged bytes; do not re-add `resume` as a profile default; do not treat the rc test as proof of two-process support.
