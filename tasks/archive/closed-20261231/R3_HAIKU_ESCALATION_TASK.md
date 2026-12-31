> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-ESCALATION: automatic Claude Haiku planner escalation on the 8 GB profiles

Decisions 293, 294, 296 (also 236, 276; 241 is replaced by 296a). Requirements R-236, R-206, R-244, R-246, R-094, R-218.

## Task brief

- **Task name:** R3-HAIKU-ESCALATION
- **Responsible role:** implementer `sonnet-haiku-escalation`
- **Assigned model:** Claude Sonnet 5.5, effort high (decision 209 mode; Opus 5.5 and Gemini review)
- **Objective:** (1) planner output budget 8192, (2) day ceiling 25 with the 15 + 10 per-key split, (3) one strict Claude repair after an untrusted ledger-bearing escalation reply, (4) default-allow escalation in the 8 GB profiles with fail-closed budget exhaustion, (5) model-vs-prompt/system cause attribution in job records and the e2e summary, (6) docs at acceptance.
- **Worktree / branch:** `.tmp/worktrees/r3-haiku-escalation`, `r3-haiku-escalation-20261013`, from `c05caa89`. The PM commits.
- **Current status:** see Handoff at the end.
- **Constraints:** CPU only, labelled doubles, no paid call, no network, no GPU, no `.secrets/` access, no `.git` writes, focused suites only.

### Fail-closed invariant (stated first, decision 130)

A planner ledger is trusted only if every requirement of `is_trusted_generation_ledger` holds (COMPLETE, coverage TRUSTED) and, when it came from a REPAIR attempt of any provider, it still holds every obligation of the reply it repaired (`_unmet_obligations(...) == empty`). Every Claude call is admitted only through the controller (request `allow_cloud`, profile switches, per-job cap 3, per-key day budget); every other path (budget exhausted, API error, timeout, refusal, truncation at `max_tokens`, unreadable reply, duplicate call id, dropped or mutated obligation) ends the job `completed_unverified` / `ledger_untrusted` with a closed reason code, never an exception that escapes the stage, never a loop, never a pass. A cause class is derived from a closed table; an unknown code is `unclassified`, never `model`.

### Research required before code

1. What does the installed Anthropic SDK (1.12.1) return for `stop_reason` (`max_tokens`, `refusal`, `end_turn`) and how does thinking count toward `max_tokens`?
2. How does the existing controller/ledger count spend states (R-094) and partition `purpose`?
3. How is the strict repair (R-246) applied today for REPAIR attempts and which obligations does it hold?
4. Which profiles carry Claude settings and which digests bind them?

### Configuration impact

| Setting | Schema | Profile / example source | Change |
|---|---|---|---|
| `claude.max_output_tokens` | `ClaudeSettings.max_output_tokens` (`StrictInt`, `ge=1`), shared by every role (thinking counts toward it) | the three 8 GB profiles, `claude-vlm.example.yaml`, the overlay: 8192; `dev.yaml` and `linux-h200.yaml` keep their value (the 8 GB runs use the example profiles) | value only; one shared value is justified because the planner is the only role whose reply can exceed the old value; roles that need less simply stop earlier |
| day ceiling | `CLAUDE_ESCALATION_DAY_CEILING` (safety-bound literal) | `claude_settings.py` | 20 to 25, the per-key rolling-24 h limit the user set (decision 296a); reason documented next to it |
| `claude.escalation.budget.max_calls_per_day` | `ClaudeEscalationBudget` (`ge=1`, `le` ceiling) | 8 GB profiles: 15; `linux-h200.yaml`: 10; overlay example: 15 | per-key sum 15 + 10 = 25 asserted by a test over the committed profiles |
| `claude.escalation.budget.max_calls_per_job` | unchanged (`le` 3) | 3 | none; the repair counts toward it |
| `claude.escalation.triggers.per_request.repair_attempts` | new `Literal[0, 1]` on a new per-request switch model | 8 GB profiles: 1; H200, dev: 0 | new key, explicit in every claude-bearing profile |
| `claude.escalation.enabled`, `roles.planner.enabled`, `triggers.per_request.enabled` | existing switches | the 8 GB generation and correction profiles: true; H200 keeps its current value (reported) | profile values only |
| request `allow_cloud` default | new `GenerationAdmissionSettings.default_allow_cloud` (bool); `GenerationJobRequest.allow_cloud` becomes `bool | None` (None = profile default) | 8 GB profiles: true; every other profile: false | new key, explicit in every generation profile |
| repair call id | `escalation_call_id(..., attempt)` | n/a | REPAIR id differs from FALLBACK id; FALLBACK id unchanged |
| failure labels | new content-free labels for budget exhaustion and output truncation | n/a | closed set |
| cause attribution table | new module, one table in code | documented in the escalation doc | closed; unknown to `unclassified` |
| job record / e2e summary | `planner_provider`, `attempt_sequence`, `untrusted_reason`, `untrusted_cause` fields (key `planner_attribution`) | `scripts/r3_e2e/` | counts reconcile with job records |

