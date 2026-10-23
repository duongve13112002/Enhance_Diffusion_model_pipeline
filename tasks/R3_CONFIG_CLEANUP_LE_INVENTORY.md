# R3-CONFIG-CLEANUP: inventory of the `le=` caps (A0; decisions 315, 457)

Generated from `tests/support/le_cap_inventory.json` (the reviewed source of truth) by `tests/support/le_cap_inventory.py`; `tests/unit/test_le_cap_ratchet.py` fails when this table, the JSON and the scan of `src/image_correction` disagree. Edit the JSON, then regenerate this file; never edit the table by hand.

Total caps: **350** in 59 files. Classes: configurable 52, protocol-bound 235, artifact-bound 56, safety-bound 7.

## Classes and actions (CLAUDE.md section 5, decision 457)

| Class | Meaning | Action |
|---|---|---|
| `configurable` | The cap clamps a user or deployment choice (timeout, retry, call count, concurrency, machine- or model-dependent size, token budget, retrieval limit, topology). | `drop`: A3/A4 remove the source ceiling (a storage bound may remain). `drop-with-setting`: an evidence field that records such a value; dropped or raised in the same change as its setting. |
| `protocol-bound` | Wire, schema, storage, mathematical or provider-documented range; implementation capability. | `keep` with the reason in the row. |
| `artifact-bound` | Property of the pinned model or provider model family, or the SQLite INTEGER storage limit of a ledger column or evidence integer. | `keep`. |
| `safety-bound` | Backstop against hostile or corrupt input (payload bytes, archive and parser bounds, connection counts, PIN policy); decision 457 Q4. | `keep` with the reason. |
| `test-only` | Used only by tests. | `keep`. (None today: every cap is runtime source.) |
| `defect` | Pinned choice that is not shown to be an integrity limit. | `decide`: the PM or user rules in A3/A4; the finish line allows none. |

## Rows

