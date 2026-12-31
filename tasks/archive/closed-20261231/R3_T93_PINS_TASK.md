> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 T93-PINS: CI clusters C07, C14, C20, C27, C29

Branch `r3-t93-pins` from batch `dc235e96`. Source of the clusters: `tasks/R3_CI_TRIAGE_93_TASK.md` rows C07, C14, C20, C27, C29 (CI 45090845753 still fails them on both OS).

## Brief header (decision 336)

- **Goal:** each named node passes because the test proves the same behaviour against the reviewed code, never because a pin, oracle or scanner was loosened.
- **Done check:** Step 0 per cluster (cause, witness plan), then after approval the nodes pass with each pin move backed by a byte-exact inverse witness or a reconstruction of the old inputs compared with the unchanged digest.
- **Out of scope:** C12, C16, C19 (wait for the 672 merge), C11, C21, C30, C34 (product questions), the ratchet clusters.

## Step 0

R-261. Step 0 stops at PM approval under decision 336. The finish line for this turn is five rows with current-tree evidence, commit provenance or an explicit gap, a byte-witness plan, file scope and estimates. The later implementation finish line is all seven named node cases plus the class sweep and required test sets, with every historical pin backed by an exact witness.

### Unknowns and failure modes

- A current hash mismatch identifies drift. It does not identify the exact historical hunk. The probe reconstructed current inputs with the worktree source and canonical Python 3.12. It did not recreate unavailable historical bytes.
- C20 can fail through model schema fields, definitions, enums or generation environment. Check the pinned base and current schema using the same installed Pydantic, inspecting every decoded path and the full compact-schema digest. Never normalize away field order within arrays.
- C29 has three decoded differences. The two support leaves are typed fields, while the top-level digest binds separate raw review-bundle bytes. Historical fixture reconstruction must preserve the encoder and registry semantics. A current codec incompatibility would need a separate source disposition under the tests-only scope.
- C27 hoisting can introduce cycles, especially through generation retrieval and the shared generation fixture helpers. Analyze dependency direction and move reusable helpers to `tests/support/` when a hoist would create a cycle. Validate fresh-process imports in both orders and keep the complete scanner and self-tests.

### Questions for PM, ranked

1. Can the PM attach `e1e86e3ca`, `d33a7c19` and `8302df56` schema hunks or the exact pre/post schema bytes for C20? Use these documented anchors, identify all actual schema deltas, and retain `34fbb447…` if the narrow inverse is incomplete.
2. Can the PM attach the original C29 v2 fixture commit, the corresponding raw review-bundle bytes or construction inputs, and the C3/C4 `cd343b60` hunks? Retain the checked-in v2 pin until the old raw bundle digest and authorization bytes both reproduce. Return any production compatibility defect to PM for routing.
3. Can the PM attach exact introducing hunks for the C27 sites if per-site attribution is required? The current 32-site result is sufficient to scope a test-only import fix. Per-site commit attribution is open, with `dc235e96` the recorded failing batch anchor.

### Cluster plan

