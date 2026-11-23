# T93-RATCHET evidence, slice 4C-runtime-06 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (`sha256sum` this turn). Assigned 100, completed (one class or `dead (confirmed)`) 100, pending 0 rows (one pending *site* in `Unregistered sites`, U17). Status counts measured by script: 97 `unregistered`, 1 `changed` (row 15), 2 `dead` (rows 31, 53). Keys drop `src/image_correction/`; the digest column is the first 8 hex characters of the manifest digest. The 32 owner files run `observation_audit` to `reference_retrieval`. Each class comes from the source statement and its consumer. No source, test or registry change.

**PM rulings applied** (texts at the top of the earlier evidence files): R-W, R-K4, R-SW, R-U13X, R-POLL, R-OVH, R-MEAS, R-PATH, R-DOCS2, R-X33, R-LANG, R-576 and R-SIGMA (applied in the 4C-runtime-04 file, row 100). Decision 576 (no word list or per-language rule in `src/`) was checked on every row: the English tokens are machine enum values, wire keys, labels and the compiler's own tag text (row 94); nothing matches a user-language word. Row 24 (Hangul filler letters) is the one script-specific set; measured against the committed Unicode table it is exactly the Default_Ignorable letters (below), so it stays `protocol-bound`.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No manifest row is `configurable` (each is a source vocabulary, a strict schema, a label or a wire/artifact identity), so no producer chain or override test is owed. The 14 defect sites and 2 defect path allowlists in `Unregistered sites` name the wrong result and the repair for slice 4E.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of the 4A fix round 610882bd); the e855bceb gate verified the manifest and the scanned source is unchanged since. Key, line and digest are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed.
- No `image_correction` import probe; no network, no test, no mutant. External documents named in comments (OpenAI Images Edit mask convention, Surya `STRIP_TAGS`, `proc_pid_status(5)`, Diffusers scalar bounds, the Qwen3-VL-Embedding card script) were not re-fetched: `unmeasured`. Not read: `PlacementLimits` and `PlacementPlanningSettings` beyond `config.py:9791-9799`; the pinned `.safetensors` headers (no `models/` read).

## Method and measured results (scratch `.tmp/t93r06/`, project `.venv` CPython, stdlib `ast`, `re`, `json`, `os`, `unicodedata`; deleted at handoff)

- **Rows:** a script printed the AST assignment at each manifest line: 98 live rows found at their line (0 `NOT FOUND`), 2 dead rows have no line. Row kinds (counted by script from the key names): 52 `model_config`, 28 enum members, 17 module constants, 1 class field, 2 dead; 52 + 28 + 17 + 1 + 2 = 100. The Rows table lines and digest prefixes were produced from the manifest by script (`.tmp/t93r06/digests.py`).
- **Consumers:** a word-boundary scan over 1,919 `.py` files of `src/image_correction`, `scripts`, `tests`, `tools` counted references per name (`Class.MEMBER` for enum members, the class name for `model_config`). "s/t" below = references in `src` / in `scripts`, `tests`, `tools`. A shared class name (`_Model`, `_Wire`) counts every class of that name.
- **Unicode measurement (row 24):** `knowledge_unicode.py` (stdlib only, loaded by path) holds `DEFAULT_IGNORABLE_RANGES` of Unicode 15.0.0 (`UNICODE_TABLE_VERSION` 15.0.0 = `unicodedata.unidata_version`). Over all code points with `unicodedata.category` starting `L` or `N` and `is_default_ignorable` true: exactly U+115F, U+1160, U+3164, U+FFA0 (all `Lo`); the source set (`placement_verification.py:350`) is the same four (set equality `True`).
- **Numbers:** `configs/qwen21-package.example.json` 674 bytes and `qwen21-package.bootstrap.example.json` 672 bytes (`ls -l`) against `MAX_QWEN21_PROFILE_BYTES` 16,384 (24.3 times). `MAX_REPLY_BOXES` 64 against a canonical box of at most 22 bytes (`automatic_placement.py:79`). Python `str.lower` is context-sensitive after a cased letter for one code point only: U+03A3 (scan of all code points).

## Census (counted by script from the Rows table below; reconciles with the 100 manifest rows)

Counted by `.tmp/t93r06/census.py` over the Rows table (result repeated here): protocol-bound 95, artifact-bound 3 (rows 7, 75, 76), `dead (confirmed)` 2 (rows 31, 53), safety-bound 0, defect 0, test-only 0, configurable 0, pending 0 (95 + 3 + 2 = 100; manifest rows 100).

Status to class: `unregistered` 97 = protocol-bound 94 + artifact-bound 3; `changed` 1 = protocol-bound 1 (row 15, registry class unchanged, entries 1 to 2); `dead` 2 = `dead (confirmed)` 2. 94 + 3 + 1 + 2 = 100.

## Shared reasons

| ID | Reason |
| --- | --- |
| Z-M | `model_config = ConfigDict(extra="forbid", frozen=True, ...)` of a strict schema model: unknown fields refused, instance immutable (`hide_input_in_errors`, `allow_inf_nan=False`, `strict=True`, `populate_by_name=True`, `str_strip_whitespace`, `arbitrary_types_allowed` where listed). Schema behaviour, no value, no width. `protocol-bound`. |
| Z1 | Closed vocabulary or a member of one: a `StrEnum` or `Final` string compared, parsed or serialized in this repository; producer and consumer agree by the reference scan and the typed field refuses any other string. No user-language word is interpreted. `protocol-bound`. |

## Rows

