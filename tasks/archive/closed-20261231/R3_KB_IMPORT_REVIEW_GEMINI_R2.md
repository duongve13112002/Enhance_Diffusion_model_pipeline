> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Re-Review: R3-KB-IMPORT Fix Round 1

**Review Subject:** R3-KB-IMPORT Fix Round 1 (`commit 4db8894c` on base `b46ecc6a`)  
**Review Type:** Single-pass Delta Re-Review (decision 112 step 4)  
**Input Documents:** [notes/delta.diff](notes/delta.diff), [notes/R3_KB_IMPORT_TASK.md](notes/R3_KB_IMPORT_TASK.md), [tasks/R3_KB_IMPORT_REVIEW.md](tasks/R3_KB_IMPORT_REVIEW.md), [tasks/R3_KB_IMPORT_REVIEW_GEMINI.md](tasks/R3_KB_IMPORT_REVIEW_GEMINI.md)  
**Execution Mode:** Pure Source Inspection & Static Reasoning (no code execution)

---

## 1. Status of First-Round Findings

| Finding ID | Origin | Sev | Description | Status | Evidence Summary |
|---|---|---|---|---|---|
| **F1** | Sonnet | P2 | Curator bundle freeze route (`create_bundle`) ignored `rights_class_uses` | **FIXED** | In [`reference_bundles.py:213,247,388-410`](src/image_correction/reference_bundles.py#L213), [`build_frozen_reference_bundle`](src/image_correction/reference_bundles.py#L207) requires `rights_class_uses`. Candidates must permit `LOCAL_VLM` to be selected. Projections filter `EDITOR_REFERENCE`, `CLOUD_EDITOR_REFERENCE`, and `CLOUD_VLM`. In [`knowledge_production.py:950-963`](src/image_correction/knowledge_production.py#L950-L963), [`freeze_bundle`](src/image_correction/knowledge_production.py#L914) checks `license_class_permits(..., LOCAL_VLM, ...)` on curator selections and raises 422 `bundle_selection_rights_class` with the exact count if any record lacks the grant. Verified in [`test_reference_bundles.py:1685-1745`](tests/unit/test_reference_bundles.py#L1685-L1745) and [`test_knowledge_curator_review.py:1086-1169`](tests/unit/test_knowledge_curator_review.py#L1086-L1169). |
| **F2 / F-01** | Sonnet / Gemini | P3 / P1 | `canonical_json_v1` newline escape token corruption (`\n<word>` -> `n<word>`) active in committed R3 experiment profiles | **FIXED** | 1. In [`knowledge_index.py:563-566`](src/image_correction/knowledge_index.py#L563-L566), `_join_assertion` dumps the concept with `exclude={"description"}`, removing the description from the evidence document and ensuring legacy and non-v3 index bytes are identical with or without a description.<br>2. In [`configs/evaluation/r3-gen-8gb.example.yaml:1614`](configs/evaluation/r3-gen-8gb.example.yaml#L1614) and [`r3-gen-8gb-correction.example.yaml:1614`](configs/evaluation/r3-gen-8gb-correction.example.yaml#L1614), both profiles were updated to `text_projection: semantic_text_v3`, which normalizes whitespace without escapes via `_clean()`.<br>3. Verified by [`test_v3_folds_the_words_of_a_description_second_line`](tests/unit/test_knowledge_infor_import.py#L819-L830) (6 multi-line queries match) and [`test_only_semantic_text_v3_indexes_the_description`](tests/unit/test_knowledge_infor_import.py#L749-L762). |
| **F3** | Sonnet | P3 | Source-evidence class check in `_join_assertion` was untested | **FIXED** | Added [`test_source_evidence_whose_class_denies_text_index_is_refused`](tests/unit/test_knowledge_infor_import.py#L686-L738), constructing a graph where an indexed assertion's source document points to a `lab_only` asset whose class lacks `text_index`. Asserts `KnowledgeIndexError("source evidence is not permitted")`, along with a permitted positive control. |
| **F4** | Sonnet | P3 | `max_description_characters` bound allowed up to 8192, but `semantic_text_v3` caps at 8192 including labels and frames, risking total build failure | **FIXED** | In [`knowledge_text_projection.py:131-145`](src/image_correction/knowledge_text_projection.py#L131-L145), [`max_v3_description_characters(1024)`](src/image_correction/knowledge_text_projection.py#L131) computes the remaining capacity: $8192 - 2 \times 1024 - 13 - 9 - 2 = 6120$. In [`knowledge_curator_import.py:258-273`](src/image_correction/knowledge_curator_import.py#L258-L273), [`InforImportRule.validate_description_bound`](src/image_correction/knowledge_curator_import.py#L258) rejects values $> 6120$ at load time. Pinned in [`test_the_largest_allowed_description_fits_semantic_text_v3_beside_two_longest_labels`](tests/unit/test_knowledge_infor_import.py#L934-L945) (6120 fits exactly 8192 characters; 6121 fails with `TextProjectionError`). Refusal tested at 6121 and 8192. |
| **F5** | Sonnet | P3 | `skipped_rights_class` was counted during indexing but never surfaced in API or status | **FIXED** | Added `skipped_rights_class: StrictInt = Field(alias="skippedRightsClass", ge=0)` to [`IndexStatus`](src/image_correction/knowledge_api.py#L75-L81). Stored in `_PersistedSnapshot` (required field) and `_ProductionState` (default 0 for backward compatibility). Surfaced in `GET /index/status`. Verified in [`test_knowledge_api.py:974-983`](tests/unit/test_knowledge_api.py#L974-L983) and [`test_knowledge_curator_review.py:1109-1152`](tests/unit/test_knowledge_curator_review.py#L1109-L1152) across restart. |
| **F6** | Sonnet | P3 | Extreme BM25 weights (`1e308`, `1e-300`) passed validation and silently degraded ranking | **FIXED** | In [`knowledge_text_projection.py:292-316`](src/image_correction/knowledge_text_projection.py#L292-L316), bounded `MIN_LEXICAL_COLUMN_WEIGHT = 0.01` and `MAX_LEXICAL_COLUMN_WEIGHT = 100.0`. [`validate_lexical_column_weights`](src/image_correction/knowledge_text_projection.py#L296) raises `ValueError` if any weight is outside $[0.01, 100.0]$ or non-finite. Verified in [`test_folded_lexical_retrieval.py:146-176`](tests/unit/test_folded_lexical_retrieval.py#L146-L176) (bounds accepted; `1e308`, `100.001`, `1e-300`, `0.0099` refused). |
| **F7** | Sonnet | P3 | `RightsClassRule` could grant `publish_output` / `train_or_finetune` by omission only; no test pinned committed class permissions | **FIXED** | In [`test_knowledge_infor_import.py:1391-1406`](tests/unit/test_knowledge_infor_import.py#L1391-L1406), `test_committed_example_declares_the_user_class_without_cloud_or_commerce` pins that the committed rule grants exactly `INDEX_TEXT` and `USE_AS_EDITOR_INPUT`, explicitly asserting `SEND_TO_CLOUD`, `PUBLISH_OUTPUT`, and `TRAIN_OR_FINETUNE` are absent. In [`test_rights_classes.py:1772-1790`](tests/unit/test_rights_classes.py#L1772-L1790), `test_committed_experiment_map_honours_no_publish_training_or_cloud_editor_use` tests both evaluation profiles, proving permitted uses equal `{TEXT_INDEX, EDITOR_REFERENCE, LOCAL_VLM, CLOUD_VLM}` and exclude `PUBLISH_OUTPUT`, `TRAIN_OR_FINETUNE`, and `CLOUD_EDITOR_REFERENCE`. |
| **F-02** | Gemini | P2 | Profile consistency test hardcoded `assert index["text_projection"] == "canonical_json_v1"`, blocking migration to `semantic_text_v3` | **FIXED** | In [`test_knowledge_text_projection.py:1017-1033`](tests/unit/test_knowledge_text_projection.py#L1017-L1033), `test_every_committed_profile_with_a_knowledge_index_names_the_projection` asserts: `expected = "semantic_text_v3" if index.get("rights_class_uses") else "canonical_json_v1"`; `assert index["text_projection"] == expected`. Requires $\ge 15$ for `canonical_json_v1` and $\ge 2$ for `semantic_text_v3`. Any unknown or mismatched projection id fails. Profile test in [`test_r3_gen_8gb_profile.py:174-183`](tests/unit/test_r3_gen_8gb_profile.py#L174-L183) also updated. |
| **F-03** | Gemini | P3 | `source_locator` directory names leaked into index search tokens under `canonical_json_v1` | **FIXED** | Evaluation profiles switched to `semantic_text_v3`, which projects only labels, description, allowed predicates, and known gate facets. In [`test_knowledge_infor_import.py:833-843`](tests/unit/test_knowledge_infor_import.py#L833-L843), `test_v3_keeps_folder_and_locator_names_out_of_search_tokens` asserts zero lexical hits for `["infor", "urn", "folder", "sha256", "pending", "unreviewed"]`. The residual under `canonical_json_v1` is pinned by [`test_canonical_projection_still_indexes_the_import_provenance`](tests/unit/test_knowledge_infor_import.py#L845-L849) and documented. |

---

## 2. Regression & Invariant Analysis on Changed Lines

### 2.1 Rights Class Enforcement, Use Consulting & Skip Counting on All Reference Paths
- **Curator Bundle Freeze Route:**
  - In [`ConcreteKnowledgeProductionService.freeze_bundle`](src/image_correction/knowledge_production.py#L914), `class_denied = sum(not license_class_permits(item.rights_policy.license_id, RightsClassUse.LOCAL_VLM, class_uses) for item in candidates)`. If `class_denied > 0`, it raises 422 `bundle_selection_rights_class` with the counted integer in the message ([`knowledge_production.py:950-963`](src/image_correction/knowledge_production.py#L950-L963)).
  - In [`build_frozen_reference_bundle`](src/image_correction/reference_bundles.py#L207), candidates lacking `LOCAL_VLM` are filtered from `accepted_groups` ([`reference_bundles.py:247`](src/image_correction/reference_bundles.py#L247)). If all candidates for a requirement are filtered, the requirement ID is placed into `bundle.unresolved_requirement_ids` and `bundle.status` becomes `NEEDS_REVIEW`.
  - For projections, `editor_projection` checks `_class_permits(item, RightsClassUse.EDITOR_REFERENCE, uses)`. `cloud_editor_projection` additionally checks `_class_permits(item, RightsClassUse.CLOUD_EDITOR_REFERENCE, uses)` and `_may_enter_cloud`. `cloud_verifier_projection` checks `_class_permits(item, RightsClassUse.CLOUD_VLM, uses)` and `_may_enter_cloud`.
- **Automatic Bundle Route:**
  - In [`knowledge_auto_bundles.py:757-769`](src/image_correction/knowledge_auto_bundles.py#L757-L769), `_gate_candidate` resolves destination VLM use (`LOCAL_VLM` or `CLOUD_VLM`). If `not license_class_permits(...)`, it drops the candidate into `drops.append((pool_rank, _drop(item, "dropped_rights_class", ...)))` and counts skips in the drop table.
  - In [`knowledge_auto_bundles.py:778-780, 900-913`](src/image_correction/knowledge_auto_bundles.py#L778-L780), `editor_class_permits` validates `EDITOR_REFERENCE` (plus `CLOUD_EDITOR_REFERENCE` for cloud destinations).
- **Explicit References Route:**
  - In [`reference_pipeline.py:156-161`](src/image_correction/reference_pipeline.py#L156-L161), explicit references must be a strict subset of `bundle.selected_entries`. Since `bundle.selected_entries` requires `LOCAL_VLM` and editor entries require `EDITOR_REFERENCE`, explicit references inherit the full rights class gate.
- **Text Indexing Route:**
  - In [`knowledge_index.py:442`](src/image_correction/knowledge_index.py#L442), if an asset does not permit `TEXT_INDEX`, `skipped_rights_class` is incremented.
  - In [`knowledge_index.py:595-598`](src/image_correction/knowledge_index.py#L595-L598), source evidence pointing to an asset without `TEXT_INDEX` raises `KnowledgeIndexError`.
  - The skip count is persisted in snapshot manifests and production state, and surfaced in `IndexStatus.skippedRightsClass`.
- **Cloud Egress Isolation:**
  - Imported concepts and assets enforce `SEND_TO_CLOUD: DENIED` at ingress ([`knowledge_curator_import.py:742`](src/image_correction/knowledge_curator_import.py#L742)).
  - Cloud generators and transports enforce independent checks: [`gemini_generator.py:330`](src/image_correction/gemini_generator.py#L330) refuses references without `SEND_TO_CLOUD`, and [`claude_visual_transport.py:66-67`](src/image_correction/claude_visual_transport.py#L66-L67) refuses automatic reference transport.

### 2.2 Invariance of `canonical_json_v1` and `semantic_text_v2` Output Bytes
- In [`knowledge_index.py:563-566`](src/image_correction/knowledge_index.py#L563-L566):
  `subject_payload = subject.payload.concept.model_dump(mode="python", exclude={"description"})`.
- Because the joined evidence document is constructed from `subject_payload` ([`knowledge_index.py:724`](src/image_correction/knowledge_index.py#L724)), the serialized `evidence_document` string and canonical JSON bytes never contain `"description"`.
- Under `text_projection: canonical_json_v1`, `searchable_text = evidence_document` ([`knowledge_index.py:489`](src/image_correction/knowledge_index.py#L489)). Hence, `canonical_json_v1` produces byte-identical results for any record whether `concept.description` is present, `None`, or absent.
- Under `text_projection: semantic_text_v2`, `_semantic_text(..., with_description=False)` is called ([`knowledge_text_projection.py:174`](src/image_correction/knowledge_text_projection.py#L174)). When `with_description=False`, the description branch ([`knowledge_text_projection.py:209-210`](src/image_correction/knowledge_text_projection.py#L209-L210)) is bypassed, leaving lines and seen sets unaffected.
- Tested and verified in [`test_v1_and_v2_bytes_do_not_depend_on_the_description`](tests/unit/test_knowledge_infor_import.py#L773-L816) across both projections.

### 2.3 Profile Pinning & Unknown Projection Rejection
- In [`test_every_committed_profile_with_a_knowledge_index_names_the_projection`](tests/unit/test_knowledge_text_projection.py#L1017):
  Every committed config with a knowledge index is evaluated. Profiles specifying `rights_class_uses` must declare `semantic_text_v3`; all others must declare `canonical_json_v1`. Any other projection id (including arbitrary strings, typoed names, or `semantic_text_v2`) raises an `AssertionError`.
- In [`reference_retrieval.py:119`](src/image_correction/reference_retrieval.py#L119), `HybridRetrievalSettings.text_projection` is typed as `TextProjection = Literal["canonical_json_v1", "semantic_text_v2", "semantic_text_v3"]`. Loading an unknown projection id fails Pydantic schema validation with `ValidationError`.

### 2.4 Description Limit & BM25 Weight Bounds Validated at Load Time
- **Description Limit:**
  [`InforImportRule.validate_description_bound`](src/image_correction/knowledge_curator_import.py#L258) is a Pydantic `@field_validator("max_description_characters")`. When loading a curator import profile via [`CuratorImportProfile.model_validate`](src/image_correction/knowledge_curator_import.py#L276), any value $> 6120$ (`max_v3_description_characters(1024)`) raises a `ValueError`.
- **BM25 Weights:**
  [`HybridRetrievalSettings`](src/image_correction/reference_retrieval.py#L107) executes [`validate_settings`](src/image_correction/reference_retrieval.py#L150) as an `@model_validator(mode="after")`. It calls [`validate_lexical_column_weights`](src/image_correction/knowledge_text_projection.py#L296), which validates that all column weights are finite and satisfy $0.01 \le w \le 100.0$. Profile loading fails immediately on out-of-range weights.

---

## 3. Findings in Changed Lines

No new defects or regressions (P0–P3) were found in the delta between `b46ecc6a` and `4db8894c`.

---

## 4. Final Verdict

READY
