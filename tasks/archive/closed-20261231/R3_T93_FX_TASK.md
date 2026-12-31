> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 T93-FX: test-only fixture clusters C04, C06, C09, C18, C28, C31, C32, C33 (R-261 close-out)

Source: [CI triage](R3_CI_TRIAGE_93_TASK.md) rows C04 (5 nodes), C06 (3), C09 (2), C18 (1), C28 (1), C31 (1), C32 (1), C33 (1) per OS, base CI 45036391896. All eight are classified as missing or wrong test fixtures (missing CLI argument, missing ledger declarations, invalid listener fixture, ledger identity mismatch, relabelled v1 dump, bare text reads, fake missing a keyword, structural instead of trusted ledger).

Goal: each of the 15 nodes reaches the assertion it was written for, with an honest fixture, and passes; no assertion weakened, no production refusal relaxed, no source or config edit. A node that still fails with an honest fixture is reported as a possible product defect (file:line), not patched.

## Step 0 (decision 336)

### Unknowns and failure modes

- CI 45036391896 recorded 15 failures on each OS for these eight clusters. The first failing check is known from triage. The corrected fixtures and sibling outcomes are unmeasured. A fixture that passes an early gate can expose a separate product defect at the next check.
- C06 needs a complete extracted ledger with an independent `needs_review` coverage verdict. C33 needs trusted coverage that survives serialization. Using the same trust state for both would exercise the wrong fork branch. C18 also needs the exact ledger identity bound into the frozen bundle.
- C09's wrapped error hides the first projection failure. The external fixture must pass the exact bounded projection admission on both routes before the managed-only refusal can count. C28 must use real v1 fields and observations bound to the upgraded ledger's actual requirement IDs.
- Full-file selection already includes the separate C12 `linux-h200+arm412` digest-pin failure in `test_hardcode_profile_migration.py:31` on the triage base. Some files have loopback-only socket tests (`test_vast_host_runtime.py:962,1080`). Slot wait duration, local platform skips and current pin outcomes are unmeasured.

### Ranked questions and proposed answers

1. **How do we prove the intended branch?** Validate the fixture at the preceding boundary, assert the needed coverage or identity state where useful, and keep the original terminal assertions. If a target still fails with valid inputs, record observed versus expected with the boundary's file and line, then stop on that node.
2. **What happens if the batch reports a separate failure?** Keep the requested changed-file and sibling coverage, quote the result and report unrelated failures separately. Leave C12 pin bytes and assertions intact. Treat the isolated loopback tests using owned dummies as local tests under the offline run limit. If the host refuses those binds, record them as unavailable.

### Research required before code

- Trace the exact parser and projection inputs, the two fork trust states, the v1 disk shape, the shared bundle identity, and the stop double's named parameters. Use the worktree's project-owned contracts and the recorded CI evidence. Confirm fixture preconditions locally after approval. No external API, model, or dependency change is needed.

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Which failures are in scope? | [CI triage](R3_CI_TRIAGE_93_TASK.md) rows C04, C06, C09, C18, C28, C31–C33 and exact node index, CI 45036391896 on `f77dbde1` | Rows and node details | Eight clusters and 15 named nodes per OS. | Experiment (recorded CI) |
| Which boundaries must the fixtures reach? | Worktree `scripts/r3_e2e/run_generation_e2e.py:2195`, `src/image_correction/images_edit_served_evidence.py:1094–1104`, `src/image_correction/vast_host.py:2230,2245` | Targeted source and test excerpts | Required float argument, bounded `LocalEditorSettings` projection followed by the managed-listener gate, and two explicit stop keywords. | Source-verified |
| What ledger shapes are distinct? | Worktree `src/image_correction/requirement_ledger.py:1053–1079,1601–1645`, `src/image_correction/reviewed_ledger.py:149–167`, `tests/support/model_ledger_fixtures.py:41–77`, `tests/unit/test_auto_reference_stage.py:408–436` | Targeted source | V1 rejects later fields. Terminal success requires complete extraction and review-needed coverage. The annotated model double declares atomicity and coverage. The reference harness binds the supplied ledger's digest. | Source-verified |

### Configuration impact