| # | File | Scope | Field | Cap | Other bounds | Class | Action | Reason |
|---|---|---|---|---|---|---|---|---|
| 1 | `audit_plan.py` | `RegionProposal` | `selection_count` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 2 | `auto_reference_evidence.py` | `AutoNegationJudgement` | `calls` | `1` | `ge=0` | protocol-bound | keep | R2 |
| 3 | `automatic_placement.py` | `<module>` | `_Coordinate` | `PLACEMENT_COORDINATE_SCALE` | `ge=0` | protocol-bound | keep | R1 |
| 4 | `automatic_placement.py` | `AutomaticPlacementKind` | `box_count` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 5 | `automatic_placement.py` | `AutomaticPlacementRecord` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 6 | `b3_cluster_smoke.py` | `QualificationSettings` | `seed` | `2147483647` | `ge=0` | protocol-bound | keep | R3 |
| 7 | `b3_cluster_smoke.py` | `EditorProbeSettings` | `seed` | `2147483647` | `ge=0` | protocol-bound | keep | R3 |
| 8 | `b3_cluster_smoke.py` | `LauncherSettings` | `vlm_private_port_base` | `65535` | `ge=1024` | protocol-bound | keep | R4 |
| 9 | `call_limits.py` | `<module>` | `CallLimit` | `CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 10 | `call_limits.py` | `<module>` | `CallLimitOrZero` | `CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 11 | `claude_settings.py` | `ClaudePlannerPrimarySwitch` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 12 | `claude_settings.py` | `ClaudeLedgerSettings` | `escalation_window_seconds` | `2 ** 62` | `ge=1` | artifact-bound | keep | R5 |
| 13 | `claude_settings.py` | `ClaudeEscalationWindow` | `window_jobs` | `CLAUDE_ESCALATION_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 14 | `claude_settings.py` | `ClaudeEscalationWindow` | `failure_threshold` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 15 | `claude_settings.py` | `ClaudeEscalationWindow` | `cooldown_jobs` | `CLAUDE_ESCALATION_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 16 | `claude_settings.py` | `ClaudeEscalationPerRequestSwitch` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 17 | `claude_settings.py` | `ClaudeSettings` | `sampling_temperature` | `1` | `ge=0` | protocol-bound | keep | R8 |
| 18 | `concept_pool_contracts.py` | `PoolConceptWire` | `score` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 19 | `concept_pool_contracts.py` | `PoolSettingsWire` | `t` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 20 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 21 | `concept_selection_schema.py` | `ConceptSelectionRecord` | `max_calls_per_job` | `CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 22 | `config.py` | `ManagedServiceApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 23 | `config.py` | `VisionStageOverrides` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 24 | `config.py` | `VisionStageOverrides` | `sampling_top_p` | `1.0` | `gt=0.0` | protocol-bound | keep | R8 |
| 25 | `config.py` | `VisionStageOverrides` | `sampling_top_k` | `MAX_TOP_K` | `ge=0` | protocol-bound | keep | R9 |
| 26 | `config.py` | `VisionStageOverrides` | `sampling_min_p` | `1.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 27 | `config.py` | `VisionStageOverrides` | `sampling_presence_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 28 | `config.py` | `VisionStageOverrides` | `sampling_frequency_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 29 | `config.py` | `VisionStageOverrides` | `sampling_seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R3 |
| 30 | `config.py` | `VisionServiceSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 31 | `config.py` | `VisionServiceSettings` | `max_json_schema_depth` | `64` | `ge=2` | safety-bound | keep | R10 |
| 32 | `config.py` | `VisionSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 33 | `config.py` | `VisionSettings` | `sampling_top_p` | `1.0` | `gt=0.0` | protocol-bound | keep | R8 |
| 34 | `config.py` | `VisionSettings` | `sampling_top_k` | `MAX_TOP_K` | `ge=0` | protocol-bound | keep | R9 |
| 35 | `config.py` | `VisionSettings` | `sampling_min_p` | `1.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 36 | `config.py` | `VisionSettings` | `sampling_presence_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 37 | `config.py` | `VisionSettings` | `sampling_frequency_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 38 | `config.py` | `VisionSettings` | `sampling_seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R3 |
| 39 | `config.py` | `VisionSettings` | `server_main_gpu` | `INT32_MAX` | `ge=0` | protocol-bound | keep | R11 |
| 40 | `config.py` | `SegmentationSettings` | `instance_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 41 | `config.py` | `SegmentationSettings` | `mask_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 42 | `config.py` | `SegmentationSettings` | `max_queries_per_request` | `SAM_REQUEST_MAX_QUERIES` | `ge=1` | protocol-bound | keep | R12 |
| 43 | `config.py` | `SegmentationSettings` | `worker_max_frame_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R13 |
| 44 | `config.py` | `SegmentationSettings` | `worker_max_response_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R13 |
| 45 | `config.py` | `GeminiEditorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R14 |
| 46 | `config.py` | `GeminiEditorSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 47 | `config.py` | `QwenImageRouteSettings` | `max_prompt_tokens` | `QWEN21_ROPE_POSITION_LIMIT` | `ge=64` | artifact-bound | keep | R14 |
| 48 | `config.py` | `ReferenceGenerationListenerSettings` | `max_reference_images` | `REFERENCE_WIRE_MAX_IMAGES` | `ge=1` | artifact-bound | keep | R14 |
| 49 | `config.py` | `LocalEditorSettings` | `worker_max_frame_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R13 |
| 50 | `config.py` | `GeminiPlannerFallbackSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 51 | `config.py` | `GeminiPlannerFallbackSettings` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 52 | `config.py` | `GeminiPlannerFallbackSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 53 | `config.py` | `RequirementPlannerSettings` | `max_attempts` | `PLANNER_ATTEMPT_PROTOCOL_LIMIT` | `ge=1` | protocol-bound | keep | R15 |
| 54 | `config.py` | `VlmDiagnosticSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 55 | `config.py` | `VlmDiagnosticSettings` | `max_attempts_per_call` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 56 | `config.py` | `VlmDiagnosticSettings` | `max_total_image_bytes` | `GEMINI_INLINE_REQUEST_BYTE_LIMIT` | `ge=1` | protocol-bound | keep | R16 |
| 57 | `config.py` | `VlmDiagnosticSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 58 | `config.py` | `KnowledgeStoreSettings` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 59 | `config.py` | `KnowledgeIndexSettings` | `lexical_weight` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 60 | `config.py` | `KnowledgeIndexSettings` | `dense_weight` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 61 | `config.py` | `KnowledgeIndexSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=20` | artifact-bound | keep | R5 |
| 62 | `config.py` | `ManagedEmbeddingApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 63 | `config.py` | `DinoApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 64 | `config.py` | `OcrApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 65 | `config.py` | `OcrSettings` | `worker_frame_max_bytes` | `WORKER_MAX_FRAME_BYTES` | `ge=1` | protocol-bound | keep | R17 |
| 66 | `config.py` | `KnowledgeCurationLimits` | `max_regions_per_asset` | `MAX_REGIONS_PER_ASSET` | `ge=1` | protocol-bound | keep | R15 |
| 67 | `config.py` | `KnowledgeCurationLimits` | `region_min_normalized_area` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 68 | `config.py` | `KnowledgeCurationLimits` | `max_region_links` | `MAX_REGION_LINKS` | `ge=1` | protocol-bound | keep | R15 |
| 69 | `config.py` | `KnowledgeCurationLimits` | `max_conflict_members` | `MAX_CONFLICT_MEMBERS` | `ge=2` | protocol-bound | keep | R15 |
| 70 | `config.py` | `KnowledgeCurationLimits` | `max_conflict_summary_chars` | `MAX_CONFLICT_SUMMARY_CHARS` | `ge=1` | protocol-bound | keep | R15 |
| 71 | `config.py` | `KnowledgeCurationLimits` | `max_conflict_payload_bytes` | `MAX_CONFLICT_PAYLOAD_BYTES` | `ge=1` | protocol-bound | keep | R17 |
| 72 | `config.py` | `KnowledgeApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 73 | `config.py` | `KnowledgeApiSettings` | `record_scan_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R5 |
| 74 | `config.py` | `KnowledgeApiSettings` | `public_page_size` | `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT` | `ge=1` | protocol-bound | keep | R15 |
| 75 | `config.py` | `KnowledgeApiSettings` | `public_retrieval_default_limit` | `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT` | `ge=1` | protocol-bound | keep | R15 |
| 76 | `config.py` | `KnowledgeApiSettings` | `public_retrieval_max_limit` | `KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT` | `ge=1` | protocol-bound | keep | R15 |
| 77 | `config.py` | `KnowledgeAutoBundleSettings` | `min_dense_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 78 | `config.py` | `KnowledgeConceptRetrievalSettings` | `max_prompt_characters` | `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` | `ge=1` | protocol-bound | keep | R18 |
| 79 | `config.py` | `KnowledgeConceptPoolSettings` | `t` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 80 | `config.py` | `KnowledgeConceptPoolSettings` | `max_prompt_characters` | `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` | `ge=1` | protocol-bound | keep | R18 |
| 81 | `config.py` | `CorrectionServiceSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 82 | `config.py` | `CorrectionStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 83 | `config.py` | `AutomaticAddSettings` | `max_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 84 | `config.py` | `AutomaticAddSettings` | `min_aspect` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 85 | `config.py` | `AutomaticCountRemovalSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 86 | `config.py` | `SamCountRouteSettings` | `max_count` | `SAM_COUNT_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 87 | `config.py` | `CorrectionReviewSettings` | `placement_editor_seed` | `EDITOR_SEED_WIRE_MAX` | `ge=0` | protocol-bound | keep | R19 |
| 88 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_outside_support_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 89 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_protected_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 90 | `config.py` | `CorrectionTechnicalVerificationSettings` | `pixel_change_threshold` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 91 | `config.py` | `CorrectionPreservationSettings` | `png_compress_level` | `MAX_PNG_COMPRESS_LEVEL` | `ge=0` | protocol-bound | keep | R7 |
| 92 | `config.py` | `SupportPreviewSettings` | `max_envelope_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 93 | `config.py` | `SupportPreviewSettings` | `max_plural_candidates` | `128` | `ge=1` | protocol-bound | keep | R20 |
| 94 | `config.py` | `SupportPreviewSettings` | `same_instance_min_overlap` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 95 | `config.py` | `SupportPreviewSettings` | `relation_envelope_fraction_ceiling` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 96 | `config.py` | `GenerationConceptSelectionSettings` | `repair_attempts` | `CONCEPT_SELECTION_REPAIR_CALLS` | `ge=CONCEPT_SELECTION_REPAIR_CALLS` | protocol-bound | keep | R21 |
| 97 | `config.py` | `GenerationConceptSelectionSettings` | `max_pool_candidates` | `256` | `ge=1` | protocol-bound | keep | R22 |
| 98 | `config.py` | `GenerationConceptSelectionSettings` | `max_pool_response_bytes` | `268435456` | `ge=1024` | safety-bound | keep | R23 |
| 99 | `config.py` | `GenerationRetrievalSettings` | `max_keyword_characters` | `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` | `ge=1` | protocol-bound | keep | R24 |
| 100 | `config.py` | `PlacementPlanningSettings` | `max_placements_per_audit` | `PLACEMENT_GROUPS_WIRE_BOUND` | `ge=1` | protocol-bound | keep | R15 |
| 101 | `config.py` | `PlacementPlanningSettings` | `max_box_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 102 | `config.py` | `PlacementPlanningSettings` | `max_occlusion_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 103 | `config.py` | `PlacementPlanningSettings` | `min_host_contact_fraction` | `1.0` | `ge=0.1` | protocol-bound | keep | R7 |
| 104 | `config.py` | `PlacementPlanningSettings` | `host_match_min_iou` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 105 | `config.py` | `PlacementPlanningSettings` | `max_adjacency_gap_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 106 | `config.py` | `PlacementPlanningSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 107 | `config.py` | `GenerationStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 108 | `config.py` | `GenerationReferenceSendSettings` | `max_decode_pixels` | `_REFERENCE_DECODE_PIXELS_LIMIT` | `ge=1` | safety-bound | keep | R25 |
| 109 | `config.py` | `GenerationCountReseedSettings` | `candidates_per_round` | `MAX_CANDIDATES_PER_JOB` | `ge=1` | protocol-bound | keep | R26 |
| 110 | `config.py` | `GenerationCountReseedSettings` | `deadline_share` | `1.0` | `gt=0.0` | protocol-bound | keep | R27 |
| 111 | `config.py` | `MergedVlmSettings` | `local_attempts` | `PLANNER_LOCAL_MAX_ATTEMPTS` | `ge=1` | artifact-bound | keep | R28 |
| 112 | `correction_jobs.py` | `CorrectionStoreLimits` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 113 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 114 | `count_observation.py` | `CountObservation` | `requested` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 115 | `count_observation.py` | `CountObservation` | `observed` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 116 | `count_observation.py` | `CountObservation` | `source` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 117 | `count_observation.py` | `CountObservation` | `change` | `COUNT_VALUE_MAX` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R1 |
| 118 | `count_observation.py` | `CountObservation` | `merged_change` | `COUNT_VALUE_MAX` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R1 |
| 119 | `count_qualification.py` | `<module>` | `TrueCount` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 120 | `count_qualification.py` | `<module>` | `UnitFloat` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 121 | `count_qualification.py` | `CountCase` | `source_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 122 | `count_qualification.py` | `CountCase` | `candidate_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 123 | `count_qualification.py` | `SamCountReading` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 124 | `count_qualification.py` | `TrialRow` | `expected_total` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 125 | `count_qualification.py` | `TrialRow` | `true_total` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 126 | `count_qualification.py` | `TrialRow` | `source_total` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 127 | `count_qualification.py` | `KindSummary` | `max_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 128 | `count_source.py` | `CountSourceRecord` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 129 | `count_source_counter.py` | `_CountWire` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 130 | `deterministic_composite.py` | `CompositeProvenance` | `png_compress_level` | `MAX_PNG_COMPRESS_LEVEL` | `ge=0` | protocol-bound | keep | R7 |
| 131 | `editor_contracts.py` | `EditorCapabilities` | `max_reference_images` | `MAX_REFERENCES` | `ge=0` | protocol-bound | keep | R15 |
| 132 | `editor_contracts.py` | `EditRequest` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 133 | `editor_smoke.py` | `QualificationCaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 134 | `editor_smoke.py` | `QualificationCaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 135 | `editor_smoke.py` | `QualificationCaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 136 | `flux2_operations.py` | `FluxGlobalEditSettings` | `guidance_scale` | `1.0` | `ge=1.0` | artifact-bound | keep | R14 |
| 137 | `flux2_operations.py` | `FluxGlobalEditSettings` | `reference_hard_limit` | `MAX_REFERENCES` | `ge=0` | protocol-bound | keep | R15 |
| 138 | `flux2_operations.py` | `FluxGlobalEditSettings` | `reference_soft_limit` | `MAX_REFERENCES` | `ge=0` | protocol-bound | keep | R15 |
| 139 | `flux2_private_http.py` | `HttpInput` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 140 | `flux2_private_http.py` | `HttpSentReference` | `order_index` | `2` | `ge=0` | protocol-bound | keep | R2 |
| 141 | `flux2_private_http.py` | `HttpReferenceCapRefusal` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R29 |
| 142 | `flux2_private_http.py` | `HttpReferenceCase` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 143 | `flux2_private_http.py` | `HttpReferenceCase` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R29 |
| 144 | `flux2_private_http.py` | `FluxHttpReport` | `exercised_reference_count` | `3` | `ge=0` | protocol-bound | keep | R2 |
| 145 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_admitted` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 146 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_completed` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 147 | `flux2_smoke.py` | `Flux2CaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 148 | `flux2_smoke.py` | `Flux2CaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 149 | `flux2_smoke.py` | `Flux2CaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 150 | `flux2_smoke.py` | `Flux2CallEvidence` | `batch_size` | `2` | `ge=1` | protocol-bound | keep | R30 |
| 151 | `gemini_editor.py` | `GeminiEditorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R14 |
| 152 | `gemini_editor.py` | `GeminiEditorSettings` | `max_safe_transport_attempts` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 153 | `gemini_flash_lite_planner.py` | `GeminiFlashLitePlannerSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 154 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `max_calls` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 155 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `color_distance` | `MAX_COLOR_DISTANCE` | `gt=0.0` | protocol-bound | keep | R7 |
| 156 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_fraction` | `1.0` | `gt=0.5` | protocol-bound | keep | R7 |
| 157 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_ab_margin` | `1.0` | `ge=MIN_AB_MARGIN` | protocol-bound | keep | R7 |
| 158 | `gemini_reference_smoke.py` | `ReferenceCall` | `changed_slot` | `SLOT_COUNT` | `ge=1` | protocol-bound | keep | R2 |
| 159 | `gemini_reference_smoke.py` | `ReferenceCall` | `sequence_number` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 160 | `gemini_reference_smoke.py` | `ReferenceCall` | `attempt_count` | `1` | `ge=0` | protocol-bound | keep | R2 |
| 161 | `gemini_reference_smoke.py` | `SlotComparison` | `slot` | `SLOT_COUNT` | `ge=1` | protocol-bound | keep | R2 |
| 162 | `gemini_reference_smoke.py` | `SlotComparison` | `changed_region_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 163 | `gemini_reference_smoke.py` | `SlotComparison` | `changed_region_counterfactual` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 164 | `gemini_reference_smoke.py` | `SlotComparison` | `baseline_region_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 165 | `gemini_reference_smoke.py` | `SlotComparison` | `other_regions_min_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 166 | `gemini_reference_smoke.py` | `SlotComparison` | `other_regions_min_margin` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 167 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `ledger_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 168 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `ledger_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 169 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `ledger_used_before` | `len(CASE_IDS)` | `ge=0` | protocol-bound | keep | R2 |
| 170 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `ledger_used_after` | `6` | `ge=1` | protocol-bound | keep | R2 |
| 171 | `gemini_smoke.py` | `GeminiCallEvidence` | `attempt_number` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 172 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_max` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 173 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND - 1` | `ge=0` | artifact-bound | keep | R5 |
| 174 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 175 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_max` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 176 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 177 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_this_run` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 178 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 179 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `clients_created` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 180 | `generation_references.py` | `GenerationAllocationRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 181 | `generation_references.py` | `GenerationAllocationRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 182 | `generation_references.py` | `GenerationReferenceRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 183 | `generation_references.py` | `GenerationReferenceRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 184 | `generation_registry.py` | `ProductCountSettings` | `default` | `PRODUCT_N_SANITY_BOUND` | `ge=1` | protocol-bound | keep | R26 |
| 185 | `generation_registry.py` | `GeminiGeneratorSettings` | `max_transport_attempts` | `GEMINI_CALL_BUDGET_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 186 | `generation_registry.py` | `GeminiGeneratorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R14 |
| 187 | `image_generation.py` | `GenerationEncodingSettings` | `png_compress_level` | `9` | `ge=0` | protocol-bound | keep | R7 |
| 188 | `image_generation.py` | `GenerationEncodingSettings` | `jpeg_quality` | `100` | `ge=1` | protocol-bound | keep | R7 |
| 189 | `image_generation.py` | `GenerationEncodingSettings` | `webp_quality` | `100.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 190 | `image_generation.py` | `GenerationEncodingSettings` | `webp_method` | `6` | `ge=0` | protocol-bound | keep | R7 |
| 191 | `image_generation.py` | `GenerationSettings` | `max_seed` | `SEED_LIMIT` | `ge=0` | protocol-bound | keep | R3 |
| 192 | `image_generation.py` | `FluxGenerationSettings` | `min_seed` | `SEED_LIMIT` | `ge=0` | protocol-bound | keep | R3 |
| 193 | `knowledge_api.py` | `KnowledgePublicRuntimeConfig` | `page_size` | `_MAX_PAGE_SIZE` | `ge=1` | protocol-bound | keep | R15 |
| 194 | `knowledge_api.py` | `KnowledgePublicRuntimeConfig` | `retrieval_default_limit` | `_MAX_PAGE_SIZE` | `ge=1` | protocol-bound | keep | R15 |
| 195 | `knowledge_api.py` | `KnowledgePublicRuntimeConfig` | `retrieval_max_limit` | `_MAX_PAGE_SIZE` | `ge=1` | protocol-bound | keep | R15 |
| 196 | `knowledge_api.py` | `RetrievalRequest` | `limit` | `_MAX_PAGE_SIZE` | `ge=1` | protocol-bound | keep | R15 |
| 197 | `knowledge_api.py` | `create_knowledge_app.list_records` | `limit` | `_MAX_PAGE_SIZE` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R15 |
| 198 | `knowledge_api.py` | `create_knowledge_app.list_regions` | `limit` | `_MAX_PAGE_SIZE` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R15 |
| 199 | `knowledge_api.py` | `create_knowledge_app.list_conflicts` | `limit` | `_MAX_PAGE_SIZE` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R15 |
| 200 | `knowledge_auto_bundles.py` | `AutoThresholdSet` | `min_dense_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 201 | `knowledge_auto_bundles.py` | `AutoThresholdSet` | `lexical_weight` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 202 | `knowledge_auto_bundles.py` | `AutoThresholdSet` | `dense_weight` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 203 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 204 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `dense` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 205 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `lexical` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 206 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 207 | `knowledge_auto_bundles.py` | `AutoBundleDrop` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 208 | `knowledge_auto_bundles.py` | `AutoBundleDrop` | `fusion_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 209 | `knowledge_contracts.py` | `NormalizedRegionBox` | `x0` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 210 | `knowledge_contracts.py` | `NormalizedRegionBox` | `y0` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 211 | `knowledge_contracts.py` | `NormalizedRegionBox` | `x1` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 212 | `knowledge_contracts.py` | `NormalizedRegionBox` | `y1` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 213 | `knowledge_curator_import.py` | `CuratorImportProfile` | `pin_max_attempts` | `PIN_ATTEMPTS_CEILING` | `ge=1` | safety-bound | keep | R31 |
| 214 | `knowledge_curator_import.py` | `CuratorImportProfile` | `pin_min_length` | `PIN_MAX_CHARS` | `ge=PIN_MIN_LENGTH_FLOOR` | safety-bound | keep | R31 |
| 215 | `knowledge_store.py` | `KnowledgeStoreLimits` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 216 | `merged_concept_evidence.py` | `MergedEscalation` | `claude_calls` | `MAX_ESCALATION_CALLS` | `ge=0` | protocol-bound | keep | R6 |
| 217 | `observation_audit.py` | `<module>` | `_Coordinate` | `PLACEMENT_COORDINATE_SCALE` | `ge=0` | protocol-bound | keep | R1 |
| 218 | `observation_audit.py` | `_reply_model` | `-` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 219 | `observation_audit.py` | `_reply_model` | `-` | `group.required_total` | `ge=group.required_total` | protocol-bound | keep | R1 |
| 220 | `observation_audit.py` | `_reply_model` | `-` | `COUNT_GRAMMAR_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 221 | `preservation_calibration.py` | `<module>` | `UnitFloat` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 222 | `preservation_label_kit.py` | `LabelRoundConfig` | `selection_seed` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 223 | `preservation_metric.py` | `<module>` | `UnitRatio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 224 | `preservation_metric.py` | `PreservationMetricParameters` | `registration_min_overlap_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 225 | `preservation_metric.py` | `PreservationMetricParameters` | `max_colour_gain_deviation` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 226 | `preservation_metric.py` | `PreservationMetricParameters` | `max_colour_offset` | `255.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 227 | `preservation_metric.py` | `PreservationMetricParameters` | `min_tile_exterior_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 228 | `preservation_metric.py` | `PreservationMetricParameters` | `min_measured_exterior_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 229 | `prompts.py` | `PromptParseLimits` | `max_nesting` | `256` | `ge=1` | safety-bound | keep | R10 |
| 230 | `qwen21_qualification.py` | `Qwen21PositionBudgetEvidence` | `condition_count` | `1 + QWEN21_MAX_REFERENCE_IMAGES` | `ge=1` | artifact-bound | keep | R14 |
| 231 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 232 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 233 | `qwen21_qualification.py` | `Qwen21HttpCandidate` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 234 | `qwen21_qualification.py` | `Qwen21HttpReport` | `exercised_reference_count` | `9` | `ge=0` | protocol-bound | keep | R2 |
| 235 | `qwen21_qualification.py` | `Qwen21HttpReport` | `scheduler_admitted` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 236 | `qwen21_qualification.py` | `Qwen21HttpReport` | `scheduler_completed` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 237 | `reference_downscale.py` | `SentReferenceRecord` | `max_pixels` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R32 |
| 238 | `reference_generation.py` | `ReferenceBinding` | `position` | `REFERENCE_WIRE_MAX_IMAGES` | `ge=1` | artifact-bound | keep | R14 |
| 239 | `reference_generation.py` | `ReferenceGenerationClientSettings` | `max_reference_images` | `REFERENCE_WIRE_MAX_IMAGES` | `ge=1` | artifact-bound | keep | R14 |
| 240 | `reference_retrieval.py` | `HybridRetrievalSettings` | `lexical_weight` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 241 | `reference_retrieval.py` | `HybridRetrievalSettings` | `dense_weight` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 242 | `reference_retrieval.py` | `HybridRetrievalSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R5 |
| 243 | `reference_retrieval.py` | `RetrievedReference` | `lexical_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 244 | `reference_retrieval.py` | `RetrievedReference` | `dense_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 245 | `reference_retrieval.py` | `RetrievedReference` | `fusion_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 246 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `unmatched_excerpt_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R15 |
| 247 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `uncovered_word_segment_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R15 |
| 248 | `resource_envelope.py` | `HostResourceEvidence` | `total_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 249 | `resource_envelope.py` | `HostResourceEvidence` | `available_bytes` | `MAX_CAPACITY_BYTES` | `ge=0` | artifact-bound | keep | R5 |
| 250 | `resource_envelope.py` | `HostResourceEvidence` | `requested_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 251 | `resource_envelope.py` | `HostResourceEvidence` | `effective_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 252 | `resource_envelope.py` | `HostResourceEvidence` | `per_worker_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 253 | `resource_envelope.py` | `DeviceResourceEvidence` | `total_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 254 | `resource_envelope.py` | `DeviceResourceEvidence` | `available_bytes` | `MAX_CAPACITY_BYTES` | `ge=0` | artifact-bound | keep | R5 |
| 255 | `resource_envelope.py` | `DeviceResourceEvidence` | `requested_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 256 | `resource_envelope.py` | `DeviceResourceEvidence` | `effective_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 257 | `resource_envelope.py` | `ResourceEnvelopeEvidence` | `effective_device_vram_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 258 | `reviewed_placement.py` | `PlacementEdit` | `index` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 259 | `reviewed_placement.py` | `PlacementProposal` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 260 | `reviewed_placement.py` | `PlacementSourceAttestation` | `required_total` | `MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES` | `ge=1` | protocol-bound | keep | R1 |
| 261 | `reviewed_placement.py` | `PlacementFinalCountAttestation` | `candidate_ordinal` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 262 | `sam3_contracts.py` | `NormalizedBox` | `x0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 263 | `sam3_contracts.py` | `NormalizedBox` | `y0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 264 | `sam3_contracts.py` | `NormalizedBox` | `x1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 265 | `sam3_contracts.py` | `NormalizedBox` | `y1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 266 | `sam3_contracts.py` | `SamQuery` | `max_candidates` | `128` | `ge=1` | protocol-bound | keep | R20 |
| 267 | `sam3_contracts.py` | `SamCandidate` | `score` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 268 | `sam3_contracts.py` | `SamThresholds` | `instance_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 269 | `sam3_contracts.py` | `SamThresholds` | `mask_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 270 | `sam_count_dump_records.py` | `<module>` | `UnitScore` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 271 | `sam_count_route.py` | `SamImageCount` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 272 | `sam_count_sweep_profile.py` | `DumpSettings` | `max_candidates` | `128` | `ge=1` | protocol-bound | keep | R20 |
| 273 | `sam_count_sweep_profile.py` | `DedupeSetting` | `threshold` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 274 | `support_preview.py` | `CountSelectionApproval` | `selection_count` | `128` | `ge=1` | protocol-bound | keep | R2 |
| 275 | `technical_verifier.py` | `<module>` | `UnitRatio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 276 | `technical_verifier.py` | `TechnicalVerificationRequest` | `pixel_change_threshold` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 277 | `vast_host.py` | `_fraction` | `number` | `maximum=1.0` | - | protocol-bound | keep | R33 |
| 278 | `vast_host.py` | `_parse_architecture` | `-` | `maximum=100000` | - | configurable | drop | R34 |
| 279 | `vast_host.py` | `_parse_step` | `minutes` | `maximum=1000` | - | configurable | drop | R35 |
| 280 | `vast_host.py` | `_parse_step` | `timeout` | `maximum=1000` | - | configurable | drop | R35 |
| 281 | `vast_host.py` | `parse_host_profile` | `gpu_count` | `maximum=64` | - | configurable | drop | R34 |
| 282 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 7` | - | configurable | drop | R36 |
| 283 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=64` | - | configurable | drop | R34 |
| 284 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 6` | - | configurable | drop | R36 |
| 285 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 6` | - | configurable | drop | R36 |
| 286 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 6` | - | configurable | drop | R36 |
| 287 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 6` | - | configurable | drop | R36 |
| 288 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=600` | - | configurable | drop | R35 |
| 289 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=3600` | - | configurable | drop | R35 |
| 290 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=600` | - | configurable | drop | R35 |
| 291 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 7` | - | configurable | drop | R36 |
| 292 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=256` | - | configurable | drop | R34 |
| 293 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=1000` | - | configurable | drop | R34 |
| 294 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R37 |
| 295 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R37 |
| 296 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 6` | - | configurable | drop | R36 |
| 297 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=10 ** 6` | - | configurable | drop | R36 |
| 298 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=600` | - | configurable | drop | R35 |
| 299 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=600` | - | configurable | drop | R35 |
| 300 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=2 ** 31` | - | configurable | drop | R36 |
| 301 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=7200` | - | configurable | drop | R35 |
| 302 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=7200` | - | configurable | drop | R35 |
| 303 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=500` | - | configurable | drop | R34 |
| 304 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=MAX_SESSION_MINUTES` | - | configurable | drop | R38 |
| 305 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=256` | - | configurable | drop | R34 |
| 306 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=86400` | - | configurable | drop | R35 |
| 307 | `vast_host.py` | `_parse_variant` | `steps` | `maximum=200` | - | configurable | drop | R39 |
| 308 | `vast_host.py` | `_parse_variant` | `-` | `maximum=100` | - | configurable | drop | R39 |
| 309 | `vast_remote.py` | `_parse_service` | `-` | `maximum=86400` | - | configurable | drop | R35 |
| 310 | `vast_remote.py` | `_parse_service` | `-` | `maximum=600.0` | - | configurable | drop | R35 |
| 311 | `vast_remote.py` | `_parse_step` | `count` | `maximum=MAX_PROBE_INPUT_IMAGES` | - | safety-bound | keep | R40 |
| 312 | `vast_remote.py` | `_parse_step` | `-` | `maximum=MAX_SESSION_MINUTES` | - | configurable | drop | R38 |
| 313 | `vast_remote.py` | `_parse_residency` | `-` | `maximum=86400` | - | configurable | drop | R35 |
| 314 | `vast_remote.py` | `_parse_reference_qualification` | `-` | `maximum=3600.0` | - | configurable | drop | R35 |
| 315 | `vast_remote.py` | `parse_remote_profile` | `session` | `maximum=MAX_SESSION_MINUTES` | - | configurable | drop | R38 |
| 316 | `vast_remote.py` | `parse_remote_profile` | `session` | `maximum=MAX_SESSION_MINUTES` | - | configurable | drop | R38 |
| 317 | `vast_remote.py` | `parse_remote_profile` | `session` | `maximum=10000` | - | configurable | drop | R34 |
| 318 | `vast_remote.py` | `parse_remote_profile` | `session` | `maximum=1 << 32` | - | configurable | drop | R36 |
| 319 | `vast_remote.py` | `parse_remote_profile` | `session` | `maximum=3600` | - | configurable | drop | R35 |
| 320 | `vast_remote.py` | `parse_remote_profile` | `session` | `maximum=7200` | - | configurable | drop | R35 |
| 321 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=600` | - | configurable | drop | R35 |
| 322 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=600` | - | configurable | drop | R35 |
| 323 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=3600` | - | configurable | drop | R35 |
| 324 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=100` | - | configurable | drop | R34 |
| 325 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=600` | - | configurable | drop | R35 |
| 326 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=86400` | - | configurable | drop | R35 |
| 327 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=20` | - | configurable | drop | R34 |
| 328 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=600.0` | - | configurable | drop | R35 |
| 329 | `vast_remote.py` | `parse_remote_profile` | `ssh` | `maximum=600.0` | - | configurable | drop | R35 |
| 330 | `vast_remote.py` | `parse_remote_profile` | `local` | `maximum=86400.0` | - | configurable | drop | R35 |
| 331 | `vast_remote.py` | `parse_remote_profile` | `local` | `maximum=86400.0` | - | configurable | drop | R35 |
| 332 | `vast_remote.py` | `parse_remote_profile` | `e2e` | `maximum=MAX_SESSION_MINUTES` | - | configurable | drop | R38 |
| 333 | `visual_verifier.py` | `VerificationRequirementInput` | `count_merged_change` | `-2` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R2 |
| 334 | `visual_verifier.py` | `VerificationCountSource` | `count` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 335 | `vlm_selection.py` | `PromptEnhancementSettings` | `calls_per_request` | `ENHANCER_REWRITE_CALLS` | `ge=ENHANCER_REWRITE_CALLS` | protocol-bound | keep | R41 |
| 336 | `vlm_selection.py` | `PromptEnhancementSettings` | `verification_calls_per_request` | `ENHANCER_LEDGER_CALLS` | `ge=ENHANCER_LEDGER_CALLS` | protocol-bound | keep | R42 |
| 337 | `wp8_contracts.py` | `GenerationSettings` | `case_seeds` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 338 | `wp8_contracts.py` | `GenerationSettings` | `supplement_seeds` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 339 | `wp8_contracts.py` | `DilationSettings` | `defect_min_score` | `4` | `ge=1` | protocol-bound | keep | R7 |
| 340 | `wp8_contracts.py` | `ScoringSettings` | `pm_sample_seed` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 341 | `wp8_contracts.py` | `WP8Rubric` | `semantic_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 342 | `wp8_contracts.py` | `WP8Rubric` | `preservation_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 343 | `wp8_contracts.py` | `WP8Rubric` | `naturalness_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 344 | `wp8_contracts.py` | `RowRecord` | `generation_calls` | `1` | `ge=0` | protocol-bound | keep | R2 |
| 345 | `wp8_contracts.py` | `ScoreRecord` | `semantic` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 346 | `wp8_contracts.py` | `ScoreRecord` | `preservation` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 347 | `wp8_contracts.py` | `ScoreRecord` | `naturalness` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 348 | `wp8_contracts.py` | `ScoreRecord` | `defect_severity` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 349 | `wp8_grounding.py` | `GroundingAnnotation` | `expected_instances` | `MAX_PROPOSAL_INSTANCES` | `ge=1` | protocol-bound | keep | R15 |
| 350 | `wp8_grounding.py` | `PlacementProposal` | `schema_repairs` | `16` | `ge=0` | protocol-bound | keep | R2 |