| # key | Line, digest | Prior | Consumer and contract | Class | Reason / next action |
| --- | --- | --- | --- | --- | --- |
| 1. observation_audit::_PlacementWire.model_config | 2255, 60191993 | unregistered | `_PlacementWire` 7/0 | protocol-bound | Z-M (`strict`) |
| 2. observation_verify::OTHER_KEY | 78, 9a56c16e | unregistered | `observation_verify.py:349` `properties[OTHER_KEY]` of the verifier reply schema, `:740` read; 3/35 | protocol-bound | Z1; JSON key of the reply schema |
| 3. observation_verify::_NO_DAMAGE | 124, f7d7291c | unregistered | `:355` enum `[_NO_DAMAGE, _DAMAGE]` (`:125`) of the `other.answer` field, `:743` membership test of the reply | protocol-bound | Enum answer string of the model reply schema; compared only with the reply value, never with user text (decision 576 checked) |
| 4. ocr_contracts::OcrResponse.model_config | 173, ad965121 | unregistered | 12/18 | protocol-bound | Z-M (`strict`, `populate_by_name`) |
| 5. ocr_contracts::OcrResponse.schema_ | 167, 2c6f1f63 | unregistered | `Literal["ocr-v1"]` alias `schema`; `WIRE_VERSION` `ocr_contracts.py:30`; 2/2 | protocol-bound | Schema identifier of the `ocr-v1` wire, refused on mismatch |
| 6. ocr_contracts::_Wire.model_config | 70, 338493a8 | unregistered | `_Wire` 8/0 | protocol-bound | Z-M (`strict`, `allow_inf_nan=False`) |
| 7. ocr_text::MARKUP_TAG | 38, d5869cd6 | unregistered | `ocr_text.py:61` `plain_text` removes the matches from Surya output; 7 entries: `br u del mark i b sup sub math`; `requirements-ocr-surya.txt:13` pins `surya-ocr==0.17.1` | artifact-bound | Comment `:36-37`: the tags Surya's recognition postprocessing emits (`surya/recognition/util.py` `STRIP_TAGS` plus the math wrapper); only these are removed, `x < y` and `&amp;` stay (docstring `:9-11`). Pinned reader version read in the requirements file; the installed Surya source was not re-read (`unmeasured`) |
| 8. openai_embeddings::EmbeddingProbeEvidence.model_config | 175, 87c05d9a | unregistered | 10/18 | protocol-bound | Z-M |
| 9. openai_embeddings::EmbeddingRoleObservation.model_config | 251, 87c05d9a | unregistered | 4/3 | protocol-bound | Z-M |
| 10. openai_embeddings::EmbeddingRoleProbeEvidence.model_config | 281, 87c05d9a | unregistered | 13/10 | protocol-bound | Z-M |
| 11. openai_embeddings::OpenAIEmbeddingConfig.model_config | 75, 75599e0d | unregistered | 32/26 | protocol-bound | Z-M (`allow_inf_nan=False`) |
| 12. openai_images_editor::ManagedListenerBudget.model_config | 208, fab67978 | unregistered | 12/4 | protocol-bound | Z-M |
| 13. openai_images_editor::OpenAIImagesEditCapabilityEvidence.model_config | 244, fab67978 | unregistered | 24/26 | protocol-bound | Z-M |
| 14. openai_images_editor::OpenAIImagesEditConfig.model_config | 457, 8714f336 | unregistered | 26/22 | protocol-bound | Z-M (`allow_inf_nan=False`) |
| 15. openai_images_editor::_MASK_CONVENTIONS | 137, fa8cbe5a | changed (registry: protocol-bound, 1 entry; now 2) | `openai_images_editor.py:1762` `convention=_MASK_CONVENTIONS[evidence.mask_encoding]` (capability evidence text), `:1822` membership test of the route's encoding; 3/0 | protocol-bound | Keys `openai_alpha`, `binary` are the two members of `ImagesEditMaskEncoding` that transport a mask (`config.py:2670`, `images_edit_endpoint.py:74` `Literal["openai_alpha","binary","none"]`); `none` is refused before the lookup (`:1820-1821`), so the table covers every transporting member. Values are human-readable convention text recorded in evidence, not matched. The OpenAI alpha convention itself: `unmeasured` (not re-fetched) |
| 16. orchestration::ArtifactKind.DIAGNOSTIC | 76, 56a521a1 | unregistered | `Artifact.kind: ArtifactKind` (`orchestration.py:106`), `isinstance` check `:123`; 0 src references to this member, 4 in `tests/unit/test_orchestration.py:150-184` | protocol-bound | Z1; closed role vocabulary. Observation: no src producer emits `DIAGNOSTIC` (only the test does); the member is accepted vocabulary, not a value |
| 17. orchestration::JobState.CANCELLED | 40, 54a0b73f | unregistered | transition table `orchestration.py:223-`; 7/2 | protocol-bound | Z1 |
| 18. orchestration::JobState.COMPLETED | 39, 7ea713e0 | unregistered | `is_terminal`; 2/8 | protocol-bound | Z1 |
| 19. orchestration::JobState.CREATED | 32, 2fc5a2c5 | unregistered | `orchestration.py:223` transition source, `:261` initial state; 2/0 | protocol-bound | Z1 |
| 20. orchestration::JobState.FAILED | 38, 4a255dcd | unregistered | 4/2 | protocol-bound | Z1 |
| 21. orchestration::JobState.QUEUED | 33, 18f6db43 | unregistered | 5/2 | protocol-bound | Z1 |
| 22. orchestration::JobState.RUNNING | 34, 17f1e271 | unregistered | 3/5 | protocol-bound | Z1 |
| 23. orchestration::JobState.UNSUPPORTED | 37, 61c2840d | unregistered | 4/3 | protocol-bound | Z1; terminal state of the application state machine (`:28-41`) |
| 24. placement_verification::_IGNORABLE_LETTERS | 350, 2b93158e | unregistered | `placement_verification.py:357` `_has_text`: a character counts as text if its category starts `L` or `N` and it is not in the set | protocol-bound | **R-SIGMA test, third branch not met:** the set equals the Default_Ignorable_Code_Point letters exactly (measured: U+115F, U+1160, U+3164, U+FFA0, all `Lo`; set equality `True`; Unicode 15.0.0). No Hangul word or rule; the property is defined by Unicode, not by a language. Observation (N-i): `knowledge_unicode.is_default_ignorable` (`:677`, used by `knowledge_auto_bundles.py:1543`) already answers the same question; the local set is a second copy (drift risk, 4E may import it; no class change) |
| 25. planner_attribution::ESCALATION_SCOPE | 40, 78060550 | unregistered | `planner_attribution.py` attempt scope label; 3/0 | protocol-bound | Z1; wire label of the stored attribution (comment `:33-37`) |
| 26. planner_attribution::LABEL_MIXED | 42, 1ac32726 | unregistered | member of `PLANNER_PROVIDER_LABELS` (`:45-50`); 3/0 | protocol-bound | Z1 |
| 27. planner_attribution::LABEL_NONE | 43, b9b71cdc | unregistered | same tuple; 3/0 | protocol-bound | Z1 |
| 28. planner_attribution::UNCLASSIFIED_LABEL | 41, 0ac7ddbe | unregistered | same tuple and the fixed label of an id outside the vocabulary (`:36-37`); 5/0 | protocol-bound | Z1 |
| 29. planner_attribution::_MODEL | 79, fb7a0ffd | unregistered | `LedgerCause` value `"model"` (`:31-32`); 19/44 (name shared) | protocol-bound | Z1; ledger cause |
| 30. planner_attribution::_UNCLASSIFIED | 81, 7a06ea5d | unregistered | `LedgerCause` value `"unclassified"`; 6/0 | protocol-bound | Z1 |
| 31. polarity_authority::_NUMERIC_CATEGORIES | - | dead (registry: safety-bound, 3 entries) | no site | dead (confirmed) | Word-boundary search of the worktree (excluding `.tmp`, `.venv`, `tasks/archive`): the name occurs only in `tasks/R3_LANG_MODEL_FIRST_TASK.md:1118` (history: "protocol-bound (Unicode general categories, not a word list)"), `R3_PLANNER_WF_FIX_TASK.md:177`, the manifest and `tests/fixtures/language_table_registry.json:4920`. `polarity_authority.py` has no `category` use now (only `unicodedata.normalize` at `:124-125`). Deleted, no moved key found. 4E: remove the registry entry |
| 32. preservation_calibration::CalibrationRow.model_config | 79, 347c0bab | unregistered | 7/5 | protocol-bound | Z-M |
| 33. preservation_calibration::CalibrationSummary.model_config | 98, 347c0bab | unregistered | 4/0 | protocol-bound | Z-M |
| 34. preservation_calibration::PreservationCalibrationManifest.model_config | 111, 347c0bab | unregistered | 10/11 | protocol-bound | Z-M |
| 35. preservation_calibration::RowLabel.BAD | 67, 9f2cc101 | unregistered | 1/5 | protocol-bound | Z1; row label of the calibration manifest |
| 36. preservation_calibration::RowLabel.GOOD | 68, 85e08f43 | unregistered | 1/4 | protocol-bound | Z1 |
| 37. preservation_calibration::RowSplit.EVALUATION | 73, fa1d126e | unregistered | 3/5 | protocol-bound | Z1; fit/evaluation split |
| 38. preservation_calibration::RowSplit.FIT | 72, bbdffb4e | unregistered | 2/5 | protocol-bound | Z1 |
| 39. preservation_label_kit::EvidenceRecord.model_config | 102, b3a8de39 | unregistered | 10/3 | protocol-bound | Z-M |
| 40. preservation_label_kit::LabelRoundConfig.model_config | 128, b3a8de39 | unregistered | 13/51 | protocol-bound | Z-M |
| 41. preservation_label_kit::RouteRound.model_config | 115, b3a8de39 | unregistered | 10/9 | protocol-bound | Z-M |
| 42. preservation_metric::FlaggedTile.model_config | 150, 3afb0e5e | unregistered | 4/0 | protocol-bound | Z-M |
| 43. preservation_metric::GateDecision.PASS | 142, 185d6f57 | unregistered | 4/10 | protocol-bound | Z1; gate outcome |
| 44. preservation_metric::GateDecision.REJECT | 144, e225a0f8 | unregistered | 2/6 | protocol-bound | Z1 |
| 45. preservation_metric::GateDecision.REVIEW | 143, 426f138d | unregistered | 2/3 | protocol-bound | Z1 |
| 46. preservation_metric::PreservationMeasurement.model_config | 161, 3afb0e5e | unregistered | 7/0 | protocol-bound | Z-M |
| 47. preservation_metric::PreservationMetricBinding.model_config | 291, 3afb0e5e | unregistered | 12/12 | protocol-bound | Z-M |
| 48. preservation_metric::PreservationMetricParameters.model_config | 100, 1c2f3329 | unregistered | 18/23 | protocol-bound | Z-M (`str_strip_whitespace`); the profile model of the metric thresholds, no value here |
| 49. preservation_metric::PreservationMetricReport.model_config | 237, b19fea22 | unregistered | 12/6 | protocol-bound | Z-M |
| 50. preservation_metric::PreservationMetricState.UNVERIFIABLE | 219, e8abf02a | unregistered | 6/11 | protocol-bound | Z1; the explicit unverifiable outcome (never a pass) |
| 51. prompt_enhancement::EnhancementOutput.model_config | 250, c3a5afa9 | unregistered | 3/12 | protocol-bound | Z-M |
| 52. prompt_segments::_JSON_SCALAR | 45, 3bb1a9d3 | unregistered | `prompt_segments.py:275` `_JSON_SCALAR.match(raw, index)` in the JSON segment walker; 3 entries (number, `true\|false`, `null`) | protocol-bound | RFC 8259 number grammar (`-?(0\|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?`) and the three literals; a non-match raises `PromptSegmentationError("JSON scalar is invalid")` (`:276-277`). RFC text not re-fetched (`unmeasured`) |
| 53. prompt_segments::_SEPARATED_CATEGORIES | - | dead (registry: safety-bound, 4 entries) | no site | dead (confirmed) | Same search as row 31: only the manifest and `tests/fixtures/language_table_registry.json:5046`. `prompt_segments.py` has no `category` use (its `unicodedata` calls are `normalize` and `combining`, `:410-464`). Deleted, no moved key found. 4E: remove the registry entry |
| 54. prompts::ParseStatus.OPAQUE | 56, a59bfab4 | unregistered | 1/1 | protocol-bound | Z1 |
| 55. prompts::ParseStatus.PARSED | 55, 8effac62 | unregistered | 4/6 | protocol-bound | Z1 |
| 56. prompts::PromptDiagnostic.model_config | 63, 1c9f3069 | unregistered | 17/0 | protocol-bound | Z-M |
| 57. prompts::PromptEnvelope.model_config | 120, 1c9f3069 | unregistered | 109/79 | protocol-bound | Z-M |
| 58. prompts::PromptFormat.JSON | 49, 881fbc1b | unregistered | 7/43 | protocol-bound | Z1; the format name the segmenter reports; nothing is matched against user text |
| 59. prompts::PromptFormat.OPAQUE | 51, a59bfab4 | unregistered | 10/2 | protocol-bound | Z1 |
| 60. prompts::PromptFormat.TAGS | 48, 5b378c96 | unregistered | 8/70 | protocol-bound | Z1 |
| 61. prompts::PromptFormat.XML | 50, 546bc882 | unregistered | 7/27 | protocol-bound | Z1 |
| 62. prompts::PromptParseLimits.model_config | 159, 1c9f3069 | unregistered | 7/8 | protocol-bound | Z-M |
| 63. prompts::PromptRole.ENHANCED | 43, d41275f9 | unregistered | 5/10 | protocol-bound | Z1 |
| 64. prompts::PromptRole.ORIGINAL | 42, fddfce39 | unregistered | 16/136 | protocol-bound | Z1 |
| 65. prompts::SourceLocator.model_config | 72, 1c9f3069 | unregistered | 16/0 | protocol-bound | Z-M |
| 66. prompts::TagToken.model_config | 90, 1c9f3069 | unregistered | 7/2 | protocol-bound | Z-M |
| 67. prompts::XmlNode.model_config | 100, 1c9f3069 | unregistered | 7/2 | protocol-bound | Z-M |
| 68. qualification_settings::QualificationCriteria.model_config | 89, 48533ac5 | unregistered | 40/11 | protocol-bound | Z-M (`strict`) |
| 69. qualification_settings::QualificationFixturePlan.model_config | 42, 6ce62aef | unregistered | 10/28 | protocol-bound | Z-M |
| 70. qualification_settings::ReferenceVariant.model_config | 32, 6ce62aef | unregistered | 39/19 | protocol-bound | Z-M |
| 71. qwen21_artifacts::Qwen21Component.OFFICIAL | 407, 1e6b1502 | unregistered | no `Qwen21Component.OFFICIAL` reference in src (0/17); the enum is iterated: `tuple(Qwen21Component)` (`qwen21_artifacts.py:456`, `qwen21_acquisition.py:97`), CLI `choices` (`cli.py:346`, `qwen21_acquisition.py:480`); `approved_qwen21_manifests` returns manifests in enum order and `qwen21_component_manifest` indexes them by `order.index(component)` (`:456-457`) | protocol-bound | Z1; component name of the package manifests (official metadata, transformer, text encoder, VAE). The enum order is coupled to the manifest tuple order. The pinned revisions live in the manifests (`QWEN21_OFFICIAL_REVISION`), not in this value. Observation (N-ii): `Qwen21Component.TEXT_ENCODER` (`:409`) has neither a manifest row nor a registry entry (grep of `language_table_registry.json` and the manifest: 0 hits); cause `unmeasured` (the scanner is frozen); the registry slice should check coverage |
| 72. qwen21_artifacts::Qwen21Component.TRANSFORMER | 408, 27cf30c1 | unregistered | 1/0 (`:493` ordered list) | protocol-bound | Z1; as row 71 |
| 73. qwen21_artifacts::Qwen21Component.VAE | 410, ef78fb00 | unregistered | 1/10 (`:495`) | protocol-bound | Z1; as row 71 |
| 74. qwen21_qualification::_Model.model_config | 681, 6fef638c | unregistered | `_Model` (shared name): 97/34 | protocol-bound | Z-M (`allow_inf_nan=False`) |
| 75. qwen3_vl_embedding_artifacts::_DEFAULT_PROMPT_KEY | 71, c1618f7a | unregistered | `qwen3_vl_embedding_artifacts.py:199` `prompts[_DEFAULT_PROMPT_KEY]` of `config_sentence_transformers.json` in the verified snapshot (`:189-209`; a non-string or blank value refused); `QWEN3_VL_EMBEDDING_MANIFEST_SHA256` `:44` | artifact-bound | Key name inside a file of the pinned snapshot (comment `:70` calls it protocol-bound; it is the schema of one pinned artifact file). A missing key falls into the `try` at `:189` (refusal path not read further) |
| 76. qwen3_vl_embedding_backend::_POOLING_MODE | 100, 57cabd56 | unregistered | `qwen3_vl_embedding_backend.py:627` `contract.pooling_mode != _POOLING_MODE` refuses a snapshot declaring another mode | artifact-bound | Comment `:99`: pooling of `1_Pooling/config.json` of the pinned snapshot; the same value is read from the snapshot at `qwen3_vl_embedding_artifacts.py:200` and compared |
| 77. qwen_condition_diagnostic::QwenDiagnosticResult.model_config | 28, 33535c74 | unregistered | 7/3 | protocol-bound | Z-M (`strict`) |
| 78. qwen_condition_size::QwenGeometryObservation.model_config | 181, c0023b14 | unregistered | 15/6 | protocol-bound | Z-M (`strict`) |
| 79. qwen_condition_size::QwenGeometryTransport.model_config | 208, c0023b14 | unregistered | 5/4 | protocol-bound | Z-M (`strict`) |
| 80. qwen_condition_size::QwenSizingPlan.model_config | 82, c0023b14 | unregistered | 14/7 | protocol-bound | Z-M (`strict`) |
| 81. qwen_prompt_contract::QwenPromptContract.model_config | 52, 05f013b7 | unregistered | 18/23 | protocol-bound | Z-M (`strict`) |
| 82. qwen_smoke::QwenConcurrencyObservation.model_config | 109, 83b70cc1 | unregistered | 4/1 | protocol-bound | Z-M |
| 83. qwen_smoke::VisionSmokeObservation.model_config | 76, 83b70cc1 | unregistered | 6/2 | protocol-bound | Z-M |
| 84. qwen_smoke::_ENDED_PROCESS_STATES | 803, ef6282ee | unregistered | `qwen_smoke.py:812` `fields[1] in _ENDED_PROCESS_STATES` on the `State:` line of `/proc/<pid>/status`; 2 entries `Z`, `X`; 2/0 | protocol-bound | Linux task states of an ended process: zombie `Z` and dead `X` (comment `:801-802`, `proc_pid_status(5)`, not re-fetched); a platform adaptation (CLAUDE.md section 4). The lowercase `x` (dead, kernels 2.6.33 to 3.13 only) is not listed: `unmeasured` against the man page, no effect on current kernels |
| 85. r1_cli_manifests::_ManifestModel.model_config | 60, a61bce53 | unregistered | 8/0 | protocol-bound | Z-M |
| 86. reference_bundles::BundleStatus.READY | 41, 2e24da52 | unregistered | 4/8 | protocol-bound | Z1 |
| 87. reference_bundles::FrozenReferenceBundle.model_config | 87, 66b0356a | unregistered | 32/29 | protocol-bound | Z-M |
| 88. reference_bundles::FrozenReferenceEntry.model_config | 65, 66b0356a | unregistered | 20/12 | protocol-bound | Z-M |
| 89. reference_bundles::ReferenceBundleSettings.model_config | 48, 66b0356a | unregistered | 6/8 | protocol-bound | Z-M |
| 90. reference_downscale::ReferenceAspectRefusalRecord.model_config | 136, 7aadfca3 | unregistered | 6/0 | protocol-bound | Z-M (`allow_inf_nan=False`) |
| 91. reference_downscale::SentReferenceRecord.model_config | 195, 77150e8f | unregistered | 12/5 | protocol-bound | Z-M |
| 92. reference_generation::CANVAS_NONE | 98, bfcb53fa | unregistered | `reference_generation.py:282,363,714`, `editor_service.py:2342`, `images_edit_qualification.py:2116,2125`; 9/2 | protocol-bound | Declared extension value `canvas=none` of the GEN-WIRE form (comment `:96-97`); with `CANVAS_FIELD` (`4C-runtime-04` row 50) |
| 93. reference_image_channel::ImageChannelThresholds.model_config | 37, 14ca747d | unregistered | 10/6 | protocol-bound | Z-M (`strict`); the thresholds are profile fields, none here |
| 94. reference_prompt_compiler::_COMPILED_TAG | 89, fe57544a | unregistered | `reference_prompt_compiler.py:273` `prompt_image_indexes`, 11 callers over `src` (`editor_contracts.py:612`, `gemini_generator.py:445`, `generation_references.py:1077,1419`, `merged_vlm_edit.py:400`, `prompt_enhancement.py:501,564`) | protocol-bound | Three alternatives = the forms the compiler itself writes: `_tag` (`:504-511`) emits `<imageN>` (`qwen_angle`), `Picture N` (`picture_n`), `Image N`/`image N` (`image_n`); the Gemini captions `IMAGE i OF n:` (`:148-150`, `generation_references.py:1442`). The English words are those emitted tag texts, matched to refuse or index reserved tags in plan text (comment `:87-88`: "natural-language references are the model's reading, never inferred from prose"); digits `[1-9][0-9]{0,8}` bound the index width to 9 digits, not a count cap. No user-language word list (decision 576 checked). A plan text containing `Image 2` is read as a reserved tag and refused: conservative, by design |
| 95. reference_retrieval::HybridRetrievalSettings.model_config | 117, 4da998a4 | unregistered | 23/33 | protocol-bound | Z-M (`allow_inf_nan=False`) |
| 96. reference_retrieval::RequirementRetrievalResult.model_config | 283, 29545545 | unregistered | 13/6 | protocol-bound | Z-M |
| 97. reference_retrieval::RetrievalRecord.model_config | 180, 4da998a4 | unregistered | 27/27 | protocol-bound | Z-M (`allow_inf_nan=False`) |
| 98. reference_retrieval::RetrievalSnapshot.model_config | 258, 53aeb5f5 | unregistered | 17/7 | protocol-bound | Z-M (`arbitrary_types_allowed`) |
| 99. reference_retrieval::RetrievalSnapshotDescriptor.model_config | 223, 29545545 | unregistered | 7/0 | protocol-bound | Z-M |
| 100. reference_retrieval::RetrievedReference.model_config | 271, 29545545 | unregistered | 14/4 | protocol-bound | Z-M |