| Cluster | Current-tree cause and evidence | Introducing commit or provenance | Witness and acceptance plan | Files and estimated changed lines |
|---|---|---|---|---|
| C07 (2 nodes) | Both live fingerprint comparisons use historical IDs from `audit_a1_v27_projection.json`. Off `d0198be8… → ca43fd81…` with the old ID, `1787fdf4…` with v11. Required `39147422… → a83257da…` with the old ID, `f0b07204…` with v12. `merged_vlm_contract.py:238–252` binds the schema token/path in addition to the retained text, illustrations and mode-specific tail. | `ae6a52c2` introduced the schema adapter after baseline `eba0ce82`, recorded by the existing off inverse at `test_merged_vlm_escalation_repair.py:103–127` and A1 task lines 503–531. | Extend the same inverse to off and required. Revert only the v11/v12 ID to v09/v10 and remove the two inserted schema fields from the NUL-delimited inputs, preserving the required-mode tail in order. First reproduce both frozen digests, then independently pin the current IDs and digests. Prove each incomplete undo fails. Keep the original full-source and plan assertions and the repair identity control. | `tests/unit/test_audit_a1_round3.py`, optionally a shared test helper or the existing repair witness if reuse warrants it. About 25–45 lines. Keep the historical fixture. |
| C14 (2 nodes) | Both old assertions refer to V22 wording. `test_planner_flag_replay.py:76–83` pins the old flag wording and inline swap example. `test_planner_v7_interactions.py:262–279` calls `.index()` on old flag and clarification text and expects V22. Current V27 `requirement_planner.py:1993–2003` puts flag eligibility and refusals first, command coverage next, then written text and clarification. The prior swap example illustrated decision 561. Its semantics remain required, including the negative target, command event and unflagged new item. The literal parenthetical belongs to the historical V22 text (`prompts/vlm/requirement-planner.md:20–23,55–57`). | `cbebd5be` introduced V27/wire v13. `8b63d33b` is the related test migration with two residual pins (`R3_CI_TRIAGE_93_TASK.md:32,196–197`). | Assert the rendered flag eligibility, allowed edit kinds, exclusions, command `covered_by`, then clarification with both interpretations and the caution refusal in order. Assert V27 and wire v13, and check the JSON schema branches structurally for the flag, coverage and clarification properties, types and requiredness. Keep the saved-reply and repair refusal controls, including decision 561 semantics. | `tests/unit/test_planner_flag_replay.py` and `tests/unit/test_planner_v7_interactions.py`. About 25–45 lines. |
| C20 (1 node) | Compact sorted model-facing schema was 8,085 bytes with `5a3f1e3bbd1aa50119e3ba31499f257f87b59ab49905e6eb65b56eac48664196`. The pin expects `34fbb4471f77b74313d87fef1932135b748416da5993723e17f1db0b2cc58dad`. Current `RegionKind.enum` has four values (`existing`, `host_subregion`, `placement`, `global`), so the `editor_placed` exclusion passes separately. Exact changed schema paths remain open. | Base pin `e1e86e3ca`, documented schema-change candidates `d33a7c19` and `8302df56`, pre-audit anchor `1636b5f1` (`R3_AUDIT_FIX_C34_TASK.md:917`). PM attachment needed to attribute the byte delta. | Compare complete sorted compact schema bytes, with a structural diff of all paths and enums. Invert only the attached reviewed hunks on a scratch witness to reproduce the exact old digest before asserting a new one. If the inverse cannot be isolated, produce a test-owned historical input reconstruction with the unchanged pin. Separately enforce schema `0.5`, the region kind exclusion, and the existing count/edit-only field exclusions. | `tests/unit/test_editor_placed_plan.py`, potentially a test-only schema input fixture if reconstruction is needed. About 20–60 Python lines; fixture byte count unmeasured. |
| C27 (1 node) | Calling the production test scanner over the current test tree found 32 function-local imports of modules defining `@given`, across 16 files. CI triage reported 30. The two A1 examples are present at `test_audit_a1_model_consumers.py:210–211`. | Failing batch recorded at `dc235e96`. `b41537a4` documents the prior guard fix, and is distinct from the introducing changes. Per-import introducing commits unavailable from the current files. | Hoist acyclic imports. For cycles or modules used chiefly as support, move the needed helper to `tests/support/` and update both consumers. Run the unchanged scanner and its self-tests, import supported modules in fresh subprocesses, and run the touched importer and property tests. Replay a single local import on scratch and require the unchanged guard to report it. | The 16 `tests/unit/` files in the sweep below, plus affected importers and `tests/support/` only if an extraction needs them. About 50–100 lines for hoists before any extraction. |
| C29 (1 node) | Decoded both JSON manifests. Expected 6,295 bytes, actual 6,355; first differing byte is index 947. Exactly three JSON paths differ, listed below. The exact-byte failure is established; the old raw review-bundle field delta and codec disposition are open. | Original A3 exact pin is documented in `R3_A3_FIX_TASK.md:51,218,234`; recorded anchor `eee5738e…` precedes the fixture handoff. C3/C4 relay `cd343b60` documents the capability field (`R3_CI_FIX_B_TASK.md:6,89`), and `R3_AUDIT_FIX_C34_TASK.md:469,492` documents the explicit SAM budget. PM attachment needed to confirm the latter introducing hunk and raw bundle ancestry. | Obtain the old bundle and fixture construction bytes, recover the old raw bundle digest, then invert only reviewed hunks and reproduce all 6,295 manifest bytes. Assert both omitted/default and explicitly empty A3 field forms. Prefer historical input reconstruction against the unchanged fixture when current and historical review artifacts represent different valid input shapes. Route a codec regression to PM if exact bytes cannot be produced through the historical contract. Keep v1 ETag, registry binding and historical refusal controls. | `tests/unit/test_reviewed_authorizations.py`, test-owned historical construction under `tests/support/` or `tests/fixtures/` if warranted. About 25–70 Python lines; any fixture byte count unmeasured. |

