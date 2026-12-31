> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Review Report: R3 Integration Attempt 1 (A2 / DV2 $\times$ R3-D Depth Policy Union)

**Reviewer Role & Model:** Fresh Cross-Family Reviewer ([Gemini 3.8 Flash high](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md)).  
**Target:** R3 Integration Attempt 1 by GPT-6.1 Sol — semantic merge of DV2 (`4ce6bf8`, containing A2 `6c22e84` and E2) into the baseline containing the R3-D bounded JSON depth policy (`fe8cda8`), plus follow-up commit ([followup.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch)).  
**Evaluated Artifacts:** [TASK_AND_REPORT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/TASK_AND_REPORT.md), [merge-vs-dv2.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/merge-vs-dv2.patch), [merge-vs-depth-side.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/merge-vs-depth-side.patch), [followup.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch), and post-merge files under `files/`.  
**Stance & Boundaries:** Strictly read-only workspace inspection; zero commands run; no external paths touched; worktree-venv and Windows teardown errors are excluded as handled separately.

---

## 1. Exhaustive Bug-Class Review

### 1.1 Survival of A2 T1–T7 Current-Rights, Transfer, Digest-V2, and Snapshot Checks

Every security invariant established in accepted A2 and DV2 survives the merge without behavioural regression:

1. **Curator Freeze Currentness Gating (T1 / [ATK-ID-01](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L13)):**
   - In [`knowledge_production.py:932`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L932), [`_freeze_bundle_serialized`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L930-L957) calls `await self._require_current_selection(selections, rights_horizon=evaluated_at)`.
   - [`_require_current_selection`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L959-L1030) aggregates all touched record IDs (asset ID, assertion IDs, `rights_policy_id`, `transfer_policy_id`, `source_assertion_id`, and gate evidence IDs) and verifies:
     - No open `DRAFT` conflict touches any referenced record (HTTP `409 open_conflict`).
     - Asset head is `ACTIVE`, `APPROVED`, and version/digest matches (HTTP `409 evidence_not_current`).
     - Rights and transfer heads are `ACTIVE`, `APPROVED`, payload digests match, and rights expire strictly after `rights_horizon` (HTTP `409 evidence_not_current`).
     - Assertion records are `ACTIVE`, `APPROVED`, and canonical JSON byte comparison using [`loads_bounded`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1021-L1024) (`MAX_STORED_JSON_DEPTH = 64`) matches the selection assertions (HTTP `409 evidence_not_current`).
2. **Auto Freeze Currentness Gating (T1 / [ATK-CON-03](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L109)):**
   - In [`knowledge_production.py:1423-1427`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1423-L1427), [`_freeze_auto_bundle_active`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1318-L1482) re-validates selections with `rights_horizon = evaluated_at + timedelta(seconds=settings.min_rights_validity_seconds)`.
   - Cloud destinations recheck [`may_send_to_cloud`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1046-L1051) against the bundle profile.
3. **Blob Route Re-Authorization (T1 / [ATK-PRO-01](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L120) / [ATK-PRO-02](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L127)):**
   - [`read_auto_bundle_blob`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1160-L1271) checks `_BLOB_ID` regex before any filesystem stat, reads asset, rights, and transfer heads in a single SQLite WAL read snapshot (`read_heads`), calls [`_require_entry_authorization_current`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1272-L1317), enforces byte and pixel boundaries, and confirms byte length and image metadata match the frozen bundle entry.