## Findings

| ID | Finding (wrong result, repair, reasoned not executed) | Sites | Class sweep (same owner, by slice) |
| --- | --- | --- | --- |
| N-i | `_IGNORABLE_LETTERS` duplicates `knowledge_unicode.is_default_ignorable` (row 24); drift risk, repair optional (import it). | row 24 | none |
| N-ii | `Qwen21Component.TEXT_ENCODER` has no manifest row and no registry entry although its three siblings are rows 71-73. | row 71 | `qwen21_artifacts.py`: this slice rows 71-73 |
| N-iii | Rows 31 and 53 are dead registry entries of deleted sets (a Unicode-category `safety-bound` and a separated-category `safety-bound`); the registry slice removes them. | rows 31, 53 | `polarity_authority.py`, `prompt_segments.py`: row 52 here |
| N-iv | Duplicate declarations: `_ROPE_POSITION_LIMIT` 8192 (U32, also `qwen_prompt_tokens.py:35`), `_MAX_PROMPT_UTF8_BYTES` 262,144 (U35, also `flux_correction_prompt.py:25`), `PLACEMENT_GROUPS_WIRE_BOUND` 8 (`config.py:9793`, kept equal by a test). | U32, U35, U4 | the named sibling files (slice not looked up) |
| D1 | R-W: widths on model-written free text of the observation reply schema: `evidence` 400, `instruction` 400, `target` and `target_quote` 80, anchor 80 (U1, U2, U3, U7). Wrong result: a legal reply whose `evidence` has 401 characters (or `instruction` 401, `target` 81, anchor 81) is refused (`observation_audit.py:548,620-627,1386`; `observation_verify.py:480` returns the invalid branch) although no document states the width. Repair (4E): drop the width or take it from a required profile value; witnesses: a 401-character evidence accepted, an absent key refused. | U1, U2, U3, U7 | `observation_audit.py`: 9 inline C13 rows (`4B-runtime-06` 6, `4B-existing-03` 3); the R-W family `4B-runtime-08` T9, `4C-existing-08` row 1 |
| D2 | R-K4 / R-SW: capacity counts chosen in source. U4 `MAX_PLACEMENT_GROUPS` 8 is the wire ceiling of the profile object `PlacementLimits` (`config.py:9791-9793`, "a test keeps it equal") and the reply parser refuses more groups (`observation_audit.py:1509`); the comment `:1352` states "configuration has no key for it". U6 `MAX_PLAN_KINDS` 64 refuses a plan with more kinds (`automatic_placement.py:209,215`). Wrong result: a profile or plan that needs 9 groups or 65 kinds is refused though a count is a profile value (CLAUDE.md section 5). Repair (4E): required validated profile values for both, the reply schema derived from them; non-default and refusal tests. Provisional: `PlacementLimits` was read only at `config.py:9791-9799`. | U4, U6 | `observation_audit.py` as D1; `automatic_placement.py:53,79,209,215` and `config.py:9793` (owners not in this slice, slice not looked up) |
| D3 | R-U13X: size or entry bound of an operator-authored file chosen in source, no protocol document (U11 manifest 8 MiB, U12 pre-registration 1 MiB, U14 index 8 MiB, U15 sheet 8 MiB, U16 index 100,000 records; comments `preservation_calibration.py:46,48`, `preservation_label_kit.py:66` call them protocol-bound but name no document). Wrong result: a manifest above 8 MiB, a pre-registration above 1 MiB, an index above 100,000 records is refused unread (`preservation_calibration.py:284`, `preservation_label_kit.py:424-426`). Repair (4E): loader or profile values, refused when absent. | U11, U12, U14, U15, U16 | `preservation_calibration.py`: 3 inline C13 rows (`4B-runtime-06` 2, `4B-existing-03` 1); `preservation_label_kit.py`: 3 (`4B-runtime-06` 2, `4B-existing-03` 1) and `4C-existing-07` rows 75-80; sibling name `evaluation_cases.py:41` `MAX_MANIFEST_BYTES` (owner not in slice, slice not looked up) |
| D4 | R-U13X: `MAX_QWEN21_PROFILE_BYTES` 16,384 refuses a larger package profile (`qwen21_artifacts.py:341`); committed examples 674 and 672 bytes (24.3 times margin); the same family as `4C-runtime-04` D-D. Repair: a loader setting, refused when absent. | U20 | `qwen21_artifacts.py`: U21-U25, P1; `4C-runtime-04` D-D |
| D5 | R-POLL (by analogy): `_SAMPLE_SECONDS` 0.2 is the cadence of the VRAM/RSS sampler, hard-wired at `qwen21_qualification.py:3397` (`time.sleep`) and the default of `sample_interval_seconds` (`:1179`); the comment calls it "an evidence-resolution constant, not an operational setting" but no profile field carries it and whether a caller overrides the parameter was not read (low). Wrong result: the sampler cannot be tuned for a slow or fast probe without a source edit. Repair: a validated profile value. | U27 | `qwen21_qualification.py`: 40 inline C13 rows (`4B-runtime-06` 33, `4B-existing-03` 7); `4C-runtime-04` D-B |
| D6 | R-OVH: `_CONCURRENCY_STARTUP_OVERHEAD_SECONDS` 5.0 is added to the profile startup timeout (`qwen_smoke.py:158`); no derivation or document. Wrong result: a host whose startup needs more than the profile value plus 5 s fails the concurrency smoke at a deadline nobody configured (low). Repair: derive it or a profile value. | U33 | `qwen_smoke.py`: 2 inline C13 rows (`4B-runtime-06` 1, `4B-runtime-07` 1); row 84 here |
| D7 | R-DOCS2: `approved_directories={"configs"}` at `qwen21_artifacts.py:339` and `qwen21_qualification.py:2208` refuses a profile kept in any other project area; `configs/` is a read location no document names as the only one. Repair: the project-root containment check alone, or a validated profile area field, refused when absent. | P1 (2 occurrences) | `4C-runtime-04` D-F; `4C-existing-05` rows 77-78; `4C-existing-07` rows 75, 80 |