### C29 field lineage

| Decoded JSON path | Exact observed change | Current input lineage |
|---|---|---|
| `/review_bundle_sha256` | `7251727975795303d73dbd484cda3d530d3079528c4b9249e0eab20e2e1e8ad6` → `8a9f197133f3f9f3ed23e44b7b6b124ba07f89acc17b15f3186e5392ff9fc39f` | `tests/registry_authority_fixtures.py:84` builds the synthetic review bundle. The test serializes it via `model_dump_json()` at `test_reviewed_authorizations.py:156` and `StoredReviewProbe.bind` copies the raw artifact digest at lines 113–119. The independently hashed current raw bytes equal `8a9f1971…`. Old raw bytes were unavailable. |
| `/support_request/capabilities/reference_manifest_required` | absent → `false` | Explicit capability shape from `EditorCapabilities` in `editor_contracts.py:512`. The support adapter serializes it through `_encode_authorization` at `reviewed_authorizations.py:2925–2929`. |
| `/support_request/sam_max_candidates` | absent → `32` | Explicit support budget from `SupportAssemblyRequest` in `support_assembly.py:359`, serialized by the same support adapter. `R3_AUDIT_FIX_A2_TASK.md:472` records the canonical test-owned `32`. |

### Class sweep and evidence limits

- **Projection:** `test_audit_a1_round3.py:223–227` off and required fail on measured stored-vs-current digest. The only other direct consumer of the same JSON fixture found in `tests/unit/` and `tests/support/` is `test_merged_vlm_escalation_repair.py:95–127`: measured current v11 digest matches its current literal (pass for that equality), existing off inverse and rest of node `not_run` locally. `test_merged_count_noun.py:140` compares different current template identities (pass for the measured inequality). `test_merged_vlm_references.py:262` uses a current computed hash for payload binding, `not_run`.
- **Schema:** `test_editor_placed_plan.py:398–402` exact digest fails and the enum exclusion passes in the probe. No other `34fbb447…` test pin found. Structural siblings `test_audit_plan.py:135`, `test_audit_plan_count.py:262`, `test_change_kind_plan.py:410`, `test_fold_risks_fix1.py:61` and `test_vllm_local_schema_guard.py:303` are `not_run` locally.
- **Review bytes:** `test_reviewed_authorizations.py:217` fails by the measured exact comparison. Its `:241` registry round trip, `:251` historical Qwen refusal, `:304` binding coverage and `:1007` v1 ETag control are `not_run` locally. The separate `test_auto_reference_off_golden.py:1091–1097` review-bundle digest is a recorded CI failure (C16), out of scope pending the 672 merge. It is distinct from the A3 manifest and was not rerun.
- **Lazy imports:** each site below fails the unchanged scanner on this tree. Module names omit the common `tests.unit.` prefix. All other files scanned returned zero reported sites under its existing rule. The scanner self-tests remain `not_run` locally.