None. The later change supplies test-owned values through existing CLI, projection, ledger and stop-double inputs and adds UTF-8 to two test reads. Schemas, profiles, provider, device, resource, timeout and lifecycle behavior stay governed by the existing runtime contracts. Classify fixture literals as `test-only` in the build audit.

### Plan

1. C04 supplies an explicit positive probe timeout through the existing parser helper and the two standalone argv lists. C09 removes the managed-only cadence from both external projections, validates each with the same type, depth and context as the consumer, and retains the exact managed-only refusal and no-server assertion. C31 names UTF-8 in both reads. C32 uses a keyword-only recording stop double and verifies both configured grace and cadence while killing only the process the test launches.
2. C06 supplies a complete model reply for a fully represented prompt and preserves the three real attempt sequences. Validate `COMPLETE` and `NEEDS_REVIEW` together before testing advertised sources. C33 uses the existing explicitly annotated model fixture in the scoped audit-failure branch of `plan_unit` and checks trusted coverage after the serialized round trip. C18 binds one model-authored ledger to the auditable request and frozen bundle, passing it explicitly to `_gate_stage` while preserving its default path for siblings. C28 authors an explicit legacy field set from the v1 contract, with no later fields, and binds observations to the upgraded ledger's IDs without changing its forgery checks.
3. Sweep the callers and adjacent negative controls below. Include the brief's `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins` and `changed_module_importers` sets. Use tracked profile-load coverage in `test_config.py:2633` and the profile sweep guard, applicable digest pins including `test_hardcode_profile_migration.py`, and all changed test-helper importers. Confirm the exact selections before launch.
4. After approval, preflight the canonical venv and worktree `image_correction` import. Execute one foreground baseline batch of changed test files and class-sweep siblings via `.tmp/t93fx/run.ps1` and the root `test_slot.py`, `-n 2 -p no:cacheprovider`, with an outer command timeout of at least 60 minutes. Keep scratch and pytest temp under `.tmp/t93fx`, and leave a slot wait uninterrupted. Use `ruff check`, `ruff format --check` and `flake8` on changed Python files. Kill three scratch-copy fixture mutants through the same limiter with focused nodes (C04 omit the timeout, C09 restore the managed cadence, C33 restore the structural ledger). Verify the tests fail for the intended reason. Remove owned scratch and leave the candidate uncommitted for PM integration.

### Class sweep (pre-edit locations)

| Cluster | Changed fixture or callers | Siblings to run with unchanged call sites and assertions |
|---|---|---|
| C04 | `tests/unit/test_r3_vast_job_sets.py:865` shared helper for calls at 793, 800, 805, 832, 889 and 895. Standalone argv at 810 and 907 also changes. | `tests/unit/test_r3_e2e_generation_driver.py:1265,1314` and `tests/unit/test_r3_vast_job_sets.py:309,318`. |
| C06 | `tests/unit/test_wp8_evaluation.py:1868–1882` terminal fixture branch only. | `tests/unit/test_wp8_evaluation.py:1809` variants `complete`, `missing_attempt`, `timeout`, `nonplanner`, `bad_provider`, `outage`, `unhashed`. |
| C09 | `tests/unit/test_b3_tls_qualifier.py:1303,1353` external helper and its one call site, exercised by both route parameters. | `tests/unit/test_b3_tls_qualifier.py:1333` both routes' `external_flag_only` and `listener_budget` variants. |
| C18 | `tests/unit/test_correction_gate_prior.py:177–187` target and `tests/unit/test_auto_reference_stage.py:408` harness signature/body. | Prior controls at `tests/unit/test_correction_gate_prior.py:104,128,140,152`. Default harness callers at `tests/unit/test_auto_reference_stage.py:529,542,555,566,591,630,783`, `tests/unit/test_auto_reference_failure_label.py:46`, `tests/unit/test_edit_rewrite_gate.py:618` and `tests/unit/test_merged_vlm_gate_wiring.py:327,343,373`. |
| C28 | `tests/unit/test_requirement_reconciliation.py:70–75` legacy case only. | Legacy guard in `tests/unit/test_reviewed_authorizations.py:304` and independent v1 coverage in `tests/unit/test_requirement_ledger.py:44`. |
| C31 | `tests/unit/test_hardcode_profile_migration.py:24` shared module input and `tests/unit/test_wp8_residency.py:244` direct read. | Module consumers in `tests/unit/test_hardcode_profile_migration.py:31` retain all pin assertions, including the separately triaged C12 row. `tests/unit/test_text_encoding_guard.py:35` detector control. |
| C32 | `tests/unit/test_vast_host_runtime.py:300–304` test-local stop double, with assertions in the same test. | `tests/unit/test_vast_host_runtime.py:337` grace arithmetic and `:2077` real owned-process stop where supported. |
| C33 | `tests/unit/test_wp8_evaluation.py:443–462` audit-failure fixture branch. Callers at `:1708,1982` get the corrected ledger bytes. | Remaining `plan_unit` calls at `tests/unit/test_wp8_evaluation.py:801,823,863,1039,1646,1697,1732,1898,1931,2007,2093,2272,2274`, `tests/unit/test_wp8_live.py:739,939,973,1005,2320,2985,3040`, `tests/unit/test_wp8_report.py:211,311,823,824`, and `tests/unit/test_wp8_review_classes.py:487,516`. The C06 `nonplanner` variant remains a negative control. |