## Unregistered sites (R-GAP): cap-like constants of these 32 owner files that have no manifest row

Found by `.tmp/t93r06/unreg.py`: module-level numeric constants (a value or constant arithmetic) whose name contains `MAX`, `LIMIT`, `BYTES`, `FLOOR`, `SECONDS`, `CHARACTERS`, `CHARS`, `ATTEMPT`, `BOUND`, `COUNT`, `SIZE`, `PIXELS`, `NODES`, `ITEMS`, `WINDOW`, `TIMEOUT`, `DEPTH`, `SIDE`, `RETR`, `BUDGET`, `CAP`, `CEILING`, `MIN_`, `_MS` or `PORT` and that appear in no C13 key of the same file. 41 such constants exist in the owner files; 5 are bounds of an existing C13 row (`MAX_SCENE_OBJECTS`, `MAX_MANIFEST_ROWS`, `MAX_REPORTED_FLAGGED_TILES`, `_MAX_PROVENANCE_BYTES`, `r1_cli_manifests.MAX_MANIFEST_BYTES`), so **36 sites in 18 of the 32 files are unregistered** (the scan is by name: a constant without those words, or a derived name such as `MAX_ADDED_INSTANCES = MAX_REPLY_BOXES`, is not enumerated: `unmeasured`). These are not manifest rows and are not admitted; the classes are the reader's proposals for the registry slice or 4E. "Provisional" = the refusal branch, the producer of the value or an external document was not read.