## Reasons

| Id | Class | Rows | Reason |
|---|---|---|---|
| R1 | protocol-bound | 25 | count/coordinate grammar of the observation wire schema |
| R2 | protocol-bound | 19 | index or count field of an evidence record fixed by the qualification protocol |
| R3 | protocol-bound | 18 | seed range of the sampler or provider wire (signed 32/64-bit integer) |
| R4 | protocol-bound | 8 | TCP/UDP port range of the socket API (16-bit) |
| R5 | artifact-bound | 43 | SQLite INTEGER storage limit (signed 64-bit): the largest value the ledger column, count parameter or evidence integer can hold; not a deployment ceiling |
| R6 | protocol-bound | 6 | implementation capability stated in the source: the stage implements no more repair or retry than this, a larger value would be ignored |
| R7 | protocol-bound | 94 | mathematical or format domain of the quantity (unit interval, cosine, 8-bit value, quality scale, rubric scale) |
| R8 | protocol-bound | 14 | documented parameter range of the OpenAI-compatible, Gemini or Anthropic API |
| R9 | protocol-bound | 2 | int32 wire width of top_k on the narrowest supported runtime (llama.cpp int32_t, vlm_runtime.MAX_TOP_K); vLLM and SGLang take larger ints, so the shared bound is the narrowest |
| R10 | safety-bound | 2 | parser, archive or import bound that guards against hostile or corrupt input |
| R11 | protocol-bound | 1 | int32 argument width of the llama-server --main-gpu flag; no deployment choice is clamped |
| R12 | protocol-bound | 1 | queries one SAM request can carry (SamRequest.queries, versioned request schema); the service setting follows the wire, so a larger value could never be reached |
| R13 | protocol-bound | 3 | u32 length prefix of the worker frame protocol; the profile value is the guard on peer input |
| R14 | artifact-bound | 9 | property of the pinned model or provider model family |
| R15 | protocol-bound | 23 | item-count bound of a versioned wire or record schema (changing it needs a schema version) |
| R16 | protocol-bound | 1 | documented request limit of the provider API |
| R17 | protocol-bound | 2 | payload or pixel bound of a versioned wire contract between services |
| R18 | protocol-bound | 2 | text length of the concept wire request (CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT); a unit test keeps it equal to the concept_pool_contracts bound |
| R19 | protocol-bound | 1 | seed range of the editor wire (EditRequest.seed) and of the placement record that stores it: a non-negative signed 64-bit integer; not the VLM sampler's int32 seed, which this field wrongly borrowed before A3 |
| R20 | protocol-bound | 3 | SAM wire bound of 128 candidates per query; the plural probe asks for one more as a sentinel and clamps at the wire, so the profile follows the wire |
| R21 | protocol-bound | 1 | implementation capability stated in the source: the stage implements no more repair or retry than this, a larger value would be ignored; the bound is the constant the stage itself checks (contracts.CONCEPT_SELECTION_REPAIR_CALLS) |
| R22 | protocol-bound | 1 | concept-pool-v1 wire carries at most MAX_WIRE_POOL_CONCEPTS concepts (256, pinned equal by a test); a larger pool limit could never be reached |
| R23 | safety-bound | 1 | byte backstop on a payload from a peer, a provider reply or a parsed file; the profile value is validated below it (decision 457 Q4: guards on untrusted input stay in source) |
| R24 | protocol-bound | 1 | query characters of the knowledge auto-bundle request schema (named wire constant); the profile follows the wire |
| R25 | safety-bound | 1 | decompression-bomb bound on a reference decoded once before downscaling (_REFERENCE_DECODE_PIXELS_LIMIT; PM ruling, decision 462 spirit) |
| R26 | protocol-bound | 2 | fixed-width identifier or index field of an artifact name or record |
| R27 | protocol-bound | 1 | mathematical domain (PM ruling A3): a share of the job deadline in (0, 1]; above 1 no round could fit the job deadline, which the start rule already checks |
| R28 | artifact-bound | 1 | planner ledger vocabulary (PM ruling A3): requirement_ledger.py:458 refuses two attempts of one kind per provider and the stage labels every attempt after the first reevaluation, so a third local attempt cannot be recorded |
| R29 | artifact-bound | 2 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); the FLUX-only evidence record echoes the listener cap that the same constant bounds |
| R30 | protocol-bound | 1 | the live FLUX.2 smoke sends at most two cases in one native-list call (case_names has the same bound); the record mirrors that fixed scenario |
| R31 | safety-bound | 2 | authentication PIN policy bound |
| R32 | artifact-bound | 1 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); only the FLUX route downscales, a Qwen-Image reference is never resized |
| R33 | protocol-bound | 1 | utilization fraction: it cannot exceed 1.0 (mathematical domain of the quantity); the lower bound 0.5 is checked next to it |
| R34 | configurable | 10 | Vast kit count (GPUs, slots, layers, jobs, attempts, files) that depends on the rented machine and the model; the source ceiling clamps a deployment choice (decision 315); drop awaits PM approval |
| R35 | configurable | 25 | Vast kit timeout, interval or wait that the operator sets per host or service; the source ceiling clamps a deployment choice (decision 315); drop awaits PM approval (more than 10 rows) |
| R36 | configurable | 10 | Vast kit size (MiB, GB, bytes, tokens) that depends on the rented machine and the model; the source ceiling clamps a deployment choice (decision 315); drop awaits PM approval |
| R37 | protocol-bound | 2 | bytes per cache element: the widest floating-point element is 8 bytes (format domain of the quantity) |
| R38 | configurable | 5 | rental deadline or estimate in minutes: the operator's cost choice; MAX_SESSION_MINUTES (one week) is a source ceiling on that choice (decision 315); drop awaits PM approval |
| R39 | configurable | 2 | probe inference parameter (steps, guidance) of a Vast kit variant; the source ceiling clamps an inference choice (decision 315); drop awaits PM approval |
| R40 | safety-bound | 1 | MAX_PROBE_INPUT_IMAGES: a reference-count probe never sends more input images than this safety constant in one request; the command line is tied to it |
| R41 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_REWRITE_CALLS, tied by test) |
| R42 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_LEDGER_CALLS, tied by test) |

