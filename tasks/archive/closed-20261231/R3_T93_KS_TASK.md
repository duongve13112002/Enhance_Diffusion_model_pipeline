> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 T93-KS: knowledge and store-transfer fixture clusters C01, C08, C15, C23, C24 (R-261 close-out)

Source: [CI triage](R3_CI_TRIAGE_93_TASK.md) clusters per OS, base CI 45036391896:

- C01 (24 nodes): importer index helper and rights cases omit the reader and cloud policy that `src/image_correction/knowledge_index.py:269-301` requires (`store_transfer_reader_missing`).
- C08 (2): stale expectation after decision 658: reader-off returns a structured drop (`knowledge_auto_bundles.py:1192-1201`), the two tests still expect `StoreTransferSetupError`.
- C15 (2): fixture enables automatic references with the reader off, so `scripts/r3_e2e/preflight_check.py:2187` stops before the S25 unsafe-drop reason.
- C23 (1, collection error): `tests/unit/test_int_ceilings.py:105-110` imports the removed `_MAX_PAGE_SIZE` (removed in `cd343b60`, decision 315); the bound is the configured `record_scan_limit` (`knowledge_api.py:1050`).
- C24 (1): stale identity expectation after A1 removed spelling-based inference (`eba0ce82`, decision 628); the fixture reaches the PIN gate instead of the configured identity refusal.

Goal: each of the 30 nodes reaches the assertion it was written for and passes; no assertion weakened, no production refusal relaxed; the configured-but-stale refusal of C08 and the reader-off negative control of C15 stay.

## Implementation

### Step 0 (decision 336, R-261)

**Unknowns and failure modes.** The triage reports 30 entries per OS (`24 + 2 + 2 + 1 + 1`), including one module collection error (`test_int_ceilings.py`); passing behavior is unmeasured. Adding a reader may expose a projection or rights defect. Removing the reader-off exception expectation could lose coverage of stale configured receipts. A preflight fixture can fail before S25, and an admitted curator can fail at PIN verification before the identity assertion. The class sweep may expose another consumer of a changed test helper.

**Ranked questions and proposed answers**

1. Where does a repaired fixture end and a product defect begin? Supply the validated input needed to reach the original assertion. If it still fails, stop on that node and report the production `file:line`, actual result and expected result for PM triage.
2. Which refusal should C08 and C24 prove? Preserve the reader-off structured drop and the configured-but-stale exception established by the decision-658 integration. Preserve the C24 identity assertion by configuring an explicit refused pattern under decision 628 and retain the independent PIN-owner mismatch control.
3. How is C23 counted? Record successful collection and the passing width and configured-boundary checks for the module entry. Report executable node IDs and the collection entry explicitly so the CI denominator is reproducible.

**Plan and finish checks after PM approval**

| Cluster | Fixture and assertion work | Class sweep from triage and inspection |
|---|---|---|
| C01 (24) | Use a shared, test-local fixture with `labelled_store_reader()` and explicit `transfer_allow_cloud=False` for `_index` and direct indexing cases that reach stamping. Keep the projection, accent, provenance and rights checks. | Trace calls in `test_knowledge_infor_import.py:609,702,749,758,789,848`; preserve the early rights/empty/unapproved controls at `:715,769,776`. Run the labelled stamping sibling `test_store_transfer_index.py:28`. |
| C08 (2) | Keep both committed profile loads and the reader-off check. Assert `dropped_unsafe_transfer_text` and zero sent bindings or references at the edit and generation entry points. Keep the exact configured-stale re-stamp exception. | Run `test_store_transfer_reader_off.py:65,74,88` and `test_reviewed_authorization_bindings.py:433` (separate stored-binding refusal). |
| C15 (2) | Give the S25 profile view an explicit test reader configuration. Keep `references_zero` and `all_references_dropped` under both allowlists. | Run reader-off controls in `test_store_transfer_reader_off.py:97,119` and the adjacent `test_r3_e2e_preflight.py:719`; scope any fixture overlay to the two S25 cases. |
| C23 (1 collection entry) | Replace the obsolete page-width entry with a check that the configured `record_scan_limit` is accepted and one above it is refused. Keep the native-width inventory and assertions. | Check `tests/unit/ceiling_free_int_fields.py` for references to the removed width key. Run `test_r3_audit_c34.py:577,591` and `test_knowledge_runtime.py:215` for profile validation and the former cap. |
| C24 (1) | Keep the curator ID admitted by both allowlists and add an explicit refused pattern in the test import profile. Assert `CuratorIdentityError` and its pattern refusal, zero PIN prompts and unchanged record heads. | Run `test_knowledge_curator_review.py:114,121,606` and preserve the PIN-owner mismatch at `test_knowledge_curator_pin.py:233`. |

