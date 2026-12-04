# R3-CONFIG-CLEANUP: inventory of the `le=` caps (A0; decisions 315, 457)

Generated from `tests/support/le_cap_inventory.json` (the reviewed source of truth) by `tests/support/le_cap_inventory.py`; `tests/unit/test_le_cap_ratchet.py` fails when this table, the JSON and the scan of `src/image_correction` disagree. Edit the JSON, then regenerate this file; never edit the table by hand.

Total caps: **354** in 70 files. Classes: protocol-bound 272, artifact-bound 69, safety-bound 13.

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
| 6 | `b3_cluster_smoke.py` | `QualificationSettings` | `seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R3 |
| 7 | `b3_cluster_smoke.py` | `EditorProbeSettings` | `seed` | `MAX_SEED` | `ge=0` | protocol-bound | keep | R3 |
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
| 48 | `config.py` | `LocalEditorSettings` | `worker_max_frame_bytes` | `UINT32_MAX` | `ge=1` | protocol-bound | keep | R13 |
| 49 | `config.py` | `GeminiPlannerFallbackSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 50 | `config.py` | `GeminiPlannerFallbackSettings` | `repair_attempts` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 51 | `config.py` | `GeminiPlannerFallbackSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 52 | `config.py` | `RequirementPlannerSettings` | `max_attempts` | `PLANNER_ATTEMPT_PROTOCOL_LIMIT` | `ge=1` | protocol-bound | keep | R15 |
| 53 | `config.py` | `VlmDiagnosticSettings` | `transport_retries` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 54 | `config.py` | `VlmDiagnosticSettings` | `max_attempts_per_call` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 55 | `config.py` | `VlmDiagnosticSettings` | `max_total_image_bytes` | `GEMINI_INLINE_REQUEST_BYTE_LIMIT` | `ge=1` | protocol-bound | keep | R16 |
| 56 | `config.py` | `VlmDiagnosticSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 57 | `config.py` | `KnowledgeStoreSettings` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 58 | `config.py` | `KnowledgeIndexSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=20` | artifact-bound | keep | R5 |
| 59 | `config.py` | `ManagedEmbeddingApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 60 | `config.py` | `DinoApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 61 | `config.py` | `OcrApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 62 | `config.py` | `OcrSettings` | `worker_frame_max_bytes` | `WORKER_MAX_FRAME_BYTES` | `ge=1` | protocol-bound | keep | R17 |
| 63 | `config.py` | `KnowledgeCurationLimits` | `region_min_normalized_area` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 64 | `config.py` | `KnowledgeApiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 65 | `config.py` | `KnowledgeApiSettings` | `record_scan_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R5 |
| 66 | `config.py` | `KnowledgeAutoBundleSettings` | `min_dense_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 67 | `config.py` | `KnowledgeConceptRetrievalSettings` | `max_prompt_characters` | `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` | `ge=1` | protocol-bound | keep | R18 |
| 68 | `config.py` | `KnowledgeConceptPoolSettings` | `t` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 69 | `config.py` | `KnowledgeConceptPoolSettings` | `max_prompt_characters` | `CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT` | `ge=1` | protocol-bound | keep | R18 |
| 70 | `config.py` | `CorrectionServiceSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R4 |
| 71 | `config.py` | `CorrectionStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 72 | `config.py` | `AutomaticAddSettings` | `max_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 73 | `config.py` | `AutomaticCountRemovalSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 74 | `config.py` | `SamCountRouteSettings` | `max_count` | `SAM_COUNT_MAX` | `ge=1` | protocol-bound | keep | R15 |
| 75 | `config.py` | `CorrectionReviewSettings` | `placement_editor_seed` | `EDITOR_SEED_WIRE_MAX` | `ge=0` | protocol-bound | keep | R19 |
| 76 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_outside_support_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 77 | `config.py` | `CorrectionTechnicalVerificationSettings` | `max_protected_change_ratio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 78 | `config.py` | `CorrectionTechnicalVerificationSettings` | `pixel_change_threshold` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 79 | `config.py` | `CorrectionPreservationSettings` | `png_compress_level` | `MAX_PNG_COMPRESS_LEVEL` | `ge=0` | protocol-bound | keep | R7 |
| 80 | `config.py` | `SupportPreviewSettings` | `max_envelope_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 81 | `config.py` | `SupportPreviewSettings` | `max_plural_candidates` | `128` | `ge=1` | protocol-bound | keep | R20 |
| 82 | `config.py` | `SupportPreviewSettings` | `same_instance_min_overlap` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 83 | `config.py` | `SupportPreviewSettings` | `relation_envelope_fraction_ceiling` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 84 | `config.py` | `GenerationConceptSelectionSettings` | `repair_attempts` | `CONCEPT_SELECTION_REPAIR_CALLS` | `ge=CONCEPT_SELECTION_REPAIR_CALLS` | protocol-bound | keep | R21 |
| 85 | `config.py` | `GenerationConceptSelectionSettings` | `max_pool_candidates` | `256` | `ge=1` | protocol-bound | keep | R22 |
| 86 | `config.py` | `GenerationRetrievalSettings` | `max_keyword_characters` | `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` | `ge=1` | protocol-bound | keep | R23 |
| 87 | `config.py` | `PlacementPlanningSettings` | `max_box_area_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 88 | `config.py` | `PlacementPlanningSettings` | `max_occlusion_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 89 | `config.py` | `PlacementPlanningSettings` | `min_host_contact_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 90 | `config.py` | `PlacementPlanningSettings` | `host_match_min_iou` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 91 | `config.py` | `PlacementPlanningSettings` | `max_adjacency_gap_fraction` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 92 | `config.py` | `PlacementPlanningSettings` | `max_schema_repairs` | `1` | `ge=0` | protocol-bound | keep | R6 |
| 93 | `config.py` | `GenerationStoreSettings` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 94 | `config.py` | `GenerationReferenceSendSettings` | `max_decode_pixels` | `_REFERENCE_DECODE_PIXELS_LIMIT` | `ge=1` | safety-bound | keep | R24 |
| 95 | `config.py` | `GenerationCountReseedSettings` | `candidates_per_round` | `MAX_CANDIDATES_PER_JOB` | `ge=1` | protocol-bound | keep | R25 |
| 96 | `config.py` | `GenerationCountReseedSettings` | `deadline_share` | `1.0` | `gt=0.0` | protocol-bound | keep | R26 |
| 97 | `config.py` | `MergedVlmSettings` | `local_attempts` | `PLANNER_LOCAL_MAX_ATTEMPTS` | `ge=1` | artifact-bound | keep | R27 |
| 98 | `correction_gate.py` | `PreEditorOutcome` | `planner_attempts` | `max_length=PLANNER_ATTEMPT_PROTOCOL_LIMIT` | - | protocol-bound | keep | R28 |
| 99 | `correction_jobs.py` | `CorrectionStoreLimits` | `max_recovery_jobs` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 100 | `correction_pipeline.py` | `CorrectionPipelineInput` | `preservation_goals` | `max_length=512` | - | protocol-bound | keep | R29 |
| 101 | `correction_review_operator.py` | `OperatorReviewDecisionFile` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 102 | `count_observation.py` | `CountObservation` | `requested` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 103 | `count_observation.py` | `CountObservation` | `observed` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 104 | `count_observation.py` | `CountObservation` | `source` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 105 | `count_observation.py` | `CountObservation` | `change` | `COUNT_VALUE_MAX` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R1 |
| 106 | `count_observation.py` | `CountObservation` | `merged_change` | `COUNT_VALUE_MAX` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R1 |
| 107 | `count_qualification.py` | `<module>` | `TrueCount` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 108 | `count_qualification.py` | `<module>` | `UnitFloat` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 109 | `count_qualification.py` | `CountCase` | `source_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 110 | `count_qualification.py` | `CountCase` | `candidate_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 111 | `count_qualification.py` | `SamCountReading` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 112 | `count_qualification.py` | `TrialRow` | `expected_total` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 113 | `count_qualification.py` | `TrialRow` | `true_total` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 114 | `count_qualification.py` | `TrialRow` | `source_total` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 115 | `count_qualification.py` | `KindSummary` | `max_count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 116 | `count_source.py` | `CountSourceRecord` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 117 | `count_source_counter.py` | `_CountWire` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 118 | `deterministic_composite.py` | `CompositeProvenance` | `png_compress_level` | `MAX_PNG_COMPRESS_LEVEL` | `ge=0` | protocol-bound | keep | R7 |
| 119 | `editor_contracts.py` | `DenoiseSchedule` | `effective_strength` | `1` | `gt=0` | protocol-bound | keep | R7 |
| 120 | `editor_contracts.py` | `EditRequest` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 121 | `editor_contracts.py` | `EditRequest` | `preservation` | `max_length=MAX_BINDINGS` | - | protocol-bound | keep | R30 |
| 122 | `editor_smoke.py` | `QualificationCaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 123 | `editor_smoke.py` | `QualificationCaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 124 | `editor_smoke.py` | `QualificationCaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 125 | `flux2_operations.py` | `FluxGlobalEditSettings` | `guidance_scale` | `1.0` | `ge=1.0` | artifact-bound | keep | R14 |
| 126 | `flux2_private_http.py` | `HttpInput` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 127 | `flux2_private_http.py` | `HttpSentReference` | `order_index` | `FLUX2_KLEIN_MAX_REFERENCE_IMAGES - 1` | `ge=0` | artifact-bound | keep | R14 |
| 128 | `flux2_private_http.py` | `HttpReferenceCapRefusal` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R31 |
| 129 | `flux2_private_http.py` | `HttpReferenceCase` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 130 | `flux2_private_http.py` | `HttpReferenceCase` | `max_pixels_per_reference` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R31 |
| 131 | `flux2_private_http.py` | `FluxHttpReport` | `exercised_reference_count` | `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | `ge=0` | artifact-bound | keep | R14 |
| 132 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_admitted` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 133 | `flux2_private_http.py` | `FluxHttpReport` | `scheduler_completed` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 134 | `flux2_private_http.py` | `HttpReferenceCase` | `reference_sha256s` | `max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | - | artifact-bound | keep | R32 |
| 135 | `flux2_private_http.py` | `HttpReferenceCase` | `sent_references` | `max_length=FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | - | artifact-bound | keep | R32 |
| 136 | `flux2_smoke.py` | `Flux2CaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 137 | `flux2_smoke.py` | `Flux2CaseEvidence` | `inside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 138 | `flux2_smoke.py` | `Flux2CaseEvidence` | `outside_mask_mae` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 139 | `flux2_smoke.py` | `Flux2CallEvidence` | `batch_size` | `2` | `ge=1` | protocol-bound | keep | R33 |
| 140 | `gemini_editor.py` | `GeminiEditorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R14 |
| 141 | `gemini_editor.py` | `GeminiEditorSettings` | `max_safe_transport_attempts` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 142 | `gemini_flash_lite_planner.py` | `GeminiFlashLitePlannerSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 143 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `max_calls` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 144 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `color_distance` | `MAX_COLOR_DISTANCE` | `gt=0.0` | protocol-bound | keep | R7 |
| 145 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R34 |
| 146 | `gemini_reference_smoke.py` | `GeminiReferenceOptions` | `minimum_ab_margin` | `1.0` | `gt=0.0` | protocol-bound | keep | R34 |
| 147 | `gemini_reference_smoke.py` | `ReferenceCall` | `changed_slot` | `SLOT_COUNT` | `ge=1` | protocol-bound | keep | R2 |
| 148 | `gemini_reference_smoke.py` | `ReferenceCall` | `sequence_number` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 149 | `gemini_reference_smoke.py` | `ReferenceCall` | `attempt_count` | `1` | `ge=0` | protocol-bound | keep | R2 |
| 150 | `gemini_reference_smoke.py` | `SlotComparison` | `slot` | `SLOT_COUNT` | `ge=1` | protocol-bound | keep | R2 |
| 151 | `gemini_reference_smoke.py` | `SlotComparison` | `changed_region_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 152 | `gemini_reference_smoke.py` | `SlotComparison` | `changed_region_counterfactual` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 153 | `gemini_reference_smoke.py` | `SlotComparison` | `baseline_region_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 154 | `gemini_reference_smoke.py` | `SlotComparison` | `other_regions_min_expected` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 155 | `gemini_reference_smoke.py` | `SlotComparison` | `other_regions_min_margin` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 156 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `ledger_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 157 | `gemini_reference_smoke.py` | `GeminiReferenceExperimentReport` | `ledger_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 158 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `ledger_used_before` | `len(CASE_IDS)` | `ge=0` | protocol-bound | keep | R2 |
| 159 | `gemini_reference_smoke.py` | `GeminiReferenceReport` | `ledger_used_after` | `6` | `ge=1` | protocol-bound | keep | R2 |
| 160 | `gemini_smoke.py` | `GeminiCallEvidence` | `attempt_number` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 161 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_max` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 162 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND - 1` | `ge=0` | artifact-bound | keep | R5 |
| 163 | `gemini_smoke.py` | `GeminiLiveDiagnosticReport` | `image_edit_budget_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 164 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_max` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 165 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_before` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=0` | artifact-bound | keep | R5 |
| 166 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_this_run` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 167 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `image_edit_budget_used_after` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 168 | `gemini_smoke.py` | `GeminiLiveQualificationReport` | `clients_created` | `GEMINI_CALL_LIMIT_STORAGE_BOUND` | `ge=2` | artifact-bound | keep | R5 |
| 169 | `gemini_vlm_settings.py` | `GeminiVlmSettings` | `day_window_seconds` | `_DAY_WINDOW_BOUND` | `ge=1` | artifact-bound | keep | R35 |
| 170 | `gemini_vlm_settings.py` | `GeminiVlmSettings` | `sampling_temperature` | `2.0` | `ge=0.0` | protocol-bound | keep | R8 |
| 171 | `generation_references.py` | `GenerationAllocationRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 172 | `generation_references.py` | `GenerationAllocationRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 173 | `generation_references.py` | `GenerationReferenceRecord` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 174 | `generation_references.py` | `GenerationReferenceRecord` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 175 | `generation_references.py` | `GenerationReferenceRecord` | `license_id` | `max_length=512` | - | protocol-bound | keep | R36 |
| 176 | `generation_references.py` | `GenerationReferenceRecord` | `rights_holder` | `max_length=1024` | - | protocol-bound | keep | R37 |
| 177 | `generation_references.py` | `GenerationReferenceRecord` | `attribution_duties` | `max_length=32` | - | protocol-bound | keep | R38 |
| 178 | `generation_registry.py` | `ProductCountSettings` | `default` | `PRODUCT_N_SANITY_BOUND` | `ge=1` | protocol-bound | keep | R25 |
| 179 | `generation_registry.py` | `GeminiGeneratorSettings` | `max_transport_attempts` | `GEMINI_CALL_BUDGET_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 180 | `generation_registry.py` | `GeminiGeneratorSettings` | `max_reference_images` | `GEMINI_FLASH_LITE_MAX_EXTRA_REFERENCES` | `ge=0` | artifact-bound | keep | R14 |
| 181 | `global_structure_metrics.py` | `<module>` | `UnitFraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 182 | `image_generation.py` | `GenerationEncodingSettings` | `png_compress_level` | `9` | `ge=0` | protocol-bound | keep | R7 |
| 183 | `image_generation.py` | `GenerationEncodingSettings` | `jpeg_quality` | `100` | `ge=1` | protocol-bound | keep | R7 |
| 184 | `image_generation.py` | `GenerationEncodingSettings` | `webp_quality` | `100.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 185 | `image_generation.py` | `GenerationEncodingSettings` | `webp_method` | `6` | `ge=0` | protocol-bound | keep | R7 |
| 186 | `image_generation.py` | `GenerationSettings` | `max_seed` | `SEED_LIMIT` | `ge=0` | protocol-bound | keep | R3 |
| 187 | `image_generation.py` | `FluxGenerationSettings` | `min_seed` | `SEED_LIMIT` | `ge=0` | protocol-bound | keep | R3 |
| 188 | `knowledge_auto_bundles.py` | `AutoThresholdSet` | `min_dense_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 189 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 190 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `dense` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 191 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `lexical` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 192 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `fusion` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 193 | `knowledge_auto_bundles.py` | `AutoBundleDrop` | `raw_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R7 |
| 194 | `knowledge_auto_bundles.py` | `AutoBundleDrop` | `fusion_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 195 | `knowledge_contracts.py` | `NormalizedRegionBox` | `x0` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 196 | `knowledge_contracts.py` | `NormalizedRegionBox` | `y0` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 197 | `knowledge_contracts.py` | `NormalizedRegionBox` | `x1` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 198 | `knowledge_contracts.py` | `NormalizedRegionBox` | `y1` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 199 | `knowledge_curator_import.py` | `CuratorImportProfile` | `pin_min_length` | `PIN_MAX_CHARS` | `ge=PIN_MIN_LENGTH_FLOOR` | safety-bound | keep | R39 |
| 200 | `knowledge_store.py` | `KnowledgeStoreLimits` | `max_read_records` | `SQLITE_COUNT_LIMIT_MAX` | `gt=0` | artifact-bound | keep | R5 |
| 201 | `merged_concept_evidence.py` | `MergedEscalation` | `claude_calls` | `MAX_ESCALATION_CALLS` | `ge=0` | protocol-bound | keep | R6 |
| 202 | `method_comparison.py` | `ComparisonSpec` | `target_percentile` | `100` | `ge=1` | protocol-bound | keep | R40 |
| 203 | `observation_audit.py` | `<module>` | `_Coordinate` | `PLACEMENT_COORDINATE_SCALE` | `ge=0` | protocol-bound | keep | R1 |
| 204 | `observation_audit.py` | `_reply_model` | `fields` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 205 | `observation_audit.py` | `_reply_model` | `fields` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 206 | `preservation_calibration.py` | `<module>` | `UnitFloat` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 207 | `preservation_label_kit.py` | `LabelRoundConfig` | `selection_seed` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 208 | `preservation_metric.py` | `<module>` | `UnitRatio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 209 | `preservation_metric.py` | `PreservationMetricParameters` | `registration_min_overlap_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 210 | `preservation_metric.py` | `PreservationMetricParameters` | `max_colour_gain_deviation` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 211 | `preservation_metric.py` | `PreservationMetricParameters` | `max_colour_offset` | `255.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 212 | `preservation_metric.py` | `PreservationMetricParameters` | `min_tile_exterior_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 213 | `preservation_metric.py` | `PreservationMetricParameters` | `min_measured_exterior_fraction` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 214 | `prompts.py` | `PromptParseLimits` | `max_nesting` | `256` | `ge=1` | safety-bound | keep | R10 |
| 215 | `qwen21_qualification.py` | `Qwen21PositionBudgetEvidence` | `condition_count` | `1 + QWEN21_MAX_REFERENCE_IMAGES` | `ge=1` | artifact-bound | keep | R14 |
| 216 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 217 | `qwen21_qualification.py` | `Qwen21CaseEvidence` | `mean_absolute_error` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 218 | `qwen21_qualification.py` | `Qwen21HttpCandidate` | `seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 219 | `qwen21_qualification.py` | `Qwen21HttpReport` | `exercised_reference_count` | `9` | `ge=0` | protocol-bound | keep | R2 |
| 220 | `qwen21_qualification.py` | `Qwen21HttpReport` | `scheduler_admitted` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 221 | `qwen21_qualification.py` | `Qwen21HttpReport` | `scheduler_completed` | `3` | `ge=2` | protocol-bound | keep | R2 |
| 222 | `reference_downscale.py` | `SentReferenceRecord` | `max_pixels` | `FLUX_REFERENCE_MAX_PIXELS` | `ge=1` | artifact-bound | keep | R41 |
| 223 | `reference_retrieval.py` | `HybridRetrievalSettings` | `candidate_limit` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R5 |
| 224 | `reference_retrieval.py` | `RetrievedReference` | `lexical_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 225 | `reference_retrieval.py` | `RetrievedReference` | `dense_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 226 | `reference_retrieval.py` | `RetrievedReference` | `fusion_score` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 227 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `unmatched_excerpt_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R15 |
| 228 | `requirement_ledger.py` | `PlannerAttemptEvidence` | `uncovered_word_segment_count` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R15 |
| 229 | `requirement_ledger.py` | `PlannerDetailItem` | `excerpt_length` | `MAX_LEDGER_TEXT` | `ge=1` | protocol-bound | keep | R42 |
| 230 | `resource_envelope.py` | `HostResourceEvidence` | `total_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 231 | `resource_envelope.py` | `HostResourceEvidence` | `available_bytes` | `MAX_CAPACITY_BYTES` | `ge=0` | artifact-bound | keep | R5 |
| 232 | `resource_envelope.py` | `HostResourceEvidence` | `requested_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 233 | `resource_envelope.py` | `HostResourceEvidence` | `effective_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 234 | `resource_envelope.py` | `HostResourceEvidence` | `per_worker_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 235 | `resource_envelope.py` | `DeviceResourceEvidence` | `total_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 236 | `resource_envelope.py` | `DeviceResourceEvidence` | `available_bytes` | `MAX_CAPACITY_BYTES` | `ge=0` | artifact-bound | keep | R5 |
| 237 | `resource_envelope.py` | `DeviceResourceEvidence` | `requested_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 238 | `resource_envelope.py` | `DeviceResourceEvidence` | `effective_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 239 | `resource_envelope.py` | `ResourceEnvelopeEvidence` | `effective_device_vram_bytes` | `MAX_CAPACITY_BYTES` | `ge=1` | artifact-bound | keep | R5 |
| 240 | `result_gate.py` | `FinalResultDecision` | `advisory_check_ids` | `max_length=MAX_GATE_ADVISORY_CHECK_IDS` | - | protocol-bound | keep | R43 |
| 241 | `reviewed_placement.py` | `PlacementEdit` | `index` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 242 | `reviewed_placement.py` | `PlacementProposal` | `editor_seed` | `9223372036854775807` | `ge=0` | protocol-bound | keep | R3 |
| 243 | `reviewed_placement.py` | `PlacementSourceAttestation` | `required_total` | `MAX_EXISTING_INSTANCES + MAX_ADDED_INSTANCES` | `ge=1` | protocol-bound | keep | R1 |
| 244 | `reviewed_placement.py` | `PlacementFinalCountAttestation` | `candidate_ordinal` | `63` | `ge=0` | protocol-bound | keep | R2 |
| 245 | `sam3_contracts.py` | `NormalizedBox` | `x0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 246 | `sam3_contracts.py` | `NormalizedBox` | `y0` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 247 | `sam3_contracts.py` | `NormalizedBox` | `x1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 248 | `sam3_contracts.py` | `NormalizedBox` | `y1` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 249 | `sam3_contracts.py` | `SamQuery` | `max_candidates` | `128` | `ge=1` | protocol-bound | keep | R20 |
| 250 | `sam3_contracts.py` | `SamCandidate` | `score` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 251 | `sam3_contracts.py` | `SamThresholds` | `instance_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 252 | `sam3_contracts.py` | `SamThresholds` | `mask_threshold` | `1` | `ge=0` | protocol-bound | keep | R7 |
| 253 | `sam_count_dump_records.py` | `<module>` | `UnitScore` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 254 | `sam_count_route.py` | `SamImageCount` | `count` | `COUNT_VALUE_MAX` | `ge=0` | protocol-bound | keep | R1 |
| 255 | `sam_count_sweep_profile.py` | `DumpSettings` | `max_candidates` | `128` | `ge=1` | protocol-bound | keep | R20 |
| 256 | `sam_count_sweep_profile.py` | `DedupeSetting` | `threshold` | `1.0` | `gt=0.0` | protocol-bound | keep | R7 |
| 257 | `support_preview.py` | `CountSelectionApproval` | `selection_count` | `128` | `ge=1` | protocol-bound | keep | R2 |
| 258 | `technical_verifier.py` | `<module>` | `UnitRatio` | `1.0` | `ge=0.0` | protocol-bound | keep | R7 |
| 259 | `technical_verifier.py` | `TechnicalVerificationRequest` | `pixel_change_threshold` | `255` | `ge=0` | protocol-bound | keep | R7 |
| 260 | `vast_host.py` | `_fraction` | `number` | `maximum=1.0` | - | protocol-bound | keep | R44 |
| 261 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R45 |
| 262 | `vast_host.py` | `parse_host_profile` | `profile` | `maximum=8` | - | protocol-bound | keep | R45 |
| 263 | `vast_remote.py` | `_parse_step` | `count` | `maximum=MAX_PROBE_INPUT_IMAGES` | - | safety-bound | keep | R46 |
| 264 | `visual_verifier.py` | `VerificationRequirementInput` | `count_merged_change` | `-2` | `ge=-COUNT_VALUE_MAX` | protocol-bound | keep | R2 |
| 265 | `visual_verifier.py` | `VerificationCountSource` | `count` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R1 |
| 266 | `vlm_selection.py` | `PromptEnhancementSettings` | `calls_per_request` | `ENHANCER_REWRITE_CALLS` | `ge=ENHANCER_REWRITE_CALLS` | protocol-bound | keep | R47 |
| 267 | `vlm_selection.py` | `PromptEnhancementSettings` | `verification_calls_per_request` | `ENHANCER_LEDGER_CALLS` | `ge=ENHANCER_LEDGER_CALLS` | protocol-bound | keep | R48 |
| 268 | `wp8_contracts.py` | `GenerationSettings` | `case_seeds` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 269 | `wp8_contracts.py` | `GenerationSettings` | `supplement_seeds` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 270 | `wp8_contracts.py` | `DilationSettings` | `defect_min_score` | `4` | `ge=1` | protocol-bound | keep | R7 |
| 271 | `wp8_contracts.py` | `ScoringSettings` | `pm_sample_seed` | `2 ** 63 - 1` | `ge=0` | protocol-bound | keep | R3 |
| 272 | `wp8_contracts.py` | `WP8Rubric` | `semantic_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 273 | `wp8_contracts.py` | `WP8Rubric` | `preservation_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 274 | `wp8_contracts.py` | `WP8Rubric` | `naturalness_threshold` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 275 | `wp8_contracts.py` | `RowRecord` | `generation_calls` | `1` | `ge=0` | protocol-bound | keep | R2 |
| 276 | `wp8_contracts.py` | `ScoreRecord` | `semantic` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 277 | `wp8_contracts.py` | `ScoreRecord` | `preservation` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 278 | `wp8_contracts.py` | `ScoreRecord` | `naturalness` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 279 | `wp8_contracts.py` | `ScoreRecord` | `defect_severity` | `4` | `ge=0` | protocol-bound | keep | R7 |
| 280 | `wp8_grounding.py` | `GroundingAnnotation` | `expected_instances` | `MAX_PROPOSAL_INSTANCES` | `ge=1` | protocol-bound | keep | R15 |
| 281 | `wp8_grounding.py` | `PlacementProposal` | `schema_repairs` | `16` | `ge=0` | protocol-bound | keep | R2 |
| 282 | `config.py` | `KnowledgeImageChannelSettings` | `min_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R49 |
| 283 | `count_qualification.py` | `ClaimLabel` | `expected_total` | `COUNT_VALUE_MAX` | `ge=1` | protocol-bound | keep | R50 |
| 284 | `count_reading_carrier.py` | `CountReadingApproval` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R50 |
| 285 | `count_reading_carrier.py` | `CountReadingApproval` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R50 |
| 286 | `knowledge_auto_bundles.py` | `AutoCandidateScores` | `image_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R49 |
| 287 | `reference_image_channel.py` | `ImageChannelThresholds` | `min_cosine` | `1.0` | `ge=-1.0` | protocol-bound | keep | R49 |
| 288 | `requirement_ledger.py` | `<module>` | `_OptionalCountValue` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R50 |
| 289 | `requirement_ledger.py` | `<module>` | `_OptionalImageIndex` | `MAX_FIELD_IMAGE_INDEX` | `ge=1` | protocol-bound | keep | R50 |
| 290 | `requirement_ledger.py` | `LanguageCountRecord` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R50 |
| 291 | `requirement_ledger.py` | `LanguageCountRecord` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R50 |
| 292 | `requirement_ledger.py` | `LanguageImageRecord` | `index` | `MAX_FIELD_IMAGE_INDEX` | `ge=1` | protocol-bound | keep | R50 |
| 293 | `requirement_ledger.py` | `LanguageItemRecord` | `item` | `MAX_LEDGER_REQUIREMENTS` | `ge=0` | protocol-bound | keep | R50 |
| 294 | `test_ui/settings.py` | `UiSettings` | `port` | `65535` | `ge=1` | protocol-bound | keep | R51 |
| 295 | `visual_verifier.py` | `VerificationCountReading` | `value` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R50 |
| 296 | `visual_verifier.py` | `VerificationCountReading` | `value_high` | `MAX_FIELD_COUNT_VALUE` | `ge=0` | protocol-bound | keep | R50 |
| 297 | `config.py` | `CorrectionServiceSettings` | `sam_max_candidates` | `128` | `ge=1` | protocol-bound | keep | R52 |
| 298 | `knowledge_api.py` | `create_knowledge_app.list_records` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R53 |
| 299 | `knowledge_api.py` | `create_knowledge_app.list_regions` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R53 |
| 300 | `knowledge_api.py` | `create_knowledge_app.list_conflicts` | `-` | `record_scan_limit` | `ge=_MIN_PAGE_SIZE` | protocol-bound | keep | R53 |
| 301 | `config.py` | `ManagedImagesEditSettings` | `extension_fields` | `max_length=8` | - | protocol-bound | keep | R54 |
| 302 | `config.py` | `OpenAIImagesEditorSettings` | `extension_fields` | `max_length=8` | - | protocol-bound | keep | R55 |
| 303 | `config.py` | `KnowledgeServicePrincipalSettings` | `scopes` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_SCOPES)` | - | protocol-bound | keep | R56 |
| 304 | `config.py` | `KnowledgeAutoBundleBlobSettings` | `allowed_media_types` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)` | - | protocol-bound | keep | R57 |
| 305 | `config.py` | `CorrectionReferenceKnowledgeSettings` | `allowed_media_types` | `max_length=len(KNOWLEDGE_AUTO_BUNDLE_MEDIA_TYPES)` | - | protocol-bound | keep | R58 |
| 306 | `config.py` | `GenerationReferenceVerificationSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R59 |
| 307 | `config.py` | `GenerationConceptSelectionSettings` | `label` | `max_length=64` | - | protocol-bound | keep | R60 |
| 308 | `config.py` | `GenerationConceptSelectionSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R61 |
| 309 | `config.py` | `GenerationConceptSelectionSettings` | `prompt_id` | `max_length=128` | - | protocol-bound | keep | R62 |
| 310 | `config.py` | `GenerationConceptSelectionSettings` | `pick_relations` | `max_length=2` | - | protocol-bound | keep | R63 |
| 311 | `config.py` | `ModelMemoryConfirmerSettings` | `provider_id` | `max_length=64` | - | protocol-bound | keep | R64 |
| 312 | `config.py` | `ManagedServiceApiSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R65 |
| 313 | `config.py` | `VisionServiceSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R66 |
| 314 | `config.py` | `LocalEditorSettings` | `model_family` | `max_length=128` | - | artifact-bound | keep | R67 |
| 315 | `config.py` | `LocalEditorSettings` | `model_variant` | `max_length=128` | - | artifact-bound | keep | R67 |
| 316 | `config.py` | `LocalEditorSettings` | `model_task` | `max_length=128` | - | artifact-bound | keep | R67 |
| 317 | `config.py` | `LocalEditorSettings` | `model_primary_format` | `max_length=128` | - | artifact-bound | keep | R67 |
| 318 | `config.py` | `LocalEditorSettings` | `model_quantization_profile` | `max_length=128` | - | artifact-bound | keep | R68 |
| 319 | `config.py` | `LocalEditorSettings` | `negative_prompt` | `max_length=SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS` | - | protocol-bound | keep | R69 |
| 320 | `config.py` | `OpenAIImagesEditorSettings.reject_unsafe_raw_model_identity` | `-` | `max_length=128` | - | protocol-bound | keep | R70 |
| 321 | `config.py` | `EditorServiceSelectionSettings` | `model_id` | `max_length=128` | - | protocol-bound | keep | R71 |
| 322 | `config.py` | `SqliteSettings` | `sqlite_accepted_risk` | `max_length=1024` | - | protocol-bound | keep | R72 |
| 323 | `config.py` | `SqliteRuntimeIdentity` | `distribution_version` | `max_length=64` | - | safety-bound | keep | R73 |
| 324 | `config.py` | `SqliteRuntimeIdentity` | `sqlite_source_id` | `max_length=256` | - | safety-bound | keep | R73 |
| 325 | `config.py` | `SqliteRuntimeIdentity` | `accepted_risk` | `max_length=1024` | - | protocol-bound | keep | R74 |
| 326 | `config.py` | `RequirementPlannerSettings` | `chain` | `max_length=PLANNER_CHAIN_MAX_MEMBERS` | - | protocol-bound | keep | R75 |
| 327 | `config.py` | `KnowledgeImportSettings` | `allowed_media_types` | `max_length=32` | - | protocol-bound | keep | R76 |
| 328 | `config.py` | `KnowledgeEmbeddingSettings` | `query_prompt_name` | `max_length=64` | - | artifact-bound | keep | R77 |
| 329 | `config.py` | `KnowledgeEmbeddingSettings` | `document_prompt_name` | `max_length=64` | - | artifact-bound | keep | R78 |
| 330 | `config.py` | `KnowledgeEmbeddingSettings` | `modalities` | `max_length=4` | - | protocol-bound | keep | R79 |
| 331 | `config.py` | `KnowledgeEmbeddingSettings` | `allowed_image_media_types` | `max_length=8` | - | protocol-bound | keep | R80 |
| 332 | `config.py` | `KnowledgeApiSettings` | `development_actor_id` | `max_length=128` | - | protocol-bound | keep | R81 |
| 333 | `config.py` | `KnowledgeApiSettings` | `gateway_actor_id` | `max_length=128` | - | protocol-bound | keep | R82 |
| 334 | `config.py` | `CorrectionServiceSettings` | `service_id` | `max_length=128` | - | protocol-bound | keep | R83 |
| 335 | `config.py` | `CorrectionServiceSettings` | `development_actor_id` | `max_length=128` | - | protocol-bound | keep | R84 |
| 336 | `config.py` | `CorrectionServiceSettings` | `gateway_actor_id` | `max_length=128` | - | protocol-bound | keep | R84 |
| 337 | `config.py` | `SamCountRouteSettings` | `concept_provider_id` | `max_length=64` | - | protocol-bound | keep | R85 |
| 338 | `config.py` | `GenerationDinoClientSettings` | `model` | `max_length=256` | - | protocol-bound | keep | R86 |
| 339 | `config.py` | `GenerationCorrectionSettings` | `provider_profile_id` | `max_length=128` | - | protocol-bound | keep | R87 |
| 340 | `config.py` | `ConceptRetrievalClientSettings` | `base_url` | `max_length=2048` | - | safety-bound | keep | R88 |
| 341 | `config.py` | `ConceptRetrievalClientSettings` | `api_key_file` | `max_length=4096` | - | safety-bound | keep | R88 |
| 342 | `test_ui/settings.py` | `ProfileSettings` | `generator_id` | `max_length=128` | - | protocol-bound | keep | R89 |
| 343 | `test_ui/settings.py` | `ProfileSettings` | `aspect_ratio` | `max_length=32` | - | protocol-bound | keep | R90 |
| 344 | `test_ui/settings.py` | `ProfileSettings` | `size` | `max_length=32` | - | protocol-bound | keep | R91 |
| 345 | `test_ui/settings.py` | `ProfileSettings` | `edit_provider_profile_id` | `max_length=128` | - | protocol-bound | keep | R92 |
| 346 | `requirement_ledger.py` | `PlannerAttemptDetail` | `negative_target_from_repair` | `max_length=MAX_LEDGER_REQUIREMENTS` | - | protocol-bound | keep | R93 |
| 347 | `vlm_selection.py` | `SameIntentSettings` | `max_calls_per_job` | `CALL_LIMIT_STORAGE_BOUND` | `ge=1` | artifact-bound | keep | R5 |
| 348 | `named_edit_manifest.py` | `NamedEditSettings` | `approvals` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R94 |
| 349 | `named_edit_manifest.py` | `NamedEditManifest` | `jobs` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R94 |
| 350 | `codex_edit_verification.py` | `CodexIntakeIndex` | `rows` | `max_length=MAX_ENTRIES` | - | safety-bound | keep | R94 |
| 351 | `config.py` | `OcrCloudReaderSettings` | `max_calls` | `SQLITE_COUNT_LIMIT_MAX` | `ge=1` | artifact-bound | keep | R5 |
| 352 | `mistral_multimodal_embedding_artifacts.py` | `VerifiedMistralSnapshot.read` | `-` | `max_bytes=entry.size_bytes` | - | artifact-bound | keep | R95 |
| 353 | `mistral_multimodal_embedding_artifacts.py` | `_SnapshotManifest` | `archives` | `max_length=0` | - | artifact-bound | keep | R96 |
| 354 | `mistral_multimodal_embedding_artifacts.py` | `open_mistral_snapshot` | `encoded` | `max_bytes=_MAX_MANIFEST_BYTES` | - | safety-bound | keep | R97 |

