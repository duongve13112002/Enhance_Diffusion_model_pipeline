# R3-CONFIG-CLEANUP: inventory of the `le=` caps (A0; decisions 315, 457)

Generated from `tests/support/le_cap_inventory.json` (the reviewed source of truth) by `tests/support/le_cap_inventory.py`; `tests/unit/test_le_cap_ratchet.py` fails when this table, the JSON and the scan of `src/image_correction` disagree. Edit the JSON, then regenerate this file; never edit the table by hand.

Total caps: **1090** in 129 files. Classes: protocol-bound 807, artifact-bound 140, safety-bound 143.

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
| 3 | `automatic_placement.py` | `<module>` | `_Coordinate` | `PLACEMENT_COORDINATE_SCALE` | `ge=0` | protocol-bound | keep | R3 |
| 4 | `automatic_placement.py` | `AutomaticPlacementKind` | `box_count` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R3 |
| 5 | `automatic_placement.py` | `AutomaticPlacementRecord` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 6 | `b3_cluster_smoke.py` | `QualificationSettings` | `seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R4 |
| 7 | `b3_cluster_smoke.py` | `EditorProbeSettings` | `seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R4 |
| 8 | `b3_cluster_smoke.py` | `LauncherSettings` | `vlm_private_port_base` | `65535` | `ge=1024` | protocol-bound | keep | R5 |
| 9 | `call_limits.py` | `<module>` | `CallLimit` | `CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 10 | `call_limits.py` | `<module>` | `CallLimitOrZero` | `CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 11 | `claude_settings.py` | `ClaudeLedgerSettings` | `escalation_window_seconds` | `2 ** 62` | `ge=1` | artifact-bound | keep | R6 |
| 12 | `claude_settings.py` | `ClaudeEscalationWindow` | `window_jobs` | `CLAUDE_ESCALATION_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R6 |
| 13 | `claude_settings.py` | `ClaudeEscalationWindow` | `failure_threshold` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 14 | `claude_settings.py` | `ClaudeEscalationWindow` | `cooldown_jobs` | `CLAUDE_ESCALATION_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 15 | `claude_settings.py` | `ClaudeSettings` | `sampling_temperature` | `1` | `ge=0` | protocol-bound | keep | R8 |
| 16 | `concept_pool_contracts.py` | `PoolConceptWire` | `score` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 17 | `concept_pool_contracts.py` | `PoolSettingsWire` | `t` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 18 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 19 | `concept_selection_schema.py` | `ConceptSelectionRecord` | `max_calls_per_job` | `CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 20 | `config.py` | `ManagedServiceApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 21 | `config.py` | `VisionStageOverrides` | `sampling_top_p` | `1.0` | `gt=0.0` | protocol-bound | keep | R8 |
| 22 | `config.py` | `VisionStageOverrides` | `sampling_top_k` | `MAX_TOP_K` | `ge=0` | protocol-bound | keep | R10 |
| 23 | `config.py` | `VisionStageOverrides` | `sampling_min_p` | `1.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 24 | `config.py` | `VisionStageOverrides` | `sampling_presence_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 25 | `config.py` | `VisionStageOverrides` | `sampling_frequency_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 26 | `config.py` | `VisionStageOverrides` | `sampling_seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R4 |
| 27 | `config.py` | `VisionServiceSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 28 | `config.py` | `VisionServiceSettings` | `max_json_schema_depth` | `64` | `ge=2` | safety-bound | keep | R11 |
| 29 | `config.py` | `VisionSettings` | `sampling_top_p` | `1.0` | `gt=0.0` | protocol-bound | keep | R8 |
| 30 | `config.py` | `VisionSettings` | `sampling_top_k` | `MAX_TOP_K` | `ge=0` | protocol-bound | keep | R10 |
| 31 | `config.py` | `VisionSettings` | `sampling_min_p` | `1.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 32 | `config.py` | `VisionSettings` | `sampling_presence_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 33 | `config.py` | `VisionSettings` | `sampling_frequency_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 34 | `config.py` | `VisionSettings` | `sampling_seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R4 |
| 35 | `config.py` | `VisionSettings` | `server_main_gpu` | `INT32_MAX` | `ge=0` | protocol-bound | keep | R12 |
| 36 | `config.py` | `SegmentationSettings` | `instance_threshold` | `1` | `ge=0` | protocol-bound | keep | R13 |
| 37 | `config.py` | `SegmentationSettings` | `mask_threshold` | `1` | `ge=0` | protocol-bound | keep | R13 |
| 38 | `config.py` | `SegmentationSettings` | `max_queries_per_request` | `SAM_REQUEST_MAX_QUERIES` | `ge=1` | protocol-bound | keep | R14 |
| 39 | `config.py` | `SegmentationSettings` | `worker_max_frame_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 40 | `config.py` | `SegmentationSettings` | `worker_max_response_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 41 | `config.py` | `GeminiEditorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R16 |
| 42 | `config.py` | `GeminiEditorSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 43 | `config.py` | `QwenImageRouteSettings` | `max_prompt_tokens` | `QWEN21_ROPE_POSITION_LIMIT` | `ge=64` | artifact-bound | keep | R16 |
| 44 | `config.py` | `LocalEditorSettings` | `worker_max_frame_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 45 | `config.py` | `GeminiPlannerFallbackSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 46 | `config.py` | `GeminiPlannerFallbackSettings` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 47 | `config.py` | `GeminiPlannerFallbackSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 48 | `config.py` | `RequirementPlannerSettings` | `max_attempts` | `PLANNER_ATTEMPT_PROTOCOL_LIMIT` | `ge=1` | protocol-bound | keep | R18 |
| 49 | `config.py` | `VlmDiagnosticSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 50 | `config.py` | `VlmDiagnosticSettings` | `max_attempts_per_call` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 51 | `config.py` | `VlmDiagnosticSettings` | `max_total_image_bytes` | `GEMINI_INLINE_REQUEST_BYTE_LIMIT` | `ge=1` | protocol-bound | keep | R19 |
| 52 | `config.py` | `VlmDiagnosticSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 53 | `config.py` | `KnowledgeStoreSettings` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 54 | `config.py` | `KnowledgeIndexSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=20` | artifact-bound | keep | R6 |
| 55 | `config.py` | `ManagedEmbeddingApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 56 | `config.py` | `DinoApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 57 | `config.py` | `OcrApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 58 | `config.py` | `OcrSettings` | `worker_frame_max_bytes` | `WORKER_MAX_FRAME_BYTES` | `ge=1` | protocol-bound | keep | R20 |
| 59 | `config.py` | `KnowledgeCurationLimits` | `region_min_normalized_area` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 60 | `config.py` | `KnowledgeApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 61 | `config.py` | `KnowledgeApiSettings` | `record_scan_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R6 |
| 62 | `config.py` | `KnowledgeAutoBundleSettings` | `min_dense_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 63 | `config.py` | `KnowledgeConceptRetrievalSettings` | `max_prompt_characters` | `MAX_WIRE_TEXT_CHARACTERS` | `ge=1` | protocol-bound | keep | R21 |
| 64 | `config.py` | `KnowledgeConceptPoolSettings` | `t` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 65 | `config.py` | `KnowledgeConceptPoolSettings` | `max_prompt_characters` | `MAX_WIRE_TEXT_CHARACTERS` | `ge=1` | protocol-bound | keep | R21 |
| 66 | `config.py` | `CorrectionServiceSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 67 | `config.py` | `CorrectionStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 68 | `config.py` | `AutomaticAddSettings` | `max_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 69 | `config.py` | `AutomaticCountRemovalSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 70 | `config.py` | `SamCountRouteSettings` | `max_count` | `SAM_COUNT_MAX` | `ge=1` | protocol-bound | keep | R18 |
| 71 | `config.py` | `CorrectionReviewSettings` | `placement_editor_seed` | `EDITOR_SEED_WIRE_MAX` | `ge=0` | protocol-bound | keep | R22 |
| 72 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_outside_support_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 73 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_protected_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 74 | `config.py` | `CorrectionTechnicalVerificationSettings` | `pixel_change_threshold` | `255` | `ge=0` | protocol-bound | keep | R23 |
| 75 | `config.py` | `CorrectionPreservationSettings` | `png_compress_level` | `MAX_PNG_COMPRESS_LEVEL` | `ge=0` | protocol-bound | keep | R7 |
| 76 | `config.py` | `SupportPreviewSettings` | `max_envelope_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 77 | `config.py` | `SupportPreviewSettings` | `max_plural_candidates` | `SAM_QUERY_MAX_CANDIDATES` | `ge=1` | protocol-bound | keep | R24 |
| 78 | `config.py` | `SupportPreviewSettings` | `same_instance_min_overlap` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 79 | `config.py` | `SupportPreviewSettings` | `relation_envelope_fraction_ceiling` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 80 | `config.py` | `SupportPreviewSettings` | `source_selector_box_margin_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 81 | `config.py` | `SupportPreviewSettings` | `source_selector_min_mask_inside_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 82 | `config.py` | `GenerationConceptSelectionSettings` | `max_pool_candidates` | `MAX_WIRE_POOL_CONCEPTS` | `ge=1` | protocol-bound | keep | R25 |
| 83 | `config.py` | `GenerationRetrievalSettings` | `max_keyword_characters` | `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` | `ge=1` | protocol-bound | keep | R26 |
| 84 | `config.py` | `PlacementPlanningSettings` | `max_box_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 85 | `config.py` | `PlacementPlanningSettings` | `max_occlusion_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 86 | `config.py` | `PlacementPlanningSettings` | `min_host_contact_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 87 | `config.py` | `PlacementPlanningSettings` | `host_match_min_iou` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 88 | `config.py` | `PlacementPlanningSettings` | `max_adjacency_gap_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 89 | `config.py` | `PlacementPlanningSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 90 | `config.py` | `PlacementPlanningSettings` | `host_contact_base_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 91 | `config.py` | `GenerationStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 92 | `config.py` | `GenerationReferenceSendSettings` | `max_decode_pixels` | `_REFERENCE_DECODE_PIXELS_LIMIT` | `ge=1` | safety-bound | keep | R27 |
| 93 | `config.py` | `GenerationCountReseedSettings` | `candidates_per_round` | `MAX_CANDIDATES_PER_JOB` | `ge=1` | protocol-bound | keep | R28 |
| 94 | `config.py` | `GenerationCountReseedSettings` | `deadline_share` | `1.0` | `gt=0.0` | protocol-bound | keep | R29 |
| 95 | `config.py` | `MergedVlmSettings` | `local_attempts` | `PLANNER_LOCAL_MAX_ATTEMPTS` | `ge=1` | artifact-bound | keep | R30 |
| 96 | `correction_gate.py` | `PreEditorOutcome` | `planner_attempts` | `max_length=PLANNER_ATTEMPT_PROTOCOL_LIMIT` | - | protocol-bound | keep | R31 |
| 97 | `correction_jobs.py` | `CorrectionStoreLimits` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 98 | `correction_pipeline.py` | `CorrectionPipelineInput` | `preservation_goals` | `max_length=512` | - | protocol-bound | keep | R32 |
| 99 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 100 | `count_observation.py` | `CountObservation` | `requested` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 101 | `count_observation.py` | `CountObservation` | `observed` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 102 | `count_observation.py` | `CountObservation` | `source` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 103 | `count_observation.py` | `CountObservation` | `change` | `COUNT_VALUE_MAX` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R3 |
| 104 | `count_observation.py` | `CountObservation` | `merged_change` | `COUNT_VALUE_MAX` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R3 |
| 105 | `count_qualification.py` | `<module>` | `TrueCount` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 106 | `count_qualification.py` | `<module>` | `UnitFloat` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 107 | `count_qualification.py` | `CountCase` | `source_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 108 | `count_qualification.py` | `CountCase` | `candidate_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 109 | `count_qualification.py` | `SamCountReading` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 110 | `count_qualification.py` | `TrialRow` | `expected_total` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R3 |
| 111 | `count_qualification.py` | `TrialRow` | `true_total` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 112 | `count_qualification.py` | `TrialRow` | `source_total` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 113 | `count_qualification.py` | `KindSummary` | `max_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 114 | `count_source.py` | `CountSourceRecord` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 115 | `count_source_counter.py` | `_CountWire` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 116 | `deterministic_composite.py` | `CompositeProvenance` | `png_compress_level` | `MAX_PNG_COMPRESS_LEVEL` | `ge=0` | protocol-bound | keep | R7 |
| 117 | `editor_contracts.py` | `DenoiseSchedule` | `effective_strength` | `1` | `gt=0` | protocol-bound | keep | R7 |
| 118 | `editor_contracts.py` | `EditRequest` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 119 | `editor_contracts.py` | `EditRequest` | `preservation` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R33 |
| 120 | `editor_smoke.py` | `QualificationCaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 121 | `editor_smoke.py` | `QualificationCaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 122 | `editor_smoke.py` | `QualificationCaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 123 | `flux2_operations.py` | `FluxGlobalEditSettings` | `guidance_scale` | `1.0` | `ge=1.0` | artifact-bound | keep | R16 |
| 124 | `flux2_private_http.py` | `HttpInput` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 125 | `flux2_private_http.py` | `HttpSentReference` | `order_index` | `FLUX2_KLEIN_MAX_REFERENCE_IMAGES - 1` | `ge=0` | artifact-bound | keep | R16 |
| 126 | `flux2_private_http.py` | `HttpReferenceCapRefusal` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R34 |
| 127 | `flux2_private_http.py` | `HttpReferenceCase` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 128 | `flux2_private_http.py` | `HttpReferenceCase` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R34 |
| 129 | `flux2_private_http.py` | `FluxHttpReport` | `exercised_reference_count` | `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | `ge=0` | artifact-bound | keep | R16 |
| 130 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_admitted` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 131 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_completed` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 132 | `flux2_private_http.py` | `HttpReferenceCase` | `reference_sha256s` | `max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | - | artifact-bound | keep | R35 |
| 133 | `flux2_private_http.py` | `HttpReferenceCase` | `sent_references` | `max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | - | artifact-bound | keep | R35 |
| 134 | `flux2_smoke.py` | `Flux2CaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 135 | `flux2_smoke.py` | `Flux2CaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 136 | `flux2_smoke.py` | `Flux2CaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 137 | `flux2_smoke.py` | `Flux2CallEvidence` | `batch_size` | `2` | `ge=1` | protocol-bound | keep | R36 |
| 138 | `gemini_editor.py` | `GeminiEditorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R16 |
| 139 | `gemini_editor.py` | `GeminiEditorSettings` | `max_safe_transport_attempts` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 140 | `gemini_flash_lite_planner.py` | `GeminiFlashLitePlannerSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 141 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `max_calls` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 142 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `color_distance` | `MAX_COLOR_DISTANCE` | `gt=0.0` | protocol-bound | keep | R7 |
| 143 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R37 |
| 144 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_ab_margin` | `1.0` | `gt=0.0` | protocol-bound | keep | R37 |
| 145 | `gemini_reference_smoke.py` | `ReferenceCall` | `changed_slot` | `SLOT_COUNT` | `ge=1` | protocol-bound | keep | R2 |
| 146 | `gemini_reference_smoke.py` | `ReferenceCall` | `sequence_number` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 147 | `gemini_reference_smoke.py` | `ReferenceCall` | `attempt_count` | `1` | `ge=0` | protocol-bound | keep | R2 |
| 148 | `gemini_reference_smoke.py` | `SlotComparison` | `slot` | `SLOT_COUNT` | `ge=1` | protocol-bound | keep | R2 |
| 149 | `gemini_reference_smoke.py` | `SlotComparison` | `changed_region_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 150 | `gemini_reference_smoke.py` | `SlotComparison` | `changed_region_counterfactual` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 151 | `gemini_reference_smoke.py` | `SlotComparison` | `baseline_region_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 152 | `gemini_reference_smoke.py` | `SlotComparison` | `other_regions_min_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 153 | `gemini_reference_smoke.py` | `SlotComparison` | `other_regions_min_margin` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 154 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `ledger_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 155 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `ledger_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 156 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `ledger_used_before` | `len(CASE_IDS)` | `ge=0` | protocol-bound | keep | R2 |
| 157 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `ledger_used_after` | `6` | `ge=1` | protocol-bound | keep | R2 |
| 158 | `gemini_smoke.py` | `GeminiCallEvidence` | `attempt_number` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 159 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_max` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 160 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND - 1` | `ge=0` | artifact-bound | keep | R6 |
| 161 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 162 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_max` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R6 |
| 163 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 164 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_this_run` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R6 |
| 165 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R6 |
| 166 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `clients_created` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R6 |
| 167 | `gemini_vlm_settings.py` | `GeminiVlmSettings` | `day_window_seconds` | `_DAY_WINDOW_BOUND` | `ge=1` | artifact-bound | keep | R38 |
| 168 | `gemini_vlm_settings.py` | `GeminiVlmSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 169 | `generation_references.py` | `GenerationAllocationRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 170 | `generation_references.py` | `GenerationAllocationRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 171 | `generation_references.py` | `GenerationReferenceRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 172 | `generation_references.py` | `GenerationReferenceRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 173 | `generation_references.py` | `GenerationReferenceRecord` | `license_id` | `max_length=512` | - | protocol-bound | keep | R39 |
| 174 | `generation_references.py` | `GenerationReferenceRecord` | `rights_holder` | `max_length=1024` | - | protocol-bound | keep | R40 |
| 175 | `generation_references.py` | `GenerationReferenceRecord` | `attribution_duties` | `max_length=32` | - | protocol-bound | keep | R41 |
| 176 | `generation_registry.py` | `ProductCountSettings` | `default` | `PRODUCT_N_SANITY_BOUND` | `ge=1` | protocol-bound | keep | R28 |
| 177 | `generation_registry.py` | `GeminiGeneratorSettings` | `max_transport_attempts` | `GEMINI_CALL_BUDGET_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 178 | `generation_registry.py` | `GeminiGeneratorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R16 |
| 179 | `global_structure_metrics.py` | `<module>` | `UnitFraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 180 | `image_generation.py` | `GenerationEncodingSettings` | `png_compress_level` | `9` | `ge=0` | protocol-bound | keep | R7 |
| 181 | `image_generation.py` | `GenerationEncodingSettings` | `jpeg_quality` | `100` | `ge=1` | protocol-bound | keep | R7 |
| 182 | `image_generation.py` | `GenerationEncodingSettings` | `webp_quality` | `100.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 183 | `image_generation.py` | `GenerationEncodingSettings` | `webp_method` | `6` | `ge=0` | protocol-bound | keep | R7 |
| 184 | `image_generation.py` | `GenerationSettings` | `max_seed` | `SEED_LIMIT` | `ge=0` | protocol-bound | keep | R4 |
| 185 | `image_generation.py` | `FluxGenerationSettings` | `min_seed` | `SEED_LIMIT` | `ge=0` | protocol-bound | keep | R4 |
| 186 | `knowledge_auto_bundles.py` | `AutoThresholdSet` | `min_dense_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 187 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 188 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `dense` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 189 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `lexical` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 190 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 191 | `knowledge_auto_bundles.py` | `AutoBundleDrop` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 192 | `knowledge_auto_bundles.py` | `AutoBundleDrop` | `fusion_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 193 | `knowledge_contracts.py` | `NormalizedRegionBox` | `x0` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 194 | `knowledge_contracts.py` | `NormalizedRegionBox` | `y0` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 195 | `knowledge_contracts.py` | `NormalizedRegionBox` | `x1` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 196 | `knowledge_contracts.py` | `NormalizedRegionBox` | `y1` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 197 | `knowledge_curator_import.py` | `CuratorImportProfile` | `pin_min_length` | `PIN_MAX_CHARS` | `ge=PIN_MIN_LENGTH_FLOOR` | safety-bound | keep | R42 |
| 198 | `knowledge_store.py` | `KnowledgeStoreLimits` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 199 | `merged_concept_evidence.py` | `MergedEscalation` | `claude_calls` | `MAX_ESCALATION_CALLS` | `ge=0` | protocol-bound | keep | R17 |
| 200 | `method_comparison.py` | `ComparisonSpec` | `target_percentile` | `100` | `ge=1` | protocol-bound | keep | R43 |
| 201 | `observation_audit.py` | `<module>` | `_Coordinate` | `PLACEMENT_COORDINATE_SCALE` | `ge=0` | protocol-bound | keep | R3 |
| 202 | `observation_audit.py` | `_reply_model` | `fields` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R3 |
| 203 | `observation_audit.py` | `_reply_model` | `fields` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 204 | `preservation_calibration.py` | `<module>` | `UnitFloat` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 205 | `preservation_label_kit.py` | `LabelRoundConfig` | `selection_seed` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R4 |
| 206 | `preservation_metric.py` | `<module>` | `UnitRatio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 207 | `preservation_metric.py` | `PreservationMetricParameters` | `registration_min_overlap_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 208 | `preservation_metric.py` | `PreservationMetricParameters` | `max_colour_gain_deviation` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 209 | `preservation_metric.py` | `PreservationMetricParameters` | `max_colour_offset` | `255.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 210 | `preservation_metric.py` | `PreservationMetricParameters` | `min_tile_exterior_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 211 | `preservation_metric.py` | `PreservationMetricParameters` | `min_measured_exterior_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 212 | `prompts.py` | `PromptParseLimits` | `max_nesting` | `256` | `ge=1` | safety-bound | keep | R11 |
| 213 | `qwen21_qualification.py` | `Qwen21PositionBudgetEvidence` | `condition_count` | `1 + QWEN21_MAX_REFERENCE_IMAGES` | `ge=1` | artifact-bound | keep | R16 |
| 214 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 215 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 216 | `qwen21_qualification.py` | `Qwen21HttpCandidate` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 217 | `qwen21_qualification.py` | `Qwen21HttpReport` | `exercised_reference_count` | `9` | `ge=0` | protocol-bound | keep | R2 |
| 218 | `qwen21_qualification.py` | `Qwen21HttpReport` | `scheduler_admitted` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 219 | `qwen21_qualification.py` | `Qwen21HttpReport` | `scheduler_completed` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 220 | `reference_downscale.py` | `SentReferenceRecord` | `max_pixels` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R44 |
| 221 | `reference_retrieval.py` | `HybridRetrievalSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R6 |
| 222 | `reference_retrieval.py` | `RetrievedReference` | `lexical_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 223 | `reference_retrieval.py` | `RetrievedReference` | `dense_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 224 | `reference_retrieval.py` | `RetrievedReference` | `fusion_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 225 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `unmatched_excerpt_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R18 |
| 226 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `uncovered_word_segment_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R18 |
| 227 | `requirement_ledger.py` | `PlannerDetailItem` | `excerpt_length` | `MAX_LEDGER_TEXT` | `ge=1` | protocol-bound | keep | R45 |
| 228 | `resource_envelope.py` | `HostResourceEvidence` | `total_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 229 | `resource_envelope.py` | `HostResourceEvidence` | `available_bytes` | `MAX_CAPACITY_BYTES` | `ge=0` | artifact-bound | keep | R6 |
| 230 | `resource_envelope.py` | `HostResourceEvidence` | `requested_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 231 | `resource_envelope.py` | `HostResourceEvidence` | `effective_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 232 | `resource_envelope.py` | `HostResourceEvidence` | `per_worker_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 233 | `resource_envelope.py` | `DeviceResourceEvidence` | `total_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 234 | `resource_envelope.py` | `DeviceResourceEvidence` | `available_bytes` | `MAX_CAPACITY_BYTES` | `ge=0` | artifact-bound | keep | R6 |
| 235 | `resource_envelope.py` | `DeviceResourceEvidence` | `requested_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 236 | `resource_envelope.py` | `DeviceResourceEvidence` | `effective_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 237 | `resource_envelope.py` | `ResourceEnvelopeEvidence` | `effective_device_vram_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R6 |
| 238 | `result_gate.py` | `FinalResultDecision` | `advisory_check_ids` | `max_length=MAX_GATE_ADVISORY_CHECK_IDS` | - | protocol-bound | keep | R46 |
| 239 | `reviewed_placement.py` | `PlacementEdit` | `index` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 240 | `reviewed_placement.py` | `PlacementProposal` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 241 | `reviewed_placement.py` | `PlacementSourceAttestation` | `required_total` | `MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES` | `ge=1` | protocol-bound | keep | R3 |
| 242 | `reviewed_placement.py` | `PlacementFinalCountAttestation` | `candidate_ordinal` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 243 | `sam3_contracts.py` | `NormalizedBox` | `x0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 244 | `sam3_contracts.py` | `NormalizedBox` | `y0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 245 | `sam3_contracts.py` | `NormalizedBox` | `x1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 246 | `sam3_contracts.py` | `NormalizedBox` | `y1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 247 | `sam3_contracts.py` | `SamQuery` | `max_candidates` | `SAM_QUERY_MAX_CANDIDATES` | `ge=1` | protocol-bound | keep | R24 |
| 248 | `sam3_contracts.py` | `SamCandidate` | `score` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 249 | `sam3_contracts.py` | `SamThresholds` | `instance_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 250 | `sam3_contracts.py` | `SamThresholds` | `mask_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 251 | `sam_count_dump_records.py` | `<module>` | `UnitScore` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 252 | `sam_count_route.py` | `SamImageCount` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R3 |
| 253 | `sam_count_sweep_profile.py` | `DumpSettings` | `max_candidates` | `128` | `ge=1` | protocol-bound | keep | R24 |
| 254 | `sam_count_sweep_profile.py` | `DedupeSetting` | `threshold` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 255 | `support_preview.py` | `CountSelectionApproval` | `selection_count` | `128` | `ge=1` | protocol-bound | keep | R2 |
| 256 | `technical_verifier.py` | `<module>` | `UnitRatio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 257 | `technical_verifier.py` | `TechnicalVerificationRequest` | `pixel_change_threshold` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 258 | `vast_host.py` | `_fraction` | `number` | `maximum=1.0` | - | protocol-bound | keep | R47 |
| 259 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R48 |
| 260 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R48 |
| 261 | `vast_remote.py` | `_parse_step` | `count` | `maximum=MAX_PROBE_INPUT_IMAGES` | - | safety-bound | keep | R49 |
| 262 | `visual_verifier.py` | `VerificationRequirementInput` | `count_merged_change` | `-2` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R2 |
| 263 | `visual_verifier.py` | `VerificationCountSource` | `count` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R3 |
| 264 | `vlm_selection.py` | `PromptEnhancementSettings` | `calls_per_request` | `ENHANCER_REWRITE_CALLS` | `ge=ENHANCER_REWRITE_CALLS` | protocol-bound | keep | R50 |
| 265 | `vlm_selection.py` | `PromptEnhancementSettings` | `verification_calls_per_request` | `ENHANCER_LEDGER_CALLS` | `ge=ENHANCER_LEDGER_CALLS` | protocol-bound | keep | R51 |
| 266 | `wp8_contracts.py` | `GenerationSettings` | `case_seeds` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R4 |
| 267 | `wp8_contracts.py` | `GenerationSettings` | `supplement_seeds` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R4 |
| 268 | `wp8_contracts.py` | `DilationSettings` | `defect_min_score` | `4` | `ge=1` | protocol-bound | keep | R7 |
| 269 | `wp8_contracts.py` | `ScoringSettings` | `pm_sample_seed` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R4 |
| 270 | `wp8_contracts.py` | `WP8Rubric` | `semantic_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 271 | `wp8_contracts.py` | `WP8Rubric` | `preservation_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 272 | `wp8_contracts.py` | `WP8Rubric` | `naturalness_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 273 | `wp8_contracts.py` | `RowRecord` | `generation_calls` | `1` | `ge=0` | protocol-bound | keep | R2 |
| 274 | `wp8_contracts.py` | `ScoreRecord` | `semantic` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 275 | `wp8_contracts.py` | `ScoreRecord` | `preservation` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 276 | `wp8_contracts.py` | `ScoreRecord` | `naturalness` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 277 | `wp8_contracts.py` | `ScoreRecord` | `defect_severity` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 278 | `wp8_grounding.py` | `GroundingAnnotation` | `expected_instances` | `MAX_PROPOSAL_INSTANCES` | `ge=1` | protocol-bound | keep | R18 |
| 279 | `wp8_grounding.py` | `PlacementProposal` | `schema_repairs` | `16` | `ge=0` | protocol-bound | keep | R2 |
| 280 | `config.py` | `KnowledgeImageChannelSettings` | `min_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 281 | `count_qualification.py` | `ClaimLabel` | `expected_total` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R52 |
| 282 | `count_reading_carrier.py` | `CountReadingApproval` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R52 |
| 283 | `count_reading_carrier.py` | `CountReadingApproval` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R52 |
| 284 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `image_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 285 | `reference_image_channel.py` | `ImageChannelThresholds` | `min_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R53 |
| 286 | `requirement_ledger.py` | `<module>` | `_OptionalCountValue` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R52 |
| 287 | `requirement_ledger.py` | `<module>` | `_OptionalImageIndex` | `MAX_FIELD_IMAGE_INDEX` | `ge=1` | protocol-bound | keep | R52 |
| 288 | `requirement_ledger.py` | `LanguageCountRecord` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R52 |
| 289 | `requirement_ledger.py` | `LanguageCountRecord` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R52 |
| 290 | `requirement_ledger.py` | `LanguageImageRecord` | `index` | `MAX_FIELD_IMAGE_INDEX` | `ge=1` | protocol-bound | keep | R52 |
| 291 | `requirement_ledger.py` | `LanguageItemRecord` | `item` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R52 |
| 292 | `test_ui/settings.py` | `UiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R54 |
| 293 | `visual_verifier.py` | `VerificationCountReading` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R52 |
| 294 | `visual_verifier.py` | `VerificationCountReading` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R52 |
| 295 | `config.py` | `CorrectionServiceSettings` | `sam_max_candidates` | `SAM_QUERY_MAX_CANDIDATES` | `ge=1` | protocol-bound | keep | R55 |
| 296 | `knowledge_api.py` | `create_knowledge_app.list_records` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R56 |
| 297 | `knowledge_api.py` | `create_knowledge_app.list_regions` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R56 |
| 298 | `knowledge_api.py` | `create_knowledge_app.list_conflicts` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R56 |
| 299 | `config.py` | `ManagedImagesEditSettings` | `extension_fields` | `max_length=len(get_args(ImagesEditExtensionField))` | - | protocol-bound | keep | R57 |
| 300 | `config.py` | `OpenAIImagesEditorSettings` | `extension_fields` | `max_length=len(get_args(ImagesEditExtensionField))` | - | protocol-bound | keep | R58 |
| 301 | `config.py` | `KnowledgeServicePrincipalSettings` | `scopes` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_SCOPES)` | - | protocol-bound | keep | R59 |
| 302 | `config.py` | `KnowledgeAutoBundleBlobSettings` | `allowed_media_types` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)` | - | protocol-bound | keep | R60 |
| 303 | `config.py` | `CorrectionReferenceKnowledgeSettings` | `allowed_media_types` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)` | - | protocol-bound | keep | R61 |
| 304 | `config.py` | `GenerationReferenceVerificationSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R62 |
| 305 | `config.py` | `GenerationConceptSelectionSettings` | `label` | `max_length=64` | - | protocol-bound | keep | R63 |
| 306 | `config.py` | `GenerationConceptSelectionSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R64 |
| 307 | `config.py` | `GenerationIdentityJudgeSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R65 |
| 308 | `config.py` | `GenerationConceptSelectionSettings` | `prompt_id` | `max_length=128` | - | protocol-bound | keep | R66 |
| 309 | `config.py` | `GenerationConceptSelectionSettings` | `pick_relations` | `max_length=2` | - | protocol-bound | keep | R67 |
| 310 | `config.py` | `ModelMemoryConfirmerSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R68 |
| 311 | `config.py` | `ManagedServiceApiSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R69 |
| 312 | `config.py` | `VisionServiceSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R70 |
| 313 | `config.py` | `LocalEditorSettings` | `model_family` | `max_length=128` | - | artifact-bound | keep | R71 |
| 314 | `config.py` | `LocalEditorSettings` | `model_variant` | `max_length=128` | - | artifact-bound | keep | R71 |
| 315 | `config.py` | `LocalEditorSettings` | `model_task` | `max_length=128` | - | artifact-bound | keep | R71 |
| 316 | `config.py` | `LocalEditorSettings` | `model_primary_format` | `max_length=128` | - | artifact-bound | keep | R71 |
| 317 | `config.py` | `LocalEditorSettings` | `model_quantization_profile` | `max_length=128` | - | artifact-bound | keep | R72 |
| 318 | `config.py` | `OpenAIImagesEditorSettings.reject_unsafe_raw_model_identity` | `-` | `max_length=128` | - | protocol-bound | keep | R73 |
| 319 | `config.py` | `EditorServiceSelectionSettings` | `model_id` | `max_length=128` | - | protocol-bound | keep | R74 |
| 320 | `config.py` | `SqliteRuntimeIdentity` | `distribution_version` | `max_length=64` | - | safety-bound | keep | R75 |
| 321 | `config.py` | `SqliteRuntimeIdentity` | `sqlite_source_id` | `max_length=256` | - | safety-bound | keep | R75 |
| 322 | `config.py` | `RequirementPlannerSettings` | `chain` | `max_length=PLANNER_CHAIN_MAX_MEMBERS` | - | protocol-bound | keep | R76 |
| 323 | `config.py` | `KnowledgeImportSettings` | `allowed_media_types` | `max_length=len(KNOWLEDGE_IMPORT_MEDIA_TYPES)` | - | protocol-bound | keep | R77 |
| 324 | `config.py` | `KnowledgeEmbeddingSettings` | `query_prompt_name` | `max_length=64` | - | artifact-bound | keep | R78 |
| 325 | `config.py` | `KnowledgeEmbeddingSettings` | `document_prompt_name` | `max_length=64` | - | artifact-bound | keep | R79 |
| 326 | `config.py` | `KnowledgeEmbeddingSettings` | `modalities` | `max_length=len(get_args(EmbeddingModality))` | - | protocol-bound | keep | R80 |
| 327 | `config.py` | `KnowledgeEmbeddingSettings` | `allowed_image_media_types` | `max_length=len(EMBEDDING_IMAGE_MEDIA_TYPES)` | - | protocol-bound | keep | R81 |
| 328 | `config.py` | `KnowledgeApiSettings` | `development_actor_id` | `max_length=128` | - | protocol-bound | keep | R82 |
| 329 | `config.py` | `KnowledgeApiSettings` | `gateway_actor_id` | `max_length=128` | - | protocol-bound | keep | R83 |
| 330 | `config.py` | `CorrectionServiceSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R84 |
| 331 | `config.py` | `CorrectionServiceSettings` | `development_actor_id` | `max_length=128` | - | protocol-bound | keep | R85 |
| 332 | `config.py` | `CorrectionServiceSettings` | `gateway_actor_id` | `max_length=128` | - | protocol-bound | keep | R85 |
| 333 | `config.py` | `SamCountRouteSettings` | `concept_provider_id` | `max_length=64` | - | protocol-bound | keep | R86 |
| 334 | `config.py` | `GenerationDinoClientSettings` | `model` | `max_length=256` | - | protocol-bound | keep | R87 |
| 335 | `config.py` | `GenerationCorrectionSettings` | `provider_profile_id` | `max_length=128` | - | protocol-bound | keep | R88 |
| 336 | `config.py` | `ConceptRetrievalClientSettings` | `base_url` | `max_length=2048` | - | safety-bound | keep | R89 |
| 337 | `config.py` | `ConceptRetrievalClientSettings` | `api_key_file` | `max_length=4096` | - | safety-bound | keep | R89 |
| 338 | `test_ui/settings.py` | `ProfileSettings` | `generator_id` | `max_length=128` | - | protocol-bound | keep | R90 |
| 339 | `test_ui/settings.py` | `ProfileSettings` | `aspect_ratio` | `max_length=32` | - | protocol-bound | keep | R91 |
| 340 | `test_ui/settings.py` | `ProfileSettings` | `size` | `max_length=32` | - | protocol-bound | keep | R92 |
| 341 | `test_ui/settings.py` | `ProfileSettings` | `edit_provider_profile_id` | `max_length=128` | - | protocol-bound | keep | R93 |
| 342 | `requirement_ledger.py` | `PlannerAttemptDetail` | `negative_target_from_repair` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R94 |
| 343 | `requirement_ledger.py` | `PlannerAttemptDetail` | `dropped_non_visual` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R95 |
| 344 | `vlm_selection.py` | `SameIntentSettings` | `max_calls_per_job` | `CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 345 | `named_edit_manifest.py` | `NamedEditSettings` | `approvals` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R96 |
| 346 | `named_edit_manifest.py` | `NamedEditManifest` | `jobs` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R96 |
| 347 | `codex_edit_verification.py` | `CodexIntakeIndex` | `rows` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R96 |
| 348 | `config.py` | `OcrCloudReaderSettings` | `max_calls` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R6 |
| 349 | `mistral_multimodal_embedding_artifacts.py` | `VerifiedMistralSnapshot.read` | `-` | `max_bytes=entry.size_bytes` | - | artifact-bound | keep | R97 |
| 350 | `mistral_multimodal_embedding_artifacts.py` | `_SnapshotManifest` | `archives` | `max_length=0` | - | artifact-bound | keep | R98 |
| 351 | `mistral_multimodal_embedding_artifacts.py` | `open_mistral_snapshot` | `encoded` | `max_bytes=_MAX_MANIFEST_BYTES` | - | safety-bound | keep | R99 |
| 352 | `audit_plan.py` | `<module>` | `BoundedText` | `max_length=MAX_SHORT_TEXT` | - | protocol-bound | keep | R1 |
| 353 | `audit_plan.py` | `<module>` | `LongText` | `max_length=MAX_LONG_TEXT` | - | protocol-bound | keep | R1 |
| 354 | `audit_plan.py` | `EditOperation` | `preserve_content` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 355 | `audit_plan.py` | `EditOperation` | `reference_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 356 | `audit_plan.py` | `EditOperation` | `region_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 357 | `audit_plan.py` | `EditOperation` | `requirement_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 358 | `audit_plan.py` | `EditOperation` | `target_entity_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 359 | `audit_plan.py` | `RegionProposal` | `target_entity_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 360 | `audit_plan.py` | `RegionProposal` | `target_quotes` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 361 | `audit_plan.py` | `Requirement` | `depends_on` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 362 | `audit_plan.py` | `_PlanData` | `edits` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 363 | `audit_plan.py` | `_PlanData` | `entities` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 364 | `audit_plan.py` | `_PlanData` | `knowledge_decisions` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 365 | `audit_plan.py` | `_PlanData` | `open_questions` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 366 | `audit_plan.py` | `_PlanData` | `regions` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 367 | `audit_plan.py` | `_PlanData` | `requirements` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 368 | `audit_plan.py` | `_PlanData` | `retrieval_requests` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 369 | `audit_receipt.py` | `AuditCallRecord` | `answering_model_id` | `max_length=256` | - | safety-bound | keep | R100 |
| 370 | `audit_receipt.py` | `AuditCallRecord` | `prompt_revision` | `max_length=128` | - | protocol-bound | keep | R101 |
| 371 | `audit_receipt.py` | `AuditCallRecord` | `response_artifact_relative_path` | `max_length=2048` | - | safety-bound | keep | R102 |
| 372 | `audit_receipt.py` | `AuditCallRecord` | `stage` | `max_length=64` | - | protocol-bound | keep | R103 |
| 373 | `audit_receipt.py` | `AuditExecutionReceiptV2` | `model_id` | `max_length=256` | - | safety-bound | keep | R104 |
| 374 | `audit_service.py` | `QwenAuditExecutionReceipt` | `model_id` | `max_length=256` | - | safety-bound | keep | R105 |
| 375 | `audit_service.py` | `QwenAuditExecutionReceipt` | `response_artifact_relative_path` | `max_length=2048` | - | safety-bound | keep | R106 |
| 376 | `auto_reference_judge_receipt.py` | `JudgeCallRecord` | `answering_model_id` | `max_length=256` | - | safety-bound | keep | R107 |
| 377 | `auto_reference_judge_receipt.py` | `JudgeCallRecord` | `prompt_revision` | `max_length=128` | - | protocol-bound | keep | R108 |
| 378 | `auto_reference_judge_receipt.py` | `JudgeExecutionReceipt` | `model_id` | `max_length=256` | - | safety-bound | keep | R109 |
| 379 | `automatic_placement.py` | `AutomaticPlacementRecord` | `additional_kinds` | `max_length=MAX_PLAN_KINDS - 1` | - | protocol-bound | keep | R110 |
| 380 | `automatic_placement.py` | `AutomaticPlacementRecord` | `boxes` | `max_length=MAX_PLAN_KINDS * COUNT_VALUE_MAX` | - | protocol-bound | keep | R111 |
| 381 | `b3_cluster_smoke.py` | `ProbeSettings` | `prompt` | `max_length=512` | - | protocol-bound | keep | R112 |
| 382 | `concept_pool_contracts.py` | `ConceptPoolRequest` | `text` | `max_length=MAX_WIRE_TEXT_CHARACTERS` | - | protocol-bound | keep | R113 |
| 383 | `concept_pool_contracts.py` | `ConceptPoolResponse` | `pool` | `max_length=MAX_WIRE_POOL_CONCEPTS` | - | protocol-bound | keep | R114 |
| 384 | `concept_pool_contracts.py` | `ConceptPoolResponse` | `restored_text` | `max_length=MAX_WIRE_TEXT_CHARACTERS` | - | protocol-bound | keep | R115 |
| 385 | `concept_pool_contracts.py` | `PoolConceptWire` | `asset_ids` | `max_length=MAX_WIRE_ASSET_IDS` | - | protocol-bound | keep | R116 |
| 386 | `concept_pool_contracts.py` | `PoolConceptWire` | `description` | `max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS` | - | protocol-bound | keep | R117 |
| 387 | `concept_pool_contracts.py` | `PoolConceptWire` | `name` | `max_length=MAX_WIRE_NAME_CHARACTERS` | - | protocol-bound | keep | R118 |
| 388 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `asset_ids` | `max_length=MAX_WIRE_ASSET_IDS` | - | protocol-bound | keep | R119 |
| 389 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `description` | `max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS` | - | protocol-bound | keep | R120 |
| 390 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `mention_spans` | `max_length=MAX_WIRE_SPANS` | - | protocol-bound | keep | R121 |
| 391 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `name` | `max_length=MAX_WIRE_NAME_CHARACTERS` | - | protocol-bound | keep | R122 |
| 392 | `concept_retrieval_contracts.py` | `ConceptRetrievalRequest` | `text` | `max_length=MAX_WIRE_TEXT_CHARACTERS` | - | protocol-bound | keep | R123 |
| 393 | `concept_retrieval_contracts.py` | `ConceptRetrievalResponse` | `concepts` | `max_length=256` | - | protocol-bound | keep | R124 |
| 394 | `concept_selection_schema.py` | `<module>` | `AssetId` | `max_length=256` | - | protocol-bound | keep | R125 |
| 395 | `concept_selection_schema.py` | `<module>` | `AssetList` | `max_length=MAX_RECORD_ASSETS` | - | protocol-bound | keep | R126 |
| 396 | `concept_selection_schema.py` | `ConceptSelectionRecord` | `keywords` | `max_length=MAX_RECORD_ROWS` | - | protocol-bound | keep | R127 |
| 397 | `concept_selection_schema.py` | `ContextRecord` | `reason` | `max_length=64` | - | protocol-bound | keep | R128 |
| 398 | `concept_selection_schema.py` | `KeywordRecord` | `bound_records` | `max_length=MAX_RECORD_ROWS` | - | protocol-bound | keep | R129 |
| 399 | `concept_selection_schema.py` | `KeywordRecord` | `candidates` | `max_length=MAX_RECORD_ROWS` | - | protocol-bound | keep | R130 |
| 400 | `concept_selection_schema.py` | `KeywordRecord` | `query` | `max_length=MAX_RECORD_TEXT` | - | protocol-bound | keep | R131 |
| 401 | `concept_selection_schema.py` | `KeywordRecord` | `reading` | `max_length=MAX_RECORD_TEXT` | - | protocol-bound | keep | R132 |
| 402 | `contracts.py` | `<module>` | `RegistryId` | `max_length=128` | - | protocol-bound | keep | R133 |
| 403 | `contracts.py` | `<module>` | `Sha256Digest` | `max_length=64` | - | protocol-bound | keep | R134 |
| 404 | `contracts.py` | `PromptEvidenceIdentity` | `content_type` | `max_length=256` | - | protocol-bound | keep | R135 |
| 405 | `contracts.py` | `PromptEvidenceIdentity` | `parser_name` | `max_length=256` | - | protocol-bound | keep | R136 |
| 406 | `contracts.py` | `PromptEvidenceIdentity` | `parser_revision` | `max_length=128` | - | protocol-bound | keep | R137 |
| 407 | `contracts.py` | `_CorrectionRequestBase` | `output_dir` | `max_length=4096` | - | safety-bound | keep | R138 |
| 408 | `correction_api.py` | `CorrectionExecutionReceipt` | `final_status` | `max_length=64` | - | protocol-bound | keep | R139 |
| 409 | `correction_api.py` | `CorrectionExecutionReceipt` | `reason_codes` | `max_length=128` | - | protocol-bound | keep | R140 |
| 410 | `correction_api.py` | `CorrectionExecutionReceipt` | `replay_disposition` | `max_length=64` | - | protocol-bound | keep | R141 |
| 411 | `correction_api.py` | `CorrectionExecutionReceipt` | `terminal_stage` | `max_length=64` | - | protocol-bound | keep | R142 |
| 412 | `correction_api.py` | `CorrectionExecutionReceipt` | `visual_evidence_source` | `max_length=64` | - | protocol-bound | keep | R143 |
| 413 | `correction_http_client.py` | `CorrectionHttpClientSettings` | `api_key_file` | `max_length=4096` | - | protocol-bound | keep | R144 |
| 414 | `correction_http_client.py` | `CorrectionHttpClientSettings` | `expected_service_id` | `max_length=128` | - | protocol-bound | keep | R145 |
| 415 | `correction_jobs_api.py` | `CorrectionUserMaskPart` | `media_type` | `max_length=64` | - | safety-bound | keep | R146 |
| 416 | `correction_jobs_api.py` | `CorrectionUserMaskPart` | `role` | `max_length=32` | - | safety-bound | keep | R147 |
| 417 | `correction_pipeline.py` | `CompositeRecord` | `reviewed_support_mask_png` | `max_length=MAX_MASK_IMAGE_BYTES` | - | protocol-bound | keep | R148 |
| 418 | `correction_pipeline.py` | `CompositeRecord` | `support_mask_png` | `max_length=MAX_MASK_IMAGE_BYTES` | - | protocol-bound | keep | R149 |
| 419 | `correction_pipeline.py` | `CompositeRecord` | `dilation_clip_png` | `max_length=MAX_MASK_IMAGE_BYTES` | - | protocol-bound | keep | R150 |
| 420 | `correction_pipeline.py` | `CorrectionPipelineInput` | `auto_reference_assignments` | `max_length=512` | - | protocol-bound | keep | R151 |
| 421 | `correction_pipeline.py` | `CorrectionPipelineInput` | `dropped_edit_ids` | `max_length=512` | - | protocol-bound | keep | R152 |
| 422 | `correction_pipeline.py` | `CorrectionPipelineInput` | `dropped_requirement_ids` | `max_length=512` | - | protocol-bound | keep | R153 |
| 423 | `correction_pipeline.py` | `CorrectionPipelineInput` | `object_fit` | `max_length=512` | - | protocol-bound | keep | R154 |
| 424 | `correction_pipeline.py` | `CorrectionPipelineInput` | `relation_envelopes` | `max_length=1` | - | protocol-bound | keep | R155 |
| 425 | `correction_pipeline.py` | `CorrectionPipelineInput` | `requirements` | `max_length=512` | - | protocol-bound | keep | R156 |
| 426 | `correction_pipeline.py` | `CorrectionPipelineResult` | `dropped_edit_ids` | `max_length=512` | - | protocol-bound | keep | R157 |
| 427 | `correction_pipeline.py` | `CorrectionPipelineResult` | `object_fit` | `max_length=512` | - | protocol-bound | keep | R158 |
| 428 | `correction_pipeline.py` | `CorrectionPipelineResult` | `reason_codes` | `max_length=MAX_PIPELINE_REASONS` | - | protocol-bound | keep | R159 |
| 429 | `correction_pipeline.py` | `CorrectionPipelineResult` | `relation_envelopes` | `max_length=1` | - | protocol-bound | keep | R160 |
| 430 | `correction_pipeline.py` | `CorrectionPipelineResult` | `stage_timings` | `max_length=32` | - | protocol-bound | keep | R161 |
| 431 | `correction_pipeline.py` | `PipelineReplayKey` | `prompt_revision` | `max_length=32` | - | protocol-bound | keep | R162 |
| 432 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `actor_id` | `max_length=128` | - | protocol-bound | keep | R163 |
| 433 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `authorization_id` | `max_length=128` | - | protocol-bound | keep | R164 |
| 434 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `capability_id` | `max_length=128` | - | protocol-bound | keep | R165 |
| 435 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R166 |
| 436 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `job_id` | `max_length=128` | - | protocol-bound | keep | R167 |
| 437 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `reference_images` | `max_length=64` | - | protocol-bound | keep | R168 |
| 438 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `reviewer_id` | `max_length=128` | - | protocol-bound | keep | R169 |
| 439 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `service_id` | `max_length=128` | - | protocol-bound | keep | R170 |
| 440 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `capability_id` | `max_length=128` | - | protocol-bound | keep | R171 |
| 441 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `child_idempotency_key` | `max_length=128` | - | protocol-bound | keep | R172 |
| 442 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `child_job_id` | `max_length=128` | - | protocol-bound | keep | R173 |
| 443 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `explicit_reference_ids` | `max_length=64` | - | protocol-bound | keep | R174 |
| 444 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `lineage_id` | `max_length=128` | - | protocol-bound | keep | R175 |
| 445 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `parent_actor_id` | `max_length=128` | - | protocol-bound | keep | R176 |
| 446 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `parent_job_id` | `max_length=128` | - | protocol-bound | keep | R177 |
| 447 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `planner_model_id` | `max_length=128` | - | protocol-bound | keep | R178 |
| 448 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `planner_provider_id` | `max_length=128` | - | protocol-bound | keep | R179 |
| 449 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `reviewer_id` | `max_length=128` | - | protocol-bound | keep | R180 |
| 450 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `service_id` | `max_length=128` | - | protocol-bound | keep | R181 |
| 451 | `correction_review_operator.py` | `_ReferenceImageFile` | `image_id` | `max_length=128` | - | protocol-bound | keep | R182 |
| 452 | `correction_review_operator.py` | `_ReferenceImageFile` | `reference_asset_id` | `max_length=128` | - | protocol-bound | keep | R183 |
| 453 | `correction_review_operator.py` | `_SupportDecisionFile` | `evidence_id` | `max_length=128` | - | protocol-bound | keep | R184 |
| 454 | `correction_review_operator.py` | `_SupportDecisionFile` | `relation_envelopes` | `max_length=8` | - | protocol-bound | keep | R185 |
| 455 | `correction_review_operator.py` | `_SupportDecisionFile` | `reviewed_by` | `max_length=128` | - | protocol-bound | keep | R186 |
| 456 | `correction_review_operator.py` | `_SupportDecisionFile` | `source_image_id` | `max_length=128` | - | protocol-bound | keep | R187 |
| 457 | `correction_review_operator.py` | `record_placement_final_count` | `attestation` | `max_bytes=_proposal_metadata_limit(composition.resolved)` | - | protocol-bound | keep | R188 |
| 458 | `count_qualification.py` | `CountVerifierSet` | `cases` | `max_length=MAX_COUNT_QUALIFICATION_CASES` | - | protocol-bound | keep | R189 |
| 459 | `count_qualification.py` | `QualificationSummary` | `kinds` | `max_length=2` | - | protocol-bound | keep | R190 |
| 460 | `count_reading_carrier.py` | `CountReadingApproval` | `noun_quote` | `max_length=MAX_LEDGER_TEXT` | - | protocol-bound | keep | R191 |
| 461 | `count_removal.py` | `_SelectionWire` | `remove` | `max_length=128` | - | protocol-bound | keep | R192 |
| 462 | `count_source.py` | `CountSourceRecord` | `entity_text` | `max_length=_SAM_TEXT_MAX` | - | protocol-bound | keep | R193 |
| 463 | `deterministic_composite.py` | `CompositeProvenance` | `color_chunks` | `max_length=4` | - | protocol-bound | keep | R194 |
| 464 | `deterministic_composite.py` | `CompositeProvenance` | `decoder` | `max_length=64` | - | protocol-bound | keep | R195 |
| 465 | `dino_server.py` | `DinoRequest` | `model` | `max_length=256` | - | safety-bound | keep | R196 |
| 466 | `editor_concurrency_smoke.py` | `SdxlServiceConcurrencyReport` | `batches` | `max_length=2` | - | protocol-bound | keep | R197 |
| 467 | `editor_concurrency_smoke.py` | `SdxlServiceConcurrencyReport` | `callers` | `max_length=5` | - | protocol-bound | keep | R198 |
| 468 | `editor_concurrency_smoke.py` | `SdxlServiceConcurrencyReport` | `candidates` | `max_length=3` | - | protocol-bound | keep | R199 |
| 469 | `editor_concurrency_smoke.py` | `ServiceBatchEvidence` | `admitted_monotonic` | `max_length=8` | - | protocol-bound | keep | R200 |
| 470 | `editor_concurrency_smoke.py` | `ServiceBatchEvidence` | `request_ids` | `max_length=8` | - | protocol-bound | keep | R201 |
| 471 | `editor_concurrency_smoke.py` | `ServiceCandidateEvidence` | `candidate_image_id` | `max_length=128` | - | protocol-bound | keep | R202 |
| 472 | `editor_contracts.py` | `EditBinding` | `change_instruction` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R203 |
| 473 | `editor_contracts.py` | `EditRequest` | `regions` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R204 |
| 474 | `editor_contracts.py` | `EditRequest` | `requirements` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R205 |
| 475 | `editor_contracts.py` | `EditRequest` | `transport_prompt` | `max_length=MAX_TRANSPORT_PROMPT` | - | protocol-bound | keep | R206 |
| 476 | `editor_contracts.py` | `EditorReferenceBinding` | `allowed_transfers` | `max_length=128` | - | protocol-bound | keep | R207 |
| 477 | `editor_contracts.py` | `EditorReferenceBinding` | `do_not_transfer` | `max_length=128` | - | protocol-bound | keep | R208 |
| 478 | `editor_contracts.py` | `EditorReferenceBinding` | `region_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R209 |
| 479 | `editor_contracts.py` | `EditorReferenceBinding` | `role_description` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R210 |
| 480 | `editor_contracts.py` | `EditorReferenceBinding` | `subject` | `max_length=MAX_REFERENCE_SUBJECT` | - | protocol-bound | keep | R211 |
| 481 | `editor_contracts.py` | `EditorResult` | `reason_codes` | `max_length=64` | - | protocol-bound | keep | R212 |
| 482 | `editor_contracts.py` | `MaskExecutionEvidence` | `convention` | `max_length=512` | - | protocol-bound | keep | R213 |
| 483 | `editor_contracts.py` | `PreservationBinding` | `text` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R214 |
| 484 | `editor_contracts.py` | `RegionBinding` | `description` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R215 |
| 485 | `editor_contracts.py` | `RequirementBinding` | `text` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R216 |
| 486 | `editor_contracts.py` | `RewrittenIntent` | `text` | `max_length=MAX_TRANSPORT_PROMPT` | - | protocol-bound | keep | R217 |
| 487 | `editor_package_identity.py` | `EditorPackageIdentity` | `manifest_sha256s` | `max_length=4` | - | artifact-bound | keep | R218 |
| 488 | `editor_package_identity.py` | `EditorPackageIdentity` | `model_id` | `max_length=_MAX_ID` | - | protocol-bound | keep | R219 |
| 489 | `editor_package_identity.py` | `EditorPackageIdentity` | `package_id` | `max_length=_MAX_ID` | - | protocol-bound | keep | R220 |
| 490 | `editor_package_identity.py` | `EditorPackageIdentity` | `provider_id` | `max_length=_MAX_ID` | - | protocol-bound | keep | R221 |
| 491 | `editor_package_identity.py` | `EditorPackageIdentity` | `quantization_profile` | `max_length=_MAX_ID` | - | protocol-bound | keep | R222 |
| 492 | `editor_package_identity.py` | `EditorPackageIdentity` | `runtime_revision` | `max_length=_MAX_ID` | - | protocol-bound | keep | R223 |
| 493 | `editor_package_identity.py` | `EditorPackageIdentity` | `source_key_convention` | `max_length=_MAX_ID` | - | protocol-bound | keep | R224 |
| 494 | `editor_smoke.py` | `GpuRuntimeIdentity` | `driver_version` | `max_length=64` | - | protocol-bound | keep | R225 |
| 495 | `editor_smoke.py` | `GpuRuntimeIdentity` | `name` | `max_length=256` | - | protocol-bound | keep | R226 |
| 496 | `editor_smoke.py` | `QualificationCallEvidence` | `case_names` | `max_length=8` | - | protocol-bound | keep | R227 |
| 497 | `editor_smoke.py` | `SdxlRuntimeIdentity` | `torch_cuda_version` | `max_length=64` | - | protocol-bound | keep | R228 |
| 498 | `editor_smoke.py` | `SdxlRuntimeIdentity` | `torch_version` | `max_length=128` | - | protocol-bound | keep | R229 |
| 499 | `embedding_gemma2_artifacts.py` | `_read_verified_json` | `encoded` | `max_bytes=entry.size_bytes` | - | artifact-bound | keep | R230 |
| 500 | `embedding_live_smoke.py` | `EmbeddingLiveSmokeEvidence` | `semantic_pairs` | `max_length=4` | - | protocol-bound | keep | R231 |
| 501 | `embedding_live_smoke.py` | `GpuEnvironmentEvidence` | `name` | `max_length=256` | - | protocol-bound | keep | R232 |
| 502 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `host_os` | `max_length=64` | - | protocol-bound | keep | R233 |
| 503 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `host_release` | `max_length=128` | - | protocol-bound | keep | R234 |
| 504 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `torch_cuda_version` | `max_length=64` | - | protocol-bound | keep | R235 |
| 505 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `torch_version` | `max_length=128` | - | protocol-bound | keep | R236 |
| 506 | `embedding_server.py` | `EmbeddingHttpRequest` | `model` | `max_length=256` | - | safety-bound | keep | R237 |
| 507 | `embedding_server.py` | `create_managed_embedding_app.create_embeddings` | `bind_identity` | `max_length=32` | - | safety-bound | keep | R238 |
| 508 | `embedding_server.py` | `create_managed_embedding_app.create_embeddings` | `input_kind_header` | `max_length=32` | - | safety-bound | keep | R239 |
| 509 | `evaluation_cases.py` | `EvaluationSuite` | `cases` | `max_length=14` | - | artifact-bound | keep | R240 |
| 510 | `evaluation_cases.py` | `RequirementExpectation` | `source_span` | `max_length=4096` | - | protocol-bound | keep | R241 |
| 511 | `evaluation_cases.py` | `RequirementExpectation` | `text` | `max_length=4096` | - | protocol-bound | keep | R242 |
| 512 | `evaluation_cases.py` | `SelectionExpectation` | `description` | `max_length=2048` | - | protocol-bound | keep | R243 |
| 513 | `flux2_private_http.py` | `FluxHttpReport` | `capability_id` | `max_length=128` | - | protocol-bound | keep | R244 |
| 514 | `flux2_private_http.py` | `FluxHttpReport` | `gpu_ids` | `max_length=1` | - | protocol-bound | keep | R245 |
| 515 | `flux2_private_http.py` | `FluxHttpReport` | `managed_service_id` | `max_length=128` | - | protocol-bound | keep | R246 |
| 516 | `flux2_private_http.py` | `FluxHttpReport` | `model_id` | `max_length=128` | - | protocol-bound | keep | R247 |
| 517 | `flux2_private_http.py` | `FluxHttpReport` | `package_id` | `max_length=128` | - | protocol-bound | keep | R248 |
| 518 | `flux2_private_http.py` | `FluxHttpReport` | `provider_id` | `max_length=128` | - | protocol-bound | keep | R249 |
| 519 | `flux2_private_http.py` | `FluxHttpReport` | `route_id` | `max_length=128` | - | protocol-bound | keep | R250 |
| 520 | `flux2_private_http.py` | `FluxHttpReport` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R251 |
| 521 | `flux2_private_http.py` | `_publish_report` | `-` | `max_bytes=MAX_REPORT_BYTES` | - | safety-bound | keep | R252 |
| 522 | `flux2_private_http.py` | `_publish_report` | `-` | `max_bytes=MAX_REPORT_BYTES` | - | safety-bound | keep | R253 |
| 523 | `flux2_private_http.py` | `_validate_reference_case` | `provenance` | `max_bytes=MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R254 |
| 524 | `flux2_private_http.py` | `run_flux_http_qualification` | `-` | `max_bytes=MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R255 |
| 525 | `flux2_private_http.py` | `validate_flux_http_report` | `provenance_bytes` | `max_bytes=MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R256 |
| 526 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `batches` | `max_length=1` | - | protocol-bound | keep | R257 |
| 527 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `callers` | `max_length=2` | - | protocol-bound | keep | R258 |
| 528 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `candidates` | `max_length=2` | - | protocol-bound | keep | R259 |
| 529 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `model_id` | `max_length=128` | - | protocol-bound | keep | R260 |
| 530 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `provider_id` | `max_length=128` | - | protocol-bound | keep | R261 |
| 531 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R262 |
| 532 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceResourceEvidence` | `workers` | `max_length=32` | - | protocol-bound | keep | R263 |
| 533 | `flux2_smoke.py` | `Flux2CallEvidence` | `case_names` | `max_length=2` | - | protocol-bound | keep | R264 |
| 534 | `flux2_smoke.py` | `Flux2QualificationReport` | `artifact_manifest_sha256s` | `max_length=4` | - | artifact-bound | keep | R265 |
| 535 | `flux2_smoke.py` | `Flux2QualificationReport` | `model_id` | `max_length=128` | - | protocol-bound | keep | R266 |
| 536 | `flux2_smoke.py` | `Flux2QualificationReport` | `provider_id` | `max_length=128` | - | protocol-bound | keep | R267 |
| 537 | `flux2_smoke.py` | `Flux2QualificationReport` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R268 |
| 538 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `driver_version` | `max_length=64` | - | protocol-bound | keep | R269 |
| 539 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `gpu_name` | `max_length=256` | - | protocol-bound | keep | R270 |
| 540 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R271 |
| 541 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `torch_cuda_version` | `max_length=64` | - | protocol-bound | keep | R272 |
| 542 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `torch_version` | `max_length=128` | - | protocol-bound | keep | R273 |
| 543 | `flux2_smoke.py` | `GpuSample` | `driver_version` | `max_length=64` | - | protocol-bound | keep | R274 |
| 544 | `flux2_smoke.py` | `GpuSample` | `name` | `max_length=256` | - | protocol-bound | keep | R275 |
| 545 | `flux_prompt_tokens.py` | `_verify_tokenizer_files` | `data` | `max_bytes=_MAX_TOKENIZER_FILE_BYTES` | - | artifact-bound | keep | R276 |
| 546 | `gemini_editor.py` | `GeminiEditorSettings` | `secret_path` | `max_length=512` | - | protocol-bound | keep | R277 |
| 547 | `gemini_flash_lite_planner.py` | `GeminiFlashLitePlannerSettings` | `secret_path` | `max_length=512` | - | protocol-bound | keep | R278 |
| 548 | `gemini_reference_smoke.py` | `DiagonalReferenceCall` | `ordered_reference_sha256` | `max_length=2` | - | protocol-bound | keep | R279 |
| 549 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `calls` | `max_length=2` | - | protocol-bound | keep | R280 |
| 550 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `palette_baseline` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R281 |
| 551 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `palette_intervention` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R282 |
| 552 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `slot_comparisons` | `max_length=1` | - | protocol-bound | keep | R283 |
| 553 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `witness_sha256` | `max_length=2` | - | protocol-bound | keep | R284 |
| 554 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `calls` | `max_length=6` | - | protocol-bound | keep | R285 |
| 555 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `palette_baseline` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R286 |
| 556 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `palette_intervention` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R287 |
| 557 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `slot_comparisons` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R288 |
| 558 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `witness_sha256` | `max_length=6` | - | protocol-bound | keep | R289 |
| 559 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `jpeg` | `max_length=64` | - | protocol-bound | keep | R290 |
| 560 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `libjpeg_turbo` | `max_length=64` | - | protocol-bound | keep | R291 |
| 561 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `pillow` | `max_length=64` | - | protocol-bound | keep | R292 |
| 562 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `zlib` | `max_length=64` | - | protocol-bound | keep | R293 |
| 563 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `zlib_ng` | `max_length=64` | - | protocol-bound | keep | R294 |
| 564 | `gemini_reference_smoke.py` | `ReferenceCall` | `ordered_reference_sha256` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R295 |
| 565 | `gemini_smoke.py` | `GeminiCallEvidence` | `provider_response_id` | `max_length=128` | - | protocol-bound | keep | R296 |
| 566 | `gemini_smoke.py` | `GeminiCallEvidence` | `reason_codes` | `max_length=64` | - | protocol-bound | keep | R297 |
| 567 | `gemini_smoke.py` | `GeminiCallEvidence` | `request_id` | `max_length=128` | - | protocol-bound | keep | R298 |
| 568 | `gemini_smoke.py` | `GeminiCandidateEvidence` | `image_id` | `max_length=128` | - | protocol-bound | keep | R299 |
| 569 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `calls` | `max_length=GEMINI_CALL_LIMIT_STORAGE_BOUND` | - | protocol-bound | keep | R300 |
| 570 | `generation_references.py` | `GenerationAllocationRecord` | `record_id` | `max_length=256` | - | protocol-bound | keep | R301 |
| 571 | `generation_references.py` | `GenerationExcludedRecord` | `reason` | `max_length=64` | - | protocol-bound | keep | R302 |
| 572 | `generation_references.py` | `GenerationKeywordRecord` | `keyword_id` | `max_length=64` | - | protocol-bound | keep | R303 |
| 573 | `generation_references.py` | `GenerationReferenceRecord` | `record_id` | `max_length=256` | - | protocol-bound | keep | R304 |
| 574 | `generation_references.py` | `GenerationReferenceRecord` | `subject` | `max_length=256` | - | protocol-bound | keep | R305 |
| 575 | `generation_references.py` | `GenerationReferenceRefillRecord` | `call_id` | `max_length=128` | - | protocol-bound | keep | R306 |
| 576 | `generation_references.py` | `GenerationReferenceRefillRecord` | `candidate_record_id` | `max_length=256` | - | protocol-bound | keep | R307 |
| 577 | `generation_references.py` | `GenerationReferenceRefillRecord` | `keyword_id` | `max_length=64` | - | protocol-bound | keep | R308 |
| 578 | `generation_references.py` | `GenerationReferenceRefillRecord` | `replaces_record_id` | `max_length=256` | - | protocol-bound | keep | R309 |
| 579 | `generation_references.py` | `GenerationReferenceVerdictRecord` | `reason` | `max_length=MAX_VERDICT_REASON_CHARACTERS` | - | protocol-bound | keep | R310 |
| 580 | `generation_references.py` | `GenerationReferenceVerificationRecord` | `failure` | `max_length=64` | - | protocol-bound | keep | R311 |
| 581 | `generation_references.py` | `GenerationReferenceVerificationRecord` | `template_id` | `max_length=64` | - | artifact-bound | keep | R312 |
| 582 | `generation_references.py` | `GenerationReferenceVerificationRecord` | `vlm_model` | `max_length=256` | - | protocol-bound | keep | R313 |
| 583 | `image_generation.py` | `GenerationSettings` | `output_formats` | `max_length=3` | - | protocol-bound | keep | R314 |
| 584 | `images_edit_served_evidence.py` | `_load_report` | `encoded` | `max_bytes=MAX_REPORT_BYTES` | - | safety-bound | keep | R315 |
| 585 | `knowledge_api.py` | `create_knowledge_app.activate_index` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 586 | `knowledge_api.py` | `create_knowledge_app.audit_events` | `cursor` | `max_length=32` | - | protocol-bound | keep | R316 |
| 587 | `knowledge_api.py` | `create_knowledge_app.commit_import` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R316 |
| 588 | `knowledge_api.py` | `create_knowledge_app.create_conflict` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R316 |
| 589 | `knowledge_api.py` | `create_knowledge_app.create_conflict` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 590 | `knowledge_api.py` | `create_knowledge_app.create_region` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R316 |
| 591 | `knowledge_api.py` | `create_knowledge_app.create_region` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 592 | `knowledge_api.py` | `create_knowledge_app.decide_review` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 593 | `knowledge_api.py` | `create_knowledge_app.dismiss_conflict` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 594 | `knowledge_api.py` | `create_knowledge_app.freeze_bundle` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R316 |
| 595 | `knowledge_api.py` | `create_knowledge_app.list_assets` | `cursor` | `max_length=32` | - | protocol-bound | keep | R316 |
| 596 | `knowledge_api.py` | `create_knowledge_app.list_conflicts` | `cursor` | `max_length=32` | - | protocol-bound | keep | R316 |
| 597 | `knowledge_api.py` | `create_knowledge_app.list_records` | `cursor` | `max_length=32` | - | protocol-bound | keep | R316 |
| 598 | `knowledge_api.py` | `create_knowledge_app.list_regions` | `cursor` | `max_length=32` | - | protocol-bound | keep | R316 |
| 599 | `knowledge_api.py` | `create_knowledge_app.list_reviews` | `cursor` | `max_length=32` | - | protocol-bound | keep | R316 |
| 600 | `knowledge_api.py` | `create_knowledge_app.list_rights` | `cursor` | `max_length=32` | - | protocol-bound | keep | R316 |
| 601 | `knowledge_api.py` | `create_knowledge_app.resolve_conflict` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 602 | `knowledge_api.py` | `create_knowledge_app.start_index_build` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R316 |
| 603 | `knowledge_api.py` | `create_knowledge_app.submit_review` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R316 |
| 604 | `knowledge_api.py` | `create_knowledge_app.submit_review` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 605 | `knowledge_api.py` | `create_knowledge_app.update_record` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 606 | `knowledge_api.py` | `create_knowledge_app.update_rights` | `if_match` | `max_length=256` | - | protocol-bound | keep | R316 |
| 607 | `knowledge_production.py` | `_AutoBundleOperation` | `principal_id` | `max_length=128` | - | protocol-bound | keep | R317 |
| 608 | `knowledge_runtime.py` | `load_external_embedding_capability_evidence` | `encoded` | `max_bytes=MAX_EMBEDDING_EVIDENCE_BYTES` | - | protocol-bound | keep | R318 |
| 609 | `knowledge_store.py` | `KnowledgeStore._verified_blob_exists` | `-` | `max_bytes=expected_bytes` | - | protocol-bound | keep | R319 |
| 610 | `knowledge_store_backup.py` | `verify_label_change` | `manifest` | `max_bytes=_MANIFEST_MAX_BYTES` | - | safety-bound | keep | R320 |
| 611 | `merged_concept_evidence.py` | `<module>` | `BoundTarget` | `max_length=256` | - | protocol-bound | keep | R321 |
| 612 | `preservation_calibration.py` | `<module>` | `Identifier` | `max_length=128` | - | protocol-bound | keep | R322 |
| 613 | `preservation_label_kit.py` | `<module>` | `Identifier` | `max_length=128` | - | protocol-bound | keep | R323 |
| 614 | `preservation_metric.py` | `PreservationMeasurement` | `flagged_tile_origins` | `max_length=MAX_REPORTED_FLAGGED_TILES` | - | protocol-bound | keep | R324 |
| 615 | `prompts.py` | `PromptDiagnostic` | `message` | `max_length=256` | - | protocol-bound | keep | R325 |
| 616 | `qwen21_component_mapping.py` | `prove_qwen21_closure` | `markers` | `max_bytes=_MAX_MARKER_BYTES` | - | protocol-bound | keep | R326 |
| 617 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `reference_sha256s` | `max_length=9` | - | artifact-bound | keep | R327 |
| 618 | `qwen_condition_size.py` | `QwenGeometryTransport` | `reference_sha256s` | `max_length=9` | - | artifact-bound | keep | R328 |
| 619 | `qwen_prompt_tokens.py` | `load_verified_qwen_tokenizer` | `-` | `max_bytes=_MAX_PROCESSOR_FILE_BYTES` | - | artifact-bound | keep | R329 |
| 620 | `qwen_smoke.py` | `QwenConcurrencyObservation` | `visual_summary` | `max_length=256` | - | protocol-bound | keep | R330 |
| 621 | `qwen_smoke.py` | `VisionSmokeObservation` | `dominant_color` | `max_length=64` | - | protocol-bound | keep | R331 |
| 622 | `r1_cli_manifests.py` | `PlannerReplayArtifact` | `reference_identities` | `max_length=64` | - | safety-bound | keep | R332 |
| 623 | `references.py` | `ApplicabilityGate` | `reason_code` | `max_length=128` | - | protocol-bound | keep | R333 |
| 624 | `requirement_planner.py` | `PlannerImage` | `data` | `max_length=134217728` | - | safety-bound | keep | R334 |
| 625 | `requirement_reconciliation.py` | `ObservationBinding` | `boxes_xyxy_norm` | `max_length=64` | - | safety-bound | keep | R335 |
| 626 | `reranker.py` | `RerankerIdentity` | `model` | `max_length=256` | - | protocol-bound | keep | R336 |
| 627 | `reviewed_placement.py` | `PendingPlacementEvidence` | `additional_reply_payloads` | `max_length=MAX_PLACEMENT_CALLS - 1` | - | protocol-bound | keep | R337 |
| 628 | `reviewed_plan_lineage.py` | `LineageParent` | `failure_codes` | `max_length=32` | - | protocol-bound | keep | R338 |
| 629 | `reviewed_plan_lineage.py` | `LineageParent` | `output_dir` | `max_length=4096` | - | safety-bound | keep | R339 |
| 630 | `route_a_evidence.py` | `<module>` | `BoundRecord` | `max_length=256` | - | protocol-bound | keep | R340 |
| 631 | `sam3_contracts.py` | `SamQuery` | `box_labels` | `max_length=32` | - | protocol-bound | keep | R341 |
| 632 | `sam_count_dump_records.py` | `ImageErrorRecord` | `detail` | `max_length=MAX_ERROR_DETAIL` | - | protocol-bound | keep | R342 |
| 633 | `service_boundary.py` | `load_inbound_security` | `loader` | `max_bytes=MAX_TLS_FILE_BYTES` | - | protocol-bound | keep | R343 |
| 634 | `service_contracts.py` | `<module>` | `Revision` | `max_length=256` | - | protocol-bound | keep | R344 |
| 635 | `support_assembly.py` | `_resolve_regions` | `response` | `max_bytes=len(payload)` | - | safety-bound | keep | R345 |
| 636 | `support_preview.py` | `CountSelectionApproval` | `selected_candidate_ids` | `max_length=128` | - | protocol-bound | keep | R346 |
| 637 | `support_preview.py` | `load_stored_preview` | `-` | `max_bytes=record.size_bytes` | - | safety-bound | keep | R347 |
| 638 | `technical_verifier.py` | `TechnicalCheck` | `reason` | `max_length=MAX_TECHNICAL_REASON` | - | protocol-bound | keep | R348 |
| 639 | `vast_host.py` | `load_host_profile` | `-` | `max_bytes=MAX_PROFILE_BYTES` | - | protocol-bound | keep | R349 |
| 640 | `vast_remote.py` | `load_remote_profile` | `raw` | `max_bytes=MAX_PROFILE_BYTES` | - | protocol-bound | keep | R350 |
| 641 | `verification_contracts.py` | `<module>` | `BoundedEvidence` | `max_length=MAX_EVIDENCE_TEXT` | - | protocol-bound | keep | R351 |
| 642 | `visual_verifier.py` | `GenerationVerificationEscalation` | `claude_filled` | `max_length=512` | - | protocol-bound | keep | R352 |
| 643 | `visual_verifier.py` | `VisualVerificationRequest` | `requirements` | `max_length=512` | - | protocol-bound | keep | R353 |
| 644 | `vlm_backend.py` | `AttachedBackend._get` | `answer` | `max_bytes=PROBE_BODY_BYTES` | - | safety-bound | keep | R354 |
| 645 | `vlm_backend.py` | `_HttpTransport.get` | `-` | `max_bytes=max_bytes` | - | safety-bound | keep | R355 |
| 646 | `vlm_diagnostic.py` | `DiagnosticCase` | `case_id` | `max_length=64` | - | protocol-bound | keep | R356 |
| 647 | `wp8_contracts.py` | `<module>` | `ReasonCode` | `max_length=128` | - | protocol-bound | keep | R357 |
| 648 | `wp8_evaluation.py` | `CandidateReviewFile` | `job_id` | `max_length=128` | - | protocol-bound | keep | R358 |
| 649 | `wp8_grounding.py` | `parse_annotation` | `-` | `max_bytes=MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R359 |
| 650 | `wp8_grounding.py` | `parse_visual_review` | `-` | `max_bytes=MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R360 |
| 651 | `wp8_live.py` | `_candidate_copies` | `stored` | `max_bytes=MAX_CANDIDATE_ARTIFACT_BYTES` | - | safety-bound | keep | R361 |
| 652 | `wp8_live.py` | `_case_grounding` | `annotation` | `max_bytes=wp8_grounding.MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R362 |
| 653 | `wp8_live.py` | `_case_grounding` | `visual` | `max_bytes=wp8_grounding.MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R363 |
| 654 | `wp8_live.py` | `_validate_preview_receipt` | `-` | `max_bytes=len(image)` | - | safety-bound | keep | R364 |
| 655 | `wp8_live.py` | `import_step_baseline` | `source` | `max_bytes=MAX_BASELINE_IMPORT_BYTES` | - | protocol-bound | keep | R365 |
| 656 | `wp8_live.py` | `import_step_baseline` | `source_bytes` | `max_bytes=MAX_BASELINE_IMPORT_BYTES` | - | protocol-bound | keep | R366 |
| 657 | `wp8_live.py` | `run_support_preview_phase` | `old` | `max_bytes=len(overlay)` | - | safety-bound | keep | R367 |
| 658 | `wp8_live_io.py` | `error_code` | `value` | `max_bytes=MAX_ERROR_BODY_BYTES` | - | protocol-bound | keep | R368 |
| 659 | `wp8_report.py` | `AdjudicationRecord` | `adjudicated_at` | `max_length=40` | - | protocol-bound | keep | R369 |
| 660 | `wp8_report.py` | `AdjudicationRecord` | `row_slug` | `max_length=256` | - | protocol-bound | keep | R370 |
| 661 | `wp8_report.py` | `_Assets.artifact` | `data` | `max_bytes=ref.byte_count` | - | safety-bound | keep | R371 |
| 662 | `wp8_report.py` | `_Assets.read` | `data` | `max_bytes=asset.byte_count` | - | safety-bound | keep | R372 |
| 663 | `wp8_report.py` | `_build_model` | `summary_bytes` | `max_bytes=final_report.byte_count` | - | safety-bound | keep | R373 |
| 664 | `correction_gate.py` | `PreEditorOutcome` | `placement_answerers` | `max_length=64` | - | protocol-bound | keep | R374 |
| 665 | `correction_jobs_api.py` | `CorrectionClarificationDocument` | `question` | `max_length=MAX_LEDGER_TEXT` | - | protocol-bound | keep | R375 |
| 666 | `observation_audit.py` | `<module>` | `_WireBox` | `max_length=4` | - | protocol-bound | keep | R376 |
| 667 | `observation_audit.py` | `_reply_model` | `-` | `max_length=COUNT_VALUE_MAX` | - | protocol-bound | keep | R377 |
| 668 | `observation_audit.py` | `_reply_model` | `-` | `max_length=MAX_SCENE_OBJECTS` | - | protocol-bound | keep | R378 |
| 669 | `observation_audit.py` | `_reply_model` | `fields` | `max_length=COUNT_VALUE_MAX` | - | protocol-bound | keep | R377 |
| 670 | `observation_audit.py` | `_reply_model` | `item_model` | `max_length=MAX_KEEP_BOXES` | - | protocol-bound | keep | R378 |
| 671 | `planner_attribution.py` | `EditProviderFailure` | `status` | `599` | `ge=100` | protocol-bound | keep | R379 |
| 672 | `requirement_ledger.py` | `<module>` | `_OptionalQuote` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R380 |
| 673 | `requirement_ledger.py` | `BoundEditCount` | `value` | `MAX_FIELD_COUNT_VALUE` | `gt=0` | protocol-bound | keep | R381 |
| 674 | `requirement_ledger.py` | `BoundSourceSelector` | `remove_count` | `MAX_FIELD_COUNT_VALUE` | `gt=0` | protocol-bound | keep | R381 |
| 675 | `requirement_ledger.py` | `BoundSourceSelector` | `retained_anchors` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R382 |
| 676 | `requirement_ledger.py` | `FoldedFragment` | `model_carriers` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R383 |
| 677 | `requirement_ledger.py` | `LanguageCountRecord` | `noun_quote` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R384 |
| 678 | `requirement_ledger.py` | `LanguageFieldsRecord` | `items` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R385 |
| 679 | `requirement_ledger.py` | `LanguageFieldsRecord` | `language` | `max_length=MAX_PAYLOAD_LANGUAGES` | - | protocol-bound | keep | R386 |
| 680 | `requirement_ledger.py` | `LanguageFieldsRecord` | `shapes` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R387 |
| 681 | `requirement_ledger.py` | `LanguageItemRecord` | `reasons` | `max_length=MAX_FIELD_REASONS` | - | safety-bound | keep | R388 |
| 682 | `requirement_ledger.py` | `LedgerDiagnostic` | `message` | `max_length=256` | - | protocol-bound | keep | R389 |
| 683 | `requirement_ledger.py` | `LedgerRequirement` | `depends_on` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R390 |
| 684 | `requirement_ledger.py` | `LedgerRequirement` | `text` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R391 |
| 685 | `requirement_ledger.py` | `PlannerAttemptDetail` | `issues` | `max_length=DETAIL_MAX_ISSUES` | - | safety-bound | keep | R392 |
| 686 | `requirement_ledger.py` | `PlannerAttemptDetail` | `items` | `max_length=DETAIL_MAX_ITEMS` | - | safety-bound | keep | R393 |
| 687 | `requirement_ledger.py` | `PlannerAttemptDetail` | `uncovered` | `max_length=DETAIL_MAX_UNCOVERED` | - | safety-bound | keep | R394 |
| 688 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `schema_error_codes` | `max_length=8` | - | safety-bound | keep | R395 |
| 689 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `schema_error_locations` | `max_length=8` | - | safety-bound | keep | R396 |
| 690 | `requirement_ledger.py` | `PlannerClarification` | `question` | `max_length=MAX_LEDGER_TEXT` | - | protocol-bound | keep | R397 |
| 691 | `requirement_ledger.py` | `PlannerDetailItem` | `covered_by` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R398 |
| 692 | `requirement_ledger.py` | `PlannerDetailItem` | `depends_on` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R399 |
| 693 | `requirement_ledger.py` | `PlannerNonVisualItem` | `excerpt` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R400 |
| 694 | `requirement_ledger.py` | `PlannerRequirementItem` | `covered_by` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R401 |
| 695 | `requirement_ledger.py` | `PlannerRequirementItem` | `depends_on` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R402 |
| 696 | `requirement_ledger.py` | `PlannerRequirementItem` | `excerpt` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R403 |
| 697 | `requirement_ledger.py` | `PlannerSourceContext` | `left_context` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R404 |
| 698 | `requirement_ledger.py` | `PlannerSourceContext` | `right_context` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R404 |
| 699 | `requirement_ledger.py` | `PlannerSourceSelector` | `retained_anchors` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R382 |
| 700 | `requirement_ledger.py` | `RequirementLedger` | `bound_edit_counts` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R382 |
| 701 | `requirement_ledger.py` | `RequirementLedger` | `diagnostics` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R405 |
| 702 | `requirement_ledger.py` | `RequirementLedger` | `folded_fragments` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R406 |
| 703 | `requirement_ledger.py` | `RequirementLedger` | `requirements` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R407 |
| 704 | `requirement_ledger.py` | `RequirementLedger` | `source_selector_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R382 |
| 705 | `requirement_ledger.py` | `RequirementLedger` | `source_selectors` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R382 |
| 706 | `requirement_ledger.py` | `RequirementPlannerPayload` | `language` | `max_length=MAX_PAYLOAD_LANGUAGES` | - | protocol-bound | keep | R408 |
| 707 | `requirement_ledger.py` | `RequirementPlannerPayload` | `non_visual` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R409 |
| 708 | `requirement_ledger.py` | `RequirementPlannerPayload` | `requirements` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R410 |
| 709 | `requirement_ledger.py` | `RequirementPlannerPayload` | `source_selectors` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R382 |
| 710 | `requirement_ledger.py` | `RequirementSourceSpan` | `excerpt` | `max_length=MAX_LEDGER_TEXT` | - | safety-bound | keep | R411 |
| 711 | `requirement_ledger.py` | `RequirementSourceSpan` | `locator` | `max_length=2048` | - | safety-bound | keep | R412 |
| 712 | `requirement_reconciliation.py` | `ObservationBinding` | `evidence` | `max_length=2048` | - | protocol-bound | keep | R413 |
| 713 | `requirement_reconciliation.py` | `ObservationReconciliation` | `covered_requirement_ids` | `max_length=512` | - | protocol-bound | keep | R414 |
| 714 | `requirement_reconciliation.py` | `ObservationReconciliation` | `reason_codes` | `max_length=128` | - | protocol-bound | keep | R415 |
| 715 | `requirement_reconciliation.py` | `QwenObservationReport` | `coverage_notes` | `max_length=4096` | - | protocol-bound | keep | R416 |
| 716 | `requirement_reconciliation.py` | `QwenObservationReport` | `edit_requirement_ids` | `max_length=512` | - | protocol-bound | keep | R417 |
| 717 | `requirement_reconciliation.py` | `QwenObservationReport` | `observations` | `max_length=512` | - | protocol-bound | keep | R418 |
| 718 | `reviewed_placement.py` | `PlacementEdit` | `instruction` | `max_length=65536` | - | protocol-bound | keep | R419 |
| 719 | `reviewed_placement.py` | `PlacementEdit` | `target` | `max_length=4096` | - | protocol-bound | keep | R420 |
| 720 | `reviewed_placement.py` | `PlacementFinalCountAttestation` | `final_instances` | `max_length=MAX_FINAL_INSTANCES` | - | protocol-bound | keep | R421 |
| 721 | `reviewed_placement.py` | `PlacementObservation` | `evidence` | `max_length=65536` | - | protocol-bound | keep | R422 |
| 722 | `reviewed_placement.py` | `PlacementSourceAttestation` | `source_instances` | `max_length=MAX_EXISTING_INSTANCES` | - | protocol-bound | keep | R423 |
| 723 | `reviewed_placement.py` | `decode_attestation_record` | `raw` | `max_bytes=ATTESTATION_MAX_BYTES` | - | protocol-bound | keep | R424 |
| 724 | `reviewed_placement.py` | `parse_final_count_attestation` | `raw` | `max_bytes=min(max_bytes, ATTESTATION_MAX_BYTES)` | - | protocol-bound | keep | R425 |
| 725 | `reviewed_plan_lineage.py` | `ReviewedLedgerLineage` | `parent_attempts` | `max_length=2` | - | protocol-bound | keep | R426 |
| 726 | `reviewed_plan_lineage.py` | `ReviewedPlanLineage` | `references` | `max_length=MAX_LINEAGE_ITEMS` | - | safety-bound | keep | R427 |
| 727 | `correction_gate.py` | `PreEditorOutcome` | `provider_failures` | `max_length=MAX_EDIT_PROVIDER_FAILURES` | - | protocol-bound | keep | R428 |
| 728 | `correction_pipeline.py` | `CorrectionPipelineResult` | `provider_failures` | `max_length=MAX_EDIT_PROVIDER_FAILURES` | - | protocol-bound | keep | R428 |
| 729 | `requirement_ledger.py` | `RequirementLedger` | `planner_attempts` | `max_length=MAX_PLANNER_ATTEMPTS` | - | protocol-bound | keep | R429 |
| 730 | `reviewed_placement.py` | `PendingPlacementEvidence` | `edits` | `max_length=MAX_PLAN_KINDS` | - | protocol-bound | keep | R430 |
| 731 | `reviewed_placement.py` | `PendingPlacementEvidence` | `observations` | `max_length=MAX_PLAN_KINDS` | - | protocol-bound | keep | R430 |
| 732 | `sam3_contracts.py` | `SamQuery` | `text` | `max_length=SAM_QUERY_MAX_TEXT_CHARACTERS` | - | protocol-bound | keep | R431 |
| 733 | `sam3_contracts.py` | `SamQueryResult` | `candidates` | `max_length=SAM_QUERY_MAX_CANDIDATES` | - | protocol-bound | keep | R431 |
| 734 | `sam_count_route.py` | `SamImageCount` | `phrase` | `max_length=CONCEPT_MAX_CHARACTERS` | - | protocol-bound | keep | R431 |
| 735 | `sam_count_route.py` | `_ConceptWire` | `english_noun_phrase` | `max_length=CONCEPT_MAX_CHARACTERS` | - | protocol-bound | keep | R431 |
| 736 | `judging_report.py` | `_read_case_file` | `-` | `max_bytes=MAX_DOCUMENT_BYTES` | - | safety-bound | keep | R11 |
| 737 | `generation_jobs.py` | `GenerationJobStore._unlink_purged_bytes` | `-` | `max_bytes=artifact.byte_size` | - | artifact-bound | keep | R432 |
| 738 | `knowledge_curator_manifest.py` | `prepare_folder_manifest.verify_input` | `-` | `max_bytes=size` | - | artifact-bound | keep | R433 |
| 739 | `knowledge_curator_manifest.py` | `read_curator_config` | `-` | `max_bytes=MAX_CONFIG_BYTES` | - | safety-bound | keep | R434 |
| 740 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._load_auto_bundle` | `encoded` | `max_bytes=stored.byte_size` | - | artifact-bound | keep | R435 |
| 741 | `knowledge_production.py` | `_atomic_json_write` | `-` | `max_bytes=len(encoded)` | - | artifact-bound | keep | R436 |
| 742 | `auto_reference_evidence.py` | `<module>` | `StatedAttribute` | `max_length=MAX_STATED_ATTRIBUTE_CHARACTERS` | - | protocol-bound | keep | R437 |
| 743 | `auto_reference_evidence.py` | `<module>` | `StatedText` | `max_length=MAX_STATED_TEXT_CHARACTERS` | - | protocol-bound | keep | R438 |
| 744 | `auto_reference_evidence.py` | `AutoStatedFacet` | `name` | `max_length=64` | - | protocol-bound | keep | R439 |
| 745 | `auto_reference_evidence.py` | `AutoKeywordOutcome` | `query` | `max_length=KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` | - | protocol-bound | keep | R437 |
| 746 | `auto_reference_evidence.py` | `AutoKeywordOutcome` | `edit_ids` | `max_length=512` | - | protocol-bound | keep | R440 |
| 747 | `auto_reference_evidence.py` | `AutoRequirementRestore` | `observation_type` | `max_length=64` | - | protocol-bound | keep | R441 |
| 748 | `auto_reference_evidence.py` | `AutoRequirementRestore` | `evidence` | `max_length=2048` | - | protocol-bound | keep | R442 |
| 749 | `auto_reference_evidence.py` | `AutoEditRestore` | `change_instruction` | `max_length=4096` | - | protocol-bound | keep | R443 |
| 750 | `auto_reference_evidence.py` | `AutoEditRestore` | `preserve_content` | `max_length=512` | - | protocol-bound | keep | R444 |
| 751 | `auto_reference_evidence.py` | `AutoSynthesizedEdit` | `requirement_ids` | `max_length=512` | - | protocol-bound | keep | R445 |
| 752 | `auto_reference_evidence.py` | `AutoSynthesizedEdit` | `entity_ids` | `max_length=8` | - | safety-bound | keep | R446 |
| 753 | `auto_reference_evidence.py` | `AutoSynthesizedEdit` | `region_ids` | `max_length=16` | - | safety-bound | keep | R447 |
| 754 | `auto_reference_evidence.py` | `AutoPlanSynthesis` | `base_coverage_notes` | `max_length=4096` | - | protocol-bound | keep | R448 |
| 755 | `auto_reference_evidence.py` | `AutoPlanSynthesis` | `requirement_restores` | `max_length=512` | - | protocol-bound | keep | R449 |
| 756 | `auto_reference_evidence.py` | `AutoPlanSynthesis` | `edit_restores` | `max_length=512` | - | protocol-bound | keep | R450 |
| 757 | `auto_reference_evidence.py` | `AutoPlanSynthesis` | `rewritten_edit_ids` | `max_length=512` | - | protocol-bound | keep | R451 |
| 758 | `auto_reference_evidence.py` | `AutoPlanSynthesis` | `synthesized_edits` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R452 |
| 759 | `auto_reference_evidence.py` | `AutoNegationReader` | `model_id` | `max_length=256` | - | protocol-bound | keep | R453 |
| 760 | `auto_reference_evidence.py` | `AutoNegationJudgement` | `reply_sha256s` | `max_length=1` | - | protocol-bound | keep | R454 |
| 761 | `auto_reference_evidence.py` | `AutoNegationJudgement` | `model` | `max_length=256` | - | safety-bound | keep | R455 |
| 762 | `auto_reference_evidence.py` | `AutoNegationJudgement` | `verdicts` | `max_length=4 * MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R456 |
| 763 | `auto_reference_evidence.py` | `AutoMixedSpanOutcome` | `sub_spans` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R457 |
| 764 | `auto_reference_evidence.py` | `AutoMixedSpanOutcome` | `unsupported_sub_spans` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R457 |
| 765 | `auto_reference_evidence.py` | `AutoMixedSpanRepair` | `split_request_sha256s` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R457 |
| 766 | `auto_reference_evidence.py` | `AutoMixedSpanRepair` | `split_reply_sha256s` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R457 |
| 767 | `auto_reference_evidence.py` | `AutoMixedSpanRepair` | `rejudge_reply_sha256s` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R457 |
| 768 | `auto_reference_evidence.py` | `AutoMixedSpanRepair` | `outcomes` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R457 |
| 769 | `auto_reference_evidence.py` | `AutoCatalogueReference` | `record_id` | `max_length=256` | - | protocol-bound | keep | R458 |
| 770 | `auto_reference_evidence.py` | `AutoReferenceEvidence` | `keywords` | `max_length=4 * MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R459 |
| 771 | `auto_reference_evidence.py` | `AutoReferenceEvidence` | `excluded` | `max_length=4 * MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R460 |
| 772 | `auto_reference_evidence.py` | `AutoReferenceEvidence` | `placement_response_sha256s` | `max_length=MAX_PLACEMENT_REPLIES` | - | safety-bound | keep | R461 |
| 773 | `auto_reference_evidence.py` | `AutoReferenceEvidence` | `cap_reasons` | `max_length=32` | - | protocol-bound | keep | R462 |
| 774 | `auto_reference_evidence.py` | `AutoReferenceEvidence` | `frozen_unproven_requirement_ids` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R463 |
| 775 | `auto_reference_evidence.py` | `AutoReferenceAllocation` | `record_id` | `max_length=256` | - | protocol-bound | keep | R464 |
| 776 | `auto_reference_evidence.py` | `AutoReferenceOverlay` | `assignments` | `max_length=512` | - | protocol-bound | keep | R465 |
| 777 | `auto_reference_evidence.py` | `AutoReferenceOverlay` | `identity_targets` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R466 |
| 778 | `auto_reference_evidence.py` | `AutoReferenceRecord` | `identity` | `max_length=MAX_AUTO_KEYWORDS` | - | protocol-bound | keep | R467 |
| 779 | `auto_reference_evidence.py` | `AutoReferenceRecord` | `cap_reasons` | `max_length=32` | - | protocol-bound | keep | R468 |
| 780 | `correction_gate.py` | `PreEditorOutcome` | `reason_codes` | `max_length=_MAX_REASON_CODES` | - | protocol-bound | keep | R469 |
| 781 | `diacritics_restoration.py` | `RestorerIdentity` | `model` | `max_length=256` | - | artifact-bound | keep | R470 |
| 782 | `editor_contracts.py` | `PreservationBinding` | `bound_requirement_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R471 |
| 783 | `editor_contracts.py` | `RegionBinding` | `requirement_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R472 |
| 784 | `editor_contracts.py` | `RegionBinding` | `edit_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R473 |
| 785 | `editor_contracts.py` | `EditorReferenceBinding` | `requirement_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R474 |
| 786 | `editor_contracts.py` | `EditorReferenceBinding` | `edit_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R475 |
| 787 | `editor_contracts.py` | `EditBinding` | `requirement_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R476 |
| 788 | `editor_contracts.py` | `EditBinding` | `region_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R477 |
| 789 | `editor_contracts.py` | `EditBinding` | `preservation_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R478 |
| 790 | `editor_contracts.py` | `EditBinding` | `membership_target_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R471 |
| 791 | `editor_contracts.py` | `RegionGuideBinding` | `region_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R479 |
| 792 | `editor_contracts.py` | `RegionGuideBinding` | `edit_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R480 |
| 793 | `editor_contracts.py` | `NativeMaskBinding` | `region_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R481 |
| 794 | `editor_contracts.py` | `NativeMaskBinding` | `edit_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R482 |
| 795 | `editor_contracts.py` | `EditRequest` | `edits` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R483 |
| 796 | `generation_http_client.py` | `GenerationHttpClientSettings` | `expected_service_id` | `max_length=128` | - | protocol-bound | keep | R484 |
| 797 | `generation_http_client.py` | `GenerationHttpClientSettings` | `api_key_file` | `max_length=4096` | - | protocol-bound | keep | R485 |
| 798 | `generation_references.py` | `GenerationKeywordRecord` | `query` | `max_length=4096` | - | protocol-bound | keep | R486 |
| 799 | `knowledge_api.py` | `SupersessionBody` | `superseding_record_id` | `max_length=128` | - | protocol-bound | keep | R487 |
| 800 | `knowledge_auto_bundles.py` | `AutoBundleFacet` | `name` | `max_length=64` | - | protocol-bound | keep | R488 |
| 801 | `knowledge_auto_bundles.py` | `AutoBundleFacet` | `value` | `max_length=_MAX_FACET_VALUE_CHARACTERS` | - | protocol-bound | keep | R488 |
| 802 | `knowledge_auto_bundles.py` | `AutoBundleKeyword` | `query` | `max_length=_MAX_QUERY_INPUT_CHARACTERS` | - | protocol-bound | keep | R488 |
| 803 | `knowledge_auto_bundles.py` | `AutoBundleKeyword` | `facets` | `max_length=len(AUTO_FACET_NAMES)` | - | protocol-bound | keep | R488 |
| 804 | `knowledge_auto_bundles.py` | `AutoBundleRequest` | `keywords` | `max_length=_MAX_REQUEST_KEYWORDS` | - | protocol-bound | keep | R488 |
| 805 | `knowledge_auto_bundles.py` | `AutoThresholdSet` | `fusion_algorithm` | `max_length=64` | - | artifact-bound | keep | R489 |
| 806 | `knowledge_auto_bundles.py` | `AutoBundleRights` | `attribution_duties` | `max_length=_MAX_ATTRIBUTION_DUTIES` | - | protocol-bound | keep | R490 |
| 807 | `knowledge_auto_bundles.py` | `AutoBundleEntry` | `record_id` | `max_length=256` | - | protocol-bound | keep | R491 |
| 808 | `knowledge_auto_bundles.py` | `AutoBundleEntry` | `variant_tag` | `max_length=MAX_VARIANT_TAG_CHARACTERS` | - | protocol-bound | keep | R492 |
| 809 | `knowledge_auto_bundles.py` | `AutoBundleDrop` | `record_id` | `max_length=256` | - | protocol-bound | keep | R491 |
| 810 | `knowledge_auto_bundles.py` | `AutoKeywordResolution` | `query_text` | `max_length=_MAX_QUERY_INPUT_CHARACTERS` | - | protocol-bound | keep | R488 |
| 811 | `knowledge_auto_bundles.py` | `AutoProjectionEntry` | `record_id` | `max_length=256` | - | protocol-bound | keep | R491 |
| 812 | `knowledge_auto_bundles.py` | `AutoReferenceBundleBody` | `snapshot_id` | `max_length=128` | - | protocol-bound | keep | R493 |
| 813 | `knowledge_auto_bundles.py` | `AutoReferenceBundleBody` | `keywords` | `max_length=_MAX_REQUEST_KEYWORDS` | - | protocol-bound | keep | R488 |
| 814 | `knowledge_concept_labels.py` | `ConceptLabelApproval` | `table_file` | `max_length=255` | - | protocol-bound | keep | R494 |
| 815 | `knowledge_curator_import.py` | `InforImportRule` | `infor_filename` | `max_length=255` | - | protocol-bound | keep | R495 |
| 816 | `knowledge_curator_import.py` | `InforImportRule` | `variants_filename` | `max_length=255` | - | protocol-bound | keep | R495 |
| 817 | `knowledge_curator_import.py` | `CuratorImportProfile` | `aliases_separator` | `max_length=1` | - | protocol-bound | keep | R496 |
| 818 | `knowledge_curator_import.py` | `CuratorImportProfile` | `catalogue_filename` | `max_length=255` | - | protocol-bound | keep | R495 |
| 819 | `knowledge_curator_import.py` | `load_import_profile` | `raw` | `max_bytes=MAX_CONFIG_BYTES` | - | safety-bound | keep | R497 |
| 820 | `knowledge_index.py` | `IndexEmbeddingRequest` | `model` | `max_length=256` | - | artifact-bound | keep | R498 |
| 821 | `knowledge_index.py` | `IndexEmbeddingRequest` | `revision` | `max_length=256` | - | artifact-bound | keep | R498 |
| 822 | `knowledge_index.py` | `RequirementApplicabilityContext` | `target_entity_id` | `max_length=256` | - | protocol-bound | keep | R499 |
| 823 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._freeze_bundle_serialized` | `existing_operation` | `max_bytes=_BUNDLE_OPERATION_MAX_BYTES` | - | safety-bound | keep | R500 |
| 824 | `knowledge_production.py` | `ConcreteKnowledgeProductionService.freeze_auto_bundle` | `existing` | `max_bytes=_BUNDLE_OPERATION_MAX_BYTES` | - | safety-bound | keep | R500 |
| 825 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._load_auto_bundle` | `stored` | `max_bytes=_BUNDLE_OPERATION_MAX_BYTES` | - | safety-bound | keep | R500 |
| 826 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._load_state` | `state` | `max_bytes=_STATE_MAX_BYTES` | - | safety-bound | keep | R501 |
| 827 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._load_active_snapshot` | `pointer` | `max_bytes=_ACTIVE_POINTER_MAX_BYTES` | - | safety-bound | keep | R501 |
| 828 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._read_snapshot_manifest` | `persisted` | `max_bytes=self._snapshot_manifest_max_bytes()` | - | protocol-bound | keep | R502 |
| 829 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._read_snapshot_manifest` | `database_bytes` | `max_bytes=self._snapshot_database_max_bytes()` | - | protocol-bound | keep | R502 |
| 830 | `licence_provenance.py` | `LicenceEntry` | `uses` | `max_length=len(LICENCE_USES)` | - | protocol-bound | keep | R503 |
| 831 | `merged_concept_evidence.py` | `MergedConceptRow` | `bound` | `max_length=MAX_BOUND_TARGETS` | - | protocol-bound | keep | R504 |
| 832 | `merged_concept_evidence.py` | `MergedConceptEvidence` | `model` | `max_length=256` | - | artifact-bound | keep | R505 |
| 833 | `observation_audit.py` | `_reply_model` | `fields` | `max_length=MAX_COUNT_SPAN_CHARACTERS` | - | protocol-bound | keep | R506 |
| 834 | `prompts.py` | `PromptEnvelope` | `content_type` | `max_length=256` | - | protocol-bound | keep | R507 |
| 835 | `qwen21_qualification.py` | `Qwen21TextEncoderClosure` | `unused_parameters` | `max_length=8` | - | artifact-bound | keep | R508 |
| 836 | `qwen21_qualification.py` | `Qwen21TextEncoderClosure` | `marker_formats` | `max_length=8` | - | artifact-bound | keep | R508 |
| 837 | `qwen21_qualification.py` | `Qwen21TextEncoderClosure` | `convrot_group_sizes` | `max_length=8` | - | artifact-bound | keep | R508 |
| 838 | `qwen21_qualification.py` | `Qwen21QualificationReport` | `provider_id` | `max_length=128` | - | artifact-bound | keep | R509 |
| 839 | `qwen21_qualification.py` | `Qwen21QualificationReport` | `model_id` | `max_length=128` | - | artifact-bound | keep | R509 |
| 840 | `qwen21_qualification.py` | `Qwen21QualificationReport` | `runtime_revision` | `max_length=128` | - | artifact-bound | keep | R509 |
| 841 | `qwen21_qualification.py` | `Qwen21QualificationReport` | `artifact_manifest_sha256s` | `max_length=4` | - | artifact-bound | keep | R510 |
| 842 | `qwen21_qualification.py` | `Qwen21QualificationReport` | `reference_files` | `max_length=9` | - | artifact-bound | keep | R510 |
| 843 | `qwen21_qualification.py` | `Qwen21QualificationReport` | `reference_sha256s` | `max_length=9` | - | artifact-bound | keep | R510 |
| 844 | `qwen21_qualification.py` | `Qwen21QualificationReport` | `cases` | `max_length=2` | - | artifact-bound | keep | R510 |
| 845 | `qwen21_qualification.py` | `Qwen21ServiceReport` | `provider_id` | `max_length=128` | - | artifact-bound | keep | R509 |
| 846 | `qwen21_qualification.py` | `Qwen21ServiceReport` | `model_id` | `max_length=128` | - | artifact-bound | keep | R509 |
| 847 | `qwen21_qualification.py` | `Qwen21ServiceReport` | `runtime_revision` | `max_length=128` | - | artifact-bound | keep | R509 |
| 848 | `qwen21_qualification.py` | `Qwen21ServiceReport` | `callers` | `max_length=2` | - | protocol-bound | keep | R511 |
| 849 | `qwen21_qualification.py` | `Qwen21ServiceReport` | `batches` | `max_length=1` | - | protocol-bound | keep | R511 |
| 850 | `qwen21_qualification.py` | `Qwen21ServiceReport` | `candidates` | `max_length=2` | - | protocol-bound | keep | R511 |
| 851 | `qwen21_qualification.py` | `Qwen21HttpCandidate` | `reference_sha256s` | `max_length=9` | - | artifact-bound | keep | R510 |
| 852 | `qwen21_qualification.py` | `Qwen21HttpReport` | `route_id` | `max_length=128` | - | artifact-bound | keep | R512 |
| 853 | `qwen21_qualification.py` | `Qwen21HttpReport` | `managed_service_id` | `max_length=128` | - | artifact-bound | keep | R512 |
| 854 | `qwen21_qualification.py` | `Qwen21HttpReport` | `package_id` | `max_length=128` | - | artifact-bound | keep | R512 |
| 855 | `qwen21_qualification.py` | `Qwen21HttpReport` | `capability_id` | `max_length=128` | - | artifact-bound | keep | R512 |
| 856 | `qwen21_qualification.py` | `Qwen21HttpReport` | `provider_id` | `max_length=128` | - | artifact-bound | keep | R509 |
| 857 | `qwen21_qualification.py` | `Qwen21HttpReport` | `model_id` | `max_length=128` | - | artifact-bound | keep | R509 |
| 858 | `qwen21_qualification.py` | `Qwen21HttpReport` | `runtime_revision` | `max_length=128` | - | artifact-bound | keep | R509 |
| 859 | `qwen21_qualification.py` | `Qwen21HttpReport` | `gpu_ids` | `max_length=1` | - | protocol-bound | keep | R511 |
| 860 | `qwen21_qualification.py` | `Qwen21HttpReport` | `callers` | `max_length=2` | - | protocol-bound | keep | R511 |
| 861 | `qwen21_qualification.py` | `Qwen21HttpReport` | `candidates` | `max_length=2` | - | protocol-bound | keep | R511 |
| 862 | `qwen21_qualification.py` | `validate_qwen21_qualification_report` | `provenance` | `max_bytes=_MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R513 |
| 863 | `qwen21_qualification.py` | `validate_qwen21_http_report` | `provenance` | `max_bytes=_MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R513 |
| 864 | `qwen_condition_size.py` | `QwenSizingPlan` | `condition_input_sizes` | `max_length=10` | - | artifact-bound | keep | R514 |
| 865 | `qwen_condition_size.py` | `QwenSizingPlan` | `expected_condition_sizes` | `max_length=10` | - | artifact-bound | keep | R514 |
| 866 | `r1_cli_manifests.py` | `ReplayReferenceArtifact` | `requirement_ids` | `max_length=512` | - | protocol-bound | keep | R515 |
| 867 | `r1_cli_manifests.py` | `ReplayReferenceArtifact` | `preservation_ids` | `max_length=512` | - | protocol-bound | keep | R515 |
| 868 | `r1_cli_manifests.py` | `VisualReplayArtifact` | `requirements` | `max_length=512` | - | protocol-bound | keep | R515 |
| 869 | `r1_cli_manifests.py` | `VisualReplayArtifact` | `preservation_goals` | `max_length=512` | - | protocol-bound | keep | R515 |
| 870 | `r1_cli_manifests.py` | `_load_manifest` | `raw` | `max_bytes=MAX_MANIFEST_BYTES` | - | safety-bound | keep | R516 |
| 871 | `r1_cli_manifests.py` | `_load_image_artifact` | `data` | `max_bytes=descriptor.byte_count` | - | artifact-bound | keep | R517 |
| 872 | `reference_retrieval.py` | `RetrievalRecord` | `record_id` | `max_length=256` | - | protocol-bound | keep | R518 |
| 873 | `reference_retrieval.py` | `RetrievalSnapshotDescriptor` | `snapshot_id` | `max_length=128` | - | protocol-bound | keep | R518 |
| 874 | `references.py` | `ReferenceConcept` | `preferred_label` | `max_length=MAX_CONCEPT_LABEL_CHARACTERS` | - | protocol-bound | keep | R519 |
| 875 | `references.py` | `ReferenceConcept` | `description` | `max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS` | - | protocol-bound | keep | R519 |
| 876 | `references.py` | `ReferenceAsset` | `content_type` | `max_length=256` | - | protocol-bound | keep | R520 |
| 877 | `references.py` | `ReferenceAsset` | `variant_tag` | `max_length=MAX_VARIANT_TAG_CHARACTERS` | - | protocol-bound | keep | R519 |
| 878 | `requirement_ledger.py` | `<module>` | `SourceSelectorExcerpt` | `max_length=MAX_SOURCE_SELECTOR_CHARACTERS` | - | protocol-bound | keep | R521 |
| 879 | `result_gate.py` | `ResultGateInput` | `requirements` | `max_length=MAX_GATE_REASONS` | - | protocol-bound | keep | R522 |
| 880 | `result_gate.py` | `ResultGateInput` | `preservation_goals` | `max_length=MAX_GATE_REASONS` | - | protocol-bound | keep | R522 |
| 881 | `result_gate.py` | `FinalResultDecision` | `reason_codes` | `max_length=MAX_GATE_REASONS` | - | protocol-bound | keep | R522 |
| 882 | `reviewed_placement.py` | `PlacementSourceAttestation` | `clause_verdicts` | `max_length=MAX_CHECKLIST_CLAUSES` | - | protocol-bound | keep | R523 |
| 883 | `route_a_evidence.py` | `RouteAConceptRow` | `keyword_id` | `max_length=64` | - | protocol-bound | keep | R524 |
| 884 | `sam3_contracts.py` | `SamQuery` | `boxes` | `max_length=32` | - | protocol-bound | keep | R525 |
| 885 | `sam3_contracts.py` | `SamRequest` | `queries` | `max_length=SAM_REQUEST_MAX_QUERIES` | - | protocol-bound | keep | R526 |
| 886 | `sprint4_evaluation.py` | `ExpectationMismatch` | `expectation_id` | `max_length=128` | - | artifact-bound | keep | R527 |
| 887 | `sprint4_evaluation.py` | `ExpectationMismatch` | `codes` | `max_length=4` | - | protocol-bound | keep | R528 |
| 888 | `sprint4_evaluation.py` | `RawAttemptArtifact` | `artifact_id` | `max_length=128` | - | artifact-bound | keep | R527 |
| 889 | `sprint4_evaluation.py` | `EvaluationCaseRecord` | `run_id` | `max_length=128` | - | artifact-bound | keep | R527 |
| 890 | `sprint4_evaluation.py` | `EvaluationCaseRecord` | `qwen_failure_code` | `max_length=128` | - | protocol-bound | keep | R529 |
| 891 | `sprint4_evaluation.py` | `EvaluationCaseRecord` | `raw_attempt_artifacts` | `max_length=2` | - | protocol-bound | keep | R530 |
| 892 | `sprint4_evaluation.py` | `LunaCaseInput` | `references` | `max_length=16` | - | artifact-bound | keep | R531 |
| 893 | `sprint4_evaluation.py` | `LunaQwenEvidence` | `qwen_failure_code` | `max_length=128` | - | protocol-bound | keep | R529 |
| 894 | `sprint4_evaluation.py` | `LunaQwenEvidence` | `raw_attempt_artifacts` | `max_length=2` | - | protocol-bound | keep | R530 |
| 895 | `sprint4_evaluation.py` | `LunaCaseExport` | `image_sha256s` | `max_length=17` | - | artifact-bound | keep | R531 |
| 896 | `sprint4_evaluation.py` | `LunaEvaluationBundle` | `bundle_id` | `max_length=128` | - | artifact-bound | keep | R527 |
| 897 | `sprint4_evaluation.py` | `LunaEvaluationBundle` | `run_id` | `max_length=128` | - | artifact-bound | keep | R527 |
| 898 | `sprint4_evaluation.py` | `LunaEvaluationBundle` | `cases` | `max_length=14` | - | artifact-bound | keep | R532 |
| 899 | `sprint4_evaluation.py` | `Sprint4EvaluationResult` | `run_id` | `max_length=128` | - | artifact-bound | keep | R527 |
| 900 | `sprint4_evaluation.py` | `Sprint4EvaluationResult` | `records` | `max_length=14` | - | artifact-bound | keep | R532 |
| 901 | `sprint4_evaluation.py` | `Sprint4EvaluationResult` | `resumed_case_ids` | `max_length=14` | - | artifact-bound | keep | R532 |
| 902 | `sprint4_evaluation.py` | `Sprint4EvaluationResult` | `record_paths` | `max_length=14` | - | artifact-bound | keep | R532 |
| 903 | `support_preview.py` | `RelationEnvelopeSelection` | `relation_requirement_ids` | `max_length=64` | - | protocol-bound | keep | R533 |
| 904 | `support_preview.py` | `RelationEnvelopeSelection` | `role_requirement_bindings` | `max_length=64` | - | protocol-bound | keep | R533 |
| 905 | `support_preview.py` | `RelationEnvelopeEvidence` | `relation_requirement_ids` | `max_length=64` | - | protocol-bound | keep | R533 |
| 906 | `technical_verifier.py` | `TechnicalVerificationRequest` | `claimed_candidate_media_type` | `max_length=64` | - | protocol-bound | keep | R534 |
| 907 | `technical_verifier.py` | `TechnicalVerificationReport` | `candidate_media_type` | `max_length=64` | - | protocol-bound | keep | R534 |
| 908 | `technical_verifier.py` | `TechnicalVerificationReport` | `candidate_mode` | `max_length=32` | - | protocol-bound | keep | R534 |
| 909 | `technical_verifier.py` | `TechnicalVerificationReport` | `checks` | `max_length=MAX_TECHNICAL_CHECKS` | - | protocol-bound | keep | R534 |
| 910 | `verification_contracts.py` | `NewIssue` | `affected_requirement_ids` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 911 | `verification_contracts.py` | `StructuralComparison` | `objects` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 912 | `verification_contracts.py` | `VerificationValidationContext` | `requirements` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 913 | `verification_contracts.py` | `VerificationValidationContext` | `preservation_goals` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 914 | `verification_contracts.py` | `VerificationPayload` | `checks` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 915 | `verification_contracts.py` | `VerificationPayload` | `preservation_checks` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 916 | `verification_contracts.py` | `VerificationPayload` | `new_issues` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 917 | `verification_contracts.py` | `VerificationPayload` | `uncertainties` | `max_length=MAX_VERIFICATION_ITEMS` | - | protocol-bound | keep | R535 |
| 918 | `verification_contracts.py` | `VerificationEscalation` | `claude_filled` | `max_length=2 * MAX_VERIFICATION_ITEMS + 1` | - | protocol-bound | keep | R535 |
| 919 | `verification_contracts.py` | `VerificationEscalation` | `disagreements` | `max_length=2 * MAX_VERIFICATION_ITEMS + 1` | - | protocol-bound | keep | R535 |
| 920 | `visual_verifier.py` | `VerificationReference` | `requirement_ids` | `max_length=512` | - | protocol-bound | keep | R536 |
| 921 | `visual_verifier.py` | `VerificationReference` | `preservation_ids` | `max_length=512` | - | protocol-bound | keep | R536 |
| 922 | `visual_verifier.py` | `VisualVerificationRequest` | `preservation_goals` | `max_length=512` | - | protocol-bound | keep | R536 |
| 923 | `visual_verifier.py` | `VisualVerificationRequest` | `count_source_references` | `max_length=512` | - | protocol-bound | keep | R536 |
| 924 | `visual_verifier.py` | `GenerationVerificationRequest` | `requirements` | `max_length=512` | - | protocol-bound | keep | R536 |
| 925 | `visual_verifier.py` | `GenerationVerificationEscalation` | `disagreements` | `max_length=512` | - | protocol-bound | keep | R537 |
| 926 | `wp8_contracts.py` | `<module>` | `RunId` | `max_length=64` | - | protocol-bound | keep | R538 |
| 927 | `wp8_contracts.py` | `<module>` | `ServiceId` | `max_length=128` | - | protocol-bound | keep | R538 |
| 928 | `wp8_contracts.py` | `SuiteSettings` | `case_ids` | `max_length=14` | - | artifact-bound | keep | R539 |
| 929 | `wp8_contracts.py` | `SuiteSettings` | `reference_variant_case_ids` | `max_length=14` | - | artifact-bound | keep | R539 |
| 930 | `wp8_contracts.py` | `ThinkingSettings` | `measured_stages` | `max_length=2` | - | protocol-bound | keep | R540 |
| 931 | `wp8_contracts.py` | `DeliverySettings` | `allowed_asset_formats` | `max_length=3` | - | protocol-bound | keep | R540 |
| 932 | `wp8_contracts.py` | `WP8Settings` | `routes` | `max_length=3` | - | protocol-bound | keep | R540 |
| 933 | `wp8_contracts.py` | `RubricScale` | `anchors` | `max_length=5` | - | protocol-bound | keep | R541 |
| 934 | `wp8_contracts.py` | `parse_wp8_settings` | `raw` | `max_bytes=MAX_SETTINGS_BYTES` | - | safety-bound | keep | R542 |
| 935 | `wp8_contracts.py` | `PlanningEvidence` | `job_state` | `max_length=64` | - | protocol-bound | keep | R538 |
| 936 | `wp8_contracts.py` | `ReleaseEvidence` | `terminal_state` | `max_length=64` | - | protocol-bound | keep | R538 |
| 937 | `wp8_contracts.py` | `RowRecord` | `artifacts` | `max_length=32` | - | protocol-bound | keep | R543 |
| 938 | `wp8_contracts.py` | `ScoreRecord` | `row_slug` | `max_length=256` | - | protocol-bound | keep | R544 |
| 939 | `wp8_contracts.py` | `ScoreRecord` | `scored_at` | `max_length=40` | - | protocol-bound | keep | R544 |
| 940 | `wp8_evaluation.py` | `ProfileRecord` | `route_id` | `max_length=128` | - | protocol-bound | keep | R545 |
| 941 | `wp8_evaluation.py` | `ProfileRecord` | `relative_path` | `max_length=512` | - | artifact-bound | keep | R546 |
| 942 | `wp8_evaluation.py` | `DebitRecord` | `row_slug` | `max_length=256` | - | protocol-bound | keep | R547 |
| 943 | `wp8_evaluation.py` | `DebitRecord` | `job_id` | `max_length=128` | - | protocol-bound | keep | R547 |
| 944 | `wp8_evaluation.py` | `DebitRecord` | `authorization_id` | `max_length=128` | - | protocol-bound | keep | R547 |
| 945 | `wp8_evaluation.py` | `DebitRecord` | `created_at` | `max_length=40` | - | protocol-bound | keep | R548 |
| 946 | `wp8_evaluation.py` | `UnitPlanRecord` | `unit_id` | `max_length=200` | - | protocol-bound | keep | R545 |
| 947 | `wp8_evaluation.py` | `UnitPlanRecord` | `job_id` | `max_length=128` | - | protocol-bound | keep | R547 |
| 948 | `wp8_evaluation.py` | `UnitPlanRecord` | `state` | `max_length=64` | - | protocol-bound | keep | R547 |
| 949 | `wp8_evaluation.py` | `UnitPlanRecord` | `reason_code` | `max_length=128` | - | protocol-bound | keep | R547 |
| 950 | `wp8_evaluation.py` | `UnitPlanRecord` | `bundle_path` | `max_length=512` | - | artifact-bound | keep | R546 |
| 951 | `wp8_evaluation.py` | `UnitPlanRecord` | `planning_evidence_path` | `max_length=512` | - | artifact-bound | keep | R546 |
| 952 | `wp8_evaluation.py` | `UnitPlanRecord` | `submitted_at` | `max_length=40` | - | protocol-bound | keep | R548 |
| 953 | `wp8_evaluation.py` | `UnitPlanRecord` | `settled_at` | `max_length=40` | - | protocol-bound | keep | R548 |
| 954 | `wp8_evaluation.py` | `ForkRecord` | `row_slug` | `max_length=256` | - | protocol-bound | keep | R547 |
| 955 | `wp8_evaluation.py` | `ForkRecord` | `unit_id` | `max_length=200` | - | protocol-bound | keep | R545 |
| 956 | `wp8_evaluation.py` | `ForkRecord` | `parent_job_id` | `max_length=128` | - | protocol-bound | keep | R547 |
| 957 | `wp8_evaluation.py` | `ForkRecord` | `child_job_id` | `max_length=128` | - | protocol-bound | keep | R547 |
| 958 | `wp8_evaluation.py` | `ForkRecord` | `child_state` | `max_length=64` | - | protocol-bound | keep | R547 |
| 959 | `wp8_evaluation.py` | `ForkRecord` | `reviewer_id` | `max_length=128` | - | protocol-bound | keep | R549 |
| 960 | `wp8_evaluation.py` | `ForkRecord` | `created_at` | `max_length=40` | - | protocol-bound | keep | R548 |
| 961 | `wp8_evaluation.py` | `CandidateReviewFile` | `row_slug` | `max_length=256` | - | protocol-bound | keep | R547 |
| 962 | `wp8_evaluation.py` | `CandidateReviewFile` | `reviewer_id` | `max_length=128` | - | protocol-bound | keep | R549 |
| 963 | `wp8_grounding.py` | `PlacementProposal` | `instance_boxes` | `max_length=MAX_PROPOSAL_INSTANCES` | - | protocol-bound | keep | R550 |
| 964 | `edit_batching.py` | `partition_passes` | `bins` | `high=high` | - | protocol-bound | keep | R551 |
| 965 | `edit_batching.py` | `partition_passes` | `bins` | `low=low` | - | protocol-bound | keep | R551 |
| 966 | `edit_batching.py` | `partition_passes` | `bins` | `high=high` | - | protocol-bound | keep | R551 |
| 967 | `edit_batching.py` | `partition_passes` | `bins` | `low=low` | - | protocol-bound | keep | R551 |
| 968 | `curator_retrieval.py` | `CuratorRetrievalRequest` | `query` | `max_length=4096` | - | protocol-bound | keep | R552 |
| 969 | `curator_retrieval.py` | `CuratorRetrievalRequest` | `requirement_id` | `max_length=128` | - | protocol-bound | keep | R487 |
| 970 | `knowledge_production.py` | `ConcreteKnowledgeProductionService.freeze_for_curator` | `existing_owner` | `max_bytes=_BUNDLE_OPERATION_MAX_BYTES` | - | safety-bound | keep | R553 |
| 971 | `knowledge_production.py` | `ConcreteKnowledgeProductionService.get_bundle` | `bundle` | `max_bytes=self._bundle_file_max_bytes()` | - | protocol-bound | keep | R502 |
| 972 | `knowledge_production.py` | `ConcreteKnowledgeProductionService.get_curator_bundle` | `operation` | `max_bytes=_BUNDLE_OPERATION_MAX_BYTES` | - | safety-bound | keep | R553 |
| 973 | `knowledge_production.py` | `ConcreteKnowledgeProductionService.get_curator_bundle` | `owner` | `max_bytes=_BUNDLE_OPERATION_MAX_BYTES` | - | safety-bound | keep | R553 |
| 974 | `wp8_evaluation.py` | `load_frozen_run` | `settings_bytes` | `max_bytes=MAX_SETTINGS_BYTES` | - | safety-bound | keep | R554 |
| 975 | `wp8_evaluation.py` | `load_profile_record` | `data` | `max_bytes=MAX_CONFIG_BYTES` | - | safety-bound | keep | R555 |
| 976 | `wp8_evaluation.py` | `load_profile_source` | `data` | `max_bytes=MAX_CONFIG_BYTES` | - | safety-bound | keep | R555 |
| 977 | `wp8_evaluation.py` | `prepare_run` | `settings_bytes` | `max_bytes=MAX_SETTINGS_BYTES` | - | safety-bound | keep | R554 |
| 978 | `audit_plan.py` | `RegionProposal` | `sam_text` | `max_length=256` | - | protocol-bound | keep | R1 |
| 979 | `auto_reference_evidence.py` | `AutoEditAssignment` | `reference_asset_ids` | `max_length=64` | - | safety-bound | keep | R556 |
| 980 | `claude_settings.py` | `ClaudePlannerPrimarySwitch` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 981 | `claude_settings.py` | `ClaudeEscalationPerRequestSwitch` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 982 | `count_qualification.py` | `<module>` | `ImagePath` | `max_length=512` | - | safety-bound | keep | R557 |
| 983 | `count_qualification.py` | `<module>` | `ClaimText` | `max_length=512` | - | safety-bound | keep | R558 |
| 984 | `count_qualification.py` | `<module>` | `AlternativeCounts` | `max_length=MAX_ALTERNATIVE_COUNTS` | - | safety-bound | keep | R558 |
| 985 | `count_qualification.py` | `CountCase` | `entity` | `max_length=SAM_QUERY_MAX_TEXT_CHARACTERS` | - | protocol-bound | keep | R559 |
| 986 | `count_qualification.py` | `CountCase` | `claims` | `max_length=MAX_CLAIMS_PER_CASE` | - | safety-bound | keep | R558 |
| 987 | `count_qualification.py` | `SamTrialReading` | `phrase` | `max_length=SAM_QUERY_MAX_TEXT_CHARACTERS` | - | protocol-bound | keep | R559 |
| 988 | `count_qualification.py` | `RescoredFrom` | `report_path` | `max_length=512` | - | safety-bound | keep | R557 |
| 989 | `evaluation_cases.py` | `AssetRecord` | `path` | `max_length=512` | - | artifact-bound | keep | R560 |
| 990 | `evaluation_cases.py` | `ReferenceExpectation` | `requirement_ids` | `max_length=MAX_CASE_ITEMS` | - | artifact-bound | keep | R560 |
| 991 | `evaluation_cases.py` | `EvaluationCase` | `title` | `max_length=256` | - | artifact-bound | keep | R560 |
| 992 | `evaluation_cases.py` | `EvaluationCase` | `references` | `max_length=16` | - | artifact-bound | keep | R560 |
| 993 | `evaluation_cases.py` | `EvaluationCase` | `requirements` | `max_length=MAX_CASE_ITEMS` | - | artifact-bound | keep | R560 |
| 994 | `flux2_private_http.py` | `FluxHttpReport` | `base_url` | `max_length=2048` | - | safety-bound | keep | R561 |
| 995 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `output_directory` | `max_length=512` | - | safety-bound | keep | R557 |
| 996 | `gemini_reference_smoke.py` | `ReferenceCall` | `diagnostic_reason` | `max_length=512` | - | safety-bound | keep | R558 |
| 997 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `ledger_path` | `max_length=512` | - | safety-bound | keep | R557 |
| 998 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `ledger_path` | `max_length=512` | - | safety-bound | keep | R557 |
| 999 | `image_generation_client.py` | `GenerationClientSettings.endpoint` | `-` | `max_length=256` | - | protocol-bound | keep | R562 |
| 1000 | `judging_report.py` | `_VerdictEntry` | `note` | `max_length=MAX_NOTE_CHARACTERS` | - | safety-bound | keep | R558 |
| 1001 | `judging_report.py` | `_AgentDocument` | `reviewer` | `max_length=128` | - | protocol-bound | keep | R562 |
| 1002 | `knowledge_auto_bundles.py` | `AutoBundleRights` | `license_id` | `max_length=512` | - | protocol-bound | keep | R563 |
| 1003 | `knowledge_auto_bundles.py` | `AutoBundleRights` | `rights_holder` | `max_length=1024` | - | protocol-bound | keep | R563 |
| 1004 | `knowledge_auto_bundles.py` | `AutoBundleRights` | `attribution_duties` | `max_length=1024` | - | protocol-bound | keep | R563 |
| 1005 | `knowledge_concept_labels.py` | `_ApprovalDecision` | `quote` | `max_length=512` | - | safety-bound | keep | R558 |
| 1006 | `knowledge_concept_labels.py` | `_ApprovalDecision` | `scope` | `max_length=1024` | - | safety-bound | keep | R558 |
| 1007 | `knowledge_concept_labels.py` | `ConceptLabelApproval` | `decisions` | `max_length=16` | - | safety-bound | keep | R558 |
| 1008 | `knowledge_curator_import.py` | `LicenseRule` | `url` | `max_length=512` | - | safety-bound | keep | R564 |
| 1009 | `knowledge_curator_import.py` | `PublisherRule` | `authority_tier` | `max_length=128` | - | protocol-bound | keep | R562 |
| 1010 | `knowledge_curator_import.py` | `RightsClassRule` | `duty` | `max_length=1024` | - | protocol-bound | keep | R563 |
| 1011 | `knowledge_curator_import.py` | `CuratorImportProfile` | `selector` | `max_length=4096` | - | protocol-bound | keep | R565 |
| 1012 | `knowledge_curator_import.py` | `CuratorImportProfile` | `applicability_facet` | `max_length=128` | - | protocol-bound | keep | R562 |
| 1013 | `knowledge_production.py` | `ConcreteKnowledgeProductionService._verify_transition_pointer` | `-` | `max_bytes=_ACTIVE_POINTER_MAX_BYTES` | - | safety-bound | keep | R501 |
| 1014 | `licence_provenance.py` | `<module>` | `LicenceDuty` | `max_length=_MAX_DUTY_CHARACTERS` | - | protocol-bound | keep | R563 |
| 1015 | `licence_provenance.py` | `LicenceEntry` | `license_id` | `max_length=_MAX_LICENCE_ID` | - | protocol-bound | keep | R563 |
| 1016 | `licence_provenance.py` | `LicenceEntry` | `rights_holder` | `max_length=_MAX_HOLDER` | - | protocol-bound | keep | R563 |
| 1017 | `licence_provenance.py` | `LicenceEntry` | `attribution_duties` | `max_length=_MAX_DUTIES` | - | protocol-bound | keep | R563 |
| 1018 | `managed_embeddings.py` | `ManagedEmbeddingSettings` | `instruction` | `max_length=4096` | - | safety-bound | keep | R564 |
| 1019 | `ocr_contracts.py` | `OcrRequest` | `model` | `max_length=256` | - | protocol-bound | keep | R562 |
| 1020 | `preservation_calibration.py` | `PreservationCalibrationManifest` | `rows` | `max_length=MAX_MANIFEST_ROWS` | - | safety-bound | keep | R566 |
| 1021 | `preservation_label_kit.py` | `<module>` | `ProjectRelativePath` | `max_length=512` | - | safety-bound | keep | R557 |
| 1022 | `prompts.py` | `SourceLocator` | `locator` | `max_length=2048` | - | safety-bound | keep | R11 |
| 1023 | `prompts.py` | `XmlNode` | `tag` | `max_length=1024` | - | safety-bound | keep | R11 |
| 1024 | `prompts.py` | `PromptEnvelope` | `raw_content` | `max_length=65536` | - | safety-bound | keep | R11 |
| 1025 | `qwen21_qualification.py` | `Qwen21ServiceResourceEvidence` | `workers` | `max_length=32` | - | protocol-bound | keep | R2 |
| 1026 | `qwen21_qualification.py` | `Qwen21HttpReport` | `base_url` | `max_length=512` | - | safety-bound | keep | R561 |
| 1027 | `r1_cli_manifests.py` | `ReplayReferenceIdentity` | `role_description` | `max_length=2048` | - | protocol-bound | keep | R567 |
| 1028 | `r1_cli_manifests.py` | `ReplayReferenceArtifact` | `role_description` | `max_length=2048` | - | protocol-bound | keep | R567 |
| 1029 | `r1_cli_manifests.py` | `VisualReplayArtifact` | `references` | `max_length=64` | - | safety-bound | keep | R556 |
| 1030 | `references.py` | `ReferenceAssertion` | `predicate` | `max_length=256` | - | protocol-bound | keep | R562 |
| 1031 | `references.py` | `ReferenceAssertion` | `selector` | `max_length=4096` | - | protocol-bound | keep | R565 |
| 1032 | `references.py` | `ReferenceAssertion` | `authority_tier` | `max_length=128` | - | protocol-bound | keep | R562 |
| 1033 | `references.py` | `RightsPolicy` | `license_id` | `max_length=512` | - | protocol-bound | keep | R563 |
| 1034 | `references.py` | `RightsPolicy` | `rights_holder` | `max_length=1024` | - | protocol-bound | keep | R563 |
| 1035 | `references.py` | `ReferenceBindingCandidate` | `selector` | `max_length=4096` | - | protocol-bound | keep | R565 |
| 1036 | `requirement_planner.py` | `PlannerProviderDescriptor` | `endpoint` | `max_length=2048` | - | safety-bound | keep | R561 |
| 1037 | `reviewed_plan_lineage.py` | `LineageReference` | `binding_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R568 |
| 1038 | `reviewed_plan_lineage.py` | `LineageReference` | `requirement_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R568 |
| 1039 | `route_a_evidence.py` | `RouteAConceptRow` | `asset_ids` | `max_length=MAX_ROUTE_A_ASSETS` | - | safety-bound | keep | R569 |
| 1040 | `route_a_evidence.py` | `RouteAConceptRow` | `bound` | `max_length=MAX_ROUTE_A_RECORDS` | - | safety-bound | keep | R569 |
| 1041 | `sam_count_route.py` | `SamConceptRecord` | `entity_text` | `max_length=512` | - | safety-bound | keep | R570 |
| 1042 | `service_contracts.py` | `<module>` | `PublicText` | `max_length=256` | - | protocol-bound | keep | R571 |
| 1043 | `sprint4_evaluation.py` | `ExpectationMismatch` | `plan_requirement_ids` | `max_length=64` | - | artifact-bound | keep | R560 |
| 1044 | `sprint4_evaluation.py` | `RawAttemptArtifact` | `relative_path` | `max_length=512` | - | artifact-bound | keep | R560 |
| 1045 | `sprint4_evaluation.py` | `EvaluationCaseRecord` | `missing_expectation_ids` | `max_length=64` | - | artifact-bound | keep | R560 |
| 1046 | `sprint4_evaluation.py` | `EvaluationCaseRecord` | `mismatched_expectations` | `max_length=64` | - | artifact-bound | keep | R560 |
| 1047 | `sprint4_evaluation.py` | `LunaReferenceInput` | `requirement_ids` | `max_length=64` | - | artifact-bound | keep | R560 |
| 1048 | `sprint4_evaluation.py` | `LunaCaseInput` | `title` | `max_length=256` | - | artifact-bound | keep | R560 |
| 1049 | `sprint4_evaluation.py` | `Sprint4EvaluationResult` | `luna_bundle_path` | `max_length=512` | - | artifact-bound | keep | R560 |
| 1050 | `support_preview.py` | `CountSelectionApproval` | `selected_mask_sha256s` | `max_length=128` | - | protocol-bound | keep | R572 |
| 1051 | `support_preview.py` | `PluralCandidateApproval` | `candidate_ids` | `max_length=128` | - | protocol-bound | keep | R572 |
| 1052 | `test_ui/prompt_texts.py` | `PromptTextStore.read` | `document` | `max_bytes=_MAX_FILE_BYTES` | - | safety-bound | keep | R573 |
| 1053 | `vast_host.py` | `_manifest_files` | `data` | `max_bytes=MAX_MANIFEST_BYTES` | - | safety-bound | keep | R574 |
| 1054 | `verification_contracts.py` | `<module>` | `BoundedUncertainty` | `max_length=MAX_UNCERTAINTY_TEXT` | - | protocol-bound | keep | R575 |
| 1055 | `visual_verifier.py` | `VerificationCountReading` | `noun_quote` | `max_length=4096` | - | protocol-bound | keep | R576 |
| 1056 | `visual_verifier.py` | `VerificationRequirementInput` | `text` | `max_length=4096` | - | protocol-bound | keep | R576 |
| 1057 | `visual_verifier.py` | `VerificationRequirementInput` | `count_text` | `max_length=4096` | - | protocol-bound | keep | R576 |
| 1058 | `visual_verifier.py` | `VerificationRequirementInput` | `count_entities` | `max_length=4096` | - | protocol-bound | keep | R576 |
| 1059 | `visual_verifier.py` | `VerificationRequirementInput` | `count_entities` | `max_length=512` | - | protocol-bound | keep | R577 |
| 1060 | `visual_verifier.py` | `VerificationPreservationInput` | `text` | `max_length=4096` | - | protocol-bound | keep | R576 |
| 1061 | `visual_verifier.py` | `VerificationReference` | `role_description` | `max_length=2048` | - | protocol-bound | keep | R567 |
| 1062 | `visual_verifier.py` | `VisualVerificationRequest` | `references` | `max_length=64` | - | safety-bound | keep | R556 |
| 1063 | `visual_verifier.py` | `GenerationVerificationRequest` | `references` | `max_length=64` | - | safety-bound | keep | R556 |
| 1064 | `vlm_diagnostic.py` | `DiagnosticVerificationInput` | `candidate` | `max_length=512` | - | safety-bound | keep | R557 |
| 1065 | `vlm_diagnostic.py` | `DiagnosticVerificationInput` | `preservation_goals` | `max_length=16` | - | safety-bound | keep | R558 |
| 1066 | `vlm_diagnostic.py` | `DiagnosticVerificationInput` | `change_scope` | `max_length=16` | - | safety-bound | keep | R558 |
| 1067 | `vlm_diagnostic.py` | `DiagnosticCase` | `source` | `max_length=512` | - | safety-bound | keep | R557 |
| 1068 | `vlm_diagnostic.py` | `DiagnosticCase` | `prompt` | `max_length=MAX_CASE_PROMPT_CHARACTERS` | - | safety-bound | keep | R558 |
| 1069 | `vlm_diagnostic.py` | `DiagnosticCaseFile` | `cases` | `max_length=MAX_DIAGNOSTIC_CASES` | - | safety-bound | keep | R558 |
| 1070 | `wp8_contracts.py` | `<module>` | `RelativeArtifactPath` | `max_length=512` | - | safety-bound | keep | R557 |
| 1071 | `wp8_contracts.py` | `RequirementVerdict` | `rationale` | `max_length=2048` | - | safety-bound | keep | R558 |
| 1072 | `wp8_contracts.py` | `PreservationVerdict` | `rationale` | `max_length=2048` | - | safety-bound | keep | R558 |
| 1073 | `wp8_contracts.py` | `ScoreRecord` | `requirement_verdicts` | `max_length=64` | - | safety-bound | keep | R558 |
| 1074 | `wp8_contracts.py` | `ScoreRecord` | `preservation_verdicts` | `max_length=64` | - | safety-bound | keep | R558 |
| 1075 | `wp8_contracts.py` | `ScoreRecord` | `rationale` | `max_length=4096` | - | safety-bound | keep | R558 |
| 1076 | `wp8_evaluation.py` | `ProfileRecord` | `source_profile` | `max_length=512` | - | safety-bound | keep | R557 |
| 1077 | `wp8_evaluation.py` | `ProfileRecord` | `development_actor_id` | `max_length=128` | - | protocol-bound | keep | R562 |
| 1078 | `wp8_evaluation.py` | `UnitPlanRecord` | `missing_expectations` | `max_length=256` | - | safety-bound | keep | R566 |
| 1079 | `wp8_evaluation.py` | `UnitPlanRecord` | `mismatched_expectations` | `max_length=256` | - | safety-bound | keep | R566 |
| 1080 | `wp8_evaluation.py` | `ForkRecord` | `planner_model_id` | `max_length=128` | - | protocol-bound | keep | R562 |
| 1081 | `wp8_evaluation.py` | `CandidateReviewFile` | `rationale` | `max_length=65536` | - | safety-bound | keep | R558 |
| 1082 | `wp8_grounding.py` | `GroundingAnnotation` | `admissible_regions` | `max_length=16` | - | safety-bound | keep | R558 |
| 1083 | `wp8_grounding.py` | `GroundingAnnotation` | `protected_boxes` | `max_length=MAX_ANNOTATION_BOXES` | - | safety-bound | keep | R558 |
| 1084 | `wp8_grounding.py` | `GroundingAnnotation` | `kept_objects` | `max_length=MAX_ANNOTATION_BOXES` | - | safety-bound | keep | R558 |
| 1085 | `wp8_grounding.py` | `VisualGroundingReview` | `rationale` | `max_length=2048` | - | safety-bound | keep | R558 |
| 1086 | `wp8_report.py` | `AdjudicationRecord` | `rationale` | `max_length=4096` | - | safety-bound | keep | R558 |
| 1087 | `mark_inventory.py` | `MarkInventoryCapability.inventory` | `parsed` | `max_bytes=self.max_response_bytes` | - | safety-bound | keep | R578 |
| 1088 | `mark_inventory.py` | `MarkInventoryCapability.judge_candidate` | `states` | `max_bytes=self.max_response_bytes` | - | safety-bound | keep | R578 |
| 1089 | `deterministic_composite.py` | `CompositeProvenance` | `sent_scale_x` | `1` | `gt=0` | protocol-bound | keep | R579 |
| 1090 | `deterministic_composite.py` | `CompositeProvenance` | `sent_scale_y` | `1` | `gt=0` | protocol-bound | keep | R579 |

## Reasons

| Id | Class | Rows | Reason |
|---|---|---|---|
| R1 | protocol-bound | 19 | Bounded observation-plan representation shared by wire construction and decoding. |
| R2 | protocol-bound | 18 | index or count field of an evidence record fixed by the qualification protocol |
| R3 | protocol-bound | 23 | count/coordinate grammar of the observation wire schema |
| R4 | protocol-bound | 18 | seed range of the sampler or provider wire (signed 32/64-bit integer) |
| R5 | protocol-bound | 1 | TCP/UDP port range of the socket API (16-bit) |
| R6 | artifact-bound | 45 | SQLite INTEGER storage limit (signed 64-bit): the largest value the ledger column, count parameter or evidence integer can hold; not a deployment ceiling |
| R7 | protocol-bound | 79 | mathematical or format domain of the quantity (unit interval, cosine, 8-bit value, quality scale, rubric scale) |
| R8 | protocol-bound | 13 | documented parameter range of the OpenAI-compatible, Gemini or Anthropic API |
| R9 | protocol-bound | 7 | 16-bit socket port domain with zero disallowed for a configured listener. |
| R10 | protocol-bound | 2 | int32 wire width of top_k on the narrowest supported runtime (llama.cpp int32_t, vlm_runtime.MAX_TOP_K); vLLM and SGLang take larger ints, so the shared bound is the narrowest |
| R11 | safety-bound | 6 | parser, archive or import bound that guards against hostile or corrupt input |
| R12 | protocol-bound | 1 | int32 argument width of the llama-server --main-gpu flag; no deployment choice is clamped |
| R13 | protocol-bound | 12 | Mathematical range of the named normalized fraction, score, overlap or cosine. |
| R14 | protocol-bound | 1 | queries one SAM request can carry (SamRequest.queries, versioned request schema); the service setting follows the wire, so a larger value could never be reached |
| R15 | protocol-bound | 3 | u32 length prefix of the worker frame protocol; the profile value is the guard on peer input |
| R16 | artifact-bound | 8 | property of the pinned model or provider model family |
| R17 | protocol-bound | 6 | implementation capability stated in the source: the stage implements no more repair or retry than this, a larger value would be ignored |
| R18 | protocol-bound | 5 | item-count bound of a versioned wire or record schema (changing it needs a schema version) |
| R19 | protocol-bound | 1 | documented request limit of the provider API ("20MB", read as 20,000,000 bytes to fail closed) |
| R20 | protocol-bound | 1 | payload or pixel bound of a versioned wire contract between services |
| R21 | protocol-bound | 2 | text length of the concept wire request (CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT); a unit test keeps it equal to the concept_pool_contracts bound |
| R22 | protocol-bound | 1 | seed range of the editor wire (EditRequest.seed) and of the placement record that stores it: a non-negative signed 64-bit integer; not the VLM sampler's int32 seed, which this field wrongly borrowed before A3 |
| R23 | protocol-bound | 1 | Technical pixel differences are expressed in decoded 8-bit channel units. |
| R24 | protocol-bound | 3 | SAM wire bound of 128 candidates per query; the plural probe asks for one more as a sentinel and clamps at the wire, so the profile follows the wire |
| R25 | protocol-bound | 1 | concept-pool-v1 wire carries at most MAX_WIRE_POOL_CONCEPTS concepts (256, pinned equal by a test); a larger pool limit could never be reached |
| R26 | protocol-bound | 1 | query characters of the knowledge auto-bundle request schema (named wire constant); the profile follows the wire |
| R27 | safety-bound | 1 | decompression-bomb bound on a reference decoded once before downscaling (_REFERENCE_DECODE_PIXELS_LIMIT; PM ruling, decision 462 spirit) |
| R28 | protocol-bound | 2 | fixed-width identifier or index field of an artifact name or record |
| R29 | protocol-bound | 1 | mathematical domain (PM ruling A3): a share of the job deadline in (0, 1]; above 1 no round could fit the job deadline, which the start rule already checks |
| R30 | artifact-bound | 1 | planner ledger vocabulary (PM ruling A3): requirement_ledger.py:458 refuses two attempts of one kind per provider and the stage labels every attempt after the first reevaluation, so a third local attempt cannot be recorded |
| R31 | protocol-bound | 1 | index or count field of an evidence record fixed by the qualification protocol (the planner attempt sequence PLANNER_ATTEMPT_PROTOCOL_LIMIT that the ledger and the profile requirement_planner.max_attempts share) |
| R32 | protocol-bound | 1 | count of the preservation goals of a pipeline input, fixed at 512 by the verifier chain (VerificationValidationContext, ResultGateInput, the visual verifier and the R1 manifests each bound it at 512); the intake keeps the same wire bound so a larger list is refused there and not by a later stage |
| R33 | protocol-bound | 1 | count of the preservation bindings of an editor request, MAX_BINDINGS (512), the same bound as the verification item list that the result gate reads; support assembly refuses a larger union by name before the request is built |
| R34 | artifact-bound | 2 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); the FLUX-only evidence record echoes the listener cap that the same constant bounds |
| R35 | artifact-bound | 2 | property of the pinned model or provider model family (FLUX2_KLEIN_MAX_REFERENCE_IMAGES, the BFL Klein card count; the FLUX-only HTTP evidence record echoes the same constant that the profile count is checked against) |
| R36 | protocol-bound | 1 | the live FLUX.2 smoke sends at most two cases in one native-list call (case_names has the same bound); the record mirrors that fixed scenario |
| R37 | protocol-bound | 2 | mathematical unit interval; the actual acceptance floor is required qualification fixture-plan configuration |
| R38 | artifact-bound | 1 | float cutoff arithmetic of a REAL ledger column: the integer is converted to a double, so the bound only keeps that conversion in range (an int above 2**1023 raises OverflowError); it is not the SQLite INTEGER limit and clamps no deployment value |
| R39 | protocol-bound | 1 | width of the licence identifier of the durable licence record (LicenceEntry, 512 characters); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R40 | protocol-bound | 1 | width of the rights holder of the durable licence record (LicenceEntry, 1,024 characters); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R41 | protocol-bound | 1 | count of the attribution duties of the durable licence record (LicenceEntry, 32 items); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R42 | safety-bound | 1 | authentication PIN policy bound |
| R43 | protocol-bound | 1 | mathematical domain of a percentile (0 to 100), not a deployment choice |
| R44 | artifact-bound | 1 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); only the FLUX route downscales, a Qwen-Image reference is never resized |
| R45 | protocol-bound | 1 | length of an unlocated reply excerpt in a stored planner-attempt record: the reply schema already caps an excerpt at MAX_LEDGER_TEXT characters, so the record's length field cannot exceed what the parser accepts (the record keeps the length, never the text) |
| R46 | protocol-bound | 1 | index or count field of an evidence record fixed by the qualification protocol (union of the optional requirement ids and the optional preservation ids, each capped at MAX_GATE_REASONS in ResultGateInput) |
| R47 | protocol-bound | 1 | utilization fraction: it cannot exceed 1.0 (mathematical domain of the quantity); the lower bound 0.5 is checked next to it |
| R48 | protocol-bound | 2 | bytes per cache element: the widest floating-point element is 8 bytes (format domain of the quantity) |
| R49 | safety-bound | 1 | MAX_PROBE_INPUT_IMAGES: a reference-count probe never sends more input images than this safety constant in one request; the command line is tied to it |
| R50 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_REWRITE_CALLS, tied by test) |
| R51 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_LEDGER_CALLS, tied by test) |
| R52 | protocol-bound | 11 | Versioned planner/count reply parser bound, shared with its stored evidence record; constrains hostile field representations, not a deployment or model choice. |
| R53 | protocol-bound | 1 | Mathematical domain of a cosine similarity: its exact range is [-1, 1], independent of the configured quality threshold. |
| R54 | protocol-bound | 1 | TCP/UDP port is a 16-bit unsigned protocol field; the configured listener port must be representable. |
| R55 | protocol-bound | 1 | Mirrors the versioned SAM request wire bound (SamQuery.max_candidates le=128, sam3_contracts.py): the correction profile must not accept a value the SAM service refuses. |
| R56 | protocol-bound | 3 | Query parameter of a knowledge-store list endpoint whose upper bound is the validated profile value KnowledgeApiSettings.record_scan_limit (a variable, not a source literal; the scanner matches the keyword); the profile value itself is bounded by SQLITE_COUNT_LIMIT_MAX. |
| R57 | protocol-bound | 1 | Managed Images Edit derives its input cardinality from ImagesEditExtensionField and requires unique entries. |
| R58 | protocol-bound | 1 | The Images Edit client derives its input cardinality from ImagesEditExtensionField and requires unique entries. |
| R59 | protocol-bound | 1 | Unique scopes must be a subset of the exact receiver route scope vocabulary; its cardinality is the ceiling. Governing consumer: config.py:314-327,6745-6749; knowledge_service_identity.py:76,108. |
| R60 | protocol-bound | 1 | Unique media types must be a subset of the three raster decode media types; its cardinality is the ceiling. Governing consumer: config.py:328,6772-6776; knowledge_auto_bundles.py:282-284. |
| R61 | protocol-bound | 1 | The client rejects duplicates and anything outside the same three-type raster wire domain. Governing consumer: config.py:328,8697-8702; auto_reference_client.py:234. |
| R62 | protocol-bound | 1 | profile_provider_id admits only local, claude or gemini; every legal wire symbol is shorter than 64 characters. Governing consumer: config.py:9034-9040; vlm_provider_ids.py:31-35,82-93. |
| R63 | protocol-bound | 1 | The label must equal evidence_class_of(provider_id), a closed evidence vocabulary whose longest value fits 64 characters. Governing consumer: config.py:9165-9169; concept_selection_schema.py:54-66,186-194. |
| R64 | protocol-bound | 1 | profile_provider_id admits only the three explicit provider wire symbols, all shorter than 64 characters. Governing consumer: config.py:9140-9142; vlm_provider_ids.py:31-35,82-93. |
| R65 | protocol-bound | 1 | profile_provider_id admits only the three explicit provider wire symbols, all shorter than 64 characters. Governing consumer: config.py:9938-9943; vlm_provider_ids.py:31-35,82-93. |
| R66 | protocol-bound | 1 | resolve_prompt accepts only the registered prompt ids, each shorter than 128 characters, and checks its exact digest. Governing consumer: config.py:9204; concept_selection_prompts.py:354-368,386-399. |
| R67 | protocol-bound | 1 | The parser accepts only (), (same,) or (same,narrower), depending on prompt kind; no legal relation tuple exceeds two. Governing consumer: config.py:9204; concept_selection_prompts.py:34,371-383. |
| R68 | protocol-bound | 1 | profile_provider_id admits only the three explicit provider wire symbols, all shorter than 64 characters. Governing consumer: config.py:10691-10696; vlm_provider_ids.py:31-35,82-93. |
| R69 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:1058-1061 service-id grammar; contracts.py:82-88 RegistryId used in service evidence |
| R70 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:1292-1295 service-id grammar; contracts.py:82-88 RegistryId |
| R71 | artifact-bound | 4 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:3221-3290,3627-3642 approved Qwen/FLUX component and safetensors package identities; fixed family/variant/task/format strings |
| R72 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. editor_package_identity.py:107 quantization_profile width128; config.py:3221-3290,3627-3642 approved package identities |
| R73 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. images_edit_endpoint.py:100,295-304 model multipart field byte bound; openai_transport_safety.py:25-35 identifier parser |
| R74 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:14376-14389 route model binding; OpenAIImagesEditorSettings.model / images_edit_endpoint.py:100,295-304 (128); editor_package_identity.py:113 package model id |
| R75 | safety-bound | 2 | PM ruling C4A-UPSTREAM-01(b): bounded parsing of runtime-generated non-choice metadata. Producer: sqlite_driver.py:122,129,172-200; gemini_smoke.py:444-446,574-576. |
| R76 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:5023-5040 PLANNER_CHAIN_COMBINATIONS; :5524-5529 rejects unsupported sequences, at most two members |
| R77 | protocol-bound | 1 | C4a QA F1/F2. Knowledge import bounds the input by its structural-validator media vocabulary and requires a unique subset. |
| R78 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:96-102,208-211 immutable embeddinggemma2 query prompt-name allowlist |
| R79 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:96-102,208-211 immutable embeddinggemma2 document prompt-name allowlist |
| R80 | protocol-bound | 1 | C4a QA F1/F2. The embedding protocol uses a unique subset of EmbeddingModality with text required by the family validator. |
| R81 | protocol-bound | 1 | C4a QA F1/F2. The embedding image protocol uses a unique subset of EMBEDDING_IMAGE_MEDIA_TYPES validated by the embedding family. |
| R82 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. knowledge_contracts.py:452 actor_id RegistryId; contracts.py:82-88 width128; config.py:6693-6698 development-actor grammar |
| R83 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:751-777 gateway-actor grammar; knowledge_contracts.py:452 actor_id RegistryId / contracts.py:82-88 |
| R84 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. correction_http_client.py:133 expected_service_id width128; contracts.py:82-88 and r1_cli_manifests.py:90 service_id RegistryId |
| R85 | protocol-bound | 2 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): correction_jobs_api.py:1791-1796 / correction_production.py:299-303 forwards the actor; correction_jobs.py:877,97,5517-5519 validates actor_id with the 128-character identifier grammar. |
| R86 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. vlm_provider_ids.py:31-35 closed provider ids; config.py:8033-8037 profile_provider_id normalizer |
| R87 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. dino_server.py:80 request.model width256; ocr_contracts.py:76 inherited text-reader request.model width256 |
| R88 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. contracts.py:330 CorrectionRequest.provider_profile_id uses RegistryId from :82-88 (128) |
| R89 | safety-bound | 2 | orphan client schema, no constructor (src/image_correction/config.py:11120; src/image_correction/concept_retrieval_client.py:30,63,69; grep src/ scripts/ tools/); retained safety-bound by PM closeout ruling. |
| R90 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:54,145-148 generator-id grammar (64); run_generation_e2e.py:352 (128); shared GENERATOR_ID_PATTERN and RegistryId at load |
| R91 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:127 aspect-ratio four-digit grammar; run_generation_e2e.py:386-389 fullmatch; shared ASPECT_RATIO_PATTERN at load |
| R92 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:128 size four-digit grammar; run_generation_e2e.py:391 fullmatch; shared SIZE_PATTERN at load |
| R93 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. contracts.py:82-88 RegistryId (128); run_generation_e2e.py:424-428 consumer TypeAdapter; shared RegistryId at load |
| R94 | protocol-bound | 1 | The repair evidence records at most one index per entry of the bounded first planner reply (decision 795). |
| R95 | protocol-bound | 1 | The admission evidence records at most one dropped span per non_visual row of the bounded planner reply (n7fx3). |
| R96 | safety-bound | 3 | The registered edit document reuses the source approval parser's 1000-entry intake limit. |
| R97 | artifact-bound | 1 | The exact member length comes from the authenticated snapshot manifest and bounds the member read. |
| R98 | artifact-bound | 1 | The reviewed unpacked Mistral snapshot manifest explicitly excludes archive members from its authenticated file inventory. |
| R99 | safety-bound | 1 | Bounds untrusted manifest allocation before JSON decode and pinned digest validation. |
| R100 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:79. |
| R101 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:80. |
| R102 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:81. |
| R103 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:82. |
| R104 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:84. |
| R105 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:85. |
| R106 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:86. |
| R107 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:123. |
| R108 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:124. |
| R109 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:126. |
| R110 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:127. |
| R111 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:128. |
| R112 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:129. |
| R113 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:145. |
| R114 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:146. |
| R115 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:147. |
| R116 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:148. |
| R117 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:149. |
| R118 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:150. |
| R119 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:151. |
| R120 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:152. |
| R121 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:153. |
| R122 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:154. |
| R123 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:155. |
| R124 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:156. |
| R125 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:157. |
| R126 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:158. |
| R127 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:159. |
| R128 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:92. |
| R129 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:93. |
| R130 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:94. |
| R131 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:95. |
| R132 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:96. |
| R133 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:97. |
| R134 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:98. |
| R135 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:99. |
| R136 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:100. |
| R137 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:101. |
| R138 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:104. |
| R139 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:105. |
| R140 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:106. |
| R141 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:107. |
| R142 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:108. |
| R143 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:109. |
| R144 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:115. |
| R145 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:116. |
| R146 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:123. |
| R147 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:124. |
| R148 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:125. |
| R149 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:126. |
| R150 | protocol-bound | 1 | Bounded mask PNG storage limit matching CompositeRecord.support_mask_png and MAX_MASK_IMAGE_BYTES for durable clipped-dilation re-verification. |
| R151 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:127. |
| R152 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:128. |
| R153 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:129. |
| R154 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:130. |
| R155 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:132. |
| R156 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:133. |
| R157 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:135. |
| R158 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:140. |
| R159 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:141. |
| R160 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:142. |
| R161 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:143. |
| R162 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:144. |
| R163 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:146. |
| R164 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:147. |
| R165 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:148. |
| R166 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:149. |
| R167 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:150. |
| R168 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:151. |
| R169 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:152. |
| R170 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:153. |
| R171 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:154. |
| R172 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:155. |
| R173 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:156. |
| R174 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:158. |
| R175 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:159. |
| R176 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:160. |
| R177 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:161. |
| R178 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:162. |
| R179 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:163. |
| R180 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:165. |
| R181 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:166. |
| R182 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:167. |
| R183 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:169. |
| R184 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:170. |
| R185 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:171. |
| R186 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:172. |
| R187 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:173. |
| R188 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:177. |
| R189 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:183. |
| R190 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:184. |
| R191 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:190. |
| R192 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:191. |
| R193 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:62. |
| R194 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:63. |
| R195 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:64. |
| R196 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:66. |
| R197 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:71. |
| R198 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:72. |
| R199 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:73. |
| R200 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:74. |
| R201 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:75. |
| R202 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:76. |
| R203 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:78. |
| R204 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:86. |
| R205 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:87. |
| R206 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:88. |
| R207 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:89. |
| R208 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:90. |
| R209 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:92. |
| R210 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:94. |
| R211 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:95. |
| R212 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:96. |
| R213 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:97. |
| R214 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:100. |
| R215 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:102. |
| R216 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:107. |
| R217 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:108. |
| R218 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:109. |
| R219 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:110. |
| R220 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:111. |
| R221 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:112. |
| R222 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:113. |
| R223 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:114. |
| R224 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:115. |
| R225 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:122. |
| R226 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:123. |
| R227 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:124. |
| R228 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:125. |
| R229 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:126. |
| R230 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:127. |
| R231 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:129. |
| R232 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:130. |
| R233 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:131. |
| R234 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:132. |
| R235 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:133. |
| R236 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:134. |
| R237 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:135. |
| R238 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:136. |
| R239 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:137. |
| R240 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:143. |
| R241 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:147. |
| R242 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:148. |
| R243 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:149. |
| R244 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:151. |
| R245 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:152. |
| R246 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:153. |
| R247 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:154. |
| R248 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:155. |
| R249 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:156. |
| R250 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:157. |
| R251 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:158. |
| R252 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:161. |
| R253 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:69. |
| R254 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:72. |
| R255 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:74. |
| R256 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:78. |
| R257 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:79. |
| R258 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:80. |
| R259 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:81. |
| R260 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:82. |
| R261 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:83. |
| R262 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:84. |
| R263 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:85. |
| R264 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:86. |
| R265 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:87. |
| R266 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:88. |
| R267 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:89. |
| R268 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:90. |
| R269 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:91. |
| R270 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:92. |
| R271 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:93. |
| R272 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:94. |
| R273 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:95. |
| R274 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:96. |
| R275 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:97. |
| R276 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:98. |
| R277 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:101. |
| R278 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:102. |
| R279 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:103. |
| R280 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:104. |
| R281 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:106. |
| R282 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:107. |
| R283 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:108. |
| R284 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:109. |
| R285 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:111. |
| R286 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:113. |
| R287 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:114. |
| R288 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:115. |
| R289 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:116. |
| R290 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:117. |
| R291 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:118. |
| R292 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:119. |
| R293 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:120. |
| R294 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:121. |
| R295 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:123. |
| R296 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:124. |
| R297 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:125. |
| R298 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:126. |
| R299 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:127. |
| R300 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:128. |
| R301 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:134. |
| R302 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:135. |
| R303 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:136. |
| R304 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:140. |
| R305 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:142. |
| R306 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:143. |
| R307 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:144. |
| R308 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:145. |
| R309 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:146. |
| R310 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:147. |
| R311 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:148. |
| R312 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:149. |
| R313 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:150. |
| R314 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:158. |
| R315 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:165. |
| R316 | protocol-bound | 22 | Knowledge API cursor, revision precondition or idempotency identifier width. |
| R317 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:70. |
| R318 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:74. |
| R319 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:75. |
| R320 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:77. |
| R321 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:84. |
| R322 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:102. |
| R323 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:104. |
| R324 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:106. |
| R325 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:107. |
| R326 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:112. |
| R327 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:113. |
| R328 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:147. |
| R329 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:151. |
| R330 | protocol-bound | 1 | Closed Qwen vision-smoke reply schema bounds the compact concurrency observation summary. |
| R331 | protocol-bound | 1 | Closed Qwen vision-smoke reply schema bounds the single dominant-colour label. |
| R332 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:60. |
| R333 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:81. |
| R334 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:123. |
| R335 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:126. |
| R336 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:133. |
| R337 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:139. |
| R338 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:158. |
| R339 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:65. |
| R340 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:70. |
| R341 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:74. |
| R342 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:79. |
| R343 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:84. |
| R344 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:86. |
| R345 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:111. |
| R346 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:112. |
| R347 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:118. |
| R348 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:120. |
| R349 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:132. |
| R350 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:133. |
| R351 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:134. |
| R352 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:147. |
| R353 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:57. |
| R354 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:58. |
| R355 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:59. |
| R356 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:60. |
| R357 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:67. |
| R358 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:94. |
| R359 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:82. |
| R360 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:83. |
| R361 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:87. |
| R362 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:88. |
| R363 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:91. |
| R364 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:98. |
| R365 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:99. |
| R366 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:100. |
| R367 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:109. |
| R368 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:112. |
| R369 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:116. |
| R370 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:118. |
| R371 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:120. |
| R372 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:123. |
| R373 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:125. |
| R374 | protocol-bound | 1 | Resolved 2026-11-24 (read, reasoned). Distinct identities, not calls. One placement audit uses one client: every audit execution opens one `with self._service_context(), self._client_context() as client` (`audit_service.py:558`, `:704`, `:807`, `:912`), and `model_identity` is that client's `_model_id` (`audit_provider_clients.py:409`), so `execution.answerers` holds one identity per audit; the many calls (`MAX_PLACEMENT_CALLS` 1,024) add replies, not identities. Consumers agree: `correction_gate.py:304-314` and `placement_verification.py:566-571` need a unique non-empty list that contains the receipt model and have no length rule. 64 is the stored-evidence list width. Not run live; a future multi-client audit would need 65 distinct identities to fail. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:112. |
| R375 | protocol-bound | 1 | The question is the ledger's own question text under the same constant; the ledger field itself was not opened. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:122. |
| R376 | protocol-bound | 1 | Placement reply wire represents a box as four coordinates on the defined coordinate grid. |
| R377 | protocol-bound | 2 | Observation reply and parser share the documented R-195 count domain of 0 through 999. |
| R378 | protocol-bound | 2 | Observation wire emits the same bounded list schema its parser enforces and names the bounds refusal. |
| R379 | protocol-bound | 1 | RFC 9110 section 15 limits HTTP status codes to the integers 100 through 599. |
| R380 | safety-bound | 1 | Z3: planner reply, `MAX_LEDGER_TEXT` 4,096. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:92. |
| R381 | protocol-bound | 2 | The planner wire and ledger share the checked numeric representation from planner_wire_schema.py and language_fields.py. The stored value carries a bound model count. |
| R382 | protocol-bound | 6 | The planner wire and ledger share the 512-item protocol domain. Selector or dependency identifiers must address admitted rows, and readers check membership. |
| R383 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:93. |
| R384 | safety-bound | 1 | Z3 (stored copy of a capped reply field). Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:94. |
| R385 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:95. |
| R386 | protocol-bound | 1 | `contracts/REQUIREMENT_PLANNER.md:199` ("the root `language` (at most 8 BCP 47 tags)"); wire schema `planner_wire_schema.py:309` `maxItems`. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:96. |
| R387 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:97. |
| R388 | safety-bound | 1 | Source comment `:833`: never more reasons than the checker has distinct checks. The count of distinct checks was not enumerated this turn (`unmeasured`); the pattern `_REASON_CODE` bounds each code. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:98. |
| R389 | protocol-bound | 1 | Producers are fixed strings; 256 never binds. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:99. |
| R390 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:100. |
| R391 | safety-bound | 1 | Z3. Joined carrier text above 4,096: `unmeasured`. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:101. |
| R392 | safety-bound | 1 | Stored diagnostic evidence is truncated with an explicit omitted counter, never refused. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:102. |
| R393 | safety-bound | 1 | As row 44. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:103. |
| R394 | safety-bound | 1 | As row 44. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:104. |
| R395 | safety-bound | 1 | Evidence record size; producer truncation equals the field width. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:105. |
| R396 | safety-bound | 1 | As row 47. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:106. |
| R397 | protocol-bound | 1 | `contracts/REQUIREMENT_PLANNER.md:78`: "at most 4096 characters in the payload". Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:107. |
| R398 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:108. |
| R399 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:109. |
| R400 | safety-bound | 1 | Z3. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:110. |
| R401 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:111. |
| R402 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:112. |
| R403 | safety-bound | 1 | Z3. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:113. |
| R404 | safety-bound | 2 | Context strings are untrusted locations in the planner reply. The same wire width and local parser bound each field before exact source-span binding. |
| R405 | protocol-bound | 1 | The distinct codes come from the closed `PlannerIssueCode` set, far below 512 (set size not counted this turn). Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:114. |
| R406 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:115. |
| R407 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:117. |
| R408 | protocol-bound | 1 | As row 38. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:118. |
| R409 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:119. |
| R410 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:120. |
| R411 | safety-bound | 1 | Z3 (stored copy). Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:121. |
| R412 | safety-bound | 1 | Bounds a stored locator that can embed prompt-derived key names; refusal by the pydantic model. Enumeration of locator forms: `unmeasured`. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:122. |
| R413 | protocol-bound | 1 | Z2 (`MAX_SHORT_TEXT`). Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:127. |
| R414 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:128. |
| R415 | protocol-bound | 1 | The distinct reason set is a handful of literals; `dict.fromkeys` dedups; 128 is the identifier width. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:129. |
| R416 | protocol-bound | 1 | Z2. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:130. |
| R417 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:131. |
| R418 | protocol-bound | 1 | Z1. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:132. |
| R419 | protocol-bound | 1 | Z2 (`MAX_TRANSPORT_PROMPT`, `..._4B-runtime-03` rows 83, 84). Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:142. |
| R420 | protocol-bound | 1 | Z2. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:143. |
| R421 | protocol-bound | 1 | Z4 (box list bound). Measured in `..._4B-runtime-02` F1: a 64-instance attestation is 2,595 bytes. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:144. |
| R422 | protocol-bound | 1 | Z2: the schema width equals the envelope and never binds the plan evidence. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:145. |
| R423 | protocol-bound | 1 | Z4. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:149. |
| R424 | protocol-bound | 1 | Measured in `..._4B-runtime-02` F1: the largest schema-valid source attestation (256 clauses, 64 instances) is 37,747 bytes, so 262,144 never binds a legal record. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:150. |
| R425 | protocol-bound | 1 | Measured in `..._4B-runtime-02` F1: the largest legal final attestation is 2,595 bytes, so the clamp never binds a legal object (same call as that file's row 86, `protocol-bound`). Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:153. |
| R426 | protocol-bound | 1 | This record keeps only the local planner sequence of one initial call and one repair. |
| R427 | safety-bound | 1 | The core permits at most 64 references as a vendor-neutral safety bound (`docs/note/N016-qwen-image-2-1-weellm-service-planning.md:44`, item 3); the profile ceiling is 10. Reviewed in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:69. |
| R428 | protocol-bound | 2 | Diagnostic wire capacity is derived from the closed role vocabulary and the per-role record limit. record_edit_provider_failure applies that same per-role limit and de-duplicates the records. |
| R429 | protocol-bound | 1 | The stored sequence shares the versioned attempt slots enforced when the profile selects a planner attempt count. |
| R430 | protocol-bound | 2 | Stored placement items follow the kind domain the planner admitted for the placement request. |
| R431 | protocol-bound | 4 | The admitted SAM settings and versioned request, concept reply or result share the SAM wire allocation and count sentinel. |
| R432 | artifact-bound | 1 | File verification reads exactly the recorded artifact length and checks that length and SHA-256 before unlinking. |
| R433 | artifact-bound | 1 | Repeat verification binds the captured file's exact byte length and SHA-256 to the folder manifest. |
| R434 | safety-bound | 1 | Reads the curator configuration through the shared configuration document parser's MAX_CONFIG_BYTES integrity boundary. |
| R435 | artifact-bound | 1 | Reads the owned frozen bundle at exactly the stored length and verifies its SHA-256. |
| R436 | artifact-bound | 1 | Read-after-write verification is bound to exactly the encoded bytes just written and their SHA-256. |
| R437 | protocol-bound | 2 | Automatic-reference evidence carries the same KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS input width as the keyword wire contract. |
| R438 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:87. |
| R439 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:119. |
| R440 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:91. |
| R441 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:118. |
| R442 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:117. |
| R443 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:89. |
| R444 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:90. |
| R445 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:122. |
| R446 | safety-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:120. |
| R447 | safety-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:121. |
| R448 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:98. |
| R449 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:100. |
| R450 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:99. |
| R451 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:101. |
| R452 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:102. |
| R453 | protocol-bound | 1 | Evidence model identity follows the automatic-reference producer's 256-character model ID format. |
| R454 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:96. |
| R455 | safety-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:95. |
| R456 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:97. |
| R457 | protocol-bound | 6 | One result per frozen automatic-bundle keyword. The bundle request and evidence share the bounded keyword domain. |
| R458 | protocol-bound | 1 | Copies the selected AutoBundleEntry record_id, whose parsed wire width is 256 characters. |
| R459 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:108. |
| R460 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:106. |
| R461 | safety-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:109. |
| R462 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:105. |
| R463 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:107. |
| R464 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:103. |
| R465 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:111. |
| R466 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:112. |
| R467 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:114. |
| R468 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:113. |
| R469 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:114. |
| R470 | artifact-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:65. |
| R471 | protocol-bound | 2 | IDs are selected from the same bounded audit-plan requirement registry, which admits at most MAX_PLAN_ITEMS = 512. |
| R472 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:104. |
| R473 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:103. |
| R474 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:93. |
| R475 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:91. |
| R476 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:82. |
| R477 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:81. |
| R478 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:79. |
| R479 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:106. |
| R480 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:105. |
| R481 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:99. |
| R482 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:98. |
| R483 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:83. |
| R484 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:133. |
| R485 | protocol-bound | 1 | Decision 315, 457, 694. Reviewed consumer and current cap in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:132. |
| R486 | protocol-bound | 1 | Persisted generation keyword query carries the bounded retrieval wire query width. |
| R487 | protocol-bound | 2 | Registry identifier bounds on the knowledge API record identifier fields. |
| R488 | protocol-bound | 7 | Versioned automatic-bundle input and replay share the declared query, keyword and facet domains and reject out-of-schema records. |
| R489 | artifact-bound | 1 | The snapshot binds the recorded implemented fusion algorithm identity used by the frozen threshold artifact. |
| R490 | protocol-bound | 1 | The frozen rights-policy record carries the closed attribution-duty collection bound. |
| R491 | protocol-bound | 3 | Parsed, dropped and projected bundle entries use the same record-id width in the versioned bundle record. |
| R492 | protocol-bound | 1 | Copies the reference asset variant identifier with its shared MAX_VARIANT_TAG_CHARACTERS wire format. |
| R493 | protocol-bound | 1 | The automatic bundle names the snapshot through the retrieval record's 128-character snapshot identifier. |
| R494 | protocol-bound | 1 | The approval refers to one owned table basename, not an arbitrary nested deployment path. |
| R495 | protocol-bound | 3 | A single file-name component is validated for the curator's directory import. |
| R496 | protocol-bound | 1 | The separator is a single delimiter code point in the import parser; the operator chooses the actual delimiter. |
| R497 | safety-bound | 1 | The loader bounds curator profile input at the shared MAX_CONFIG_BYTES document parser limit. |
| R498 | artifact-bound | 2 | Exact selected embedding model and revision are part of the index identity supplied to the injected runtime. |
| R499 | protocol-bound | 1 | The applicability context binds a machine entity identifier used by the index relation record. |
| R500 | safety-bound | 3 | Reads the service-owned frozen-operation metadata envelope within its explicit bounded parser budget. |
| R501 | safety-bound | 3 | Reads only the small internal pointer or run state record used to resolve the owned index snapshot. |
| R502 | protocol-bound | 3 | Versioned bundle/snapshot byte envelope derives capacity from validated record counts, embedding dimensions and the serialized per-record budget. |
| R503 | protocol-bound | 1 | One entry per permitted licence use in the closed provenance vocabulary. |
| R504 | protocol-bound | 1 | Closed merged-concept evidence schema uses one binding per bounded target in its graph window. |
| R505 | artifact-bound | 1 | The evidence records the model identity bound to the merged concept read. |
| R506 | protocol-bound | 1 | Count reply grammar uses the count-span parser width shared by the typed count evidence. |
| R507 | protocol-bound | 1 | Width of the structured MIME identifier used to choose the prompt parser. |
| R508 | artifact-bound | 3 | Pinned text encoder closure artifact describes its bounded component structure. |
| R509 | artifact-bound | 9 | Stored qualification identity of the pinned Qwen route and implementation revision. |
| R510 | artifact-bound | 5 | Base and HTTP Qwen qualification artifacts encode the pinned components and one source plus up to nine reference inputs. |
| R511 | protocol-bound | 6 | Qualification protocol records a single managed slot, two callers, one micro-batch and their two per-call outcomes. |
| R512 | artifact-bound | 4 | Recorded route package and capability identifiers produced for the fixed qualification artifact. |
| R513 | safety-bound | 2 | Bounds the versioned qualification provenance parser before hashing and validating the stored record. |
| R514 | artifact-bound | 2 | The pinned Qwen-Image-2.1 package supports ten condition images. Both lists describe the same condition sequence. |
| R515 | protocol-bound | 4 | R1 replay stores the same bounded requirement and preservation ID sets as the audited plan and verifier context. |
| R516 | safety-bound | 1 | R1 replay and smoke CLI readers use the versioned manifest parser's bounded input envelope. |
| R517 | artifact-bound | 1 | The bound is the exact encoded length described by the digest-bound image descriptor. |
| R518 | protocol-bound | 2 | The retrieval snapshot and record identifiers match the corresponding automatic-bundle wire identifier fields. |
| R519 | protocol-bound | 3 | Shared concept and variant widths bound the corresponding store and retrieval wire fields. |
| R520 | protocol-bound | 1 | Bounds a MIME media-type identifier in the typed reference asset record. |
| R521 | protocol-bound | 1 | The extracted source-selector excerpt uses the same MAX_SOURCE_SELECTOR_CHARACTERS invariant as the ledger selector validation. |
| R522 | protocol-bound | 3 | Bounded result-gate evidence variants mirror the per-plan verification item domain and closed result reason record. |
| R523 | protocol-bound | 1 | One verdict per member of the reviewed placement checklist, with the shared checklist capacity. |
| R524 | protocol-bound | 1 | The automatic bundle uses a bounded stable keyword identity to link a recorded concept pick. |
| R525 | protocol-bound | 1 | SAM wire geometry requires a same-sized list of box labels, with the identical 32-item bound. |
| R526 | protocol-bound | 1 | The application request assembler refuses input beyond the same SAM_REQUEST_MAX_QUERIES wire capacity. |
| R527 | artifact-bound | 6 | Machine identity of a frozen Sprint4 evaluation run, requirement expectation or its recorded artifact. |
| R528 | protocol-bound | 1 | Mismatch codes come from the small closed ExpectationMismatchCode enum. |
| R529 | protocol-bound | 2 | The failure code field holds machine result identifiers from the pinned Qwen client, not exception prose. |
| R530 | protocol-bound | 2 | Records the original and single repair output of the reviewed evaluation attempt protocol. |
| R531 | artifact-bound | 2 | Frozen Luna replay has at most sixteen reference images and one case source, all represented by content hashes. |
| R532 | artifact-bound | 4 | Sprint4 report is keyed to the frozen fourteen-case C01–C14 evaluation suite. |
| R533 | protocol-bound | 3 | The selection and evidence sides share the fixed relation-envelope binding schema. |
| R534 | protocol-bound | 4 | Bounds machine media-type/mode identifiers and the finite technical-check record. |
| R535 | protocol-bound | 10 | V06 reply and its bound validation context share MAX_VERIFICATION_ITEMS. A combined escalation lists both families and one overall delta. |
| R536 | protocol-bound | 5 | Verifier request carries the bounded audit-plan identifiers and source-provenance rows checked by the V06 context. |
| R537 | protocol-bound | 1 | One disagreement per bounded generation verification requirement in the escalation record. |
| R538 | protocol-bound | 4 | Width of a machine identifier or lifecycle state in the frozen WP8 record protocol. |
| R539 | artifact-bound | 2 | Case set is bound to the frozen C01–C14 Sprint4 suite. Reference-variant IDs must be a subset. |
| R540 | protocol-bound | 3 | Versioned WP8 route family, output format and measured-stage domains are finite and discriminated. |
| R541 | protocol-bound | 1 | Five levels form the fixed WP8 rubric scale and are validated as an ordered complete set. |
| R542 | safety-bound | 1 | The bootstrap loader bounds the settings document before any settings-derived runtime limit is available. |
| R543 | protocol-bound | 1 | Finite set of named artifact roles produced by the WP8 row contract and validated on replay. |
| R544 | protocol-bound | 2 | Identifier and ISO-8601 timestamp in the versioned WP8 score record. |
| R545 | protocol-bound | 3 | Generated evaluation route and planning-unit identifiers are recorded in the versioned WP8 evidence. |
| R546 | artifact-bound | 3 | Generated run-local record paths identify owned profile, planning bundle and evidence artifacts. |
| R547 | protocol-bound | 11 | Machine IDs and state or reason codes from the owned job evidence carried by the WP8 replay records. |
| R548 | protocol-bound | 4 | Timestamp strings represent producer-generated ISO-8601 instants in this versioned WP8 record. |
| R549 | protocol-bound | 2 | The reviewed-fork and input evidence bind the same scoped reviewer identity field. |
| R550 | protocol-bound | 1 | Proposal geometry records one instance box for each expected instance in the same MAX_PROPOSAL_INSTANCES domain. |
| R551 | protocol-bound | 4 | Partition search visits mathematical lower and upper bounds derived from the group sizes and admitted per-pass edit limit. |
| R552 | protocol-bound | 1 | The retrieval request's wire query width is the same as the published concept retrieval contract. |
| R553 | safety-bound | 3 | Reads an authenticated Curator owner or frozen-operation sidecar within the bounded parser envelope for service-owned metadata. |
| R554 | safety-bound | 2 | WP8 reads its settings under the same input envelope as parse_wp8_settings, before any settings-derived budget exists. |
| R555 | safety-bound | 2 | The receipt and its source are runtime profile YAML documents. WP8 uses the canonical runtime-profile parser's bootstrap envelope before loading or verifying them. |
| R556 | safety-bound | 4 | Reference list of one edit, verification or its replay: the vendor-neutral 64-reference safety bound (docs/note/N016-qwen-image-2-1-weellm-service-planning.md:44, item 3); committed reference_hard_limit / max_reference_images values stay at or below 10, and a larger list is refused by name, never truncated (accepted limit, footer 18). |
| R557 | safety-bound | 10 | Width of a project-relative or run-local path string in an authored file or stored report, parsed before containment resolution (checked separately); the width sets no spend, verdict or deployment value. |
| R558 | safety-bound | 23 | Bounded parse of an operator-, reviewer- or agent-authored input file (qualification set, run plan, case, label, grounding, score or verdict file): a larger entry is refused at load by name, never truncated; an accepted limit (footer 18) that sets no spend, verdict or deployment value. |
| R559 | protocol-bound | 2 | SamQuery text width (SAM_QUERY_MAX_TEXT_CHARACTERS, which sam_count_route.CONCEPT_MAX_CHARACTERS aliases): concept_phrase admits up to it and a verbatim entity is itself the phrase. |
| R560 | artifact-bound | 12 | Field of the frozen Sprint4 C01–C14 evaluation suite or its result record; the frozen suite fits it and a larger value is refused by name. |
| R561 | safety-bound | 3 | Width of a service URL copied from the validated profile endpoint into a qualification report or provider descriptor; bounded parse of the stored record, the endpoint itself is profile configuration. |
| R562 | protocol-bound | 9 | Width of a machine identifier (model, revision, reviewer, actor, authority tier, facet or predicate id) in a versioned record, request or profile that consumers match exactly. |
| R563 | protocol-bound | 10 | Frozen rights-policy field width shared by the knowledge rights policy, the curator rule that writes it, the frozen automatic bundle and the licence provenance record (licence id 512, holder 1,024, duty 1,024, 32 duties). |
| R564 | safety-bound | 2 | Width of a free-text field of an operator-authored profile document (licence URL, embedding instruction): the value is the operator's, the width bounds hostile or corrupt document input and sets no spend or verdict. |
| R565 | protocol-bound | 3 | Knowledge-store assertion selector width shared by the curator import, the stored assertion and the reference binding candidate (4,096). |
| R566 | safety-bound | 3 | List bound of a generated evidence or lineage record read back for replay: producers stay below it (a subset of a bounded parent list) and a larger stored list is refused by name, never truncated. |
| R567 | protocol-bound | 3 | Reference role-description width shared by the verifier request and its R1 replay records (2,048). |
| R568 | protocol-bound | 2 | Subset of the edit request's binding or requirement list, so it shares that list's bound (editor_contracts.MAX_BINDINGS); the former 64 cap refused admitted requests (c13le fix 1, F3). |
| R569 | safety-bound | 2 | Stored route-A row parser limit, refused by name (fail-closed): asset_ids come from one pooled concept and bound follows the keyword's allocations, which the profile's per_keyword_max_references bounds (committed 1-2; allocations carry no source ceiling since c13le); a profile above 4,096 per keyword is refused here, an accepted limit (footer 18). |
| R570 | safety-bound | 1 | Entity text stored in the SAM concept record at the SAM phrase wire width (sam3_contracts.SAM_QUERY_MAX_TEXT_CHARACTERS, 512); an entity above it fails the record instead of the named refusal (reach unmeasured, fail-closed), an accepted limit (footer 18). |
| R571 | protocol-bound | 1 | Versioned service contract v1 public identifier, name and short-detail width, validated by producer and consumer alike. |
| R572 | protocol-bound | 2 | SAM wire bound of 128 candidates per query: a count selection or plural approval lists at most that many SAM candidates or masks. |
| R573 | safety-bound | 1 | Owned test-UI prompt-text document read through the bounded document reader (_MAX_FILE_BYTES); a larger file is refused unread. |
| R574 | safety-bound | 1 | Bounded read of a local artifact manifest before its shape check (MAX_MANIFEST_BYTES, the host tool's JSON file byte cap). |
| R575 | protocol-bound | 1 | V06 verifier reply uncertainty text width (MAX_UNCERTAINTY_TEXT), shared by the reply schema and its parser. |
| R576 | protocol-bound | 5 | Verifier request text carries plan text already bounded by the planner ledger width (MAX_LEDGER_TEXT 4,096). |
| R577 | protocol-bound | 1 | Verifier request list of ledger items, within the planner ledger's 512-item domain (MAX_LEDGER_REQUIREMENTS). |
| R578 | safety-bound | 2 | The mark-inventory reply reader receives the validated response budget of the capability (correction.source_marks.mark_inventory.max_response_bytes, required and at least 1 when enabled, no source ceiling), so an oversized reply is refused instead of parsed; the budget is a profile value, not a source constant. |
| R579 | protocol-bound | 2 | Mathematical downscale/no-upscale invariant for sent_width/width and sent_height/height (le=1 allows a one-axis size_multiple snap while paired with expected == (self.width, self.height) refusal at deterministic_composite.py:1248). |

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
| `config.py` | `PlacementPlanningSettings` | `max_placement_context_bytes` | yes | configurable | prompt budget sized to the deployed VLM context window per slot; the profile value is the guard (PM ruling) |
| `dino_server.py` | `DinoRequest` | `dimensions` | no | configurable | embedding or DINO vector width of the deployed model; the request echoes the setting (DinoRequest follows DinoSettings.dimensions) (PM ruling) |
| `config.py` | `OpenAIImagesEditorSettings` | `max_raw_reference_pixels` | yes | configurable | raw reference decode ceiling: the setting itself is passed as the decode guard (reference_downscale max_decode_pixels, canonical_rgba8 max_image_pixels); only a relation remains (at least reference_max_pixels, present exactly with it); the sweep removed the former EDITOR_SOURCE_MAX_PIXELS_LIMIT check, which was never an le= cap |
| `config.py` | `GenerationCountReseedSettings` | `max_rounds` | yes | configurable | extra-round count of a count reseed (A4, decision 315): required and at least 1, no source ceiling; the loop ends on the job candidate limit, deadline_share or the job deadline, and a round that produces nothing still counts |
| `config.py` | `GenerationConceptSelectionSettings` | `max_reason_characters` | yes | configurable | reply-length budget of the chosen model (A4, decision 315): it becomes the reply schema maxLength and the parser bound; the merged-VLM reason budget is likewise ceiling-free |
| `config.py` | `GenerationReferenceSendSettings` | `max_pixels` | yes | configurable | sent-reference pixel cap, model-dependent (A4, decision 315): the field has no source ceiling; GenerationPipelineSettings.reference_send_fits_generators holds it to FLUX_REFERENCE_MAX_PIXELS for an enabled FLUX.2 generator and the client decode bound covers the rest |
| `editor_concurrency_smoke.py` | `ServiceBatchEvidence` | `slot` | yes | configurable | worker slot index of the deployed service, whose worker count is a profile value (A4, decision 315) |
| `editor_concurrency_smoke.py` | `ServiceWorkerCleanupEvidence` | `slot` | yes | configurable | worker slot index of the deployed service, whose worker count is a profile value (A4, decision 315) |
| `generation_registry.py` | `GeminiGeneratorSettings` | `max_input_tokens` | yes | configurable | input window of the chosen Gemini model, a profile value (A4, decision 315); the prompt-characters relation still binds it |
| `generation_registry.py` | `GeminiGeneratorSettings` | `max_tokens_per_reference_image` | yes | configurable | admission cost of one sent reference image under the chosen Gemini model (A4, decision 315); the documented-default floor still binds it |
| `config.py` | `GpuSharingSettings` | `lease_directory` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `GpuSharingSettings` | `host_service_set` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `GpuLeaseSettings` | `lease_directory` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `GpuLeaseSettings` | `host_service_set` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `VisionReasoningEvidenceSettings` | `output_directory` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `PlannerSchemaFailureCaptureSettings` | `directory` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `VlmDiagnosticSettings` | `api_key_file` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `VlmDiagnosticSettings` | `call_ledger_path` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `config.py` | `VlmDiagnosticSettings` | `evidence_directory` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeNamedEscalationRoleLimits` | `merged_vlm` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeNamedEscalationRoleLimits` | `sam_concept` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeLedgerSettings` | `path` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeNamedSamConcept` | `job_manifest_path` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeEscalationSettings` | `disagreement_directory` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeSettings` | `api_key_file` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeSettings` | `capability_snapshot_path` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `claude_settings.py` | `ClaudeSettings` | `evidence_directory` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `gemini_vlm_settings.py` | `GeminiVlmLedgerSettings` | `path` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `gemini_vlm_settings.py` | `GeminiVlmSettings` | `api_key_file` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `endpoint_settings.py` | `EndpointEntry` | `url` | yes | configurable | C4a: required profile-owned path/URL or role grant; no source ceiling (decisions 315/457/589). |
| `gpu_preflight_profile.py` | `PreflightProfile` | `runtime_profiles` | yes | configurable | PM ruling C4A-UPSTREAM-01(a): all production constructors use the bounded standalone profile reader; field is required with no source ceiling. |
| `test_ui/settings.py` | `ProfileSettings` | `label` | yes | configurable | PM ruling C4A-UPSTREAM-01(a): all production constructors use the bounded standalone profile reader; field is required with no source ceiling. |
| `test_ui/settings.py` | `UiSettings` | `bind_host` | yes | configurable | PM ruling C4A-UPSTREAM-01(a): all production constructors use the bounded standalone profile reader; field is required with no source ceiling. |
| `config.py` | `LanguageFieldAuthorityIdentity` | `report_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. language_fields.py:613-643 and paths.py:139-163 authority report containment; path has no 512-character consumer bound |
| `config.py` | `KnowledgeEmbeddingSettings` | `instruction` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. knowledge_runtime.py:150-163 forwards instruction; embedding_families.py:176-230 prompt ownership/family checks, no 4096-character consumer bound |
| `config.py` | `DinoSettings` | `snapshot_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. dino_settings.py:86-100 path containment; disk catalog dino_smoke.py:117-125,171-183 uses dino_artifacts.py:19,47-51 bounded 1048576-byte reader |
| `config.py` | `DinoSettings` | `cache_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. dino_settings.py:86-100 contained cache path; no consumer width512 |
| `config.py` | `DinoSettings` | `temp_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. dino_settings.py:86-100 contained temp path; no consumer width512 |
| `config.py` | `OcrSettings` | `weights_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. ocr_settings.py:146-173 contained worker weights; no width512 consumer bound |
| `config.py` | `OcrSettings` | `venv_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. ocr_settings.py:37-57,165-173 contained interpreter directory; no width512 consumer bound |
| `config.py` | `OcrSettings` | `cache_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. ocr_settings.py:163 contained cache path; no width512 consumer bound |
| `config.py` | `OcrSettings` | `temp_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. ocr_settings.py:164 contained temp path; no width512 consumer bound |
| `config.py` | `KnowledgeConceptRetrievalSettings` | `model_pool_profile` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. concept_pool_stack.py profile loader and config.py:6914-6960 model-pool profile path; no path width512 consumer |
| `config.py` | `KnowledgeConceptRetrievalSettings` | `catalogue_directory` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. config.py:6914-6960 catalogue directory; native path resolution has no source width512 |
| `config.py` | `KnowledgeConceptPoolSettings` | `model_pool_profile` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. config.py:6963-7035 model-pool profile path; no source width512 consumer |
| `config.py` | `PreservationMetricCalibrationSettings` | `manifest_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. preservation_calibration.py manifest reader via project paths; no width512 path consumer |
| `config.py` | `PreservationMetricCalibrationSettings` | `pre_registration_path` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. preservation_label_kit.py:404 resolves pre-registration path; no width512 consumer |
| `config.py` | `CorrectionReferenceKnowledgeSettings` | `api_key_file` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. config.py:8690-8695 direct secret-child syntax; no source width4096 consumer; no credential file read |
| `config.py` | `GenerationDinoClientSettings` | `api_key_file` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. config.py:9413-9417 direct secret-child syntax; no source width4096 consumer; no credential file read |
| `config.py` | `RuntimeSettings` | `profile` | yes | configurable | PM ruling C4A-MIXED-02: required profile value; downstream consumer has no matching source width. config.py:11391-11400 root profile identity and serialized in-memory snapshots; no independent width128 consumer found |
| `config.py` | `ManagedServiceApiSettings` | `bind_host` | yes | configurable | C4a row 6; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `VisionServiceSettings` | `bind_host` | yes | configurable | C4a row 9; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `RequirementPlannerSettings` | `provider` | yes | configurable | C4a row 26; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `ManagedEmbeddingApiSettings` | `bind_host` | yes | configurable | C4a row 37; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `DinoApiSettings` | `bind_host` | yes | configurable | C4a row 38; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `OcrApiSettings` | `bind_host` | yes | configurable | C4a row 42; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `OcrVlmSettings` | `base_url` | yes | configurable | C4a row 43; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `KnowledgeApiSettings` | `bind_host` | yes | configurable | C4a row 48; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `CorrectionServiceSettings` | `bind_host` | yes | configurable | C4a row 57; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `CountVerifierQualificationSettings` | `report_path` | yes | configurable | C4a row 60; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `config.py` | `CorrectionReferenceKnowledgeSettings` | `base_url` | yes | configurable | C4a row 64; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `claude_settings.py` | `ClaudeUsdBudget` | `time_zone` | yes | configurable | C4a row 82; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |
| `gemini_vlm_settings.py` | `GeminiUsdBudget` | `time_zone` | yes | configurable | C4a row 88; decision 744, C4A-UPSTREAM-01 + C4A-MIXED-02: bounded profile input, semantic consumer guards retained; required value without a source width cap (evidence R3_T93_RATCHET_EVIDENCE_C4a.md) |

## Sample of `protocol-bound`/`artifact-bound`/`safety-bound` rows opened in full (A4)

Every row was classified from its declaration; these were additionally opened with their constants, callers and tests to confirm the reason:

- GeminiPlannerFallbackSettings.repair_attempts (claude_settings.py: the provider implements one repair)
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