Use the exact triage entries at `R3_CI_TRIAGE_93_TASK.md:59–86,152–157,201–206,250–259` as the acceptance list. Trace any additional consumers of changed helpers and record each `file:line` and disposition. After the import-origin assertion, run one foreground `.tmp/t93ks/run.ps1` invocation of the root `test_slot.py` with `-n 2 -p no:cacheprovider`, covering changed and sibling files plus `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest pins and changed-module importers. Quote totals and each triage result. Run three focused scratch-copy mutants through the limiter, targeting reader propagation, the configured scan boundary, and the pre-PIN identity gate. Capture Ruff, exact `ruff format --check` output and Flake8 on the changed files, then remove owned `.tmp/t93ks` scratch and leave the changes uncommitted.

**Configuration impact.** None for runtime or committed profiles. The planned tests supply a labelled reader, explicit cloud policy, a scan-limit override and a refused identity pattern through existing interfaces. Record each input and its positive/refusal coverage in the build handoff.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What lets the importer reach stamping? | `src/image_correction/knowledge_index.py:269–301`; `tests/unit/test_store_transfer_index.py:28–56` | Source | Stamping requires both reader and cloud policy. The sibling supplies a labelled reader and `allow_cloud=False`. | source-verified |
| Which reader outcome belongs to each branch? | `src/image_correction/knowledge_auto_bundles.py:1185–1201`; `scripts/r3_e2e/preflight_check.py:2187` (triage); `tests/unit/test_store_transfer_reader_off.py:65–119`; decision-658 integration `bb2d2100` (triage) | Source and triage | Reader-off drops the reference. A stale configured policy is a setup error. S25 needs to pass the reader-off admission gate first. | source-verified / documented |
| Where do page and curator refusals originate? | `src/image_correction/knowledge_api.py:1046–1052`, decision 315 / `cd343b60`; `src/image_correction/knowledge_curator_review.py:59–78`, decision 628 / `eba0ce82` (triage) | Source and triage | The route derives its maximum from `record_scan_limit`. Curator identity is checked against explicit allowlist, self-review and configured-pattern rules. | source-verified / documented |

## Steps

1. PM approved the plan and the C23 count convention.
   The test-only changes use the existing gates and preserve the original rights and identity assertions.
2. C01 shares a labelled reader and explicit local-only policy across the importer index entry points.
   C08 checks exact drops and zero sent, and C15 reaches S25 under each allowance list.
3. C23 moves three deployment values to the floor-only inventory and checks the authenticated HTTP scan boundary.
   C24 binds the refusal to an explicit configured pattern and keeps the no-prompt and unchanged-head assertions.
4. Linted the seven changed Python files and checked the import origin from the project environment.
   The single foreground Windows invocation was interrupted at the step budget after the root limiter kept it queued.

## Completion report

- **Work completed:** Updated the six target test modules and `tests/unit/ceiling_free_int_fields.py`. The C23 HTTP contract uses the existing labelled `FixedAuthorizer` so the request reaches limit validation.
- **Result and evidence:** `& '.tmp/t93ks/run.ps1' -Lint` exited 0 with lint exit codes `0 0 0`. Ruff printed `All checks passed!` and `7 files already formatted`. The final C23 delta was checked separately with the same Ruff and Flake8 commands, with exit 0 and format output `1 file already formatted`. Python 3.12.10 came from the canonical project environment.
- **Foreground command:** `& '.tmp/t93ks/run.ps1'` invoked the root `test_slot.py` with `python -B -X faulthandler -m pytest -q -n 2 -p no:cacheprovider`, worktree `pythonpath`, task-local `--basetemp`, JUnit output, and the files in the Step 0 sweep plus the importer list below. It printed the worktree `src/image_correction/__init__.py` origin and `test_slot: waiting for one of 1 test slots`. The foreground session exited 1 after interruption. No pytest output was observed and the scratch had no pytest basetemp or JUnit at the last inspection. No suite pass count is available.
- **Subsequent evidence:** The PM collected the 33-file Windows result. The fix round below records its findings and the focused rerun.
- **Reasoned sibling finding:** `tests/unit/test_knowledge_curator_review.py:606` checks the refusal code and prompt list without pinning the reason. Its allowed ID can reach the PIN gate under decision 628. The sibling was retained within the approved sweep; its pass would establish no-write behavior, with the exact identity assertion covered by C24.

### Class sweep

| Consumer | Disposition |
|---|---|
| `test_knowledge_infor_import.py:625,714,757,762,789` and the projection comparison using `_build_index` | Shared labelled-reader call. The original projection and rights assertions are intact. |
| `test_auto_bundle_outlives_job.py:45,52`, `test_auto_reference_execution.py:86`, `test_auto_reference_revocation.py:49`, `test_auto_reference_use_guard.py:63`, `test_generation_references.py:67–69`, `test_r3_prov_238.py:51`, `test_reference_multipass_a2.py:30`, `test_store_transfer_edit.py:7`, `test_store_transfer_reader_off.py:25`, `test_vlm_gaps_1a_judge_evidence.py:16` | Import unchanged helpers from the C08 edit test module. Scheduled in the blocked sweep. |
| `test_generation_pipeline_gemini_evidence.py:37` | Imports unchanged helpers from the C08 generation test module. Scheduled in the blocked sweep. |
| `test_int_ceilings.py:40` | Sole importer found for the changed integer inventory. C23 is its collection entry. |
| Step 0 triage siblings | Scheduled as named in the plan. The configured-stale and PIN-owner controls remain in place. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| C01 index stamping | `transfer_reader`, `transfer_allow_cloud` | `knowledge_index.py:269–301` requires both explicitly | `labelled_store_reader()`, cloud false | Importer positive indexing and original rights refusals; missing-reader rejection observed in source CI triage | test-only |
| C08 store-reader split | Planner `language_fields.model_text_reader` | `configured_store_transfer_policy`, `knowledge_auto_bundles.py:1185–1201` | Committed dev reader-off and test-stamped store | Both committed-profile zero-send assertions; separate stale configured-policy refusal at `test_store_transfer_reader_off.py:88` | test-only fixtures, protocol-bound outcome code |
| C15 S25 | `ProfileView.transfer_reader_mode`, `zero_reference_allowed_reasons` | Preflight reader and S25 gates | Judge-mode view and two existing reason lists | Both allowed sets refuse unsafe drop; separate reader-off controls at `test_store_transfer_reader_off.py:97,119` | test-only fixtures, protocol-bound reason codes |
| C23 page boundary and native widths | `KnowledgeApiSettings.record_scan_limit`, `public_page_size`, `public_retrieval_default_limit`, `public_retrieval_max_limit` | `config.py:6528–6533,6585–6588`; `knowledge_api.py:1050` | Test scan limit 17 and established HTTP authorizer double | HTTP 17 accepted and 18 refused; floor-only field checks; original SQLite, int32 and uint32 checks retained | test-only inputs, protocol-bound HTTP status and existing native-width bounds |
| C24 configured principal | `knowledge_curator_import.refused_identity_patterns` | `knowledge_curator_review.py:59–78` | Test profile allowlists the ID and explicitly denies its pattern | Exact pre-PIN identity error and unchanged heads; separate PIN-owner mismatch at `test_knowledge_curator_pin.py:230` | test-only pattern, principal and refusal assertions |

The fix round verified C01 and C23 on the final test bytes. The earlier PM run covers C08, C15 and C24. Runtime code and committed configuration were outside the change scope.

## Fix round (R-261)

1. Reconciled the ceiling-free inventory with `RequirementPlannerSettings`. Two fields are explicitly retired in `config.py:5348–5417`; this removes four obsolete executable cases.
   The inventory keeps its explicit active rows and native-width checks.
2. Paired the scan limit of 17 with the public-runtime page size of 7 in the validated profile and app.
   The authenticated HTTP contract still requires 200 at 17 and 422 at 18.
3. Kept the exact, unaccented and canonical-equivalent query positives. Decision 628/A1 made the FTS query an intact NFC phrase.
   The mixed phrase `hầu dong` matches neither column under `reference_retrieval.py:971–994`. It is an explicit negative control, consistent with `test_folded_lexical_retrieval.py:139–143` and `R3_AUDIT_FIX_A1_TASK.md:203`.

**Earlier PM evidence.** `t93ks-suite2.log:468–479` reports 10 failed, 2861 passed, 3 skipped in 4492.83 s across 33 files. `ks10-on-batch.log:244–250` reproduces four out-of-scope `ClaudeLedgerError` failures at base `50ed55c3`: `test_store_transfer_config.py::test_vast_haiku_preflight_uses_overridden_window_and_refuses_missing_or_spent` and `test_store_transfer_reader_off.py::test_a_malformed_window_row_is_the_named_unreadable_error` for `ValueError`, `TypeError` and `KeyError`. The base C01 trace ends at missing-reader setup. The patched PM trace reaches lexical scoring.

**Focused Windows evidence.** One foreground `& '.tmp/t93ks-fix/run.ps1'` used the root `test_slot.py`, worktree import origin, `-n 2 -p no:cacheprovider`, the two requested files and task-local basetemp, JUnit and log. Exit 0 with 943 passed and 2 Starlette deprecation warnings in 30.95 s. JUnit counted 789 passes for `test_int_ceilings.py` and 154 for `test_knowledge_infor_import.py`. The four stale cases no longer collect. The page boundary and folded query nodes passed.

**Page mutant.** The scratch copy of `knowledge_api.py:1050` changed only the records query maximum from `record_scan_limit` to `record_scan_limit + 1`. The limiter-run mutant exited 1 with one failure in 2.46 s. It passed the acceptance assertion and failed at `test_int_ceilings.py:157`, where 18 returned HTTP 200 and the test expected 422. Reader and identity mutants were `not_run` in this fix round, which requested only the page rerun.

**Static checks and cleanup.** `& '.tmp/t93ks-fix/run.ps1' -Lint` returned Ruff, format and Flake8 exit codes `0 0 0`. Ruff printed `All checks passed!` and `3 files already formatted`. The runner exited 0 and cleanup verified `.tmp/t93ks-fix` was removed. The retained [C23 executable IDs](../.tmp/t93ks-fix-c23-nodes.txt) report is 95,332 bytes. Total scratch bytes written are unmeasured. No Git commands ran.

**Class sweep.**

- `test_a2_model_intent.py:761–772`, `test_config.py:2473–2476`, `test_planner_contract_v3.py:279` and `test_c56_profile_reader.py:72` use the retired names to verify absence or refusal. `test_audit_a1_round3.py:42–44,196–197` uses them in its removal check and signature-aware frozen-baseline adapter. Retained.
- `test_knowledge_api.py:104,107` supplies the valid 100/25 profile; `:2083,2111,2447` pairs scan 7 with page 7. Its `:262,458,485,496,511,1925` pass scan 17 to the app against runtime page size 7. Retained.
- App-only scan overrides in `test_knowledge_auto_bundle_service.py:950`, `test_knowledge_concept_pool_route.py:86,231,263,287`, `test_knowledge_concept_route.py:83,221,238`, `test_knowledge_signals.py:81`, `test_r3_audit_c34.py:602` and `test_r3_depth_attempt2.py:108` are separate from `KnowledgeApiSettings` construction. `test_r3_audit_c34.py:531` uses scan 501, and `test_knowledge_runtime.py:161` checks override 999. Retained.
- The fix round ran only the two requested files. The broad profile, config-key, evidence scope, JSON-depth, digest pin and importer sets, Linux CI and live checks are `not_run` on the final patch.

**Configuration audit delta.** The planner rows follow explicit model field rejection. The page fixture uses a validated non-default pair and checks above-limit refusal. Exact and folded phrase expectations pin the protocol query behavior against test-only inputs.

### Named Windows triage results

| Cluster | JUnit source | Triage entry | Outcome |
|---|---|---|---|
| C01 | Focused | `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[None-1-indexed1]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[lab_uses0-0-indexed0]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[lab_uses2-1-indexed2]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_a_class_without_text_index_is_skipped_and_counted[lab_uses3-1-indexed3]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_canonical_projection_still_indexes_the_import_provenance` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_exact_only_index_does_not_match_an_unaccented_query` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_folded_index_finds_each_keyword_with_and_without_diacritics` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_only_semantic_text_v3_indexes_the_description[canonical_json_v1]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_only_semantic_text_v3_indexes_the_description[semantic_text_v2]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_source_evidence_whose_class_denies_text_index_is_refused` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v1_and_v2_bytes_do_not_depend_on_the_description[canonical_json_v1]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v1_and_v2_bytes_do_not_depend_on_the_description[semantic_text_v2]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[CHU\u1ed0I]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[chu\u1ed1i]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[chuoi]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[goi]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[tr\u1ea7n]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_folds_the_words_of_a_description_second_line[tran]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[folder]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[infor]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[pending]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[sha256]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[unreviewed]` | Passed |
| C01 | Focused | `test_knowledge_infor_import.py::test_v3_keeps_folder_and_locator_names_out_of_search_tokens[urn]` | Passed |
| C08 | Earlier PM | `test_auto_references.py::test_the_committed_profile_refuses_the_labelled_reader_stamp` | Passed |
| C08 | Earlier PM | `test_generation_pipeline_gemini.py::test_the_committed_profile_refuses_the_labelled_reader_stamp` | Passed |
| C15 | Earlier PM | `test_store_transfer_consumers.py::test_unsafe_transfer_drop_reaches_the_s25_preflight_gate[allowed0]` | Passed |
| C15 | Earlier PM | `test_store_transfer_consumers.py::test_unsafe_transfer_drop_reaches_the_s25_preflight_gate[allowed1]` | Passed |
| C23 | Focused | `test_int_ceilings.py` | Collected, 789 passed |
| C24 | Earlier PM | `test_knowledge_concept_labels_cli.py::test_an_agent_written_curator_id_in_both_profiles_is_still_refused` | Passed |

## Handoff

- **Current status** REVIEWING. Focused fix-round checks are complete and changes are uncommitted.
- **What was already done** Resolved three fixture groups, passed 943 focused tests, killed the page mutant at the HTTP assertion, linted three files and removed fix scratch.
- **What the next agent must do** PM reruns the 33-file selection on the final patch and records the four pre-existing Claude ledger failures.
- **What must not be repeated** Counting setup exceptions as mutant kills or matching a mixed-diacritic phrase by changing runtime query behavior.

## Worker completion

- [x] Changes: Corrected three test files in the approved fix round.
- [x] Checks: 943 passed in 30.95 s, the page mutant failed at the intended assertion, and Ruff and Flake8 passed.
- [x] Cleanup: Removed `.tmp/t93ks-fix` and retained the C23 node index.
- [x] Remaining: PM broad rerun on the final patch, with the four known baseline failures recorded separately.