## Reasons

| Id | Class | Rows | Reason |
|---|---|---|---|
| R1 | protocol-bound | 24 | count/coordinate grammar of the observation wire schema |
| R2 | protocol-bound | 17 | index or count field of an evidence record fixed by the qualification protocol |
| R3 | protocol-bound | 18 | seed range of the sampler or provider wire (signed 32/64-bit integer) |
| R4 | protocol-bound | 8 | TCP/UDP port range of the socket API (16-bit) |
| R5 | artifact-bound | 45 | SQLite INTEGER storage limit (signed 64-bit): the largest value the ledger column, count parameter or evidence integer can hold; not a deployment ceiling |
| R6 | protocol-bound | 6 | implementation capability stated in the source: the stage implements no more repair or retry than this, a larger value would be ignored |
| R7 | protocol-bound | 87 | mathematical or format domain of the quantity (unit interval, cosine, 8-bit value, quality scale, rubric scale) |
| R8 | protocol-bound | 15 | documented parameter range of the OpenAI-compatible, Gemini or Anthropic API |
| R9 | protocol-bound | 2 | int32 wire width of top_k on the narrowest supported runtime (llama.cpp int32_t, vlm_runtime.MAX_TOP_K); vLLM and SGLang take larger ints, so the shared bound is the narrowest |
| R10 | safety-bound | 2 | parser, archive or import bound that guards against hostile or corrupt input |
| R11 | protocol-bound | 1 | int32 argument width of the llama-server --main-gpu flag; no deployment choice is clamped |
| R12 | protocol-bound | 1 | queries one SAM request can carry (SamRequest.queries, versioned request schema); the service setting follows the wire, so a larger value could never be reached |
| R13 | protocol-bound | 3 | u32 length prefix of the worker frame protocol; the profile value is the guard on peer input |
| R14 | artifact-bound | 8 | property of the pinned model or provider model family |
| R15 | protocol-bound | 5 | item-count bound of a versioned wire or record schema (changing it needs a schema version) |
| R16 | protocol-bound | 1 | documented request limit of the provider API ("20MB", read as 20,000,000 bytes to fail closed) |
| R17 | protocol-bound | 1 | payload or pixel bound of a versioned wire contract between services |
| R18 | protocol-bound | 2 | text length of the concept wire request (CONCEPT_WIRE_TEXT_CHARACTERS_LIMIT); a unit test keeps it equal to the concept_pool_contracts bound |
| R19 | protocol-bound | 1 | seed range of the editor wire (EditRequest.seed) and of the placement record that stores it: a non-negative signed 64-bit integer; not the VLM sampler's int32 seed, which this field wrongly borrowed before A3 |
| R20 | protocol-bound | 3 | SAM wire bound of 128 candidates per query; the plural probe asks for one more as a sentinel and clamps at the wire, so the profile follows the wire |
| R21 | protocol-bound | 1 | implementation capability stated in the source: the stage implements no more repair or retry than this, a larger value would be ignored; the bound is the constant the stage itself checks (contracts.CONCEPT_SELECTION_REPAIR_CALLS) |
| R22 | protocol-bound | 1 | concept-pool-v1 wire carries at most MAX_WIRE_POOL_CONCEPTS concepts (256, pinned equal by a test); a larger pool limit could never be reached |
| R23 | protocol-bound | 1 | query characters of the knowledge auto-bundle request schema (named wire constant); the profile follows the wire |
| R24 | safety-bound | 1 | decompression-bomb bound on a reference decoded once before downscaling (_REFERENCE_DECODE_PIXELS_LIMIT; PM ruling, decision 462 spirit) |
| R25 | protocol-bound | 2 | fixed-width identifier or index field of an artifact name or record |
| R26 | protocol-bound | 1 | mathematical domain (PM ruling A3): a share of the job deadline in (0, 1]; above 1 no round could fit the job deadline, which the start rule already checks |
| R27 | artifact-bound | 1 | planner ledger vocabulary (PM ruling A3): requirement_ledger.py:458 refuses two attempts of one kind per provider and the stage labels every attempt after the first reevaluation, so a third local attempt cannot be recorded |
| R28 | protocol-bound | 1 | index or count field of an evidence record fixed by the qualification protocol (the planner attempt sequence PLANNER_ATTEMPT_PROTOCOL_LIMIT that the ledger and the profile requirement_planner.max_attempts share) |
| R29 | protocol-bound | 1 | count of the preservation goals of a pipeline input, fixed at 512 by the verifier chain (VerificationValidationContext, ResultGateInput, the visual verifier and the R1 manifests each bound it at 512); the intake keeps the same wire bound so a larger list is refused there and not by a later stage |
| R30 | protocol-bound | 1 | count of the preservation bindings of an editor request, MAX_BINDINGS (512), the same bound as the verification item list that the result gate reads; support assembly refuses a larger union by name before the request is built |
| R31 | artifact-bound | 2 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); the FLUX-only evidence record echoes the listener cap that the same constant bounds |
| R32 | artifact-bound | 2 | property of the pinned model or provider model family (FLUX2_KLEIN_MAX_REFERENCE_IMAGES, the BFL Klein card count; the FLUX-only HTTP evidence record echoes the same constant that the profile count is checked against) |
| R33 | protocol-bound | 1 | the live FLUX.2 smoke sends at most two cases in one native-list call (case_names has the same bound); the record mirrors that fixed scenario |
| R34 | protocol-bound | 2 | mathematical unit interval; the actual acceptance floor is required qualification fixture-plan configuration |
| R35 | artifact-bound | 1 | float cutoff arithmetic of a REAL ledger column: the integer is converted to a double, so the bound only keeps that conversion in range (an int above 2**1023 raises OverflowError); it is not the SQLite INTEGER limit and clamps no deployment value |
| R36 | protocol-bound | 1 | width of the licence identifier of the durable licence record (LicenceEntry, 512 characters); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R37 | protocol-bound | 1 | width of the rights holder of the durable licence record (LicenceEntry, 1,024 characters); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R38 | protocol-bound | 1 | count of the attribution duties of the durable licence record (LicenceEntry, 32 items); the generation reference record repeats it so a copy the record would refuse is refused at intake |
| R39 | safety-bound | 1 | authentication PIN policy bound |
| R40 | protocol-bound | 1 | mathematical domain of a percentile (0 to 100), not a deployment choice |
| R41 | artifact-bound | 1 | reference area of the pinned FLUX.2 Klein pipeline (FLUX_REFERENCE_MAX_PIXELS, decision 55); only the FLUX route downscales, a Qwen-Image reference is never resized |
| R42 | protocol-bound | 1 | length of an unlocated reply excerpt in a stored planner-attempt record: the reply schema already caps an excerpt at MAX_LEDGER_TEXT characters, so the record's length field cannot exceed what the parser accepts (the record keeps the length, never the text) |
| R43 | protocol-bound | 1 | index or count field of an evidence record fixed by the qualification protocol (union of the optional requirement ids and the optional preservation ids, each capped at MAX_GATE_REASONS in ResultGateInput) |
| R44 | protocol-bound | 1 | utilization fraction: it cannot exceed 1.0 (mathematical domain of the quantity); the lower bound 0.5 is checked next to it |
| R45 | protocol-bound | 2 | bytes per cache element: the widest floating-point element is 8 bytes (format domain of the quantity) |
| R46 | safety-bound | 1 | MAX_PROBE_INPUT_IMAGES: a reference-count probe never sends more input images than this safety constant in one request; the command line is tied to it |
| R47 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_REWRITE_CALLS, tied by test) |
| R48 | protocol-bound | 1 | implementation capability: the enhancer issues exactly one rewrite call and one ledger-extraction call and has no repair loop, so another value would misstate the call and time budget; the bound is the constant the call site uses (contracts.ENHANCER_LEDGER_CALLS, tied by test) |
| R49 | protocol-bound | 3 | Mathematical domain of a cosine similarity: its exact range is [-1, 1], independent of the configured quality threshold. |
| R50 | protocol-bound | 11 | Versioned planner/count reply parser bound, shared with its stored evidence record; constrains hostile field representations, not a deployment or model choice. |
| R51 | protocol-bound | 1 | TCP/UDP port is a 16-bit unsigned protocol field; the configured listener port must be representable. |
| R52 | protocol-bound | 1 | Mirrors the versioned SAM request wire bound (SamQuery.max_candidates le=128, sam3_contracts.py): the correction profile must not accept a value the SAM service refuses. |
| R53 | protocol-bound | 3 | Query parameter of a knowledge-store list endpoint whose upper bound is the validated profile value KnowledgeApiSettings.record_scan_limit (a variable, not a source literal; the scanner matches the keyword); the profile value itself is bounded by SQLITE_COUNT_LIMIT_MAX. |
| R54 | protocol-bound | 1 | ImagesEditExtensionField is seed or strength; the owner refuses duplicates, so the two-symbol extension wire cannot exceed eight entries. Governing consumer: config.py:2663,2686-2688. |
| R55 | protocol-bound | 1 | The same two-symbol ImagesEditExtensionField wire and duplicate refusal govern the external endpoint. Governing consumer: config.py:2663,4278-4279. |
| R56 | protocol-bound | 1 | Unique scopes must be a subset of the exact receiver route scope vocabulary; its cardinality is the ceiling. Governing consumer: config.py:314-327,6745-6749; knowledge_service_identity.py:76,108. |
| R57 | protocol-bound | 1 | Unique media types must be a subset of the three raster decode media types; its cardinality is the ceiling. Governing consumer: config.py:328,6772-6776; knowledge_auto_bundles.py:282-284. |
| R58 | protocol-bound | 1 | The client rejects duplicates and anything outside the same three-type raster wire domain. Governing consumer: config.py:328,8697-8702; auto_reference_client.py:234. |
| R59 | protocol-bound | 1 | profile_provider_id admits only local, claude or gemini; every legal wire symbol is shorter than 64 characters. Governing consumer: config.py:9034-9040; vlm_provider_ids.py:31-35,82-93. |
| R60 | protocol-bound | 1 | The label must equal evidence_class_of(provider_id), a closed evidence vocabulary whose longest value fits 64 characters. Governing consumer: config.py:9165-9169; concept_selection_schema.py:54-66,186-194. |
| R61 | protocol-bound | 1 | profile_provider_id admits only the three explicit provider wire symbols, all shorter than 64 characters. Governing consumer: config.py:9140-9142; vlm_provider_ids.py:31-35,82-93. |
| R62 | protocol-bound | 1 | resolve_prompt accepts only the registered prompt ids, each shorter than 128 characters, and checks its exact digest. Governing consumer: config.py:9204; concept_selection_prompts.py:354-368,386-399. |
| R63 | protocol-bound | 1 | The parser accepts only (), (same,) or (same,narrower), depending on prompt kind; no legal relation tuple exceeds two. Governing consumer: config.py:9204; concept_selection_prompts.py:34,371-383. |
| R64 | protocol-bound | 1 | profile_provider_id admits only the three explicit provider wire symbols, all shorter than 64 characters. Governing consumer: config.py:10691-10696; vlm_provider_ids.py:31-35,82-93. |
| R65 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:1058-1061 service-id grammar; contracts.py:82-88 RegistryId used in service evidence |
| R66 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:1292-1295 service-id grammar; contracts.py:82-88 RegistryId |
| R67 | artifact-bound | 4 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:3221-3290,3627-3642 approved Qwen/FLUX component and safetensors package identities; fixed family/variant/task/format strings |
| R68 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. editor_package_identity.py:107 quantization_profile width128; config.py:3221-3290,3627-3642 approved package identities |
| R69 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. local_editor.py:315-324 Sdxl backend rejects negative_prompt above SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS |
| R70 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. images_edit_endpoint.py:100,295-304 model multipart field byte bound; openai_transport_safety.py:25-35 identifier parser |
| R71 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:14376-14389 route model binding; OpenAIImagesEditorSettings.model / images_edit_endpoint.py:100,295-304 (128); editor_package_identity.py:113 package model id |
| R72 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. sqlite_driver.py:58-65 SqlitePolicy accepted-risk ASCII parser refuses above 1024 |
| R73 | safety-bound | 2 | PM ruling C4A-UPSTREAM-01(b): bounded parsing of runtime-generated non-choice metadata. Producer: sqlite_driver.py:122,129,172-200; gemini_smoke.py:444-446,574-576. |
| R74 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. sqlite_driver.py:58-65 same SqlitePolicy parser; config.py:5118-5119 runtime identity validates it |
| R75 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:5023-5040 PLANNER_CHAIN_COMBINATIONS; :5524-5529 rejects unsupported sequences, at most two members |
| R76 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:308-310 five implemented MIME types; :5727-5734 unique subset validator |
| R77 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:96-102,208-211 immutable embeddinggemma2 query prompt-name allowlist |
| R78 | artifact-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:96-102,208-211 immutable embeddinggemma2 document prompt-name allowlist |
| R79 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:235-243 unique text/image modalities, at most two |
| R80 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. embedding_families.py:105-106,280-283 unique subset of PNG/JPEG/WebP, at most three |
| R81 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. knowledge_contracts.py:452 actor_id RegistryId; contracts.py:82-88 width128; config.py:6693-6698 development-actor grammar |
| R82 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. config.py:751-777 gateway-actor grammar; knowledge_contracts.py:452 actor_id RegistryId / contracts.py:82-88 |
| R83 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. correction_http_client.py:133 expected_service_id width128; contracts.py:82-88 and r1_cli_manifests.py:90 service_id RegistryId |
| R84 | protocol-bound | 2 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): correction_jobs_api.py:1791-1796 / correction_production.py:299-303 forwards the actor; correction_jobs.py:877,97,5517-5519 validates actor_id with the 128-character identifier grammar. |
| R85 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. vlm_provider_ids.py:31-35 closed provider ids; config.py:8033-8037 profile_provider_id normalizer |
| R86 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. dino_server.py:80 request.model width256; ocr_contracts.py:76 inherited text-reader request.model width256 |
| R87 | protocol-bound | 1 | C4a QA F1/F2; PM ruling C4A-MIXED-02 (replaces 01, pending user review): retained consumer constraint. contracts.py:330 CorrectionRequest.provider_profile_id uses RegistryId from :82-88 (128) |
| R88 | safety-bound | 2 | orphan client schema, no constructor (src/image_correction/config.py:11120; src/image_correction/concept_retrieval_client.py:30,63,69; grep src/ scripts/ tools/); retained safety-bound by PM closeout ruling. |
| R89 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:54,145-148 generator-id grammar (64); run_generation_e2e.py:352 (128); shared GENERATOR_ID_PATTERN and RegistryId at load |
| R90 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:127 aspect-ratio four-digit grammar; run_generation_e2e.py:386-389 fullmatch; shared ASPECT_RATIO_PATTERN at load |
| R91 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. generation_registry.py:128 size four-digit grammar; run_generation_e2e.py:391 fullmatch; shared SIZE_PATTERN at load |
| R92 | protocol-bound | 1 | C4a QA F1/F2: protocol-bound plan constraint. contracts.py:82-88 RegistryId (128); run_generation_e2e.py:424-428 consumer TypeAdapter; shared RegistryId at load |
| R93 | protocol-bound | 1 | The repair evidence records at most one index per entry of the bounded first planner reply (decision 795). |
| R94 | safety-bound | 3 | The registered edit document reuses the source approval parser's 1000-entry intake limit. |
| R95 | artifact-bound | 1 | The exact member length comes from the authenticated snapshot manifest and bounds the member read. |
| R96 | artifact-bound | 1 | The reviewed unpacked Mistral snapshot manifest explicitly excludes archive members from its authenticated file inventory. |
| R97 | safety-bound | 1 | Bounds untrusted manifest allocation before JSON decode and pinned digest validation. |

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