| Test file under `tests/unit/` | Failing site line and imported module |
|---|---|
| `test_audit_a1_model_consumers.py` | 210 `test_generation_pipeline_runtime`, 211 `test_generation_retrieval` |
| `test_c56_model_authority.py` | 633 `test_r3_e2e_collector` |
| `test_c56_script_configuration.py` | 270 and 293 `test_e2e_label_tooling`, 313 `test_r3_e2e_generation_driver` |
| `test_claude_window_escalation.py` | 815 `test_claude_merged_escalation`, 967 `test_vlm_gaps_1b_config` |
| `test_count_refs_538.py` | 443 `test_generation_retrieval` |
| `test_g9c_configuration.py` | 110, 126 and 146 `test_cold_start_harness` |
| `test_generation_retrieval.py` | 520 `test_generation_retrieval_attacks` |
| `test_language_fields_carriers.py` | 168 `test_language_fields_runtime` |
| `test_lmf1_denominators.py` | 187 and 228 `test_lmf1_experiment` |
| `test_model_text_reader_cloud.py` | 57 `test_generation_pipeline_runtime` |
| `test_r3_audit_c34.py` | 435 `test_preservation_metric`, 753 `test_correction_api` |
| `test_store_transfer_consumers.py` | 150 `test_r3_e2e_preflight` |
| `test_store_transfer_edit.py` | 86 `test_generation_pipeline_runtime` |
| `test_store_transfer_index.py` | 74 `test_claude_window_escalation` |
| `test_store_transfer_reader_off.py` | 99 and 121 `test_r3_e2e_preflight` |
| `test_vllm_local_schema_guard.py` | 286 `test_merged_vlm_contract`, 295 `test_merged_vlm_equivalence`, 316/327/371 `test_count_removal`, 359 `test_fix282_count_reading`, 372 `test_fix282_multi_kind`, 539 `test_concept_cards` |

### Research required before code

Use the exact PM-provided patches or historical inputs for the inverse witnesses. Establish installed Pydantic version and schema serialization parameters before attributing any C20 or C29 migration. The test changes use existing project renderers, constructors and scanner entry points.

### Configuration impact

None. This turn updates only the task plan. The proposed test work observes existing runtime contracts and configuration consumers with test-owned inputs. It adds no runtime choice, default, schema setting or profile value.

## Steps

1. C07 reconstructs both frozen fingerprint inputs by undoing the template ID change and removing the adapter token and path from the exact NUL-delimited sequence.
   Both replay paths also assert the distinct current v11/v12 identities. The historical fixture stays in place.
2. C14 asserts the V27 flag rules, coverage and clarification in order, with a structural assertion over both item schema branches and the clarification declaration.
   The V22 inline swap example was illustrative. Decision 561's negative and command-event obligations and the replay cases still apply.
3. C20 checks the current model-facing exclusions, then projects out the `target_quotes` leaf added by `d33a7c19` for the original schema digest.
   The attached `8302df56` hunk changes validation logic. It does not add a schema leaf.
4. C27 hoists the 32 reported helper imports or routes them through the extracted planner fixture in `tests/support/generation_prose.py`.
   The fixture extraction breaks the retrieval/attacks import cycle. The scanner stays intact.
5. C29 exercises the default and explicit-none A3 forms separately, yielding eight requested node cases across all five clusters.
   It validates the current encoder and reconstructs the frozen manifest using the A3 ledger inputs and the pre-`cd343b60` support shape.

## Completion report

### Foreground QA verification