### Finish line for the build turn

Quote the batch's actual counts, all 15 node results below and the class-sweep results. Report any still-failing target with the first proven failing check and file/line, and separately list any pre-existing, skipped or unavailable check. Report three mutant outcomes, exact formatter output, lint results and scratch cleanup. CI on an OS that was not run locally remains unmeasured until CI runs.

- C04 `tests/unit/test_r3_vast_job_sets.py::test_a_generation_run_with_an_approval_is_refused` — **passed**
- C04 `tests/unit/test_r3_vast_job_sets.py::test_a_generation_run_with_the_subset_flag_and_no_approval_is_refused` — **passed**
- C04 `tests/unit/test_r3_vast_job_sets.py::test_an_edit_run_without_an_approval_is_refused_before_any_service` — **passed**
- C04 `tests/unit/test_r3_vast_job_sets.py::test_main_refuses_an_edit_template_with_the_closed_code` — **passed**
- C04 `tests/unit/test_r3_vast_job_sets.py::test_the_subset_flag_needs_an_approval_and_does_not_skip_the_approval_check` — **passed**
- C06 `tests/unit/test_wp8_evaluation.py::test_fork_expectation_advertises_only_proven_ledger_failure[reevaluation_terminal]` — **passed**
- C06 `tests/unit/test_wp8_evaluation.py::test_fork_expectation_advertises_only_proven_ledger_failure[repair_terminal]` — **passed**
- C06 `tests/unit/test_wp8_evaluation.py::test_fork_expectation_advertises_only_proven_ledger_failure[single_terminal]` — **passed**
- C09 `tests/unit/test_b3_tls_qualifier.py::test_rehashed_listener_tampering_is_refused_through_composition[flux2-klein-images-edit-external_listener]` — **passed**
- C09 `tests/unit/test_b3_tls_qualifier.py::test_rehashed_listener_tampering_is_refused_through_composition[qwen-image-2048-images-edit-external_listener]` — **passed**
- C18 `tests/unit/test_correction_gate_prior.py::test_planner_retrieval_and_downloads_are_all_skipped_end_to_end` — **passed**
- C28 `tests/unit/test_requirement_reconciliation.py::test_upgraded_ledger_stays_at_review_even_with_new_hash_observations` — **passed**
- C31 `tests/unit/test_text_encoding_guard.py::test_no_bare_text_read_or_write_in_the_project` — **passed**
- C32 `tests/unit/test_vast_host_runtime.py::test_terminate_grace_override_reaches_the_overrun_stop` — **passed**
- C33 `tests/unit/test_wp8_evaluation.py::test_fork_and_decision_files_bind_to_the_frozen_row` — **passed**

### Step 0 handoff

