> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R-FOLD-RISKS delta review (fix round 1)

Reviewer: Sonnet 5.5, single pass (decision 112), read-only. Delta `git diff 37d81230 613298ed` (54 files, classes R1-R4), worktree `r3-fold-risks`. R-IDs R-261, R-236; decisions 562, 563, 569, 570, 568, 110, 130. No Git write, no paid, network or GPU call; `.secrets/` not opened; `ANTHROPIC_BASE_URL` unset. Scratch `.tmp/review-delta/` is removed.

## Step 0 (read-only role: atop the report, then continued)

Unknowns: (1) whether each P2 fix binds the cap to the ledger the provider books into; (2) whether the new `RequirementLedger` validator can reject a legitimate production fold (it runs inside `ledger_from_planner_payload`, whose `ValueError` is turned into `DOMAIN_FAILURE`); (3) whether the keyword-required signatures leave a caller without the keyword; (4) whether the triage of the `test_vlm_diagnostic` failure holds. Plan: read the delta, scan every call site by AST, run the changed suites and three mutants, then answer items 1-7. Finish line: every brief item has a stated result below.

## Verdict: PASS (no P0-P2). Six P3 notes, none blocks.

Both P2s of review B (call cap bound to a typed ledger, untested paid loops) are fixed and tested; both earlier survivors die. All four P3s of review A are fixed. Residuals are P3.

## 1. Per-finding status (decision 130: sibling forms probed)

| Finding | Status | Proving test | Sibling forms probed |
|---|---|---|---|
| B-F1 P2 cap counts an operator-named ledger | **Fixed** | `test_the_ledger_is_never_an_argument_and_an_unknown_route_is_refused`, `test_a_cap_above_the_profile_window_is_refused_before_any_call` (both scripts), `..._stops_when_the_profile_ledger_file_is_absent_after_a_case` / `..._after_a_call` | The path now comes from `claude_ledger_path(resolved)` = `resolve_claude_storage(...)["claude_call_ledger"]`; `ClaudeCallLedger.__init__` builds its file with the same expression (`paths.resolve(settings.path.replace("\\","/"), approved_directories={"runs"})`, `claude_call_ledger.py:242`), so cap and booking name one file. The live script forces `--concurrency 1` on the claude route (`fold_risks_live.py:769`), so `calls_used + 2` cannot be overshot by in-flight cases. Probe loop is sequential. Local routes compute `ledger_path` but pass `None` to `record_preregistration` and read no ledger (`ledger_counts(None, ...)` returns `{}`). **Not fixed, outside the diff:** `planner_only.py:352` keeps the typed `--claude-ledger` (see N6) |
| B-F2 P2 paid loops untested | **Fixed** | live: `test_the_claude_loop_stops_when_one_more_case_could_pass_the_cap`, `..._runs_every_case_while_each_one_fits_the_cap`, `test_the_local_loop_stops_on_a_cloud_call_and_sends_none`; probe: `test_the_claude_loop_stops_before_a_call_the_cap_no_longer_allows`, `..._counts_one_booked_call_per_check_and_runs_every_item` | Loops run through the real `LIVE.main` / probe `run` with a labelled planner double; the preregistration file is asserted to exist before the first planner call. Implementer's M1 (cap check) and M2 (`+2`) both killed; I did not rerun them (decision 124) |
| B-F3 P3 pre-registration by mtime | **Partly fixed (process only)** | `test_an_unlisted_set_is_refused_before_the_profile_is_read`, `test_every_listed_fixture_matches_its_file_and_names_its_set_id`, `test_a_listed_sha_under_another_set_id_is_refused` | Future runs: both scripts refuse an unlisted sha before the profile is read and write sha256, set id, route and stamp before the first call. The five historical fixtures are listed in the same commit that follows their calls, so the list proves nothing about their order; nothing checks that a new fixture was committed before its first call (N4) |
| B-F4 P3 G1/G3/G4 do not discriminate | **Partly fixed** | docs only | Section 10a and the task file say it. `configs/README.md` and the overlay header still say "15-case end-to-end G1-G4 pass" (N3) |
| B-F5 P3 scorer ignores `role == "order"` | **Fixed** | `test_a_row_that_is_not_an_order_reading_is_not_counted_as_taken_as_expected` | `depiction_answered_order` and `order_answered_order` already test the role |
| B-F6 P3 gate by hand | **Fixed** (human gate replaced by a written record) | `test_the_gate_applies_the_registered_rule_and_never_passes_an_incomplete_run` (boundaries), `test_a_record_that_is_not_a_complete_passing_probe_four_run_refuses_the_render` (9 cases incl. other probe, wrong sha, route `claude`, stopped, FAIL, INCOMPLETE, PASS with incomplete run, none_registered, null), `test_the_command_line_renders_with_the_fold_check_only_on_a_passing_record` | `--fold-check-record` without `--fold-check` is refused; path must be under `runs/` through `relative_path`; the record is a file an operator could write by hand, so this stops mistakes, not forgery (acceptable, same as every other record) |
| B-F7, B-F8, B-F9 P3 | **Fixed as notes** | `test_the_only_prompt_shared_by_the_probe_fixtures_and_set_one_is_the_noted_copy`; docstrings | n/a |
| A-F1 P3 marker changes bytes | **Fixed by decision** (see item 2) | `test_an_edit_job_ledger_carries_the_marker_whatever_the_check_mode`, `test_a_generation_ledger_omits_the_marker_so_its_bytes_are_unchanged`, `test_the_marker_is_part_of_the_ledger_digest` | digest-pin suites unchanged |
| A-F2 P3 model plan may carry `edit_job` | **Fixed** | `test_a_model_reply_naming_the_edit_job_marker_is_refused_as_an_extra_field`, `..._without_the_marker_validates_and_carries_none`, `test_the_owned_fields_are_exactly_the_fields_the_model_facing_schema_hides` | Of the 13 `AuditPlan.validate_payload` call sites in `src`, the model-reply one (`audit_service.py:513`) is moved; the three in `audit_service` (635, 735, 828) validate `assemble_audit_plan(...)` output (application data); the others read stored or operator plans. Wiring is proved only by a source-text test (N2) |
| A-F3 P3 `None` as off and as forgot | **Fixed** | `test_the_order_check_argument_has_no_default` (4 targets), `test_omitting_the_verdicts_is_a_type_error_not_a_silent_flag_only_fold` | AST scan of `src`, `tests`, `scripts`, `tools` for the four callees: 61 calls, one without the keyword (the refusal test itself); the five `**arguments` sites carry `order_verdicts` in their dict. Production callers (`requirement_planner` x2, `merged_vlm_service`, `requirement_runtime`, `prompt_enhancement`, `reviewed_ledger`, `vlm_diagnostic`) all pass it |
| A-F4 P3 fold digest unchecked | **Fixed** | `test_a_fragment_naming_a_digest_no_attempt_completed_is_refused`, `..._with_no_attempt_at_all_is_refused`, `test_a_check_that_did_not_complete_cannot_back_a_fragment`, `test_an_event_dropped_after_a_completed_check_must_name_it` | See the regression argument below |