- **Outcome:** 8/8 issue cases passed and 3/3 mutants were killed. Combined foreground pytest returned `1 failed, 1854 passed, 3 deselected, 1 warning in 678.06s (0:11:18)`. <worktree source> resolved to `src/image_correction/__init__.py` in this worktree before pytest. The only failure was a scratch runner parsing error, detailed below.
- **Commands:** canonical `.venv/Scripts/python.exe -B <project>/tools/agent-workflow/test_slot.py -- <project>/.venv/Scripts/python.exe -B <worktree>/.tmp/t93pins/verify.py`. After the slot was acquired, the wrapper ran pytest with `-q -p no:cacheprovider --tb=short --continue-on-collection-errors -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/t93pins/pytest` on all changed T93 test modules, the scanner, named siblings, config, key-effect, evidence hash, and JSON depth modules. It then ran three focused mutant checks in separate child interpreters under the same slot. The test subprocess allowance was 90 minutes. The first two launch attempts stopped in collection before a test ran.
- **Recovery changes:** collection found two preflight imports that eagerly run `git ls-files` inside their profile test modules. Moved `block`/`local` to `tests/support/generation_output_size.py` and `SEND`/`encode`/`gradient`/`record` to `tests/support/generation_reference_send.py`. Preflight and the two profile test modules import the same helpers from support. `test_r3_e2e_preflight.py::test_good_job_passes_every_check` and both store-transfer consumers passed. The profile modules that still enumerate the tracked Git inventory at import were not collected. Ruff lint returned `All checks passed!` for the recovery files. Format checks returned `3 files already formatted` for the output-size trio and `1 file already formatted` for the reference-send test after the final blank-line fix; the other two files in that trio reported already formatted in the combined check.
- **Issue cases:** C07 `off` and `required` passed both historical inverses and current fingerprints. C14 flag replay and ordered V27 schema declarations both passed. C20 reconstructed the exact historical model-facing schema digest. C27's unchanged scan passed. C29 `default` and `explicit-none` passed the exact 6,295-byte authorization fixture and current-field checks.
- **Projection siblings, pass:** `test_merged_vlm_escalation_repair.py::test_the_repair_template_has_its_own_id_and_digest_and_the_base_template_does_not_move`, `test_merged_count_noun.py::test_the_intent_contract_has_distinct_required_and_base_templates`, and `test_merged_vlm_references.py` template evidence binding and distinct identities.
- **Schema siblings, pass:** `test_audit_plan.py::test_complete_edit_plan_validates_and_preserves_wire_schema`, `test_audit_plan_count.py::test_the_model_facing_schema_never_offers_a_count_selection`, `test_change_kind_plan.py::test_the_model_facing_plan_schema_never_offers_the_edit_kind`, `test_fold_risks_fix1.py::test_the_owned_fields_are_exactly_the_fields_the_model_facing_schema_hides`, and `test_vllm_local_schema_guard.py` model-facing producer schema cases.
- **Authorization siblings, pass:** `test_reviewed_authorizations.py` current registry round trip, historical Qwen refusal, reviewed plan and authorization binding controls, and v1 exact ETag. C16 stays out of scope with its recorded CI failure.
- **Import siblings, pass:** all 16 changed importer test files listed in Step 0, the generation retrieval attacks module, and the scanner's three self-tests. The unchanged scan reports zero offending sites.
- **Mutants:** C07 incomplete undo retained the adapter token/path and failed the historical digest equality. C27 re-lazied one `context` import and was detected by the unmodified scanner. C29 removed the current SAM budget and failed its explicit-value assertion. Each failure occurred at the intended assertion in a scratch-only copy.
- **Test-set limits:** configuration, key-effect, JSON depth, digest-pins, and changed importer selections passed the executed tests. `test_evidence_hash_scopes.py::test_severity_of_the_four_previously_unhashed_qwen_http_modules_part_one` failed before its child ran, because the scratch Git guard parsed the entire Windows command line with `shlex` and raised `ValueError: No closing quotation`. The project assertion remains unverified; rerun only that node with a launcher that checks the executable without parsing the child program text. Three Git-dependent inventory tests were deselected: `test_every_tracked_planner_profile_declares_the_language_neutral_settings`, `test_b3_acl_all_tracked_runtime_profiles_still_load`, and `test_every_local_profile_is_selected_by_a_parametrize_id`.
- **Cleanup and Git:** QA scratch removed. Small receipts retained at `.tmp/t93pins/pytest.log` and `.tmp/t93pins/mutants.json`. All foreground sessions exited. Work remains uncommitted.