## Ceiling-free fields (PM rulings on the merge of the route-A line)

Fields without any upper bound in source: the configured value is the guard on untrusted input. `required` means the field has no source default. `tests/unit/test_le_cap_ratchet.py` fails when one of them gains an `le=`/`lt=` or a default.

| File | Scope | Field | Required | Class | Reason |
|---|---|---|---|---|---|
| `config.py` | `GenerationConceptSelectionSettings` | `stage_seconds` | yes | configurable | stage deadline of the route-A concept selection (A3, decision 315): no source ceiling; the upper bound is the job deadline, which must hold the sum of every stage deadline (GenerationPipelineSettings.concept_selection_fits_in_job) |
| `config.py` | `GenerationCountReseedSettings` | `max_seed_draws` | yes | configurable | retry-style seed-draw count of a new_seed round (A3 PM ruling, decision 315): required and at least 1, no source ceiling; the integer is finite so the loop ends, and each draw is CPU work only |
| `config.py` | `OpenAIImagesEditorSettings` | `max_input_image_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `OpenAIImagesEditorSettings` | `max_candidate_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `gemini_editor.py` | `GeminiEditorSettings` | `max_input_image_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `gemini_editor.py` | `GeminiEditorSettings` | `max_candidate_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `generation_registry.py` | `GeminiGeneratorSettings` | `max_candidate_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `image_generation_client.py` | `GenerationClientSettings` | `max_candidate_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `CorrectionTechnicalVerificationSettings` | `max_candidate_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `SegmentationSettings` | `max_image_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `CorrectionServiceSettings` | `max_image_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `GenerationReferenceVerificationSettings` | `max_image_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `OcrSettings` | `max_image_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `DinoSettings` | `max_image_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `config.py` | `KnowledgeApiSettings` | `public_max_payload_bytes` | yes | configurable | profile byte budget; the configured value is the guard on untrusted input and the field is required and greater than zero (PM ruling, decision 462 spirit) |
| `embedding_families.py` | `EmbeddingRunIdentity` | `dimensions` | yes | configurable | embedding or DINO vector width of the deployed model; the request echoes the setting (DinoRequest follows DinoSettings.dimensions) (PM ruling) |
| `embedding_families.py` | `EmbeddingRunIdentity` | `max_length_tokens` | yes | configurable | token window of the deployed embedder; a different model is a different profile (PM ruling) |
| `config.py` | `AutomaticAddSettings` | `max_placement_context_bytes` | yes | configurable | prompt budget sized to the deployed VLM context window per slot; the profile value is the guard (PM ruling) |
| `dino_server.py` | `DinoRequest` | `dimensions` | no | configurable | embedding or DINO vector width of the deployed model; the request echoes the setting (DinoRequest follows DinoSettings.dimensions) (PM ruling) |
| `config.py` | `OpenAIImagesEditorSettings` | `max_raw_reference_pixels` | yes | configurable | raw reference decode ceiling: the setting itself is passed as the decode guard (reference_downscale max_decode_pixels, canonical_rgba8 max_image_pixels); only a relation remains (at least reference_max_pixels, present exactly with it); the sweep removed the former EDITOR_SOURCE_MAX_PIXELS_LIMIT check, which was never an le= cap |
| `config.py` | `GenerationCountReseedSettings` | `max_rounds` | yes | configurable | extra-round count of a count reseed (A4, decision 315): required and at least 1, no source ceiling; the loop ends on the job candidate limit, deadline_share or the job deadline, and a round that produces nothing still counts |
| `config.py` | `GenerationConceptSelectionSettings` | `max_reason_characters` | yes | configurable | reply-length budget of the chosen model (A4, decision 315): it becomes the reply schema maxLength and the parser bound; the merged-VLM reason budget is likewise ceiling-free |
| `config.py` | `GenerationReferenceSendSettings` | `max_pixels` | yes | configurable | sent-reference pixel cap, model-dependent (A4, decision 315): the field has no source ceiling; GenerationPipelineSettings.reference_send_fits_generators holds it to FLUX_REFERENCE_MAX_PIXELS for an enabled FLUX.2 generator and the client decode bound covers the rest |
| `editor_concurrency_smoke.py` | `ServiceBatchEvidence` | `slot` | yes | configurable | worker slot index of the deployed service, whose worker count is a profile value (A4, decision 315) |
| `editor_concurrency_smoke.py` | `ServiceWorkerCleanupEvidence` | `slot` | yes | configurable | worker slot index of the deployed service, whose worker count is a profile value (A4, decision 315) |
| `generation_registry.py` | `GeminiGeneratorSettings` | `max_input_tokens` | yes | configurable | input window of the chosen Gemini model, a profile value (A4, decision 315); the prompt-characters relation still binds it |
| `generation_registry.py` | `GeminiGeneratorSettings` | `max_tokens_per_reference_image` | yes | configurable | admission cost of one sent reference image under the chosen Gemini model (A4, decision 315); the documented-default floor still binds it |

