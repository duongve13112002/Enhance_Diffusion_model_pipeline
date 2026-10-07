# R3 batch integration (R3-INT)

Base: branch `r3-integration-20261008` at `fe8cda8`, fetched from the dry-run clone branch `r3-accepted-subset-before-fixture` (13 accepted baselines merged in dependency order). Dry-run report: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/r3-batch-dryrun/R3_BATCH_DRYRUN_REPORT.md` (sections Conflicts, Test selection and failures, Risks). Conflict snapshots: `.tmp/r3-batch-dryrun/conflicts/`.

## Task brief

- **Task name:** R3-INT attempt 1, integration of the remaining accepted R3 work onto the dry-run baseline.
- **Responsible role:** Integration developer.
- **Task difficulty and assigned model:** Codex, GPT-6.1 Sol, tier 2. High-risk (authorization and rights checks, bounded parsing of untrusted JSON); reviewed by a fresh Sol and Gemini (Claude-light mode, decision 168).
- **Reasoning effort and reason:** high; semantic union of two accepted security designs in shared knowledge code.
- **Preloaded skills:** none available on Codex.
- **Objective:** produce one integration candidate containing every accepted R3 change except A3, R3-P and fixture cleanup, with all focused checks green.
- **Current status:** REVIEWING / NOT READY; file integration complete; acceptance blockers are I3, 18 worktree-venv prerequisites and 22 Windows teardown errors outside the authorized fixture-cleanup scope.
- **What was already done:** the dry-run merged C07, semantic, residual, depth, deadline, WP8-resid, WeeLLM phase 1, A1 baseline `6be0760`, E2, P8FIX, STORE-1, QCS, QPREF. A2 (and DV2 behind it) and fixture cleanup were aborted; four integration findings I1-I4 were reproduced.
- **Scope and affected files:**
  1. **I4:** sort the export list at `src/image_correction/candidate_coordinator.py:1628` (RUF022) and apply the formatter wrapping at `src/image_correction/knowledge_runtime.py:343`.
  2. **I1:** `tests/unit/test_missing_object_placement.py:2524` sets `relation_envelope_mode` to the intended disabled value explicitly; sweep every direct `SupportPreviewSettings(` constructor in tests for the same missing field. Keep the production field required.
  3. **I2:** `tests/unit/test_wp8_report.py:167` expected terminal-stop set becomes the union required by the R3-T and R3-W task contracts; keep the cross-outcome refusal checks.
  4. **A1 tip:** done by the PM (see PM progress below).
  5. **A2 + DV2:** `git merge --no-ff` of `r3-a2-digest-v2-20261007` at `4ce6bf8` (contains A2 `6c22e84` and E2; do not merge `5087f5a` or later E3 commits). Resolve `knowledge_api.py`, `knowledge_production.py`, `knowledge_store.py` (and any further conflict) semantically, stating this invariant: (a) every A2 T1-T7 current-rights, digest-v2 and snapshot check survives unchanged in behaviour; (b) every byte-or-text to container parse in these modules, including A2's new snapshot helpers that call `json.loads`, goes through the R3-D bounded parser (`json_depth.py`) with the matching family limit; no new unbounded site. Any other conflict follows the dry-run resolution rules (documentation union in order; code only when the union is unambiguous from both task files, else stop and report).
  6. **Depth inventory:** reconcile the R3-D closed capability inventory with every parser site added or moved by C07, E2, QCS, A1, A2 and DV2; `tests/unit/test_json_depth.py::test_closed_capability_inventory` and `tests/unit/test_json_inventory_indirection.py` must pass with zero unexplained unbounded rows.
- **Expected output:** commits on this branch (the PM commits if Codex cannot; leave a clean, staged-by-path working tree and list the paths), the completion report and handoff below.
- **Acceptance criteria:** ruff check, ruff format --check, flake8, mypy (win32 and linux) pass once on the final tree; the 26 dry-run focused test files plus every test file of A2, DV2, E2, depth and A1 pass (`test_knowledge_*`, `test_json_depth*`, `test_json_inventory_indirection.py`, `test_auto_bundle*`, `test_digest*`, `test_embedding*`: find exact names with rg); `test_weellm_runtime_pin.py` may fail only on I3 (installed WeeLLM `de0fa799` versus required `f9330d1`, an environment prerequisite completed by the PM at requalification); targeted mutants (3-10) on the A2 x depth union lines: removing one rights check and replacing one bounded parse with `json.loads` must each be killed; hash-scope inventory of changed source files recorded for requalification.
- **Constraints and security cautions:** canonical `.venv` read-only (`PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<worktree>/src`, import origin asserted, `-n` at most 2, basetemp and TEMP under `<worktree>/.tmp/r3-int/`); no installs, GPU, model, provider or network calls; never touch `.secrets/`; no full suite; no push; never change pins, weaken a refusal or add a default to hide a missing field. Do not include A3, R3-P or fixture cleanup.
- **What must not be repeated:** the dry-run checks on unchanged bytes; earlier A2, DV2, depth or A1 reviews and mutants; any evidence rebinding.

### Research required before code

- Read the A2 task file (attempt-2 triage T1-T7), the DV2 task file (digest v2 and E2 acceptance) and `tasks/R3_DEPTH_POLICY_TASK.md` (family limits, final capability inventory) at their accepted commits; record which parser family limit applies to each new A2 or DV2 parse site and why (code inspection evidence class).
- Confirm from `json_depth.py` the exact bounded-parser API and error class the knowledge modules must raise or map, including HTTP status mapping in `knowledge_api.py`.

### Configuration impact

None expected: the integration adds no setting, default, limit or model identity. Existing named parser limits (`protocol-bound`) and A2/DV2 settings keep their owning task audits. If a union needs a new limit or field, stop and report instead of adding it.

### PM acceptance of the A1 tip and PM progress (2026-10-08)

- A1 tip accepted: Gemini delta review READY (`tasks/R3_A1_INTEGRATION_REVIEW_GEMINI.md`, A1 branch `a985b51`). Merged here as `0191390`.
- **PM decision (pending user review):** the A1 merge conflicted in `correction_production.py::pre_review_check`. A1 kept "actual-budget precedence" (a later route's budget refusal masks a compiler or input refusal); R3-RESID item 4 (Opus RESID3) deliberately removed that masking. Resolution: R3-RESID governs; the first compiler refusal, then the first input refusal, is reported even when another route fails its budget; a fitting route still wins. The A1 test `test_pre_review_compiler_reason_survives_a_later_budget_refusal` now expects the compiler code for `later=budget`. A1's candidate-level helper (`_candidate_flux_budget_fits`, test `test_candidate_budget_helper_preserves_compiler_reason_and_budget_precedence`) was not in conflict and is unchanged; reviewers check whether it needs the same rule.
- Done by the PM (`3ef7dea`): I4 (export sort, format), I2 (expected FAILED set includes the four R3-W editor-input reasons and `review_refused:candidate_review_invalid`), I1 first part (`relation_envelope_mode="disabled"` in the only direct constructor lacking it). Focused checks: 539 passed and 16 artifact-absent skips on the A1-affected files; ruff clean on the tree.
- **I1b (open, for the implementer):** after the I1 fix, 9 tests in `tests/unit/test_missing_object_placement.py` still fail with `SupportStatus.UNSUPPORTED` / `placement_not_permitted` from `support_assembly.py:670-677` (`plan_content` / `placement_authorizes_plan`), e.g. `test_native_mask_editor_gets_only_the_placement_footprint`, `test_footprint_off_the_sam_host_routes_to_review`, `test_host_that_sam_cannot_find_routes_to_review`. Find the root cause across C07, semantic and placement branches (fixture missing a newer authority field, or a real integration defect); fix the class, never by weakening the authority check.
- **Git boundary:** Codex cannot write the Git index here. The PM starts `git merge --no-ff --no-edit 4ce6bf8` before launching the implementer and leaves the conflicts in the tree: `docs/note/README.md` (documentation union), `src/image_correction/embedding_server.py`, `knowledge_api.py`, `knowledge_production.py`, `knowledge_store.py` (semantic union, step 5), and `tasks/IMPLEMENTATION_PLAN.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/STATUS.md` (take the current HEAD side; the PM rewrites PM-owned files at the final merge to main). The implementer edits files only and lists, per step, the exact paths for the merge commit and for a separate follow-up commit (I1b, inventory).

## Completion report

### Research evidence (before runtime edits)

| Question | Source / version | Read | Finding | Class |
|---|---|---|---|---|
| Accepted authorization and identity obligations | A2 task at `6c22e84`, T1-T7; DV2 task at `4ce6bf8`; conflicted source | raw | Preserve current asset/assertion/rights/transfer heads, conflicts, horizon, admission snapshot, deadlines, idempotency and ten-field/per-batch identity. Replace the old curator inline loop with A2's shared check. | source-verified |
| Parser family for new sites | Depth task at accepted `58f4c0`; `json_depth.py`; incoming A2/DV2 source | raw | Auto-bundle and embedding HTTP bodies: request 32. Snapshot selection, snapshot asset/authorization, bundle/sidecar/operation, manifests/pointers/state, SQLite records: stored 64. External service-info response: request 32 (versioned wire family), preserving duplicate-field hook and byte cap. | source-verified |
| Exact API and refusal mapping | `json_depth.py`, knowledge API `read_body_model`, production `_read_model` | raw | `loads_bounded(payload, *, max_depth, **json_options)`; `validate_json_bounded(model, payload, *, max_depth, **model_options)` scans UTF-8 internally; do not pass `utf8_only` to the model. Depth/encoding errors subclass ValueError. Request maps 422; stored artifact maps KnowledgeStoredJsonError; stored auto-bundle must catch that class and map 500 auto_bundle_invalid. Snapshot selection retains depth/encoding 422 evidence_not_current, ordinary corruption 409. | source-verified |
| Integration policy and attacks | dry-run Conflicts/Test selection/Risks; Gemini pre-mortem | raw | Documentation union in numeric order, PM files HEAD; inventory must reject newly introduced unbounded sites. Attack ids map to tracked tests below. No new external API or dependency introduced. | source-verified |

### Implementation plan

1. Resolve the eight named conflict files under the invariant above; convert incoming parser siblings and preserve both error hierarchies.
2. Trace I1b across content authorization and placement fixtures; repair only demonstrably stale fixture authority, never relax production checks.
3. Reconcile capability rows by function/parser/ordinal, retain closed exception classifications; inspect A1 candidate precedence against both contracts.
4. Add focused union regressions and map every pre-mortem attack id; run final scoped static/tests once, then 3-10 copied-source mutants and source-scope hashes; clean owned scratch.

The task uses the AGENT_TASK_TEMPLATE.md brief/report/handoff structure; Configuration impact above is complete before runtime edits. No new setting, default, limit or model identity is authorized.

### Tracked pre-mortem attack table

Names below are tracked tests under `tests/unit/`; unchanged A2/DV2 tests run in the final integration selection, not as replayed historical reviews or mutants.

| Attack id | File / test |
|---|---|
| ATK-ID-01 | `test_knowledge_auto_bundle_service`: `test_current_rights_and_transfer_heads_gate_every_surface_t1` (including curator freeze) |
| ATK-ID-02 | `test_knowledge_digest_v2`: `test_server_binds_opted_in_batches_without_changing_legacy_wire`; union embedding-depth test |
| ATK-ID-03 | `test_r3_integration_union`: `test_stored_auto_bundle_depth_maps_to_integrity_error[bundle]` |
| ATK-ID-04 | `test_knowledge_digest_v2`: `test_identity_drift_during_query_fails_before_freeze` |
| ATK-NEG-01 | `test_knowledge_auto_bundles`: `test_clamped_extras_are_never_fetched_and_cannot_fail_the_request_d7` |
| ATK-NEG-02 | `test_knowledge_auto_bundles`: `test_negative_and_verification_roles_never_reach_the_editor_neg_05` |
| ATK-NEG-03 | `test_r3_integration_union`: `test_auto_bundle_ingress_is_bounded_before_service` (257 keywords plus depth 33) |
| ATK-UNI-01 | `test_knowledge_auto_bundles`: `test_default_ignorables_vanish_and_blank_symbols_split_uni_07`; stable normalization properties |
| ATK-UNI-02 | `test_r3_integration_union`: `test_auto_bundle_ingress_is_bounded_before_service` (UTF-16) |
| ATK-UNI-03 | `test_knowledge_auto_bundles`: `test_mixed_script_keyword_is_refused_uni_02` |
| ATK-CON-01 | `test_knowledge_auto_bundle_service`: `test_concurrent_identical_freezes_share_one_bundle_and_jobs_overlap` |
| ATK-CON-02 | `test_knowledge_digest_v2`: `test_close_drains_inflight_bound_freeze_without_artifacts` |
| ATK-CON-03 | `test_knowledge_auto_bundle_service`: `test_auto_freeze_keeps_the_snapshot_captured_at_admission_con_01` |
| ATK-PRO-01 | `test_knowledge_auto_bundle_service`: separator-identifiers test and `test_service_routes_admit_no_traversal_property` |
| ATK-PRO-02 | `test_knowledge_auto_bundle_service`: `test_pixel_bound_drops_only_that_candidate_at_freeze_d7`; blob-route bounds/currentness test |
| ATK-PRO-03 | `test_knowledge_auto_bundle_service`: `test_blob_route_serves_member_blobs_with_bound_headers` (canonical create/read byte equality and sorted sets) |
| ATK-FAIL-01 | `test_r3_integration_union`: stored-depth bundle/sidecar HTTP mappings |
| ATK-FAIL-02 | `test_r3_integration_union`: snapshot parse-before-rights refusal; T1 table covers valid bytes with revoked rights |
| ATK-FAIL-03 | `test_knowledge_digest_v2`: `test_embedding_error_never_falls_back_to_lexical_freeze` |
| ATK-FAIL-04 | `test_knowledge_auto_bundle_service`: oversized blob, lost/tampered blob and T1 blob-route tables |
| ATK-DEPTH-01 | `test_r3_integration_union`: auto ingress spy proves model parser is never called |
| ATK-DEPTH-02 | `test_r3_integration_union`: snapshot-selection spy plus depth-limit property |
| ATK-DEPTH-03 | `test_r3_integration_union`: snapshot_asset/authorization spies; closed capability inventory |
| ATK-DEPTH-04 | `test_r3_integration_union`: embedding ingress model-parser spy |
| ATK-DEPTH-05 | `test_json_depth`: `test_size_and_identity_checks_precede_depth`, real `_read_model`; shared jiter pre-parser tests; closed inventory pins pointer/manifest owner `_read_model` |

### Inventory and A1 reconciliation decisions

- Inventory additions use existing stored limit 64 for durable/operator/artifact/worker/SDK-extension records and schema revalidation. `_json_structure_problems` instead uses `prompt_segments.MAX_SEGMENT_JSON_DEPTH` (256), preserving the existing original-prompt family; external embedding service-info uses request-family 32. No new limit. Sources: depth contract, new-site callers and accepted C07/semantic/E2/QCS paths (raw, source-verified).
- A1 candidate helper: changing compiler precedence is unambiguous from R3-RESID item 4, its explicit PM acceptance (original non-budget refusal survives), and this brief's PM ruling that RESID governs the A1 union. Remove only the budget masking condition; preserve fitting-route early success and budget-only False. Keep unspecified generic-exception behavior unchanged. Rename/invert the budget case in the existing candidate regression. No new budget, authority or setting.
- Final QCS/A1 fixture sweep: exactly one `_QwenRouteBudget` constructor lacked `reference_tag_style`. Its two cases also used the retired V06 adapter form; migrate this labelled geometry double to v7/indexed Qwen plus the real `compile_images_edit_instruction`, retaining geometry equality assertions. No historical evidence file or source validator is changed.

### Configuration audit

No schema/profile/model/resource/lifecycle value is added by R3-INT. Accepted A2/DV2/E2 configuration rows retain their owning audits and run in the selected files. Every integration parser/behavior delta is inventoried here; no source literal is an undocumented deployment default.

| Changed value / behavior | Configuration path / validation | Example / profile | Override or failure test | Literal class |
|---|---|---|---|---|
| Auto ingress stream byte cap and request depth 32 | `knowledge.api.max_request_bytes`; existing strict validated cap; `MAX_REQUEST_JSON_DEPTH` before model parse | existing knowledge profiles | union ingress spy (depth 33, UTF-16, 257 keywords); existing API size-bound tests | configurable cap; protocol-bound depth |
| Embedding streamed body, depth 32 and identity opt-in | `embedding_service.max_request_bytes`; existing cap; schema-0.2 header retained | embedding examples | union ingress spy; DV2 legacy/opted-in identity test; embedding byte-bound tests | configurable cap; protocol-bound depth/header |
| Curator selection currentness | existing bundle limits and rights expiry, shared A2 head/payload/conflict checks | knowledge example | T1 three-surface drift table; rights-call mutant | safety-bound |
| Snapshot selection depth 64 and depth error 422 | `MAX_STORED_JSON_DEPTH`; typed pre-parser errors retained | no profile: stored protocol | union snapshot spy/property | protocol-bound |
| Snapshot asset and authorization depth 64 | same stored constant; preserve A2 409 evidence_not_current | no profile: stored protocol | union snapshot spies; existing payload/rights tables | protocol-bound |
| Current assertion JSON projection depth 64 | same stored constant; canonical comparison unchanged | no profile: stored protocol | T1 curator table; inventory | protocol-bound |
| Auto bundle/sidecar bounded read and 500 integrity mapping | frozen byte size/hash plus `knowledge.api.max_response_bytes`; `_read_model` stored 64; catch KnowledgeStoredJsonError | existing knowledge profiles | union stored-depth bundle/sidecar HTTP tests; T7 frozen-bound override | configurable bytes; protocol-bound error/depth |
| Blob exceptions coexist with stored-JSON exception | no setting; preserve existing hierarchy and refusals | n/a | A2 oversized/lost/tampered blob tables | protocol-bound |
| External embedding service-info depth 32 | `knowledge.embedding.max_response_bytes`; existing streamed cap and unique-field hook | external knowledge example | union external-depth spy; DV2 duplicate/malformed/oversize tests | configurable bytes; protocol-bound depth |
| Candidate attestation and support approval round trips depth 64 | existing stored constant, retain strict field validation and owned snapshot | n/a | candidate/support/relation tests; inventory | protocol-bound |
| Relation proposal and final-count CLI parses depth 64 | existing operator byte caps; canonical and strict JSON checks retained | existing correction profile | correction operator and semantic-attestation tests; inventory | configurable caps; protocol-bound depth |
| Gemma artifact JSON depth 64 | existing manifest size/hash verified before parse; stored constant | Gemma profile | embedding artifact corruption/manifest tests; inventory | artifact-bound identities; protocol-bound depth |
| Qwen geometry response/provenance/observation depth 64 | existing response/artifact caps and hashes; stored constant | existing Qwen profiles | Qwen geometry/qualification tests; inventory | configurable caps; artifact-bound hashes; protocol-bound depth |
| Qwen diagnostic launch/result depth 64 | existing worker byte cap; stored constant | existing diagnostic profile | Qwen condition-size tests; inventory | configurable cap; protocol-bound depth |
| Semantic attestation, final-count authority/report parses depth 64 | existing strict codec/byte/hash checks; stored constant | existing correction profiles | semantic attestation/content/placement tests; inventory | protocol-bound |
| Original-prompt JSON structure depth 256 | `prompt_segments.MAX_SEGMENT_JSON_DEPTH`, existing prompt-family limit | n/a: protocol | semantic checklist tests; depth inventory | protocol-bound |
| WP8 relation envelope JSON depth 64 | existing report hash first; stored constant; strict model parse retained | existing evaluation profiles | WP8 report/evaluation tests; inventory | protocol-bound |
| Candidate compiler reason survives later budget refusal | no setting; fitting-route early success and budget-only False retained | n/a | renamed candidate helper table; candidate-mask mutant | safety-bound |
| Placement assembly fixture authority | explicit `review_required`, exact plan/policy/config/job/region/capability/seed capability double | test fixture only | repaired placement scenarios plus omission refusal | test-only |
| QCS/A1 geometry fixture contract | explicit `qwen_angle`, v7/indexed projection and real compiler | test fixture only | two shared-plan geometry cases pass with equality assertions retained | test-only |

Retained literals outside these rows are unchanged accepted A2/DV2/E2 identities, wire/schema constants, security invariants and configured settings, classified in their task audits. The closed inventory keeps prior documented library/YAML/B3 residual rows unchanged. No `defect` literal or unexplained new unbounded row remains.

### Work completed and acceptance result

- All eight file conflicts resolved: numeric note-index union; three PM files byte-equal HEAD; four code files retain A2 T1-T7, DV2/E2 identity and depth admission. Incoming snapshot/service-info siblings are bounded. Git index remains untouched (UU entries await PM staging).
- I1b is a stale authority fixture, repaired with explicit review-required, exactly bound labelled capability; omission still refuses. The depth inventory is 182 rows, with zero unknown/new unbounded sites; two inherited STRING-TOKEN classes are preserved. Candidate compiler masking removed only under the explicit RESID ruling. QCS geometry fixture migrated to the accepted A1 wire contract.
- Result: **NOT READY** for batch acceptance. The 79-file run has 7,968 passed, 52 skipped, 3 failed and 12 teardown errors (597.25 s). The two QCS failures are fixed and pass in the final delta. Remaining failure: I3, installed WeeLLM revision mismatch. Remaining errors: WinError 32 during legacy `_remove_project_tmp` teardown, ten SQLite files and two intentionally stranded lease locks. No source behavior assertion failed in those twelve tests; no baseline reproduction is claimed. Fixture-cleanup code and refusal gates were not altered.
- Coverage completion: 22 additional existing files named by the accepted task reports ran once (`supplemental-selection.json`): 1,297 passed, 5 skipped, 18 failed, 10 teardown errors (452.54 s). All 18 failures reach the unchanged owned-venv path guard; the worktree has no `.venv` (doctor, FLUX native launcher, Qwen capacity-one and 15 editor-process cases). The ten errors are SQLite teardown WinError 32 in correction-jobs fixtures. These are additional acceptance blockers, not waived by the allowed I3 exception. Historical `test_reviewed_ledger.py` is absent; the concrete attempt-6/simulation files were run instead. Total coverage is 101 distinct files; no full suite or baseline replay.
- Development-only failures: five new-test setup mistakes (wrong record-copy API/helper import), then corrected; one import-sort finding corrected before final lint. QCS delta first exposed the old V06 fixture after fixing its missing constructor field; corrected as a whole contract class. A mutant anchor assertion interrupted before mutation; resumed without replaying the successful control or M1.
- Self-review covered correctness, failure/status mapping, rights/identity/hash order, sibling parsing sites, configuration rows, lifecycle/admission preservation, tests/properties, docs union and Git/storage boundaries. Independent review remains PM work; no live quality/performance claim.

### Checks and exact commands

Python 3.12.10 / pip 25.0.1, pytest 9.1.1, xdist 3.8.0, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1, Pydantic 2.13.5, Hypothesis 6.168.3. Canonical venv read-only; package origin asserted inside pytest at session start/finish in controller and both workers. Every final-tree check ran once for its bytes; repeats were limited to changed test/import/manifest bytes. Native Linux was not run (mypy Linux is static).

| Check | Result / retained report |
|---|---|
| Ruff full tree | PASS, `reports/r3-integration/ruff-check.log` |
| Format / Flake8 full tree + subsequent test-only deltas | PASS; `ruff-format.log`, `flake8.log`, `*-qcs-final.log`, `format-delta.log`, `flake8-delta.log` |
| Mypy win32 / linux, full configured src | PASS, 183 files each; `mypy-*.log` |
| 79 focused files | Original counts above; `pytest.log`, `focused.xml`, exact `test-selection.json` |
| Manifest/indirection and first QCS delta | 207 passed, 2 old-V06 fixture failures; `pytest-delta.log`; manifest/indirection bytes unchanged afterwards |
| Final QCS contract delta | 2 passed; `pytest-qcs-final.log` |
| Copied-source mutation control | 33 passed; `control.log` |
| Targeted integration mutants | 5/5 killed: M1 five DID-NOT-RAISE failures; M2 recursive-parser assertion/depth-code failure; M3 422 versus 500; M4 recursive-parser assertion; M5 compiler DID-NOT-RAISE. `mutants.json` and individual logs |
| Supplemental accepted-task files | 1,297 passed, 5 skipped, 18 owned-venv failures, 10 SQLite teardown errors; `pytest-supplemental.log/.xml`, `supplemental-selection.json` |
| Source hashes / evidence scopes | `source-hash-scopes.json`: 108 changed source files versus observed main, all 11 recorded scopes affected; no CRLF; three PM files exactly HEAD |
| Cleanup / mutation isolation | `cleanup.json`: 23 owned trees removed (R3-INT scratch plus 22 evidenced failed-test UUID trees), 644,066,895 bytes (614.2 MiB) reclaimed, zero residuals; all 108 frozen source hashes unchanged after mutants |
| Git diff whitespace / markers | scoped diff --check passes; no conflict markers in the eight files; no index/commit/push operation |

The wrapper launches these expanded child commands (PowerShell spelling; complete resolved argv/environment also appears as each log's first JSON line). Tiny origin/entry scripts are archived with the reports when scratch is removed.

```powershell
$r3root = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-integration'
$r3py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$r3root/src"
$env:R3_EXPECTED_SRC = "$r3root/src"
$env:TEMP = "$r3root/.tmp/r3-int/temp"
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:RUFF_CACHE_DIR = "$r3root/.tmp/r3-int/ruff"
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$r3root/.tmp/r3-int/hypothesis"
& $r3py -m ruff check src tests scripts
& $r3py -m ruff format --check src tests scripts
& $r3py -m flake8 src tests
& $r3py -m mypy --platform win32 --cache-dir .tmp/r3-int/mypy-win32
& $r3py -m mypy --platform linux --cache-dir .tmp/r3-int/mypy-linux
$selection = Get-Content tasks/reports/r3-integration/test-selection.json -Raw | ConvertFrom-Json
& $r3py .tmp/r3-int/pytest_entry.py @selection -o "pythonpath=$r3root/src" -n 2 --basetemp "$r3root/.tmp/r3-int/pytest" -p no:cacheprovider -p origin_guard --no-cov --tb=short -ra --durations=15 --junitxml "$r3root/tasks/reports/r3-integration/focused.xml"
& $r3py .tmp/r3-int/pytest_entry.py tests/unit/test_qwen_condition_size.py tests/unit/test_json_depth.py tests/unit/test_json_inventory_indirection.py -k 'shared_plan_propagates or closed_capability_inventory or inventory or parser_alias' -o "pythonpath=$r3root/src" -n 2 --basetemp "$r3root/.tmp/r3-int/pytest-delta" -p no:cacheprovider -p origin_guard --no-cov --tb=short -ra --durations=15 --junitxml "$r3root/tasks/reports/r3-integration/pytest-delta.xml"
& $r3py .tmp/r3-int/pytest_entry.py tests/unit/test_qwen_condition_size.py -k shared_plan_propagates -o "pythonpath=$r3root/src" -n 2 --basetemp "$r3root/.tmp/r3-int/pytest-qcs-final" -p no:cacheprovider -p origin_guard --no-cov --tb=short -ra --durations=15 --junitxml "$r3root/tasks/reports/r3-integration/pytest-qcs-final.xml"
$supplemental = Get-Content tasks/reports/r3-integration/supplemental-selection.json -Raw | ConvertFrom-Json
& $r3py .tmp/r3-int/pytest_entry.py @supplemental -o "pythonpath=$r3root/src" -n 2 --basetemp "$r3root/.tmp/r3-int/pytest-supplemental" -p no:cacheprovider -p origin_guard --no-cov --tb=short -ra --durations=15 --junitxml "$r3root/tasks/reports/r3-integration/pytest-supplemental.xml"
& $r3py -m ruff check tests/unit/test_r3_integration_union.py tests/unit/test_qwen_condition_size.py
& $r3py -m ruff format --check tests/unit/test_r3_integration_union.py tests/unit/test_qwen_condition_size.py
& $r3py -m flake8 tests/unit/test_r3_integration_union.py tests/unit/test_qwen_condition_size.py
git diff --check -- src tests docs/note/README.md tasks/R3_INTEGRATION_TASK.md tasks/LESSONS_LEARNED.md
```

The last three static commands were issued per changed test file as recorded in the delta logs; their equivalent combined spelling above is not a claim of an extra run. Development selection is documented in the preceding result paragraph, not counted as frozen acceptance.

Mutation runs use the same interpreter/guard/flags with both path settings switched to the copied source, at most two workers total. Exact copied-tree commands:

```powershell
function Invoke-R3Mutant($name, $nodes) {
    $src = "$r3root/.tmp/r3-int/$name/src"
    $env:PYTHONPATH = $src
    $env:R3_EXPECTED_SRC = $src
    $env:TEMP = "$r3root/.tmp/r3-int/$name/temp"
    $env:TMP = $env:TEMP
    $env:TMPDIR = $env:TEMP
    $env:HYPOTHESIS_STORAGE_DIRECTORY = "$r3root/.tmp/r3-int/$name/hypothesis"
    & $r3py .tmp/r3-int/pytest_entry.py @nodes -o "pythonpath=$src" -n 2 --no-cov -p no:cacheprovider -p origin_guard --basetemp "$r3root/.tmp/r3-int/$name/pytest" --tb=short -ra
}
$rights = 'tests/unit/test_knowledge_auto_bundle_service.py::test_current_rights_and_transfer_heads_gate_every_surface_t1'
$union = 'tests/unit/test_r3_integration_union.py'
$candidate = 'tests/unit/test_flux_correction_prompt_budget.py::test_candidate_budget_helper_preserves_compiler_reason_without_budget_masking'
Invoke-R3Mutant control @($union, $rights, $candidate)
Invoke-R3Mutant M1-rights-call @($rights, '-k', 'curator_freeze and not rights_reapproved_unchanged')
Invoke-R3Mutant M2-snapshot-parser @($union, '-k', 'snapshot_union')
Invoke-R3Mutant M3-stored-error @($union, '-k', 'stored_auto_bundle_depth')
Invoke-R3Mutant M4-embedding-parser @($union, '-k', 'embedding_depth_and_identity')
Invoke-R3Mutant M5-candidate-mask @($candidate)
```

| Mutant | Exact delta | Required assertion |
|---|---|---|
| M1-rights-call | Remove curator `await self._require_current_selection(selections, rights_horizon=evaluated_at)` | Revoked/narrowed rights must refuse before writing |
| M2-snapshot-parser | `_snapshot_selection`: replace `loads_bounded(document.searchable_text, max_depth=MAX_STORED_JSON_DEPTH)` with `json.loads(document.searchable_text)` | Recursive-parser spy/depth property fails |
| M3-stored-error | `_load_auto_bundle`: remove `KnowledgeStoredJsonError` from except tuple | Stored depth must map 500, not 422 |
| M4-embedding-parser | Replace bounded EmbeddingHttpRequest call with `EmbeddingHttpRequest.model_validate_json(bytes(request_body))` | Ingress recursive-parser spy fails |
| M5-candidate-mask | Restore only `_candidate_flux_budget_fits` from pre-integration `982d9af8bf25d331731b119d3baeb8ccb27b6c08` | Later budget must not mask compiler reason |

**not_run:** full suite, excluded fixture-cleanup integration/baseline reproduction, native Linux, hosted CI, GPU/model/provider/network/live qualification, quality/performance acceptance, installs, Git staging/merge/commit/push, unrelated historical mutants and evidence rebinding. Fresh Sol/Gemini and final Opus review remain PM work.

## Handoff

- **Current status:** REVIEWING, **NOT READY**; implementation and scoped verification complete, Git merge remains pending PM staging. Remaining acceptance blockers: I3, 18 owned-venv prerequisites, 22 fixture teardown errors. No independent acceptance, live quality or performance established.
- **What was already done:** eight file conflicts, I1b/QCS fixture contract classes, A2 x depth sibling union, 182-row closed inventory, narrowly authorized candidate no-masking fix, all 101 accepted-task/focused files, final changed-test/manifest checks, five killed mutants and source-scope hashes. Configuration/research/attack tables and commands above own the evidence.
- **Cleanup:** owned scratch and the 22 completed-run fixture trees removed without traversing links; guard/entry provenance and small cited reports retained under `tasks/reports/r3-integration/`. Protected model/venv/credential/runs trees, outside dry-run evidence and Git metadata remain untouched.
- **What the next agent must do:** triage the out-of-scope cleanup and owned-venv blockers; fresh Sol/Gemini review of this delta and final Opus review per PM policy; stage the ten merge-resolution paths while preserving other incoming staged content, commit the merge, then the 19 follow-up paths plus cited reports. Exact per-commit lists: [commit-paths.json](reports/r3-integration/commit-paths.json). Do not restage `qwen21_qualification.py` before the merge: its incoming scope delta is staged, its parser edits are for the follow-up. Requalify all affected scopes from [source-hash-scopes.json](reports/r3-integration/source-hash-scopes.json); no evidence rebinding.
- **What must not be repeated:** unchanged-byte checks/old mutants, full suite in this worktree, Git writes by this implementer, installing/changing the canonical venv, excluded A3/R3-P/fixture-cleanup integration, pins/refusals/default weakening, secrets inspection or live calls. Only new/fixed bytes and unresolved blockers justify new checks.

## Attempt 2: Windows handle ownership

- **Task / role:** R3-INT attempt 2; integration developer, GPT-6.1 Sol, high effort; no skills required.
- **Objective / scope:** repair test-owned SQLite connections and intentionally stranded synthetic leases in the four PM-named test modules; preserve strict R3-RESID deletion and production fail-closed lease retention. Baseline commits: `594149a`, `6a2273e`.
- **Acceptance / constraints:** only those four modules and new leak regressions; Windows, canonical venv read-only, source-origin guard, at most two workers, worktree-local scratch, changed-file static checks and three focused mutants. No Git writes, installs, network, GPU, models, providers or secrets access; excluded fixture-cleanup branch stays excluded.
- **Configuration impact:** None: test resource ownership only. No production close path, setting, schema, profile, lease policy, deadline, deployment path or material default changes. Existing transaction commit/rollback semantics are retained alongside explicit connection closure.
- **Plan:** close every sibling raw connection at its test owner; release captured synthetic stranded leases in an opt-in fixture after assertions; prove real open handles still fail strict removal; run the requested checks, record all results, remove owned scratch.

### Research evidence (before code)

| Question | Primary source and version | Read | Finding | Class |
|---|---|---|---|---|
| Does SQLite's context manager close its connection? | Installed CPython 3.12.10, SQLite 3.49.1: `sqlite3.Connection.__exit__.__doc__` | Raw | Transaction commit/rollback only; it does not provide connection closure. Preserve the transaction context inside an outer closing context. | documented |
| Does `closing` release on errors without suppression? | Installed CPython 3.12.10 `contextlib.closing`, `inspect.getsource` | Raw | `__exit__` calls `thing.close()` directly; no retry, GC or error suppression. | source-verified |
| Do production stores own a leaked connection? | `knowledge_store.py::_connection/_connect`, `correction_jobs.py::_connection` at `6a2273e` | Raw | Both close in `finally`, including validation/open failures. The PM-listed SQLite handles originate in raw test connections. | source-verified |
| Why do the lease tests retain descriptors? | `gpu_lease.py::_LeasedBackend.aclose`, `GpuLease.release`, `GpuLeaseManager._try`; `test_embedding_server.py` at `6a2273e` | Raw | Synthetic unload failure intentionally strands a lease. Capture successful test acquisitions and explicitly release only in the opted-in test fixture's teardown, after fail-closed assertions. | source-verified |
| Must deletion failures remain visible? | `tests/conftest.py::_remove_project_tmp/_project_tmp_scope`, R3-RESID strict teardown, PM attempt-2 triage | Raw | `shutil.rmtree` errors propagate. Keep these bytes unchanged; deliberately held SQLite/lease handles must still fail Windows deletion. | source-verified |

### Completion report

- **Work completed:** close 45 raw SQLite context sites (2 API, 25 knowledge-store, 18 correction-job sites) with `closing` outside the original transaction context. Also make `_copy_knowledge_database` close the first connection if opening the second fails. An opt-in `stranded_lease_owner` fixture captures actual synthetic-test acquisitions and releases them after service shutdown and assertions; its `project_tmp` dependency guarantees release precedes strict deletion.
- **Result:** Windows teardown blocker fixed: 192 unique tests passed, 3 symlink-privilege skips, zero unexpected teardown errors. Two new leak cases prove SQLite and GPU lock handles still make strict teardown raise WinError 32. No production or `tests/conftest.py` changes (byte comparison with `6a2273e` verified); no GC, added sleep, retry or suppression.
- **Problems / remaining:** strict mypy on these historically untyped tests remains red: exactly 130 baseline diagnostics, zero additions or removals. Source resolution was corrected with worktree `MYPYPATH`; a newly inferred SQLite/file alias collision was fixed. PM must triage that existing typing debt rather than treat mypy as green. I3 remains a requalification prerequisite; the 18 owned-venv cases are `not_run` here per PM triage.
- **Self-review:** checked transaction exit order, failure/partial-open closure, fixture teardown order, synthetic-only lease ownership, fail-closed production policy, all raw-connect siblings, unchanged strict deletion, Windows/Linux portability (new leak cases skip on Linux), configuration/literals, source binding, targeted mutant evidence, docs and owned cleanup. No independent review or live quality/performance acceptance claimed.

### Per-test root causes (22 original teardown errors)

Module names below refer to `tests/unit/test_<module>.py`. All SQLite rows were live test-owned connections: their original transaction contexts did not close them. The fix is closure at the stated owner, including exceptional exits; all rows passed with clean teardown in this attempt.

| Module | Exact test node | Handle still open / owner |
|---|---|---|
| embedding_server | `test_failed_unload_strands_the_lease_and_marks_the_service_unhealthy` | `gpu-leases/gpu-0.lock`: service wrapper's intentionally stranded synthetic lease; opt-in fixture releases it after shutdown. |
| embedding_server | `test_stranded_factory_refuses_a_cuda_load_at_once` | `leases/gpu-1.lock`: returned wrapper's intentionally stranded lease; same fixture releases after assertions. |
| knowledge_api | `test_jsonl_deep_last_record_has_no_partial_store_write` | `knowledge-api.sqlite3`: test's record-count connection. |
| knowledge_api | `test_conflict_mid_transaction_failure_rolls_back_every_head_and_audit` | `knowledge-api.sqlite3`: test's rollback-count connection; production transaction closes already. |
| knowledge_store | `test_store_enables_wal_and_persists_append_only_versions_and_audit` | `knowledge.sqlite3`: test's immutable-record/audit probe connection. |
| knowledge_store | `test_store_rejects_same_inode_same_instance_snapshot_rollback` | Live database and old snapshot: test-owned backup/identity/checkpoint connections; raw file overwrite streams already close. |
| knowledge_store | `test_store_migrates_v1_identity_once_and_rejects_newer_schema` | Legacy, missing-identity and newer-schema databases: test's setup and verification connections. |
| knowledge_store | `test_store_migrates_schema_two_additively_and_keeps_its_records` | Database: test's downgrade and migration-verification connections. |
| knowledge_store | `test_store_schema_three_without_its_token_table_fails_closed` | Database: test's token-table removal and refusal-verification connections. |
| knowledge_store | `test_store_pre_token_schema_with_a_token_row_is_not_rewritten` | Database: test's schema downgrade and unchanged-schema probe connections. |
| knowledge_store | `test_store_commit_tokens_are_immutable` | Database: test's expected failing UPDATE/DELETE connection. |
| knowledge_store | `test_schema_three_migration_preserves_legacy_golden_records_etags_audit_and_tokens` | Database: test's pre/post migration golden-state connections. |
| correction_jobs | `test_wal_idempotency_etag_and_append_only_artifacts` | `jobs.sqlite3`: test's expected immutable-artifact UPDATE failure connection. |
| correction_jobs | `test_database_schema_four_migrates_identity_and_newer_schema_is_rejected` | `schema-migration.sqlite3`: test's schema downgrade/identity verification connections. |
| correction_jobs | `test_schema_five_store_migrates_additively_and_keeps_its_records` | `schema-five.sqlite3`: `_downgrade_to_schema_five` and test's migration probe connections. |
| correction_jobs | `test_schema_six_store_without_its_current_token_fails_closed` | `token-missing.sqlite3`: test's token removal connection. |
| correction_jobs | `test_commit_tokens_are_immutable` | `token-immutable.sqlite3`: test's expected failing token UPDATE/DELETE connection. |
| correction_jobs | `test_restored_generation_reached_again_by_another_instance_is_detected[1]` | `aba-1.sqlite3` / snapshot: `_backup` source and destination connections. |
| correction_jobs | `test_restored_generation_reached_again_by_another_instance_is_detected[2]` | `aba-2.sqlite3` / snapshot: same backup owner; parameter sibling covered. |
| correction_jobs | `test_database_instance_is_revalidated_after_each_use` | `at-use-identity.sqlite3`: test's `external` tamper connection; store-owned connection already closes on rejection. |
| correction_jobs | `test_same_inode_same_instance_snapshot_rollback_is_rejected` | `generation-live.sqlite3` / snapshot: test's backup and restore connections. |
| correction_jobs | `test_invalid_and_terminal_transitions_leave_head_and_journal_unchanged` | `jobs.sqlite3`: test's unchanged-journal verification connection. |

### Checks and mutation evidence

| Check | Actual result | Evidence under `tasks/reports/r3-integration-attempt2/` |
|---|---|---|
| Four affected modules, Windows, 2 workers | 190 passed, 3 symlink skips; zero teardown errors. First run also collected the new module, which had an import error; corrected to `tests.conftest`. | `pytest.log` |
| New deliberately leaked SQLite / lease regressions | 2 passed; exact WinError 32 asserted and each deliberate handle explicitly released afterward. | `pytest-leak-delta.log` |
| SQLite/file alias correction delta | 1 passed (already counted among the 190); unchanged tests not repeated. | `pytest-alias-delta.log` |
| Ruff / format / flake8, five changed modules | Pass; after new import and alias edits, only those two files rechecked. | `ruff.log`, `format.log`, `flake8.log`, corresponding `*-final-delta.log` |
| Strict mypy, changed modules, worktree source resolved | FAIL, 130 errors in four legacy modules; exact diagnostic multiset equals `6a2273e`. New file and new fixture have no diagnostics. | `mypy-final.log`, `mypy-baseline.log`, `mypy-comparison.json` |
| M1 remove knowledge-store connection closure | Killed: body passes, strict teardown raises WinError 32. | `M1-sqlite-store.log` |
| M2 remove intentional stranded-lease release | Killed: body passes, strict teardown raises WinError 32. | `M2-stranded-lease.log` |
| M3 remove correction-job connection closure | Killed: body passes, strict teardown raises WinError 32. | `M3-sqlite-jobs.log` |
| Hash/origin/environment / cleanup | Mutants use copied tests and real worktree source; controller and workers assert origin inside pytest. Original files unchanged by mutations; strict conftest equals baseline. 55,508,385 bytes reclaimed; only small reports and policy-blocked `.ruff_cache` retained. | `mutants.json`, `summary.json`, `commands.json`, `cleanup.json` |
| I3 / 18 owned-venv cases / full suite / Linux / live calls | `not_run`: PM assigned I3 to requalification and owned-venv checks to canonical code freeze; remaining checks outside this Windows delta authorization. | PM triage, this brief |

### Configuration audit

No operational setting or material default changed. All new literals and identifiers are `test-only`; existing production schema, limits, profiles and lease retention remain unchanged.

| Changed behavior/value | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| SQLite test connection closure | None; test-owner lifecycle | `closing` encloses original transaction context, including failing writes | N/A: no runtime profile delta | All 20 original SQLite teardown cases and M1/M3 | test-only |
| Backup partial-open closure | None; test helper lifecycle | Nested acquisition closes first connection on later failure | N/A | Existing restore/migration tests; source review of nested contexts | test-only |
| Synthetic stranded lease release | None; opt-in fixture | Capture successful acquisitions; release in `finally` after shutdown; explicit dependency on `project_tmp` | N/A | Both failed-unload tests retain leases during assertions; M2 kills missing release | test-only |
| Leak regression: SQLite/lease labels, proof table/count, GPU index 0, WinError 32 | None; labelled CPU-only fixtures | Handle remains demonstrably live when strict removal fails, then owner closes it | N/A | Both parametrized new regression cases | test-only |
| Verification source/temp/cache paths and 2 workers | Check environment, not runtime configuration | Absolute worktree containment; origin assertions; read-only canonical venv; mutation hashes | Full commands below | All selected pytest runs; `commands.json`, `summary.json`, `cleanup.json` | test-only |

### Full commands and exact commit paths

Run records with complete argv, allowlisted environment and exit codes are in [commands.json](reports/r3-integration-attempt2/commands.json). Archived `checks.py.txt`, `mutants.py.txt`, `finalize.py.txt` retain runner/mutation/cleanup provenance after scratch removal. Common environment and the acceptance command forms actually used:

```powershell
$w = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-integration'
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$w/src"; $env:R3_EXPECTED_SRC = "$w/src"
$env:TEMP = "$w/.tmp/r3-int2/temp"; $env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$w/.tmp/r3-int2/hypothesis"
$env:XDG_CACHE_HOME = "$w/.tmp/r3-int2/cache"
$env:MYPY_CACHE_DIR = "$w/.tmp/r3-int2/mypy-cache"
$env:RUFF_CACHE_DIR = "$w/.tmp/r3-int2/ruff-cache"
$env:MYPYPATH = "$w/src;$w;$w/tests/unit"
$files = @('tests/unit/test_embedding_server.py', 'tests/unit/test_knowledge_api.py',
  'tests/unit/test_knowledge_store.py', 'tests/unit/test_correction_jobs.py',
  'tests/unit/test_r3_handle_ownership.py')
$entry = 'tasks/reports/r3-integration/pytest_entry.py'
& $py $entry -p origin_guard -o "pythonpath=$w/src" -o cache_dir=.tmp/r3-int2/pytest-cache -n 2 --basetemp="$w/.tmp/r3-int2/basetemp" -q @files
& $py $entry -p origin_guard -o "pythonpath=$w/src" -o cache_dir=.tmp/r3-int2/pytest-cache -n 2 --basetemp="$w/.tmp/r3-int2/leak-basetemp" -q tests/unit/test_r3_handle_ownership.py
& $py $entry -p origin_guard -o "pythonpath=$w/src" -o cache_dir=.tmp/r3-int2/pytest-cache -n 2 --basetemp="$w/.tmp/r3-int2/alias-basetemp" -q tests/unit/test_knowledge_store.py::test_store_rejects_same_inode_same_instance_snapshot_rollback
& $py -m ruff check @files
& $py -m ruff format --check @files
& $py -m flake8 @files
$delta = @($files[2], $files[4])
& $py -m ruff check @delta
& $py -m ruff format --check @delta
& $py -m flake8 @delta
& $py -m mypy --platform win32 --follow-imports=silent @files
# Baseline: same strict check and imports, four Git-read-only snapshots substituted.
& $py -m mypy --platform win32 --follow-imports=silent @files --shadow-file $files[0] "$w/.tmp/r3-int2/baseline/test_embedding_server.py" --shadow-file $files[1] "$w/.tmp/r3-int2/baseline/test_knowledge_api.py" --shadow-file $files[2] "$w/.tmp/r3-int2/baseline/test_knowledge_store.py" --shadow-file $files[3] "$w/.tmp/r3-int2/baseline/test_correction_jobs.py"
# The archived runners generated the three copied tests and used this exact template:
$targets = @(
 @('M1-sqlite-store', 'test_knowledge_store.py', 'test_store_enables_wal_and_persists_append_only_versions_and_audit'),
 @('M2-stranded-lease', 'test_embedding_server.py', 'test_stranded_factory_refuses_a_cuda_load_at_once'),
 @('M3-sqlite-jobs', 'test_correction_jobs.py', 'test_wal_idempotency_etag_and_append_only_artifacts'))
foreach ($t in $targets) {
  $node = "$w/.tmp/r3-int2/mutants/$($t[0])/$($t[1])::$($t[2])"
  & $py "$w/.tmp/r3-int2/mutant_entry.py" -p origin_guard -p tests.conftest -o "pythonpath=$w/src" -o cache_dir=.tmp/r3-int2/mutant-cache -n 2 --basetemp="$w/.tmp/r3-int2/$($t[0])" -q $node
}
```

One PM follow-up commit only: `tasks/R3_INTEGRATION_TASK.md`, `tests/unit/test_embedding_server.py`, `tests/unit/test_knowledge_api.py`, `tests/unit/test_knowledge_store.py`, `tests/unit/test_correction_jobs.py`, `tests/unit/test_r3_handle_ownership.py`, and the 23 exact report paths enumerated in [commit-paths.json](reports/r3-integration-attempt2/commit-paths.json). No runtime source, conftest, index or branch operations belong to this commit.

### Handoff

- **Current status:** REVIEWING; Windows teardown defect class fixed, scoped acceptance evidence complete. Strict mypy retains 130 proven baseline diagnostics pending PM triage; independent acceptance remains PM-owned.
- **What was already done:** per-owner SQLite closure and sibling sweep, opt-in synthetic lease teardown, two strict leak regressions, requested Windows/static checks, three killed mutants, baseline type comparison, self-review and cleanup. Evidence and exact commit paths above.
- **What the next agent must do:** review this test-only delta, triage existing test typing debt, create the single follow-up commit by exact paths, and retain I3/owned-venv checks in their PM-assigned batches. Remove `.ruff_cache` only through a permitted PM action. No environment change needed for this fix.
- **What must not be repeated:** unchanged checks or mutants, full suite in this worktree, excluded fixture-cleanup integration, releasing real stranded production leases, GC/retry/sleep masking, Git writes or live/network/GPU/provider calls by this implementer. Preserve secrets and canonical venv boundaries.

Automatic approval review rejected deletion of the attempt-owned `.ruff_cache` directory as **blocked by policy**. All other owned scratch was removed; no alternative deletion was attempted.

## PM acceptance of attempt 2 (2026-10-08)

- **Reviews:**
  - Gemini round 1 of attempt 1: READY (`tasks/R3_INTEGRATION_REVIEW_1_GEMINI.md`).
  - Fresh Sol review of attempt 2: READY, no findings, 3 reviewer mutants killed (`tasks/R3_INTEGRATION_REVIEW_2_SOL.md` plus `tasks/reports/r3-integration-review2-sol/`).
  - Gemini review of attempt 2: READY, two non-blocking notes (`tasks/R3_INTEGRATION_REVIEW_2_GEMINI.md`).
- **Mypy triage:** the configured mypy gate is `src/image_correction` only (`pyproject.toml` `[tool.mypy] files`). The 130 strict diagnostics in the four legacy test files are unchanged pre-existing typing debt, not a gate failure; nothing is added by this delta.
- **Notes:**
  - The redundant `connection.close()` after `closing(...)` is a residual, to be tidied when those tests are next touched.
  - The PM removed `.ruff_cache` (998 bytes).
- **State:** the DV2 merge and its follow-ups are accepted on this branch.
- **Remaining batch steps, in order:**
  1. User decision on the excluded fixture-cleanup branch.
  2. Merge A3 once accepted.
  3. Run the local full suite once at code freeze; check the 18 owned-venv cases there.
  4. Install WeeLLM phase 2 (I3), then the GPU requalification of the affected evidence scopes (161c).
  5. Push and CI.