- **Current status** — `PLANNING`, awaiting PM approval under decision 336.
- **What was already done** — Recorded all 15 CI node IDs, fixture boundaries, class-sweep callers and build verification. This task file contains the only edit. Pytest, mutants, lint and live verification are `not_run` during Step 0.
- **What the next agent must do** — After approval, implement the test-only changes and run the stated checks, reporting each actual result.
- **What must not be repeated** — Preserve the exact refusal, binding and no-service assertions. Keep the two WP8 ledger authority states distinct. Route remaining valid-fixture failures to the PM with evidence instead of changing production behavior or pins.

## Implementation

- Step 1 — Supplied the required C04 CLI value and validated the C09 external listener with the consumer's bounded projection validator.
  C31 names UTF-8 at both reads. C32 records the exact grace and cadence passed to the owned-process stop double.
- Step 2 — Gave C06 complete model-authored extraction with an explicit review-needed verdict, and C33 trusted model-authored coverage checked after serialization.
  C18 shares one ledger across bundle and prior material. C28 uses explicit v1 wire fields and observations bound to the upgraded ledger.
- Step 3 — Started the single foreground baseline with `& '.tmp/t93fx/run.ps1' -Phase Baseline`. It confirmed Python 3.12.10, pip 25.0.1 and the worktree `src/image_correction/__init__.py` import.
  Two workers completed after the slot wait. The baseline summary and separate failures are recorded below.
- Step 4 — Ruff, Ruff format and flake8 passed on nine changed files.
  Mutation testing was deferred in the build turn. Removed `.tmp/t93fx` after a scoped retry for a read-only test-owned Git object. The retry removed 943 files and 4,962,062 bytes (0.0050 GB). The original total footprint is unmeasured.
- Step 5 — Ran the C04, C09 and C33 scratch mutants against the fixture commit `083044f3` identified by the PM.
  All eight selected nodes failed in the three expected-failure runs. Two mutants matched the predicted failure site. C33 failed at the earlier completeness assertion.

### Configuration audit

The delta is test-only. No new service, backend, profile setting or operational default was added. The row outcomes are recorded with the baseline results.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| C04 test CLI probe timeout | Existing `--gpu-probe-timeout-seconds` | Required float parser argument at `scripts/r3_e2e/run_generation_e2e.py:2195` | Local test argv supplies `15` | Five targeted explicit-value nodes and the omitted-argument mutant | `test-only` |
| C09 external listener cadence | Existing `LocalEditorSettings.worker_memory_poll_seconds` | Bounded evidence projection validates external shape before composition refuses external provenance | Synthetic projection sets the managed-only field to `None` | Two external nodes, adjacent budget and flag-only controls, and the retained-cadence mutant | `test-only` |
| C06/C33 extraction status and trust | Ledger evidence, no profile field | Planner payload binding and ledger validation distinguish review-needed and trusted coverage | Annotated synthetic model replies | Three terminal variants, nonplanner control, trusted audit-failure node and structural-ledger mutant | `test-only` |
| C18 frozen bundle identity | Prior and bundle evidence, no profile field | Existing ledger digest binding | One model-authored test ledger | End-to-end prior path and wrong/untrusted prior controls | `test-only` |
| C28 v1 upgrade and observation binding | Legacy ledger wire shape, no profile field | V1 schema, coverage upgrade guard and requirement-ID/digest binding | Explicit v1 wire fixture | Reconciliation test exercises upgraded and forged values; stored review legacy controls refuse authorization | `test-only` |
| C31 decoding | Two test file reads, no profile field | Explicit UTF-8 and static encoding guard | Test JSON fixture and source inspection | Encoding guard positive control and whole-project scan | `test-only` |
| C32 stop grace and polling cadence | Existing Vast host `vram.terminate_grace_seconds` and `vram.watch_interval_seconds` | Existing host-profile parser and stop-call keyword boundary | Synthetic override `7.5` and `0.02` | Overrun stop test plus grace arithmetic and invalid-profile field tests | `test-only` |


### Completion report

- **Work completed** — Repaired eight fixture clusters across nine test files. All 15 named target nodes passed on Windows.
- **Result and evidence** — One foreground CPU unit/mock-contract baseline, exit 1. Pytest reported `4 failed, 2601 passed, 3 skipped, 1 xfailed, 1 warning in 5175.19s (1:26:15)`. The four failures match the separately triaged C11, C12 and C34 nodes.
- **Important changes and reasons** — C06 explicitly separates complete model extraction from coverage trust. C28 adds newer coverage evidence to the forged input so it reaches the existing upgrade-marker refusal.
- **Problems, risks and remaining work** — The build-turn step budget deferred mutants to the follow-up recorded below. Ubuntu CI, GPU, model/provider calls and live quality/performance are `not_run`.

