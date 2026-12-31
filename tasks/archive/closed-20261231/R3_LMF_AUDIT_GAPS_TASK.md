> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-LMF-AUDIT-GAPS: configuration evidence

R-IDs: R-261, R-255. Decisions 315, 457, 589. Base `86af4500`. Scope: the 49 `evidence_gap` rows in [Batch B](R3_LMF_QUEUE_TASK.md#batch-b-full-feature-configuration-audit); supplied full annotations: `.tmp/lmf-queue/b1-configuration-audit.json`.

## Task brief

- Goal/done check: per-field non-default consumption or pure-record round-trip plus missing/invalid refusal for all 49 gaps; inspect all 66 covered rows; bounded schema suites, static checks and 3–5 scratch mutants; row audit and four-label handoff.
- Scope: four new unit-test files, one tiny opt-in support fixture, this task file. No runtime, profile or existing-test edits; no Git writes, network, GPU, models, paid calls or real credentials.
- Role/model: assigned implementation worker; model/effort not explicitly set in the assignment. No subagents or skills invoked.
- Current status: complete in the requested test-only scope; six pre-existing covered-row evidence gaps require a separate PM decision.
- What was already done: original audit located schemas/consumers and examples; no source work was needed for the 49 rows.
- What must not be repeated: full suite, unrelated source/profile edits, paid/live/GPU work, unchanged mutant replays.
- Ignored evidence: supplied audit JSON; task-owned `.tmp/lmf-audit-gaps/*.log` and `run_tests.py`. No ignored profile is an input to the new tests.

## Step 0 (written before test edits; continuation explicitly approved in the brief)

1. Unknowns/failures: fields might be ignored, protocol identities mislabeled, covered rows might only test parent refusal, and concurrent transfer-stamping edits might affect imports. Read tool access was blocked; scoped PowerShell searches were the available fallback.
2. Questions: none outstanding; the brief approves test-only implementation and reporting source defects without fixing them.
3. Plan: inspect all 115 rows and five schemas/consumers; add parametrized field witnesses; check covered evidence; run bounded admitted suites/static checks and four scratch mutants; finish with per-row results, defects, command ledger and cleanup. Finish line: every original gap accounted for, no unreported failures.

### Research required before code

Project-owned schemas/consumers and installed validation/test-library APIs; no external integration, model/API behavior change or deployment choice.

### Configuration impact

None added or changed: tests only. Existing WP13, retrieval, qualification/reference-variant, SAM parity and Gemini run plans remain authoritative. Every literal in the five new Python files is `test-only` (synthetic values, dummy identity/credential, expected outcomes, task namespace). C090 is reclassified `protocol-bound`: a different schema identity is a different protocol, not a deployment override. Pure variant-label metadata is tested by producing and reloading its validated plan, without claiming inference.

## Steps

- Step 1: inspected the 115-row inventory, five schema modules, real callers and cited tests; identified nested required-key gaps and covered-row shortcomings.
  Result: all 49 original rows mapped to tracked tests; source/validation/example annotations remain in the owning Batch B audit.
- Step 2: added 200 parametrized missing/invalid cases across 100 fields and consumer/record tests; corrected test-owned fixtures and nominal dummy typing.
  Result: 233 new cases; consumers include real query validation, slice membership, fusion enumeration, metric/verdict/report production, probe pixels/geometry, and SAM/Gemini execution with labelled doubles.
- Step 3: checked scope, ran bounded admitted schemas/static checks and four isolated mutants; inspected each intended failure.
  Result: original gaps closed, remaining covered-row gaps listed below; no runtime/profile edit or inference/quality claim.
- Checkpoint: before 60 minutes from the approximately 19:09 +07 start, the audit/tests, four killed mutants and first accepted shard were recorded; the 120-minute checkpoint requirement was met.

## Completion report

- Work/result: 49/49 original gaps accounted for (48 configurable fields and one protocol identity); 51 covered rows of these schemas now also have explicit missing/invalid witnesses. Of all 66 previously covered rows, 60 meet the reviewed evidence standard; six additional evidence gaps remain outside the original 49-row implementation scope.
- Changes: new `test_lmf_plan_field_evidence_{validation,retrieval,execution,gemini}.py`; `tests/support/lmf_plan_evidence.py` keeps legacy owned fixtures task-local while preserving isolated-project ledger containment. It is opt-in via `-p`, and reuses the existing ownership/cleanup implementation.
- Evidence limits: Windows CPU and labelled transport/runtime doubles only. No provider/model calls, downloads, installs, GPU, quality, preservation or model-latency result; R-261 quality/performance gates are unchanged.
- Source status: SHA-256 comparisons using read-only `git show 86af4500:<path>` confirmed all five brief-named schema modules byte-identical to the supplied base. Other workers' source/profile/test changes were neither edited nor included in this task's result.

### Research evidence

| Question | Primary source/version | Read | Finding/class |
|---|---|---|---|
| Required keys and reachable consumers? | S2–S6 below, base `86af4500`; retrieval eval/extension/query/scoring; images-edit qualification and FLUX HTTP callers | Raw source | Field declarations, validators and consumers traced; source-verified. |
| Validation/dump semantics? | Canonical `.venv`, Pydantic 2.13.5, `pydantic/main.py:427,694,743` | Raw installed source | Used validation/JSON round-trip arguments exist. `None` is valid for nullable synthetic source; invalid structural witness used instead; source-verified/experiment. |
| Fixture ownership and pytest API? | pytest 9.1.1 `_pytest/tmpdir.py:45,145`, `_pytest/monkeypatch.py:135`; `tests/conftest.py:432`, `tests/fixture_cleanup.py:177` | Raw installed/project source | TempPathFactory returns an owned Path; MonkeyPatch.context restores changes. Adapter retains existing fixture ownership and fake-project containment; source-verified/experiment. |
| Pixel/array/transport doubles? | Pillow 12.3.0, NumPy 2.5.3, HTTPX 0.28.1; existing fixture implementations and installed sources | Raw source plus focused tests | Tiny CPU PNG transpose/pixels, arrays and MockTransport only; no provider or model execution; source-verified/experiment. |
| Environment/admission clock? | Python 3.12.10; pip 25.0.1 in canonical `.venv`; `test_slot.py:78-80`; task runner | Raw source/commands | Worktree import origin asserted. Foreground pytest timeout starts after slot admission; experiment/source-verified. |

### Configuration audit

Each V refusal below means both exact tracked IDs `test_field_refusal[missing-Cnnn]` and `test_field_refusal[invalid-Cnnn]` in V. Each case first validates its complete control, then asserts the error location belongs to that field. Required nested models are tested individually, never inferred from deleting their parent block. Source type/domain constraints and unchanged example contents are linked by the original row ID in the owning audit; the table gives the precise source line and example key.

File keys: V=`tests/unit/test_lmf_plan_field_evidence_validation.py`; X=`tests/unit/test_lmf_plan_field_evidence_execution.py`; R=`tests/unit/test_lmf_plan_field_evidence_retrieval.py`; G=`tests/unit/test_lmf_plan_field_evidence_gemini.py`. Example keys E2/E4/E6/E8/E9 and full field paths are defined in the [owning audit](R3_LMF_QUEUE_TASK.md#batch-b-full-feature-configuration-audit).

- S2: `scripts/wp13_qwen_live.py`.
- S3: `scripts/retrieval_eval/vl_embed_plan.py`.
- S4: `src/image_correction/qualification_settings.py`.
- S5: `src/image_correction/sam3_parity.py`.
- S6: `src/image_correction/gemini_reference_smoke.py`.

Override test IDs (append `[Cnnn]` where shown in the row):

- O1: `X::test_wp13_choices_reach_run_boundaries`.
- O2: `R::test_spec_and_labels_reach_frozen_artifacts`.
- O3: `R::test_language_alias_reaches_slice_membership`.
- O4: `R::test_query_bounds_reach_validation`.
- O5: `R::test_evaluation_choices_reach_metrics_and_verdict`.
- O6: `R::test_verdict_obligations_and_margin_change_the_outcome`.
- O7: `R::test_query_policy_reaches_its_consumer`.
- O8: `R::test_embedding_plan_choices_reach_admission`.
- O9: `R::test_width_choices_reach_each_scoring_arm`.
- O10: `R::test_slice_group_field_reaches_membership`.
- O11: `R::test_fusion_field_reaches_candidate_grid`.
- O12: `X::test_cap_fill_reaches_cap_probe`.
- O13: `X::test_invalid_geometry_divisor_reaches_written_mask`.
- O14: `X::test_reference_variants_reach_pixels_and_bindings`.
- O15: `V::test_record_metadata_round_trip[C086-plan]`.
- O16: `V::test_protocol_identities_have_no_deployment_override`.
- O17: `X::test_sam_image_identity_and_budget_reach_fixture_and_record`.
- O18: `G::test_matrix_call_cap_cloud_permission_and_output_reach_record`.
- O19: `G::test_diagnostic_choices_reach_schedule_and_record`.
- O20: `R::test_required_slices_reach_coverage_verdict`.

| Row / operational value | Validated configuration path | Validation | Example/profile | Override test ID | Refusal test IDs | Retained-literal class | Result |
|---|---|---|---|---|---|---|---|
| C008 `WP13.base_profile` | S2:73 | required; source type/domain | E2 | O1 | V[missing-C008], V[invalid-C008] | configurable | pass |
| C011 `WP13.request_timeout_seconds` | S2:76 | required; source type/domain | E2 | O1 | V[missing-C011], V[invalid-C011] | configurable | pass |
| C014 `WP13.max_planner_attempts` | S2:79 | required; source type/domain | E2 | O1 | V[missing-C014], V[invalid-C014] | configurable | pass |
| C015 `WP13.gpu_probe_timeout_seconds` | S2:80 | required; source type/domain | E2 | O1 | V[missing-C015], V[invalid-C015] | configurable | pass |
| C024 `Retrieval.spec_text` | S3:81 | required; source type/domain | E4 | O2 | V[missing-C024], V[invalid-C024] | configurable | pass |
| C025 `Retrieval.labels` | S3:82 | required; source type/domain | E4 | O2 | V[missing-C025], V[invalid-C025] | configurable | pass |
| C030 `Retrieval.language_aliases` | S3:87 | required; source type/domain | E4 | O3 | V[missing-C030], V[invalid-C030] | configurable | pass |
| C033 `Retrieval.min_query_characters` | S3:90 | required; source type/domain | E4 | O4[C033] | V[missing-C033], V[invalid-C033] | configurable | pass |
| C034 `Retrieval.max_query_characters` | S3:91 | required; source type/domain | E4 | O4[C034] | V[missing-C034], V[invalid-C034] | configurable | pass |
| C035 `Retrieval.min_mix_languages` | S3:92 | required; source type/domain | E4 | O4[C035] | V[missing-C035], V[invalid-C035] | configurable | pass |
| C041 `Retrieval.text_point_checks` | S3:98 | required; source type/domain | E4 | O5 | V[missing-C041], V[invalid-C041] | configurable | pass |
| C042 `Retrieval.image_point_slices` | S3:99 | required; source type/domain | E4 | O6 | V[missing-C042], V[invalid-C042] | configurable | pass |
| C044 `Retrieval.gate_k` | S3:101 | required; source type/domain | E4 | O6 | V[missing-C044], V[invalid-C044] | configurable | pass |
| C046 `Retrieval.confidence` | S3:103 | required; source type/domain | E4 | O5 | V[missing-C046], V[invalid-C046] | configurable | pass |
| C047 `Retrieval.language_margin` | S3:104 | required; source type/domain | E4 | O6 | V[missing-C047], V[invalid-C047] | configurable | pass |
| C049 `Retrieval.query_leak_ngram` | S3:106 | required; source type/domain | E4 | O7[C049] | V[missing-C049], V[invalid-C049] | configurable | pass |
| C050 `Retrieval.forbidden_fragments` | S3:107 | required; source type/domain | E4 | O7[C050] | V[missing-C050], V[invalid-C050] | configurable | pass |
| C051 `Retrieval.native_dimensions` | S3:108 | required; source type/domain | E4 | O8[C051] | V[missing-C051], V[invalid-C051] | configurable | pass |
| C052 `Retrieval.slice_dimensions` | S3:109 | required; source type/domain | E4 | O9 | V[missing-C052], V[invalid-C052] | configurable | pass |
| C053 `Retrieval.arm_families` | S3:110 | required; source type/domain | E4 | O8[C053] | V[missing-C053], V[invalid-C053] | configurable | pass |
| C054 `Retrieval.device_id` | S3:111 | required; source type/domain | E4 | O8[C054] | V[missing-C054], V[invalid-C054] | configurable | pass |
| C057 `Retrieval.n059` | S3:114 | required; source type/domain | E4 | O5 | V[missing-C057], V[invalid-C057] | configurable | pass |
| C058 `Retrieval.slice_groups[].name` | S3:57 | required; source type/domain | E4 | O10[C058] | V[missing-C058], V[invalid-C058] | configurable | pass |
| C059 `Retrieval.slice_groups[].scope` | S3:58 | required; source type/domain | E4 | O10[C059] | V[missing-C059], V[invalid-C059] | configurable | pass |
| C060 `Retrieval.slice_groups[].languages_any` | S3:59 | required; source type/domain | E4 | O10[C060] | V[missing-C060], V[invalid-C060] | configurable | pass |
| C061 `Retrieval.slice_groups[].languages_none` | S3:60 | required; source type/domain | E4 | O10[C061] | V[missing-C061], V[invalid-C061] | configurable | pass |
| C062 `Retrieval.fusion_grid.rrf_k` | S3:64 | required; source type/domain | E4 | O11[C062] | V[missing-C062], V[invalid-C062] | configurable | pass |
| C063 `Retrieval.fusion_grid.image_weight` | S3:65 | required; source type/domain | E4 | O11[C063] | V[missing-C063], V[invalid-C063] | configurable | pass |
| C064 `Retrieval.fusion_grid.top_k` | S3:66 | required; source type/domain | E4 | O11[C064] | V[missing-C064], V[invalid-C064] | configurable | pass |
| C065 `Retrieval.n059.false_accept_bound` | S3:70 | required; source type/domain | E4 | O5 | V[missing-C065], V[invalid-C065] | configurable | pass |
| C066 `Retrieval.n059.min_no_match` | S3:71 | required; source type/domain | E4 | O5 | V[missing-C066], V[invalid-C066] | configurable | pass |
| C067 `Retrieval.n059.min_near_miss` | S3:72 | required; source type/domain | E4 | O5 | V[missing-C067], V[invalid-C067] | configurable | pass |
| C076 `Qualification.cap_probe_fill` | S4:51 | required; source type/domain | E6 | O12 | V[missing-C076], V[invalid-C076] | configurable | pass |
| C077 `Qualification.invalid_geometry_divisor` | S4:52 | required; source type/domain | E6 | O13 | V[missing-C077], V[invalid-C077] | configurable | pass |
| C085 `Qualification.reference_variants` | S4:60 | required; source type/domain | E6 | O14 | V[missing-C085], V[invalid-C085] | configurable | pass |
| C086 `Qualification.reference_variants[].label` | S4:33 | required; source type/domain | E6 | O15 | V[missing-C086], V[invalid-C086] | configurable | pass |
| C087 `Qualification.reference_variants[].transpose` | S4:34 | required; source type/domain | E6 | O14 | V[missing-C087], V[invalid-C087] | configurable | pass |
| C088 `Qualification.reference_variants[].role_description` | S4:35 | required; source type/domain | E6 | O14 | V[missing-C088], V[invalid-C088] | configurable | pass |
| C089 `Qualification.reference_variants[].subject` | S4:36 | required; source type/domain | E6 | O14 | V[missing-C089], V[invalid-C089] | configurable | pass |
| C090 `SAM.schema_version` | S5:56 | required exact wire identity | E8 | O16 | V[missing-C090], V[invalid-C090] | protocol-bound | refusals pass; override N/A |
| C091 `SAM.case_id` | S5:57 | required; source type/domain | E8 | O17 | V[missing-C091], V[invalid-C091] | configurable | pass |
| C092 `SAM.image_path` | S5:58 | required; source type/domain | E8 | O17 | V[missing-C092], V[invalid-C092] | configurable | pass |
| C093 `SAM.image_sha256` | S5:59 | required; source type/domain | E8 | O17 | V[missing-C093], V[invalid-C093] | configurable | pass |
| C095 `SAM.max_image_pixels` | S5:61 | required; source type/domain | E8 | O17 | V[missing-C095], V[invalid-C095] | configurable | pass |
| C099 `Gemini.max_calls` | S6:707 | required; source type/domain | E9 | O18 | V[missing-C099], V[invalid-C099] | configurable | pass |
| C100 `Gemini.allow_cloud` | S6:708 | required; source type/domain | E9 | O18 | V[missing-C100], V[invalid-C100] | configurable | pass |
| C101 `Gemini.output_directory` | S6:709 | required; source type/domain | E9 | O18 | V[missing-C101], V[invalid-C101] | configurable | pass |
| C105 `Gemini.diagnostic_only` | S6:713 | required; source type/domain | E9 | O19 | V[missing-C105], V[invalid-C105] | configurable | pass |
| C106 `Gemini.diagnostics` | S6:714 | required; source type/domain | E9 | O19 | V[missing-C106], V[invalid-C106] | configurable | pass |


### Sweep of the 66 previously covered rows

`V + existing` means the row now has a tracked missing/invalid pair in V, plus its existing override evidence (O1 additionally binds C009/C010; O20 additionally binds C040). `cited` means the named existing assertions were source-reviewed, not rerun outside the brief's schema selection. Protocol/operation identities need refusal and protocol/arm tests, not an impossible same-protocol identity override. The six `evidence_gap` rows below are gaps in the *cited evidence*, not a claim that the runtime lacks validation.

| Row | Field | Verdict / evidence |
|---|---|---|
| C001 | `requirement_planner.language_fields.model_text_reader.mode` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C002 | `requirement_planner.language_fields.model_text_reader.provider_id` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C003 | `requirement_planner.language_fields.model_text_reader.role` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C004 | `requirement_planner.language_fields.model_text_reader.require_different_model` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C005 | `requirement_planner.language_fields.model_text_reader.timeout_seconds` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C006 | `requirement_planner.language_fields.model_text_reader.max_calls` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C007 | `WP13.schema_version` | meets: V + existing override/protocol evidence |
| C009 | `WP13.cases` | meets: V + existing override/protocol evidence; O1 forwarding |
| C010 | `WP13.case_schema` | meets: V + existing override/protocol evidence; O1 forwarding |
| C012 | `WP13.max_input_bytes` | meets: V + existing override/protocol evidence |
| C013 | `WP13.max_source_pixels` | meets: V + existing override/protocol evidence |
| C016 | `WP13.synthetic_source` | meets: V + existing override/protocol evidence |
| C017 | `WP13.synthetic_source.width` | meets: V + existing override/protocol evidence |
| C018 | `WP13.synthetic_source.height` | meets: V + existing override/protocol evidence |
| C019 | `WP13.synthetic_source.fill` | meets: V + existing override/protocol evidence |
| C020 | `Retrieval.schema_version` | meets: V + existing override/protocol evidence |
| C021 | `Retrieval.query_file` | meets: V + existing override/protocol evidence |
| C022 | `Retrieval.query_sha256` | meets: V + existing override/protocol evidence |
| C023 | `Retrieval.max_data_bytes` | meets: V + existing override/protocol evidence |
| C026 | `Retrieval.seed` | meets: V + existing override/protocol evidence |
| C027 | `Retrieval.fit_concepts` | meets: V + existing override/protocol evidence |
| C028 | `Retrieval.negative_fit_clusters` | meets: V + existing override/protocol evidence |
| C029 | `Retrieval.language_codes` | meets: V + existing override/protocol evidence |
| C031 | `Retrieval.tag_groups` | meets: V + existing override/protocol evidence |
| C032 | `Retrieval.base_shape` | meets: V + existing override/protocol evidence |
| C036 | `Retrieval.max_mix_languages` | meets: V + existing override/protocol evidence |
| C037 | `Retrieval.extension_cells` | meets: V + existing override/protocol evidence |
| C038 | `Retrieval.negative_counts` | meets: V + existing override/protocol evidence |
| C039 | `Retrieval.slice_groups` | meets: V + existing override/protocol evidence |
| C040 | `Retrieval.required_slices` | meets: V + existing override/protocol evidence; O20 coverage outcome |
| C043 | `Retrieval.ks` | meets: V + existing override/protocol evidence |
| C045 | `Retrieval.fit_objectives` | meets: V + existing override/protocol evidence |
| C048 | `Retrieval.language_min_queries` | meets: V + existing override/protocol evidence |
| C055 | `Retrieval.fusion_grid` | meets: V + existing override/protocol evidence |
| C056 | `Retrieval.scorer` | meets: V + existing override/protocol evidence |
| C068 | `Qualification.max_concurrent_rounds` | meets: V + existing override/protocol evidence |
| C069 | `Qualification.minimum_fraction_floor` | meets: V + existing override/protocol evidence |
| C070 | `Qualification.minimum_ab_margin_floor` | meets: V + existing override/protocol evidence |
| C071 | `Qualification.partial_margin_divisor` | meets: V + existing override/protocol evidence |
| C072 | `Qualification.overflow_reference_side` | meets: V + existing override/protocol evidence |
| C073 | `Qualification.geometry_probe_multiples` | meets: V + existing override/protocol evidence |
| C074 | `Qualification.non_multiple_probe_shortfall_pixels` | meets: V + existing override/protocol evidence |
| C075 | `Qualification.uniform_probe_fill` | meets: V + existing override/protocol evidence |
| C078 | `Qualification.reference_case_id` | meets: V + existing override/protocol evidence |
| C079 | `Qualification.allowed_transfers` | meets: V + existing override/protocol evidence |
| C080 | `Qualification.do_not_transfer` | meets: V + existing override/protocol evidence |
| C081 | `Qualification.preservation_text` | meets: V + existing override/protocol evidence |
| C082 | `Qualification.subject` | meets: V + existing override/protocol evidence |
| C083 | `Qualification.role_description` | meets: V + existing override/protocol evidence |
| C084 | `Qualification.region_description` | meets: V + existing override/protocol evidence |
| C094 | `SAM.queries` | meets: V + existing override/protocol evidence |
| C096 | `SAM.score_absolute_tolerance` | meets: V + existing override/protocol evidence |
| C097 | `SAM.mask_iou_minimum` | meets: V + existing override/protocol evidence |
| C098 | `Gemini.experiment` | meets: V + existing override/protocol evidence |
| C102 | `Gemini.color_distance` | meets: V + existing override/protocol evidence |
| C103 | `Gemini.minimum_fraction` | meets: V + existing override/protocol evidence |
| C104 | `Gemini.minimum_ab_margin` | meets: V + existing override/protocol evidence |
| C107 | `b3.launcher.sam_probe.fill` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C108 | `b3.launcher.editor_probe.fill` | meets cited per-field evidence; read-only review, not_run outside scoped suites |
| C109 | `qwen21.generation_smoke.--count` | evidence_gap: Missing required CLI --count has no named invocation test; None is an invalid supplied value, not an omitted CLI option. |
| C110 | `ocr.vision.thinking` | evidence_gap: Named test refuses the whole absent vision block, not missing/invalid vision.thinking. |
| C111 | `ocr.vision.sampling_temperature` | evidence_gap: Named test refuses the whole absent vision block, not missing/invalid vision.sampling_temperature. |
| C112 | `model_text_reader.max_envelope_bytes` | evidence_gap: Reader envelope-overflow/policy tests do not prove missing/invalid planner.max_response_bytes at its configuration boundary. |
| C113 | `sam3.segmentation.worker_max_frame_bytes` | evidence_gap: Huge bounds are passed straight to _load_plan, bypassing worker_max_frame_bytes (UINT32-bounded); no non-default runtime-setting forwarding assertion. Absent None refusal is covered. |
| C114 | `sam3.segmentation.max_image_bytes` | evidence_gap: Bounds are passed straight to _load_fixture; no non-default runtime max_image_bytes forwarding assertion or per-key missing/invalid configuration assertion. |
| C115 | `model_text_reader.cloud_authority` | meets cited per-field evidence; read-only review, not_run outside scoped suites |


### Defects, incidents and boundaries

- D1, reproduced then resolved externally: initial collection followed `knowledge_index.py:77 -> model_text_reader.py:17 -> auto_reference_negation_judge -> auto_reference_keywords.py:58 -> partially initialized knowledge_auto_bundles`. `.tmp/lmf-audit-gaps/new-consumers.log` records four collection errors. Minimal fix was moving the annotation-only import behind TYPE_CHECKING; the concurrent source owner subsequently did so (`knowledge_index.py:79-80`). This worker changed no source; subsequent runs passed collection.
- No source defect was demonstrated in the 49 scoped fields. C090 was a classification issue; C086 is pure unique-label plan metadata. C109–C114 require additional tests before the PM calls all 115 rows covered.
- Harness correction: legacy `.tmp/tests` ownership was initially outside this task namespace (still in-project and cleaned by its fixtures). The opt-in adapter moves only the outer-worktree fixtures; already isolated task-local projects keep their own temporary children. An initial blanket redirect broke two Gemini ledger-containment fixtures; corrected and rerun. No storage validation was bypassed.
- Tool restrictions: node read tool and clock tool were blocked by the exact role allowlist; `rg` was unavailable. Scoped PowerShell searches were used. `git archive` was blocked and not retried; no base export ran. A final attempt to set `GIT_OPTIONAL_LOCKS=0` was blocked by the worker's blanket GIT_* environment rule; neither the assignment nor the following status command ran, and it was not retried. Earlier scoped status evidence is retained. Git use was read-only status/diff/show; no `.git` writes.
- Test-owned fixture mistakes (not source findings): allowed None chosen as an invalid nullable input; incomplete corpus/asset/file controls; redundant mkdir. Corrected with complete controls. No hung/crashed/timed-out command, provider/model call or paid/GPU run was retried.

### Check ledger and exact commands

Canonical interpreter P=`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; limiter L=`D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py`; W is this worktree's absolute root. Every pytest selection below ran foreground through:

```powershell
& $P -B $L -- $P -B "$W/.tmp/lmf-audit-gaps/run_tests.py" <label> <selection>
```

The retained runner records the actual child argv: P `-B -X faulthandler -m pytest -q -p tests.support.lmf_plan_evidence -o pythonpath=<W>/src --basetemp <W>/.tmp/lmf-audit-gaps/pytest-<label> <selection>`. It sets `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, exact worktree `PYTHONPATH`, task-local TEMP/TMP/Hypothesis storage and unsets `ANTHROPIC_BASE_URL`. No delayed faulthandler timer or xdist workers. The 225-second subprocess bound begins **after** slot admission; there is no retry loop.

Accepted selections (all filenames below are under `tests/unit/`):

- `final-schemas-a`: the three new V/R/X files; `test_wp13_qwen_live.py`, `test_wp13_run_plan.py`, `test_vl_embed_plan.py`, `test_vl_embed_eval.py`, `test_vl_embed_extension.py`, `test_vl_embed_scoring.py`, `test_qualification_fixture_plan.py`, `test_sam3_parity.py`.
- `accepted-gemini`: new G; `test_gemini_reference_run_plan.py`, `test_gemini_reference_smoke.py`, `test_gemini_reference_cancellation.py`.

| Label | Actual result / reason |
|---|---|
| `validation` | `1 failed, 204 passed in 3.71s` Initial nullable witness error; corrected. |
| `new-consumers` | `4 errors in 6.06s` D1 collection error; source owner fixed it, not this worker. |
| `new-after-import-fix` | `5 failed, 226 passed in 26.65s` Five incomplete new-test fixture controls; corrected. |
| `focused-fixture-fixes` | `1 failed, 4 passed in 6.82s` One missing report-count control; corrected. |
| `schemas-a` | `1 failed, 427 passed in 18.62s` One new-test redundant mkdir; corrected. |
| `schemas-gemini` | `293 passed in 176.17s (0:02:56)` Pre-adapter schema baseline. |
| `new-final-delta` | `27 passed in 13.08s` Affected fixture/lint delta only. |
| `typed-double-delta` | `3 passed in 8.36s` Nominal dummy-loader / transport typing delta. |
| `outcome-delta` | `2 passed in 3.66s` Stronger verdict/N059 outcomes. |
| `final-schemas-a` | `429 passed in 17.95s` Accepted outer-worktree adapter branch; pytest 17.95 s / wrapper 19.91 s. |
| `final-schemas-gemini` | `2 failed, 291 passed in 185.41s (0:03:05)` Two blanket-redirect fixture failures; isolated-project branch corrected. |
| `accepted-gemini` | `293 passed in 194.46s (0:03:14)` Accepted isolated-project adapter branch; bound excludes admission. |


Logs: `.tmp/lmf-audit-gaps/<label>.log`. Accepted total: **722 passed**, comprising **233 new cases + 489 existing schema cases**; no skips. Full suite `not_run` (CI). Config sweep, config-key-effect, evidence-hash/depth and digest-pin suites `not_run` as explicitly inapplicable: no runtime, profile or digest inputs changed by this task. GPU/Linux/live/quality/latency qualification `not_run` (not authorized; Windows CPU scope).

Static commands used explicit five-file paths, canonical P, worktree `PYTHONPATH`/`MYPYPATH`, task-local Ruff/mypy caches:

```text
P -m ruff check <V X R G H>
P -m ruff format --check <V X R G H>
P -m mypy --follow-imports=silent <V X R G H>
```

Accepted output: Ruff `All checks passed!`; exact `ruff format --check` output: **`5 files already formatted`** for the five-file check, then **`1 file already formatted`** for the changed adapter delta. Mypy: `Success: no issues found in 5 source files`, then `Success: no issues found in 1 source file` for the adapter-only containment fix. Unused optional override-section notes are informational. Earlier checks found RUF043 and a missing MYPYPATH, then nominal double/non-exported-import typing; repeats followed concrete fixes or the added fixture module. The adapter delta also had E501/format line wrapping, corrected before its final check.

### Targeted mutation ledger (decision 110)

Explicitly requested runtime-use/refusal mutants were applied only to a task-owned copy of current `src/scripts/tests/configs`, never in place. Copied-source environment uses its own exact src PYTHONPATH and pytest override. Baseline included `test_b3_best_effort.py::test_source_origin`; wrapper asserts origin on every mutant. One mutant was active at a time; each was restored before the next. Test doubles remain labelled CPU evidence.

| Mutant | Scratch change | Focused tracked test | Observed intended failure | Result |
|---|---|---|---|---|
| Baseline | none | source-origin + O1 + O12 + V[missing-C065] + O10[C061] | 5 passed in 13.00 s | pass |
| M1 | WP13 record receives constant 2 instead of max_planner_attempts | O1 | observed attempts 2, expected 7; 1 failed in 5.53 s | killed |
| M2 | NegativePolicy.false_accept_bound gets default 0.1 | V[missing-C065] | DID NOT RAISE ValidationError; 1 failed in 3.47 s | killed |
| M3 | Cap PNG takes uniform_probe_fill instead of cap_probe_fill | O12 | pixel (128,128,128), expected (7,19,31); 1 failed in 5.82 s | killed |
| M4 | Slice languages_none exclusion skipped | O10[C061] | audit-slice incorrectly present; 1 failed in 3.49 s | killed |

Each selection used the same limiter/foreground runner from the mutation-copy working directory. Retained logs are `mutant-baseline.log`, `m1-wp13-use.log`, `m2-required-n059.log`, `m3-cap-fill.log`, `m4-slice-exclusion.log`. Unchanged mutant replays `not_run`: subsequent edits touched dummy typing, additional outcome assertions and scratch ownership, not the sampled use/refusal assertions or runtime targets. Four distinct mutants satisfy the requested 3–5 range.

### Self-review

| Dimension | Result |
|---|---|
| Scope/semantics/configuration | Five schema sources unchanged from base; per-field errors locate the changed key; controls valid first; protocol/record distinctions explicit; all retained new literals test-only. |
| Actual use/evidence binding | Consumer arguments, output pixels/geometry, membership, verdict changes and produced records checked; pure metadata round-trip labelled. No schema-only success presented as inference. |
| Failure/security | Missing/invalid, bad digest and insufficient image budget refuse; mock transports and owned dummy loader; no secret file, provider/model call or network. |
| Lifecycle/concurrency/platform | Bounded admitted foreground commands; no detached child, server or GPU worker; owned fixture cleanup retained; Windows CPU evidence only. |
| Tests/docs | 49-row audit and 66-row sweep; accepted schema suites/static checks, four killed mutants; check failures retained truthfully; task-only documentation per scope. |
| Remaining work | PM reviews C109–C114 evidence gaps and integrates only these six new files; CI/full suite and platform/live gates remain separate. |

### Frozen input hashes

| File | SHA-256 |
|---|---|
| `tests/unit/test_lmf_plan_field_evidence_validation.py` | `4cce347e0940134700720a0f5cf28051bc6cbc38a507bc8588baa6c00da2b29c` |
| `tests/unit/test_lmf_plan_field_evidence_execution.py` | `52dbdea059aba91277d4d8aeeb071f69fc2522aea056288f3a21a1b83b68086b` |
| `tests/unit/test_lmf_plan_field_evidence_retrieval.py` | `3e6a964dfc748cde08fad73d1cbad37d8ba5c0134597a1eb20942a0a7682028b` |
| `tests/unit/test_lmf_plan_field_evidence_gemini.py` | `0cb82725c6d25d75e256dad262a4da1f622423d558dce38df74bb1b46f9851c6` |
| `tests/support/lmf_plan_evidence.py` | `1cfcaea26dfd06203a379e905dc227e38d7d50071ed85d75468721aa50ae9ad4` |


### Cleanup / Git

Task-owned mutation trees, pytest outputs, caches and preparation scripts removed after checks: **197,323 files / 2,435,361,454 bytes (2322.54 MiB)** reclaimed, with no protected/link entry retained. Only the small cited logs, JSON reports and reproducing runner remain. Evidence: `.tmp/lmf-audit-gaps/cleanup-report.json`; row counts, all 20 override aliases, five file hashes, accepted totals and mutant assertions: `.tmp/lmf-audit-gaps/report-check.json` (`pass`). Existing fixture-owned directories were cleaned by their normal teardown. No process started by this worker remains running. Scoped Git status: five new Python files plus this task file are untracked; no commit, index change, branch change or push. Concurrent worker changes remain outside this result.

## Handoff

- **Current status:** test-only scope complete; 49 original rows resolved; C109–C114 remain evidence gaps in the previously covered set.
- **What was already done:** 233 new tests, 722 accepted schema cases, static checks, four killed scratch mutants, row-level audit and source-base comparison.
- **What the next agent must do:** review/integrate these six new files; decide follow-up tests for C109–C114; use CI for the full suite. No source fix is requested for the 49 closed rows.
- **What must not be repeated:** settled source research, passing unchanged checks or mutants, the blocked archive attempt, paid/provider/model/GPU calls, or other worker edits.

## Worker completion

- [x] **Changes:** Added four unit-test modules and one opt-in support fixture; documented all 49 original gaps and the 66-row covered-evidence sweep. No runtime/profile edits or Git writes.
- [x] **Checks:** 722 scoped CPU cases passed, including 233 new cases; Ruff, format and mypy passed; four scratch mutants killed. Full suite remains CI-only.
- [x] **Cleanup:** Removed task-owned mutation trees, pytest outputs, caches and preparation scripts; reclaimed 2322.54 MiB. Retained only cited logs, JSON reports and the reproducing runner; no owned process remains running.
- [x] **Remaining:** PM review/integration and follow-up evidence for C109–C114; full-suite CI and platform/live qualification were not run in this task.