| ID | Site and consumer | Proposed class | Reason / next check |
| --- | --- | --- | --- |
| U1 | `observation_audit.py:85` `MAX_EVIDENCE_CHARACTERS` 400 (`:235` pattern, `:548`; `observation_verify.py:480`) | defect (R-W) | D1 |
| U2 | `observation_audit.py:86` `MAX_INSTRUCTION_CHARACTERS` 400 (`:368` `maxLength`, `:623`) | defect (R-W) | D1 |
| U3 | `observation_audit.py:87` `MAX_TARGET_CHARACTERS` 80 (`:374`, `:620`, `:627`) | defect (R-W) | D1 |
| U4 | `observation_audit.py:1358` `MAX_PLACEMENT_GROUPS` 8 (`:1509`; `config.py:9793`) | defect (R-K4, provisional) | D2 |
| U5 | `observation_audit.py:1359` `MAX_REPLY_BOXES` 64 (derives `MAX_ADDED_INSTANCES`, `MAX_EXISTING_INSTANCES`, `MAX_KEEP_BOXES`, `:1360-1372`) | protocol-bound (provisional) | comment `:1348-1357`: the length of one reply list; larger automatic totals are placed by successive calls of that many boxes (`:1362-1371`, no total cap on that path); 64 boxes of at most 22 bytes (`automatic_placement.py:79`) = 1,408 bytes. The non-chunked path refuses a total above 128 as `REPLY_BOUNDS`: next check whether that path can face a profile count above 128 |
| U6 | `observation_audit.py:1369` `MAX_PLAN_KINDS` 64 (`automatic_placement.py:209,215`; derives `MAX_PLACEMENT_CALLS`, `:1371`) | defect (R-SW, provisional) | D2 |
| U7 | `observation_audit.py:1374` `MAX_ANCHOR_CHARACTERS` 80 (`:1375` pattern, `:1386`) | defect (R-W) | D1 |
| U8 | `ocr_contracts.py:32` `MAX_OCR_REQUEST_JSON_DEPTH` 4 (`:99` `loads_bounded(max_depth=)`) | safety-bound | comment `:31` calls it the request grammar, but an object holding a string and a list of strings is depth 2 (arithmetic), so 4 is a parser-depth ceiling against hostile nesting, refused by the bounded loader |
| U9 | `ocr_text.py:31` `SPOTTING_VERTEX_COUNT` 4 (`:90` `2 * 4` values, `:172`) | protocol-bound | a Spotting row is text plus exactly eight `<\|LOC_n\|>` tokens = four vertices (docstring `:12-13`); a quadrilateral, the `ocr-v1` row grammar |
| U10 | `openai_images_editor.py:1914` `_WIRE_MASK_BIT_DEPTH` 8 (`:1842`) | protocol-bound | comment `:1913`: a served `binary` route accepts only an 8-bit mode `L` mask; consumer `images_edit_endpoint.py:92` `_MASK_BIT_DEPTH` (`4C-runtime-04` U21) |
| U11 | `preservation_calibration.py:47` `MAX_MANIFEST_BYTES` 8 MiB (refused unread) | defect (R-U13X) | D3 |
| U12 | `preservation_calibration.py:49` `MAX_PRE_REGISTRATION_BYTES` 1 MiB (`:284`) | defect (R-U13X) | D3 |
| U13 | `preservation_calibration.py:54` `_BOUND_RELATIVE_TOLERANCE` 1e-9 (`:143-148` `math.isclose` of the recomputed against the declared bound) | safety-bound | integrity re-derivation of a declared statistical bound; the counts are compared exactly and only the float bound gets the libm tolerance (comment `:138`, `:53`); a difference raises `ValueError` ("declared summary differs ...") |
| U14 | `preservation_label_kit.py:67` `MAX_INDEX_BYTES` 8 MiB (`:181`, `:424`) | defect (R-U13X) | D3 |
| U15 | `preservation_label_kit.py:68` `MAX_SHEET_BYTES` 8 MiB (`:304`, `:586`) | defect (R-U13X) | D3 |
| U16 | `preservation_label_kit.py:69` `MAX_INDEX_RECORDS` 100,000 (`:426`) | defect (R-U13X) | D3 |
| U17 | `preservation_metric.py:55` `_VARIANCE_FLOOR` 1e-6 (`:657` `var > FLOOR * overlap` selects textured registration windows) | pending | the pixel scale of `var_f`, `var_g` (unit or 0-255) was not read and the pre-registration was not opened: if it is a divide-by-zero guard it is `safety-bound`, if it selects windows that change the measured value it is a metric parameter (`PreservationMetricParameters`, row 48, carries the other thresholds, `:106-119`) and `defect`. Next check: `preservation_metric.py:630-660` and the pre-registration note |
| U18 | `prompt_segments.py:87` `MAX_PATH_GROWTH` 16 (`:131` refuses when repeated path characters exceed 16 times the prompt length) | safety-bound | comment `:84-86`: bounds the parse of a hostile document, "not a deployment value", nothing is cut; named `PromptSegmentationError` refusal |
| U19 | `prompt_segments.py:201` `MAX_SEGMENT_JSON_DEPTH` 256 (`:206`, `:223`) | safety-bound | recursion-depth refusal of the JSON segment walker (comment `:200`); the walker is the consumer of user-structured prompts |
| U20 | `qwen21_artifacts.py:183` `MAX_QWEN21_PROFILE_BYTES` 16,384 (`:341`) | defect (R-U13X) | D4 |
| U21 | `qwen21_artifacts.py:184` `MAX_SAFETENSORS_HEADER_BYTES` 4,194,304 (`:650`; `editor_safetensors.py:266,341`) | safety-bound (provisional) | refuses a header size outside `2..4 MiB` before any allocation (`:650`); the files are hash-pinned artifacts. Next check: the largest header of a pinned shard (read 8 + N bytes under `models/`) against 4 MiB |
| U22 | `qwen21_artifacts.py:185` `MAX_TENSOR_ENTRIES` 100,000 (`:608`, `:666`; `editor_safetensors.py:273`) | safety-bound (provisional) | refusal of an implausible tensor map; same next check as U21 (entry count of the largest pinned index) |
| U23 | `qwen21_artifacts.py:186` `MAX_GGUF_METADATA_ENTRIES` 100,000 (`:764`) | safety-bound (provisional) | refusal of an implausible GGUF metadata count; same next check |
| U24 | `qwen21_artifacts.py:187` `MAX_TENSOR_RANK` 8 (`:679`; `editor_safetensors.py:298`) | safety-bound (provisional) | refuses a tensor shape of more than 8 dimensions; the real maximum rank of the pinned shards is `unmeasured` |
| U25 | `qwen21_artifacts.py:188` `MAX_TENSOR_DIMENSION` 2,147,483,647 (`:681`; `editor_safetensors.py:299`) | protocol-bound | the largest signed 32-bit dimension, the domain of tensor shape entries read as `int` |
| U26 | `qwen21_qualification.py:208` `_MAX_REPORT_BYTES` 4 MiB (22 name references: the same-named constants of `automatic_review.py:107` 8 MiB and `editor_concurrency_smoke.py:91` 4 MiB are other sites) | safety-bound (provisional, R-MEAS) | bounded read of a pipeline-written qualification report; the report content and its field bounds were not summed: next check as `4C-existing-06` W-family R-MEAS partial |
| U27 | `qwen21_qualification.py:212` `_SAMPLE_SECONDS` 0.2 (`:1179`, `:3397`) | defect (R-POLL by analogy, low) | D5 |
| U28 | `qwen3_vl_embedding_artifacts.py:47` `QWEN3_VL_EMBEDDING_SNAPSHOT_BYTES` 4,271,067,156 (`:229` sum of manifest file sizes) | artifact-bound | total size of the pinned snapshot, bound to `QWEN3_VL_EMBEDDING_MANIFEST_SHA256` (`:44`) |
| U29 | `qwen3_vl_embedding_backend.py:94` `QWEN3_VL_WEIGHT_BYTES` 4,255,140,312 (`:761` memory estimate, doubled for `float32`) | artifact-bound | comment `:93`: bf16 weight bytes of `model.safetensors` from the manifest; 4,255,140,312 is 99.6% of the snapshot total of U28 (arithmetic) |
| U30 | `qwen3_vl_embedding_backend.py:110` `_MAX_ASPECT_RATIO` 200 (`:145` refuses a taller or wider image) | artifact-bound (provisional) | comment `:107-109`: the card image path (`process_vision_info`, `image_patch_size=16`); the card script was not re-fetched (`unmeasured`) |
| U31 | `qwen_condition_size.py:17` `SCALAR_MAX` 2048 (with `SCALAR_MIN` 256, `:70`, `:95`) | artifact-bound (provisional) | comment `:15`: "pinned Diffusers scalar bounds/alignment"; the pinned pipeline source was not re-read. If the Diffusers bound is not documented, R-K4 makes it `defect` |
| U32 | `qwen_prompt_contract.py:38` `_ROPE_POSITION_LIMIT` 8192 (`:85` refuses `max_prompt_tokens` outside `64..8192`) | artifact-bound | `qwen_prompt_tokens.py:35` comment: "Pinned QwenImage21Rope positive frame table"; declared twice (N-iv) |
| U33 | `qwen_smoke.py:139` `_CONCURRENCY_STARTUP_OVERHEAD_SECONDS` 5.0 (`:158`) | defect (R-OVH, low) | D6 |
| U34 | `reference_generation.py:86` `QWEN21_MAX_CONDITION_IMAGES` 10 (`:95` `REFERENCE_WIRE_MAX_IMAGES`) | recorded: `4C-existing-08` Job B U7, artifact-bound | `docs/note/N016-qwen-image-2-1-weellm-service-planning.md:28,43` cite the official "up to ten reference images"; not re-read here |
| U35 | `reference_prompt_compiler.py:85` `_MAX_PROMPT_UTF8_BYTES` 262,144 (`:419`, `:499` `ReferencePromptError("prompt_too_large")`; same value `flux_correction_prompt.py:25,102`) | safety-bound | allocation bound on a compiled prompt, an explicit refusal, never a cut; the Qwen prompt contract already refuses above 8,192 tokens (`qwen_prompt_contract.py:85`), so the byte bound is looser than the token bound (arithmetic, 262,144 / 8,192 = 32 bytes per token) |
| U36 | `reference_retrieval.py:76` `_SNAPSHOT_VERIFY_CHUNK_BYTES` 1,048,576 (`:875`, `:921`) | protocol-bound | read-chunk size of the snapshot hash verification; no effect on the verdict (same reading as `4C-existing-06` W5) |