**Regression argument for the new ledger validator** (`requirement_ledger.py:948-960`, error becomes `DOMAIN_FAILURE`, so a false refusal would downgrade a real plan). A fragment gets a digest exactly when `order_verdicts.response_sha256` is set, and the same run sets a `completed` `OrderCheckEvidence` with the same sha on the attempt (`run_order_check`, `fold_order_check.py:403-408`); all other outcomes (`provider_failure`, `deadline_exceeded`, `too_many_candidates`, `provider_unsupported`) carry no sha and return empty verdicts, which drop nothing. The "must name it" branch needs a flag-only `edit_verb_event` drop beside a completed check of another attempt: a flag-only drop requires an `edit_command` provider event, and `planner_order_candidates` contains every such event, so any attempt with a drop-able event runs the check (or records it unsupported, which drops nothing). I found no sequence (repair after a completed check, escalation to Claude after a local check, failed repair check) that reaches the error with a legitimate fold. `reviewed_ledger`, `prompt_enhancement` and `vlm_diagnostic` pass `None`, so they build no digest.

## 2. A-F1: keeping the `edit_job` marker is sound

`edit_job` is `Literal["edit-v1"] | None`, omitted at `None` (`exclude_if`), set only from `edit_instruction`, which only the Images Edit entry sets (`correction_jobs_api.py:434` rejects a mismatch). Its reader (`requirement_ledger.py:2700`) grants the replaced-entity exemption to a negative that carries the planner's `requested_edit` flag only when the job is an edit job. Without an application-owned marker, a model-set flag on any job could grant that exemption, so the marker is the third binding of decision 562's design and cannot depend on `edit_fold_check`. Generation ledgers and plans omit the key and keep their bytes; the digest-pin suites pass unchanged (implementer; the AST scan and `test_ledger_fold_carrier`, `test_fold_order_replay` pass here). Cost: edit-job ledgers differ from base by that one key, and stored plans without it lose the exemption (fail closed: more review, never a wrong pass). With A-F2 the model can no longer re-inject it. Sound.

