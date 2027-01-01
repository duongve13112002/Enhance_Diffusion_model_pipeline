> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## A3 merge

### Task brief

- **Task name / responsible role:** accepted R3-A3 merge; integration implementer.
- **Task difficulty and assigned model:** high-risk; Codex GPT-6 Astra, high effort (user assignment, not independently verified host identity).
- **Reasoning effort and reason:** high; preserve authorization, evidence, concurrency and parser invariants across both parents.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** resolve the PM-started merge of `557667e` into `4d3bee1` on `r3-integration-20261008`; edit working-tree files only.
- **Current status:** REVIEWING / NOT READY; working-tree conflicts resolved, scoped validation blockers below.
- **What was already done:** PM started merge and preserved/staged PM-owned documents. Prior blocked analysis at `.tmp/pm-state/r3-integration-task-astra-blocked.md` (canonical root) supplies the anticipated table and research; no repeat research.
- **Scope and affected files:** the 13 Python conflicts, narrowly necessary combination regressions and this handoff.
- **Expected output:** resolved files left unstaged, conflict table, checks and configuration audit for PM review/staging.
- **Acceptance criteria:** both parent invariants; unchanged A3 off golden; requested static and bounded CPU delta checks; classify any failures against parents.
- **Constraints and security cautions:** no Git metadata writes, secrets, installs, network/provider/model/GPU calls, full suite or PM-owned document edits. Read-only canonical venv; worktree source, import assertions, at most two pytest workers; owned `.tmp/a3merge` scratch.
- **What must not be repeated:** failed Git merge/lock attempt, old attempt-7 code as acceptance, parent reviews as candidate acceptance, golden re-pin or historical evidence rebinding.

### Research required before code

Reuse the saved analysis, accepted A8/A9 source research and old Gemini map. Inspect actual conflict functions for R3-RESID precedence, bounded parsing, DV2 acknowledgments, placement/semantic gates, U/B/L ordering, exact revocation reasons, H deadlines and deterministic SQLite closure. No new external API research is needed for this project-owned semantic union.

### Configuration impact

No new configuration or material default. Preserve accepted `CorrectionStoreSettings` handoff retry/backoff and busy timeout, `CorrectionReferenceSettings` mode/TTL/expiry/retention and knowledge client settings, durable request/candidate deadlines, `PlacementPlanningSettings`, `PlacementSemanticGuardSettings`, `SupportPreviewSettings`, editor and embedding identity/endpoint/concurrency settings. Schemas remain in `config.py`; accepted staged changes to dev, linux-h200 and eight example/service profiles remain untouched. Preserve DV2 protocol identities, named parser bounds and off-mode identity projections. No new model/family/variant/task/format, provider/path, device/topology/dtype/RAM/VRAM, worker/batch, geometry/inference/seed, cache/output or residency choice. Audit merge-specific behavior below; accepted A3 settings retain their owning task's detailed audit.

### Plan

1. Resolve imports and independent declarations by union; combine shared functions explicitly.
2. Trace callers and automatically merged siblings; add tests for uncovered combinations.
3. Run changed-Python lint/format/flake8, configured mypy and the requested focused test inventory; investigate failures on both parents.
4. Self-review both-parent deltas, protected bytes and literals; record results and clean owned scratch. PM owns independent review, staging and commit.

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Accepted A3 obligations | Saved blocked handoff; `557667e` A9 fix1 Sol and Claude reviews | summary and raw | Preserve 176a/178b, exact pending reasons, unknown outcomes, both deadline clocks and unchanged off golden; N4/N5 remain accepted residuals | documented |
| Merge strategy | `40beece:tasks/R3_A3_MERGE_MAP_GEMINI.md`; actual conflict hunks | saved summary and raw current code | Independent placement and automatic-use readers coexist; declarations/imports need unions; route finalizer must receive candidate deadline | source-verified |
| Integration obligations | `4d3bee1`, current task acceptance and conflicted functions | raw | Keep bounded parsers, DV2 tuple/shield behavior, relation ledger/plan and semantic vetoes, explicit SQLite closure | source-verified |

### Completion report

All 13 Python conflict files are marker-free and left unstaged. Both configured source mypy platforms pass; scoped tests retain three classified blockers. No candidate acceptance, commit or push is claimed.

### Conflict table

Paths in this table are under `src/image_correction/` unless prefixed otherwise. Tests are under `tests/unit/`; names below identify coverage, not a claim that every test passes.

| File | Hunk/function | Integration intent | A3 intent | Resolution | Coverage |
|---|---|---|---|---|---|
| `correction_jobs.py` | Imports; `_TransactionPlacementReader` / `AutoReferenceUse` declarations | Bounded stored parsing; transaction-bound placement proof | File lease; registry-minted dispatch; U/B/L | Keep both readers and imports; no reservation/lock weakening. Bound the newly introduced purge-marker parse | `test_correction_jobs`, `test_reviewed_placement`, A8/A9/storage; new parser union matrix |
| `correction_jobs_api.py` | Imports | Relation candidate attestation | Purge/sweep lifecycle and explicit outcomes | Union imports, preserve both handlers | `test_correction_jobs_api`, `test_auto_reference_artifacts`, config retention lifecycle |
| `correction_pipeline.py` | `CorrectionPipelineInput` fields | Omitted-when-empty relation envelopes (max 1) | Omitted-when-empty route assignments (max 512) | Retain separate fields and their original bounds | Pipeline/validation, support, automatic execution and off golden |
| `editor_client.py` | Imports | Bounded response JSON | Explicit carrier extraction | Both imports; original parser and byte boundary remain | `test_editor_client`, auto reader inventory, depth |
| `editor_service.py` | Imports | Bounded request metadata | Explicit bytes at multipart boundary | Both imports | Service/failure contracts, auto reader inventory, depth |
| `editor_worker_protocol.py` | Imports | Bounded framed JSON | Explicit byte serialization | Both imports | Editor worker/process/telemetry, depth |
| `flux2_private_http.py` | Imports | Bounded response/provenance | Explicit bytes; accepted implementation closure | Both imports; scope definitions left intact | Private HTTP and evidence hash scopes |
| `openai_embeddings.py` | Imports; `_embed` response await | DV2 identity/role acknowledgment tuple; retained validation worker ownership | Admitted work; immediate cancellation revocation | Direct admitted await retains ownership internally and revokes synchronously; retain acknowledgment tuple. An outer `asyncio.shield` would hide cancellation from admission | OpenAI embeddings, DV2; new identity/ack/cancel regression |
| `openai_images_correction_route.py` | Runner return | Candidate deadline replaces support budget after assembly | Final automatic-reference identity judgment | Copy candidate deadline into work, run that work, pass result through original A3 finalizer | Images correction route, auto execution; source trace |
| `requirement_runtime.py` | Imports; stage/semantic factories | Semantic veto table and placement limits | Inert auto-mode stage factory | Retain both factories; pass configured semantic guard into A3's placement limits | Requirement runtime, auto config; new non-default veto regression |
| `reviewed_authorizations.py` | `_stored_review_binding`; `_authorization_payload` | Admitted ledger/plan, relation-aware v2/v3 projection | Bound auto evidence; exclude ephemeral route authority | Retain ledger, plan and auto evidence; independently apply relation projection and ephemeral exclusions | Reviewed authorizations/placement, auto authority, golden |
| `support_assembly.py` | Imports | Bounded stored parsing; relation ceiling | `InstanceOf` use authority and automatic overlay | Union imports; both relation and assignment propagation remain | Support assembly, placement and automatic execution |
| `tests/unit/test_correction_jobs.py` | Depth regression / first WAL test signature | Depth refusal and explicit SQLite closing | Typed fixture and auto-reference tests | Keep depth regression; typed WAL signature; preserve all `closing(...)` contexts | Correction jobs, handle ownership |
| PM-owned live files | PM pre-resolution | Integration bytes | Branch history | Untouched; PM already resolved/staged | Exact-byte comparison with `4d3bee1` |

### Automatically merged interactions

- `correction_production._candidate_flux_budget_fits`: first input refusal was swallowed by the existing broad catch. Preserve it after compiler precedence and before budget refusal; a fitting route still wins. New regression covers budget, later input, compiler and fit siblings.
- New A3 parse sites in `auto_reference_client`, `auto_reference_artifacts`, `auto_reference_audit` and the job-store purge reader now use R3-D's existing request (32) and stored (64) bounds. Duplicate/nonfinite hooks and public refusal classes are retained. Stored bundle calls explicitly select 64; wire uses 32. The closed inventory adds six A3 sites (five bounded, one validated-plan deep copy) and updates the relocated Gemini SDK call while preserving its existing library-internal residual classification.
- `tests/unit/auto_reference_doubles.py`: migrate the labelled bundle fixture from the removed v1 instruction field/test revision to the real validated DV2 identity helper and approved revision. Production validation remains strict. Development probes caught and corrected the helper's dataclass/Pydantic distinction; no model was loaded.
- Generic `prepared_at` lifetime probes now use an observed replacement with real SAM support evidence and the matching reference-audit verdict; they no longer depend on an unattested ADD. Foreign-authority victims in the same helper-dependent test use the same executable operation. Every security assertion remains. The new ADD-versus-replacement control proves that automatic material never bypasses placement authority.
- Reader inventories retain exact equality, adjusted for integration's `_read_artifact` helper and single no-clobber verification read; the maintenance-read sibling still tests metadata-only exports. The publication-race probe hooks `publish_no_clobber` (the current publication door), retains its revocation/file/index cleanup assertions, and passes. The QCS route double explicitly declares correction off and checks candidate-deadline propagation with distinct support/candidate deadlines.
- **Observed semantic incompatibility, preserved fail-closed:** A3's generic `Stored(_support())` fixture constructs ADD without integration's attested placement authority. The merged real registry refuses at `reviewed_authorizations._validate_review_binding`; no resolver mock, authority bypass or test reclassification was added. This blocks many A3 lifecycle tests before their intended assertion.
- **Off identity control:** all nine merged off-mode profile digests exactly equal integration parent `4d3bee1`, using read-only source/config snapshots and import assertions (`reports/r3-a3-merge/profile-{integration,merged}.json`). They differ from A3's older absolute golden pins; golden bytes remain exactly `557667e`. No material integration setting is omitted to force an old hash.

### Configuration audit (merge delta)