**Inline bounds on profile and wire fields of the owner files (`le`, `maximum`, `max_length`, `max_bytes`, `max_items`, `high`, `low`, positional `Le`; replica of the C13 key rule of `tests/support/le_cap_scan.py:46-57,187` run over the 32 owner files, not the witness):** 106 occurrences in 15 of the 32 files, **106 of 106 have a C13 manifest row** (0 without), so none is a new site: 77 rows `unregistered` (`4B-runtime-06` 55, `4B-runtime-07` 22) and 29 `unchanged` (`4B-existing-03`); their classes live in those slices' evidence files. Per file (count; `line field bound`):
- `observation_audit.py` 9 (`4B-runtime-06` 6, `4B-existing-03` 3): 2258 `_Coordinate` `PLACEMENT_COORDINATE_SCALE`, 2259 `_WireBox` `max_length=4`, 2274 `COUNT_VALUE_MAX`, 2276 `max_length=MAX_COUNT_SPAN_CHARACTERS`, 2280 `max_length=COUNT_VALUE_MAX`, 2283 `COUNT_VALUE_MAX`, 2306 `max_length=MAX_KEEP_BOXES`, 2322 `max_length=MAX_SCENE_OBJECTS`, 2329 `max_length=COUNT_VALUE_MAX`.
- `ocr_contracts.py` 1 (`4B-runtime-06`): 76 `max_length=256`.
- `preservation_calibration.py` 3: 57 `Identifier max_length=128`, 59 `UnitFloat 1.0`, 120 `rows max_length=MAX_MANIFEST_ROWS`.
- `preservation_label_kit.py` 3: 90 `Identifier max_length=128`, 92 `ProjectRelativePath max_length=512`, 133 `selection_seed` `2 **` form.
- `preservation_metric.py` 7: 66 `UnitRatio 1.0`, 106, 111, 116, 119 (`1.0`), 112 `max_colour_offset 255.0`, 179 `max_length=MAX_REPORTED_FLAGGED_TILES`.
- `prompts.py` 6: 66 `max_length=256`, 74 `2048`, 102 `1024`, 124 `256`, 125 `65536`, 163 `max_nesting 256`.
- `qwen21_qualification.py` 40 (`4B-runtime-06` 33, `4B-existing-03` 7): 704, 740, 741, 755, 802, 804, 805, 848, 849, 851, 852, 861, 862, 873, 936, 960, 961, 963, 970-972, 1020, 1021, 1059, 1061, 1063-1065, 1067, 1068, 1070, 1079, 1082, 1084, 1086-1088, 1636, 2555, 2572.
- `qwen3_vl_embedding_backend.py` 1: 515 `max_length=self._settings.max_length_tokens`.
- `qwen_condition_size.py` 3: 88, 89 `max_length=10`, 211 `max_length=9`.
- `qwen_smoke.py` 2 (`4B-runtime-06` 1, `4B-runtime-07` 1): 79 `max_length=64`, 112 `max_length=256`.
- `r1_cli_manifests.py` 12 (`4B-runtime-07`): 107, 122, 138-140, 153-155, 160, 248, 385 (`max_bytes=MAX_MANIFEST_BYTES`), 408.
- `reference_downscale.py` 1: 210 `FLUX_REFERENCE_MAX_PIXELS`.
- `reference_generation.py` 5: 139, 156, 514 (`REFERENCE_WIRE_MAX_IMAGES`), 790, 860 (`max_bytes=...max_candidate_bytes`).
- `reference_image_channel.py` 1: 40 `min_cosine 1.0`.
- `reference_retrieval.py` 12: 136-138 (`1.0`, `SQLITE_COUNT_LIMIT_MAX`), 184, 186, 190, 191, 197, 225, 277-279.
- No inline bound exists in the other 17 owner files.