## Sample of `protocol-bound`/`artifact-bound`/`safety-bound` rows opened in full (A4)

Every row was classified from its declaration; these were additionally opened with their constants, callers and tests to confirm the reason:

- GeminiPlannerFallbackSettings.repair_attempts (claude_settings.py: the provider implements one repair)
- KnowledgeApiSettings.public_retrieval_max_limit (KNOWLEDGE_PUBLIC_PAGE_WIRE_LIMIT, wire model echoes it)
- GeminiEditorSettings.max_reference_images (GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES = 14 input images - 1 source)
- VisionServiceSettings.max_json_schema_depth (parser bound on a hostile response_format schema)
- ReferenceGenerationListenerSettings.max_reference_images (REFERENCE_WIRE_MAX_IMAGES = QWEN21_MAX_CONDITION_IMAGES)
- HostResourceEvidence.effective_bytes (MAX_CAPACITY_BYTES = 2**64 - 1, evidence integer)
- VisionStageOverrides.sampling_top_k / VisionSettings.sampling_top_k (MAX_TOP_K, int32 wire)
- GenerationConceptSelectionSettings.max_pool_candidates (MAX_WIRE_POOL_CONCEPTS)
- GenerationReferenceSendSettings.max_decode_pixels (decompression-bomb bound)
- SupportPreviewSettings.max_plural_candidates (SAM wire 128)
- flux2_private_http / SentReferenceRecord.max_pixels (FLUX.2 reference area)
- TechnicalVerificationRequest.pixel_change_threshold (8-bit value)