## 3. Test change in `test_merged_vlm_escalation_config`: a real fix, hides no defect

`haiku-planner-fold-check.example.yaml` is a fragment (no `schema_version`) with `claude.escalation: {enabled: false}` and no roles, the same shape as `planner-effort-ab.example.yaml`, which the test already treats separately. The test's other branch requires an escalation role block that the fragment must not have (it switches the whole escalation off, so the merged role cannot be on or inherited). The new branch asserts `block["escalation"] == {"enabled": False}`, so a later edit that turns escalation on in this overlay fails. The overlay's own `claude` values (planner_primary on, audit and verification off, 60-call window, `repair_attempts 0`, `sdk_max_retries 0`) are bounded and checked by `test_haiku_planner_fold_check_overlay` (passes). The failure was a test that had never seen the overlay committed in 91ee0459. Pass (`test_merged_vlm_escalation_config.py` in the 350-test call below).

## 4. Triage of `test_vlm_diagnostic.py::test_provenance_cancellation_waits_without_double_settlement[True]`

I could **not** reproduce "fails alone, also in the root checkout". Run once each, serial (`-n 0`), through `test_slot.py`: worktree (`PYTHONPATH` worktree `src`) 2 passed in 6.8 s (`[False]` and `[True]`); root checkout (`HEAD 45b93598`, root `src`) 2 passed in 7.7 s. The delta touches none of the test's code path (no `gemini_*`, `vlm_diagnostic` or ledger module is in the 54 files). The failing assertion `await asyncio.to_thread(entered.wait, 2)` is a 2-second thread-start wait, so the test is load-sensitive on Windows, not deterministically red. Verdict: **pre-existing flake, not from the diff, not a defect to fix here.** Ubuntu CI: green is the likely result (no Windows thread-pool contention, same code as every earlier green CI), but a 2 s wall-clock wait can still flake under a loaded runner; if it does, the first action is a rerun, not a code change. The other two triaged tests (`test_count_attestation`, `test_correction_review_operator`) I did not rerun.

## 5. Regressions, paid-call caps, configuration audit

- **Paid-call caps:** every paid loop has a cap that is a validated CLI value, bounded by the loaded profile's lowest planner window (`planner_call_ceiling`), checked before each call/case, with an absent-ledger stop. No paid loop without a cap. The Vast `--fold-check` path makes no call. The overlay's 60-call window is an example value (`configurable`).
- **Configuration audit (fix round 1):** rows are complete and consistent with the code. `FOLD_GATE_PROBE_ID` / `FOLD_GATE_PROBE_SHA256` are `artifact-bound` (identity of the pre-registered fixture), and a test pins the sha to both the list and the file bytes. `APPLICATION_OWNED_PLAN_FIELDS` and `edit_job` are `protocol-bound`. `--fold-check-record` is an input path. No profile key changed. Classification of retained literals: no `defect`.
- **Docs:** `configs/README.md` and section 10a show the new flag and the record; the removed `--claude-ledger` appears nowhere in current docs except the untouched `planner_only.py` (N6).
- **Not reviewed in depth:** `ruff`/`mypy` (implementer ran them once; the PM fixed four E501 lines; I did not rerun flake8).

## 6. Findings

