# R3-CONFIG-CLEANUP: inventory of the other numeric bounds and defaults (A4; decisions 315, 457)

Generated from `tests/support/bound_scope_inventory.json` (the reviewed source of truth) by `tests/support/bound_scope_inventory.py`; `tests/unit/test_bound_scope_ratchet.py` fails when this table, the JSON and the scan (`tests/support/bound_scan.py`) disagree. Edit the JSON, then regenerate this file; never edit the table by hand. The `le=` caps of `src/image_correction` are in `R3_CONFIG_CLEANUP_LE_INVENTORY.md`.

Total: **57** rows. Kinds: src-lt 28, scripts-cap 9, default-number 20. Classes: protocol-bound 50, safety-bound 4, test-only 3.

Kinds: `src-lt` is an `lt=` in `src/image_correction`; `scripts-cap` an `le=`/`lt=` in `scripts/`; `default-number` a numeric `Field(default=N)` (a hidden default of a validated model). Every other bound or default of these kinds was dropped or moved to the profile in A4.

## Rows

| # | Kind | File | Scope | Field | Bound | Class | Reason |
|---|---|---|---|---|---|---|---|
| 1 | src-lt | `b3_cluster_smoke.py` | `QualificationSettings` | `strength` | `lt=1` | protocol-bound | Editor strength is the denoising fraction of the provider-neutral edit contract, defined on the open interval (0, 1); 1 is not a valid strength on the wire. |
| 2 | src-lt | `b3_cluster_smoke.py` | `EditorProbeSettings` | `strength` | `lt=1` | protocol-bound | Editor strength is the denoising fraction of the provider-neutral edit contract, defined on the open interval (0, 1); 1 is not a valid strength on the wire. |
| 3 | src-lt | `config.py` | `LocalEditorSettings` | `reference_max_aspect_error` | `lt=1` | protocol-bound | Relative-error tolerance of an aspect ratio: a tolerance of 1 or more would accept any shape, so the exclusive 1 is the mathematical limit of the measure. |
| 4 | src-lt | `config.py` | `LocalEditorSettings` | `strength` | `lt=1` | protocol-bound | Editor strength is the denoising fraction of the provider-neutral edit contract, defined on the open interval (0, 1); 1 is not a valid strength on the wire. |
| 5 | src-lt | `config.py` | `OpenAIImagesEditorSettings` | `reference_max_aspect_error` | `lt=1` | protocol-bound | Relative-error tolerance of an aspect ratio: a tolerance of 1 or more would accept any shape, so the exclusive 1 is the mathematical limit of the measure. |
| 6 | src-lt | `config.py` | `RequirementPlannerSettings` | `max_uncovered_unit_fraction` | `lt=1` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 7 | src-lt | `config.py` | `AutomaticAddSettings` | `min_area_fraction` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 8 | src-lt | `config.py` | `CountVerifierQualificationSettings` | `confidence` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 9 | src-lt | `config.py` | `PreservationMetricCalibrationSettings` | `max_miss_rate_upper_bound` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 10 | src-lt | `config.py` | `PreservationMetricCalibrationSettings` | `confidence` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 11 | src-lt | `config.py` | `PlacementPlanningSettings` | `min_box_area_fraction` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 12 | src-lt | `config.py` | `GenerationOutputSizeSettings` | `max_aspect_error` | `lt=1.0` | protocol-bound | Relative-error tolerance of an aspect ratio: a tolerance of 1 or more would accept any shape, so the exclusive 1 is the mathematical limit of the measure. |
| 13 | src-lt | `config.py` | `GenerationReferenceSendSettings` | `max_aspect_error` | `lt=1.0` | protocol-bound | Relative-error tolerance of an aspect ratio: a tolerance of 1 or more would accept any shape, so the exclusive 1 is the mathematical limit of the measure. |
| 14 | src-lt | `count_qualification.py` | `TrialRow` | `index` | `lt=MAX_CLAIMS_PER_CASE` | protocol-bound | Zero-based record index below the wire collection bound named in the bound (the bound is the length limit of the list the index points into). |
| 15 | src-lt | `count_qualification.py` | `Thresholds` | `confidence` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 16 | src-lt | `deterministic_composite.py` | `CompositeProvenance` | `sent_scale_x` | `lt=1` | protocol-bound | sent_scale is the factor of a recorded downscale; the record exists only when the reference was reduced, so a factor of 1 or more is not a downscale. |
| 17 | src-lt | `deterministic_composite.py` | `CompositeProvenance` | `sent_scale_y` | `lt=1` | protocol-bound | sent_scale is the factor of a recorded downscale; the record exists only when the reference was reduced, so a factor of 1 or more is not a downscale. |
| 18 | src-lt | `editor_contracts.py` | `EditRequest` | `strength` | `lt=1` | protocol-bound | Editor strength is the denoising fraction of the provider-neutral edit contract, defined on the open interval (0, 1); 1 is not a valid strength on the wire. |
| 19 | src-lt | `editor_contracts.py` | `ReferenceInputProvenance` | `order_index` | `lt=MAX_REFERENCES` | protocol-bound | Zero-based record index below the wire collection bound named in the bound (the bound is the length limit of the list the index points into). |
| 20 | src-lt | `entailment_check.py` | `FloorFitSettings` | `floor_margin` | `lt=1` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 21 | src-lt | `image_transfer.py` | `ImageTransferSettings` | `max_aspect_error` | `lt=1` | protocol-bound | Relative-error tolerance of an aspect ratio: a tolerance of 1 or more would accept any shape, so the exclusive 1 is the mathematical limit of the measure. |
| 22 | src-lt | `preservation_label_kit.py` | `RouteRound` | `evaluation_fraction` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 23 | src-lt | `preservation_label_kit.py` | `LabelRoundConfig` | `confidence` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 24 | src-lt | `preservation_metric.py` | `PreservationMetricParameters` | `registration_trim_fraction` | `lt=0.5` | protocol-bound | Trimmed-estimator fraction cut from each tail: 0.5 per tail would discard every sample, so the exclusive 0.5 is the mathematical limit. |
| 25 | src-lt | `preservation_metric.py` | `PreservationMetricParameters` | `colour_fit_trim_fraction` | `lt=0.5` | protocol-bound | Trimmed-estimator fraction cut from each tail: 0.5 per tail would discard every sample, so the exclusive 0.5 is the mathematical limit. |
| 26 | src-lt | `reference_downscale.py` | `ReferenceAspectRefusalRecord` | `tolerance` | `lt=1` | protocol-bound | Relative-error tolerance of an aspect ratio: a tolerance of 1 or more would accept any shape, so the exclusive 1 is the mathematical limit of the measure. |
| 27 | src-lt | `reviewed_placement.py` | `SourceInstanceAttestation` | `existing_index` | `lt=MAX_EXISTING_INSTANCES` | protocol-bound | Zero-based record index below the wire collection bound named in the bound (the bound is the length limit of the list the index points into). |
| 28 | src-lt | `sam_count_sweep_profile.py` | `<module>` | `Threshold` | `lt=1.0` | protocol-bound | Open unit-interval domain: the value is a probability, confidence level, score threshold or fraction of an area, so 1 is the mathematical limit and a bound of 1 or more has no meaning. |
| 29 | scripts-cap | `scripts/r3_e2e/generate_count_sets.py` | `Defaults` | `cool_below_celsius` | `le=100` | protocol-bound | Celsius scale limit of the GPU cool-down gauge: a threshold above the boiling point of water is not a temperature reading of the device; the value itself is configured. |
| 30 | scripts-cap | `scripts/r3_e2e/generate_count_sets.py` | `Defaults` | `reseed_stride` | `le=MAX_SEED` | protocol-bound | Seed wire range of the generator contract (MAX_SEED/SEED_MAX); the seed value itself is configured. |
| 31 | scripts-cap | `scripts/r3_e2e/generate_count_sets.py` | `CycleImage` | `planned_count` | `le=COUNT_VALUE_MAX` | protocol-bound | Count value range of the count-set schema (COUNT_VALUE_MAX); the planned counts themselves are configured. |
| 32 | scripts-cap | `scripts/r3_e2e/generate_count_sets.py` | `CycleImage` | `seed` | `le=MAX_SEED` | protocol-bound | Seed wire range of the generator contract (MAX_SEED/SEED_MAX); the seed value itself is configured. |
| 33 | scripts-cap | `scripts/r3_e2e/generate_count_sets.py` | `EditSource` | `start_count` | `le=COUNT_VALUE_MAX` | protocol-bound | Count value range of the count-set schema (COUNT_VALUE_MAX); the planned counts themselves are configured. |
| 34 | scripts-cap | `scripts/r3_e2e/generate_count_sets.py` | `EditSource` | `seed` | `le=MAX_SEED` | protocol-bound | Seed wire range of the generator contract (MAX_SEED/SEED_MAX); the seed value itself is configured. |
| 35 | scripts-cap | `scripts/r3_e2e/tool_config.py` | `CollectorConfig` | `page_size` | `le=COMMONS_MAX_PAGE_SIZE` | protocol-bound | Documented maximum page size of the provider API; a larger request is refused by the provider. |
| 36 | scripts-cap | `scripts/r3_e2e/tool_config.py` | `CollectorConfig` | `openverse_page_size` | `le=OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE` | protocol-bound | Documented maximum page size of the provider API; a larger request is refused by the provider. |
| 37 | scripts-cap | `scripts/r3_e2e/tool_config.py` | `ReviewConfig` | `sample_seed` | `le=SEED_MAX` | protocol-bound | Seed wire range of the generator contract (MAX_SEED/SEED_MAX); the seed value itself is configured. |
| 38 | default-number | `b3_cluster_smoke.py` | `ServiceCheck` | `samples` | `default=0` | protocol-bound | Counter or measured figure set by the code that produces the record; it is evidence, not a profile value, and 0 is the initial state. |
| 39 | default-number | `config.py` | `CorrectionPreservationSettings` | `mask_dilation_px` | `default=0` | protocol-bound | Neutral zero (no dilation, no changed pixels) of a record or of an optional step; the configured value is carried explicitly wherever the step is enabled. |
| 40 | default-number | `correction_jobs.py` | `CorrectionStoreLimits` | `handoff_max_attempts` | `default=3` | test-only | Every src and scripts constructor passes the field explicitly from the validated profile (AST guard in the ratchet test); the default serves only test fixtures. |
| 41 | default-number | `correction_jobs.py` | `CorrectionStoreLimits` | `handoff_retry_backoff_seconds` | `default=0.05` | test-only | Every src and scripts constructor passes the field explicitly from the validated profile (AST guard in the ratchet test); the default serves only test fixtures. |
| 42 | default-number | `deterministic_composite.py` | `CompositeProvenance` | `mask_dilation_px` | `default=0` | protocol-bound | Neutral zero (no dilation, no changed pixels) of a record or of an optional step; the configured value is carried explicitly wherever the step is enabled. |
| 43 | default-number | `deterministic_composite.py` | `CompositeProvenance` | `dilation_band_pixels` | `default=0` | protocol-bound | Neutral zero (no dilation, no changed pixels) of a record or of an optional step; the configured value is carried explicitly wherever the step is enabled. |
| 44 | default-number | `deterministic_composite.py` | `CompositeProvenance` | `dilation_band_changed_pixels` | `default=0` | protocol-bound | Neutral zero (no dilation, no changed pixels) of a record or of an optional step; the configured value is carried explicitly wherever the step is enabled. |
| 45 | default-number | `generation_references.py` | `GenerationReferenceVerificationRecord` | `max_refills` | `default=0` | protocol-bound | Neutral zero (no dilation, no changed pixels) of a record or of an optional step; the configured value is carried explicitly wherever the step is enabled. |
| 46 | default-number | `knowledge_production.py` | `_ProductionState` | `indexed_records` | `default=0` | protocol-bound | Counter or measured figure set by the code that produces the record; it is evidence, not a profile value, and 0 is the initial state. |
| 47 | default-number | `knowledge_production.py` | `_ProductionState` | `skipped_rights_class` | `default=0` | protocol-bound | Counter or measured figure set by the code that produces the record; it is evidence, not a profile value, and 0 is the initial state. |
| 48 | default-number | `prompts.py` | `PromptParseLimits` | `max_characters` | `default=65536` | safety-bound | Backstop of the prompt text parser against hostile or corrupt prompt files (characters, UTF-8 bytes, nesting, nodes); not a deployment choice. |
| 49 | default-number | `prompts.py` | `PromptParseLimits` | `max_utf8_bytes` | `default=262144` | safety-bound | Backstop of the prompt text parser against hostile or corrupt prompt files (characters, UTF-8 bytes, nesting, nodes); not a deployment choice. |
| 50 | default-number | `prompts.py` | `PromptParseLimits` | `max_nesting` | `default=32` | safety-bound | Backstop of the prompt text parser against hostile or corrupt prompt files (characters, UTF-8 bytes, nesting, nodes); not a deployment choice. |
| 51 | default-number | `prompts.py` | `PromptParseLimits` | `max_nodes` | `default=4096` | safety-bound | Backstop of the prompt text parser against hostile or corrupt prompt files (characters, UTF-8 bytes, nesting, nodes); not a deployment choice. |
| 52 | default-number | `requirement_ledger.py` | `PlannerAttemptEvidence` | `unmatched_excerpt_count` | `default=0` | protocol-bound | Counter or measured figure set by the code that produces the record; it is evidence, not a profile value, and 0 is the initial state. |
| 53 | default-number | `requirement_ledger.py` | `PlannerAttemptEvidence` | `uncovered_word_segment_count` | `default=0` | protocol-bound | Counter or measured figure set by the code that produces the record; it is evidence, not a profile value, and 0 is the initial state. |
| 54 | default-number | `sam3_contracts.py` | `SamQuery` | `max_candidates` | `default=32` | protocol-bound | Wire default of the SAM 3 request schema candidate count; every request carries its own value and the profile bounds it. |
| 55 | default-number | `visual_verifier.py` | `VisualVerifierSettings` | `max_response_bytes` | `default=1048576` | test-only | Every src and scripts constructor passes the field explicitly from the validated profile (AST guard in the ratchet test); the default serves only test fixtures. |
| 56 | default-number | `visual_verifier.py` | `VisualVerifierSettings` | `max_prompt_bytes` | `default=294912` | protocol-bound | Equals PromptBudget().max_total_bytes (tie test): the verifier prompt cannot exceed the prompt budget of the VLM contract, so the default is the contract value. |
| 57 | default-number | `visual_verifier.py` | `VisualVerifierSettings` | `max_images` | `default=66` | protocol-bound | Equals 2 plus the reference limit of the request schema (tie test): the verifier sees the source, the candidate and at most the wire maximum of references. |

## Sample opened in full (class-by-class verification)

Every row of these kinds was classified from its declaration; the declarations below were additionally opened with their callers and tests to confirm the reason:

- `EditRequest.strength`
- `QualificationSettings.strength`
- `EditorProbeSettings.strength`
- `LocalEditorSettings.strength`
- `FloorFitSettings.floor_margin`
- `Threshold (sam_count_sweep_profile)`
- `CompositeProvenance.sent_scale_x`
- `AutomaticAddSettings.min_area_fraction`
- `PlacementPlanningSettings.min_box_area_fraction`
- `RequirementPlannerSettings.max_uncovered_unit_fraction`
- `CorrectionStoreLimits.handoff_max_attempts`
- `VisualVerifierSettings.max_prompt_bytes`
