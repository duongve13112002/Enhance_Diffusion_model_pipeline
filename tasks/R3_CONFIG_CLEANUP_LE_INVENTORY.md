# R3-CONFIG-CLEANUP: inventory of the `le=` caps (A0; decisions 315, 457)

Generated from `tests/support/le_cap_inventory.json` (the reviewed source of truth) by `tests/support/le_cap_inventory.py`; `tests/unit/test_le_cap_ratchet.py` fails when this table, the JSON and the scan of `src/image_correction` disagree. Edit the JSON, then regenerate this file; never edit the table by hand.

Total caps: **664** in 113 files. Classes: protocol-bound 537, artifact-bound 78, safety-bound 49.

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
| 21 | `config.py` | `VisionStageOverrides` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 22 | `config.py` | `VisionStageOverrides` | `sampling_top_p` | `1.0` | `gt=0.0` | protocol-bound | keep | R8 |
| 23 | `config.py` | `VisionStageOverrides` | `sampling_top_k` | `MAX_TOP_K` | `ge=0` | protocol-bound | keep | R10 |
| 24 | `config.py` | `VisionStageOverrides` | `sampling_min_p` | `1.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 25 | `config.py` | `VisionStageOverrides` | `sampling_presence_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 26 | `config.py` | `VisionStageOverrides` | `sampling_frequency_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 27 | `config.py` | `VisionStageOverrides` | `sampling_seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R4 |
| 28 | `config.py` | `VisionServiceSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 29 | `config.py` | `VisionServiceSettings` | `max_json_schema_depth` | `64` | `ge=2` | safety-bound | keep | R11 |
| 30 | `config.py` | `VisionSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 31 | `config.py` | `VisionSettings` | `sampling_top_p` | `1.0` | `gt=0.0` | protocol-bound | keep | R8 |
| 32 | `config.py` | `VisionSettings` | `sampling_top_k` | `MAX_TOP_K` | `ge=0` | protocol-bound | keep | R10 |
| 33 | `config.py` | `VisionSettings` | `sampling_min_p` | `1.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 34 | `config.py` | `VisionSettings` | `sampling_presence_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 35 | `config.py` | `VisionSettings` | `sampling_frequency_penalty` | `2.0` | `ge=-2.0` | protocol-bound | keep | R8 |
| 36 | `config.py` | `VisionSettings` | `sampling_seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R4 |
| 37 | `config.py` | `VisionSettings` | `server_main_gpu` | `INT32_MAX` | `ge=0` | protocol-bound | keep | R12 |
| 38 | `config.py` | `SegmentationSettings` | `instance_threshold` | `1` | `ge=0` | protocol-bound | keep | R13 |
| 39 | `config.py` | `SegmentationSettings` | `mask_threshold` | `1` | `ge=0` | protocol-bound | keep | R13 |
| 40 | `config.py` | `SegmentationSettings` | `max_queries_per_request` | `SAM_REQUEST_MAX_QUERIES` | `ge=1` | protocol-bound | keep | R14 |
| 41 | `config.py` | `SegmentationSettings` | `worker_max_frame_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 42 | `config.py` | `SegmentationSettings` | `worker_max_response_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 43 | `config.py` | `GeminiEditorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R16 |
| 44 | `config.py` | `GeminiEditorSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 45 | `config.py` | `QwenImageRouteSettings` | `max_prompt_tokens` | `QWEN21_ROPE_POSITION_LIMIT` | `ge=64` | artifact-bound | keep | R16 |
| 46 | `config.py` | `LocalEditorSettings` | `worker_max_frame_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 47 | `config.py` | `GeminiPlannerFallbackSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 48 | `config.py` | `GeminiPlannerFallbackSettings` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 49 | `config.py` | `GeminiPlannerFallbackSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 50 | `config.py` | `RequirementPlannerSettings` | `max_attempts` | `PLANNER_ATTEMPT_PROTOCOL_LIMIT` | `ge=1` | protocol-bound | keep | R18 |
| 51 | `config.py` | `VlmDiagnosticSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R6 |
| 52 | `config.py` | `VlmDiagnosticSettings` | `max_attempts_per_call` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 53 | `config.py` | `VlmDiagnosticSettings` | `max_total_image_bytes` | `GEMINI_INLINE_REQUEST_BYTE_LIMIT` | `ge=1` | protocol-bound | keep | R19 |
| 54 | `config.py` | `VlmDiagnosticSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 55 | `config.py` | `KnowledgeStoreSettings` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 56 | `config.py` | `KnowledgeIndexSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=20` | artifact-bound | keep | R6 |
| 57 | `config.py` | `ManagedEmbeddingApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 58 | `config.py` | `DinoApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 59 | `config.py` | `OcrApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 60 | `config.py` | `OcrSettings` | `worker_frame_max_bytes` | `WORKER_MAX_FRAME_BYTES` | `ge=1` | protocol-bound | keep | R20 |
| 61 | `config.py` | `KnowledgeCurationLimits` | `region_min_normalized_area` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 62 | `config.py` | `KnowledgeApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 63 | `config.py` | `KnowledgeApiSettings` | `record_scan_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R6 |
| 64 | `config.py` | `KnowledgeAutoBundleSettings` | `min_dense_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 65 | `config.py` | `KnowledgeConceptRetrievalSettings` | `max_prompt_characters` | `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` | `ge=1` | protocol-bound | keep | R21 |
| 66 | `config.py` | `KnowledgeConceptPoolSettings` | `t` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 67 | `config.py` | `KnowledgeConceptPoolSettings` | `max_prompt_characters` | `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` | `ge=1` | protocol-bound | keep | R21 |
| 68 | `config.py` | `CorrectionServiceSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R9 |
| 69 | `config.py` | `CorrectionStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 70 | `config.py` | `AutomaticAddSettings` | `max_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 71 | `config.py` | `AutomaticCountRemovalSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 72 | `config.py` | `SamCountRouteSettings` | `max_count` | `SAM_COUNT_MAX` | `ge=1` | protocol-bound | keep | R18 |
| 73 | `config.py` | `CorrectionReviewSettings` | `placement_editor_seed` | `EDITOR_SEED_WIRE_MAX` | `ge=0` | protocol-bound | keep | R22 |
| 74 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_outside_support_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 75 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_protected_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 76 | `config.py` | `CorrectionTechnicalVerificationSettings` | `pixel_change_threshold` | `255` | `ge=0` | protocol-bound | keep | R23 |
| 77 | `config.py` | `CorrectionPreservationSettings` | `png_compress_level` | `MAX_PNG_COMPRESS_LEVEL` | `ge=0` | protocol-bound | keep | R7 |
| 78 | `config.py` | `SupportPreviewSettings` | `max_envelope_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 79 | `config.py` | `SupportPreviewSettings` | `max_plural_candidates` | `128` | `ge=1` | protocol-bound | keep | R24 |
| 80 | `config.py` | `SupportPreviewSettings` | `same_instance_min_overlap` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 81 | `config.py` | `SupportPreviewSettings` | `relation_envelope_fraction_ceiling` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 82 | `config.py` | `GenerationConceptSelectionSettings` | `repair_attempts` | `CONCEPT_SELECTION_REPAIR_CALLS` | `ge=CONCEPT_SELECTION_REPAIR_CALLS` | protocol-bound | keep | R25 |
| 83 | `config.py` | `GenerationConceptSelectionSettings` | `max_pool_candidates` | `256` | `ge=1` | protocol-bound | keep | R26 |
| 84 | `config.py` | `GenerationRetrievalSettings` | `max_keyword_characters` | `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` | `ge=1` | protocol-bound | keep | R27 |
| 85 | `config.py` | `PlacementPlanningSettings` | `max_box_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 86 | `config.py` | `PlacementPlanningSettings` | `max_occlusion_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 87 | `config.py` | `PlacementPlanningSettings` | `min_host_contact_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 88 | `config.py` | `PlacementPlanningSettings` | `host_match_min_iou` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 89 | `config.py` | `PlacementPlanningSettings` | `max_adjacency_gap_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R13 |
| 90 | `config.py` | `PlacementPlanningSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R17 |
| 91 | `config.py` | `GenerationStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 92 | `config.py` | `GenerationReferenceSendSettings` | `max_decode_pixels` | `_REFERENCE_DECODE_PIXELS_LIMIT` | `ge=1` | safety-bound | keep | R28 |
| 93 | `config.py` | `GenerationCountReseedSettings` | `candidates_per_round` | `MAX_CANDIDATES_PER_JOB` | `ge=1` | protocol-bound | keep | R29 |
| 94 | `config.py` | `GenerationCountReseedSettings` | `deadline_share` | `1.0` | `gt=0.0` | protocol-bound | keep | R30 |
| 95 | `config.py` | `MergedVlmSettings` | `local_attempts` | `PLANNER_LOCAL_MAX_ATTEMPTS` | `ge=1` | artifact-bound | keep | R31 |
| 96 | `correction_gate.py` | `PreEditorOutcome` | `planner_attempts` | `max_length=PLANNER_ATTEMPT_PROTOCOL_LIMIT` | - | protocol-bound | keep | R32 |
| 97 | `correction_jobs.py` | `CorrectionStoreLimits` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 98 | `correction_pipeline.py` | `CorrectionPipelineInput` | `preservation_goals` | `max_length=512` | - | protocol-bound | keep | R33 |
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
| 119 | `editor_contracts.py` | `EditRequest` | `preservation` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R34 |
| 120 | `editor_smoke.py` | `QualificationCaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 121 | `editor_smoke.py` | `QualificationCaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 122 | `editor_smoke.py` | `QualificationCaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 123 | `flux2_operations.py` | `FluxGlobalEditSettings` | `guidance_scale` | `1.0` | `ge=1.0` | artifact-bound | keep | R16 |
| 124 | `flux2_private_http.py` | `HttpInput` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 125 | `flux2_private_http.py` | `HttpSentReference` | `order_index` | `FLUX2_KLEIN_MAX_REFERENCE_IMAGES - 1` | `ge=0` | artifact-bound | keep | R16 |
| 126 | `flux2_private_http.py` | `HttpReferenceCapRefusal` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R35 |
| 127 | `flux2_private_http.py` | `HttpReferenceCase` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 128 | `flux2_private_http.py` | `HttpReferenceCase` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R35 |
| 129 | `flux2_private_http.py` | `FluxHttpReport` | `exercised_reference_count` | `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | `ge=0` | artifact-bound | keep | R16 |
| 130 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_admitted` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 131 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_completed` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 132 | `flux2_private_http.py` | `HttpReferenceCase` | `reference_sha256s` | `max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | - | artifact-bound | keep | R36 |
| 133 | `flux2_private_http.py` | `HttpReferenceCase` | `sent_references` | `max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | - | artifact-bound | keep | R36 |
| 134 | `flux2_smoke.py` | `Flux2CaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 135 | `flux2_smoke.py` | `Flux2CaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 136 | `flux2_smoke.py` | `Flux2CaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 137 | `flux2_smoke.py` | `Flux2CallEvidence` | `batch_size` | `2` | `ge=1` | protocol-bound | keep | R37 |
| 138 | `gemini_editor.py` | `GeminiEditorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R16 |
| 139 | `gemini_editor.py` | `GeminiEditorSettings` | `max_safe_transport_attempts` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 140 | `gemini_flash_lite_planner.py` | `GeminiFlashLitePlannerSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 141 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `max_calls` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 142 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `color_distance` | `MAX_COLOR_DISTANCE` | `gt=0.0` | protocol-bound | keep | R7 |
| 143 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R38 |
| 144 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_ab_margin` | `1.0` | `gt=0.0` | protocol-bound | keep | R38 |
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
| 167 | `gemini_vlm_settings.py` | `GeminiVlmSettings` | `day_window_seconds` | `_DAY_WINDOW_BOUND` | `ge=1` | artifact-bound | keep | R39 |
| 168 | `gemini_vlm_settings.py` | `GeminiVlmSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 169 | `generation_references.py` | `GenerationAllocationRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 170 | `generation_references.py` | `GenerationAllocationRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 171 | `generation_references.py` | `GenerationReferenceRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 172 | `generation_references.py` | `GenerationReferenceRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 173 | `generation_references.py` | `GenerationReferenceRecord` | `license_id` | `max_length=512` | - | protocol-bound | keep | R40 |
| 174 | `generation_references.py` | `GenerationReferenceRecord` | `rights_holder` | `max_length=1024` | - | protocol-bound | keep | R41 |
| 175 | `generation_references.py` | `GenerationReferenceRecord` | `attribution_duties` | `max_length=32` | - | protocol-bound | keep | R42 |
| 176 | `generation_registry.py` | `ProductCountSettings` | `default` | `PRODUCT_N_SANITY_BOUND` | `ge=1` | protocol-bound | keep | R29 |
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
| 197 | `knowledge_curator_import.py` | `CuratorImportProfile` | `pin_min_length` | `PIN_MAX_CHARS` | `ge=PIN_MIN_LENGTH_FLOOR` | safety-bound | keep | R43 |
| 198 | `knowledge_store.py` | `KnowledgeStoreLimits` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R6 |
| 199 | `merged_concept_evidence.py` | `MergedEscalation` | `claude_calls` | `MAX_ESCALATION_CALLS` | `ge=0` | protocol-bound | keep | R17 |
| 200 | `method_comparison.py` | `ComparisonSpec` | `target_percentile` | `100` | `ge=1` | protocol-bound | keep | R44 |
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
| 220 | `reference_downscale.py` | `SentReferenceRecord` | `max_pixels` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R45 |
| 221 | `reference_retrieval.py` | `HybridRetrievalSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R6 |
| 222 | `reference_retrieval.py` | `RetrievedReference` | `lexical_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 223 | `reference_retrieval.py` | `RetrievedReference` | `dense_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 224 | `reference_retrieval.py` | `RetrievedReference` | `fusion_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 225 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `unmatched_excerpt_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R18 |
| 226 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `uncovered_word_segment_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R18 |
| 227 | `requirement_ledger.py` | `PlannerDetailItem` | `excerpt_length` | `MAX_LEDGER_TEXT` | `ge=1` | protocol-bound | keep | R46 |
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
| 238 | `result_gate.py` | `FinalResultDecision` | `advisory_check_ids` | `max_length=MAX_GATE_ADVISORY_CHECK_IDS` | - | protocol-bound | keep | R47 |
| 239 | `reviewed_placement.py` | `PlacementEdit` | `index` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 240 | `reviewed_placement.py` | `PlacementProposal` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R4 |
| 241 | `reviewed_placement.py` | `PlacementSourceAttestation` | `required_total` | `MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES` | `ge=1` | protocol-bound | keep | R3 |
| 242 | `reviewed_placement.py` | `PlacementFinalCountAttestation` | `candidate_ordinal` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 243 | `sam3_contracts.py` | `NormalizedBox` | `x0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 244 | `sam3_contracts.py` | `NormalizedBox` | `y0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 245 | `sam3_contracts.py` | `NormalizedBox` | `x1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 246 | `sam3_contracts.py` | `NormalizedBox` | `y1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 247 | `sam3_contracts.py` | `SamQuery` | `max_candidates` | `128` | `ge=1` | protocol-bound | keep | R24 |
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
| 258 | `vast_host.py` | `_fraction` | `number` | `maximum=1.0` | - | protocol-bound | keep | R48 |
| 259 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R49 |
| 260 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R49 |
| 261 | `vast_remote.py` | `_parse_step` | `count` | `maximum=MAX_PROBE_INPUT_IMAGES` | - | safety-bound | keep | R50 |
| 262 | `visual_verifier.py` | `VerificationRequirementInput` | `count_merged_change` | `-2` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R2 |
| 263 | `visual_verifier.py` | `VerificationCountSource` | `count` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R3 |
| 264 | `vlm_selection.py` | `PromptEnhancementSettings` | `calls_per_request` | `ENHANCER_REWRITE_CALLS` | `ge=ENHANCER_REWRITE_CALLS` | protocol-bound | keep | R51 |
| 265 | `vlm_selection.py` | `PromptEnhancementSettings` | `verification_calls_per_request` | `ENHANCER_LEDGER_CALLS` | `ge=ENHANCER_LEDGER_CALLS` | protocol-bound | keep | R52 |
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
| 281 | `count_qualification.py` | `ClaimLabel` | `expected_total` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R53 |
| 282 | `count_reading_carrier.py` | `CountReadingApproval` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R53 |
| 283 | `count_reading_carrier.py` | `CountReadingApproval` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R53 |
| 284 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `image_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R13 |
| 285 | `reference_image_channel.py` | `ImageChannelThresholds` | `min_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R54 |
| 286 | `requirement_ledger.py` | `<module>` | `_OptionalCountValue` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R53 |
| 287 | `requirement_ledger.py` | `<module>` | `_OptionalImageIndex` | `MAX_FIELD_IMAGE_INDEX` | `ge=1` | protocol-bound | keep | R53 |
| 288 | `requirement_ledger.py` | `LanguageCountRecord` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R53 |
| 289 | `requirement_ledger.py` | `LanguageCountRecord` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R53 |
| 290 | `requirement_ledger.py` | `LanguageImageRecord` | `index` | `MAX_FIELD_IMAGE_INDEX` | `ge=1` | protocol-bound | keep | R53 |
| 291 | `requirement_ledger.py` | `LanguageItemRecord` | `item` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R53 |
| 292 | `test_ui/settings.py` | `UiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R55 |
| 293 | `visual_verifier.py` | `VerificationCountReading` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R53 |
| 294 | `visual_verifier.py` | `VerificationCountReading` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R53 |
| 295 | `config.py` | `CorrectionServiceSettings` | `sam_max_candidates` | `128` | `ge=1` | protocol-bound | keep | R56 |
| 296 | `knowledge_api.py` | `create_knowledge_app.list_records` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R57 |
| 297 | `knowledge_api.py` | `create_knowledge_app.list_regions` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R57 |
| 298 | `knowledge_api.py` | `create_knowledge_app.list_conflicts` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R57 |
| 299 | `config.py` | `ManagedImagesEditSettings` | `extension_fields` | `max_length=8` | - | protocol-bound | keep | R58 |
| 300 | `config.py` | `OpenAIImagesEditorSettings` | `extension_fields` | `max_length=8` | - | protocol-bound | keep | R59 |
| 301 | `config.py` | `KnowledgeServicePrincipalSettings` | `scopes` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_SCOPES)` | - | protocol-bound | keep | R60 |
| 302 | `config.py` | `KnowledgeAutoBundleBlobSettings` | `allowed_media_types` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)` | - | protocol-bound | keep | R61 |
| 303 | `config.py` | `CorrectionReferenceKnowledgeSettings` | `allowed_media_types` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)` | - | protocol-bound | keep | R62 |
| 304 | `config.py` | `GenerationReferenceVerificationSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R63 |
| 305 | `config.py` | `GenerationConceptSelectionSettings` | `label` | `max_length=64` | - | protocol-bound | keep | R64 |
| 306 | `config.py` | `GenerationConceptSelectionSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R65 |
| 307 | `config.py` | `GenerationConceptSelectionSettings` | `prompt_id` | `max_length=128` | - | protocol-bound | keep | R66 |
| 308 | `config.py` | `GenerationConceptSelectionSettings` | `pick_relations` | `max_length=2` | - | protocol-bound | keep | R67 |
| 309 | `config.py` | `ModelMemoryConfirmerSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R68 |
| 310 | `config.py` | `ManagedServiceApiSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R69 |
| 311 | `config.py` | `VisionServiceSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R70 |
| 312 | `config.py` | `LocalEditorSettings` | `model_family` | `max_length=128` | - | artifact-bound | keep | R71 |
| 313 | `config.py` | `LocalEditorSettings` | `model_variant` | `max_length=128` | - | artifact-bound | keep | R71 |
| 314 | `config.py` | `LocalEditorSettings` | `model_task` | `max_length=128` | - | artifact-bound | keep | R71 |
| 315 | `config.py` | `LocalEditorSettings` | `model_primary_format` | `max_length=128` | - | artifact-bound | keep | R71 |
| 316 | `config.py` | `LocalEditorSettings` | `model_quantization_profile` | `max_length=128` | - | artifact-bound | keep | R72 |
| 317 | `config.py` | `LocalEditorSettings` | `negative_prompt` | `max_length=SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS` | - | protocol-bound | keep | R73 |
| 318 | `config.py` | `OpenAIImagesEditorSettings.reject_unsafe_raw_model_identity` | `-` | `max_length=128` | - | protocol-bound | keep | R74 |
| 319 | `config.py` | `EditorServiceSelectionSettings` | `model_id` | `max_length=128` | - | protocol-bound | keep | R75 |
| 320 | `config.py` | `SqliteSettings` | `sqlite_accepted_risk` | `max_length=1024` | - | protocol-bound | keep | R76 |
| 321 | `config.py` | `SqliteRuntimeIdentity` | `distribution_version` | `max_length=64` | - | safety-bound | keep | R77 |
| 322 | `config.py` | `SqliteRuntimeIdentity` | `sqlite_source_id` | `max_length=256` | - | safety-bound | keep | R77 |
| 323 | `config.py` | `SqliteRuntimeIdentity` | `accepted_risk` | `max_length=1024` | - | protocol-bound | keep | R78 |
| 324 | `config.py` | `RequirementPlannerSettings` | `chain` | `max_length=PLANNER_CHAIN_MAX_MEMBERS` | - | protocol-bound | keep | R79 |
| 325 | `config.py` | `KnowledgeImportSettings` | `allowed_media_types` | `max_length=32` | - | protocol-bound | keep | R80 |
| 326 | `config.py` | `KnowledgeEmbeddingSettings` | `query_prompt_name` | `max_length=64` | - | artifact-bound | keep | R81 |
| 327 | `config.py` | `KnowledgeEmbeddingSettings` | `document_prompt_name` | `max_length=64` | - | artifact-bound | keep | R82 |
| 328 | `config.py` | `KnowledgeEmbeddingSettings` | `modalities` | `max_length=4` | - | protocol-bound | keep | R83 |
| 329 | `config.py` | `KnowledgeEmbeddingSettings` | `allowed_image_media_types` | `max_length=8` | - | protocol-bound | keep | R84 |
| 330 | `config.py` | `KnowledgeApiSettings` | `development_actor_id` | `max_length=128` | - | protocol-bound | keep | R85 |
| 331 | `config.py` | `KnowledgeApiSettings` | `gateway_actor_id` | `max_length=128` | - | protocol-bound | keep | R86 |
| 332 | `config.py` | `CorrectionServiceSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R87 |
| 333 | `config.py` | `CorrectionServiceSettings` | `development_actor_id` | `max_length=128` | - | protocol-bound | keep | R88 |
| 334 | `config.py` | `CorrectionServiceSettings` | `gateway_actor_id` | `max_length=128` | - | protocol-bound | keep | R88 |
| 335 | `config.py` | `SamCountRouteSettings` | `concept_provider_id` | `max_length=64` | - | protocol-bound | keep | R89 |
| 336 | `config.py` | `GenerationDinoClientSettings` | `model` | `max_length=256` | - | protocol-bound | keep | R90 |
| 337 | `config.py` | `GenerationCorrectionSettings` | `provider_profile_id` | `max_length=128` | - | protocol-bound | keep | R91 |
| 338 | `config.py` | `ConceptRetrievalClientSettings` | `base_url` | `max_length=2048` | - | safety-bound | keep | R92 |
| 339 | `config.py` | `ConceptRetrievalClientSettings` | `api_key_file` | `max_length=4096` | - | safety-bound | keep | R92 |
| 340 | `test_ui/settings.py` | `ProfileSettings` | `generator_id` | `max_length=128` | - | protocol-bound | keep | R93 |
| 341 | `test_ui/settings.py` | `ProfileSettings` | `aspect_ratio` | `max_length=32` | - | protocol-bound | keep | R94 |
| 342 | `test_ui/settings.py` | `ProfileSettings` | `size` | `max_length=32` | - | protocol-bound | keep | R95 |
| 343 | `test_ui/settings.py` | `ProfileSettings` | `edit_provider_profile_id` | `max_length=128` | - | protocol-bound | keep | R96 |
| 344 | `requirement_ledger.py` | `PlannerAttemptDetail` | `negative_target_from_repair` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R97 |
| 345 | `vlm_selection.py` | `SameIntentSettings` | `max_calls_per_job` | `CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R6 |
| 346 | `named_edit_manifest.py` | `NamedEditSettings` | `approvals` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R98 |
| 347 | `named_edit_manifest.py` | `NamedEditManifest` | `jobs` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R98 |
| 348 | `codex_edit_verification.py` | `CodexIntakeIndex` | `rows` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R98 |
| 349 | `config.py` | `OcrCloudReaderSettings` | `max_calls` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R6 |
| 350 | `mistral_multimodal_embedding_artifacts.py` | `VerifiedMistralSnapshot.read` | `-` | `max_bytes=entry.size_bytes` | - | artifact-bound | keep | R99 |
| 351 | `mistral_multimodal_embedding_artifacts.py` | `_SnapshotManifest` | `archives` | `max_length=0` | - | artifact-bound | keep | R100 |
| 352 | `mistral_multimodal_embedding_artifacts.py` | `open_mistral_snapshot` | `encoded` | `max_bytes=_MAX_MANIFEST_BYTES` | - | safety-bound | keep | R101 |
| 353 | `audit_plan.py` | `<module>` | `BoundedText` | `max_length=MAX_SHORT_TEXT` | - | protocol-bound | keep | R1 |
| 354 | `audit_plan.py` | `<module>` | `LongText` | `max_length=MAX_LONG_TEXT` | - | protocol-bound | keep | R1 |
| 355 | `audit_plan.py` | `EditOperation` | `preserve_content` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 356 | `audit_plan.py` | `EditOperation` | `reference_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 357 | `audit_plan.py` | `EditOperation` | `region_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 358 | `audit_plan.py` | `EditOperation` | `requirement_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 359 | `audit_plan.py` | `EditOperation` | `target_entity_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 360 | `audit_plan.py` | `RegionProposal` | `target_entity_ids` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 361 | `audit_plan.py` | `RegionProposal` | `target_quotes` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 362 | `audit_plan.py` | `Requirement` | `depends_on` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 363 | `audit_plan.py` | `_PlanData` | `edits` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 364 | `audit_plan.py` | `_PlanData` | `entities` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 365 | `audit_plan.py` | `_PlanData` | `knowledge_decisions` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 366 | `audit_plan.py` | `_PlanData` | `open_questions` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 367 | `audit_plan.py` | `_PlanData` | `regions` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 368 | `audit_plan.py` | `_PlanData` | `requirements` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 369 | `audit_plan.py` | `_PlanData` | `retrieval_requests` | `max_length=MAX_PLAN_ITEMS` | - | protocol-bound | keep | R1 |
| 370 | `audit_receipt.py` | `AuditCallRecord` | `answering_model_id` | `max_length=256` | - | safety-bound | keep | R102 |
| 371 | `audit_receipt.py` | `AuditCallRecord` | `prompt_revision` | `max_length=128` | - | protocol-bound | keep | R103 |
| 372 | `audit_receipt.py` | `AuditCallRecord` | `response_artifact_relative_path` | `max_length=2048` | - | safety-bound | keep | R104 |
| 373 | `audit_receipt.py` | `AuditCallRecord` | `stage` | `max_length=64` | - | protocol-bound | keep | R105 |
| 374 | `audit_receipt.py` | `AuditExecutionReceiptV2` | `model_id` | `max_length=256` | - | safety-bound | keep | R106 |
| 375 | `audit_service.py` | `QwenAuditExecutionReceipt` | `model_id` | `max_length=256` | - | safety-bound | keep | R107 |
| 376 | `audit_service.py` | `QwenAuditExecutionReceipt` | `response_artifact_relative_path` | `max_length=2048` | - | safety-bound | keep | R108 |
| 377 | `auto_reference_judge_receipt.py` | `JudgeCallRecord` | `answering_model_id` | `max_length=256` | - | safety-bound | keep | R109 |
| 378 | `auto_reference_judge_receipt.py` | `JudgeCallRecord` | `prompt_revision` | `max_length=128` | - | protocol-bound | keep | R110 |
| 379 | `auto_reference_judge_receipt.py` | `JudgeExecutionReceipt` | `model_id` | `max_length=256` | - | safety-bound | keep | R111 |
| 380 | `automatic_placement.py` | `AutomaticPlacementRecord` | `additional_kinds` | `max_length=MAX_PLAN_KINDS - 1` | - | protocol-bound | keep | R112 |
| 381 | `automatic_placement.py` | `AutomaticPlacementRecord` | `boxes` | `max_length=MAX_PLAN_KINDS * COUNT_VALUE_MAX` | - | protocol-bound | keep | R113 |
| 382 | `b3_cluster_smoke.py` | `ProbeSettings` | `prompt` | `max_length=512` | - | protocol-bound | keep | R114 |
| 383 | `concept_pool_contracts.py` | `ConceptPoolRequest` | `text` | `max_length=MAX_WIRE_TEXT_CHARACTERS` | - | protocol-bound | keep | R115 |
| 384 | `concept_pool_contracts.py` | `ConceptPoolResponse` | `pool` | `max_length=MAX_WIRE_POOL_CONCEPTS` | - | protocol-bound | keep | R116 |
| 385 | `concept_pool_contracts.py` | `ConceptPoolResponse` | `restored_text` | `max_length=MAX_WIRE_TEXT_CHARACTERS` | - | protocol-bound | keep | R117 |
| 386 | `concept_pool_contracts.py` | `PoolConceptWire` | `asset_ids` | `max_length=MAX_WIRE_ASSET_IDS` | - | protocol-bound | keep | R118 |
| 387 | `concept_pool_contracts.py` | `PoolConceptWire` | `description` | `max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS` | - | protocol-bound | keep | R119 |
| 388 | `concept_pool_contracts.py` | `PoolConceptWire` | `name` | `max_length=MAX_WIRE_NAME_CHARACTERS` | - | protocol-bound | keep | R120 |
| 389 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `asset_ids` | `max_length=MAX_WIRE_ASSET_IDS` | - | protocol-bound | keep | R121 |
| 390 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `description` | `max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS` | - | protocol-bound | keep | R122 |
| 391 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `mention_spans` | `max_length=MAX_WIRE_SPANS` | - | protocol-bound | keep | R123 |
| 392 | `concept_retrieval_contracts.py` | `ConceptEvidenceWire` | `name` | `max_length=MAX_WIRE_NAME_CHARACTERS` | - | protocol-bound | keep | R124 |
| 393 | `concept_retrieval_contracts.py` | `ConceptRetrievalRequest` | `text` | `max_length=MAX_WIRE_TEXT_CHARACTERS` | - | protocol-bound | keep | R125 |
| 394 | `concept_retrieval_contracts.py` | `ConceptRetrievalResponse` | `concepts` | `max_length=256` | - | protocol-bound | keep | R126 |
| 395 | `concept_selection_schema.py` | `<module>` | `AssetId` | `max_length=256` | - | protocol-bound | keep | R127 |
| 396 | `concept_selection_schema.py` | `<module>` | `AssetList` | `max_length=MAX_RECORD_ASSETS` | - | protocol-bound | keep | R128 |
| 397 | `concept_selection_schema.py` | `ConceptSelectionRecord` | `keywords` | `max_length=MAX_RECORD_ROWS` | - | protocol-bound | keep | R129 |
| 398 | `concept_selection_schema.py` | `ContextRecord` | `reason` | `max_length=64` | - | protocol-bound | keep | R130 |
| 399 | `concept_selection_schema.py` | `KeywordRecord` | `bound_records` | `max_length=MAX_RECORD_ROWS` | - | protocol-bound | keep | R131 |
| 400 | `concept_selection_schema.py` | `KeywordRecord` | `candidates` | `max_length=MAX_RECORD_ROWS` | - | protocol-bound | keep | R132 |
| 401 | `concept_selection_schema.py` | `KeywordRecord` | `query` | `max_length=MAX_RECORD_TEXT` | - | protocol-bound | keep | R133 |
| 402 | `concept_selection_schema.py` | `KeywordRecord` | `reading` | `max_length=MAX_RECORD_TEXT` | - | protocol-bound | keep | R134 |
| 403 | `contracts.py` | `<module>` | `RegistryId` | `max_length=128` | - | protocol-bound | keep | R135 |
| 404 | `contracts.py` | `<module>` | `Sha256Digest` | `max_length=64` | - | protocol-bound | keep | R136 |
| 405 | `contracts.py` | `PromptEvidenceIdentity` | `content_type` | `max_length=256` | - | protocol-bound | keep | R137 |
| 406 | `contracts.py` | `PromptEvidenceIdentity` | `parser_name` | `max_length=256` | - | protocol-bound | keep | R138 |
| 407 | `contracts.py` | `PromptEvidenceIdentity` | `parser_revision` | `max_length=128` | - | protocol-bound | keep | R139 |
| 408 | `contracts.py` | `_CorrectionRequestBase` | `output_dir` | `max_length=4096` | - | safety-bound | keep | R140 |
| 409 | `correction_api.py` | `CorrectionExecutionReceipt` | `final_status` | `max_length=64` | - | protocol-bound | keep | R141 |
| 410 | `correction_api.py` | `CorrectionExecutionReceipt` | `reason_codes` | `max_length=128` | - | protocol-bound | keep | R142 |
| 411 | `correction_api.py` | `CorrectionExecutionReceipt` | `replay_disposition` | `max_length=64` | - | protocol-bound | keep | R143 |
| 412 | `correction_api.py` | `CorrectionExecutionReceipt` | `terminal_stage` | `max_length=64` | - | protocol-bound | keep | R144 |
| 413 | `correction_api.py` | `CorrectionExecutionReceipt` | `visual_evidence_source` | `max_length=64` | - | protocol-bound | keep | R145 |
| 414 | `correction_http_client.py` | `CorrectionHttpClientSettings` | `api_key_file` | `max_length=4096` | - | protocol-bound | keep | R146 |
| 415 | `correction_http_client.py` | `CorrectionHttpClientSettings` | `expected_service_id` | `max_length=128` | - | protocol-bound | keep | R147 |
| 416 | `correction_jobs_api.py` | `CorrectionUserMaskPart` | `media_type` | `max_length=64` | - | safety-bound | keep | R148 |
| 417 | `correction_jobs_api.py` | `CorrectionUserMaskPart` | `role` | `max_length=32` | - | safety-bound | keep | R149 |
| 418 | `correction_pipeline.py` | `CompositeRecord` | `reviewed_support_mask_png` | `max_length=MAX_MASK_IMAGE_BYTES` | - | protocol-bound | keep | R150 |
| 419 | `correction_pipeline.py` | `CompositeRecord` | `support_mask_png` | `max_length=MAX_MASK_IMAGE_BYTES` | - | protocol-bound | keep | R151 |
| 420 | `correction_pipeline.py` | `CorrectionPipelineInput` | `auto_reference_assignments` | `max_length=512` | - | protocol-bound | keep | R152 |
| 421 | `correction_pipeline.py` | `CorrectionPipelineInput` | `dropped_edit_ids` | `max_length=512` | - | protocol-bound | keep | R153 |
| 422 | `correction_pipeline.py` | `CorrectionPipelineInput` | `dropped_requirement_ids` | `max_length=512` | - | protocol-bound | keep | R154 |
| 423 | `correction_pipeline.py` | `CorrectionPipelineInput` | `object_fit` | `max_length=512` | - | protocol-bound | keep | R155 |
| 424 | `correction_pipeline.py` | `CorrectionPipelineInput` | `relation_envelopes` | `max_length=1` | - | protocol-bound | keep | R156 |
| 425 | `correction_pipeline.py` | `CorrectionPipelineInput` | `requirements` | `max_length=512` | - | protocol-bound | keep | R157 |
| 426 | `correction_pipeline.py` | `CorrectionPipelineResult` | `dropped_edit_ids` | `max_length=512` | - | protocol-bound | keep | R158 |
| 427 | `correction_pipeline.py` | `CorrectionPipelineResult` | `object_fit` | `max_length=512` | - | protocol-bound | keep | R159 |
| 428 | `correction_pipeline.py` | `CorrectionPipelineResult` | `reason_codes` | `max_length=MAX_PIPELINE_REASONS` | - | protocol-bound | keep | R160 |
| 429 | `correction_pipeline.py` | `CorrectionPipelineResult` | `relation_envelopes` | `max_length=1` | - | protocol-bound | keep | R161 |
| 430 | `correction_pipeline.py` | `CorrectionPipelineResult` | `stage_timings` | `max_length=32` | - | protocol-bound | keep | R162 |
| 431 | `correction_pipeline.py` | `PipelineReplayKey` | `prompt_revision` | `max_length=32` | - | protocol-bound | keep | R163 |
| 432 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `actor_id` | `max_length=128` | - | protocol-bound | keep | R164 |
| 433 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `authorization_id` | `max_length=128` | - | protocol-bound | keep | R165 |
| 434 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `capability_id` | `max_length=128` | - | protocol-bound | keep | R166 |
| 435 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R167 |
| 436 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `job_id` | `max_length=128` | - | protocol-bound | keep | R168 |
| 437 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `reference_images` | `max_length=64` | - | protocol-bound | keep | R169 |
| 438 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `reviewer_id` | `max_length=128` | - | protocol-bound | keep | R170 |
| 439 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `service_id` | `max_length=128` | - | protocol-bound | keep | R171 |
| 440 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `capability_id` | `max_length=128` | - | protocol-bound | keep | R172 |
| 441 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `child_idempotency_key` | `max_length=128` | - | protocol-bound | keep | R173 |
| 442 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `child_job_id` | `max_length=128` | - | protocol-bound | keep | R174 |
| 443 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `explicit_reference_ids` | `max_length=64` | - | protocol-bound | keep | R175 |
| 444 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `lineage_id` | `max_length=128` | - | protocol-bound | keep | R176 |
| 445 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `parent_actor_id` | `max_length=128` | - | protocol-bound | keep | R177 |
| 446 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `parent_job_id` | `max_length=128` | - | protocol-bound | keep | R178 |
| 447 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `planner_model_id` | `max_length=128` | - | protocol-bound | keep | R179 |
| 448 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `planner_provider_id` | `max_length=128` | - | protocol-bound | keep | R180 |
| 449 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `reviewer_id` | `max_length=128` | - | protocol-bound | keep | R181 |
| 450 | `correction_review_operator.py` | `ReviewedForkPacketFile` | `service_id` | `max_length=128` | - | protocol-bound | keep | R182 |
| 451 | `correction_review_operator.py` | `_ReferenceImageFile` | `image_id` | `max_length=128` | - | protocol-bound | keep | R183 |
| 452 | `correction_review_operator.py` | `_ReferenceImageFile` | `reference_asset_id` | `max_length=128` | - | protocol-bound | keep | R184 |
| 453 | `correction_review_operator.py` | `_SupportDecisionFile` | `evidence_id` | `max_length=128` | - | protocol-bound | keep | R185 |
| 454 | `correction_review_operator.py` | `_SupportDecisionFile` | `relation_envelopes` | `max_length=8` | - | protocol-bound | keep | R186 |
| 455 | `correction_review_operator.py` | `_SupportDecisionFile` | `reviewed_by` | `max_length=128` | - | protocol-bound | keep | R187 |
| 456 | `correction_review_operator.py` | `_SupportDecisionFile` | `source_image_id` | `max_length=128` | - | protocol-bound | keep | R188 |
| 457 | `correction_review_operator.py` | `record_placement_final_count` | `attestation` | `max_bytes=_proposal_metadata_limit(composition.resolved)` | - | protocol-bound | keep | R189 |
| 458 | `count_qualification.py` | `CountVerifierSet` | `cases` | `max_length=MAX_COUNT_QUALIFICATION_CASES` | - | protocol-bound | keep | R190 |
| 459 | `count_qualification.py` | `QualificationSummary` | `kinds` | `max_length=2` | - | protocol-bound | keep | R191 |
| 460 | `count_reading_carrier.py` | `CountReadingApproval` | `noun_quote` | `max_length=MAX_LEDGER_TEXT` | - | protocol-bound | keep | R192 |
| 461 | `count_removal.py` | `_SelectionWire` | `remove` | `max_length=128` | - | protocol-bound | keep | R193 |
| 462 | `count_source.py` | `CountSourceRecord` | `entity_text` | `max_length=_SAM_TEXT_MAX` | - | protocol-bound | keep | R194 |
| 463 | `deterministic_composite.py` | `CompositeProvenance` | `color_chunks` | `max_length=4` | - | protocol-bound | keep | R195 |
| 464 | `deterministic_composite.py` | `CompositeProvenance` | `decoder` | `max_length=64` | - | protocol-bound | keep | R196 |
| 465 | `dino_server.py` | `DinoRequest` | `model` | `max_length=256` | - | safety-bound | keep | R197 |
| 466 | `editor_concurrency_smoke.py` | `SdxlServiceConcurrencyReport` | `batches` | `max_length=2` | - | protocol-bound | keep | R198 |
| 467 | `editor_concurrency_smoke.py` | `SdxlServiceConcurrencyReport` | `callers` | `max_length=5` | - | protocol-bound | keep | R199 |
| 468 | `editor_concurrency_smoke.py` | `SdxlServiceConcurrencyReport` | `candidates` | `max_length=3` | - | protocol-bound | keep | R200 |
| 469 | `editor_concurrency_smoke.py` | `ServiceBatchEvidence` | `admitted_monotonic` | `max_length=8` | - | protocol-bound | keep | R201 |
| 470 | `editor_concurrency_smoke.py` | `ServiceBatchEvidence` | `request_ids` | `max_length=8` | - | protocol-bound | keep | R202 |
| 471 | `editor_concurrency_smoke.py` | `ServiceCandidateEvidence` | `candidate_image_id` | `max_length=128` | - | protocol-bound | keep | R203 |
| 472 | `editor_contracts.py` | `EditBinding` | `change_instruction` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R204 |
| 473 | `editor_contracts.py` | `EditRequest` | `regions` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R205 |
| 474 | `editor_contracts.py` | `EditRequest` | `requirements` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R206 |
| 475 | `editor_contracts.py` | `EditRequest` | `transport_prompt` | `max_length=MAX_TRANSPORT_PROMPT` | - | protocol-bound | keep | R207 |
| 476 | `editor_contracts.py` | `EditorReferenceBinding` | `allowed_transfers` | `max_length=128` | - | protocol-bound | keep | R208 |
| 477 | `editor_contracts.py` | `EditorReferenceBinding` | `do_not_transfer` | `max_length=128` | - | protocol-bound | keep | R209 |
| 478 | `editor_contracts.py` | `EditorReferenceBinding` | `region_ids` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R210 |
| 479 | `editor_contracts.py` | `EditorReferenceBinding` | `role_description` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R211 |
| 480 | `editor_contracts.py` | `EditorReferenceBinding` | `subject` | `max_length=MAX_REFERENCE_SUBJECT` | - | protocol-bound | keep | R212 |
| 481 | `editor_contracts.py` | `EditorResult` | `reason_codes` | `max_length=64` | - | protocol-bound | keep | R213 |
| 482 | `editor_contracts.py` | `MaskExecutionEvidence` | `convention` | `max_length=512` | - | protocol-bound | keep | R214 |
| 483 | `editor_contracts.py` | `PreservationBinding` | `text` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R215 |
| 484 | `editor_contracts.py` | `RegionBinding` | `description` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R216 |
| 485 | `editor_contracts.py` | `RequirementBinding` | `text` | `max_length=MAX_TEXT` | - | protocol-bound | keep | R217 |
| 486 | `editor_contracts.py` | `RewrittenIntent` | `text` | `max_length=MAX_TRANSPORT_PROMPT` | - | protocol-bound | keep | R218 |
| 487 | `editor_package_identity.py` | `EditorPackageIdentity` | `manifest_sha256s` | `max_length=4` | - | artifact-bound | keep | R219 |
| 488 | `editor_package_identity.py` | `EditorPackageIdentity` | `model_id` | `max_length=_MAX_ID` | - | protocol-bound | keep | R220 |
| 489 | `editor_package_identity.py` | `EditorPackageIdentity` | `package_id` | `max_length=_MAX_ID` | - | protocol-bound | keep | R221 |
| 490 | `editor_package_identity.py` | `EditorPackageIdentity` | `provider_id` | `max_length=_MAX_ID` | - | protocol-bound | keep | R222 |
| 491 | `editor_package_identity.py` | `EditorPackageIdentity` | `quantization_profile` | `max_length=_MAX_ID` | - | protocol-bound | keep | R223 |
| 492 | `editor_package_identity.py` | `EditorPackageIdentity` | `runtime_revision` | `max_length=_MAX_ID` | - | protocol-bound | keep | R224 |
| 493 | `editor_package_identity.py` | `EditorPackageIdentity` | `source_key_convention` | `max_length=_MAX_ID` | - | protocol-bound | keep | R225 |
| 494 | `editor_smoke.py` | `GpuRuntimeIdentity` | `driver_version` | `max_length=64` | - | protocol-bound | keep | R226 |
| 495 | `editor_smoke.py` | `GpuRuntimeIdentity` | `name` | `max_length=256` | - | protocol-bound | keep | R227 |
| 496 | `editor_smoke.py` | `QualificationCallEvidence` | `case_names` | `max_length=8` | - | protocol-bound | keep | R228 |
| 497 | `editor_smoke.py` | `SdxlRuntimeIdentity` | `torch_cuda_version` | `max_length=64` | - | protocol-bound | keep | R229 |
| 498 | `editor_smoke.py` | `SdxlRuntimeIdentity` | `torch_version` | `max_length=128` | - | protocol-bound | keep | R230 |
| 499 | `embedding_gemma2_artifacts.py` | `_read_verified_json` | `encoded` | `max_bytes=entry.size_bytes` | - | artifact-bound | keep | R231 |
| 500 | `embedding_live_smoke.py` | `EmbeddingLiveSmokeEvidence` | `semantic_pairs` | `max_length=4` | - | protocol-bound | keep | R232 |
| 501 | `embedding_live_smoke.py` | `GpuEnvironmentEvidence` | `name` | `max_length=256` | - | protocol-bound | keep | R233 |
| 502 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `host_os` | `max_length=64` | - | protocol-bound | keep | R234 |
| 503 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `host_release` | `max_length=128` | - | protocol-bound | keep | R235 |
| 504 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `torch_cuda_version` | `max_length=64` | - | protocol-bound | keep | R236 |
| 505 | `embedding_live_smoke.py` | `RuntimeEnvironmentEvidence` | `torch_version` | `max_length=128` | - | protocol-bound | keep | R237 |
| 506 | `embedding_server.py` | `EmbeddingHttpRequest` | `model` | `max_length=256` | - | safety-bound | keep | R238 |
| 507 | `embedding_server.py` | `create_managed_embedding_app.create_embeddings` | `bind_identity` | `max_length=32` | - | safety-bound | keep | R239 |
| 508 | `embedding_server.py` | `create_managed_embedding_app.create_embeddings` | `input_kind_header` | `max_length=32` | - | safety-bound | keep | R240 |
| 509 | `evaluation_cases.py` | `EvaluationSuite` | `cases` | `max_length=14` | - | artifact-bound | keep | R241 |
| 510 | `evaluation_cases.py` | `RequirementExpectation` | `source_span` | `max_length=4096` | - | protocol-bound | keep | R242 |
| 511 | `evaluation_cases.py` | `RequirementExpectation` | `text` | `max_length=4096` | - | protocol-bound | keep | R243 |
| 512 | `evaluation_cases.py` | `SelectionExpectation` | `description` | `max_length=2048` | - | protocol-bound | keep | R244 |
| 513 | `flux2_private_http.py` | `FluxHttpReport` | `capability_id` | `max_length=128` | - | protocol-bound | keep | R245 |
| 514 | `flux2_private_http.py` | `FluxHttpReport` | `gpu_ids` | `max_length=1` | - | protocol-bound | keep | R246 |
| 515 | `flux2_private_http.py` | `FluxHttpReport` | `managed_service_id` | `max_length=128` | - | protocol-bound | keep | R247 |
| 516 | `flux2_private_http.py` | `FluxHttpReport` | `model_id` | `max_length=128` | - | protocol-bound | keep | R248 |
| 517 | `flux2_private_http.py` | `FluxHttpReport` | `package_id` | `max_length=128` | - | protocol-bound | keep | R249 |
| 518 | `flux2_private_http.py` | `FluxHttpReport` | `provider_id` | `max_length=128` | - | protocol-bound | keep | R250 |
| 519 | `flux2_private_http.py` | `FluxHttpReport` | `route_id` | `max_length=128` | - | protocol-bound | keep | R251 |
| 520 | `flux2_private_http.py` | `FluxHttpReport` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R252 |
| 521 | `flux2_private_http.py` | `_publish_report` | `-` | `max_bytes=MAX_REPORT_BYTES` | - | safety-bound | keep | R253 |
| 522 | `flux2_private_http.py` | `_publish_report` | `-` | `max_bytes=MAX_REPORT_BYTES` | - | safety-bound | keep | R254 |
| 523 | `flux2_private_http.py` | `_validate_reference_case` | `provenance` | `max_bytes=MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R255 |
| 524 | `flux2_private_http.py` | `run_flux_http_qualification` | `-` | `max_bytes=MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R256 |
| 525 | `flux2_private_http.py` | `validate_flux_http_report` | `provenance_bytes` | `max_bytes=MAX_PROVENANCE_BYTES` | - | safety-bound | keep | R257 |
| 526 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `batches` | `max_length=1` | - | protocol-bound | keep | R258 |
| 527 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `callers` | `max_length=2` | - | protocol-bound | keep | R259 |
| 528 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `candidates` | `max_length=2` | - | protocol-bound | keep | R260 |
| 529 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `model_id` | `max_length=128` | - | protocol-bound | keep | R261 |
| 530 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `provider_id` | `max_length=128` | - | protocol-bound | keep | R262 |
| 531 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceReport` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R263 |
| 532 | `flux2_service_concurrency_smoke.py` | `Flux2ServiceResourceEvidence` | `workers` | `max_length=32` | - | protocol-bound | keep | R264 |
| 533 | `flux2_smoke.py` | `Flux2CallEvidence` | `case_names` | `max_length=2` | - | protocol-bound | keep | R265 |
| 534 | `flux2_smoke.py` | `Flux2QualificationReport` | `artifact_manifest_sha256s` | `max_length=4` | - | artifact-bound | keep | R266 |
| 535 | `flux2_smoke.py` | `Flux2QualificationReport` | `model_id` | `max_length=128` | - | protocol-bound | keep | R267 |
| 536 | `flux2_smoke.py` | `Flux2QualificationReport` | `provider_id` | `max_length=128` | - | protocol-bound | keep | R268 |
| 537 | `flux2_smoke.py` | `Flux2QualificationReport` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R269 |
| 538 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `driver_version` | `max_length=64` | - | protocol-bound | keep | R270 |
| 539 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `gpu_name` | `max_length=256` | - | protocol-bound | keep | R271 |
| 540 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `runtime_revision` | `max_length=128` | - | protocol-bound | keep | R272 |
| 541 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `torch_cuda_version` | `max_length=64` | - | protocol-bound | keep | R273 |
| 542 | `flux2_smoke.py` | `Flux2RuntimeIdentity` | `torch_version` | `max_length=128` | - | protocol-bound | keep | R274 |
| 543 | `flux2_smoke.py` | `GpuSample` | `driver_version` | `max_length=64` | - | protocol-bound | keep | R275 |
| 544 | `flux2_smoke.py` | `GpuSample` | `name` | `max_length=256` | - | protocol-bound | keep | R276 |
| 545 | `flux_prompt_tokens.py` | `_verify_tokenizer_files` | `data` | `max_bytes=_MAX_TOKENIZER_FILE_BYTES` | - | artifact-bound | keep | R277 |
| 546 | `gemini_editor.py` | `GeminiEditorSettings` | `secret_path` | `max_length=512` | - | protocol-bound | keep | R278 |
| 547 | `gemini_flash_lite_planner.py` | `GeminiFlashLitePlannerSettings` | `secret_path` | `max_length=512` | - | protocol-bound | keep | R279 |
| 548 | `gemini_reference_smoke.py` | `DiagonalReferenceCall` | `ordered_reference_sha256` | `max_length=2` | - | protocol-bound | keep | R280 |
| 549 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `calls` | `max_length=2` | - | protocol-bound | keep | R281 |
| 550 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `palette_baseline` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R282 |
| 551 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `palette_intervention` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R283 |
| 552 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `slot_comparisons` | `max_length=1` | - | protocol-bound | keep | R284 |
| 553 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `witness_sha256` | `max_length=2` | - | protocol-bound | keep | R285 |
| 554 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `calls` | `max_length=6` | - | protocol-bound | keep | R286 |
| 555 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `palette_baseline` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R287 |
| 556 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `palette_intervention` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R288 |
| 557 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `slot_comparisons` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R289 |
| 558 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `witness_sha256` | `max_length=6` | - | protocol-bound | keep | R290 |
| 559 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `jpeg` | `max_length=64` | - | protocol-bound | keep | R291 |
| 560 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `libjpeg_turbo` | `max_length=64` | - | protocol-bound | keep | R292 |
| 561 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `pillow` | `max_length=64` | - | protocol-bound | keep | R293 |
| 562 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `zlib` | `max_length=64` | - | protocol-bound | keep | R294 |
| 563 | `gemini_reference_smoke.py` | `ImageCodecIdentity` | `zlib_ng` | `max_length=64` | - | protocol-bound | keep | R295 |
| 564 | `gemini_reference_smoke.py` | `ReferenceCall` | `ordered_reference_sha256` | `max_length=SLOT_COUNT` | - | protocol-bound | keep | R296 |
| 565 | `gemini_smoke.py` | `GeminiCallEvidence` | `provider_response_id` | `max_length=128` | - | protocol-bound | keep | R297 |
| 566 | `gemini_smoke.py` | `GeminiCallEvidence` | `reason_codes` | `max_length=64` | - | protocol-bound | keep | R298 |
| 567 | `gemini_smoke.py` | `GeminiCallEvidence` | `request_id` | `max_length=128` | - | protocol-bound | keep | R299 |
| 568 | `gemini_smoke.py` | `GeminiCandidateEvidence` | `image_id` | `max_length=128` | - | protocol-bound | keep | R300 |
| 569 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `calls` | `max_length=GEMINI_CALL_LIMIT_STORAGE_BOUND` | - | protocol-bound | keep | R301 |
| 570 | `generation_references.py` | `GenerationAllocationRecord` | `record_id` | `max_length=256` | - | protocol-bound | keep | R302 |
| 571 | `generation_references.py` | `GenerationExcludedRecord` | `reason` | `max_length=64` | - | protocol-bound | keep | R303 |
| 572 | `generation_references.py` | `GenerationKeywordRecord` | `keyword_id` | `max_length=64` | - | protocol-bound | keep | R304 |
| 573 | `generation_references.py` | `GenerationReferenceRecord` | `record_id` | `max_length=256` | - | protocol-bound | keep | R305 |
| 574 | `generation_references.py` | `GenerationReferenceRecord` | `subject` | `max_length=256` | - | protocol-bound | keep | R306 |
| 575 | `generation_references.py` | `GenerationReferenceRefillRecord` | `call_id` | `max_length=128` | - | protocol-bound | keep | R307 |
| 576 | `generation_references.py` | `GenerationReferenceRefillRecord` | `candidate_record_id` | `max_length=256` | - | protocol-bound | keep | R308 |
| 577 | `generation_references.py` | `GenerationReferenceRefillRecord` | `keyword_id` | `max_length=64` | - | protocol-bound | keep | R309 |
| 578 | `generation_references.py` | `GenerationReferenceRefillRecord` | `replaces_record_id` | `max_length=256` | - | protocol-bound | keep | R310 |
| 579 | `generation_references.py` | `GenerationReferenceVerdictRecord` | `reason` | `max_length=MAX_VERDICT_REASON_CHARACTERS` | - | protocol-bound | keep | R311 |
| 580 | `generation_references.py` | `GenerationReferenceVerificationRecord` | `failure` | `max_length=64` | - | protocol-bound | keep | R312 |
| 581 | `generation_references.py` | `GenerationReferenceVerificationRecord` | `template_id` | `max_length=64` | - | artifact-bound | keep | R313 |
| 582 | `generation_references.py` | `GenerationReferenceVerificationRecord` | `vlm_model` | `max_length=256` | - | protocol-bound | keep | R314 |
| 583 | `image_generation.py` | `GenerationSettings` | `output_formats` | `max_length=3` | - | protocol-bound | keep | R315 |
| 584 | `images_edit_served_evidence.py` | `_load_report` | `encoded` | `max_bytes=MAX_REPORT_BYTES` | - | safety-bound | keep | R316 |
| 585 | `knowledge_api.py` | `create_knowledge_app.activate_index` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 586 | `knowledge_api.py` | `create_knowledge_app.audit_events` | `cursor` | `max_length=32` | - | protocol-bound | keep | R317 |
| 587 | `knowledge_api.py` | `create_knowledge_app.commit_import` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R317 |
| 588 | `knowledge_api.py` | `create_knowledge_app.create_conflict` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R317 |
| 589 | `knowledge_api.py` | `create_knowledge_app.create_conflict` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 590 | `knowledge_api.py` | `create_knowledge_app.create_region` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R317 |
| 591 | `knowledge_api.py` | `create_knowledge_app.create_region` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 592 | `knowledge_api.py` | `create_knowledge_app.decide_review` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 593 | `knowledge_api.py` | `create_knowledge_app.dismiss_conflict` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 594 | `knowledge_api.py` | `create_knowledge_app.freeze_bundle` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R317 |
| 595 | `knowledge_api.py` | `create_knowledge_app.list_assets` | `cursor` | `max_length=32` | - | protocol-bound | keep | R317 |
| 596 | `knowledge_api.py` | `create_knowledge_app.list_conflicts` | `cursor` | `max_length=32` | - | protocol-bound | keep | R317 |
| 597 | `knowledge_api.py` | `create_knowledge_app.list_records` | `cursor` | `max_length=32` | - | protocol-bound | keep | R317 |
| 598 | `knowledge_api.py` | `create_knowledge_app.list_regions` | `cursor` | `max_length=32` | - | protocol-bound | keep | R317 |
| 599 | `knowledge_api.py` | `create_knowledge_app.list_reviews` | `cursor` | `max_length=32` | - | protocol-bound | keep | R317 |
| 600 | `knowledge_api.py` | `create_knowledge_app.list_rights` | `cursor` | `max_length=32` | - | protocol-bound | keep | R317 |
| 601 | `knowledge_api.py` | `create_knowledge_app.resolve_conflict` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 602 | `knowledge_api.py` | `create_knowledge_app.start_index_build` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R317 |
| 603 | `knowledge_api.py` | `create_knowledge_app.submit_review` | `idempotency_key` | `max_length=128` | - | protocol-bound | keep | R317 |
| 604 | `knowledge_api.py` | `create_knowledge_app.submit_review` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 605 | `knowledge_api.py` | `create_knowledge_app.update_record` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 606 | `knowledge_api.py` | `create_knowledge_app.update_rights` | `if_match` | `max_length=256` | - | protocol-bound | keep | R317 |
| 607 | `knowledge_production.py` | `_AutoBundleOperation` | `principal_id` | `max_length=128` | - | protocol-bound | keep | R318 |
| 608 | `knowledge_runtime.py` | `load_external_embedding_capability_evidence` | `encoded` | `max_bytes=MAX_EMBEDDING_EVIDENCE_BYTES` | - | protocol-bound | keep | R319 |
| 609 | `knowledge_store.py` | `KnowledgeStore._verified_blob_exists` | `-` | `max_bytes=expected_bytes` | - | protocol-bound | keep | R320 |
| 610 | `knowledge_store_backup.py` | `verify_label_change` | `manifest` | `max_bytes=_MANIFEST_MAX_BYTES` | - | safety-bound | keep | R321 |
| 611 | `merged_concept_evidence.py` | `<module>` | `BoundTarget` | `max_length=256` | - | protocol-bound | keep | R322 |
| 612 | `preservation_calibration.py` | `<module>` | `Identifier` | `max_length=128` | - | protocol-bound | keep | R323 |
| 613 | `preservation_label_kit.py` | `<module>` | `Identifier` | `max_length=128` | - | protocol-bound | keep | R324 |
| 614 | `preservation_metric.py` | `PreservationMeasurement` | `flagged_tile_origins` | `max_length=MAX_REPORTED_FLAGGED_TILES` | - | protocol-bound | keep | R325 |
| 615 | `prompts.py` | `PromptDiagnostic` | `message` | `max_length=256` | - | protocol-bound | keep | R326 |
| 616 | `qwen21_component_mapping.py` | `prove_qwen21_closure` | `markers` | `max_bytes=_MAX_MARKER_BYTES` | - | protocol-bound | keep | R327 |
| 617 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `reference_sha256s` | `max_length=9` | - | artifact-bound | keep | R328 |
| 618 | `qwen_condition_size.py` | `QwenGeometryTransport` | `reference_sha256s` | `max_length=9` | - | artifact-bound | keep | R329 |
| 619 | `qwen_prompt_tokens.py` | `load_verified_qwen_tokenizer` | `-` | `max_bytes=_MAX_PROCESSOR_FILE_BYTES` | - | artifact-bound | keep | R330 |
| 620 | `qwen_smoke.py` | `QwenConcurrencyObservation` | `visual_summary` | `max_length=256` | - | protocol-bound | keep | R331 |
| 621 | `qwen_smoke.py` | `VisionSmokeObservation` | `dominant_color` | `max_length=64` | - | protocol-bound | keep | R332 |
| 622 | `r1_cli_manifests.py` | `PlannerReplayArtifact` | `reference_identities` | `max_length=64` | - | safety-bound | keep | R333 |
| 623 | `references.py` | `ApplicabilityGate` | `reason_code` | `max_length=128` | - | protocol-bound | keep | R334 |
| 624 | `requirement_planner.py` | `PlannerImage` | `data` | `max_length=134217728` | - | safety-bound | keep | R335 |
| 625 | `requirement_reconciliation.py` | `ObservationBinding` | `boxes_xyxy_norm` | `max_length=64` | - | safety-bound | keep | R336 |
| 626 | `reranker.py` | `RerankerIdentity` | `model` | `max_length=256` | - | protocol-bound | keep | R337 |
| 627 | `reviewed_placement.py` | `PendingPlacementEvidence` | `additional_reply_payloads` | `max_length=MAX_PLACEMENT_CALLS - 1` | - | protocol-bound | keep | R338 |
| 628 | `reviewed_plan_lineage.py` | `LineageParent` | `failure_codes` | `max_length=32` | - | protocol-bound | keep | R339 |
| 629 | `reviewed_plan_lineage.py` | `LineageParent` | `output_dir` | `max_length=4096` | - | safety-bound | keep | R340 |
| 630 | `route_a_evidence.py` | `<module>` | `BoundRecord` | `max_length=256` | - | protocol-bound | keep | R341 |
| 631 | `sam3_contracts.py` | `SamQuery` | `box_labels` | `max_length=32` | - | protocol-bound | keep | R342 |
| 632 | `sam_count_dump_records.py` | `ImageErrorRecord` | `detail` | `max_length=MAX_ERROR_DETAIL` | - | protocol-bound | keep | R343 |
| 633 | `service_boundary.py` | `load_inbound_security` | `loader` | `max_bytes=MAX_TLS_FILE_BYTES` | - | protocol-bound | keep | R344 |
| 634 | `service_contracts.py` | `<module>` | `Revision` | `max_length=256` | - | protocol-bound | keep | R345 |
| 635 | `support_assembly.py` | `_resolve_regions` | `response` | `max_bytes=len(payload)` | - | safety-bound | keep | R346 |
| 636 | `support_preview.py` | `CountSelectionApproval` | `selected_candidate_ids` | `max_length=128` | - | protocol-bound | keep | R347 |
| 637 | `support_preview.py` | `load_stored_preview` | `-` | `max_bytes=record.size_bytes` | - | safety-bound | keep | R348 |
| 638 | `technical_verifier.py` | `TechnicalCheck` | `reason` | `max_length=MAX_TECHNICAL_REASON` | - | protocol-bound | keep | R349 |
| 639 | `vast_host.py` | `load_host_profile` | `-` | `max_bytes=MAX_PROFILE_BYTES` | - | protocol-bound | keep | R350 |
| 640 | `vast_remote.py` | `load_remote_profile` | `raw` | `max_bytes=MAX_PROFILE_BYTES` | - | protocol-bound | keep | R351 |
| 641 | `verification_contracts.py` | `<module>` | `BoundedEvidence` | `max_length=MAX_EVIDENCE_TEXT` | - | protocol-bound | keep | R352 |
| 642 | `visual_verifier.py` | `GenerationVerificationEscalation` | `claude_filled` | `max_length=512` | - | protocol-bound | keep | R353 |
| 643 | `visual_verifier.py` | `VisualVerificationRequest` | `requirements` | `max_length=512` | - | protocol-bound | keep | R354 |
| 644 | `vlm_backend.py` | `AttachedBackend._get` | `answer` | `max_bytes=PROBE_BODY_BYTES` | - | safety-bound | keep | R355 |
| 645 | `vlm_backend.py` | `_HttpTransport.get` | `-` | `max_bytes=max_bytes` | - | safety-bound | keep | R356 |
| 646 | `vlm_diagnostic.py` | `DiagnosticCase` | `case_id` | `max_length=64` | - | protocol-bound | keep | R357 |
| 647 | `wp8_contracts.py` | `<module>` | `ReasonCode` | `max_length=128` | - | protocol-bound | keep | R358 |
| 648 | `wp8_evaluation.py` | `CandidateReviewFile` | `job_id` | `max_length=128` | - | protocol-bound | keep | R359 |
| 649 | `wp8_grounding.py` | `parse_annotation` | `-` | `max_bytes=MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R360 |
| 650 | `wp8_grounding.py` | `parse_visual_review` | `-` | `max_bytes=MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R361 |
| 651 | `wp8_live.py` | `_candidate_copies` | `stored` | `max_bytes=MAX_CANDIDATE_ARTIFACT_BYTES` | - | safety-bound | keep | R362 |
| 652 | `wp8_live.py` | `_case_grounding` | `annotation` | `max_bytes=wp8_grounding.MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R363 |
| 653 | `wp8_live.py` | `_case_grounding` | `visual` | `max_bytes=wp8_grounding.MAX_GROUNDING_INPUT_BYTES` | - | protocol-bound | keep | R364 |
| 654 | `wp8_live.py` | `_validate_preview_receipt` | `-` | `max_bytes=len(image)` | - | safety-bound | keep | R365 |
| 655 | `wp8_live.py` | `import_step_baseline` | `source` | `max_bytes=MAX_BASELINE_IMPORT_BYTES` | - | protocol-bound | keep | R366 |
| 656 | `wp8_live.py` | `import_step_baseline` | `source_bytes` | `max_bytes=MAX_BASELINE_IMPORT_BYTES` | - | protocol-bound | keep | R367 |
| 657 | `wp8_live.py` | `run_support_preview_phase` | `old` | `max_bytes=len(overlay)` | - | safety-bound | keep | R368 |
| 658 | `wp8_live_io.py` | `error_code` | `value` | `max_bytes=MAX_ERROR_BODY_BYTES` | - | protocol-bound | keep | R369 |
| 659 | `wp8_report.py` | `AdjudicationRecord` | `adjudicated_at` | `max_length=40` | - | protocol-bound | keep | R370 |
| 660 | `wp8_report.py` | `AdjudicationRecord` | `row_slug` | `max_length=256` | - | protocol-bound | keep | R371 |
| 661 | `wp8_report.py` | `_Assets.artifact` | `data` | `max_bytes=ref.byte_count` | - | safety-bound | keep | R372 |
| 662 | `wp8_report.py` | `_Assets.read` | `data` | `max_bytes=asset.byte_count` | - | safety-bound | keep | R373 |
| 663 | `wp8_report.py` | `_build_model` | `summary_bytes` | `max_bytes=final_report.byte_count` | - | safety-bound | keep | R374 |
| 664 | `judging_report.py` | `_read_case_file` | `-` | `max_bytes=MAX_DOCUMENT_BYTES` | - | safety-bound | keep | R11 |

## Reasons

| Id | Class | Rows | Reason |
|---|---|---|---|
| R1 | protocol-bound | 18 | Bounded observation-plan representation shared by wire construction and decoding. |
| R2 | protocol-bound | 17 | index or count field of an evidence record fixed by the qualification protocol |
| R3 | protocol-bound | 23 | count/coordinate grammar of the observation wire schema |
| R4 | protocol-bound | 18 | seed range of the sampler or provider wire (signed 32/64-bit integer) |
| R5 | protocol-bound | 1 | TCP/UDP port range of the socket API (16-bit) |
| R6 | artifact-bound | 45 | SQLite INTEGER storage limit (signed 64-bit): the largest value the ledger column, count parameter or evidence integer can hold; not a deployment ceiling |
| R7 | protocol-bound | 76 | mathematical or format domain of the quantity (unit interval, cosine, 8-bit value, quality scale, rubric scale) |
| R8 | protocol-bound | 15 | documented parameter range of the OpenAI-compatible, Gemini or Anthropic API |
| R9 | protocol-bound | 7 | 16-bit socket port domain with zero disallowed for a configured listener. |
| R10 | protocol-bound | 2 | int32 wire width of top_k on the narrowest supported runtime (llama.cpp int32_t, vlm_runtime.MAX_TOP_K); vLLM and SGLang take larger ints, so the shared bound is the narrowest |
| R11 | safety-bound | 3 | parser, archive or import bound that guards against hostile or corrupt input |
| R12 | protocol-bound | 1 | int32 argument width of the llama-server --main-gpu flag; no deployment choice is clamped |
| R13 | protocol-bound | 12 | Mathematical range of the named normalized fraction, score, overlap or cosine. |
| R14 | protocol-bound | 1 | queries one SAM request can carry (SamRequest.queries, versioned request schema); the service setting follows the wire, so a larger value could never be reached |
| R15 | protocol-bound | 3 | u32 length prefix of the worker frame protocol; the profile value is the guard on peer input |
| R16 | artifact-bound | 8 | property of the pinned model or provider model family |
| R17 | protocol-bound | 4 | implementation capability stated in the source: the stage implements no more repair or retry than this, a larger value would be ignored |
| R18 | protocol-bound | 5 | item-count bound of a versioned wire or record schema (changing it needs a schema version) |
| R19 | protocol-bound | 1 | documented request limit of the provider API ("20MB", read as 20,000,000 bytes to fail closed) |
| R20 | protocol-bound | 1 | payload or pixel bound of a versioned wire contract between services |
| R21 | protocol-bound | 2 | text length of the concept wire request (CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT); a unit test keeps it equal to the concept_pool_contracts bound |
| R22 | protocol-bound | 1 | seed range of the editor wire (EditRequest.seed) and of the placement record that stores it: a non-negative signed 64-bit integer; not the VLM sampler's int32 seed, which this field wrongly borrowed before A3 |
| R23 | protocol-bound | 1 | Technical pixel differences are expressed in decoded 8-bit channel units. |
| R24 | protocol-bound | 3 | SAM wire bound of 128 candidates per query; the plural probe asks for one more as a sentinel and clamps at the wire, so the profile follows the wire |
| R25 | protocol-bound | 1 | implementation capability stated in the source: the stage implements no more repair or retry than this, a larger value would be ignored; the bound is the constant the stage itself checks (contracts.CONCEPT_SELECTION_REPAIR_CALLS) |
| R26 | protocol-bound | 1 | concept-pool-v1 wire carries at most MAX_WIRE_POOL_CONCEPTS concepts (256, pinned equal by a test); a larger pool limit could never be reached |
| R27 | protocol-bound | 1 | query characters of the knowledge auto-bundle request schema (named wire constant); the profile follows the wire |
| R28 | safety-bound | 1 | decompression-bomb bound on a reference decoded once before downscaling (_REFERENCE_DECODE_PIXELS_LIMIT; PM ruling, decision 462 spirit) |
| R29 | protocol-bound | 2 | fixed-width identifier or index field of an artifact name or record |
| R30 | protocol-bound | 1 | mathematical domain (PM ruling A3): a share of the job deadline in (0, 1]; above 1 no round could fit the job deadline, which the start rule already checks |
| R31 | artifact-bound | 1 | planner ledger vocabulary (PM ruling A3): requirement_ledger.py:458 refuses two attempts of one kind per provider and the stage labels every attempt after the first reevaluation, so a third local attempt cannot be recorded |
| R32 | protocol-bound | 1 | index or count field of an evidence record fixed by the qualification protocol (the planner attempt sequence PLANNER_ATTEMPT_PROTOCOL_LIMIT that the ledger and the profile requirement_planner.max_attempts share) |
| R33 | protocol-bound | 1 | count of the preservation goals of a pipeline input, fixed at 512 by the verifier chain (VerificationValidationContext, ResultGateInput, the visual verifier and the R1 manifests each bound it at 512); the intake keeps the same wire bound so a larger list is refused there and not by a later stage |
| R34 | protocol-bound | 1 | count of the preservation bindings of an editor request, MAX_BINDINGS (512), the same bound as the verification item list that the result gate reads; support assembly refuses a larger union by name before the request is built |
| R35 | artifact-bound | 2 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); the FLUX-only evidence record echoes the listener cap that the same constant bounds |
| R36 | artifact-bound | 2 | property of the pinned model or provider model family (FLUX2_KLEIN_MAX_REFERENCE_IMAGES, the BFL Klein card count; the FLUX-only HTTP evidence record echoes the same constant that the profile count is checked against) |
| R37 | protocol-bound | 1 | the live FLUX.2 smoke sends at most two cases in one native-list call (case_names has the same bound); the record mirrors that fixed scenario |
| R38 | protocol-bound | 2 | mathematical unit interval; the actual acceptance floor is required qualification fixture-plan configuration |
| R39 | artifact-bound | 1 | float cutoff arithmetic of a REAL ledger column: the integer is converted to a double, so the bound only keeps that conversion in range (an int above 2**1023 raises OverflowError); it is not the SQLite INTEGER limit and clamps no deployment value |
| R40 | protocol-bound | 1 | width of the licence identifier of the durable licence record (LicenceEntry, 512 characters); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R41 | protocol-bound | 1 | width of the rights holder of the durable licence record (LicenceEntry, 1,024 characters); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R42 | protocol-bound | 1 | count of the attribution duties of the durable licence record (LicenceEntry, 32 items); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R43 | safety-bound | 1 | authentication PIN policy bound |
| R44 | protocol-bound | 1 | mathematical domain of a percentile (0 to 100), not a deployment choice |
| R45 | artifact-bound | 1 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); only the FLUX route downscales, a Qwen-Image reference is never resized |
| R46 | protocol-bound | 1 | length of an unlocated reply excerpt in a stored planner-attempt record: the reply schema already caps an excerpt at MAX_LEDGER_TEXT characters, so the record's length field cannot exceed what the parser accepts (the record keeps the length, never the text) |
| R47 | protocol-bound | 1 | index or count field of an evidence record fixed by the qualification protocol (union of the optional requirement ids and the optional preservation ids, each capped at MAX_GATE_REASONS in ResultGateInput) |
| R48 | protocol-bound | 1 | utilization fraction: it cannot exceed 1.0 (mathematical domain of the quantity); the lower bound 0.5 is checked next to it |
| R49 | protocol-bound | 2 | bytes per cache element: the widest floating-point element is 8 bytes (format domain of the quantity) |
| R50 | safety-bound | 1 | MAX_PROBE_INPUT_IMAGES: a reference-count probe never sends more input images than this safety constant in one request; the command line is tied to it |
| R51 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_REWRITE_CALLS, tied by test) |
| R52 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_LEDGER_CALLS, tied by test) |
| R53 | protocol-bound | 11 | Versioned planner/count reply parser bound, shared with its stored evidence record; constrains hostile field representations, not a deployment or model choice. |
| R54 | protocol-bound | 1 | Mathematical domain of a cosine similarity: its exact range is [-1, 1], independent of the configured quality threshold. |
| R55 | protocol-bound | 1 | TCP/UDP port is a 16-bit unsigned protocol field; the configured listener port must be representable. |
| R56 | protocol-bound | 1 | Mirrors the versioned SAM request wire bound (SamQuery.max_candidates le=128, sam3_contracts.py): the correction profile must not accept a value the SAM service refuses. |
| R57 | protocol-bound | 3 | Query parameter of a knowledge-store list endpoint whose upper bound is the validated profile value KnowledgeApiSettings.record_scan_limit (a variable, not a source literal; the scanner matches the keyword); the profile value itself is bounded by SQLITE_COUNT_LIMIT_MAX. |
| R58 | protocol-bound | 1 | ImagesEditExtensionField is seed or strength; the owner refuses duplicates, so the two-symbol extension wire cannot exceed eight entries. Governing consumer: config.py:2663,2686-2688. |
| R59 | protocol-bound | 1 | The same two-symbol ImagesEditExtensionField wire and duplicate refusal govern the external endpoint. Governing consumer: config.py:2663,4278-4279. |
| R60 | protocol-bound | 1 | Unique scopes must be a subset of the exact receiver route scope vocabulary; its cardinality is the ceiling. Governing consumer: config.py:314-327,6745-6749; knowledge_service_identity.py:76,108. |
| R61 | protocol-bound | 1 | Unique media types must be a subset of the three raster decode media types; its cardinality is the ceiling. Governing consumer: config.py:328,6772-6776; knowledge_auto_bundles.py:282-284. |
| R62 | protocol-bound | 1 | The client rejects duplicates and anything outside the same three-type raster wire domain. Governing consumer: config.py:328,8697-8702; auto_reference_client.py:234. |
| R63 | protocol-bound | 1 | profile_provider_id admits only local, claude or gemini; every legal wire symbol is shorter than 64 characters. Governing consumer: config.py:9034-9040; vlm_provider_ids.py:31-35,82-93. |
| R64 | protocol-bound | 1 | The label must equal evidence_class_of(provider_id), a closed evidence vocabulary whose longest value fits 64 characters. Governing consumer: config.py:9165-9169; concept_selection_schema.py:54-66,186-194. |
| R65 | protocol-bound | 1 | profile_provider_id admits only the three explicit provider wire symbols, all shorter than 64 characters. Governing consumer: config.py:9140-9142; vlm_provider_ids.py:31-35,82-93. |
| R66 | protocol-bound | 1 | resolve_prompt accepts only the registered prompt ids, each shorter than 128 characters, and checks its exact digest. Governing consumer: config.py:9204; concept_selection_prompts.py:354-368,386-399. |
| R67 | protocol-bound | 1 | The parser accepts only (), (same,) or (same,narrower), depending on prompt kind; no legal relation tuple exceeds two. Governing consumer: config.py:9204; concept_selection_prompts.py:34,371-383. |
| R68 | protocol-bound | 1 | profile_provider_id admits only the three explicit provider wire symbols, all shorter than 64 characters. Governing consumer: config.py:10691-10696; vlm_provider_ids.py:31-35,82-93. |
| R69 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:1058-1061 service-id grammar; contracts.py:82-88 RegistryId used in service evidence |
| R70 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:1292-1295 service-id grammar; contracts.py:82-88 RegistryId |
| R71 | artifact-bound | 4 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:3221-3290,3627-3642 approved Qwen/FLUX component and safetensors package identities; fixed family/variant/task/format strings |
| R72 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. editor_package_identity.py:107 quantization_profile width128; config.py:3221-3290,3627-3642 approved package identities |
| R73 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. local_editor.py:315-324 Sdxl backend rejects negative_prompt above SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS |
| R74 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. images_edit_endpoint.py:100,295-304 model multipart field byte bound; openai_transport_safety.py:25-35 identifier parser |
| R75 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:14376-14389 route model binding; OpenAIImagesEditorSettings.model / images_edit_endpoint.py:100,295-304 (128); editor_package_identity.py:113 package model id |
| R76 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. sqlite_driver.py:58-65 SqlitePolicy accepted-risk ASCII parser refuses above 1024 |
| R77 | safety-bound | 2 | PM ruling C4A-UPSTREAM-01(b): bounded parsing of runtime-generated non-choice metadata. Producer: sqlite_driver.py:122,129,172-200; gemini_smoke.py:444-446,574-576. |
| R78 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. sqlite_driver.py:58-65 same SqlitePolicy parser; config.py:5118-5119 runtime identity validates it |
| R79 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:5023-5040 PLANNER_CHAIN_COMBINATIONS; :5524-5529 rejects unsupported sequences, at most two members |
| R80 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:308-310 five implemented MIME types; :5727-5734 unique subset validator |
| R81 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:96-102,208-211 immutable embeddinggemma2 query prompt-name allowlist |
| R82 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:96-102,208-211 immutable embeddinggemma2 document prompt-name allowlist |
| R83 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:235-243 unique text/image modalities, at most two |
| R84 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:105-106,280-283 unique subset of PNG/JPEG/WebP, at most three |
| R85 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. knowledge_contracts.py:452 actor_id RegistryId; contracts.py:82-88 width128; config.py:6693-6698 development-actor grammar |
| R86 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:751-777 gateway-actor grammar; knowledge_contracts.py:452 actor_id RegistryId / contracts.py:82-88 |
| R87 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. correction_http_client.py:133 expected_service_id width128; contracts.py:82-88 and r1_cli_manifests.py:90 service_id RegistryId |
| R88 | protocol-bound | 2 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): correction_jobs_api.py:1791-1796 / correction_production.py:299-303 forwards the actor; correction_jobs.py:877,97,5517-5519 validates actor_id with the 128-character identifier grammar. |
| R89 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. vlm_provider_ids.py:31-35 closed provider ids; config.py:8033-8037 profile_provider_id normalizer |
| R90 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. dino_server.py:80 request.model width256; ocr_contracts.py:76 inherited text-reader request.model width256 |
| R91 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. contracts.py:330 CorrectionRequest.provider_profile_id uses RegistryId from :82-88 (128) |
| R92 | safety-bound | 2 | orphan client schema, no constructor (src/image_correction/config.py:11120; src/image_correction/concept_retrieval_client.py:30,63,69; grep src/ scripts/ tools/); retained safety-bound by PM closeout ruling. |
| R93 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:54,145-148 generator-id grammar (64); run_generation_e2e.py:352 (128); shared GENERATOR_ID_PATTERN and RegistryId at load |
| R94 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:127 aspect-ratio four-digit grammar; run_generation_e2e.py:386-389 fullmatch; shared ASPECT_RATIO_PATTERN at load |
| R95 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:128 size four-digit grammar; run_generation_e2e.py:391 fullmatch; shared SIZE_PATTERN at load |
| R96 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. contracts.py:82-88 RegistryId (128); run_generation_e2e.py:424-428 consumer TypeAdapter; shared RegistryId at load |
| R97 | protocol-bound | 1 | The repair evidence records at most one index per entry of the bounded first planner reply (decision 795). |
| R98 | safety-bound | 3 | The registered edit document reuses the source approval parser's 1000-entry intake limit. |
| R99 | artifact-bound | 1 | The exact member length comes from the authenticated snapshot manifest and bounds the member read. |
| R100 | artifact-bound | 1 | The reviewed unpacked Mistral snapshot manifest explicitly excludes archive members from its authenticated file inventory. |
| R101 | safety-bound | 1 | Bounds untrusted manifest allocation before JSON decode and pinned digest validation. |
| R102 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:79. |
| R103 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:80. |
| R104 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:81. |
| R105 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:82. |
| R106 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:84. |
| R107 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:85. |
| R108 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:86. |
| R109 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:123. |
| R110 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:124. |
| R111 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:126. |
| R112 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:127. |
| R113 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:128. |
| R114 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:129. |
| R115 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:145. |
| R116 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:146. |
| R117 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:147. |
| R118 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:148. |
| R119 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:149. |
| R120 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:150. |
| R121 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:151. |
| R122 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:152. |
| R123 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:153. |
| R124 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:154. |
| R125 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:155. |
| R126 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:156. |
| R127 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:157. |
| R128 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:158. |
| R129 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-01.md:159. |
| R130 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:92. |
| R131 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:93. |
| R132 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:94. |
| R133 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:95. |
| R134 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:96. |
| R135 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:97. |
| R136 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:98. |
| R137 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:99. |
| R138 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:100. |
| R139 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:101. |
| R140 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:104. |
| R141 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:105. |
| R142 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:106. |
| R143 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:107. |
| R144 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:108. |
| R145 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:109. |
| R146 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:115. |
| R147 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:116. |
| R148 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:123. |
| R149 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:124. |
| R150 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:125. |
| R151 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:126. |
| R152 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:127. |
| R153 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:128. |
| R154 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:129. |
| R155 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:130. |
| R156 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:132. |
| R157 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:133. |
| R158 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:135. |
| R159 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:140. |
| R160 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:141. |
| R161 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:142. |
| R162 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:143. |
| R163 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:144. |
| R164 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:146. |
| R165 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:147. |
| R166 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:148. |
| R167 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:149. |
| R168 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:150. |
| R169 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:151. |
| R170 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:152. |
| R171 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:153. |
| R172 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:154. |
| R173 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:155. |
| R174 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:156. |
| R175 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:158. |
| R176 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:159. |
| R177 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:160. |
| R178 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:161. |
| R179 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:162. |
| R180 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:163. |
| R181 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:165. |
| R182 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:166. |
| R183 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:167. |
| R184 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:169. |
| R185 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:170. |
| R186 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:171. |
| R187 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:172. |
| R188 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:173. |
| R189 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:177. |
| R190 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:183. |
| R191 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:184. |
| R192 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:190. |
| R193 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-02.md:191. |
| R194 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:62. |
| R195 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:63. |
| R196 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:64. |
| R197 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:66. |
| R198 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:71. |
| R199 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:72. |
| R200 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:73. |
| R201 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:74. |
| R202 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:75. |
| R203 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:76. |
| R204 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:78. |
| R205 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:86. |
| R206 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:87. |
| R207 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:88. |
| R208 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:89. |
| R209 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:90. |
| R210 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:92. |
| R211 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:94. |
| R212 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:95. |
| R213 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:96. |
| R214 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:97. |
| R215 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:100. |
| R216 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:102. |
| R217 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:107. |
| R218 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:108. |
| R219 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:109. |
| R220 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:110. |
| R221 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:111. |
| R222 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:112. |
| R223 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:113. |
| R224 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:114. |
| R225 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:115. |
| R226 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:122. |
| R227 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:123. |
| R228 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:124. |
| R229 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:125. |
| R230 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:126. |
| R231 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:127. |
| R232 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:129. |
| R233 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:130. |
| R234 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:131. |
| R235 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:132. |
| R236 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:133. |
| R237 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:134. |
| R238 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:135. |
| R239 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:136. |
| R240 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:137. |
| R241 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:143. |
| R242 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:147. |
| R243 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:148. |
| R244 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:149. |
| R245 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:151. |
| R246 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:152. |
| R247 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:153. |
| R248 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:154. |
| R249 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:155. |
| R250 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:156. |
| R251 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:157. |
| R252 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:158. |
| R253 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-03.md:161. |
| R254 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:69. |
| R255 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:72. |
| R256 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:74. |
| R257 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:78. |
| R258 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:79. |
| R259 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:80. |
| R260 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:81. |
| R261 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:82. |
| R262 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:83. |
| R263 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:84. |
| R264 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:85. |
| R265 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:86. |
| R266 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:87. |
| R267 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:88. |
| R268 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:89. |
| R269 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:90. |
| R270 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:91. |
| R271 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:92. |
| R272 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:93. |
| R273 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:94. |
| R274 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:95. |
| R275 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:96. |
| R276 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:97. |
| R277 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:98. |
| R278 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:101. |
| R279 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:102. |
| R280 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:103. |
| R281 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:104. |
| R282 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:106. |
| R283 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:107. |
| R284 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:108. |
| R285 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:109. |
| R286 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:111. |
| R287 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:113. |
| R288 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:114. |
| R289 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:115. |
| R290 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:116. |
| R291 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:117. |
| R292 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:118. |
| R293 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:119. |
| R294 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:120. |
| R295 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:121. |
| R296 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:123. |
| R297 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:124. |
| R298 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:125. |
| R299 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:126. |
| R300 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:127. |
| R301 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:128. |
| R302 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:134. |
| R303 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:135. |
| R304 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:136. |
| R305 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:140. |
| R306 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:142. |
| R307 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:143. |
| R308 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:144. |
| R309 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:145. |
| R310 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:146. |
| R311 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:147. |
| R312 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:148. |
| R313 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:149. |
| R314 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:150. |
| R315 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:158. |
| R316 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-04.md:165. |
| R317 | protocol-bound | 22 | Knowledge API cursor, revision precondition or idempotency identifier width. |
| R318 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:70. |
| R319 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:74. |
| R320 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:75. |
| R321 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:77. |
| R322 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:84. |
| R323 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:102. |
| R324 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:104. |
| R325 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:106. |
| R326 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:107. |
| R327 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:112. |
| R328 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:113. |
| R329 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:147. |
| R330 | artifact-bound | 1 | Full runtime declaration and consumer witness. Reviewed as artifact-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-06.md:151. |
| R331 | protocol-bound | 1 | Closed Qwen vision-smoke reply schema bounds the compact concurrency observation summary. |
| R332 | protocol-bound | 1 | Closed Qwen vision-smoke reply schema bounds the single dominant-colour label. |
| R333 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:60. |
| R334 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:81. |
| R335 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:123. |
| R336 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:126. |
| R337 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:133. |
| R338 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:139. |
| R339 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-07.md:158. |
| R340 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:65. |
| R341 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:70. |
| R342 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:74. |
| R343 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:79. |
| R344 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:84. |
| R345 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:86. |
| R346 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:111. |
| R347 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:112. |
| R348 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:118. |
| R349 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:120. |
| R350 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:132. |
| R351 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:133. |
| R352 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:134. |
| R353 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-08.md:147. |
| R354 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:57. |
| R355 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:58. |
| R356 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:59. |
| R357 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:60. |
| R358 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:67. |
| R359 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-09.md:94. |
| R360 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:82. |
| R361 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:83. |
| R362 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:87. |
| R363 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:88. |
| R364 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:91. |
| R365 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:98. |
| R366 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:99. |
| R367 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:100. |
| R368 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:109. |
| R369 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:112. |
| R370 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:116. |
| R371 | protocol-bound | 1 | Full runtime declaration and consumer witness. Reviewed as protocol-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:118. |
| R372 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:120. |
| R373 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:123. |
| R374 | safety-bound | 1 | Full runtime declaration and consumer witness. Reviewed as safety-bound in R3_T93_RATCHET_EVIDENCE_4B-runtime-10.md:125. |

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