| # | Sev | Where | Finding |
|---|---|---|---|
| N1 | P3 | `fold_risks_live.py:158-164` (`planner_call_ceiling`) | No test pins the "lowest of the two limits" rule. Mutant M1 (`min` to `max`) survived 103 tests. In a profile whose `role_limits.planner` is below `max_successful_calls`, a cap above the role limit would pass the pre-check (the provider's own ledger still refuses the call, so no overspend). Fix: one test with `max_successful_calls=10`, `role_limits.planner=3`, cap 4 refused. |
| N2 | P3 | `audit_service.py:513`, `test_fold_risks_fix1.py:67-72` | The wiring of `validate_model_reply` into the full-audit stage is proved by a source-text window test only; M2 (revert to `validate_payload`) is killed only by that text test. No behavioural test sends a model reply with `edit_job` through `QwenAuditService`. Fix: a service-level test with a client double replying with the key. |
| N3 | P3 | `configs/README.md` (edit fold check paragraph), `haiku-planner-fold-check.example.yaml` header | Both still report "15-case end-to-end G1-G4 pass" (the overlay adds "G1 evidence is thin"); only section 10a states that the rerun did not discriminate and the adoption rests on probe 4 alone (B-F4). Fix: the same sentence in both. |
| N4 | P3 | `fold_risks_preregistered.json`, `record_preregistration` | Pre-registration order is checkable only by git history after the process rule "commit the fixture to the list before its first paid call"; no code compares the list's commit to a call. The five existing fixtures were listed after their calls. |
| N5 | P3 | `test_vlm_diagnostic.py` (unchanged) | Load-sensitive 2 s thread wait (item 4). Not from this task. |
| N6 | P3 | `planner_only.py:352` and the other `r3_a0` harnesses | Same typed-ledger pattern as B-F1 remains (the implementer named it and left it). Impact: a wrong path blinds `--max-calls`; the profile's window limit still stops the spend. A separate task if these harnesses get a paid run. |

## 7. Mutants (3, scratch copy, decision 110; all three applied at once, failures attributed by test name)

Focused files: `test_fold_risks_fix1.py`, `test_fold_risks_live_analysis.py`, `test_fold_risks_probe.py` (the scratch copy has no `.git`, so `tests/support/tracked_configs.py` was changed in the scratch copy only to walk the tree). Result: 2 failed, 103 passed.

| # | Change | Result |
|---|---|---|
| M1 | `planner_call_ceiling`: `min(limits)` to `max(limits)` | **SURVIVED** (N1) |
| M2 | `audit_service.py:513` back to `AuditPlan.validate_payload` | KILLED, only by the source-text test `test_the_full_audit_stage_validates_a_reply_through_the_model_reply_boundary` (N2) |
| M3 | ledger validator: "must name it" branch disabled (`elif False and ...`) | KILLED by `test_an_event_dropped_after_a_completed_check_must_name_it` |

## 8. Checks run (4 pytest calls, foreground through `test_slot.py`, `.venv`, worktree `src`, private basetemp under `.tmp/review-delta/`)

| Call | Set | Result |
|---|---|---|
| 1 | `test_vlm_diagnostic.py::test_provenance_cancellation_waits_without_double_settlement` (worktree, `-n 0`) | 2 passed |
| 2 | mutant run (above) | 2 failed (kills), 103 passed |
| 3 | the same triage test in the root checkout (root `src`, `-n 0`, no cache or bytecode written) | 2 passed |
| 4 | `test_vast_flow_profile`, `test_merged_vlm_escalation_config`, `test_haiku_planner_fold_check_overlay`, `test_fold_risks_fix1`, `test_ledger_fold_carrier`, `test_fold_order_replay` (`-n 2`) | 350 passed, 1 skipped (symlinks unavailable) |

Own script: AST scan of the four newly keyword-required callees over `tests`, `scripts`, `src`, `tools` (results in item 1). `not_run`: configs sweep, other importer shards, digest-pin suites and `test_evidence_hash_scopes` (the delta changes no profile or manifest scope; the implementer's passes stand), Ruff, mypy, flake8, Hypothesis (no property changed), any live, paid or Windows-vs-Ubuntu run.

## Coverage

| Dimension | Status |
|---|---|
| Correctness of fixes (B-F1, B-F2, B-F5, B-F6, A-F2, A-F3, A-F4) | clean, tests named above |
| Regression in changed lines (validator, required kwargs, gate) | clean (argument and AST scan) |
| Paid-call admission | clean; N1 (test gap), N6 (sibling, outside diff) |
| Evidence binding / pre-registration | N4 (process only) |
| Marker authority (A-F1/F2) | sound; N2 (test form) |
| Configuration audit | clean |
| Tests | N1, N2; test change in escalation config is a real fix |
| Docs | N3 |
| Security / secrets | clean |
| Lifecycle / cleanup | clean; no process started, scratch removed |

## Handoff

- **Current status:** delta review finished, PASS. No P0-P2.
- **Already done:** items 1-7 above.
- **Next:** the PM may take N1-N3 as one small test-and-docs change or leave them as residual; N4-N6 are process or separate tasks. The Ubuntu CI is the full run; if `test_vlm_diagnostic` flakes there, rerun it before touching code.
- **Must not be repeated:** the suites above on these bytes; the triage of the `test_vlm_diagnostic` test.