### Implementation after PM approval

- **Changes:** C07, C14, C20 and C29 edit the five named test modules. C27 edits the 16 scanned importer modules plus the retrieval attacks module and adds `tests/support/generation_prose.py`. The scanner, historical projection fixture, C20 constant and C29 byte fixture were never edited. Work is uncommitted.
- **Pin inspection:** `Select-String -Path tests/unit/test_editor_placed_plan.py,tests/fixtures/audit_a1_v27_projection.json,tests/unit/test_audit_a1_round3.py -Pattern '34fbb4471f77|d0198be872920897|39147422f1364382|1787fdf4677c5585|f0b072046948e21e'` found the unchanged C20 constant, the historical C07 fixture and the two new current-template assertions. The historical C29 fixture file SHA-256 (including its stored LF) is `e6b4695dad12168fa04b9a3198bc59f9097af76676150494c4744be7b77ca255`. The scanner file SHA-256 is `34ed6196527548d4e5f9de4e36e67dbacc2d5fabb10d8ca065f882142cdf072a`. The C07 inverse assertions have yet to run, so current-template pins are unverified.
- **Static checks:** canonical Python `-B -m ruff check --no-cache` on the 23 touched Python files returned `All checks passed!`. `ruff format --no-cache --check` returned `23 files already formatted` before the final C14 line split, then `1 file already formatted` on the changed file.
- **Foreground verification:** ran the root limiter with `python -B -m pytest -q -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/t93pins/witness` and the source-origin, C07, C14, C20 and C29 selectors. The limiter printed `test_slot: waiting for one of 1 test slots`. Stopped the owned command at the tool-call budget with exit 1 and zero reported pytest results. C27, class siblings, changed-module selection, required test sets and all three mutants are `not_run`; no pass count is claimed.
- **Sweep to verify:** C07 off/required, repair inverse, merged count-noun and merged-reference binding are `not_run`. C20 pin and the audit plan, count, change-kind, fold and VLLM model-facing siblings are `not_run`. C29 both A3 variants, registry round trip, Qwen refusal, binding and v1 ETag are `not_run`. C27's 32 sites were addressed in code but the unchanged scanner and its self-tests are `not_run`. C16 remains out of scope with its recorded CI failure.
- **Remaining scope:** verify the C20 exact inverse, C29 reconstruction, the 8 issue cases and all allowed sweeps. The two tracked-profile tests that call Git, `test_every_tracked_planner_profile_declares_the_language_neutral_settings` and `test_every_local_profile_is_selected_by_a_parametrize_id`, need a PM-side run under the Git restriction. Recreate the three scratch-only mutants and require failures at their intended assertions.
- **Cleanup:** the owned foreground command exited. The approved cleanup command exited 0 and printed `Removed .tmp\t93pins-attach` and `Removed .tmp\t93pins`. Step 0's separately reported scratch remains after its earlier cleanup denial.

### Step 0 evidence