## Completion report

All six scope items are implemented and verified on CPU with labelled doubles; nothing paid, networked or GPU ran. Mutation: 11 mutants, all killed. Docs updated once at acceptance (below). Decisions that need the user are listed under "Decisions pending user review".

Files: source (`claude_settings`, `requirement_ledger`, `requirement_planner`, `claude_client`, `claude_escalation`, `claude_requirement_provider`, `planner_attribution` (new), `generation_planning`, `config`, `generation_pipeline`, `generation_jobs_api`, `cli`, `generation_run`), `scripts/r3_e2e/run_generation_e2e.py`, the profile and plan configs, tests (`test_haiku_escalation.py` new, plus adapted suites), docs (`docs/generation-pipeline.md`, `configs/README.md`, `scripts/r3_e2e/README.md`). `.secrets/README.md` is unchanged (credential use is unchanged).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| 1. SDK `stop_reason`, thinking vs `max_tokens` | `claude_client.py` handling of `stop_reason` against the SDK 1.12.1 types in the project `.venv` (no network) | raw | `max_tokens` is a stop reason of a returned message; thinking tokens count toward `max_tokens`; `refusal` is its own stop reason. The client maps `max_tokens` to RESPONSE_FAILURE + `output_truncated`, `refusal` to SAFETY_BLOCKED | source-verified (no live call) |
| 2. Ledger spend states (R-094) | `claude_call_ledger.py`, `claude_escalation.py` (head `c05caa89`) | raw | spend: reserved, dispatch_started, succeeded, ambiguous; `api_error` / `no_response` are not spend; job cap 3, rolling 24 h day cap | source-verified |
| 3. Strict repair obligations | `requirement_planner.py` `_attempt`, `_hold_repair_to_first_reply`, `_reply_obligations`, `_unmet_obligations` | raw | a REPAIR of any provider is held to the first reply; non-entity items are atomic by span and kind; a drop only counts when the repaired ledger is itself trusted | source-verified |
| 4. Profiles and digests | `config.py` explicit-profile validation, golden tests | raw | adding a required key moves the explicit-profile digests; re-pinned with a comment | source-verified, test-run |
| Pre-mortem catalogue | `tasks/R3_HAIKU_ESCALATION_PREMORTEM_GEMINI.md` | raw | mapped below | n/a |

### Pre-mortem mapping (tests in `tests/unit/test_haiku_escalation.py` unless noted)