The accepted incoming settings/profile audit remains owned by [A3 task, attempt 9 fix round 1](R3_A3_CORRECTION_AUTO_RETRIEVAL_TASK.md#configuration-audit); this merge adds no setting or default and does not edit any profile. These rows audit the operational intersections and every literal category introduced or selected by conflict resolution. Test outcomes are recorded below when complete.

| Operational value or behavior | Configuration path | Validation | Example/profile | Override/failure coverage | Literal class |
|---|---|---|---|---|---|
| Handoff attempts | `correction.store.handoff_max_attempts` | Required strict int 1..100 unchanged | Ten incoming profiles, explicit 3 | A9/fix1 retry override and invalid-input cases | configurable |
| Handoff backoff | `correction.store.handoff_retry_backoff_seconds` | Required finite float >0..60 unchanged | Ten profiles, explicit 0.05 | A9/fix1 0.123 override and failure matrix | configurable |
| Ordinary SQLite wait | `correction.store.busy_timeout_ms` | Existing limits and factory unchanged; B remains nonblocking | Existing correction profiles | Correction jobs WAL test overrides 321 ms; A8 storage | configurable |
| Use lease lifetime | `correction.references.use_lease_ttl_seconds` | Strict positive finite value; bounded by rights/request | Incoming reference profiles | Auto config/use-guard/release-gate tests | configurable |
| Expiry margin | `correction.references.expiry_safety_margin_seconds` | Existing finite range and TTL relationship | Incoming reference profiles | Auto config and lease/deadline boundaries | configurable |
| Retention cadence | `correction.references.retention_sweep_interval_seconds` | Existing strict finite positive interval | Incoming reference profiles | `test_retention_interval_non_default_override`, lifecycle and independent-cadence tests | configurable |
| Candidate and absolute request deadlines | Existing candidate settings; durable job `deadline_at` | Existing finite/aware checks; candidate deadline reaches runner and finalizer | Existing correction profiles | Images route deadline test; A9 fix1 absolute and monotonic H boundaries | configurable |
| Placement hypernym vetoes | `placement_semantic_guard.veto_hypernyms` | Existing validated table, no fallback | dev and correction profiles unchanged | New `test_automatic_add_synthesis_preserves_configured_semantic_veto_override` | configurable |
| Placement synonym vetoes | `placement_semantic_guard.veto_synonyms` | Same original factory receives full guard | Existing profiles | Semantic attestation/profile tests and same table propagation | configurable |
| Request JSON depth | `MAX_REQUEST_JSON_DEPTH` | Pre-parser depth 32; selected for knowledge wire/error/audit | Protocol constant, no profile | New 33-level UTF-8/16/32 refusal matrix; closed inventory | protocol-bound |
| Stored JSON depth | `MAX_STORED_JSON_DEPTH` | Pre-parser depth 64; stored bundle/reply/marker | Protocol constant, no profile | New 65-level refusal matrix, store depth regression | protocol-bound |
| Relation envelope count | Existing input field limit 1 | Preserve original field validator | Existing relation settings unchanged | Pipeline and relation attestation tests | protocol-bound |
| Automatic assignment count | Existing A3 input field limit 512 | Preserve original field validator; empty field omitted | No deployment choice | Automatic execution/pipeline tests | protocol-bound |
| Durable keys and refusal precedence | Existing ledger/plan/auto keys and fixed error types | Both projection rules; first compiler then first input; fitting route wins | N/A | New candidate refusal matrix; reviewed authorization tests | protocol-bound |
| U/B/L, H, ephemeral exclusion, immediate cancellation | Existing authority design | No SQL door under L; no authority serialization; admitted await revokes before owner resumes | No user toggle | New cancellation regression plus A8/A9 (setup incompatibility recorded) | safety-bound |
| DV2 fixture identity | Approved revision from `qwen3_prompt_identity` | Real `EmbeddingRunIdentity` and threshold validation | Labelled synthetic fixture only | Auto bundle fixtures; DV2 identity tests | test-only |
| Test events, 30/60/120 s test budgets, synthetic geometry/hashes/values | Regression tests and labelled fixtures only | Events bound worker ownership; distinct route deadlines; no production effect | N/A | New combination matrix and QCS route fixtures | test-only |

No new artifact-bound runtime literal or unclassified deployment value is introduced. Existing incoming A3 constants and profile fields retain their accepted task classifications. Missing execution coverage caused by fixture refusal is a validation blocker, not a claimed audit pass.

### Checks and exact commands

Runner: [run.ps1](reports/r3-a3-merge/run.ps1); exact initial 61-file selection: [test-files.txt](reports/r3-a3-merge/test-files.txt). Every invocation uses canonical Python 3.12.10 / pip 25.0.1, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `PYTHONPATH` and forward-slash `-o pythonpath`, controller/worker origin assertions, two workers maximum, and `.tmp/a3merge` basetemp/TEMP/TMP/caches. Pytest response files avoid Windows command-length limits. All evidence is Windows CPU unit/contract, synthetic assets and labelled doubles; local mock transports do not qualify a provider.

| Check / command | Result |
|---|---|
| `python -m ruff check <changed-python.txt paths>` | PASS, exact output `All checks passed!`; includes incoming Python, resolutions, added tests and six report scripts |
| `python -m ruff format --check <same paths>` | PASS, exact output `89 files already formatted` |
| `python -m flake8 <same paths>` | PASS, no diagnostics, exit 0 |
| `python -m mypy --platform win32`; `--platform linux` using project configuration | Both PASS: `Success: no issues found in 196 source files`; Linux here is static typing only |
| `powershell -NoProfile -File tasks/reports/r3-a3-merge/run.ps1 -Mode final-tests` | 6,210 passed / 454 failed / 8 skipped, 1,125.13 s; every requested file ran, no full suite |
| Same runner `-Mode delta` ([nodes](reports/r3-a3-merge/delta-nodes.txt)) | 463 passed / 1 failed / 1 skipped, 90.28 s; inventory/QCS repairs and additional relation/embedding-role/knowledge files. The one new control used the wrong scripted verdict, corrected below |
| Same runner `-Mode addition -Nodes tests/unit/test_r3_a3_merge.py::test_automatic_material_never_bypasses_the_attested_addition_gate` | 2 passed, 6.36 s; valid replacement admitted, unattested ADD refused |
| Same runner `-Mode authority-fixture` ([nodes](reports/r3-a3-merge/authority-fixture-nodes.txt)) | 316 passed / 4 failed, 464.96 s; formerly unreachable lifetime assertions now execute. Four test adaptations completed below |
| Same runner `-Mode authority-final` ([nodes](reports/r3-a3-merge/authority-final-nodes.txt)) | 4 passed, 9.86 s; foreign-authority victim, no-clobber race hook and maintenance inventory corrected |
| `python tasks/reports/r3-a3-merge/mutants.py` | Four valid killed mutants: outer shield, ignored semantic veto, masked input refusal, missing wire-depth refusal. One focused test per copied source; source origins asserted |
| `python tasks/reports/r3-a3-merge/parent_checks.py integration --nodes-file .../parent-integration-nodes.txt` | The same 16 missing-project-`.venv` failures reproduced on `4d3bee1`, 3.70 s |
| Same parent runner `a3 --nodes-file .../parent-a3-nodes.txt` | The same 16 failures on `557667e`; 12 controls passed (unchanged golden file plus representative A8 lifetime case), 9.62 s |
| `profile_identity.py <each parent or worktree root>` | Nine merged hashes equal integration; A3 hashes equal its original golden pins |
| `git diff --check -- src tests tasks/R3_INTEGRATION_TASK.md`; conflict-marker scan | PASS; no source/test/task markers |
| Protected byte comparisons | Five PM files equal `4d3bee1`; off golden equals `557667e` |
| Git identity/state | Branch `r3-integration-20261008`; HEAD `4d3bee180c3962479133532db94880be4d2ab9cb`; MERGE_HEAD `557667ebc2d27dfa8fb0bb15d84ca1e51eac1754`; 13 unmerged index entries remain for PM staging |

Final scoped reconciliation is **6,969 passed / 112 failed / 9 skipped**, not a claim of one clean rerun. [Effective results](reports/r3-a3-merge/effective-results.json) replaces each node only with its latest relevant receipt; [check summary](reports/r3-a3-merge/check-summary.txt) retains intermediate results. The baseline run was not repeated wholesale. The shared-fixture dependency scan found no additional previously passing direct/transitive `prepared_at` callers needing replay.

Requested key files: evidence hash scopes **64 passed**; JSON depth **125 passed**; JSON indirection **192 passed**; DV2 **99 passed**; missing-object placement **3,593 passed**; B3 **283 passed / 2 platform skips**; correction jobs **38 passed / 1 platform skip**; handle ownership **2 passed**. New union regression matrix: **27 passed** across the relevant receipts. No golden, attestation check, exact inventory comparison, cleanup assertion or revocation assertion was removed.

Development-only runs: the first broad run was interrupted after a repeated setup-failure class appeared; no pass count is claimed for it. An initial new acknowledgment fixture used `query` rather than `query-v1` (2 timeouts / 5 passes), then the corrected seven cases passed. The first standalone A3 collection exposed the DV2 fixture mismatch; two local fixture corrections were needed before the real attestation refusal became visible. A response-file naming collision produced a no-tests run, and a long 320-node Windows command was refused before pytest started; distinct selection/log files and pytest's supported response files corrected these harness issues. Formatting diagnostics were fixed and verified; final static receipts above are authoritative.

### Remaining blockers and parent classification

| Class | Current failing nodes | Evidence / disposition |
|---|---:|---|
| ADD-specific A3 fixtures lack integration's attested placement authority | 78 | 74 direct setup refusals and four 15 s event waits whose child fails that setup. `ReviewedExecutionRegistry._validate_review_binding` correctly rejects the ADD; `diagnose_authorization.py` exposes the exact `addition requires attested placement authority` cause. Preserve this gate; construct real attested F4 fixtures before claiming these lifecycle/assembly cases covered. These are integration incompatibilities, not failures demonstrated on both parents |
| A3 absolute golden epoch differs from accepted integration profiles | 18 | Nine immutable off-golden assertions plus the same nine assertions reused in A9. A3 parent passes; all merged off-mode hashes equal integration's pre-merge hashes. Cannot satisfy the older pins by dropping newer configuration identity or re-pinning under this assignment. PM disposition required |
| Worktree-local interpreter prerequisite absent | 16 | Exact nodes fail on **both parents** with `ProjectPathError: Required project path does not exist` at `project_editor_python` / `.venv`. Run in PM's canonical code-freeze batch; no install, symlink or path-policy workaround performed |

The complete node list and latest receipt for each failure are in `effective-results.json`; no unclassified failure remains. Parent controls are the exact 16 common failures plus the documented A3 controls; the remaining 78 cases were classified by shared setup/code-path evidence, not individually replayed against both parents.

### Self-review and not_run

| Dimension | Evidence and limitation |
|---|---|
| Authorization / evidence | Both parent gates retained; durable ledger/plan/auto evidence and relation projection coexist. Generic A8/A9 release/cancellation/recovery checks execute after legitimate fixture adaptation. ADD-specific qualification remains blocked |
| Concurrency / lifecycle | U then B then L, no SQL under L, exact-reason revocation/unknown outcomes, absolute and monotonic checks at H and 176a/178b are retained; four new targeted mutants killed. SQLite `closing(...)` and strict fixture teardown retained |
| Parser / identity | New A3 wire/storage sites bounded; exact closed inventories and hash scopes pass. DV2 passes. Source-bound live evidence is stale after runtime changes; none was rebound |
| Configuration / literals | Rows above; non-default semantic guard and deadline propagation checked; incoming profile/default choices unchanged |
| Docs / boundaries | Only assigned task plus cited receipts changed; PM-owned documents and golden untouched. Canonical venv read-only; no Git staging/commit/push, install, real credentials, model/GPU or external provider calls |

**not_run:** full suite (PM code freeze), independent merged-candidate review, native Linux/Ubuntu/Windows CI, live GPU/model/provider/quality/performance, fixed-SQLite and power-loss qualification, historical evidence requalification, author/reviewer mutants unrelated to this union. Accepted A3 N4/N5 residuals remain as recorded in its reviews. No new grammar was introduced; existing deterministic Hypothesis suites ran, exploratory fuzzing was not added.

### Cleanup and frozen receipts

- All tool-owned test/check sessions exited; a scoped process check found no matching test/peer processes. The source snapshot is [196 source hashes](reports/r3-a3-merge/candidate-source-sha256.json); exact static outputs and full pytest XML/logs remain under `tasks/reports/r3-a3-merge/` (about 4.4 MB).
- **Automatic approval review rejected the combined report-archival/cleanup command with `blocked by policy`, before execution.** No archive-original deletion or scratch deletion occurred; no alternative deletion or permission workaround was attempted. `archive-index.json` was confirmed absent.
- Read-only post-rejection inventory: **21,760 files / 562,326,674 logical bytes (about 536.3 MiB)** retained under the exact owned `.tmp/a3merge` root, zero reparse points, **0 bytes reclaimed**. [Cleanup receipt](reports/r3-a3-merge/cleanup-blocked.json) and the unexecuted [owned cleanup script](reports/r3-a3-merge/cleanup.ps1) are retained for the PM. The script checks absolute workspace containment, an explicit creation journal and reparse points before deletion; it was not executed in this session.

### Handoff

- **Current status:** REVIEWING / **NOT READY**. Conflict resolution complete in working files; 112 classified validation failures remain. PM has not staged these resolutions.
- **What was already done:** all 13 conflict unions; bounded A3 parsers/inventory; semantic-veto and deadline propagation; DV2/cancellation union; candidate refusal precedence; legitimate generic lifetime fixture and no-clobber test adaptations; static/source checks, scoped tests, four killed mutants, exact parent controls and protected-byte verification.
- **What the next agent must do:** reconcile the ADD-specific fixtures with real attested F4 authority; obtain PM disposition of the old absolute golden epoch without weakening identity; run the 16 interpreter-dependent cases in the canonical code-freeze batch; arrange independent high-risk review; remove the journaled scratch through a permitted PM action; then PM stages/commits the explicit changed files and performs batch requalification/CI.
- **What must not be repeated:** failed Git metadata operations or permission workarounds; full-suite worktree runs; unchanged parent/release-gate reviews or unrelated mutants; golden re-pin, config-identity omission, fabricated placement authority, permissive reader inventories, swallowed teardown errors or historical evidence rebinding.
- **Lessons for PM:** accepted branch test doubles must be reconciled with the target's current identity and attestation contracts. Keep selection files separate from logs and use pytest response files for long Windows node lists. Protected lessons/status documents were intentionally not edited.

## A3 merge reconciliation

### Task brief

- **Task name / role:** A3 merge reconciliation / integration implementer; user-assigned GPT-6 Astra, high effort (host identity not independently verified).
- **Objective / scope:** reconcile ADD fixtures and attributed profile assertions; preserve production attestation, protected golden bytes, PM files and Git metadata.
- **Current status:** IMPLEMENTING. Prior 112 failures comprise 78 ADD setup, 18 old pins and 16 established interpreter residuals.
- **Expected output / acceptance:** fixture repairs, any necessary production forwarding with combination coverage, per-assertion hash attribution, same scoped selection and requested static checks; one-page handoff.
- **Constraints:** canonical venv read-only; no secrets, network, model, provider or GPU; at most two workers; owned `.tmp/a3merge2` scratch. No Git metadata writes or PM live-file edits.
- **What must not be repeated:** parent residual runs, protected golden re-pin, authority bypass, prior blocked cleanup.
- **Skills:** repository config-audit and handoff-report.

### Research required before code

Trace the current ADD gate, durable placement helper and route consumers; compare each profile identity projection against both parents and attribute changed fields to accepted branch intent. No external API or dependency is introduced.

### Configuration impact

None planned: test fixtures and expected identities only. Existing placement settings, semantic guard, review attestation and automatic-reference configuration remain mandatory and unchanged. If a production forwarding gap is found, it will forward existing registry authority without introducing settings or defaults. All model/provider/resource/device/inference/cache/deadline/lifecycle choices retain the preceding merge audit.

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| ADD authority | Current `reviewed_authorizations.py::_validate_review_binding`, `resolve_placement`, `_validate_support_evidence` | raw | Requires durable proposal, accepted complete attestation, child claim, current configuration and exact plan/support binding | source-verified |
| Existing fixture contract | `reviewed_placement_fixtures.py`, `test_reviewed_placement.py::packet`, real operator fork | raw | Reuse proposal publication and complete test-owned attestation; never bypass registry validation | source-verified |
| Protected golden provenance | `git ls-tree 4d3bee1 tests/unit/test_auto_reference_off_golden.py`; prior snapshot script | raw | File absent on integration parent; incoming A3 bytes are protected pending clarification. Nine old assertions occur here, nine more in A9 | source-verified |

### Plan

1. Build attested ADD fixtures using existing publication/attestation helpers; trace production assembly forwarding and cover the combination.
2. Attribute projected configuration deltas field by field; update only authorized expectations.
3. Run the recorded scoped selection, static checks and evidence-scope gate; classify residuals and clean only newly owned scratch if allowed.

### Independent parent identity evidence and concurrent-writer handoff

This session received the PM's explicit instruction to re-pin the nine off-mode profile digests to integration parent `4d3bee1`. That instruction supersedes the protected-pin wording above for those nine profile pins only; gate outcome pins remain unchanged.

**Ownership blocker:** while this session was reading the fixture, another writer changed `reviewed_placement_fixtures.py`, added `auto_reference_placement_fixture.py`, changed `test_auto_reference_execution.py`, appended the reconciliation brief, and ran `probe`/`probe2` receipts under the same scratch root. None of those changes or test results is claimed as this session's work. A patch failed before applying because the fixture had changed. No conflicting edit was retried. Ownership clarification was requested; implementation and shared test runs remain pending that answer.

**Verified identity result:** fresh `git archive --format=zip 4d3bee1 src configs` and `git archive --format=zip 557667e src configs` exports are under `.tmp/a3merge2/integration` and `.tmp/a3merge2/a3`. Each child process asserts its own source import. All nine full merged identity payloads and digests equal the integration export exactly. The A3 export reproduces all nine incoming old pins. No unexplained identity field remains. No pin was edited by this session.

Commands: canonical `.venv/Scripts/python.exe -s -B tasks/reports/r3-a3-merge2/profile_evidence.py`; then the same command with `compare`. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; parent-specific `PYTHONPATH` for export children, worktree `PYTHONPATH` for merged code; `TEMP`/`TMP` in `.tmp/a3merge2/temp`. The first comparison hit a report-encoding mistake after all exports and computations completed; `compare` fixes that read and validates the existing receipts without repeating exports or profile computations.

Receipts: [export commands and hashes](reports/r3-a3-merge2/export-integration.json), [parent values](reports/r3-a3-merge2/profile-integration.json), [merged values](reports/r3-a3-merge2/profile-merged.json), [A3 values](reports/r3-a3-merge2/profile-a3.json), [every field, old/new value and owning commit](reports/r3-a3-merge2/hash-attribution.json).

Assertion names: **G** = `test_auto_reference_off_golden.py::test_off_mode_profile_digests_equal_the_base_bytes`; **A** = `test_auto_reference_a9.py::test_retry_digest_changes_only_in_auto_mode`. Each table row covers both individually identified parameterized assertions. Old values are recorded in the field receipt; the new values below come only from the fresh parent export.

| Assertions / profile | Parent digest, exactly reproduced by merged code | Intended integration changes (owning commits) |
|---|---|---|
| G[`configs/dev.yaml`], A[`configs/dev.yaml`] | `a44f05c43be4a8f88a56ae891abdfd2f7c4c197d68c714a1f9b6047bc1fe9053` | `339e4a7`, `b557f49`, `c44532d`, `c5ba2c6`, `d48185e`, `e2e93c8` |
| G[`configs/linux-h200.yaml`], A[`configs/linux-h200.yaml`] | `c3ef2ea215d8f15a636ecbef4b40b727b588245e7291df5b3b709292effccf88` | `339e4a7`, `b557f49`, `d48185e` |
| G[`configs/services/correction.example.yaml`], A[`configs/services/correction.example.yaml`] | `6baf684fa3954685f9b312aea8849ebd934f7a1fefeca4ec987181bf90d8f631` | `b557f49`, `d48185e` |
| G[`configs/external-vllm-omni-flux2-klein-9b.example.yaml`], A[`configs/external-vllm-omni-flux2-klein-9b.example.yaml`] | `84638aeab7e8d0d02eb0c5e0019175282bdab580ff9e64f27c948ff69fc194c5` | `339e4a7`, `b557f49` |
| G[`configs/external-vllm-omni-flux2-klein.example.yaml`], A[`configs/external-vllm-omni-flux2-klein.example.yaml`] | `33d5661ed3e83b7e3028df20778adfbf87123f2d2200d2682799891ce7f55a63` | `339e4a7`, `b557f49` |
| G[`configs/r1-c06-three-route-evaluation.example.yaml`], A[`configs/r1-c06-three-route-evaluation.example.yaml`] | `afb012ff9ebdcdbcbf4a3369b6c0b661c9f938c607b24a88bf8edf8436e72dec` | `339e4a7`, `b557f49`, `e2e93c8` |
| G[`configs/r1-gemini-planner-e2e.example.yaml`], A[`configs/r1-gemini-planner-e2e.example.yaml`] | `273e064e2a9afe4f0a0ae87a9f1fb7704830431cd821b20598cabdb4839d3aec` | `339e4a7`, `b557f49` |
| G[`configs/r1-private-flux-evaluation.example.yaml`], A[`configs/r1-private-flux-evaluation.example.yaml`] | `a5aca140bedacf55e232d08fc9c8bdc9cbc14a6adc437170ad7b3d9bd443bca8` | `339e4a7`, `b557f49`, `e2e93c8` |
| G[`configs/r1-white-mug-e2e.example.yaml`], A[`configs/r1-white-mug-e2e.example.yaml`] | `402907441d8b6bf2b8b123b591940309ce5957535c93138732c77f0e5f1f4e17` | `339e4a7`, `b557f49` |

| Commit | Exact intended identity change |
|---|---|
| `b557f49` | `correction.support_preview.relation_envelope_mode`: absent to `disabled`, all nine profiles; C07 relation-envelope configuration. |
| `d48185e` | `placement_semantic_guard`: absent to explicit supported language, hypernym and synonym tables; dev, linux-h200, correction service. |
| `339e4a7` | `knowledge.embedding.family=qwen3_embedding`, `modalities=[text]`, `allowed_image_media_types=[]`: previously absent; all except correction service; E2 identity carried by the DV2 merge. |
| `c5ba2c6` | Dev `editor.local_services.{qwen-image,qwen-image-2048}.qwen_image.condition_size_policy`: absent to `runtime_default`; QCS. |
| `c44532d` | Dev ordered routes prepend Qwen; `max_edit_rounds` 2 to 3; candidate timeout 900 to 1400; job timeout 2400 to 4500; QPREF. |
| `e2e93c8` | WeeLLM revision `de0fa79...` to `f9330d1...`: dev's three local services and four Images routes; C06 local FLUX; private-FLUX local and route. Approved decision-158 pin bump; exact full paths/values in receipt. |

Attribution was checked with read-only `git log 4d3bee1 -S <field/value> -- <config/source>` and `git show <commit> -- <profiles>`. A1 and R3-RESID fixture changes do not account for any additional projected field delta. A3's inert off-mode reference and handoff settings introduce no delta versus `4d3bee1`.

**Production trace:** current OpenAI Images and Gemini routes already pass `registry.resolve_placement(job_id, actor_id=...)` to `composer.compose` after automatic allocation; composer forwards it to support assembly. This is source inspection, not combination-test acceptance. No production file was edited here.

| This session's check | Result |
|---|---|
| Parent/merged identity and incoming A3 pin validation | 9/9 equal in each comparison |
| Ruff on `profile_evidence.py` | `All checks passed!` |
| Ruff format --check on `profile_evidence.py` | `1 file already formatted` |
| flake8 on `profile_evidence.py` | No diagnostics, exit 0 |
| Shared changed-Python checks, configured mypy win32/linux, evidence scopes, same scoped pytest selection | `not_run`: concurrent writer and active probes; no fresh pass/fail/skip count claimed |

**Per-class disposition:** 78 ADD fixtures pending the active writer and stable validation; 18 pins fully attributed and parent-derived replacements ready but not written here; 16 missing-worktree-venv failures retain prior both-parent environment residual evidence, not rerun. No new assertion was weakened.

**Configuration audit:** no runtime configuration, schema, profile, default or authorization changed by this session. Export commit IDs and expected values are test-only evidence pins; paths are task-owned report/scratch paths. No production literal requires an override test. No network, provider, model, GPU, secret access or Git metadata writes occurred. Scratch cleanup is `not_run`: the root is shared with another active task; parent exports and small reports are retained. Do not delete the root based on this session's ownership alone.

- **Current status:** BLOCKED on concurrent-writer ownership; identity research complete.
- **What was already done:** fresh parent exports, isolated computations, exact payload equality, old-pin reproduction, complete per-assertion field attribution.
- **What the next agent must do:** coordinate one writer; use the recorded parent values for the authorized nine pins; finish attested ADD fixtures and combination tests; run the requested stable selection and static checks; PM reviews/stages/commits.
- **What must not be repeated:** simultaneous fixture writes, tests over changing files, parent controls for the 16 known residuals, Git metadata commands, pinning merged-only values, weakening attestation, or deleting another task's active scratch.

### A3 merge reconciliation: PM-confirmed ownership continuation

The PM's second ownership confirmation assigns the existing working tree and
`reports/r3-a3-merge2/` to this continuation. The earlier concurrent-writer blocker
and protected-profile-pin restriction above are superseded. No Git metadata operation
is authorized. The nine integration-parent values in the per-assertion table above
are now the golden profile pins; the original three gate-outcome pins stay unchanged.

**Research evidence:** the existing parent exports, isolated import assertions and
full identity payload receipts were inspected; `profile_evidence.py compare` verifies
9/9 parent/merged equalities and reproduces the old pins on A3. The field/commit table
above remains the attribution for both assertions per profile (18 total). No new
external API, dependency, configuration field or production default is introduced.

**Fixture reconciliation:** `reviewed_placement_fixtures.py` adds a labelled one-hat
A3 case using the existing proposal generator. `auto_reference_placement_fixture.py`
uses the existing publication helper and `valid_attestation`, writes the complete
test-owned attestation, records an accepted hash-bound decision, claims the child,
and supplies validated settings to the real registry. `test_auto_reference_execution.py`
binds its ADD plan, request, support masks and provenance to that proposal; dependent
assembly factories pass the resulting registry authority. Initial plan construction
uses the existing labelled capability helper; execution authority is independently
resolved from durable artifacts, never from that helper token.

**Production trace:** OpenAI Images and Gemini already call
`prepare_auto_reference_support`, then pass `registry.resolve_placement` into
`ReviewedCorrectionComposer.compose`, which forwards it to support assembly.
No production forwarding gap was found and no runtime file is changed by this
reconciliation. Combination regressions cover automatic allocation plus attested
ADD, missing authority refusal, corrupted durable attestation refusal and the
unchanged REPLACE path. Evidence remains CPU unit / mock_contract only.

### Reconciliation configuration audit

| Changed value / behavior | Configuration path / validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| One-hat ADD, q1, normalized placement box, synthetic source | Test proposal passes existing placement/parser/ledger checks | `placement_fixture("A3")`; C02/C05 retained | Execution allocation/assembly and missing-authority refusal; reviewed-placement suite | test-only |
| Complete attestation, reviewer/child IDs, accepted decision, five-minute fixture deadline | Existing source-attestation parser, proposal hash, publication and child claim; real registry revalidation | `attested_addition_store` | `test_automatic_material_never_bypasses_the_attested_addition_gate[add]` corrupts actual attestation | test-only |
| ADD fixture model/route/capability, guard/planning settings and 65,536-pixel cap | `RuntimeSettings.model_validate`, resolved profile and configuration hash; proposal binds all limits | Test-owned dev-derived settings; no tracked profile changed | Shared ADD execution/use-guard tests; non-ADD control in combination regression | test-only |
| Placement authority passed by test assembly factories | Existing mandatory production authorization checks, no flag/default added | Shared A3 support fixture | Ready with actual authority; `placement_not_permitted` without it | safety-bound |
| Nine profile digest pins shared by 18 assertions | Exact exported `4d3bee1` payload and SHA-256; field attribution above | All nine individually listed profiles | Off golden and A9 retry-digest parametrizations | test-only |
| Runner interpreter/source/temp/cache/worker selection | Canonical read-only venv; parent and worker import assertions; `.tmp/a3merge2`; two workers | `reports/r3-a3-merge2/run.ps1` | Scoped pytest and requested static commands | test-only |

No runtime model, provider, artifact, device, memory, worker, batch, inference,
retry/deadline, cache/output or lifecycle configuration changes in this continuation;
the preceding merge's runtime audit remains applicable.

### Reconciliation completion and checks

**Result:** both assigned merge-caused classes are resolved. No additional production
change was needed. The full 61-file selection ran once on stable bytes, then only the
three failed test corrections and the consolidated A9 pin import were checked again.
The scoped input snapshot had zero drift. The later diff contains test-only changes:
two root arguments, one precise exception expectation, shared-pin import restoration,
formatting and the synthetic-fixture docstring.

| Original class | Final disposition |
|---|---|
| 78 unattested ADD fixtures | 78 passed: 76 in the scoped run, two in the focused correction. The last two peer-store tests had assumed `tmp_path` was the store's project root; the attested fixture's actual root is the worktree. Both now forward `stored.store._project_root`, matching the existing A8 peer/reopen helpers. Sibling sweep covered every A3 `CorrectionJobStore` constructor; production containment checks remain unchanged. |
| 18 old profile assertions | 18 passed. Nine independent `4d3bee1` values above replace the nine golden pins; A9 imports that same table. Removed the inherited duplicate integration-pin module. No merged-only pin or unexplained field delta; gate outcome pins unchanged. |
| 16 missing worktree `.venv` cases | Still fail with the exact known `ProjectPathError`; 15 editor-process cases and one FLUX Windows-launcher case. Both-parent evidence remains in the preceding merge receipts. No environment workaround, install or repeated parent run. |
| New combination regression | Its corrupt-attestation control initially expected the registry wrapper; the storage integrity check correctly rejects altered bytes earlier. Now assert `CorrectionJobIntegrityError`, then independently assert automatic material access raises `AutoReferenceRevokedError`. ADD and REPLACE controls both pass. |

| Check / actual command | Result / receipt |
|---|---|
| `run.ps1 -Mode scoped -Nodes @(Get-Content tasks/reports/r3-a3-merge/test-files.txt)` | **6,647 passed, 19 failed, 8 skipped**, 3,045.77 s; [raw XML](reports/r3-a3-merge2/scoped.xml), [log](reports/r3-a3-merge2/scoped.txt), [classification](reports/r3-a3-merge2/scoped-summary.json) |
| `run.ps1 -Mode delta-final -Nodes @('tests/unit/test_auto_reference_revocation.py::test_use_lease_coordinates_independent_store_instances','tests/unit/test_auto_reference_revocation.py::test_revocation_coordinates_another_process','tests/unit/test_r3_a3_merge.py::test_automatic_material_never_bypasses_the_attested_addition_gate','tests/unit/test_auto_reference_a9.py::test_retry_digest_changes_only_in_auto_mode')` | **13 passed, 0 failed, 0 skipped**, 24.17 s; [XML](reports/r3-a3-merge2/delta-final.xml) |
| Latest result per node of that same selection | **6,650 passed, 16 failed, 8 skipped**. This combines the two receipts; it is not a second full run. No obsolete nodes or duplicate passes are counted. [Final summary](reports/r3-a3-merge2/final-summary.json) |
| `tests/unit/test_evidence_hash_scopes.py` within scoped selection | **64 passed**; not redundantly rerun |
| Canonical Python `-m ruff check @changed` | `All checks passed!`, exit 0; [output](reports/r3-a3-merge2/ruff-check-final.txt) |
| Canonical Python `-m ruff format --check @changed` | Exact output: **`87 files already formatted`**, exit 0; [output](reports/r3-a3-merge2/ruff-format-final.txt) |
| Canonical Python `-m flake8 @changed` | No diagnostics, exit 0; [output](reports/r3-a3-merge2/flake8-final.txt) |
| Canonical Python `-m mypy --platform win32`; same with `linux` | Each: `Success: no issues found in 196 source files`, exit 0; [win32](reports/r3-a3-merge2/mypy-win32.txt), [linux](reports/r3-a3-merge2/mypy-linux.txt). Project configuration, no file-list override; source unchanged afterward |
| `profile_evidence.py compare` | 9/9 complete parent/merged payloads and digests equal; incoming A3 pins reproduced; per-assertion attribution above |

`run.ps1` above is [the recorded runner](reports/r3-a3-merge2/run.ps1): canonical
read-only venv, user site/bytecode disabled, worktree `PYTHONPATH` and forward-slash
pytest `-o pythonpath`, initial and worker import assertions, two workers, basetemp,
TEMP/TMP and caches under `.tmp/a3merge2`. The final static list is
[86 changed source/test paths](reports/r3-a3-merge2/changed-python.txt) plus the
new `reconcile_results.py` report helper. The initial lint found one import-order and
two formatting issues; all were corrected. After the helper's final receipt logic
changed, static checks were repeated on its final bytes. Mypy was not repeated on
unchanged source. No flaky-test retry is hidden in these results.

**Eight skips:** Linux fork inheritance, POSIX symlink probe, native Linux ownership,
unavailable directory links, two absent approved FLUX tokenizer cases, Linux procfs,
and absent ignored WP12 diagnostic evidence. Exact messages are in the final summary.

**Self-review:** checked mandatory placement authorization and durable bindings,
ADD/REPLACE and corruption controls, sibling store-root propagation, profile/digest
attribution, unchanged production forwarding, configuration/literal rows, import/temp
containment, static output, result accounting and cleanup. No authorization check or
assertion was bypassed. The only expectation correction outside the justified pins
matches the earlier storage-integrity refusal of intentionally corrupted bytes.

**not_run:** full repository suite (PM code freeze), fresh independent review,
native Linux/CI, live GPU/model/provider/network qualification, quality/performance,
historical evidence requalification and new runtime mutants (this continuation changes
no runtime lines). Parent controls for the 16 established residuals were reused.

**Lifecycle / cleanup:** an inherited `fixture-class` test tree was found and stopped
with its six children; all seven exited. Both new pytest runners and static checks
finished and were joined. [Final process receipt](reports/r3-a3-merge2/process-exit.json)
contains no remaining worktree Python process. The exact owned `.tmp/a3merge2` root
passed containment and no-reparse checks and was removed: **12,635 files,
365,223,496 logical bytes reclaimed** (about 348 MiB); [cleanup receipt](reports/r3-a3-merge2/cleanup-reconciliation.json).
Small cited receipts remain under `tasks/reports/`. The older `.tmp/a3merge` with its
previous cleanup-policy rejection was not retried or removed.

**Git / files:** branch `r3-integration-20261008`, HEAD `4d3bee1`; merge remains in
progress for PM staging/commit. No Git metadata write, commit or push. Reconciliation
paths are the attested fixture helper, `reviewed_placement_fixtures.py`, A3 execution,
revocation, use-guard and one-door tests, the off golden, `test_r3_a3_merge.py`, this
task and the cited report directory. No PM-owned live file was edited.

- **Current status:** REVIEWING; assigned reconciliation complete, with only the 16 documented environment failures remaining. No live/release acceptance claim.
- **What was already done:** attested ADD fixture/factory union, real authority forwarding by test consumers, nine parent-derived profile pins with all 18 assertions attributed, combination controls, scoped/static checks, final result accounting and owned scratch cleanup.
- **What the next agent must do:** PM reviews and stages the resolved merge plus this test-only reconciliation, arranges independent review, and runs the 16 interpreter-dependent cases in the canonical code-freeze batch before batch requalification/CI.
- **What must not be repeated:** parent controls, unchanged scoped checks, unrelated mutants, Git metadata attempts, authorization bypasses, merged-only golden pins, historical evidence rebinding, or deletion of the older policy-blocked scratch.
- **Lesson for PM:** a shared attested fixture can change the storage root as well as authority; sibling peer/reopen factories must forward the actual store root. Corruption controls should assert the first concrete refusal boundary, then separately prove the consumer gate refuses.

### Continuation ownership receipt (2026-10-08, 17:14 ICT)

The PM's initial ownership confirmation was superseded by observed writes during this
continuation: `reviewed_placement_fixtures.py` changed at 17:11:06,
`auto_reference_placement_fixture.py` at 17:11:41, and
`test_auto_reference_execution.py` at 17:12:13. This continuation did not make those
writes. New `probe5` through `probe9` receipts and `inspect_fixture.py` also appeared.
An attempted fixture patch failed its expected-line check before applying; it was not
retried. A new asynchronous ownership question is pending. All incoming edits remain.

- **Per-class disposition:** the 78 ADD cases still need a stable complete rerun;
  the unowned `probe9` receipt records one passing setup control, not closure of the
  class. The 18 hash assertions have the parent-derived attribution above but remain
  unmodified. The 16 missing-worktree-venv cases remain the established both-parent
  environment residual; no new parent runs were performed.
- **Production inspection:** Images Edit and Gemini pass resolved placement authority
  after automatic-reference preparation; `ReviewedCorrectionComposer.compose` forwards
  it to assembly. No production forwarding change is justified by this inspection.
- **This continuation's checks:** `run.ps1 -Mode reconcile-probe1 -Nodes
  tests/unit/test_auto_reference_execution.py::test_stored_material_is_reloaded_and_rechecked_i5`
  produced **0 passed / 1 failed / 0 skipped**; registry resolution refused the then-current
  fixture. This is a development receipt over subsequently changed bytes, not acceptance.
  `diagnose_fixture.py` exposed `automatic reference edit binding is invalid` underneath
  that refusal. Later unowned fixture edits supersede that diagnosis.
- **Configuration audit:** no runtime, schema, profile, default or authorization changes
  by this continuation. The diagnostic's scratch paths and fixture inputs are `test-only`;
  it uses the existing registry without bypasses. Canonical Python, disabled user site
  and bytecode, worktree import assertion and project-local TEMP were used.
- **not_run:** stable scoped selection, changed-Python lint/format/flake8, configured
  win32/Linux mypy, evidence hash scopes, independent review and cleanup. Shared-tree
  writes block stable acceptance; no new complete pass/fail/skip count is claimed.
  No Git metadata writes, secrets, installs, network/provider/model/GPU calls occurred.
  This continuation's `reconcile-probe1` basetemp and `reconcile-diagnosis1` scratch are
  retained under `.tmp/a3merge2`; no shared root or earlier scratch was deleted.
- **Current status:** BLOCKED on newly observed concurrent writes; clarification pending.
- **What was already done:** preserved the current tree; inspected both production route
  forwarding paths; checked attribution-owning commit identities; recorded the new
  concurrency evidence and the one development failure.
- **What the next agent must do:** establish one active writer, retain the latest fixture
  repairs, apply parent-derived pins, complete the class and combination tests, then run
  the requested stable selection and static checks. PM owns review, staging and commit.
- **What must not be repeated:** applying a stale patch after a failed context check,
  treating an unowned probe as this continuation's acceptance, testing changing bytes,
  weakening ADD authority, Git metadata writes or deleting shared active scratch.

### Fixture-writer ownership receipt (2026-10-08, after 17:16 ICT)

This writer discovered the other continuation's `profile_evidence.py`, `hash_handoff.py`,
`scoped.txt`, static outputs and ownership receipts after they appeared in the shared
report directory. Edits paused and the owned `fixture-class` pytest session was
interrupted (exit 15; six progress dots, no completed-suite count). Do not combine
overlapping receipts into acceptance. A single-writer clarification is pending.

**Changes made by this writer:** extended the existing placement proposal fixture with
a synthetic A3 hat case; added `auto_reference_placement_fixture.py` using public
publication, complete `valid_attestation`, immutable decision and child-claim APIs;
adapted `Stored` and ADD support to exact proposal/configuration/source bindings;
forwarded registry placement authority at direct assembly calls in execution,
use-guard, revocation and one-door tests. Generalized the existing test-only
`fixture_authority` context argument. No production source was changed by this writer.
The initial plan-construction token is a labelled fixture only; executable A3 use
resolves the real durable proposal and attestation on every registry admission.

**Hash disposition:** `hash_attribution.py` independently compared both existing parent
snapshots and the merged identity projections, asserting full integration-parent
payload equality for all nine profiles. `hash-attribution.json` records every exact
old/new field, including E2's seven newly explicit null fields. Owning commits are the
six commits already recorded above; there is no unattributed field. Added
`auto_reference_integration_identity.py` with integration-parent values and changed
the nine A9 assertions to use it. The nine assertions in the protected historical
golden remain untouched and will still fail. `4d3bee1` contains no such golden file;
the user clarification about the intended protected parent/reference remains pending.

| Owned check | Actual result / scope |
|---|---|
| `run.ps1 -Mode execution -Nodes tests/unit/test_auto_reference_execution.py` | 17 passed / 0 failed / 0 skipped, 46.85 s; development receipt, later fixture changes and concurrent writes prevent final acceptance |
| `run.ps1 -Mode control -Nodes tests/unit/test_r3_a3_merge.py::test_automatic_material_never_bypasses_the_attested_addition_gate` | 1 passed / 1 failed / 0 skipped, 16.77 s. ADD corruption is refused by `CorrectionJobIntegrityError`, while the updated control expects `ReviewedAuthorizationError`; fix the test's expected exact store-integrity error |
| `run.ps1 -Mode script -Nodes tasks/reports/r3-a3-merge2/hash_attribution.py` | Nine full projected-payload and hash equalities against integration parent; field deltas attributed by read-only commit inspection |
| Same scoped selection, requested static checks and evidence hash scopes | `not_run` by this writer on final stable bytes; other writer's outputs must not be represented as this writer's checks |

Earlier probe1-8 failures record fixture migration issues (policy, configuration alias
closure, typed plan, source identity, single settings source, planner identity and
automatic instruction template), followed by the passing probe9 and execution receipt.
Lesson for PM: construct the fixture against the complete F4 contract before broad
testing; preserve its generated IDs and system instruction, configuration and source
identity. Do not infer production authority from a locally constructed plan token.

### Fixture-writer configuration audit and handoff

| Changed behavior/value | Validation | Profile/example | Test/evidence | Literal class |
|---|---|---|---|---|
| Synthetic hat, q1, generated edit/region IDs, 8x8 raster and placement box | Existing placement grouping, geometry, proposal roundtrip and attestation validators | Test-only A3 placement case | Execution file development pass; stable class rerun pending | test-only |
| Route-local aliases, 65,536 pixel bound, auto reference settings, semantic/placement settings and current provider identity | Real `RuntimeSettings` and registry proposal-configuration equality | Test-owned dev-derived resolved configuration; no profile edited | `Stored` resolves through real registry; stable rerun pending | test-only |
| Five-minute proposal/child deadline, reviewer, publication/attestation/claim IDs | Existing public store chronology and binding checks | Independent per-test store | Execution file development pass; lifecycle class incomplete | test-only |
| Assembly authority argument | Existing mandatory production placement gate unchanged | None | Direct A3 assembly cases; positive pass, corruption control needs expected-error repair | test-only wiring; existing safety-bound gate |
| Nine integration-parent A9 pins | Exact both-parent/merged identity projection and commit attribution | Nine tracked profiles, unchanged | `hash-attribution.json`; A9 rerun pending | test-only |

- **Current status:** BLOCKED on concurrent-writer ownership; incomplete, not release-ready.
- **What was already done:** fixture and A9 changes above; 17-test development pass,
  attributed nine hashes, positive/corruption control attempted. Branch remains
  `r3-integration-20261008`, HEAD `4d3bee1`; no Git metadata operation was attempted.
- **What the next agent must do:** establish one writer, repair the control's expected
  integrity exception, review the 65,536-pixel fixture update and new helper typing/
  formatting, finish all 78 ADD cases, resolve the protected-nine-pin instruction,
  include both new helper files in changed-Python checks, run the same scoped selection
  plus shared placement-helper dependents and required static/evidence checks. Retain
  the 16 both-parent missing-venv failures as the environment residual.
- **What must not be repeated:** concurrent writes or tests over moving bytes; claimed
  full counts from progress dots; production authority weakening; protected golden
  re-pin; parent environment reruns; Git metadata writes; deletion of shared scratch.
- **not_run / cleanup:** final static/tests, native Linux/CI, independent review,
  GPU/model/provider/network and cleanup. Shared `.tmp/a3merge2` is actively used by
  another writer; zero bytes reclaimed. This writer's owned test sessions have ended.

## Merge round 2

### PREC resolution brief (PM-started merge, 2026-10-09)

- **Task name / role:** PREC integration; integration developer, Codex Sol, high effort as assigned. No additional skill or delegation.
- **Objective:** union seven conflicts, audit already-merged entrypoints for owned precision before backend construction, run scoped CPU checks, attribute profile pins. PM owns Git metadata and publication.
- **Current status:** IMPLEMENTING. Parent `1173d30`; actual incoming `6eb90e6` is the review-only successor of accepted runtime tip `a5bcf92` (`git log a5bcf92..MERGE_HEAD`).
- **What was already done:** accepted A2 task and Claude follow-up read; conflict inventory and generation worker call path inspected. Earlier GEN/SAM/SQLite/E2E work is committed by PM.
- **Scope / output:** conflicted documentation/config/local/Qwen modules; added generation worker startup and precision regressions if needed; audit/report under this section and `tasks/reports/r3-merge2-prec/`.
- **Acceptance / constraints:** preserve GEN policy bounds, explicit float32 PREC support, process ownership and exact restoration; immutable gate fixtures; no evidence rewrite, installs, live work, Git writes or PM-owned file edits. Direct sequential pytest under the Codex slot-limiter exception, at most two workers.
- **What must not be repeated:** earlier full selections/mutants without changed coverage; guard-doubled native acceptance; R1 Claude ledger chokepoint and R2 reviewed-authorization fixture repair (separately assigned after DINO).

**Research required before code:** reuse accepted PREC research; no new external API. Verify merged project-owned startup paths and bounded policy parsers from source.

**Configuration impact (before runtime edits):** retain PREC's explicit `segmentation.allow_tf32`, `editor.local{,_services.*}.allow_tf32`, managed embedding `allow_tf32`, SDXL `weights_variant`/manifest SHA-256 and supported dtype declarations. Generation workers use their existing validated backend `allow_tf32`, no new setting/default/entrypoint vocabulary. Combine GEN enabled-generation policy parsing with PREC float32 edit support; preserve depth 64 and configuration byte ceiling. Other provider/model/path/device/resource/inference/deadline settings remain selected by their merged profiles. Record every profile leaf differing from either parent and a validating test in the generated configuration audit.

| Research question | Source / version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Owned startup and precise restoration | `tasks/R3_PREC_A2_TASK.md`, `tasks/R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md`, incoming `resources.py` | raw | One policy per process; owned conv/rnn baseline precedes backend creation; operation scopes only write CUDA matmul and restore exact state; true overlap/topology refused | source-verified; reused installed Torch 2.14 research |
| GEN startup ordering | `editor_worker.py::_run_text_generation`, `qwen21_editor.py::generate_batch` | raw | Generation dispatch returns before PREC Edit startup and its pipeline call lacks the operation scope; repair both using existing ownership/scope APIs | source-verified |
| HTTP smoke and labels | `scripts/qwen21_generation_smoke.py`, `scripts/claude_vlm_smoke.py`, `scripts/r3_e2e/generate_label_page.py` | raw | HTTP SDK/client and static label-page work require caller/import-closure audit before N/A classification | source-verified; final sweep below |

### SQLite-P2 resolution session (PM update 2, 2026-10-09)

Task-template brief: integration developer; assigned Codex Sol/high effort; resolve the six PM-started conflicts only, bound/classify the nine GEN parser sites, correct SQLite F2/N3 claims, repair Claude child source identity, run focused CPU checks plus source mypy, leave all Git writes to PM. Parent `e497e86c00d1005aaa225d4d8c62d104b291c0b1`, incoming `32d68ad6d23777418a8caa51c10b597e0b9a7db1`. GEN resolution is PM commit `b5fc9ff`; SAM is PM commit `e497e86`. No delegation or external research needed; existing accepted parser/lifecycle contracts and source are authoritative.

**Configuration impact before runtime edit:** retain incoming required SQLite driver/minimum/risk policies, accepted Claude/trust/GEN/SAM declarations and both runtime validators. Recompute all nine profile identities against archived parent/incoming and the frozen uncommitted result; no unexplained pin change or gate change authorized. Parser fixes use existing stored-depth 64 and existing config/IPC/request/response byte bounds; no new deployment setting or material default. The stored generation-policy JSON uses existing `MAX_CONFIG_BYTES` (262144) as the same configuration-family safety limit.

**Plan:** additive documentation/tests unions; preserve the required selected SQLite policy in test constructors and current profile route-order assertions. Trace all nine sites before changing; replace raw JSON model decodes with bounded validation or validation of a tree already bounded at ingress, remove dynamic serialization imports without changing the inventory allowlist, and pin exact new parser rows with real bounds. Prove regressions on copied pre-fix source, then run bounded touched-file checks and at most three targeted copied-source mutants. Fix the child process environment explicitly and retain its source-origin assertion. Correct the stale whole-package scope list and precise review wording. Clean owned scratch after checks.

| Research question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| JSON guards/inventory | current `json_depth.py`, `tests/support/json_parser_inventory.py`, GEN parser delta receipt | raw | Stored depth is 64; bounded validator scans before Pydantic; inventory still forbids unknown parser capabilities, no widening authorized | source-verified |
| Byte-bound owners | `config.py::MAX_CONFIG_BYTES`, editor frame reader/config, generation request/response/evidence readers | raw | Configuration 262144; IPC uses configured frame bound; HTTP uses configured request/response limits; generation evidence read is capped at 1 MiB | source-verified |
| Conflict behavior | six conflicted files, both accepted tasks | raw | Preserve Claude trust regression and SQLite dispatch-cancel regression independently; constructors require explicit TEST_SQLITE_POLICY; route-order assertion follows current profile | source-verified |
| Child source binding | sole subprocess site in `test_claude_*.py`, CLAUDE section 4 | raw | Child already asserts source equality but inherits PYTHONPATH; explicitly bind it to worktree src, disable user site/bytecode and enable faulthandler | source-verified |
| SQLite claims | F2/N3 in accepted `R3_SQLITE_P2_REVIEW2_CLAUDE.md`; current handoff/note | raw | Include reviewed-placement/WP8 whole-package scopes; Sonnet PASS was P3 follow-up only, not entire attempt 2 | source-verified |

### GEN-QI21 resolution session (PM-started merge, 2026-10-09)

The PM update supersedes the blocked-session disposition below: the PM owns all Git writes. Actual merge parent is `0ccac190d124de9526ba6b079c5c674b2bd99d95` (the blocker-note commit atop `f9b2441`); incoming tip is `f698dec728d0b0438cf3dfa72d889b2e4e6a70c1`. Resolve only its seven conflicts, preserve both after validators and disabled provider/generation blocks, recompute attributed pins, run focused checks, leave files unstaged for the PM.

**Configuration impact before runtime edit:** combine existing Claude/verification and GEN-QI21 declarations in dev/H200 and existing schema validators; no new setting/default authorized. Generation listener policies already merged automatically in dev and Qwen examples. Audit every differing profile leaf against both parents after resolution. No SAM or SQLite configuration added in this session.

**Plan / evidence:** use accepted GEN task (base `415b9b7`, final fixed-field pins), Claude task (required independence scope), and A3 procedure above. Export both parents via read-only `git archive src configs`. Since the PM has not committed the merge result and Git object writes are prohibited, freeze the resolved candidate by overlaying tracked working-tree `src/configs` bytes on a parent archive, recording each hash; isolated child imports compute full identities for all nine pins. This is an uncommitted candidate snapshot, not a committed-result archive; PM verifies the same bytes after commit. Run changed-Python Ruff and selected generation/config/golden/hash-scope/Claude and shared-consumer CPU tests; defer final src mypy to the last merge as the original brief requires.

**Research evidence before edit:**

| Question | Source / version | Read | Finding | Class |
|---|---|---|---|---|
| Runtime validator union | conflicted `config.py`; both parents | raw | Claude boundary and managed-generation binding are independent after validators; each retains its own return self | source-verified |
| Pin identity | `reviewed_authorizations.py::runtime_config_sha256`; both accepted task files; A3 procedure | raw | SHA binds canonical settings identity; explicit Claude/trust and disabled generation declarations both survive; gate pins remain fixed | source-verified |
| Test selection | GEN task checks/follow-ups; generation tests and Claude config tests | raw | Reuse CPU doubles and shared Edit evidence/config regressions; no new library contract or live qualification | source-verified |

### Task brief

- **Task name / role:** R3-INTEGRATION merge round 2 / integration developer.
- **Assignment:** Codex Sol, high effort as requested; no delegation or additional skills.
- **Objective / output:** four ordered local merge commits; no push.
- **Scope:** GEN-QI21, SAM-declare, SQLite P2 and E2E-label accepted tips below; exclude precision and DINO service.
- **Acceptance criteria:** preserve both parents, attribute profile pins using isolated archived source/configuration exports, retain gate baseline `6eb159b`, pass requested per-merge and final focused/static checks.
- **Constraints:** canonical read-only venv, no installs/network/provider/model/GPU calls, no evidence edits, no PM-owned live-file edits, no permission workarounds; direct sequential pytest only under the Codex limiter exception.
- **What was already done:** verified clean scoped paths, branch, HEAD, all four accepted tips and configured user identity; read the integration pin procedure, incoming GEN-QI21 task and current Claude task.
- **Current status:** BLOCKED before the first merge; no runtime or test edits.
- **What must not be repeated:** the failed Git metadata operation or any permissions bypass.

### Research required before code / Configuration impact

No new external research, as assigned: accepted branch task/review evidence owns behavior. Planned configuration union is `configs/dev.yaml`, `configs/linux-h200.yaml` and `src/image_correction/config.py`: Claude block and `verification.independence_scope`, GEN-QI21 client/listener blocks, SAM segmentation/retrieval declarations. No additional keys authorized. No configuration change occurred in this session.

### Research evidence

| Question | Source / version | Read | Finding | Class |
|---|---|---|---|---|
| Pin computation | This task's A3 parent-identity/reconciliation sections | raw | Archive `src configs`, assert each child import origin, compare full projected identity, attribute every changed pin; preserve gate pins | source-verified |
| GEN-QI21 profile change | `git show r3-gen-qi21-20261008:tasks/R3_GEN_QI21_TASK.md` at `f698dec` | raw selected sections | Base `415b9b7` reproduced old pins; branch records changed dev/H200 identities. Incoming values cannot replace combined Claude/GEN identities without fresh computation | source-verified |
| Claude profile identity | `tasks/R3_CLAUDE_PROVIDER_TASK.md` at `f9b2441` | raw selected sections | Decision 194a adds required independence scope; subsequent decisions supersede trust-policy history | source-verified |
| SQLite F2 follow-up | Incoming `tasks/R3_SQLITE_P2_REVIEW2_CLAUDE.md` at `32d68ad` | raw selected sections | Stale-scope claim must also name reviewed-placement whole-package digest and WP8 implementation closure | source-verified |

### Merge outcomes and blocker

Verified starting branch `r3-integration-20261008`, HEAD `f9b2441232d2fedc4c5d35229df3cc5aa0be4475`. Configured Git identity: `duongve13112002`, `71595470+duongve13112002@users.noreply.github.com`; no commit was created.

| Order / branch | Verified tip | Outcome / conflict resolution |
|---|---|---|
| 1 / `r3-gen-qi21-20261008` | `f698dec728d0b0438cf3dfa72d889b2e4e6a70c1` | Merge blocked before conflicts were materialized; resolution not performed |
| 2 / `r3-sam-declare-20261008` | `b41b1eea35f392be92b26b901454d01262e2e48a` | not_run: preceding merge blocked |
| 3 / `r3-sqlite-p2-20261008` | `32d68ad6d23777418a8caa51c10b597e0b9a7db1` | not_run: preceding merges blocked |
| 4 / `r3-e2e-label-20261008` | `9d1021b49e4b845ae283f63760c04e87a5608d12` | not_run: preceding merges blocked |

Actual command: `git merge --no-ff --no-commit r3-gen-qi21-20261008` (exit 1).

```text
fatal: update_ref failed for ref 'ORIG_HEAD': cannot lock ref 'ORIG_HEAD': Unable to create 'D:/Project_github/Enhance_Diffusion_model_pipeline/.git/worktrees/r3-integration/ORIG_HEAD.lock': Permission denied
```

The session filesystem profile makes Git metadata read-only and disallows approval escalation. Explicit local-commit authorization does not grant filesystem access. No retry, metadata relocation, alternate checkout or synthetic merge was attempted. Subsequent read-only `git rev-parse HEAD` remained `f9b2441232d2fedc4c5d35229df3cc5aa0be4475`; scoped status was clean before this report edit.

### Pin table and Configuration audit

| Pin family | Old / new | Attribution / computation |
|---|---|---|
| Runtime profile digests | unchanged / no replacement computed | not_run: no merge result exists; isolated base-versus-result computation must follow the actual merge |
| Gate-fixture digests | unchanged | No fixture or test edit; required `6eb159b` baseline retained |
| Evidence scopes / parser inventory | unchanged | No manifest edit; legitimate added-module attribution pending actual merges |

| Operational value or behavior | Configuration path | Validation | Profile | Override / refusal test | Literal class |
|---|---|---|---|---|---|
| None changed | No runtime/schema/profile edit | No combined candidate exists | Existing profiles untouched | not_run; per-key parent/result audit remains required after merges | No runtime literal added; report commit IDs are artifact-bound provenance |

### Checks, residuals and cleanup

- Read-only checks: branch/tip/HEAD verification and scoped status; no test counts claimed.
- **not_run:** all four merge commits, conflict resolution, archived pin computations, per-merge Ruff check/format, final mypy, requested conflicted-module/branch selections and final golden/hash-scope/config/Claude/GEN/correction/SAM tests. Reason: first Git merge blocked before a candidate exists. There is no `ruff format --check` output to quote because it was not run.
- **not_run:** full suite (prohibited), mutants (no changed code), live/provider/network/GPU/model/quality/performance/Linux/CI checks (outside authorization).
- SQLite F2 stale-scope list and note wording remain an integration residual: incoming `tasks/R3_SQLITE_P2_FIX1_TASK.md` and `docs/note/sqlite-driver-part1.md` are touched by the planned SQLite merge, so reconcile there when that merge runs. Name reviewed-placement and WP8 whole-package scopes; preserve evidence-class and qualification limits. No wording fix claimed here.
- No scratch, servers, workers, background sessions or test processes were created; cleanup reclaimed 0 bytes. Only this handoff changed; PM-owned files and recorded evidence untouched.

### Handoff

- **Current status:** BLOCKED on Git metadata write access; zero of four merges committed.
- **What was already done:** verified exact starting state/tips and identity, read pin/research prerequisites, attempted the first authorized merge once, recorded its exact failure and all not_run work.
- **What the next agent must do:** PM or a Git-write-capable session performs the four merges in order with the specified messages; preserves separate Claude/generation after validators, computes and attributes each pin from archived parent/result imports, fixes touched SQLite F2 wording, runs scoped checks and completes the per-key audit.
- **What must not be repeated:** Git-write retries within this read-only sandbox; uncomputed pin replacement, gate re-pinning, evidence modification, assertion weakening, excluded-branch merges, worktree full suite or push.

### GEN-QI21 completion report (PM-started merge)

**Result:** all seven conflict files resolved; focused checks are **not fully green** because the accepted incoming generation source adds parser capabilities absent from the closed inventory. No Git metadata write, staging, commit or push occurred in this resolution session. The older blocked-session report above is superseded for this merge only.

| Resolved file | Resolution / evidence |
|---|---|
| `README.md` | Retain Claude and disabled Qwen generation paragraphs |
| `configs/README.md` | Retain complete Claude/trust instructions and generation/fixed-field instructions |
| `configs/dev.yaml` | Retain both root blocks; automatically merged listener generation policies and verifier trust survive |
| `configs/linux-h200.yaml` | Retain disabled Claude and external-generation declarations without inferring external field support |
| `implementation-notes.md` | Retain both dated entries |
| `src/image_correction/config.py` | Separate after validators with individual `return self`; both method ASTs identical to their owning parent |
| `tests/unit/test_auto_reference_off_golden.py` | Retain `EXPECTED_PROFILE_DIGESTS` consumer contract and Claude pin semantics; add generation attribution and replace only the two proven changed profile pins |

Self-review receipt: [self-review.json](reports/r3-merge2-gen/self-review.json). Conflict-marker scan over the named files plus `src/configs/tests` found none; `git diff --check` passed. Git's unmerged index entries remain for the PM to stage; absence of file markers does not imply a completed Git merge.

#### Pin computation and attribution

Actual parent `0ccac19`, incoming `f698dec`, GEN base `415b9b7`: each exported with `git archive --format=zip --output=<owned scratch>/<label>.zip <commit> src configs`. Each isolated child asserts its exact `image_correction/__init__.py` origin before calling `load_runtime_settings`, `runtime_settings_identity_payload` and `runtime_config_sha256` for all nine profiles. All nine old pins reproduce in **each** of the parent, incoming and base snapshots.

The result has no commit yet. Freeze it by overlaying the union of parent/incoming tracked `src/configs` paths from the resolved working tree on the parent archive. Record every SHA in [candidate-files.json](reports/r3-merge2-gen/candidate-files.json). This is explicitly an **uncommitted candidate snapshot**, not a `git archive` of a merge commit; the PM must check the same bytes and archive the committed result before treating this as committed-result evidence. The final source/profile hash check matches all 264 frozen files.

Actual driver: canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -X faulthandler .tmp/r3-merge2-gen-20261009/evidence.py`; child invocations include `-s -B -X faulthandler` and snapshot-specific forward-slash `PYTHONPATH`. Exact archive/child argv: [commands.json](reports/r3-merge2-gen/commands.json); isolated origins: [origins.json](reports/r3-merge2-gen/origins.json). Saved reproducible driver: [evidence.py](reports/r3-merge2-gen/evidence.py); original scratch removed at cleanup.

| Profile | Old parent pin | New combined pin | Owning field change |
|---|---|---|---|
| `configs/dev.yaml` | `510e4b6b1521678fc536a6b85beb258bb5f292b12af548b5dc074a030da44f10` | `bb71c1532f8f37352c643e6a38a7612d83d5c4b2f4a5f3880c1d56053f6a3b41` | GEN-QI21 root `generation.*` and `editor.local_services.{qwen-image,qwen-image-2048}.images_generations.*` |
| `configs/linux-h200.yaml` | `3c9ab830e338a8f9811b9138dd2ea136d3a8901bbb5e60b9c61e2be0c20be574` | `f489e43b6c5c2d7614bec78c064dd9c630dfb1692cbd79eb11474d0130106a00` | GEN-QI21 root `generation.*` |

The other seven profile pins remain byte-for-byte equal to the parent. [Per-pin receipt](reports/r3-merge2-gen/pin-attribution.json) lists old parent, incoming and new value plus every old/new identity field. Against the parent, **only** generation fields differ. Against incoming, **only** `claude.*` and `verification.independence_scope` differ, from the accepted Claude branch/decision 194a. The three gate-fixture constants remain at `6eb159b` baseline and their actual golden test passed. A9's nine imported off-mode assertions passed with the same table. No unexplained pin, gate change, evidence hash rebind or `runs/` edit.

#### Configuration audit

No setting, default or literal introduced beyond the accepted branches. [Row-by-row audit](reports/r3-merge2-gen/configuration-audit.md) and [values versus both parents](reports/r3-merge2-gen/configuration-audit.json) cover **440 differing YAML leaf rows** across the tracked profile union, including the byte-identical complete Claude example inherited from the parent. Each row records owning branch, profile/key, both parent values, validation/test selection and literal class. The exact bounds and specific override/refusal contracts remain owned by the accepted [GEN task audit](R3_GEN_QI21_TASK.md#configuration-audit) and [Claude task audit](R3_CLAUDE_PROVIDER_TASK.md).

- Generation policy/client/listener leaves: existing `GenerationSettings`, `GenerationClientSettings` and `LocalEditorSettings` validation plus the preserved runtime listener-binding validator; three generation test modules passed.
- Claude leaves/trust: existing required Claude schema and preserved boundary validator; all seven `test_claude_*.py` modules and `test_config.py` passed.
- Retained deployment values are `configurable`; schema/root declaration and mandated no-retry/one-attempt values are `protocol-bound`; pinned capability digest is `artifact-bound`; unchanged authority/validation refusal invariants are `safety-bound`; golden constants are `test-only`. No `defect` literal retained by the conflict resolution. Parser inventory residual below is not relabelled as a safe exception.

#### Exact checks and counts

All pytest commands sequential, direct Codex limiter exception, canonical Python, `-B -X faulthandler`, disabled user site/bytecode, worktree source origin asserted, `-n 2`, absolute forward-slash `-o pythonpath`, task-local TEMP/TMP/Hypothesis/cache/basetemp. `ANTHROPIC_BASE_URL` removed by name without inspecting its value. Interpreter Python 3.12.10, pip 25.0.1: [environment](reports/r3-merge2-gen/environment.json).

| Check | Exact result / command receipt |
|---|---|
| Ruff check, 23 changed Python files | `All checks passed!` / [argv and exit](reports/r3-merge2-gen/ruff-command.json) |
| Ruff format --check, same files | **`23 files already formatted`** / [argv and exit](reports/r3-merge2-gen/format-command.json) |
| Core: three GEN modules; config/golden/A9 pins/evidence scopes; all seven Claude modules; JSON depth/indirection | **1332 passed, 1 failed**, 179.51 s / [exact argv](reports/r3-merge2-gen/core-command.json), [selection](reports/r3-merge2-gen/core-selection.txt), [output](reports/r3-merge2-gen/core.txt) |
| Shared: remaining accepted 14-module follow-up consumers, bounded non-network selections | **344 passed, 7 skipped**, 43.68 s / [exact argv and exclusions](reports/r3-merge2-gen/shared-command.json), [selection](reports/r3-merge2-gen/shared-selection.txt), [output](reports/r3-merge2-gen/shared.txt) |
| Aggregate | **1676 passed, 7 skipped, 1 failed**; CPU unit/contract and labelled doubles; no worker crash, access violation or hang |
| Source/configuration freeze, validator ASTs, gate constants, conflict markers, whitespace | Pass / self-review receipt and scoped read-only commands |

The initial inline import-origin command hit PowerShell quote handling (`NameError: name 'src' is not defined`), before reporting any origin. File-based check runner corrected the harness and asserted the origin before both test commands; no test result was taken from the failed inline command. The first audit generator stopped on common fields in the new accepted Claude example; exact byte equality to the parent and existing example/common-section tests classify those inherited rows. No runtime/pin assertion was changed to correct either harness issue.

#### Residuals and not_run

1. **Closed JSON inventory — sole failed test:** `tests/unit/test_json_depth.py::test_closed_capability_inventory` at line 391. Nine added rows, no removed row: one in `editor_process.py`, two in new `image_generation.py`, three in new `image_generation_client.py`, three in `qwen21_editor.py`. Two dynamic `__import__('json')` sites are `UNKNOWN-PARSER-CAPABILITY`, which the unchanged test explicitly forbids. [Exact rows/calls](reports/r3-merge2-gen/parser-inventory-delta.json), [incoming attribution](reports/r3-merge2-gen/parser-inventory-attribution.json). All nine are present in incoming `f698dec` source; none is introduced by validator union. No manifest was changed: adding UNKNOWN rows or allowing them would weaken an assertion, and resolving the parser/serialization spellings requires a separately scoped source/inventory repair. No security or live-failure claim inferred from the static failure.
2. SQLite F2 stale-scope list/note wording: **residual**, neither owning file is touched by this GEN merge. Reconcile during the later SQLite merge as assigned; include reviewed-placement and WP8 whole-package scopes.
3. Seven skips: Linux procfs (1), absent ignored diagnostic runs (1), absent pinned Qwen processor files (4), unavailable Windows symlink privilege (1). These paths are `not_run` to completion; no download/install/privilege workaround.
4. `not_run`: real socket/TLS loopback cases and Windows real-child launcher case (five named exclusions in shared argv; network restriction and absent worktree venv); other real-network/process qualification nodes outside selected consumers; inherited broad 147-importer replay/old mutants/full suite (no new changed target or explicit prohibition); final src mypy and correction/SAM/four-merge final selection (deferred to final merge under original brief); Linux/CI/GPU/model/provider/live quality/performance checks (outside authorization).
5. Existing source-bound live qualification remains stale; no report or profile evidence reference rewritten. Precision and DINO-service branches remain excluded.

#### Handoff

- **Current status:** GEN-QI21 file conflicts resolved; **NOT READY for an all-green integration verdict** because of the incoming parser inventory residual. PM owns staging/commit and any repair assignment.
- **What was already done:** seven semantic unions, exact validator preservation, both-parent/base pin reproductions, two attributed combined pins, 440-row configuration audit, 1676 passing focused tests/static checks and full failure/skip accounting.
- **What the next agent must do:** PM reviews the resolved paths and parser residual, performs the committed-result archive/hash check and Git writes; then starts SAM-declare. Separately assign the parser/serialization inventory repair; retain all existing refusal assertions. Final mypy and remaining batch checks follow the original brief.
- **What must not be repeated:** current passing tests/static checks on unchanged bytes, accepted branch mutants/broad/full-suite replays, Git metadata writes from Codex, gate re-pins, evidence edits, parser-refusal weakening, unavailable-child/network/model/provider workarounds or excluded-branch merges.

Owned scratch cleanup reclaimed **43,704,185 bytes**, removing 1,815 files and 1,511 directories; the owned root no longer exists. Preflight rejected links/reparse points and verified containment before deletion. [Cleanup receipt](reports/r3-merge2-gen/cleanup.json). Only small scripts, audit/command/hash receipts, test logs/XML and selections are retained in `tasks/reports/r3-merge2-gen/`; both test/check sessions and static-inspection commands exited, with no detached process or service started.

### SQLite-P2 completion report (PM update 2)

**Result:** six conflicts resolved; all four requested repair items completed in the working tree. Focused candidate totals: **3172 passed, 9 skipped, 2 failed**. The two residuals below prevent an all-green verdict. No Git metadata writes, staging, merge, commit or push; parent remains `e497e86`, incoming `32d68ad`. PM's prior commits `b5fc9ff` and `e497e86` are not this session's work.

| Item / files | Resolution / evidence |
|---|---|
| `configs/README.md`, `docs/dependencies-and-environments.md` | Additive Claude/GEN documentation plus SQLite policy/wheel setup; no install |
| `test_candidate_coordinator.py` | Keep truthful three-scope Claude/self-verification regression and SQLite byte-free dispatch-cancel regression as separate decorated tests |
| `test_correction_runtime.py` | Keep incoming non-default 4600 s fixture/expectation, existing 1440 s candidate fixture and current-profile ordered-route/resource-domain assertions; production budgets unchanged |
| `test_gemini_call_ledger.py` | Both conflicted constructors use required `TEST_SQLITE_POLICY`; preserve surrounding migration/newer-schema refusals |
| `test_auto_reference_off_golden.py` | Keep `EXPECTED_PROFILE_DIGESTS` public consumer contract; update only nine independently attributed profile pins; gate constants unchanged |
| Four generation runtime modules, `tests/fixtures/r3_depth_inventory.json`, new `test_r3_sqlite_generation_json.py` | Bound previously raw decodes, explicitly guard policy bytes, remove dynamic serializer imports; add seven proven bounded rows, no allowance/resolver widening |
| `test_claude_call_ledger.py` | Child gets explicit forward-slash worktree src, disabled user site/bytecode and faulthandler; exact import-origin assertion retained; deliberately wrong inherited PYTHONPATH proves override |
| `R3_SQLITE_P2_FIX1_TASK.md`, SQLite note and note index | F2 whole-package stale scopes added; N3 distinguishes Sonnet's P3-only review from full attempt-2 dispositions |

#### Parser classification, regression proof and sibling sweep

All nine former sites are accounted for under the **unchanged** inventory rules. [Exact parser rows and bounds](reports/r3-merge2-sqlite/parser-classification.json).

| Former site | Final classification / actual bound |
|---|---|
| `editor_process._decode_generation_result` | `BOUNDED`: `validate_json_bounded`, stored depth 64; upstream configured `max_frame_bytes` enforced by `read_frame` |
| `image_generation.strict_generation_json` | Existing guarded parse, now statically recognized via absolute guard import; `BOUNDED`, depth 64. Callers enforce configured request/response bytes or the existing 1 MiB evidence read cap |
| `image_generation.parse_generation_requests` | `BOUNDED`: depth 64 before model parse; worker input originates in configured frame cap, batch at most existing MAX_BATCH_ITEMS=8 |
| First client `__import__('json').dumps` | Static `json.dumps` serialization, no parser capability or exemption. Response is checked against configured `max_response_bytes`, then strict depth-64 parsing before use |
| Client managed receipt model decode | `BOUNDED`: explicit depth 64; same byte-bounded response tree and configured candidate-byte validation retained |
| Second client `__import__('json').dumps` | Static serialization before that bounded receipt model decode; no capability allowlist change |
| Qwen config dtype check | `BOUNDED`: byte guard MAX_CONFIG_BYTES=262144, then depth-64 loads before mode lookup |
| Qwen backend generation settings | `BOUNDED`: same byte guard, depth-64 typed JSON validation |
| Qwen precision scope mode lookup | `BOUNDED`: same byte guard and depth-64 loads before CUDA context entry |

The policy cap reuses the existing configuration-family ceiling; no new deployment default. Valid byte-exact boundary still passes. New tests prove depth rejection precedes recursive model parsing and cover config/backend/precision entry points for both excessive nesting and oversized policy bytes. Sibling sweep found no remaining generation-policy `json.loads`, raw generation JSON model decode or dynamic JSON import among these paths; other Qwen package parsing was already bounded and retained.

Copied merged pre-fix source: **8 failed, 1 passed**, 5.75 s ([before](reports/r3-merge2-sqlite/before.txt)); fixed regressions plus real fault-child test: **10 passed**, 4.14 s ([regression](reports/r3-merge2-sqlite/regression.txt)). The child uses an intentional `os._exit(7)` fault, not a worker crash. Sweep of all seven `test_claude_*.py` modules found exactly one process launch site; no other sibling required editing.

Three copied-source mutants, sequential direct pytest, all killed: relax policy byte bound (3 failures), relax request depth bound (1 failure at parser sentinel), remove explicit child source (1 failure at child-origin/import contract). Copied unmutated control **10 passed**. [Exact targets, argv and results](reports/r3-merge2-sqlite/mutants.json). No source mutation in place, survivor, collection/setup kill, worker access violation or orphan process.

#### Pins and Configuration audit

All nine parent pins reproduce on isolated archive `e497e86`; all nine incoming pins reproduce on isolated archive `32d68ad`. The candidate is still uncommitted: overlay tracked resolved src/configs onto parent archive, assert isolated import origins, compute complete identities, and attribute every field. Each parent-to-candidate difference is one of the incoming `sqlite_driver=pysqlite3`, `sqlite_minimum_version=3.51.3`, `sqlite_accepted_risk=null` fields. No generation-parser implementation detail changes profile identity. [Nine-row old/new pin table with owner paths](reports/r3-merge2-sqlite/pin-table.md), [complete field/value attribution](reports/r3-merge2-sqlite/pin-attribution.json), [exact archive/import commands](reports/r3-merge2-sqlite/commands.json). The reused helper also exported incoming again as `base`; that redundant control contributes no additional evidence and must not be repeated.

Final [self-review](reports/r3-merge2-sqlite/self-review.json) matches all **265** frozen source/config files and all three unchanged `6eb159b` gate constants. Golden/A9 assertions pass. PM must archive the committed result and verify the same source/config bytes; the frozen snapshot is not falsely labelled a committed-result archive. Recorded `runs/` evidence and authorization fixture bytes were not edited.

[Row-by-row profile audit](reports/r3-merge2-sqlite/configuration-audit.md), [values versus both parents](reports/r3-merge2-sqlite/configuration-audit.json): **1101** differing YAML leaf rows, including **132** incoming SQLite policy leaves. Existing Claude/GEN/SAM and complete-example rows retain their accepted validating profiles/tests. No profile key was invented or default hidden. Operational behavior audit for the repair itself:

| Changed value / behavior | Validation / profile | Override or failure test | Literal class |
|---|---|---|---|
| Selected SQLite driver/minimum/risk fields | Existing required SqliteSettings/SqlitePolicy; incoming explicit profiles | configuration_rejects_ambiguous_policy, configuration_requires_each_value, profile_policy_and_override; native owner tests | configurable |
| Stored generation nesting 64 | Existing MAX_STORED_JSON_DEPTH; bounded helpers at listed sites | two model-parser sentinels; three-entry depth table; existing JSON properties/inventory | protocol-bound |
| Policy JSON byte ceiling 262144 | Existing MAX_CONFIG_BYTES, UTF-8 byte length before parsing; no profile setting | three-entry byte refusal table and exact-boundary acceptance | safety-bound |
| Serializer import/typed JSON roundtrip | Static standard json.dumps; preserve JSON-mode validation/coercion and receipt/image binding | full three-module GEN selection and unchanged evidence-scope closure checks | protocol-bound |
| Child executable/source/temp/caches/site/bytecode/fault code | Canonical interpreter, explicit worktree src, inherited task-local temp, existing origin assertion | real fault-child with poisoned inherited PYTHONPATH; M3 | test-only |
| 1440/4600 s runtime fixture and profile-driven route order | Existing budget validators and route mapping; no production value edit | test_configuration_factories_consume_non_default_operational_values | test-only |
| Parser inventory rows | Bound-proven calls/byte owners; unknown capabilities still forbidden | test_closed_capability_inventory and indirection tests pass | test-only |
| Retained Claude ledger driver binding | Direct stdlib import; no selected-driver configuration in this accepted ledger; PM policy scope unresolved | test_driver_import_chokepoint fails (R1) | defect: unresolved integration scope/configuration audit row |
| Schema/constants/snapshots, retained settings, refusal invariants | Owning accepted task audits; no new choice | config/Claude/GEN/SQLite selections | protocol-bound / artifact-bound / configurable / safety-bound respectively; no new defect literal |

#### Exact checks, coverage and residuals

Canonical Python 3.12.10 / pip 25.0.1, disabled user site/bytecode, faulthandler enabled without repeating timer, exact forward-slash worktree/copy PYTHONPATH and pytest override, task-local temp/cache/basetemp, direct Codex limiter exception, test commands serial with at most two workers. ANTHROPIC_BASE_URL removed by name. [Environment](reports/r3-merge2-sqlite/environment.json).

| Check | Actual result / exact command receipt |
|---|---|
| Ruff, all 60 changed Python files including new regression | `All checks passed!` / [argv](reports/r3-merge2-sqlite/ruff-command.json) |
| Ruff format --check | **`60 files already formatted`** / [argv](reports/r3-merge2-sqlite/format-command.json) |
| Source mypy, once | **`Success: no issues found in 208 source files`** / [argv](reports/r3-merge2-sqlite/mypy-command.json) |
| Core required/GEN/SQLite selection | **1830 passed, 1 skipped, 1 failed**, 233.60 s / [selection](reports/r3-merge2-sqlite/core-selection.txt), [argv](reports/r3-merge2-sqlite/core-command.json), [output](reports/r3-merge2-sqlite/core.txt) |
| Remaining touched-file consumers, Qwen backend/worker | **1332 passed, 8 skipped, 1 failed**, 520.92 s / [selection](reports/r3-merge2-sqlite/supplement-selection.txt), [argv](reports/r3-merge2-sqlite/supplement-command.json), [output](reports/r3-merge2-sqlite/supplement.txt) |
| Dedicated fixed regressions | **10 passed**; omitted from core repetition where already run |
| Candidate aggregate | **3172 passed, 9 skipped, 2 failed**; CPU unit/contract/native SQLite and labelled doubles; no live inference claim |
| Negative controls / mutants | Before 8 failures/1 pass, parent fixture 1 failure, copied control 10 passes, three killed mutants; separate from candidate aggregate |
| Conflict markers / whitespace / frozen bytes / gates | Pass; no marker in resolved files/src/tests/configs; scoped git diff --check passed |

Self-review covered both-parent conflict behavior, schema/config/literals, parser API and bounds/byte ownership, helper lifecycle and error behavior, child source/cancellation/fault cleanup, immutable pins/evidence, complete touched-file coverage, notes and scope; Ruff preparation found two import-order and two long-line issues, formatter corrected them before final checks.

**Residual R1:** `test_sqlite_driver.py::test_driver_import_chokepoint` fails at line 157: retained `claude_call_ledger.py:8` directly imports stdlib sqlite3, outside the incoming allowed adapter/correction-job modules. This is a concrete cross-branch scope conflict; the ledger retains its accepted behavior. No allowance added and no unapproved backend/schema migration. PM must decide the Claude ledger's driver-policy scope and assign any required change.

**Residual R2 / protected fixture:** `test_reviewed_authorizations.py::test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields` fails at line 219 (parent line 215). The isolated archived **parent e497e86 fails identically**, first byte mismatch 4906. [Parent command/output](reports/r3-merge2-sqlite/parent-authorization-pin-command.json), [field-level proof](reports/r3-merge2-sqlite/authorization-pin-drift.json): only support_request reviewed-plan provenance and visual_context planner_provider_id differ, expected `qwen-local`, actual `qwen-requirement-planner`. This predates SQLite and cannot justify a new SQLite pin; fixture and assertion remain unchanged per pin rule. PM disposition required; no baseline/identity guess or claim that SQLite caused it.

**not_run:** nine skipped paths (five Windows symlink-privilege cases, four absent pinned processor-artifact cases); full suite, broad historical replay and unrelated old mutants; real GPU/model/provider/network/quality/performance, Linux/CI; full editor-child matrix requiring absent worktree venv (focused changed decoder/thread paths covered by doubles/new tests); committed-result archive and next E2E merge (PM writes). A scoped WMI process-diagnostic read returned Access denied; no escalation/workaround, no process-state claim derived from it. All owned test/check/diagnostic commands completed with no native crash or hang observed.

F2/N3 resolved in their owning files; not a remaining residual. Current source changes invalidate implementation-scoped evidence wherever these modules are bound, including known HTTP/served/reference and reviewed-placement/WP8 whole-package scopes. No historical reports were rebound. Cleanup receipt follows; retained reports contain small commands/scripts, audit/hash tables and focused logs/XML only.

#### SQLite-P2 handoff

- **Current status:** six file conflicts resolved; parser/child/docs repairs CPU/static validated; **NOT READY for an all-green integration verdict**, R1/R2 require PM disposition. Unmerged index entries remain for PM staging.
- **What was already done:** all four requested items, nine attributed SQLite profile pins, unchanged gates, seven bound-proven parser rows, negative controls and three killed mutants, row audits, scoped tests and single src mypy.
- **What the next agent must do:** PM reviews/stages/commits when residuals are dispositioned, verifies committed archive against frozen bytes, then starts E2E-label merge; assign the Claude SQLite scope decision and inherited authorization-fixture correction separately.
- **What must not be repeated:** passing same-byte checks/old mutants/full suite; duplicate incoming export; protected fixture or gate re-pin without attributed authority; driver/parser allowance widening; PM Git/live-file writes from this sandbox; real credentials/network/GPU/model calls or unavailable-worktree-venv workarounds.

Owned scratch cleanup reclaimed **583,705,526 bytes**, removing 24,775 files and 6,217 directories; the owned root is absent. Containment and no-link/reparse preflight passed before deletion. [Cleanup](reports/r3-merge2-sqlite/cleanup.json). No detached server/process started; all test workers and intentionally faulted children finished before cleanup. Only small cited reports/scripts remain.

### PREC completion report (PM-started merge, 2026-10-09)

**Result:** seven conflict files resolved in the working tree; **NOT READY for an all-green integration verdict**. Latest result per unique node: **2,424 passed, 15 skipped, 18 failed** (16 missing-worktree-venv failures, retained R1, closed YAML inventory). No final errors, crashes or hangs. Two copied-source mutants killed. PM owns staging/commit; the index still correctly records the seven unmerged paths until PM stages them.

**Conflicts:** additive union in `configs/README.md`, `docs/note/README.md`, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`; preserve local-editor automatic-reference import; take PREC F32/BF16 dtype policy in `config.py` and backend validation, keep both independent Claude/generation after validators; Qwen constructor keeps depth-64/262,144-byte generation-policy bounds, loader combines selected-device generation context with the PREC Torch scope and keeps component checks inside it. No marker remains.

**Merge repairs:** generation worker owns `config.backend.allow_tf32` before Torch/backend creation; generation pipeline executes inside the restoring scope. Safetensors refuses insufficient RAM/VRAM before Torch import, while keeping the ownership gate before model loading. Claude example declares required `segmentation.allow_tf32: false`. Generation tests now assert accepted PREC F32 and retain unsupported-F16 refusals. Claude-required verification is explicit in the SAM child fixture; the automatic-reference double declares false precision. Qwen qualification doubles own their selected fake Torch, preserve both reference subclasses and protect the fixture ownership registry during concurrent admission; procfs monkeypatch restores before fixture cleanup. These are labelled CPU/contract doubles, not live qualification.

**Entrypoint sweep:** [file:line/status inventory](reports/r3-merge2-prec/entrypoint-sweep.md). Added generation compute is fixed; selected editor listener, Qwen/SDXL/FLUX qualification parents and managed embedding/curator startup already own before adapters. Claude, generation HTTP smoke/client, SQLite/llama.cpp orchestration and label scripts have no in-process Torch compute (imports/callers inspected). Eight native nodes were selected with the real guard, no location or ownership double added; all eight skipped because canonical `.venv` and worktree source roots differ.

#### Pin reconciliation

Read-only archives: parent `1173d30a7f61446e7870881e5a9afa369f92bb78`, incoming `6eb90e659cef0b56dab56a13f837e366af2683a3`; incoming runtime equals `a5bcf92` (`git diff --quiet a5bcf92 MERGE_HEAD -- src configs tests`: exit 0). Candidate is an explicitly uncommitted overlay of the two archived trees, with isolated source-root imports asserted in each child. All nine parent pins reproduce. Incoming has no golden test module; its values are computed digests, not reproduced pins. Every parent-to-candidate identity change is a PREC `allow_tf32`, SDXL `weights_variant` or selected manifest-SHA field; exact per-field old/new values and both-parent deltas: [attribution](reports/r3-merge2-prec/pin-attribution.json).

Command for each pin: canonical Python `-s -B -X faulthandler tasks/reports/r3-merge2-prec/evidence.py`, which executes `git archive --format=zip --output=<task>/<parent|incoming>.zip <ref> src configs`, copies candidate tracked source/config bytes, then invokes an isolated `child <tree> <identity.json>` and calls `runtime_config_sha256(load_runtime_settings(profile, tree))`. [Exact archive/child argv](reports/r3-merge2-prec/commands.json), [origins](reports/r3-merge2-prec/origins.json), [265-file final freeze](reports/r3-merge2-prec/candidate-files.json). PM must verify the committed result by archive after committing; no committed-merge-result claim is made here.

| Profile | Old parent pin | New combined pin | Cause / command |
|---|---|---|---|
| configs/dev.yaml | `89451288d8159339670b0a8cefcf21a658bb25c80731eed86ad71a191fcac489` | `0499bc54011faa82d2b3e8de928143e23cc029e9665b63953d16557babfd5f99` | PREC: editor.local.allow_tf32, editor.local.artifact_manifest_sha256, editor.local.weights_variant, editor.local_services.flux2-klein.allow_tf32, editor.local_services.flux2-klein.artifact_manifest_sha256, editor.local_services.flux2-klein.weights_variant, editor.local_services.qwen-image-2048.allow_tf32, editor.local_services.qwen-image-2048.artifact_manifest_sha256, editor.local_services.qwen-image-2048.weights_variant, editor.local_services.qwen-image.allow_tf32, editor.local_services.qwen-image.artifact_manifest_sha256, editor.local_services.qwen-image.weights_variant, editor.local_services.sdxl.allow_tf32, editor.local_services.sdxl.artifact_manifest_sha256, editor.local_services.sdxl.weights_variant, knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |
| configs/linux-h200.yaml | `f4dc9f617bc572275f7d114d7e2a956d86ac3e30a0c57478f36fbaf81bf28135` | `1facabcaafa2f7c03e143a9bae91fd81bd9fe6b42b89af356abbe37ee5337f9c` | PREC: editor.local.allow_tf32, editor.local.artifact_manifest_sha256, editor.local.weights_variant, knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |
| configs/services/correction.example.yaml | `663bcfd9984a719a04ac241aed5ebb56a57a451fe244ca280a6b33b85e8d2152` | `0d187d9bfe26c2a6465f3b2cb24d1ecb5af6e53eeb7e0557fd100c5facdd2ed0` | PREC: segmentation.allow_tf32; evidence.py above |
| configs/external-vllm-omni-flux2-klein-9b.example.yaml | `ca7ea287046b1ce15a739f9f737834572a50175abd183fb18790aaa1edbc2d54` | `6c3708d9d6bf92ceaf2874ef39a9a71a86d6e56f67990616bc35435442618497` | PREC: knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |
| configs/external-vllm-omni-flux2-klein.example.yaml | `6a0cd939e40b6cfef53d0156e093c63e6028ef244ef3c7458b0fc98266c34871` | `3e8a091833e10bb328f035c6ff4d51f412ec229be387b5c2e514523089a7c853` | PREC: knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |
| configs/r1-c06-three-route-evaluation.example.yaml | `70e19ba53bcdc819dd92ff39c5ffab76a92545916d4fd61fa0f5a41d2b531142` | `801cb931f0c817557cf438f9b2e12117401b504e06e5a36c9488ad22b21f3240` | PREC: editor.local.allow_tf32, editor.local.artifact_manifest_sha256, editor.local.weights_variant, editor.local_services.flux2-klein.allow_tf32, editor.local_services.flux2-klein.artifact_manifest_sha256, editor.local_services.flux2-klein.weights_variant, editor.local_services.sdxl.allow_tf32, editor.local_services.sdxl.artifact_manifest_sha256, editor.local_services.sdxl.weights_variant, knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |
| configs/r1-gemini-planner-e2e.example.yaml | `c6975402d7289bad279397a757e16e1be572158744f578b7a01ddc7a3ac34506` | `cb8998f6e35dd79c2a9249b01621ede0f0a8913012478a5e9a2788b3ca191df2` | PREC: editor.local.allow_tf32, editor.local.artifact_manifest_sha256, editor.local.weights_variant, knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |
| configs/r1-private-flux-evaluation.example.yaml | `3721753df54e8dc846ecd839929662258a3ae10856d5d96f62d543b499536fe5` | `4ff4f3640f15962a0335b5ac79417c6ded287117b0c75a809a07a248173d8cba` | PREC: editor.local.allow_tf32, editor.local.artifact_manifest_sha256, editor.local.weights_variant, editor.local_services.flux2-klein.allow_tf32, editor.local_services.flux2-klein.artifact_manifest_sha256, editor.local_services.flux2-klein.weights_variant, editor.local_services.sdxl.allow_tf32, editor.local_services.sdxl.artifact_manifest_sha256, editor.local_services.sdxl.weights_variant, knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |
| configs/r1-white-mug-e2e.example.yaml | `041492e0a3d2d720d0e7e7e3e54eabaea41ffb6dd61af278591b09290b0861e3` | `1270d5f690d94ec0cbb922dd95661bb810853090d1dacd69cec4ca289e4db1ad` | PREC: editor.local.allow_tf32, editor.local.artifact_manifest_sha256, editor.local.weights_variant, knowledge.embedding.allow_tf32, segmentation.allow_tf32; evidence.py above |

The three gate digests remain exactly the `6eb159b` baseline (`e4bdfdcb…`, `d7eaaf40…`, `b4984302…`), verified against parent constants and by `test_off_mode_gate_bytes_equal_the_base_bytes`. No historical qualification/evidence pin or `runs/` evidence was rewritten. Tests created and removed their own synthetic fixtures.

#### Configuration audit and research

[Every differing profile leaf, validation/test/literal class](reports/r3-merge2-prec/configuration-audit.md): **1,379 rows**; [exact candidate/parent values](reports/r3-merge2-prec/configuration-audit.json). Retained parent leaves are identified separately from PREC changes; A3 handoff settings trace to `f4864d3`. No new deployment key beyond the accepted branches.

| Changed operational behavior | Configuration / validation | Example/profile | Override/refusal test | Literal class |
|---|---|---|---|---|
| Generation owned startup and scope | `editor.local{,_services.*}.allow_tf32`, existing strict boolean; one policy/process, exact restoration and unsupported baseline refusal | Existing Qwen/dev/H200 blocks | `test_r3_precision_merge.py` false/true success/error and before-backend refusal (8 nodes) | configurable policy; protocol-bound `editor_worker`; safety-bound ownership/restoration |
| F32 editing / selected generation device | Existing Qwen dtype allowlist BF16/F32, F16 refused; existing generation selection and parser caps preserved | Existing Qwen profiles | `test_precision_guard_uses_configured_device`; `test_disabled_generation_cannot_relax_edit_precision`; all 9 SQLite generation-bound tests | configurable dtype/device; safety-bound admission; parser limits protocol-bound |
| Admission before loader import | Existing `weellm_ram_budget_gb`, `weellm_vram_budget_gb`, `weellm_vram_reserve_gb` bounds and package proof | Existing editor profiles | `test_independent_materialized_budgets_before_loader_or_device` (ram/vram/nondefault_reserve) | configurable budgets; safety-bound refusal order |
| Claude SAM declaration | `segmentation.allow_tf32`, required strict bool | `claude-vlm.example.yaml`: false, matches VLM sibling | Complete Claude/config/profile selections | configurable; test override/failure in PREC config tests |
| Fixture ownership, verifier trust and embedding identity | Test-only exact policy/marker/required schema; real production startup unchanged | Synthetic profiles/doubles | SAM follow-up; full Qwen qualification module; threshold double regression; A8 handoff retry | test-only fixtures/ports/seeds/timeouts; protocol-bound schema keys |

| Research supplement | Source/version | Finding | Class |
|---|---|---|---|
| YAML capabilities | `config.py:304,6902-6907`; PyYAML 6.0.3 `constructor.py:16`, `error.py` | SafeLoader input capped at 262,144 bytes; ConstructorError is an error object, not a parser; inherited YAML-depth residual remains | source-verified |
| Scoped patch cleanup | pytest 9.1.1 `_pytest/monkeypatch.py:135-157` | `context()` creates its own patch owner and calls undo in finally, before outer fixture teardown | installed source-verified |
| Temp finding | Installed pytest `_pytest/tmpdir.py` getbasetemp/mktemp and saved precision XML | 56 xdist setup errors were access denied on owned temp paths; serial fresh-basetemp recovery passes. Exact ACL cause unverified; no permissions altered | observed experiment; root cause unverified |

#### Tests and commands

Canonical Python: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; Python 3.12.10 / pip 25.0.1, exact worktree import asserted. Every test uses `-s -B -X faulthandler`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONFAULTHANDLER=1`, exact forward-slash `PYTHONPATH`/`-o pythonpath`, owned TEMP/TMP/basetemp/caches, and removes `ANTHROPIC_BASE_URL` by name. Sequential direct commands under the Codex slot-limiter exception; initial runs `-n 2`, later runs `-n 0` following temp-access finding. Each row’s exact absolute argv, selection and counts are saved under the linked command receipt/XML; [latest unique-node summary and every remaining node](reports/r3-merge2-prec/test-summary.json).

| Selection / exact command receipt | Result (raw run) |
|---|---|
| [Generation](reports/r3-merge2-prec/generation-command.json): GEN three modules, new precision merge module, SQLite generation JSON | 407 passed, 2 failed (old F32 expectation, repaired) |
| [PREC](reports/r3-merge2-prec/precision-command.json): all `test_r3_precision_*.py` except separately selected merge module; resources; SAM parity | XML: 340 passed, 2 failed, 56 errors, 8 skipped; session cleanup access denied. No clean stdout summary; retained XML/log |
| [PREC recovery](reports/r3-merge2-prec/precision-recovery-command.json): only the 58 failed/errored nodes, serial/fresh temp and fixed fixture | 57 passed, 1 skipped |
| [Conflicts](reports/r3-merge2-prec/conflicts-command.json): config/noncomposable/local/Qwen/worker/process/server/safetensors/golden/hash scopes/JSON depth | 709 passed, 19 failed, 4 skipped; 3 budget failures repaired, 15 native environment failures and inventory remain |
| [Reconciliation](reports/r3-merge2-prec/reconcile-command.json): changed GEN dtype nodes + safetensors budget nodes | 7 passed |
| [Sweep](reports/r3-merge2-prec/sweep-command.json): Claude, labels, SQLite, existing owner/caller modules and A8 retry | 891 passed, 16 failed, 2 skipped, 1 teardown error; duplicate call/teardown status counted once in unique summary |
| [Sweep recovery](reports/r3-merge2-prec/sweep-recovery-command.json): 14 Qwen nodes and procfs teardown | 15 passed |
| [Final fixture selection](reports/r3-merge2-prec/last-command.json): full Qwen qualification module + all nine new precision regressions + A8 retry | 57 passed |
| [Two copied-source mutants](reports/r3-merge2-prec/mutants.json) | startup removal: 2 failed/2 passed, killed; generation scope removal: 2 failed/2 passed, killed. Original tree untouched |
| [Ruff](reports/r3-merge2-prec/ruff-command.json) / [format](reports/r3-merge2-prec/format-command.json), plus late modified-file checks | `All checks passed!`; exact initial full final output `102 files already formatted`; two late three-file groups each `All checks passed!` / `3 files already formatted`. All 104 changed Python files covered; no CRLF |
| [Mypy src](reports/r3-merge2-prec/mypy-command.json) + targeted import-order delta | `Success: no issues found in 208 source files`; after the budget-order repair, exact targeted command `python -s -B -m mypy --config-file pyproject.toml src/image_correction/editor_safetensors.py`: `Success: no issues found in 1 source file` |

Development findings remain distinct from acceptance: initial format `1 file would be reformatted, 99 files already formatted`; corrected formatting/imports. First sweep aborted collection (missing false-precision argument), no tests accepted from it; [collection XML](reports/r3-merge2-prec/sweep-collection-error.xml) and command preserved, original stdout overwritten before rerun and not claimed retained. Fixture repair intermediate results: 13 failed/2 passed, then 4 failed/11 passed, then 15 passed; [first](reports/r3-merge2-prec/sweep-recovery-first-command.json), [second](reports/r3-merge2-prec/sweep-recovery-second-command.json). Early evidence helper failures (shell quoting, older identity API and absent incoming golden module) ran no pytest and supplied no pin acceptance; corrected isolated runs supply the pin evidence.

#### Residuals / not_run / handoff

- **Closed YAML inventory:** one failed test. PREC replaces one safe-load record with five bindings in existing `config.py`: SafeLoader subclass, three ConstructorError references and custom `yaml.load`. [Exact delta](reports/r3-merge2-prec/parser-inventory-delta.json). Input byte bound is 262,144; class/error bindings derive from that operator YAML path; no YAML depth bound added/claimed. Inventory still calls the three exception bindings UNKNOWN. Fixture and resolver remain unchanged because the brief says inventory edits “may only change where a merged branch legitimately added a module”; `config.py` is existing. PM must explicitly reconcile this existing-module capability delta; no allowlist widened.
- **Native environment:** 15 editor-process failures plus one FLUX private-HTTP launcher failure require `<worktree>/.venv`; eight requested native precision nodes skipped on the same-root guard. No guard/source/venv bypass or alternate interpreter. PM must run on integrated canonical root. Exact 16 failed and eight skipped node names are in the summary.
- **R1/R2:** R1 import-chokepoint failure remains (`claude_call_ledger.py:8`). R2 protected authorization fixture not_run in this step as explicitly excluded; no fixture/assertion edit. PM assigns both after DINO.
- **Other seven skips:** four pinned Qwen tokenizer tests (artifact unavailable), one embedding leaf hash case (editor schema not applicable), one Linux-native tracker test (Windows), one existing marked diagnostic test. Exact names/reasons in summary/XML; not passes.
- **not_run:** full suite/CI (forbidden worktree scope), all Linux native qualification, GPU/model/provider/network/quality/performance and N065 true-policy qualification (unavailable/unauthorized); old accepted PREC mutants/probes (unchanged targets, no replay), live generation qualification and stale runtime/evidence regeneration. Only the two new-line mutants above ran.
- Self-review covered both validators, selected generation device context, strict dtype and budgets, ownership before compute, exact restoration/failure refusal, parser byte/depth preservation, immutable gates/pins, configuration/literal audit, all scoped test callers, documentation union, no historical evidence/Git/PM-file writes and owned cleanup. [Freeze/self-review](reports/r3-merge2-prec/self-review.json).

- **Current status:** content conflicts resolved; CPU/static delta implemented; integration remains NOT READY for all-green acceptance (closed YAML inventory, R1 and native-root blocks).
- **What was already done:** nine attributable profile pins, unchanged gate digests, entrypoint sweep/repairs, fixture class fixes, focused checks, two killed mutants and report.
- **What the next agent must do:** PM reviews/stages/commits the resolved files, verifies committed src/config archives, reconciles the YAML inventory under explicit scope, runs deferred native nodes at canonical root, then assigns R1/R2 after DINO and regenerates stale qualification.
- **What must not be repeated:** unchanged broad selections/mutants, invalid temp/fixture development runs, guard doubles as native acceptance, unowned Torch startup, arbitrary pin updates, historical evidence edits, Git metadata writes or unauthorized live work.

**Cleanup:** reclaimed **362,665,241 bytes**, removing 12,616 files and 3,832 directories plus the journaled procfs-fixture leftover. Copies, archives, mutants, caches and accessible basetemps are gone; no links/junctions traversed and no permissions altered. Two owned xdist basetemps (`pytest-generation`, `pytest-precision`) remain inaccessible with WinError 5 for PM cleanup; the task root remains solely for those directories. [Exact cleanup receipt](reports/r3-merge2-prec/cleanup.json). All owned tool sessions, test workers and child commands completed; no detached process/server was started or left running. Only cited reports/scripts remain outside the inaccessible scratch.

### Residuals round (a1, 2026-10-09)

#### Task brief (AGENT_TASK_TEMPLATE)

- **Task name:** R3-INTEGRATION residuals a1.
- **Responsible role:** implementer; PM owns Git and independent acceptance.
- **Task difficulty and assigned model:** high-risk; user brief Sol/high, Codex host; no Claude definition or preloaded skill.
- **Reasoning effort and reason:** high requested for evidence, authorization and parser allowlists.
- **Preloaded skills:** none; project-owned code and installed library research.
- **Objective:** R1 selected Claude SQLite driver; R2 attributed authorization pin and legacy refusal; A3 cancellation/parent-lease regressions; closed safe YAML inventory.
- **Current status:** IMPLEMENTING; baseline HEAD `6a246ac`, clean initial working tree.
- **What was already done:** accepted R3 merges; required digest, residuals, PREC handoff, Claude review and PM inputs read.
- **Scope and affected files:** Claude settings/ledger/profiles, correction_jobs failure recording, focused tests/fixtures, YAML loader/inventory, this report and accepted-change documentation.
- **Expected output:** scoped source/test delta, evidence tables, 4-8 copied-source mutants, cleaned scratch.
- **Acceptance criteria:** all four objectives; no driver allowance, changed byte attribution, owner-bound lease, real revocation refusal, bounded safe parser; focused checks only.
- **Constraints and security cautions:** no credential inspection, installs, network/provider/GPU/model calls, Git metadata or PM-owned-file writes; canonical Python, isolated source/temp, serial direct tests under Codex limiter exception.
- **What must not be repeated:** full suite, 16 native-root editor nodes, eight native precision nodes, historical evidence rebind or broad old mutant replay.

#### Research required before code / evidence

| Question | Source (installed version / baseline) | Read | Finding | Class |
|---|---|---|---|---|
| Gemini driver acquisition | `gemini_call_ledger.py:117-130`, `sqlite_driver.py:101-174` at `6a246ac` | raw | Required SqlitePolicy constructs SqliteDriver before files; driver owns connection/error types and qualifies engine with a closed private connection | source-verified |
| Claude lifecycle | `claude_call_ledger.py:54-95,106-148` | raw | One closing connection per BEGIN IMMEDIATE transaction; rollback on BaseException, durable reservation/spend states; direct stdlib import is R1 | source-verified |
| Byte drift path | `test_reviewed_authorizations.py:136-225`, `test_support_assembly.py:271`, `reviewed_authorizations.py:2269`, PM drift JSON; Git `29305d0` and `d8839ac` | raw | Dynamic support/provenance and visual context are canonically serialized; legacy pin contains qwen-local at two fields. Exact attribution recorded at completion | source-verified |
| Child cancellation | `correction_jobs.py:1941-2002`, `candidate_coordinator.py:605-652`; Claude F1/N1/MX2 | raw | Post-error recheck writes consumer revoked before coordinator cancel ordering; owner lease must remain on job_id | source-verified |
| SafeLoader constructor registration | canonical `.venv/Lib/site-packages/yaml/loader.py:31-39`, `constructor.py:67-104,426-480,713-747`, PyYAML 6.0.3 | raw | SafeConstructor accepts standard YAML tags and unknown-tag refusal; unsafe Python object constructors are separate. Subclass only changes mapping construction | source-verified |
| YAML input/depth bounds | `config.py:92,7018-7027`, `tests/fixtures/r3_depth_inventory.json:246-254`; installed `yaml/composer.py:63-138` | raw | 262,144-byte cap precedes decode/load. YAML depth was an explicit residual, not an existing guarded contract; add a 64-container safety bound before construction rather than claim JSON scanning protects YAML | source-verified |

#### Configuration impact

R1 adds required `claude.ledger.sqlite_driver`, `sqlite_minimum_version`, `sqlite_accepted_risk` in `claude_settings.py`; each present Claude block (`dev.yaml`, `linux-h200.yaml`, `claude-vlm.example.yaml`) declares the policy. Validate with the shared SqlitePolicy, test non-default overrides/missing fields and real selected drivers. No new path/budget/timeout/model/lifecycle default. Operational driver policy must not reset existing spend history.

R2 and A3: None; pin/provider refusal and outcome ordering introduce no deployment choices. YAML: None; byte cap and the 64-container depth guard are parser safety limits, not deployment choices. Other YAML callers retain their separately inventoried residuals.

PM interruption supplement: `tests/conftest.py` refuses positive `faulthandler_timeout` before collection. The threshold `0` is safety-bound (Windows CPython 3.12.10 delayed-timer crash reported by PM), not a deployment choice. Tests prove both ini and `-o` paths and zero admission. Runners use only synchronous `-X faulthandler`; test-local waits and subprocess deadlines bound execution.

#### Plan and fail-closed invariant

1. Route every Claude connection/error through the configured adapter; retain transactions, ceilings and persisted budget hash by excluding operational driver fields.
2. Re-pin only the approved exact bytes, recording each changed field and commit; prove a recorded qwen-local identity refuses without aliasing.
3. Preserve owner-lease checks; let coordinator label non-interrupt child refusal. Test cancel success/failure, terminal child, real owner revocation/purge/expiry and owner lease exclusion.
4. Bound YAML composition/alias graph before construction, retain safe constructors and duplicate rejection, account each parser capability explicitly without allowing unknowns.
5. Focused tests, 4-8 copied mutants, Ruff format/check/mypy, self-review, cleanup and final audit. Independent reviews and native-root checks belong to PM.

#### Agent brief footer (decision 183; rule 6 superseded by PM interruption)

Rules that agents most often break. Breaking one fails the handoff.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests:** faulthandler only as `-X faulthandler` / `faulthandler.enable()`; never `faulthandler_timeout`, `dump_traceback_later` or repeating timers; bound hangs with the tests' own timeouts. A worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.
10. **Test concurrency (decision 197):** run every pytest, mutant or probe test command through the machine-wide slot limiter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/test_slot.py -- <absolute interpreter path> -m pytest ...` (absolute paths only). It allows at most 4 test commands at once (2 while a GPU job runs); never bypass it or run test commands in parallel outside it. Exception: a Codex sandbox cannot write the shared lock directory, so Codex agents run tests directly (one test command at a time, -n at most 2) and the PM enforces the limit by scheduling at most 4 test-running agents (2 during GPU jobs).

One-line form for Gemini prompts (agy accepts one line without double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or network tools, read the exact files the task names and finish in this one session; never read or mention any .secrets path; run no commands unless the task says so; do not assume - cite the file or primary source for every claim and label anything unverified as an assumption; if the task is ambiguous, write the question instead of guessing; report truthfully and list what you could not check; leave nothing running.

#### Completion / research supplement

- **R1:** PASS in scoped CPU checks. Claude ledger and smoke accounting use selected `SqliteDriver`; no chokepoint allowance added. Shared policy refuses omitted/invalid/unavailable selection; original 60-success/20-error ceilings, transactions, crash charging and persistence pass existing tests. Driver changes retain the pre-selection budget hash.
- **R2:** PASS. Approved current-byte pin regenerated; original record retained separately and refused. A current-schema record with only the two old provider IDs also refuses registry admission and provider allowlisting, without remapping.
- **A3 F1/N1:** PASS. Non-interrupt child failures reach the coordinator's cancellation/deadline/authority ordering; interrupts and owner failures retain durable refusal. Explicit cancel plus editor success/failure ends `cancelled/cancellation_acknowledged`; actual owner revocation/purge/expiry refuses. Tracked wrong-label assertion fixed. The physical PARENT lease regression kills MX2.
- **Closed YAML inventory:** PASS. SafeLoader's constructor registries remain exact; byte cap retained; the previously missing YAML depth guard is now enforced at composition and alias-graph stages before construction. Cycles, deep aliases and arbitrary Python/unknown tags refuse. Inventory explicitly records subclass/load and only enumerated passive event/error types. The accepted DINO merge's six missing inventory records were also reconciled: five existing bounded JSON calls, one byte-capped operator catalog with its inherited JSON-depth residual stated explicitly. No DINO runtime or general unknown-parser allowance changed.
- **Timer guard:** PASS. Positive ini/`-o` values raise `pytest.UsageError` before collection; zero permits collection. The unsafe runner timer was removed after PM interruption.

| Question / supplement | Source/version, read raw | Finding | Class |
|---|---|---|---|
| Current serialization path | `test_reviewed_authorizations.py:136-225`; `test_support_assembly.py:268-276`; `reviewed_authorizations.py:2005-2020,2209-2217,2269-2276` | Support adapter dumps fields, byte encoding and canonical sorted compact JSON preserve exact identity/provenance; no alias repair | source-verified |
| TF32 field source | `resources.py:584-600`; Git `8b053a6`, `d937a46`, PREC merge `c5c0fd6` | Three original flags plus two scope/selector flags explain the new object | source-verified |
| Driver sibling | `scripts/claude_vlm_smoke.py:48-62`; shared adapter | Dry-run reads existing ledger via selected driver, read-only URI and configured busy timeout; tests use native engines with synthetic spend | source-verified / CPU experiment |
| Safe YAML bounds | `config.py:92-95,307-371,7066-7086`; PyYAML 6.0.3 loader/composer/constructor sources above | Physical and memoized graph depth stop at 64 before constructors; inherited SafeConstructor registry has no Python-object multi-constructor | source-verified / CPU property tests |
| Pytest timer lifecycle | pytest 9.1.1 `.venv/Lib/site-packages/_pytest/faulthandler.py:27-29,78-100`; `tests/conftest.py:38-47` | Plugin converts ini/override to float and arms delayed timer only in runtest protocol; configure guard refuses first | source-verified / subprocess startup experiment |
| Interrupted runner closure | CPython 3.12.10 `Lib/subprocess.py:548-570`; psutil 7.2.2 `__init__.py:951-976,1332-1365`; process receipts | subprocess.run kills/waits after timeout; exact-basetemp scan found no old survivor. Later runner PID recorded before execute; owned child tree explicitly stopped | source-verified / process observation |
| Typing-only widening | CPython 3.12.10 `Lib/typing.py:2187-2195` | cast returns its value unchanged; smoke finally state/validator/image annotations add no runtime choice | source-verified |

#### Field-level pin attribution (decision 202j / R-170)

[Exact field diff and payload hashes](reports/r3-residuals-a1/authorization-pin-attribution.json); hashes exclude the fixture's final LF. The recorded pre-PREC mismatch is **4906**; after accepted PREC's earlier-sorting field addition the current mismatch is **3049**. These are different byte snapshots, not competing diagnoses.

| Field under `support_request.expected_sam_provenance.tf32` unless qualified | Old → current | Merged cause |
|---|---|---|
| `requested_allow_tf32` | absent → false | PREC `8b053a6`, merged `c5c0fd6` |
| `cuda_matmul_allow_tf32` | absent → false | same |
| `cudnn_allow_tf32` | absent → false | same |
| `cuda_matmul_fp32_tf32` | absent → false | PREC `d937a46`, merged `c5c0fd6` |
| `cpu_mkldnn_untouched` | absent → true | same |
| `support_request.reviewed_plan.provenance.planner_provider_id` | qwen-local → qwen-requirement-planner | Test helper `_reviewed_plan`, `29305d0`, merged `f9b2441` |
| `visual_context.planner_provider_id` | qwen-local → qwen-requirement-planner | Same helper feeds `ReviewedVisualContext.from_reviewed_plan` |

The provider drift is test-helper canonicalization; the production canonical identity predates that helper change. The protected test still compares exact encoded bytes and empty A3 route-attempt fields. Only three JSON paths changed (the TF32 object and two IDs). The two additional off-mode profile pins change solely for the nine new Claude policy leaves: [field attribution](reports/r3-residuals-a1/profile-attribution.json), [old/new pins](reports/r3-residuals-a1/profile-pins.json). Other profile and gate digests remain unchanged.

#### Configuration audit

| Operational value/behavior | Configuration / validation | Example/profile | Override/refusal test | Retained-literal class |
|---|---|---|---|---|
| Driver selection (dev) | `claude.ledger.sqlite_driver`; Literal + shared SqlitePolicy, no fallback | dev: pysqlite3 | leaf override/refusal, missing-policy case, native driver/unavailable driver tests | configurable |
| Engine floor (dev) | `claude.ledger.sqlite_minimum_version`; exact dotted version + shared qualification | dev: 3.51.3 | leaf override 3.50.7/refusal 3.51, missing-policy case, shared qualification tests | configurable |
| Risk acceptance (dev) | `claude.ledger.sqlite_accepted_risk`; explicit null/nonempty qualified risk | dev: null | leaf override/refusal, missing-policy case, native old-engine stdlib test | configurable |
| Driver selection (H200) | Same required `claude.ledger.sqlite_driver` validation | linux-h200: pysqlite3 | same leaf/missing/native tests; tracked-profile load | configurable |
| Engine floor (H200) | Same required `claude.ledger.sqlite_minimum_version` validation | linux-h200: 3.51.3 | same override/refusal/qualification tests; tracked-profile load | configurable |
| Risk acceptance (H200) | Same required `claude.ledger.sqlite_accepted_risk` validation | linux-h200: null | same override/refusal/missing tests; tracked-profile load | configurable |
| Driver selection (Claude example) | Same required `claude.ledger.sqlite_driver` validation | claude-vlm.example: pysqlite3 | same leaf/missing/native tests; tracked-profile load | configurable |
| Engine floor (Claude example) | Same required `claude.ledger.sqlite_minimum_version` validation | claude-vlm.example: 3.51.3 | same override/refusal/qualification tests; tracked-profile load | configurable |
| Risk acceptance (Claude example) | Same required `claude.ledger.sqlite_accepted_risk` validation | claude-vlm.example: null | same override/refusal/missing tests; tracked-profile load | configurable |
| Connection timeout | Existing `claude.ledger.busy_timeout_ms`, strict 1..60000; smoke now obeys it too | existing three blocks | smoke spy proves 1200 ms → 1.2 s; existing leaf override/refusal | configurable; 1000 conversion protocol-bound |
| Driver/budget boundary | Policy excluded from hash; paths, budgets, roles and settlement unchanged | existing ledger blocks | pre-selection hash and switch history; existing 60/20, accounting/property/concurrency/crash tests | hash/schema/state keys protocol-bound; ceilings safety-bound |
| Smoke read-only lifecycle | Existing configured ledger path; selected adapter, closing connection, URI mode=ro | existing profiles | native-driver dry-run bytes/counts unchanged; zero provider calls | URI mode protocol-bound |
| Child outcome / owner lease | No setting; only coordinator precedence on non-interrupt child failure | None: authorization contract | wrong-label regression, cancel success/failure, actual parent loss, parent lease exclusion/MX2 | state/outcome strings protocol-bound; lease/refusal safety-bound |
| YAML input cap | Existing `MAX_CONFIG_BYTES=262144`, read cap+1 before decode | None: parser safety invariant | exact byte boundary and invalid UTF-8 over cap; M6 | safety-bound |
| YAML depth/cycles | `MAX_CONFIG_DEPTH=64`, physical + graph guard before constructor | None: parser safety invariant | Hypothesis boundary, 1000 levels, alias chain/cycles; M7 | safety-bound; node-kind tags protocol-bound |
| Safe constructor/inventory bindings | Exact inherited SafeLoader registry; passive types enumerated individually | Closed inventory fixture | Python/unknown tags, exact registries, unsafe-capability refusal, inventory/indirection tests; M8 | allowlist safety-bound; inventory evidence test-only |
| Pytest delayed-timer refusal | `faulthandler_timeout > 0` forbidden in startup hook | No new deployment setting; existing pytest ini/override parsed | four real ini/override/zero/positive startup cases | **0 safety-bound**; option name protocol-bound |
| Pins, dummy inputs, runner bounds/paths | Approved exact synthetic fixtures; no production default | test fixtures/reports only | exact-byte, legacy refusal/M5, profile-only diff assertion | test-only |

Items R2/A3/inventory introduce no configurable deployment value: they bind exact test bytes, enforce existing authorization ordering, and classify parser capabilities. All runtime driver policy fields are explicit and validated, with override and missing-key refusal tests. No model/device/resource/concurrency/inference/path budget was added or hidden.

#### Checks and findings

Canonical Python 3.12.10 / pytest 9.1.1 / PyYAML 6.0.3; worktree source origin asserted before each runner. `check.py` stores absolute argv/environment/PID receipts; serial `-n 0`, task-owned TEMP/TMP/cache/basetemp, disabled user site/bytecode, direct Codex limiter exception. Fixtures/editor responses are labelled CPU doubles; SQLite and YAML libraries are real installed implementations. Historical timer-bearing receipts remain evidence of the mistake.

| Check / report | Observed result |
|---|---|
| [Core](reports/r3-residuals-a1/core-command.json) / [output](reports/r3-residuals-a1/core.txt): six Claude modules, authorizations, A3, YAML, depth/inventory/indirection, driver | 962 passed, 5 failed, 1 warning; failures handled below, not an all-green run |
| [Focused repair](reports/r3-residuals-a1/repairs-command.json) | 10 passed: historical refusal, chokepoint, native-driver smoke, original A3 positive, cancel success/failure, actual parent loss |
| [Affected focused callers](reports/r3-residuals-a1/affected-focused-command.json) | **323 passed**: config/binding/golden modules, four YAML precision nodes, failed-parent consumer and lease-I/O/active-purge tests |
| [Timer startup](reports/r3-residuals-a1/safety-command.json) | **4 passed**, both ini/override sources; no delayed timer armed |
| [Copied-source control](reports/r3-residuals-a1/mutant-control-command.json) | **17 passed**, copied-source origin asserted |
| [Eight mutants](reports/r3-residuals-a1/mutants.json) | **8 killed**, failure traces inspected: M1 forced driver; M2 hash reset; M3 premature child revocation; MX2 consumer lease; M5 legacy alias; M6 byte bypass; M7 both depth bypasses; M8 UnsafeLoader |
| [Ruff](reports/r3-residuals-a1/lint-final-command.json) and later safety/helper deltas | `All checks passed!`; initial import/format issues repaired |
| [Format](reports/r3-residuals-a1/format-command.json), [safety](reports/r3-residuals-a1/format-safety-command.json), [later helpers](reports/r3-residuals-a1/format-final-helpers-command.json), [handoff helpers](reports/r3-residuals-a1/format-handoff-command.json) | Exact outputs: `17 files already formatted`; `4 files already formatted`; both two-file helper groups `2 files already formatted`. Smoke, process-audit and handoff-evidence late deltas each `1 file already formatted`. All 23 changed Python files covered by these scoped checks |
| [Production mypy](reports/r3-residuals-a1/mypy-final-command.json) | `Success: no issues found in 5 source files` |
| [Safety hook/test strict mypy](reports/r3-residuals-a1/mypy-safety-exact-command.json) | `Success: no issues found in 2 source files`; exact hook lines extracted into owned copy and full new test copied. Full legacy conftest import-graph check stopped; weakened skip-import check had ten errors and is not acceptance |
| [Scoped collection](reports/r3-residuals-a1/residual-collection-command.json) / [deferred nodes](reports/r3-residuals-a1/not-run.json) | 536 collected, not executed by collection; exact deferred node inventory retained |

Core findings: the historical record also lacked required TF32 (test corrected to prove refusal, plus isolated legacy-ID boundary); two cancellation doubles patched the wrong module (bound to `__name__`); smoke's direct import violated chokepoint (shared driver and real native read tests added). The unchanged original A3 positive initially hit `candidate_deadline_exceeded`, then its focused run passed; host slowness is observed, exact cause **unverified**, no deadline relaxed. One guessed precision node caused a collection error; exact collected name fixed.

PM interruption: `affected-corrected` exceeded the runner's 1200-second limit and has no pytest summary; its test result is **unknown**. An attempted CIM query was denied. psutil exact task-basetemp scan found no survivor. The timer-free `affected-store` recorded 39 passes and one skip before an explicit stop; its first pipeline test eventually passed, so no deadlock/native crash is claimed. The group remains non-acceptance evidence; remaining broad cases were not replayed. Parent-failure branches were checked by the final focused selection. Mypy import-graph traversal was also stopped with its known child tree; exact hook/test strict check passed separately. No access violation was observed in this task; PM's other-run crash is reported evidence, not a reproduction here.

#### Self-review / handoff

Self-review covered configuration completeness/strict missing fields; every connection/error/lifecycle sibling; persisted budget identity; authorization byte attribution/no aliasing; cancellation success/error/terminal/interrupt and genuine owner loss; owner lease/drain race; safe constructors, bytes, nesting, aliases/cycles, duplicates/merge overrides; closed inventory/unsafe capability siblings; process safety; docs, literal classes, scoped tests/mutants, historical pins and PM/Git boundaries. No additional runtime defect found in the changed lines. Fresh cross-family pre-mortem/reviews were not performed by this implementer; existing Claude F1/N1/MX2 and Gemini drift findings supplied the attack cases, and PM owns independent review routing.

- **not_run:** the exact **16 native-root editor-process and eight native precision nodes** in [not-run.json](reports/r3-residuals-a1/not-run.json): explicitly forbidden here; PM runs canonical-root freeze. Also listed there: **174** uncompleted broad-selection nodes (one observed skip included), with reasons. Full suite/CI, Linux native, GPU/model/provider/network/quality/performance and stale evidence regeneration are not authorized/available. Old unchanged mutants/probes were not replayed; all eight new mutants ran.
- **Current status:** four residuals plus timer guard implemented; scoped CPU/static checks PASS, **READY FOR PM REVIEW**. Integration release acceptance remains pending PM reviews, canonical-root deferred nodes and live qualification.
- **What was already done:** source/test/profile/docs delta, attributed pin, exact historic fixture, owner regression, bounded safe YAML/inventory, fail-closed timer startup, focused checks and eight killed copied mutants.
- **What the next agent must do:** PM independently reviews this diff, stages/commits locally, runs the 24 deferred nodes on canonical root at freeze, and requalifies source/profile-bound runtime evidence. Preserve the unrelated operator-catalog JSON-depth residual; this task supplies no live acceptance.
- **What must not be repeated:** unknown/partial outputs as passes, timer-based faulthandler, full worktree suite, unchanged broad sweeps/mutants, guard doubles as native evidence, arbitrary byte/profile pin updates, historical evidence rewrites, PM-file or Git metadata writes.

Cleanup: [receipt](reports/r3-residuals-a1/cleanup.json) confirms the owned scratch is removed, reclaiming **at least 240,711,010 bytes** across 2,522 counted files; generated credential directories were not inspected or included in that lower bound. CPython 3.12.10 `shutil.py:605-645` / `os.py:387-388` treat symlinks/junctions as unlink-only entries; none were traversed. Only small reports/reproduction scripts remain under `tasks/reports/r3-residuals-a1/`. [Final exact-task process scan](reports/r3-residuals-a1/process-all.json) is empty; all owned tool sessions completed, no detached server/worker was started or left running. Read-only Git checks: branch `r3-integration-20261008`, HEAD `6a246ac`, `git diff --check` clean; no Git metadata or PM-owned-file writes.