#### Commands and selection

- `& '.tmp/t93fx/run.ps1' -Phase Baseline` used canonical Python 3.12.10 and pip 25.0.1. The launcher confirmed import from the worktree `src/image_correction/__init__.py`.
- The wrapper ran `<canonical-python> -B <root>/tools/agent-workflow/test_slot.py -- <canonical-python> -B -X faulthandler -m pytest -p no:cacheprovider -o pythonpath=<worktree>/src -n 2 -v --basetemp <worktree>/.tmp/t93fx/pytest-baseline --junitxml <worktree>/.tmp/t93fx/baseline.xml`. Selection was the following 44 `tests/unit/` modules and three node selectors.

  - test_a3_synthesized_placement, test_auto_reference_execution, test_auto_reference_failure_label, test_auto_reference_frozen_bundle, test_auto_reference_stage, test_b3_response_boundary, test_b3_tls_qualifier, test_b3_wire_lifecycle
  - test_b3_wire_ownership, test_config_key_effect, test_correction_gate_prior, test_correction_in_process_submit, test_correction_negation_judgement, test_edit_rewrite_gate, test_evidence_hash_scopes, test_generation_correction_adapter
  - test_hardcode_profile_migration, test_json_depth, test_merged_vlm_gate_wiring, test_merged_vlm_references, test_merged_vlm_references_premortem, test_model_text_reader_cloud, test_out_of_region_passes, test_r3_e2e_generation_driver
  - test_r3_vast_job_sets, test_reference_multipass_a2, test_reference_pass_execution, test_requirement_reconciliation, test_stale_evidence_638, test_support_preview_wp8, test_text_encoding_guard, test_tracked_config_sweep
  - test_vast_host_runtime, test_vlm_gaps_1a_judge_stage, test_wp8_dependencies, test_wp8_editor_comparison_script, test_wp8_evaluation, test_wp8_live, test_wp8_live_io, test_wp8_live_process
  - test_wp8_live_runtime, test_wp8_report, test_wp8_residency, test_wp8_review_classes
  - `tests/unit/test_config.py::test_b3_acl_all_tracked_runtime_profiles_still_load`
  - `tests/unit/test_requirement_ledger.py::test_v1_ledger_is_explicitly_upgraded_to_review`
  - `tests/unit/test_reviewed_authorizations.py::test_stored_review_legacy_version_never_resolves`

- `& '.tmp/t93fx/run.ps1' -Phase Lint` ran `ruff check --no-cache`, `ruff format --check --no-cache` and `flake8` across all nine changed files. Ruff check reported `All checks passed!`. Ruff format reported `9 files already formatted`. Flake8 exited 0.

#### Class-sweep outcomes

| Cluster | Sibling outcomes |
|---|---|
| C04 | Job sets: 91 passed, one private fixture skip. Generation driver: 118 passed. |
| C06 | All seven adjacent proof cases passed. |
| C09 | All four adjacent budget and flag-only controls passed. |
| C18 | The five direct caller and prior-control files: 128 passed, one separate accent-copy xfail. Two broader importer failures reproduce C11. |
| C28 | All six reconciliation cases and all three adjacent legacy controls passed. |
| C31 | Both encoding guards and all 48 residency cases passed. Profile migration: 17 passed and the separately triaged C12 pin failed. |
| C32 | Three grace arithmetic controls passed. The POSIX-only live process-group control was skipped on Windows. |
| C33 | The four plan-unit consumer files: 479 passed and the separate C34 freeze case failed. |

- The configuration profile set passed 18 tests. Config key effect passed 24, evidence hash scopes passed 96 and JSON depth passed 150. The migration file covered digest pins. The selection above includes the changed-helper importers.

#### Separately triaged failures