| Item | Tracked tests |
|---|---|
| 1.1 repaired ledger trusted wrongly | `test_untrusted_claude_reply_gets_one_strict_repair_with_a_distinct_call`, `test_trusted_claude_reply_is_not_repaired` |
| 1.2 repair retypes count / negation | `test_repair_that_retypes_the_negative_is_never_trusted`, `test_repair_that_retypes_the_count_is_never_trusted`, `test_repair_that_is_unreadable_leaves_the_first_reply_untrusted` |
| 1.3 truncated reply trusted | `test_truncated_reply_is_labelled_and_never_repaired`, failure-mode matrix `[truncated]` |
| 1.4 / 4.1 attribution hides a trust failure; failure paths | `test_every_escalation_failure_mode_ends_untrusted_with_a_closed_reason` (truncated, refusal, malformed, timeout, connection, rate-limit), `test_exhausted_budget_after_an_untrusted_local_ledger_fails_closed`, `test_day_budget_exhausted_by_other_jobs_fails_closed` |
| 2.1 cap / day budget exceeded | `test_repair_counts_toward_the_job_cap`, `test_property_reservations_never_exceed_the_job_or_day_cap`, `test_property_planner_sequence_never_spends_more_than_the_job_cap` |
| 2.2 error states not counted | existing spend-state tests in `test_claude_escalation.py` (unchanged, green) and the failure-mode matrix |
| 2.3 15 + 10 split | `test_per_key_day_shares_fit_the_user_limit_and_h200_is_unchanged`, `test_day_budget_refusals`, `test_day_budget_accepts_the_ceiling_and_job_cap_stays_three` |
| 2.4 purpose mixing | not changed by this task; existing purpose tests green |
| 2.5 call id collisions | `test_fallback_call_id_is_unchanged_by_the_repair`, `test_untrusted_claude_reply_gets_one_strict_repair_with_a_distinct_call` |
| 3.1 opted-out request escalates | `test_no_cloud_permission_suppresses_the_whole_sequence`, `test_request_cloud_permission_defaults_to_the_profile_and_can_be_overridden`, `test_request_cloud_permission_must_be_a_boolean_or_absent`, `test_a_true_profile_cloud_default_never_buys_a_hosted_generator` (`test_generation_pipeline_gemini.py`) |
| 3.2 bytes sent when they should not be | no payload code changed; the repair reuses the existing request builder (source-verified, no new test) |
| 3.3 / 3.4 H200 and other profiles | `test_per_key_day_shares_fit_the_user_limit_and_h200_is_unchanged`, `test_non_8gb_profiles_keep_the_cloud_default_off`, `test_8gb_generation_profiles_default_to_automatic_escalation` |
| 5.1 unknown code mapped to model | `test_unknown_reason_code_is_unclassified_never_model`, `test_every_possible_attempt_reason_is_in_the_table_or_explicitly_unclassified`, `test_table_values_are_closed_and_system_failures_are_not_blamed_on_the_model` |
| 5.2 sequence scrambled | `test_four_attempt_sequence_is_evidenced_in_order` |
| 5.3 provider label | `test_local_success_is_attributed_to_the_local_planner`, `test_trusted_ledger_has_no_untrusted_cause` |
| 5.4 summary reconciliation | `test_attribution_summary_reconciles_with_the_records`, `test_property_summary_totals_always_reconcile`, `test_the_job_record_carries_the_planner_attribution`, the driver assertions in `test_r3_e2e_generation_driver.py` |
| 6.1 validation ranges | `test_repair_attempts_refusals`, `test_repair_needs_an_enabled_per_request_trigger`, `test_default_allow_cloud_refuses_non_booleans`, `test_fail_closed_model_defaults_are_refused_not_assumed`, `test_8gb_output_budget_is_a_validated_override` |
| 6.2 golden digests | `test_auto_reference_off_golden.py` and the H200 golden, re-pinned with a comment |
| 6.3 stale evidence relabelled | list below; no evidence file was edited or relabelled |
| 6.4 JSON depth | no new parse site: the repair reuses the provider's existing `parse_single_json_object` path (no new `json.loads` in the diff); the proposed `test_planner_json_depth_limit_enforced` is not added because nothing new is parsed |
| 6.5 secrets | no credential code touched; `.secrets/` not opened |

### Configuration audit

Columns: key | validation | example / profile | override test | refusal test | literal class.