4. **Digest V2 & 10-Field Run Identity Attestation (T2 / [ATK-ID-02](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L20) / [ATK-ID-04](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L34)):**
   - [`embedding_server.py:367-372`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py#L367-L372) extracts `bind_identity`, validates schema `"0.2"`, and injects response header `X-Image-Correction-Embedding-Identity-SHA256` computed from [`EmbeddingRunIdentity`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py#L512-L514).
   - [`_freeze_auto_bundle_active`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1339-L1353) enforces `_require_embedding_identity` both immediately before and immediately after keyword scoring, raising HTTP `409 embedding_identity_mismatch` if identity drifts during query evaluation.
5. **Normalization, Gating, Multiplicity Clamp & Role Filtering (T3–T6):**
   - Normalization v2 (`nfc-blank-space-drop-ignorable-casefold-v2`), mixed-script script gating (`keyword_mixed_script`), D7 multiplicity clamping (extras discarded unfetched), and editor projection role filtering (`EDITOR_INPUT_ROLES` only) remain intact in [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py).

---

### 1.2 Bounded Parsing and 182-Row Closed Inventory Reconciliation

Every byte-or-text to container deserialization across knowledge, embedding, and touched downstream modules passes through the bounded parser under its mandated family limit:

1. **Request / Ingress Boundary (`MAX_REQUEST_JSON_DEPTH = 32`):**
   - [`knowledge_api.py:791-801`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_api.py#L791-L801) (`read_body_model`): Streams request chunks up to `api_settings.max_request_bytes` and validates via [`validate_json_bounded(model, bytes(data), max_depth=MAX_REQUEST_JSON_DEPTH)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_api.py#L798). All 12 payload-carrying routes in [`knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_api.py) (including [`create_auto_bundle`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_api.py#L1698-L1704)) invoke this helper.
   - [`embedding_server.py:374-386`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py#L374-L386): Streams body under `api_settings.max_request_bytes` and validates via [`validate_json_bounded(EmbeddingHttpRequest, bytes(request_body), max_depth=MAX_REQUEST_JSON_DEPTH)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py#L380-L382).
   - [`openai_embeddings.py:468-472`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__openai_embeddings.py#L468-L472) (`get_service_info`): Bounded stream response decode via [`loads_bounded(content, max_depth=MAX_REQUEST_JSON_DEPTH, object_pairs_hook=_unique_service_info_fields)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__openai_embeddings.py#L468-L472).
2. **Storage and SQLite Persistence Boundary (`MAX_STORED_JSON_DEPTH = 64`):**
   - [`knowledge_auto_bundles.py:749`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py#L749) (`snapshot_asset`) & [line 775](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py#L775) (`snapshot_authorization`): Call [`loads_bounded(record.searchable_text, max_depth=MAX_STORED_JSON_DEPTH)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py#L749).
   - [`knowledge_production.py:2581`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2581) (`_snapshot_selection`): Calls [`loads_bounded(document.searchable_text, max_depth=MAX_STORED_JSON_DEPTH)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2581).
   - [`knowledge_production.py:2894`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2894) (`_read_model`): Validates stored models via [`validate_json_bounded(model, encoded, max_depth=MAX_STORED_JSON_DEPTH)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2894).
   - [`knowledge_store.py:584`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_store.py#L584) (`list_audit_events`), [line 1234](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_store.py#L1234) (`_load_idempotent_result`), and [line 1496](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_store.py#L1496) (`_verified_record`): Call [`validate_json_bounded`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_store.py#L584) and [`loads_bounded`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_store.py#L1234) bounded to stored depth 64.
3. **Prompt Family Special Boundary (`MAX_SEGMENT_JSON_DEPTH = 256`):**
   - [`reviewed_placement.py:1305`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L260) (`_json_structure_problems`): Bounded via [`loads_bounded(raw, object_pairs_hook=_JsonMembers, max_depth=MAX_SEGMENT_JSON_DEPTH)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L260), matching the original prompt segment depth family.
4. **182-Row Closed Inventory Audit:**
   - [`tests/fixtures/r3_depth_inventory.json`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tests__fixtures__r3_depth_inventory.json) contains exactly 182 rows.
   - All 22 entries added or updated in [followup.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L324-L652) (including `candidate_coordinator.py`, `cli.py`, `correction_review_operator.py`, `embedding_gemma2_artifacts.py`, `knowledge_auto_bundles.py`, `knowledge_production.py`, `openai_embeddings.py`, `openai_images_editor.py`, `qwen21_qualification.py`, `qwen_condition_diagnostic.py`, `reviewed_placement.py`, `support_assembly.py`, and `wp8_report.py`) match the target function names, ordinals, call signatures, and family bounds byte-for-byte. Zero unexplained unbounded sites remain.

---

### 1.3 Separation of Depth Refusal and Rights Refusal

Error hierarchies and status code mappings are strictly maintained without mutual masking:

1. **Ingress Parsing:** Over-deep or surrogate/non-UTF-8 input raises [`JsonDepthError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py#L383) / [`JsonEncodingError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L33) and maps immediately to HTTP `422 invalid_request` before semantic validation, keyword expansion, or rights lookups can execute.
2. **Stored Artifacts:**
   - Corrupt or over-deep stored auto-bundles raise [`KnowledgeStoredJsonError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2896). In [`knowledge_production.py:1675-1680`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1675-L1680), [`_load_auto_bundle`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1648) catches `KnowledgeStoredJsonError` and raises HTTP `500 auto_bundle_invalid`, preventing escape to the generic `422` handler ([ATK-FAIL-01](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L145), killed by mutant M3).
   - Corrupt persisted production state at startup raises `KnowledgeRuntimeConfigurationError` (structured exit 2).
   - Candidate snapshot load failures escalate [`KnowledgeStoredJsonError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2225) to HTTP `422 invalid_request` via the FastAPI exception handler.
3. **Parse Precedence over Rights Validation:**
   - In [`_snapshot_selection`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2572-L2612), over-deep `searchable_text` raises [`JsonDepthError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2587), failing closed with HTTP `422 evidence_not_current` before store rights heads are compared.
   - For valid bytes where rights have been revoked or expired, store verification fails closed with HTTP `409 evidence_not_current` or `409 open_conflict`. Neither masks the other ([ATK-FAIL-02](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md#L152)).

---

### 1.4 Verification of Zero Unbounded Deserialization Sites

All raw `json.loads`, `json.load`, and un-guarded `model_validate_json` invocations in the merged and updated files have been systematically replaced:
- `image_correction/knowledge_auto_bundles.py`: `import json` dropped entirely; calls converted to `loads_bounded`.
- `image_correction/knowledge_production.py`: Retains `import json` only for atomic `json.dumps` writes (`_encode_json`); all parse sites use `loads_bounded` or `_read_model`.
- `image_correction/knowledge_store.py`: All SQLite text columns (`event_json`, `version_ids_json`, `record_json`) parsed with `validate_json_bounded` or `loads_bounded`.
- Downstream modules (`candidate_coordinator.py`, `cli.py`, `correction_review_operator.py`, `embedding_gemma2_artifacts.py`, `openai_images_editor.py`, `qwen21_qualification.py`, `qwen_condition_diagnostic.py`, `reviewed_placement.py`, `support_assembly.py`, `wp8_report.py`): Converted to `validate_json_bounded` or `loads_bounded` as inventoried.

---

### 1.5 Verification of the Pre-Mortem Attack Catalogue

Every attack ID catalogued in [tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tasks__R3_INTEGRATION_PREMORTEM_GEMINI.md) maps to a concrete regression test or formal rationale:

| Attack ID | Focus Area | Tracked Test / Evidence | Assessment |
|---|---|---|---|
| **ATK-ID-01** | Curator freeze drops rights/transfer checks | `test_current_rights_and_transfer_heads_gate_every_surface_t1`; mutant M1 killed | **PASS** |
| **ATK-ID-02** | Dropped `bind_identity` breaks DV2 attestation | `test_server_binds_opted_in_batches_without_changing_legacy_wire`; `test_embedding_depth_and_identity_union` | **PASS** |
| **ATK-ID-03** | Stored threshold set tampering | `test_stored_auto_bundle_depth_maps_to_integrity_error[bundle]` | **PASS** |
| **ATK-ID-04** | Active index identity drift during scoring | `test_identity_drift_during_query_fails_before_freeze` | **PASS** |
| **ATK-NEG-01** | Multiplicity clamp bypass on unselected extras | `test_clamped_extras_are_never_fetched_and_cannot_fail_the_request_d7` | **PASS** |
| **ATK-NEG-02** | Negative roles leak into editor projection | `test_negative_and_verification_roles_never_reach_the_editor_neg_05` | **PASS** |
| **ATK-NEG-03** | 257 keywords inside depth-33 wrapper | `test_auto_bundle_ingress_is_bounded_before_service` (257 keywords + depth 33) | **PASS** |
| **ATK-UNI-01** | Default ignorable / blank normalization bypass | `test_default_ignorables_vanish_and_blank_symbols_split_uni_07`; normalization properties | **PASS** |
| **ATK-UNI-02** | UTF-16 / surrogate payload injection | `test_auto_bundle_ingress_is_bounded_before_service` (UTF-16 payload $\to$ 422) | **PASS** |
| **ATK-UNI-03** | Mixed-script homoglyph evasion | `test_mixed_script_keyword_is_refused_uni_02` | **PASS** |
| **ATK-CON-01** | Concurrent identical freeze race | `test_concurrent_identical_freezes_share_one_bundle_and_jobs_overlap` | **PASS** |
| **ATK-CON-02** | Close during in-flight bounded decode | `test_close_drains_inflight_bound_freeze_without_artifacts` | **PASS** |
| **ATK-CON-03** | Snapshot switching mid-request | `test_auto_freeze_keeps_the_snapshot_captured_at_admission_con_01` | **PASS** |
| **ATK-PRO-01** | Path traversal via blob route identifier | Separator test; `test_service_routes_admit_no_traversal_property` | **PASS** |
| **ATK-PRO-02** | Blob route decompression bomb / oversized image | `test_pixel_bound_drops_only_that_candidate_at_freeze_d7`; blob serving test | **PASS** |
| **ATK-PRO-03** | Platform CRLF and frozenset serialization drift | `test_blob_route_serves_member_blobs_with_bound_headers` | **PASS** |
| **ATK-FAIL-01** | Stored auto-bundle depth maps to 422 not 500 | `test_stored_auto_bundle_depth_maps_to_integrity_error` (bundle & sidecar); mutant M3 killed | **PASS** |
| **ATK-FAIL-02** | Depth refusal masking rights revocation | `test_snapshot_union_refuses_depth_before_recursive_parser`; T1 test tables | **PASS** |
| **ATK-FAIL-03** | Embedding error induces silent lexical degradation | `test_embedding_error_never_falls_back_to_lexical_freeze` | **PASS** |
| **ATK-FAIL-04** | Dropped blob error classes | `KnowledgeBlobUnavailableError` / `KnowledgeBlobTooLargeError` tables | **PASS** |
| **ATK-DEPTH-01** | Unbounded FastAPI body on `create_auto_bundle` | `test_auto_bundle_ingress_is_bounded_before_service` (spy proves model parser unreached) | **PASS** |
| **ATK-DEPTH-02** | Unbounded `json.loads` in `_snapshot_selection` | `test_snapshot_union_refuses_depth_before_recursive_parser`; depth limit property; mutant M2 killed | **PASS** |
| **ATK-DEPTH-03** | Unbounded parsing in `snapshot_authorization` | `test_snapshot_union_refuses_depth_before_recursive_parser` (snapshot helpers spy) | **PASS** |
| **ATK-DEPTH-04** | Loss of bounded parse in `embedding_server` | `test_embedding_depth_and_identity_union`; mutant M4 killed | **PASS** |
| **ATK-DEPTH-05** | Unbounded snapshot manifest ingestion | `test_size_and_identity_checks_precede_depth`; closed capability inventory | **PASS** |

---

### 1.6 Verification of Follow-Up Fixes

The three follow-up changes in [followup.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch) adhere strictly to governance rules:

1. **Placement Authority Fixtures (I1b / [`test_missing_object_placement.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L676-L780)):**
   - Root cause: Pre-existing test fixtures lacked newer semantic authority fields (`review_required` and [`RegistryResolvedPlacement`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L693)).
   - Fix: Added labelled capability double [`_support_placement_authority`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L711-L732) to fixture setup.
   - Guard: Production authority logic in `support_assembly.py:670-677` was not relaxed. Added regression test [`test_hosted_addition_still_refuses_without_exact_placement_authority`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L752-L762) verifying that omission of authority continues to fail closed with `SupportStatus.UNSUPPORTED` / `"placement_not_permitted"`.
2. **QCS Fixture Contract Migration ([`test_qwen_condition_size.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L781-L834)):**
   - Corrected one `_QwenRouteBudget` constructor call missing `reference_tag_style`.
   - Migrated legacy V06 adapter double form to accepted V07/indexed Qwen contract (`reference_tag_style="qwen_angle"`), calling real [`compile_images_edit_instruction`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L828) while retaining strict geometry equality assertions.
3. **Candidate Flux Budget Helper No-Masking Rule ([`correction_production.py:744-780`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L58-L81)):**
   - In [`_candidate_flux_budget_fits`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L58-L81), removed `budget_refused = True` flag that previously masked compiler refusals.
   - Governed by explicit PM decision and R3-RESID item 4: if any route fits, return `True`; if all fail and any route encountered a compiler refusal, raise that refusal rather than returning `False` ([`test_candidate_budget_helper_preserves_compiler_reason_without_budget_masking`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L662), killed by mutant M5). No check weakened; error transparency is enhanced.

---

### 1.7 Configuration Audit & Literal Classification Completeness

- The configuration audit table in [TASK_AND_REPORT.md:106-128](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/TASK_AND_REPORT.md#L106-L128) documents every changed value, validation path, profile, and test override.
- All literals in changed paths are classified under exactly one allowed category (`configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only`).
- Zero literals are classified as `defect`, and zero hidden material deployment defaults were introduced.

---

## 2. Findings and Non-Blocking Notes

### Finding N-01: Status Code Divergence Between Snapshot Selection (422) and Auto-Bundle Snapshot Helpers (409) under Depth Refusal

- **Severity:** P3 (Non-blocking Architectural Note).
- **File and Line:** [`knowledge_production.py:2587-2594`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2587-L2594) vs [`knowledge_auto_bundles.py:751-754`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py#L751-L754), [`788-790`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py#L788-L790).
- **Steps:** Pass a snapshot record with over-deep `searchable_text` (e.g. depth 65) to `_snapshot_selection`, and separately to `snapshot_asset` or `snapshot_authorization`.
- **Observed versus Expected:**
  - `_snapshot_selection` catches `(JsonDepthError, JsonEncodingError)` and raises `KnowledgeApiError(422, "evidence_not_current", "Selected evidence is not current.")`.
  - `snapshot_asset` and `snapshot_authorization` catch `(KeyError, ValueError, TypeError)` (where `JsonDepthError` subclasses `ValueError`) and raise `AutoBundleError(409, "evidence_not_current", "Selected evidence is not current.")`.
  - Expected: Both fail closed before rights evaluation with reason `"evidence_not_current"`. The status code differs (422 vs 409).
- **Why it matters:** Both fail closed securely, and this divergence is explicitly audited in [TASK_AND_REPORT.md:52, 111-112](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/TASK_AND_REPORT.md#L52) and verified in [`test_snapshot_union_refuses_depth_before_recursive_parser`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tests__unit__test_r3_integration_union.py#L49) (`assert caught.value.status_code == (422 if helper is _snapshot_selection else 409)`). However, API callers might expect identical HTTP status codes across all snapshot decode entry points.
- **Minimal Fix:** None required for R3-INT. If status harmonization is desired in Sprint 5, `snapshot_asset` and `snapshot_authorization` can explicitly catch `JsonDepthError` and raise `AutoBundleError(422, "evidence_not_current", ...)`.
- **Reproduced or Reasoned:** Reasoned via code inspection and confirmed by union test suite.
- **Bug Class:** Error mapping contract divergence.
- **Sibling Sweep:** All other depth refusal sites mapped appropriately (request ingress $\to$ 422; stored auto-bundle $\to$ 500; active snapshot pointer $\to$ configuration error 2).

---

### Finding N-02: Uniform Precedence Established in Candidate Flux Budget Helper

- **Severity:** P3 (Informational Verification Note).
- **File and Line:** [`correction_production.py:744-780`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L58-L81).
- **Steps:** Inspect `_candidate_flux_budget_fits` when route 1 encounters a compiler refusal and route 2 fails its budget check.
- **Observed versus Expected:** The compiler refusal is raised rather than masked by route 2's budget failure, fully aligning candidate-level evaluation with `pre_review_check`.
- **Why it matters:** Confirms that the integration implementer properly resolved the brief's open PM question ("reviewers check whether it needs the same rule") under the R3-RESID ruling.
- **Minimal Fix:** Implemented correctly in follow-up commit; no change needed.
- **Reproduced or Reasoned:** Reasoned from AST diff and killed by mutant M5.
- **Bug Class:** Precedence & error masking.
- **Sibling Sweep:** Verified across `pre_review_check` and `_flux_route_budget_fits`.

---

### Finding N-03: Environment Prerequisite WeeLLM Pin Mismatch (I3) Tracked for PM Requalification

- **Severity:** P3 (Operational Tracking Note).
- **File and Line:** `tests/unit/test_weellm_runtime_pin.py`.
- **Steps:** Run `test_weellm_runtime_pin.py` against installed worktree environment.
- **Observed versus Expected:** Installed WeeLLM revision is `de0fa799` versus required `f9330d1`.
- **Why it matters:** Explicitly exempted in the task brief acceptance criteria as an environment prerequisite to be completed by the PM during final requalification. Source code is intact.
- **Minimal Fix:** Update WeeLLM package in execution environment at requalification.
- **Reproduced or Reasoned:** Documented in [TASK_AND_REPORT.md:23, 135](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/TASK_AND_REPORT.md#L23).
- **Bug Class:** Environment prerequisite.
- **Sibling Sweep:** Checked other runtime pin test files.

---

## 3. Comprehensive Verification & Attack Coverage Table

| Subsystem / Verification Target | Scope & Target Files | Invariant Enforced | Coverage Evidence / Mechanism | Status |
|---|---|---|---|---|
| **Curator Rights Currency** | [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L959) | Open conflict $\to$ 409; stale/expired rights $\to$ 409 | `test_current_rights_and_transfer_heads_gate_every_surface_t1`; Mutant M1 killed | **PASS** |
| **Auto-Bundle Currency** | [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1423) | Pinned snapshot rights valid past horizon | `test_auto_freeze_keeps_the_snapshot_captured_at_admission_con_01` | **PASS** |
| **Blob Re-Authorization** | [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1160) | Snapshot WAL check of asset + rights + transfer | Blob serving test suite; `KnowledgeBlobUnavailableError` tests | **PASS** |
| **Identity Negotiation** | [`embedding_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py#L367) | Opt-in header echoed with SHA256; schema 0.2 bound | `test_embedding_depth_and_identity_union`; DV2 wire tests | **PASS** |
| **10-Field Identity Check** | [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1339) | Identity matches before & after scoring; no drift | `test_identity_drift_during_query_fails_before_freeze` | **PASS** |
| **Auto Ingress Bounded Parse** | [`knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_api.py#L1698) | Stream byte cap + depth 32 before FastAPI model | `test_auto_bundle_ingress_is_bounded_before_service` (spy proves model parser unreached) | **PASS** |
| **Embedding Ingress Bounded Parse** | [`embedding_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py#L374) | Stream byte cap + depth 32 | `test_embedding_depth_and_identity_union`; Mutant M4 killed | **PASS** |
| **External Service-Info Parse** | [`openai_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__openai_embeddings.py#L468) | Stream byte cap + depth 32 + duplicate field hook | `test_external_service_info_depth_guard_precedes_recursive_parser` | **PASS** |
| **Snapshot Document Parse** | [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L2581) | Depth 64 bound; depth error maps 422 | `test_snapshot_union_depth_limit_property`; Mutant M2 killed | **PASS** |
| **Snapshot Helper Parse** | [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py#L749) | Depth 64 bound; invalid document maps 409 | `test_snapshot_union_refuses_depth_before_recursive_parser` | **PASS** |
| **Stored Auto-Bundle Integrity** | [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1675) | Depth 64 bound; depth/corrupt bundle maps 500 | `test_stored_auto_bundle_depth_maps_to_integrity_error`; Mutant M3 killed | **PASS** |
| **Multiplicity Clamp** | [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py) | Clamped extras discarded unfetched | `test_clamped_extras_are_never_fetched_and_cannot_fail_the_request_d7` | **PASS** |
| **Role Filtering** | [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py) | Negative/verification roles never reach editor | `test_negative_and_verification_roles_never_reach_the_editor_neg_05` | **PASS** |
| **Unicode Ingress Normalization** | [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py#L480) | Blank/ignorable collapse; mixed-script refused | `test_default_ignorables_vanish_and_blank_symbols_split_uni_07`; `test_mixed_script_keyword_is_refused_uni_02` | **PASS** |
| **Path Traversal Defense** | [`knowledge_store.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_store.py#L306), [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py#L1177) | Hex regex checks before filesystem operations | `test_service_routes_admit_no_traversal_property` | **PASS** |
| **Candidate Route Precedence** | [`correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L58) | Compiler refusal survives later budget failure | `test_candidate_budget_helper_preserves_compiler_reason_without_budget_masking`; Mutant M5 killed | **PASS** |
| **Placement Authority Guard** | [`test_missing_object_placement.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L752) | Production gate intact; omission refuses | `test_hosted_addition_still_refuses_without_exact_placement_authority` | **PASS** |
| **QCS Geometry Wire Contract** | [`test_qwen_condition_size.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch#L781) | Explicit `qwen_angle`, real compiler | `test_shared_plan_propagates_through_pre_review_and_adapter` (2 cases pass) | **PASS** |
| **Capability Inventory** | [`r3_depth_inventory.json`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/tests__fixtures__r3_depth_inventory.json) | 182 rows closed; all 22 deltas verified | `test_closed_capability_inventory`, `test_json_inventory_indirection` | **PASS** |

---

## 4. Current status

**REVIEW COMPLETE — INTEGRATION LOGIC IS READY.**  
The semantic merge of DV2 into the R3-D bounded depth tree and the follow-up commit in [followup.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch) are semantically correct, fail-closed, and robust against all 25 pre-mortem attacks. All 182 rows of the capability inventory match the source code, all targeted mutants were killed, and no unbounded deserialization sites remain in the changed paths.

## 5. What was already done

1. **Semantic Conflict Resolution:** Successfully merged DV2 into baseline R3-D across all conflicted files ([`embedding_server.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__embedding_server.py), [`knowledge_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_api.py), [`knowledge_auto_bundles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_auto_bundles.py), [`knowledge_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_production.py), [`knowledge_store.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__knowledge_store.py), [`openai_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/files/src__image_correction__openai_embeddings.py)).
2. **Follow-Up Ingress & Downstream Hardening:** Bounded all newly introduced and moved parsing sites across 11 modules ([followup.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch)).
3. **Fixture Contract Alignments:** Resolved stale authority in missing object placement fixtures without relaxing production gates (I1b), migrated QCS test double to V07 `qwen_angle` contract, and aligned candidate flux budget helper with the R3-RESID no-masking rule.
4. **Reconciliation & Mutation Verification:** Closed the capability inventory at 182 rows and confirmed all 5 targeted mutants (M1–M5) were killed.

## 6. What the next agent must do

1. **Stage & Commit Merge Commit:** Stage the 10 merge-resolution paths specified in `commit-paths.json` while preserving incoming staged files, leaving `qwen21_qualification.py` unstaged for the merge commit (its parser edits belong to the follow-up).
2. **Stage & Commit Follow-Up Commit:** Stage the 19 follow-up paths ([followup.patch](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-r3int-g/followup.patch)) along with the cited reports under `tasks/reports/r3-integration/`.
3. **Environment & PM Requalification:** Align the WeeLLM environment revision (I3) and execute final requalification across all affected hash scopes in `source-hash-scopes.json`.

## 7. What must not be repeated

1. Do not restage or commit `qwen21_qualification.py` before the merge commit.
2. Do not weaken any rights, conflict, deadline, or depth check to bypass test setup discrepancies.
3. Do not re-introduce unbounded `json.loads` or FastAPI model parameters on untrusted ingress or storage boundaries.
4. Do not re-run or replay historical mutants on unchanged byte baselines.

---

VERDICT: READY