- C11 `tests/unit/test_generation_correction_adapter.py::test_spy01_spy02_spy03_correction_never_plans_retrieves_or_downloads` — `negation_scope_unproven` left `bundle_sha256` as `None` at line 936.
- C11 `tests/unit/test_generation_correction_adapter.py::test_exp01_an_expired_bundle_is_text_only_capped_and_not_retrieved` — `negation_scope_unproven` preceded `frozen_bundle_expired` at line 970.
- C12 `tests/unit/test_hardcode_profile_migration.py::test_only_the_explicit_worker_cadence_changes_the_profile_pin[linux-h200+arm412]` — observed `3af14c14ba25db04ad60f908a4975a7b94eb05e23894b5b31f4c5119ee1ed6f7`, pinned `1e96838d76a4ec661353e51c2733592415cae904c53ddce362712efacff6d3de` at line 53.
- C34 `tests/unit/test_wp8_evaluation.py::test_main_accepted_c2_example_freezes_without_a_double` — the accepted revision differs from the running revision at `src/image_correction/wp8_evaluation.py:1612`.
- Skips: one unavailable private experiment set and two Linux-only process-group checks. The accent-drop stroke-letter case was the xfail. JSON-depth tests reported one Starlette `BlockingPortal` deprecation warning.

#### Mutation status

- Ran `& '.tmp/t93fx-mut/run.ps1' -Mode Run` once in the foreground. It invoked the root `test_slot.py` for each cluster using canonical Python 3.12.10 with `-B -X faulthandler`, `-n 0 -p no:cacheprovider`, worktree `pythonpath`, and separate absolute scratch basetemps. Each run loaded the mutated scratch file and selected only the cluster's named nodes above. The Windows baseline and lint evidence were reused.

| Mutant | Pytest result | Killing assertion or error | Predicted witness |
|---|---|---|---|
| C04 removed all three fixture occurrences of `--gpu-probe-timeout-seconds` and its value | 5 failed in 4.53 s, exit 1 | `SystemExit: 2` after `the following arguments are required: --gpu-probe-timeout-seconds` | Matched in all five nodes. |
| C09 retained `worker_memory_poll_seconds` in the external listener fixture | 2 failed in 8.10 s, exit 1 | `validate_json_bounded` raised `ValidationError` with `external editor cannot claim local artifacts or execution` | Matched on both routes. |
| C33 restored `build_structured_requirement_ledger` in the audit-failure fixture | 1 failed in 10.08 s, exit 1 | `assert restored.status is LedgerStatus.COMPLETE` in `plan_unit`, line 458 | Earlier than predicted. It stopped before `assert restored.coverage_verdict is CoverageVerdict.TRUSTED`, so the runner's exact-witness check marked C33 false. The target still killed the mutant. |

- SHA-256 fingerprints matched before and after for all nine fixture files and `test_zz_measure_659.py` (10/10). `git status` was `not_run` under the assignment's Git restriction. The only edited worktree file this turn was this report.
- `& '.tmp/t93fx-mut/run.ps1' -Mode Clean` exited 0 and confirmed scratch removal after the runs exited. The measured scratch footprint was 116 files and 470,370 bytes (0.000470 GB).

## Handoff

- **Current status** — `REVIEWING`. Windows baseline, lint and the three mutant runs are complete.
- **What was already done** — Baseline 15/15 target passes. C04 killed 5/5 with the required CLI argument error. C09 killed 2/2 with external listener validation. C33 killed 1/1 at `assert restored.status is LedgerStatus.COMPLETE`, ahead of the predicted coverage assertion. Scratch was removed.
- **What the next agent must do** — Review the C33 witness and record the four separately triaged baseline failures in the PM integration decision.
- **What must not be repeated** — Reuse the baseline and mutant evidence for these bytes. Preserve the refusal assertions and the C12 pin.

## Worker completion

- Changes: Added mutation evidence to this task file. The PM identified `083044f3` as the fixture commit.
- Checks: Three mutants killed in eight selected node failures. C04 and C09 matched the predicted errors. C33 failed at the earlier completeness assertion. All 10 test-file fingerprints matched.
- Cleanup: Removed `.tmp/t93fx-mut` after the runs exited. The scratch footprint was 116 files and 470,370 bytes.
- Remaining: PM review of the C33 witness and separately triaged baseline failures.