| Item | Validation | Example / profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `claude.max_output_tokens` | `StrictInt >= 1` (existing) | 8192 in the 8 GB profiles, `claude-vlm.example`, overlay; 4096 in dev, H200 | `test_8gb_output_budget_is_a_validated_override` | existing range tests in `test_claude_config.py` | configurable |
| day ceiling 25 | `ClaudeEscalationBudget` upper bound | constant in `claude_settings.py` | `test_day_budget_accepts_the_ceiling_and_job_cap_stays_three` | `test_day_budget_refusals` (0, 26, non-int) | safety-bound (the user's per-key rolling 24 h limit, decision 296a; documented beside it) |
| `max_calls_per_day` 15 / 10 | `ge=1`, `le` ceiling | 8 GB profiles 15, overlay 15, dev 15, H200 10 | `test_per_key_day_shares_fit_the_user_limit_and_h200_is_unchanged` | `test_day_budget_refusals` | configurable |
| `max_calls_per_job` | unchanged, at most 3 | 3 | `test_repair_counts_toward_the_job_cap` | existing config tests | configurable |
| `triggers.per_request.repair_attempts` | `Literal[0, 1]`, required in explicit profiles, needs the enabled trigger | 8 GB 1; others 0 | `test_untrusted_claude_reply_gets_one_strict_repair_with_a_distinct_call`, `test_repair_disabled_spends_one_call_and_stays_untrusted` | `test_repair_attempts_refusals`, `test_repair_needs_an_enabled_per_request_trigger` | configurable |
| `claude.escalation.enabled`, `roles.planner.enabled`, per-request `enabled` | existing booleans | 8 GB generation and correction examples true; H200, dev false | `test_8gb_generation_profiles_default_to_automatic_escalation` | `test_non_8gb_profiles_keep_the_cloud_default_off` | configurable |
| `generation_pipeline.admission.default_allow_cloud` | strict bool, required (no source default) | 8 GB true; every other generation profile false | `test_default_allow_cloud_override_loads` | `test_default_allow_cloud_refuses_non_booleans`, `test_fail_closed_model_defaults_are_refused_not_assumed` | configurable |
| request `allow_cloud` | bool or absent | absent = profile default; plans use `null` | `test_request_cloud_permission_defaults_to_the_profile_and_can_be_overridden` | `test_request_cloud_permission_must_be_a_boolean_or_absent` | configurable |
| CLI `--allow-cloud/--no-allow-cloud` | tri-state, absent = profile | `cli.py` | pipeline tests | n/a (flag pair) | configurable |
| `MAX_PLANNER_ATTEMPTS = 4` | evidence schema bound (was 3) | `requirement_ledger.py` | `test_four_attempt_sequence_is_evidenced_in_order` | existing evidence-schema tests | protocol-bound (local normal, retry, Claude fallback, Claude repair) |
| `LEDGER_CAUSE_TABLE` | closed table, unknown to `unclassified` | `planner_attribution.py`, documented in `docs/generation-pipeline.md` | n/a (code-bound, not a deployment choice) | the three table tests | protocol-bound |
| failure labels `output_truncated`, `budget_exhausted` | closed `PlannerEscalationFailureCode` enum | `requirement_ledger.py` | failure-mode matrix | evidence-schema tests | protocol-bound |
| repair call id suffix `repair` | `escalation_call_id` | n/a | distinct-call test | `test_fallback_call_id_is_unchanged_by_the_repair` | protocol-bound |

No retained literal in the changed path is a `defect`. Model identity (`claude-haiku-5-5`), the snapshot and the credential path are unchanged validated config.

### Mutants (scratch copy, focused tests, all killed; none replaces a tracked test)

| # | Mutant | Killed by |
|---|---|---|
| M1 | repair gate `repair_attempts >= 1` to `>= 0` | `test_repair_disabled_spends_one_call_and_stays_untrusted` |
| M2 | repair call id without the `repair` suffix | distinct-call and fallback-id tests |
| M3 | unknown code defaults to `model` | `test_unknown_reason_code_is_unclassified_never_model` |
| M4 | `attempt_scope` `!= "local"` flipped to `==` | budget, failure-mode and four-attempt tests |
| M5 | request `allow_cloud` None resolves to False | `test_request_cloud_permission_defaults_to_the_profile_and_can_be_overridden` |
| M6 | Gemini gate uses `not allow_cloud` (accepts the profile default) | `test_a_true_profile_cloud_default_never_buys_a_hosted_generator` |
| M7 | day ceiling 26 | `test_day_budget_refusals` |
| M8 | `max_tokens` label broken | `test_truncated_reply_is_labelled_and_never_repaired` |
| M9 | dropped-repair decision NEEDS_REVIEW to COMPLETE | `test_repair_that_retypes_the_negative_is_never_trusted` |
| M10 | `unattributed += 1` removed | `test_attribution_summary_reconciles_with_the_records` |
| M11 | `budget_exhausted` code removed | `test_exhausted_budget_after_an_untrusted_local_ledger_fails_closed` |

### Checks run (each once, through the limiter, project `.venv`, `-n` at most 2)

- Focused suites (Claude, config, planner, pipeline, jobs API, HTTP client, e2e driver, golden, profile and runbook suites) in three batches: 1641 passed 1 skipped (its 1 failure then fixed); 1060 passed 23 skipped (its 3 failures then fixed); 1415 passed 2 skipped. `test_haiku_escalation.py` passes. The fixed suites were re-run green.
- `ruff check`: `All checks passed!`
- `ruff format --check` (22 changed Python files): `22 files already formatted`; the `scripts/r3_e2e` check also passed.
- `mypy` (CI scope `src/image_correction`): `Success: no issues found in 269 source files`.

### Decisions pending user review (PM decision pending user review)

- One shared `claude.max_output_tokens` 8192 in the 8 GB profiles, `claude-vlm.example` and the overlay; dev and H200 keep 4096.
- The repair key is per-request only (`repair_attempts` 0|1); the failure-rate window trigger gets no repair.
- The correction request contract default is unchanged; the generation to correction handoff passes the resolved `allow_cloud`.
- A job with no ledger still FAILS with `planner_identity_missing`.
- A repair that dropped a first-reply item returns the held Claude ledger as NEEDS_REVIEW (`planner_repair_dropped_requirement`).
- Cause precedence: a terminal non-local failure beats ledger diagnostics.
- A Gemini generator needs an explicit per-request `allow_cloud: true`; the profile default never buys a hosted generator.
- The overlay carries the 8 GB share (15); the H200 host sets its own 10. `dev.yaml` keeps escalation off with the 8 GB share of 15.
- `MAX_PLANNER_ATTEMPTS` raised from 3 to 4.
- H200 (reported, unchanged): `claude.enabled` false, escalation off, `max_calls_per_day` 10, `repair_attempts` 0, `default_allow_cloud` false.
- `tasks/REQUIREMENTS.md` R-236 still says "at most 20 per day". It is PM-owned, so the PM updates it to 25 (15 + 10).

### Stale planner-qualification evidence (never relabelled)

`WP13-PLANNER-2B`, `R3-PLANNER-DIAG`, `R3-LEDGER-DIAG`, `R3-PLANNER-2B-DECODING` and `R3-HAIKU-V13-DIAG` were recorded before this change moved the escalation path (new repair, new output budget). They stay `stale` for this code.

### `not_run`

| Item | Reason |
|---|---|
| Full test suite | worktrees never run it; the Ubuntu CI of the push is canonical |
| Live Haiku call, live 2B planner run, any paid call | CPU-only task, no credential use, no network |
| GPU / 8 GB end-to-end run (the real model-vs-prompt measurement) | no GPU; the attribution code is tested with doubles, real numbers come from the later R3-E2E run |
| Windows + Ubuntu manual CI dispatch | done by the PM at feature completion |
| Repeat mutants | none needed; the target did not change after the sweep |
| New `docs/note/` note and index row | no new external research beyond source reading; evidence is in this file |
| `.secrets/README.md` update | credential use is unchanged |

## Handoff

- **Current status:** implementation, tests, mutants and acceptance docs are done in the worktree (uncommitted; the PM commits). Review by Opus 5.5 and Gemini is pending.
- **What was already done:** scope items 1-6; 11 mutants killed; focused suites, Ruff and mypy clean; stale-evidence list and decisions pending review recorded above; `.tmp/haiku` scratch removed.
- **What the next agent must do:** review the delta against the pre-mortem mapping; the PM updates R-236 (20 to 25, 15 + 10), `tasks/STATUS.md` and the decision index, runs the Ubuntu CI on the push and schedules the 8 GB R3-E2E run whose summary shows `planner_attribution` per cause class.
- **What must not be repeated:** the reading phase, the mutant sweep on unchanged code, and the focused-suite batches on the same bytes.

## Attempt 2

Agent `sonnet-haikuesc-a2` (Claude Sonnet 5.5, effort high). Fixes the deduplicated review list of attempt 1 (`45d483fe`): Opus F1-F3, the Gemini P3 notes and the Opus resume residual. Uncommitted in the worktree; the PM commits.

### Findings, fixes and tests

| Finding | Fix | Tracked test |
|---|---|---|
| F1 (P2) cause precedence. Bug class: wrapper or fallback-ledger diagnostics shadow the real attempt outcome | `untrusted_reason_code` in `planner_attribution.py` has one documented precedence (docstring and `docs/generation-pipeline.md`): (1) terminal Claude attempt, (2) diagnostics of the planner reply (unknown code first, so `unclassified`), (3) complete ledger with untrusted coverage, (4) terminal local attempt, (5) deadline wrapper, (6) structured-parser context, only when no attempt ran. Non-reason diagnostics are three explicit roles: `WRAPPER_DIAGNOSTICS`, `DEADLINE_DIAGNOSTIC` (now tabled as `prompt_or_system`), `CONTEXT_DIAGNOSTICS` | `tests/unit/test_planner_attribution_precedence.py`: probe A with and without escalation and with `allow_cloud=False`, local truncation, probe B hanging provider, queued deadline, per-sibling tests, AST guard, three Hypothesis properties |
| F2 (P3) doc and record names | Doc and the Configuration-impact row use the real keys `planner_provider`, `attempt_sequence`, `untrusted_reason`, `untrusted_cause`; the record is unchanged, so stored records stay valid | record assertions in the tests above |
| F3 (P3) contract | `contracts/README.md` documents the optional fixed `escalation_failure_code` (`budget_exhausted`, `output_truncated`) | doc only |
| Residual: resumed re-plan call id | Reproduced: a re-plan with the same job and request id reuses the deterministic id, `reserve_escalation` refuses it and the provider maps that to `provider_failure`. The job did not fail, but the rescue was lost. `ClaudeCallLedger.resumed_escalation_call_id` returns the first unused `<id>.rN` only when the row is in `claude_escalation_resumed` (a call decision 246 (b) exempted after a crash); a settled or live un-exempted row keeps its id, so reserving it is refused and an attempt is never paid twice. `ClaudeEscalationController.resumed_call_id` and the planner provider use it; a refused id stays unchanged and fails closed. The job cap and the day budget still bind the replacement | `tests/unit/test_planner_resume_call_ids.py` (8 tests: replacement id, second resume `.r2`, settled attempt not repaid and not raised, live row not duplicated, job cap, ledger rule, malformed id, controller fail-closed) |
| Gemini P3-01 (R-236 text) | Residual: `tasks/REQUIREMENTS.md` is PM-owned | none |
| Gemini P3-02 (`decision` on an incomplete repaired ledger) | Residual: the pipeline ignores `decision` and uses `is_trusted_generation_ledger`; no trust effect. Changing it touches the planner contract, so it is a separate cleanup | none |

### Sweep of sibling diagnostics (F1 bug class)

| Role | Codes | Rule |
|---|---|---|
| Context (structured parser) | `prompt_has_no_content`, `source_not_losslessly_parsed`, `unstructured_prompt_requires_planner`, `structured_semantics_unresolved` | A reason only when no planner attempt ran |
| Wrapper | `trusted_ledger_incomplete` | Never a reason; alone gives `(None, unclassified)` |
| Deadline | `planner_deadline_exceeded` (timeout path and queued-deadline path) | Tabled `prompt_or_system`; ranks below every attempt outcome |
| Planner reply | `BLOCKING_PLANNER_ISSUES` as `planner_<code>`, `planner_repair_dropped_requirement` | Tabled `model`; beat the wrapper and a local attempt, lose to a terminal Claude failure |
| Unknown | anything else | Reported first, `unclassified`, never `model` |

Guards: an AST scan of `requirement_ledger.py` and `requirement_planner.py` fails if a literal `code=` value has no role or table entry; every blocking issue is checked as tabled; the roles are checked disjoint; the existing test of exactly two unclassified table entries still passes.

PM decision pending user review: a deadline after a prior local attempt reports that attempt's reason (the more specific evidence); the wrapper is the reason only when no attempt explains the sequence.

### Mutants (scratch copy `.tmp/haikuesc-a2/m`, focused tests, `-n 2`, through the limiter; all 12 killed)

| Mutant | Killed by |
|---|---|
| MR3 scope check removed (any terminal failed attempt beats diagnostics) | `test_property_an_unknown_code_is_unclassified_never_model` |
| wrapper and context allowed as reasons | `test_two_local_schema_failures_...`, `test_deadline_beats_structured_parser_context_...` |
| deadline treated as a reason code | `test_the_deadline_wrapper_never_overrides_an_attempt_outcome` |
| unknown-first rule removed | `test_an_unknown_diagnostic_is_unclassified_even_beside_a_known_one` |
| terminal local step removed | probe A test, deadline test |
| context allowed with attempts (first survived) | `test_context_is_not_a_reason_once_a_planner_attempt_returned_a_ledger` (added) |
| complete-ledger step removed (first survived) | `test_a_complete_ledger_without_other_evidence_is_a_coverage_failure` (added) |
| ledger never replaces | replacement-id and job-cap tests |
| ledger replaces any row | settled-attempt and ledger-rule tests |
| provider skips `resumed_call_id` | replacement-id and job-cap tests |
| controller does not swallow `ClaudeLedgerError` (first survived) | `test_the_controller_keeps_a_refused_id_so_the_reservation_fails_closed` (added) |
| replacement bound off | replacement-id and job-cap tests |

### Checks run

- Focused regression, `-n 2`: `test_planner_attribution_precedence`, `test_planner_resume_call_ids`, `test_haiku_escalation`, `test_claude_escalation`, `test_requirement_planner`, `test_generation_planner_identity`, `test_r3_e2e_generation_driver`: 370 passed. Three tests were added afterwards; the two new files alone: 38 passed.
- `ruff check` on the six changed Python files: clean (one import order fixed). `ruff format --check`: `6 files already formatted`.
- `mypy` on the four changed `src` files: `Success: no issues found in 4 source files`. Test files show only `import-untyped` noise and errors already present in unchanged test modules.
- Line endings are LF.

### Configuration audit

No new setting. Literals: `_MAX_RESUME_REPLACEMENTS = 16` is `safety-bound` (bounds the replacement search); the diagnostic roles, `DEADLINE_DIAGNOSTIC` and the `.rN` suffix are `protocol-bound`. No `defect` literal. Record keys are not renamed, so no stored record changes.

### `not_run`

Full suite (the push's Ubuntu CI is canonical); live Claude calls and GPU (not allowed); a trace of the enhancer and verification call ids on resume (they use their own ids and were not traced; the same helper applies if a collision is found).

### Handoff

- **Current status:** attempt 2 is complete in the worktree (uncommitted). F1, F2, F3 and the resume residual are fixed with tracked tests; all 12 mutants are killed; the Gemini P3 notes are residuals.
- **What was already done:** precedence rule and sweep; resume replacement ids; docs (`generation-pipeline.md`, `contracts/README.md`, this file); Ruff, format, mypy and the focused regression.
- **What the next agent must do:** re-review only the delta (each finding fixed, no regression in the changed lines); the PM updates R-236 (20 to 25, 15 + 10), `tasks/STATUS.md` and the decision index, and runs the Ubuntu CI on the push.
- **What must not be repeated:** the reading phase, the mutants already killed, and the focused suite on the same bytes.

## Attempt 3

Brief: decision-130 redesign attempt for F4 (P2, reproduced) and mutant M4 of `R3_HAIKU_ESCALATION_REREVIEW_CLAUDE.md`. Implementer `sonnet-haikuesc-a3`, Claude Sonnet 5.5, effort high.

**Invariant** (in `planner_attribution.py` and `docs/generation-pipeline.md:100`): the deadline wrapper is the cause only when no attempt recorded an outcome. Otherwise the latest recorded attempt outcome wins, whether that attempt was ledger-bearing or not, and whatever attempt was in flight at the deadline.

### Fix

- Root cause: `plan()` cancels the in-flight attempt at the deadline (it is never recorded) and the timeout path rebuilds the structured base, so the planner's own diagnostics are gone. Step 4 only looked at a non-ledger-bearing last attempt, so a recorded `INCOMPLETE_COVERAGE` fell through to the deadline wrapper.
- Attribution-side fix only (`planner_attribution.py`, `untrusted_reason_code`): step 4 now takes the latest recorded attempt whatever its outcome; the deadline and the structured context apply only when there is no attempt. A `SUCCEEDED` last attempt names no failure and leaves the reason open (`None`, so `unclassified`), as before.
- `requirement_planner.py` is unchanged, so trust, budget and stored records are unchanged. `trusted` is decided before attribution, and no ledger field is added or renamed.
- Result: local `INCOMPLETE_COVERAGE` then a deadline gives `local_incomplete_coverage` / `model`; escalation `INCOMPLETE_COVERAGE` then a deadline gives `escalation_incomplete_coverage` / `model`.
- Docs: only the precedence sentence of `docs/generation-pipeline.md:100` and the one example it gives.
- Pending user item ("a deadline after a prior local attempt reports that attempt's reason"): consistent with the invariant and now enforced for every scope. It is wider than "local": the attempt may also be Claude. For a succeeded attempt whose ledger was untrusted, the reason is lost with the dropped ledger, so it stays `unclassified` (never the deadline, never `model`). Still pending user review.

### Sweep (every attempt outcome against the deadline and each wrapper diagnostic)

Tracked as `test_a_recorded_attempt_outcome_wins_over_every_wrapper_beside_it`: 9 outcomes x 3 scopes, ledger carrying every context, wrapper and deadline code.

| Last recorded attempt | Beside deadline plus all wrappers | Before | Now |
|---|---|---|---|
| none | deadline wins over context | deadline | same |
| `SUCCEEDED` (any scope) | reason open | `planner_deadline_exceeded` when the deadline was present | `None` / `unclassified` |
| `INCOMPLETE_COVERAGE` (local, claude, escalation) | its own code | `planner_deadline_exceeded` (F4) | `<scope>_incomplete_coverage` / `model` |
| `SCHEMA_FAILURE`, `DOMAIN_FAILURE`, `RESPONSE_FAILURE` | its own code | its own code | same |
| `DEADLINE_EXCEEDED`, `RATE_LIMITED`, `SAFETY_BLOCKED`, `PROVIDER_FAILURE` | its own code | its own code | same |
| Claude or escalation, no ledger | step 1, its own code | same | same |

Other wrapper diagnostics: `trusted_ledger_incomplete` never a reason; the four context codes only when no attempt ran; unknown codes `unclassified`; all three held by the previous tests and the property. Not changed: a `SUCCEEDED` last attempt with an in-flight attempt cut at the deadline loses its reason because the timeout path discards the ledger. Alternative, not taken (needs PM direction): keep the latest planner ledger as the base in the timeout path, as `requirement_planner.py:877` does. It would change the stored diagnostics of timed-out jobs.

### Tests (`tests/unit/test_planner_attribution_precedence.py`)

- `test_a_deadline_after_a_local_attempt_keeps_that_attempts_cause` (2 cases): the reviewer's probe C on the real `RequirementPlannerService`, `allow_cloud=False`, local NORMAL incomplete (or schema failure), REPAIR past `timeout_seconds`.
- `test_a_deadline_after_an_escalation_attempt_keeps_that_attempts_cause` (2 cases): the real Claude provider answers the fallback, and a labelled seam double (`_SlowRepair`) makes the strict repair outlive the deadline. Incomplete reply gives `escalation_incomplete_coverage` / `model`; readable untrusted reply gives open reason, not the deadline.
- `test_a_recorded_attempt_outcome_wins_over_every_wrapper_beside_it` (27 cases): the sweep.
- Property fix: `test_property_wrappers_and_context_never_change_the_attribution` no longer assumes the planner diagnostics survive for a ledger-bearing last attempt; it covers both ledger shapes and asserts that noise never changes the reason and the deadline is never the reason when an attempt exists. `test_property_the_class_comes_from_the_most_specific_attempt_outcome` now requires the latest attempt's code for any non-succeeded last attempt.

### Mutants (scratch copy `.tmp/haikuesc3/mut`, precedence file, `-n 2`, through the limiter; 5 of 5 killed)

| # | Mutant | Result |
|---|---|---|
| M4 | deadline step before the latest attempt for a ledger-bearing last attempt (the reviewer's survivor) | killed (2 failed) |
| M6 | an `INCOMPLETE_COVERAGE` last attempt names no reason | killed (2 failed) |
| M7 | a `SUCCEEDED` last attempt names `<scope>_succeeded` | killed (1 failed) |
| M8 | the deadline step removed | killed (1 failed) |
| M9 | the latest-attempt step only for the local scope | killed (1 failed) |

### Checks run

- Import origin asserted: `<worktree>/src/image_correction/__init__.py`; user site and bytecode disabled.
- Precedence file: 61 passed. Focused regression (`test_haiku_escalation`, `test_planner_attribution_precedence`, `test_planner_resume_call_ids`, `test_r3_e2e_generation_driver`, `test_support_preview_operator`, `test_requirement_planner`): 286 passed, `-n 2`, through the limiter.
- `ruff format --check` on the two changed Python files: `2 files already formatted` (after formatting one wrapped `return` in `planner_attribution.py`). `ruff check`: `All checks passed!`
- `mypy` on the two changed Python files: no error reported in either; the run lists 202 errors in 16 imported test modules that this attempt did not change.

### Configuration audit

No new setting, no literal added. The changed path keeps `DEADLINE_DIAGNOSTIC`, the context and wrapper sets (`protocol-bound`) and the test timeouts 0.5/0.2 s (`test-only`). No `defect` literal. Record keys are unchanged.

### `not_run`

Full suite (Ubuntu CI is canonical); explore-profile Hypothesis run (the mutants cover the changed property); live Claude calls and GPU (not allowed).

### Handoff

- **Current status:** attempt 3 is complete in the worktree (uncommitted): F4 fixed attribution-side, M4 killed, tests tracked.
- **What was already done:** the fix, the sweep table, probe C and its escalation sibling as service tests, the property model fix, 5 mutants, the docs line, ruff, mypy and the focused regression.
- **What the next agent must do:** re-review only the delta (F4 fixed, no regression in the changed lines); the PM decides whether a succeeded-then-cut attempt should keep its ledger diagnostics in the timeout path; the PM updates R-236, `tasks/STATUS.md` and the decision index.
- **What must not be repeated:** the reading phase, the five killed mutants, and the focused suite on the same bytes.