**Path allowlists (second script: every `approved_directories=` keyword in the owner files, 18 occurrences):**

| ID | Site | Proposed class | Reason |
| --- | --- | --- | --- |
| P1 | `{"configs"}` at `qwen21_artifacts.py:339`, `qwen21_qualification.py:2208` (2) | defect (R-DOCS2) | D7 |
| P2 | `{"models"}` at `qwen21_artifacts.py:299,792,873` (3) | safety-bound (R-PATH) | CLAUDE.md section 6 names `models/` as the artifact area |
| P3 | `{"runs"}` at `qwen21_qualification.py:1395,1399,1403,1683,3445` (5), `qwen_smoke.py:177,383,525,697` (4), `r1_cli_manifests.py:296` (1) | safety-bound (R-PATH) | CLAUDE.md names `runs/` as the evidence area (`4C-existing-03` S4) |
| P4 | `preservation_label_kit.py:367,413` `OUTPUT_DIRECTORIES`, `:394` the `directories` parameter of `_contained` (3) | recorded: `4C-existing-07` rows 75-80 | not re-read here |

Census of the 36 sites (counted by `.tmp/t93r06/census.py` from the table above): protocol-bound 5 (U5, U9, U10, U25, U36), safety-bound 10 (U8, U13, U18, U19, U21, U22, U23, U24, U26, U35), artifact-bound 6 (U28-U32, U34), defect 14 (U1-U4, U6, U7, U11, U12, U14-U16, U20, U27, U33), pending 1 (U17); 5 + 10 + 6 + 14 + 1 = 36; of them 1 recorded earlier (U34, artifact-bound) and 35 new. Path allowlists: defect 2 (P1), safety-bound 13 (P2 3, P3 10), recorded 3 (P4); 2 + 13 + 3 = 18 occurrences.