- **Work completed:** recorded the Step 0 plan with the current-tree CPU diagnostic, CI/source cross-checks, and the limitations of the available historical evidence. The only tracked edit is this task file.
- **Result and evidence:** from the worktree, ran `<project .venv python> -B <project>/tools/agent-workflow/test_slot.py -- <project .venv python> -B <worktree>/.tmp/t93-pins-step0/probe.py` with `PYTHONPATH` bound to worktree `src`. It asserted the `image_correction` import origin and exited 0. It measured both C07 modes, C20 digest and enum, C27 scanner sites, and C29 decoded diff. C14 was traced to the two old wording assertions and the live V27 source. The CI `45090845753` triage lists seven cases per OS (`2 + 2 + 1 + 1 + 1`), while the brief header says six.
- **Checks:** a focused pytest command waited on the limiter's single available slot setting and was interrupted before yielding any test result. Pytest selections, required test sets (`config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`), `ruff format --check`, mypy and mutations are `not_run` for Step 0. No Git or live runs. Two composite read commands and the Node REPL were denied by the host hook. The plan uses the supported shell reads and CPU probe.
- **Scratch:** the host hook denied the task-local cleanup command. The Step 0 probe and local recall database remain under `.tmp/t93-pins-step0/`. Both launched test-slot sessions exited.
- **Remaining work:** PM reviews the plan and attaches the named historical evidence. After approval, implement the rows in order, record two lines per step, run focused checks through the limiter and hand off the tests-only diff. Keep out-of-scope failures separate.

### Research evidence

| Question | Source (file and provenance) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What bytes moved in merged projection? | `merged_vlm_contract.py:238–252`; `test_merged_vlm_escalation_repair.py:103–127` (`ae6a52c2` lineage); current-tree slot probe | Raw and experiment | Old- and current-ID computations differ in both modes. The checked-in off inverse identifies the two inserted schema parts. | Source-verified / experiment |
| What is the V27 obligation? | `requirement_planner.py:1993–2003`; `prompts/vlm/requirement-planner.md:1–23,55–57`; A2 `cbebd5be` | Raw and documented | Flag eligibility, command coverage and clarification are explicit and ordered. The old parenthetical is an illustration of behaviour retained by current wording. | Source-verified / documented |
| Does placement leak into the schema? | `audit_plan.py:1034–1054`; `R3_AUDIT_FIX_C34_TASK.md:917`; current-tree slot probe | Raw and experiment | Current digest differs while the four-entry region enum excludes placement's application-only `editor_placed` kind. Schema ancestry remains open. | Experiment |
| What violates the unchanged import guard? | `test_no_lazy_given_test_imports.py:26–84`; current-tree slot probe | Raw and experiment | The scanner identifies 32 sites in 16 files. | Experiment |
| Where does the exact-byte comparison diverge? | `test_reviewed_authorizations.py:113–119,156,217–237`; `reviewed_authorizations.py:2913–2929`; checked-in A3 fixture and current-tree slot probe | Raw and experiment | Three decoded field paths differ. The current top-level digest independently matches the raw review bundle. | Source-verified / experiment |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal | Retained-literal class |
|---|---|---|---|---|---|
| No changed operational value. All edits are in tests and this report. | N/A | Existing runtime config validation untouched | N/A | Required profile and effect tests `not_run` at the tool-call budget | C07/C20/C29 identities and C14 wire IDs are artifact-bound or protocol-bound. Synthetic reconstruction inputs and C29's fixture SAM value are test-only. |

## Handoff

- **Current status:** TESTING — all 8 issue cases and 3 mutants verified. One ancillary test still needs a focused rerun after a scratch launcher failure.
- **What was already done:** ran the class sweep through the foreground limiter, fixed proven collection dependencies, and kept the frozen pins and scanner intact.
- **What the next agent must do:** rerun the one evidence-hash node through the limiter with a corrected Git guard. PM runs the 3 Git-dependent checks and Git-bound profile inventories.
- **What must not be repeated:** no repeat of the 8 passing issue cases or 3 killed mutants on unchanged bytes. Preserve historical witnesses and test scope.

## Worker completion

- [x] Changes: Extracted shared preflight fixtures after two collection errors. Frozen pin and scanner files were preserved.
- [x] Checks: 8 issue cases passed, 3 mutants killed. Combined run had 1 scratch-launcher failure, 1854 passes and 3 Git deselections.
- [x] Cleanup: QA scratch removed. Small receipts retained at `.tmp/t93pins/pytest.log` and `.tmp/t93pins/mutants.json`. All foreground sessions exited.
- [x] Remaining: Rerun one evidence-hash check through the limiter and have PM handle Git-bound inventory checks.