## Handoff

- **Current status:** slice 4C-runtime-06 classified: 100 of 100 rows with one class (95 protocol-bound, 3 artifact-bound, 2 `dead (confirmed)`), 0 pending rows, 0 `defect` rows; 36 cap-like `Unregistered sites` (14 defect, 10 safety-bound, 6 artifact-bound, 5 protocol-bound, 1 pending), 106 inline bounds enumerated (all with a C13 row), 18 path-allowlist occurrences (2 defect). The R-SIGMA ruling is recorded and applied in the 4C-runtime-04 file (row 100). Evidence in this file; no source, test or registry change; scratch `.tmp/t93r06/` deleted.
- **What was already done:** every row read at its manifest line by AST; reference counts; the observation/verify schemas, Unicode table measurement (row 24), `_COMPILED_TAG` emitters, `Qwen21Component` iteration and the 36 constants' consumers read; a name scan for unregistered cap constants; an inline-bound replica scan; an `approved_directories` scan.
- **What the next agent must do:** the registry slice assigns the first classes of the 97 `unregistered` rows (rows 7, 75, 76 `artifact-bound`), re-confirms row 15 (`changed`, 1 to 2 entries) and removes the dead entries of rows 31, 53; 4E repairs D1 to D7; a reader closes U17 (variance floor scale) and the provisional safety-bound sites U21-U24 (largest pinned header and entry count), U26 and U5; the registry slice checks the `Qwen21Component.TEXT_ENCODER` coverage gap (N-ii).
- **What must not be repeated:** the 41-constant name scan, the 106-bound replica scan, the `approved_directories` scan, the Unicode set-equality measurement, the reads listed under Method.
