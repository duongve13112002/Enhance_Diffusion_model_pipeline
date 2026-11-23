# T93-RATCHET evidence, slice 4C-runtime-04 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (`sha256sum` this turn). Assigned 100, completed (one class) 100, pending 0 (the pending items of Job B live in the three existing evidence files, see Job B). Every row is status `unregistered` (null prior reason), ordinal 1, entry count 1 except rows 58-60 (2); **0 `dead` rows** (status counts measured by script: 100 `unregistered`, 0 other), so no dead-key search was owed. Keys drop `src/image_correction/`; the digest column is the first 8 hex characters of the manifest digest. The 27 owner files run `gemini_vlm_settings` to `knowledge_auto_bundles`. Each class comes from the source statement and its consumer, not from the manifest. No source, test or registry change.

**PM rulings applied** (texts at the top of the earlier evidence files): R-K4, R-U13X, R-POLL, R-RETRY, R-TRUNC, R-OVH, R-W (width of a reply or form field in source: `defect`), R-PATH and R-DOCS2 (directory allowlists), R-STAT, R-M, R-X33, R-LANG2. None of the 100 rows is a width, count or floor decided by those rulings except the schema floors of rows 83, 85-88 (`ge=1`, no ceiling; no clamp) and the id widths of rows 92, 98 (128, the `RegistryId` width of `contracts.py:82-88`); the rulings decide the `Unregistered sites` below. Decision 576 (no word list or per-language rule in `src/`) was checked on every row: the English tokens are machine enum values, labels and a roster noun (row 22) that nothing matches against user text; **one exception is flagged, row 100 (`_SIGMAS`, finding N1)**.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable` (each is a source vocabulary, a strict schema, a label or a wire field; the profile selects among members or supplies the value the field carries), so no producer chain or override test is owed. The 6 new defect sites and 3 defect path allowlists below name the wrong result and the repair for slice 4E.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of the 4A fix round 610882bd); the e855bceb gate verified the manifest and the scanned source is unchanged since. Key, line and digest are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed.
- No `image_correction` import probe (heavy import avoided), no network, no test, no mutant. Not read: the branch behind `generation_jobs.py:1072` (condition read, `raise ValueError` at `:1074`), the test `test_generation_n_bound.py:69` (existence by grep only), `GenerationReferenceRecord` consumers of the 256-character subject beyond `generation_references.py:274`.

## Method and measured results (scratch `.tmp/t93r04/`, project `.venv` CPython, stdlib `ast`, `re`, `json`, `os`; deleted at handoff)

- **Rows:** a script took the 100 rows of `4C-runtime-04` and printed the AST assignment at each manifest line: 100 of 100 found (0 `NOT FOUND`). Row kinds (counted by script from the key names): 40 module constants, 22 class fields, 21 `model_config = ConfigDict(...)`, 12 enum members (10 `GenerationJobState`, 2 `GlobalStructureState`), 4 `schema_id` fields, 1 `_label`; 40 + 22 + 21 + 12 + 4 + 1 = 100. The Rows table was compared with the manifest by script: 100 lines and 100 digest prefixes equal (0 mismatches).
- **Consumers:** a word-boundary scan over `src/image_correction`, `scripts`, `tests`, `tools` counted references per name (`Class.MEMBER` for enum members, class-name references for `model_config`). Orphans: 0 rows with no reader besides definition and tests. Rows with 1 src reference (the definition only) are echo or discriminator fields read by serialization: 27, 86, 87 (rows read at `knowledge_api.py:755-790`, `global_edits.py:125`).
- **Documents and sources read this turn:** `generation_jobs.py:104-152` (state machine), `gpu_lease.py:892-903` (lease label set), `knowledge_api.py:776-790` (public-runtime cross-checks), `knowledge_auto_bundles.py:1536-1572` (`_caseless`), `config.py:8205-8250` (candidate route chain `max_length=64` each), `generation_pipeline_runtime.py:236-239,470-480`, `image_generation.py:46-52,300-316`, `generation_request_images.py:58-110`, `images_edit_endpoint.py:80-105,285-325`.
- **Numbers:** `configs/evaluation/r3-preflight.example.yaml` 5,449 bytes (`ls -l`) against `MAX_PROFILE_BYTES` 65,536 (12.0 times). 14 module-level `CAP_*` reason constants (grep over `src/image_correction/*.py`, by name only) against `_MINIMAL_RECORD_ITEMS` 32 and `_MAX_STORED_CAPS` 128. `_REQUEST_PART_NAMES` admits `user_reference-0` to `user_reference-999999999` (9 digits).

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

Counted by `.tmp/t93r04/census.py` over the Rows table (result repeated here): protocol-bound 98, artifact-bound 2 (rows 41, 65), safety-bound 0, defect 0, test-only 0, configurable 0, pending 0 (98 + 2 = 100; manifest rows 100). No `dead` row.

## Shared reasons

| ID | Reason |
| --- | --- |
| Z1 | Closed vocabulary or member of one: a `StrEnum` or `Final` string compared, parsed or serialized in this repository; producer and consumer agree by the reference scan and the typed field refuses any other string. No user-language word is interpreted. `protocol-bound`. |
| Z-M | `model_config = ConfigDict(extra="forbid", frozen=True, ...)` of a strict schema model: unknown fields refused, instance immutable (`allow_inf_nan=False`, `strict=True`, `hide_input_in_errors=True`, `populate_by_name=True` where listed; rows 78, 84, 91, 95, 96, 97 are not `frozen`). Schema behaviour, no value, no width. `protocol-bound`. |
| Z-L | `_label: ClassVar[str]` is the noun of a configuration refusal message; nothing is compared against it. `protocol-bound`. |
| Z-W | Field of a wire or response schema (`knowledge_api.py` camelCase aliases): required, `ge=0` or `ge=1` floor, no ceiling; the value comes from the profile or the store and is cross-checked (`knowledge_api.py:776-790`, `knowledge_server.py:337`). Schema only. `protocol-bound`. |
| Z-ST | Refusal or reason text of the owned keyed transport and the typed service-info projection (`images_edit_qualification.py:1303-1369`): closed English diagnostic vocabulary written to qualification evidence, produced and read inside the module (`:1332-1341`, `:1425-1486`, `:2067-2073`), never matched against user text. `protocol-bound`. |

## Rows

| # key | Line, digest | Prior | Consumer and contract | Class | Reason / next action |
| --- | --- | --- | --- | --- | --- |
| 1. gemini_vlm_settings::GEMINI_READER_STAGE | 93, fb5d84ab | unregistered | 8 src references (`audit_provider_clients.py:47,718`, `config.py:109,12772`); key of `GEMINI_VLM_STAGE_MODE_SETS` (`:131`) | protocol-bound | Z1; stage key of the `gemini_vlm` window |
| 2. gemini_vlm_settings::GeminiVlmModel.model_config | 138, dbe63a21 | unregistered | GeminiVlmModel: 10 references | protocol-bound | Z-M |
| 3. generation_correction::_OUTPUT_LEAF | 75, 1a336349 | unregistered | `generation_correction.py:253` `output_dir=f"{output_root}/{job_id}/{_OUTPUT_LEAF}"`; comment `:73-74` | protocol-bound | Fixed subdirectory name inside the configured output root and the job's own artifact directory (the generation purge unlinks recorded files only); artifact layout, no deployment value, the root stays configured |
| 4. generation_http_client::GenerationHttpClientSettings._label | 190, 87a6a001 | unregistered | `config.py:8545-8590` refusal messages | protocol-bound | Z-L |
| 5. generation_jobs::GenerationJobState.ACCEPTED | 88, cfdcf93b | unregistered | `generation_jobs.py:107,141`, `generation_pipeline.py:3200`; `NON_TERMINAL_ORDER` | protocol-bound | Z1; job state machine (`generation_jobs.py:104-152`) |
| 6. ...::CANCELLED | 101, 54a0b73f | unregistered | `TERMINAL_STATES` `:130`; 5 src references | protocol-bound | Z1; same machine |
| 7. ...::COMPLETED | 96, 7ea713e0 | unregistered | `TERMINAL_STATES` `:125`; 8 src references | protocol-bound | Z1 |
| 8. ...::CORRECTING | 95, 265f6e2f | unregistered | `generation_jobs.py:114,316,792`; 4 src references | protocol-bound | Z1 |
| 9. ...::ENHANCING | 91, c5c3e43c | unregistered | `generation_jobs.py:110,144`; 4 src references | protocol-bound | Z1 |
| 10. ...::FAILED | 100, 4a255dcd | unregistered | `TERMINAL_STATES` `:129`; 38 src references | protocol-bound | Z1 |
| 11. ...::GENERATING | 92, ad637a97 | unregistered | `generation_jobs.py:111,145`; 6 src references | protocol-bound | Z1 |
| 12. ...::PLANNING | 89, 43a66bdc | unregistered | `generation_jobs.py:108,142`; 4 src references | protocol-bound | Z1 |
| 13. ...::RETRIEVING | 90, 27d17f1a | unregistered | `generation_jobs.py:109,143`; 4 src references | protocol-bound | Z1 |
| 14. ...::VERIFYING | 93, ac4967f9 | unregistered | `generation_jobs.py:112,146,315-317`; 6 src references | protocol-bound | Z1 |
| 15. generation_jobs_api::_ApiModel.model_config | 69, 243f0162 | unregistered | `_ApiModel`: 5 references | protocol-bound | Z-M (`strict=True`) |
| 16. generation_jobs_api::_REQUEST_PART_NAMES | 60, 17f23cde | unregistered | `generation_jobs_api.py:276` `part_names=` of `_read_multipart`; comment `:57-59`; the listener's `max_parts` bounds the count | protocol-bound | Multipart part grammar: `metadata`, `input_image`, `user_reference-<canonical decimal>`; the digit width 9 admits up to 999,999,999 references, and each part needs at least a boundary line, so 10^9 parts exceed any body bound by orders (arithmetic, not measured); not a clamp, unlike D1 of `4C-runtime-02` (2 digits) |
| 17. generation_pipeline::T | 296, 1911d970 | unregistered | `TypeVar` used 227 times in src | protocol-bound | Typing constant: no value, bound or limit |
| 18. generation_pipeline_runtime::FAMILY_GEMINI | 238, 54be187b | unregistered | `generation_pipeline_runtime.py:477` family of a `GeminiGeneratorSettings` binding (dispatch is by settings type, `:471`), `:2292` export | protocol-bound | Z1; label of the generator family next to `FAMILY_FLUX2`, `FAMILY_QWEN_IMAGE` (`:236-237`); no provider is chosen by this string |
| 19. generation_prompt_composition::ROSTER_LINEAGE_KEY | 25, d9517f82 | unregistered | `generation_pipeline_runtime.py:119,1385`, `generation_prompt_composition.py:104` | protocol-bound | Z1; lineage key |
| 20. generation_reference_send::JUDGED_AGAINST | 51, a35f9356 | unregistered | `generation_reference_send.py:212,265,375` | protocol-bound | Z1; label of the judged-against prompt |
| 21. generation_references::_Model.model_config | 194, 52bd64eb | unregistered | `_Model` (shared name; 97 src references over `_Model` classes) | protocol-bound | Z-M |
| 22. generation_request_images::NEUTRAL_SUBJECT | 63, 8f891713 | unregistered | `generation_request_images.py:99,108` returns it for a missing or unsafe label; same text as `user_supplied_references.py:81` `USER_REFERENCE_NEUTRAL_SUBJECT` (comment: "so both stages name the image the same way"); pinned by 3 test files (`test_generation_correction_adapter.py:341,350`, `test_generation_batch_e1_pipeline.py:385`) | protocol-bound | English roster noun of a record, the CLAUDE.md section 1 prompt default; it is returned, never matched against user text. No document or digest pins the text (grep over `*.md`, `*.yaml`, `*.json`: only `tasks/R3_FEATURES_E_TASK.md:291,323` mention it). Note N2: the text is declared twice |
| 23. generation_resume::CLOUD_DISPATCHING | 57, 80ce6853 | unregistered | `generation_pipeline.py:199,4908,5025` | protocol-bound | Z1; cloud-stage progress marker |
| 24. generation_resume::CLOUD_FINISHED | 58, 3bd1d532 | unregistered | `generation_pipeline.py:200,5034`, `generation_resume.py:384` | protocol-bound | Z1 |
| 25. generation_verifier_route::ARM_GENERATION_MODE | 56, 7d8c8252 | unregistered | `generation_verifier_route.py:315,400` | protocol-bound | Z1; mode key of the arm manifest (as `edit_arm_verifier::ARM_EDIT_MODE`) |
| 26. generation_verifier_route::VERIFIER_ROUTE_LOCAL | 53, b0975b17 | unregistered | `generation_verifier_route.py:220,404` | protocol-bound | Z1; same text as `concept_selection_schema::ROUTE_LOCAL` (drift risk, `4C-runtime-02` N1) |
| 27. global_edits::AutomaticGlobalRegionApproval.approval_source | 125, d9a5f7f0 | unregistered | 1 src reference (the field); discriminator of the automatic approval record | protocol-bound | Single-value `Literal["automatic"]` on the record class that IS the automatic approval; a record-kind discriminator, not a user or deployment choice (CLAUDE.md section 5 single-value `Literal` rule concerns choices) |
| 28. global_structure_metrics::GlobalStructureMeasurement.model_config | 131, 6ce62aef | unregistered | 4 src references | protocol-bound | Z-M |
| 29. global_structure_metrics::GlobalStructureParameters.model_config | 75, 51a98e5d | unregistered | 26 src references (`candidate_coordinator.py:75,399`, `config.py:125`) | protocol-bound | Z-M (`allow_inf_nan=False`) |
| 30. global_structure_metrics::GlobalStructureReport.model_config | 221, 6ce62aef | unregistered | 9 src references | protocol-bound | Z-M |
| 31. global_structure_metrics::GlobalStructureState.MEASURED | 68, f1a4aa8d | unregistered | `global_structure_metrics.py:233,271`, `structural_verification.py:164` | protocol-bound | Z1 |
| 32. global_structure_metrics::GlobalStructureState.UNVERIFIABLE | 69, e8abf02a | unregistered | `global_structure_metrics.py:277` | protocol-bound | Z1 |
| 33. gpu_lease::DINO_LEASE_LABEL | 72, 09017cd1 | unregistered | `dino_backend.py:30,255`; exported `gpu_lease.py:895` | protocol-bound | Z1; lease holder label (label grammar `LABEL_PATTERN`, `gpu_ledger.py:58`) |
| 34. gpu_lease::EMBEDDING_LEASE_LABEL | 71, 509afab0 | unregistered | `gpu_lease.py:865,896` | protocol-bound | Z1 |
| 35. gpu_lease::EXECUTION_LEASE_LABEL | 79, 3622cd53 | unregistered | `resources.py:1028,1038` | protocol-bound | Z1 |
| 36. gpu_lease::OCR_LEASE_LABEL | 73, 541f11f7 | unregistered | `ocr_server.py:26,360` | protocol-bound | Z1 |
| 37. gpu_lease::VLM_LEASE_LABEL | 70, 983cd30b | unregistered | `qwen_service.py:25,1042` | protocol-bound | Z1 |
| 38. gpu_ledger::_REPLACE_MAY_BE_REFUSED | 71, eb8134d4 | unregistered | `gpu_ledger.py:317-320`: on `PermissionError` return `False` ("not now") where the flag is set, else re-raise; comment `:69-70` | protocol-bound | OS fact: Windows refuses `os.replace` over a file another process holds open; platform adaptation of a documented OS behaviour (CLAUDE.md section 4), no deployment value |
| 39. gpu_preflight_profile::PreflightProfile.model_config | 109, 35870349 | unregistered | 4 src references | protocol-bound | Z-M (`populate_by_name=True`) |
| 40. gpu_preflight_profile::_Model.model_config | 61, 5e4c50f8 | unregistered | `_Model` (shared name) | protocol-bound | Z-M |
| 41. image_generation::FLUX_GUIDANCE_POLICY | 51, 53ce9027 | unregistered | `image_generation.py:306,314` `guidance_policy()` and the evidence value `guidance_mode`; comment `:48-50`, decision 369 | artifact-bound | FLUX.2 Klein is a guidance-distilled checkpoint (no true CFG, no negative prompt); the value was a single-value profile key until decision 369 and evidence digests still name it, so it is bound to the pinned model family. Model-card citation: comment only, not re-fetched (`unmeasured`) |
| 42. image_generation::GenerationModel.model_config | 170, cec3ae36 | unregistered | GenerationModel: 20 references | protocol-bound | Z-M (`strict=False`) |
| 43. image_references::EnhancerImageReference.model_config | 81, 6886830c | unregistered | 19 src references | protocol-bound | Z-M |
| 44. image_references::ImageReaderIdentity.model_config | 163, 6886830c | unregistered | 5 src references | protocol-bound | Z-M |
| 45. image_references::ImageReadingEvidence.model_config | 185, 6886830c | unregistered | 14 src references | protocol-bound | Z-M |
| 46. image_transfer::ImageTransferSettings.model_config | 99, 77150e8f | unregistered | 13 src references (`claude_client.py:62`, `claude_settings.py:35`) | protocol-bound | Z-M |
| 47. image_transfer::TONE_NONE | 65, a50cfa90 | unregistered | `image_transfer.py:137,146,270` | protocol-bound | Z1; tone vocabulary next to `TONE_RESCALE_16_TO_8` |
| 48. images_edit_capacity_one_qualification::HELD_CASE | 91, 716f656a | unregistered | `flux2_global_edit_qualification.py:110,117,284,305`; comment `:90` "Protocol-bound case names of this exercise" | protocol-bound | Z1; case name of the capacity-one exercise |
| 49. images_edit_capacity_one_qualification::OVERLOADED_CODE | 95, 29aca391 | unregistered | `:295`, `flux2_global_edit_qualification.py:62,250`; comment `:93-94` | protocol-bound | Refusal code a capacity-one endpoint returns with status 429; vocabulary shared by the listener and clients (`image_generation.py:84`) |
| 50. images_edit_endpoint::CANVAS_FIELD | 88, 991d4e9a | unregistered | `editor_service.py:109,2247,2337,2342` (15 src references); comment `:84-87` | protocol-bound | Declared extension form field of R3 GEN-WIRE (`canvas=none`); an edit request never carries it |
| 51. images_edit_qualification::_ACCEPT_ENCODING | 1303, 64568350 | unregistered | `:1304,2528,2665` request header | protocol-bound | HTTP content-coding token `identity` (RFC 9110, `unmeasured` here): the owned transport asks for no compression |
| 52. images_edit_qualification::_CONNECT_FAILED | 1317, e359ccfa | unregistered | `:1338,1617,1930` | protocol-bound | Z-ST |
| 53. images_edit_qualification::_CONNECT_TIMEOUT | 1316, 2971cf37 | unregistered | `:1337,1613,1923` | protocol-bound | Z-ST |
| 54. images_edit_qualification::_INFO_BOOL | 1366, 6a026ef8 | unregistered | 14 src references (`:1425,1446,1478`) | protocol-bound | Z-ST; type token of the service-info projection |
| 55. images_edit_qualification::_INFO_GENERATION_MODES | 1431, 7aa92415 | unregistered | `:2120`; `frozenset(get_args(GenerationSettings.model_fields["mode"].annotation))` | protocol-bound | Derived from the model field annotation, not typed twice: producer and consumer agree by construction |
| 56. images_edit_qualification::_INFO_INT | 1364, e4d4c58f | unregistered | 32 src references | protocol-bound | Z-ST |
| 57. images_edit_qualification::_INFO_NUMBER | 1365, a9beac2f | unregistered | 10 src references | protocol-bound | Z-ST |
| 58. images_edit_qualification::_INFO_OPTIONAL_INT | 1367, fa2caec8 | unregistered | `:2067,2071` (2 entries) | protocol-bound | Z-ST |
| 59. images_edit_qualification::_INFO_OPTIONAL_NUMBER | 1368, 7eb2a9ab | unregistered | `:1467,1485,1486` (2 entries) | protocol-bound | Z-ST |
| 60. images_edit_qualification::_INFO_SIGNED_OPTIONAL_INT | 1369, 36958937 | unregistered | `:1484,2067,2073` (2 entries) | protocol-bound | Z-ST |
| 61. images_edit_qualification::_MALFORMED_RESPONSE | 1311, 49ff4a8f | unregistered | 10 src references (`:1332,1619,1692`), 22 in tests | protocol-bound | Z-ST |
| 62. images_edit_qualification::_PLAINTEXT_REFUSED | 1322, 21c70b52 | unregistered | `:1341,2000` | protocol-bound | Z-ST; a keyed request requires HTTPS (CLAUDE.md section 8 non-loopback hops) |
| 63. images_edit_qualification::_RESPONSE_TIMEOUT | 1314, abf42da5 | unregistered | `:1335,1615,1925` | protocol-bound | Z-ST |
| 64. images_edit_qualification::_SEND_FAILED | 1321, 6a711b36 | unregistered | `:1340,1932` | protocol-bound | Z-ST |
| 65. images_edit_qualification::_WEELLM_DISTRIBUTION | 301, ae12ed47 | unregistered | `:3520` `importlib.metadata.distribution(_WEELLM_DISTRIBUTION)` then `distribution.version != _EXPECTED_WEELLM_VERSION` (`:3521`) | artifact-bound | Distribution name of the pinned WeeLLM package; the pin is `requirements-flux-private-eval.txt` (`weellm @ git+...@<commit>`, `4C-existing-06` row 9). The name has no other source of truth |
| 66. judging_report::JudgingProfile.schema_id | 123, 5ea607ef | unregistered | `Literal["r3-judging-report-profile-v1"]` with alias `schema`; 11 src references over the `schema_id` fields | protocol-bound | Schema identifier of a strict document, refused on mismatch |
| 67. judging_report::UNCLASSIFIED | 59, b7b00d57 | unregistered | `judging_report.py:426,433`, 16 test references | protocol-bound | Z1; flow label next to `FLOWS` (`:57`) |
| 68. judging_report::_AgentDocument.schema_id | 180, 7b27b58d | unregistered | `Literal["judging-agent-verdicts/1"]` | protocol-bound | as row 66 |
| 69. judging_report::_CasesDocument.schema_id | 159, e04cccb4 | unregistered | `Literal["judging-report-cases/1"]` | protocol-bound | as row 66 |
| 70. judging_report::_Strict.model_config | 82, 019340eb | unregistered | `_Strict`: 50 references | protocol-bound | Z-M (`strict=True`) |
| 71. judging_report::_UserDocument.schema_id | 173, 48cf44bd | unregistered | `Literal["judging-user-verdicts/1"]` | protocol-bound | as row 66 |
| 72. knowledge_api::IndexStatus.active_revision | 281, c641c66a | unregistered | `knowledge_api.py:1023-1037` | protocol-bound | Z-W |
| 73. knowledge_api::IndexStatus.build_id | 279, 93f898f6 | unregistered | `knowledge_api.py:334,1749-1751` | protocol-bound | Z-W |
| 74. knowledge_api::IndexStatus.candidate_revision | 282, 6354f197 | unregistered | `knowledge_production.py:674,837,2297` | protocol-bound | Z-W |
| 75. knowledge_api::IndexStatus.failure_code | 288, c9d122c4 | unregistered | `knowledge_production.py` status builders | protocol-bound | Z-W |
| 76. knowledge_api::IndexStatus.finished_at | 287, fc3e25a2 | unregistered | `knowledge_production.py:680` | protocol-bound | Z-W |
| 77. knowledge_api::IndexStatus.indexed_records | 283, 2a05f389 | unregistered | `knowledge_production.py:675,677,835`; `ge=0` | protocol-bound | Z-W |
| 78. knowledge_api::IndexStatus.model_config | 291, 0b835838 | unregistered | IndexStatus: 11 references | protocol-bound | Z-M |
| 79. knowledge_api::IndexStatus.skipped_rights_class | 285, 06482515 | unregistered | `knowledge_index.py:174,201,331`; `ge=0` | protocol-bound | Z-W |
| 80. knowledge_api::IndexStatus.started_at | 286, 76eb95ba | unregistered | `knowledge_production.py` status builders | protocol-bound | Z-W |
| 81. knowledge_api::KnowledgePublicRuntimeConfig.api_base_path | 238, b4ffb3ff | unregistered | `knowledge_api.py:785` refuses a value other than `_API_PREFIX` (`:135` `"/knowledge-v1"`) | protocol-bound | Versioned route prefix of the API; the model and the router agree by that check |
| 82. knowledge_api::KnowledgePublicRuntimeConfig.gateway_required | 239, ea1a8464 | unregistered | `knowledge_api.py:783` must equal `api_settings.trusted_gateway_required` | protocol-bound | Z-W; disclosure of a profile value, cross-checked |
| 83. knowledge_api::KnowledgePublicRuntimeConfig.max_payload_bytes | 240, ef995905 | unregistered | `knowledge_api.py:787` must not exceed `min(max_request_bytes, max_response_bytes)`; `ge=1` | protocol-bound | Z-W; floor only |
| 84. knowledge_api::KnowledgePublicRuntimeConfig.model_config | 247, 0b835838 | unregistered | 8 src references (`knowledge_api.py:2357`, `knowledge_server.py:337`) | protocol-bound | Z-M |
| 85. knowledge_api::KnowledgePublicRuntimeConfig.page_size | 242, f942ddc9 | unregistered | `knowledge_api.py:778` `record_scan_limit >= page_size`, `:1050,1212`; `ge=1` | protocol-bound | Z-W; floor only |
| 86. knowledge_api::KnowledgePublicRuntimeConfig.request_timeout_ms | 241, 9bdfc106 | unregistered | only the definition in src (1 reference); serialized with the public runtime document, 3 test references; `ge=1` | protocol-bound | Z-W; disclosure field for the client, no in-repo reader and no deployment value in source |
| 87. knowledge_api::KnowledgePublicRuntimeConfig.retrieval_default_limit | 243, 37f88eca | unregistered | definition only in src; serialized; `ge=1` | protocol-bound | Z-W; as row 86 |
| 88. knowledge_api::KnowledgePublicRuntimeConfig.retrieval_max_limit | 244, 072f07e7 | unregistered | `knowledge_api.py:1766`; `ge=1` | protocol-bound | Z-W; floor only |
| 89. knowledge_api::KnowledgePublicRuntimeConfig.schema_version | 237, 66284bd1 | unregistered | `Literal["curator-runtime-v1"]` with alias `schemaVersion` | protocol-bound | Schema identifier of the public runtime document |
| 90. knowledge_api::RetrievalRequest.applicability_context | 305, 8dd99141 | unregistered | `knowledge_production.py:3132`; optional, default `None` | protocol-bound | Z-W; `None` is the contract's "no applicability context" |
| 91. knowledge_api::RetrievalRequest.model_config | 309, 0b835838 | unregistered | RetrievalRequest: 9 references | protocol-bound | Z-M |
| 92. knowledge_api::RetrievalRequest.requirement_id | 299, 6c0bfe8e | unregistered | 566 src references of the name over the repository, field read at `knowledge_production.py`; `max_length=128` | protocol-bound | Identifier grammar, 128 characters = `RegistryId` (`contracts.py:82-88`) and `_REGISTRY_PATTERN` `{0,127}` (`knowledge_api.py:138`); same width everywhere |
| 93. knowledge_api::RuntimeFeatures.asset_regions | 220, e9ac1110 | unregistered | `knowledge_api.py:792` must equal `enable_asset_regions` | protocol-bound | Z-W; capability disclosure, cross-checked |
| 94. knowledge_api::RuntimeFeatures.audit_history | 225, abba7192 | unregistered | `knowledge_api.py:806` | protocol-bound | Z-W; as row 93 |
| 95. knowledge_api::RuntimeFeatures.model_config | 227, 0b835838 | unregistered | RuntimeFeatures: 7 references | protocol-bound | Z-M |
| 96. knowledge_api::StrictApiModel.model_config | 216, d5594bf8 | unregistered | base of 14 classes | protocol-bound | Z-M |
| 97. knowledge_api::SupersessionBody.model_config | 434, 0b835838 | unregistered | `knowledge_api.py:1620` | protocol-bound | Z-M |
| 98. knowledge_api::SupersessionBody.superseding_record_id | 431, 2a446648 | unregistered | `knowledge_api.py:1626,1634,1653`; `max_length=128` | protocol-bound | Identifier grammar, as row 92 |
| 99. knowledge_auto_bundles::_AutoModel.model_config | 195, 99b5683c | unregistered | `_AutoModel`: 14 references | protocol-bound | Z-M |
| 100. knowledge_auto_bundles::_SIGMAS | 1549, 47551604 | unregistered | `knowledge_auto_bundles.py:1556-1567` `_caseless`: when a sigma form is present, `str.lower` on a capital-sigma probe keeps Final_Sigma (`ς`) where Unicode requires it, instead of `casefold` (always `σ`); the code refuses a length change as "Final_Sigma unproven" | protocol-bound | Unicode Default Case Conversion Final_Sigma context, applied to caseless matching of knowledge text; no word list. **Flag N1 (decision 576):** the set names Greek letters, so it is a script-specific branch in `src/`. Reader judgement: protocol-bound (Unicode algorithm, same family as the Unicode tables of `4C-existing-06` rows 56-58); if the PM rules a script-specific branch a per-language rule the row becomes `defect` (repair: probe `str.lower` against `casefold` for every cased code point, or drop the exception) |

## Findings

| ID | Finding | Rows and sites | Class sweep (same owner, by slice of the manifest rows) |
| --- | --- | --- | --- |
| N1 | Row 100 `_SIGMAS` is a Greek-specific branch justified by Unicode Final_Sigma; PM to rule on decision 576 (see row 100). | row 100 | `knowledge_auto_bundles.py`: `4C-existing-06` (Unicode tables) |
| N2 | The roster noun "reference provided with the request" is declared twice (row 22 and `user_supplied_references.py:81`); drift risk, repair optional (import one). Same for `ROUTE_LOCAL`/`VERIFIER_ROUTE_LOCAL` (row 26). | rows 22, 26 | none |
| D-A | U4 `generation_jobs.MAX_ARTIFACT_BYTES` 256 MiB. Wrong result: the store refuses an artifact above it (`generation_jobs.py:1072-1074`, `ValueError`) although the generator client's `max_candidate_bytes` is `ge=1` with no ceiling (`config.py:4055,8268`); a profile that allows a 300 MiB candidate passes load and the candidate fails at storage. Repair: refuse such a profile at load or take the artifact bound from the profile; tests: non-default profile above and below, refusal of the inconsistent pair. | U4 | `generation_jobs.py`: `4C-existing-05` (4 rows), `4C-runtime-04` rows 5-14 |
| D-B | U10 `gpu_lease._LEASE_POLL_SECONDS` and U11 `_MARKER_ATTEMPTS` (R-POLL, R-RETRY): source defaults no caller overrides; `:258` also clamps `poll_seconds` to `<= 1.0`. Repair: validated lease profile values, refused when absent. | U10, U11 | `gpu_lease.py`: `4C-existing-05` (2 rows), `4C-runtime-04` rows 33-37 |
| D-C | U12 `gpu_ledger.MAX_GPU_INDEX` 99: a host with GPU index 100 or more is refused by the lease grammar; `config.py:1367` says the GPU id list has no ceiling. Siblings: `4C-existing-08` U25, `4C-existing-06` W11. Repair: widen the grammar or derive the digits from the discovered topology. | U12 | `gpu_ledger.py`: `4C-existing-05` (1 row), `4C-runtime-04` row 38 |
| D-D | U15 `gpu_preflight_profile.MAX_PROFILE_BYTES` 65,536 (R-U13X): operator-authored profile, no protocol document; largest committed example 5,449 bytes (12.0 times). A larger profile is refused (`:151-153`). Repair: a profile or loader setting, refused when absent. | U15 | `gpu_preflight_profile.py`: `4B-runtime-04` (2), `4C-existing-05` (5), `4C-runtime-04` rows 39, 40 |
| D-E | U22 `images_edit_endpoint._MAX_SHORT_FIELD_BYTES` 64 (R-W): the limit applies to every non-prompt text field (`:296`), among them `model` (`:80-81`), the deployment-chosen model name; a name of 65 or more bytes is refused by the served listener (reasoned from `:296-300`, not reproduced). Repair: a listener limit from the profile or a per-field limit derived from the grammar (digits for `n`, `seed`, `size`). | U22 | `images_edit_endpoint.py`: `4C-existing-05` (4 rows), `4C-runtime-04` row 50 |
| D-F | P1-P3 (R-DOCS2): `approved_directories={"configs"}` at `generation_http_client.py:279`, `images_edit_qualification.py:4028` and `PROFILE_DIRECTORIES` (`gpu_preflight_profile.py:38,40,147`) refuse a profile kept in any other project area; `configs/` is a read location no document names as the only one. Repair: the project-root containment check alone, or a documented directory set. | P1, P2, P3 | `generation_http_client.py`: `4B-runtime-04` (2), `4C-existing-05` (3); `images_edit_qualification.py`: `4B-runtime-04` (1), `4C-existing-05` (10), `4C-existing-06` (7) |

## Unregistered sites (R-GAP): cap-like constants of these 27 owner files that have no manifest row

Found by `.tmp/t93r04/unreg.py`: module-level numeric constants (a value or constant arithmetic) whose name contains `MAX`, `LIMIT`, `BYTES`, `FLOOR`, `SECONDS`, `CHARACTERS`, `CHARS`, `ATTEMPT`, `BOUND`, `COUNT`, `SIZE`, `PIXELS`, `NODES`, `ITEMS`, `WINDOW`, `TIMEOUT`, `DEPTH`, `SIDE`, `RETR`, `BUDGET`, `CAP`, `CEILING`, `MIN_`, `_MS` or `PORT` and that appear in no C13 key of the same file (C13 keys from the manifest, `image_correction/` prefix mapped to `src/`). **37 sites in 14 of the 27 files; the scan is by name: inline literal bounds (`le=`, `lt=`, `max_length=`, `maxItems`: 88 occurrences in the owner files, counted, not enumerated) and constants without those words are not enumerated (`unmeasured`).** These are not manifest rows and are not admitted; the classes are the reader's proposals for the registry slice or 4E. "recorded" means the site already has a row in the named earlier evidence file; its class is quoted from there. Provisional = the refusal branch or a test was not read.

| ID | Site and consumer | Proposed class | Reason / next check |
| --- | --- | --- | --- |
| U1 | `generation_correction.py:77` `_POLL_SECONDS` 0.25 (default of `poll_seconds`, `:116`; slept at `:334`) | recorded: `4C-existing-08` U48, defect | R-POLL: no caller passes `poll_seconds` (grep over `src`), so the source default is used |
| U2 | `generation_http_client.py:105` `_MAX_SMALL_BODY_BYTES` 65,536 | safety-bound (provisional) | comment `:103-104`: an error or identity body is read to this size, only its code kept; same reading as `4C-runtime-02` U17; the refusal branch was not read |
| U3 | `generation_jobs.py:72` `RECORD_BYTES_PER_CANDIDATE` 4,096 (inside `MAX_RECORD_BYTES` `:75`, enforced `:345`) | protocol-bound (R-OVH) | per-candidate reserve of a derived byte budget; the comment `:70-71` names `test_generation_n_bound.py::test_record_bytes_per_candidate_stay_within_the_reserve`, which exists (`:69`); not run, not read |
| U4 | `generation_jobs.py:78` `MAX_ARTIFACT_BYTES` 268,435,456 (`:1072-1074` `ValueError`) | defect (R-K4, low, latent) | D-A: clamps `max_candidate_bytes`, a profile value with no ceiling |
| U5 | `generation_pipeline.py:333` `_MINIMAL_RECORD_ITEMS` 32 (`:6079` slices the cap list of a persistence-fallback record) | safety-bound (provisional, R-TRUNC) | the slice is silent, but 14 `CAP_*` reason constants exist by name (grep), so at most 14 distinct codes against 32; whether the list can repeat a code is not read |
| U6 | `generation_pipeline.py:340` `_MAX_STORED_CAPS` 128 (`:6247-6252` raises `ResumeRefusedError(PROGRESS_UNREADABLE)`) | safety-bound | explicit refusal; 128 / 14 = 9.1 times the code count |
| U7 | `generation_prompt_composition.py:29` `_MAX_SUBJECT_CHARACTERS` 256 | protocol-bound | equals `GenerationReferenceRecord.subject` `max_length=256` (`generation_references.py:274`); a copy of the schema width |
| U8 | `generation_request_images.py:65` `_SUBJECT_LIMIT` 256 (`:101` guard) | protocol-bound | as U7 (comment calls it safety-bound; same value and consumer); N2-type drift: three copies of 256 |
| U9 | `global_structure_metrics.py:51` `SOBEL_MINIMUM_SIDE` 3 | protocol-bound | mathematical domain: the 3x3 Sobel kernels need a pixel with eight neighbours (comment `:50`) |
| U10 | `gpu_lease.py:55` `_LEASE_POLL_SECONDS` 0.05 (default `:256`, clamp `0 < poll_seconds <= 1.0` `:258`) | defect (R-POLL) | D-B |
| U11 | `gpu_lease.py:82` `_MARKER_ATTEMPTS` 8 (`:357` loop) | defect (R-RETRY, low) | D-B: retry count chosen in source, no protocol document |
| U12 | `gpu_ledger.py:61` `MAX_GPU_INDEX` 99 (`_GPU_KEY` `:62` one or two digits) | defect (R-SW) | D-C |
| U13 | `gpu_ledger.py:65` `LEDGER_MAX_BYTES` 1,048,576 | safety-bound (provisional) | comment `:63-64`: an entry is under 100 bytes, so thousands of holders fit; a larger file is refused, never truncated; the entry size is the comment's number (`unmeasured`) |
| U14 | `gpu_ledger.py:68` `LEDGER_MAX_JSON_DEPTH` 5 | protocol-bound | container depth of the `gpu-lease/3` document: root, gpus, record, entries, entry = 5 (comment `:66-67`) |
| U15 | `gpu_preflight_profile.py:37` `MAX_PROFILE_BYTES` 65,536 (`:148-153`) | defect (R-U13X) | D-D; the same name appears in `4C-existing-08` U43 (provisional protocol-bound); that module was not checked, so the two sites are not asserted to be the same |
| U16 | `image_generation.py:75` `ROUTE_N_PARSER_BOUND` 999,999 | protocol-bound | six decimal digits, the Images Edit form grammar (`images_edit_endpoint.py:100-101` `_N_TEXT` `{0,5}`); decision 278 "not a product maximum"; larger requests are split |
| U17 | `image_generation.py:82` `MAX_CANDIDATES_PER_JOB` 10,000 | protocol-bound | `10**CANDIDATE_INDEX_DIGITS` (4): every index the candidate route can name (`:77-81`); decision 278 |
| U18 | `image_transfer.py:74` `MAX_SOURCE_READ_BYTES` 134,217,728 (`audit_provider_clients.py:355-356` refuses above it) | safety-bound | memory guard on one whole-file read: about three copies resident = about 0.4 GB (comment `:66-72`); refusal before any decode; the fitted-bytes bound stays a profile value |
| U19 | `image_transfer.py:76` `_SIXTEEN_BIT_MAX` 65,535 | protocol-bound | nominal range of a 16-bit sample (comment `:75`) |
| U20 | `image_transfer.py:77` `_EIGHT_BIT_MAX` 255 | protocol-bound | nominal range of an 8-bit sample |
| U21 | `images_edit_endpoint.py:92` `_MASK_BIT_DEPTH` 8 | safety-bound | comment `:90-91`: a 16-bit alpha would narrow silently and hide partial alpha; refused by name |
| U22 | `images_edit_endpoint.py:96` `_MAX_SHORT_FIELD_BYTES` 64 (`:296`) | defect (R-W, low) | D-E |
| U23 | `images_edit_endpoint.py:97` `_MAX_HEADER_BYTES` 1,024 (`:323` `max_header_size`) | protocol-bound (provisional) | multipart part-header bound; the headers are `Content-Disposition` and `Content-Type` of a client built by this repository, `max_header_count=2`; the filename length was not measured |
| U24 | `images_edit_endpoint.py:104` `_MAX_SEED` 0x7FFF_FFFF_FFFF_FFFF | protocol-bound | signed 64-bit seed wire envelope (`_SEED_TEXT` `{1,19}`); same value as `SEED_LIMIT` (`image_generation.py:52`) |
| U25 | `images_edit_qualification.py:239` `MAX_SERVICE_INFO_BYTES` 4 MiB | recorded: `4C-existing-06` W1, safety-bound | |
| U26 | `images_edit_qualification.py:240` `MAX_SEED` 0x7FFF_FFFF_FFFF_FFFF | protocol-bound | as U24 (this name is not in `4C-existing-06`) |
| U27 | `images_edit_qualification.py:241` `MAX_CPU_SAMPLES` 100,000 | recorded: `4C-existing-06` W3, defect | |
| U28 | `images_edit_qualification.py:1306` `_MAX_ERROR_BODY_BYTES` 65,536 | recorded: `4C-existing-06` W4, safety-bound | |
| U29 | `images_edit_qualification.py:1346` `_RECEIVE_CHUNK_BYTES` 65,536 | recorded: `4C-existing-06` W5, protocol-bound | |
| U30 | `images_edit_qualification.py:1350` `_MAX_INFORMATIONAL_RESPONSES` 8 | recorded: `4C-existing-06` W6, safety-bound | |
| U31 | `images_edit_qualification.py:1357` `_MAX_INFO_INTEGER` 2**62 | recorded: `4C-existing-06` W7, protocol-bound | |
| U32 | `images_edit_qualification.py:1358` `_MAX_INFO_NUMBER` 1e15 | recorded: `4C-existing-06` W8, protocol-bound | |
| U33 | `images_edit_qualification.py:1359` `_MAX_INFO_ITEMS` 4,096 | recorded: `4C-existing-06` W9, defect | |
| U34 | `images_edit_qualification.py:1360` `_MAX_INFO_REQUEST_IDS` 1,024 | recorded: `4C-existing-06` W10, defect | |
| U35 | `images_edit_qualification.py:1361` `_MAX_GPU_ID` 99 | recorded: `4C-existing-06` W11, defect | |
| U36 | `judging_report.py:61` `MAX_DOCUMENT_BYTES` 16 MiB | recorded: `4C-existing-06` W15, safety-bound | |
| U37 | `knowledge_api.py:138` `_MIN_PAGE_SIZE` 1 | recorded: `4C-existing-06` W16, protocol-bound | |

**Path allowlists (second script: every `approved_directories=` argument in the owner files, 15 occurrences):**

| ID | Site | Proposed class | Reason |
| --- | --- | --- | --- |
| P1 | `generation_http_client.py:279` `{"configs"}` | defect (R-DOCS2) | D-F |
| P2 | `images_edit_qualification.py:4028` `{"configs"}` | defect (R-DOCS2) | D-F |
| P3 | `gpu_preflight_profile.py:38,40` `PROFILE_DIRECTORIES`, `RUNTIME_PROFILE_DIRECTORIES`, used `:147` | defect (R-DOCS2) | D-F |
| P4 | `{"runs"}` at `image_generation.py:876,965`; `images_edit_qualification.py:706,903,3608` | safety-bound (R-PATH) | CLAUDE.md names `runs/` (`4C-existing-03` S5 measured line 57) |
| P5 | `{".tmp"}` at `gpu_lease.py:760` | safety-bound (R-PATH) | CLAUDE.md names `.tmp/` (same measurement) |
| P6 | `approved_directories=None` at `generation_jobs.py:441,444,455,460,487,1396` | protocol-bound | no narrowing: project-root containment only; paths come from the profile |

Census of the 37 sites (counted by `.tmp/t93r04/census.py` from the table above): protocol-bound 16, safety-bound 10, defect 11 (16 + 10 + 11 = 37); of them 24 new (protocol-bound 12, safety-bound 6, defect 6) and 13 recorded earlier (U1, U25, U27-U37: defect 5, safety-bound 4, protocol-bound 4) (24 + 13 = 37). Path allowlists: defect 3, safety-bound 2 (P4 5 occurrences, P5 1), protocol-bound 1 (P6, 6 occurrences); occurrences 3 + 5 + 1 + 6 = 15.

## Job B: pending sites of `4C-existing-06`, `-08`, `-10` closed in this turn (the three files were edited at the named rows)

| Site | Measurement (this turn) | Result |
| --- | --- | --- |
| `4C-existing-06` W49 | read-only `os.stat` in the parent directory of the named `plan.json` (`runs/r3-gpu-armb-arms/b-20261012-223943/`): `environment.json` 919, `plan.json` 3,174, `run-summary.json` 14,806 bytes; 67,108,864 / 14,806 = 4,532 times; `method_comparison.py:667-678` reads the three with `limit=MAX_RUN_DOCUMENT_BYTES` and a named `ComparisonError` code | `safety-bound` |
| `4C-existing-06` W42 | `os.listdir` of `runs/lmf1`, `runs/lmf3`, `runs/lmf2`: `FileNotFoundError` for all three (0 entries) | stays `pending` (no LMF-1 report exists) |
| `4C-existing-08` U7 | `docs/note/N016-qwen-image-2-1-weellm-service-planning.md:28,43` cite the official repository ("up to ten reference images", refresh 2026-09-23) and the model release ("a maximum of ten input/reference images"); `reference_generation.py:82-86` | `artifact-bound` (documented in-repo; official page not re-fetched, no network) |
| `4C-existing-08` U22 | `MAX_PAYLOAD_LANGUAGES` 8 is the `maxItems` of the planner wire schema (`planner_wire_schema.py:309`) and of the parser (`requirement_ledger.py:940,1309`); no document names 8; precedent: row 1 of `4C-existing-08` (width in a reply schema, R-W, `defect`) | `defect` (R-W, by analogy) |
| `4C-existing-08` U23 | `MAX_FIELD_REASONS` 16: reasons of one item are deduplicated (`language_fields.py:418` `dict.fromkeys`) and come from 12 straight-line `reasons.append` sites (`:369-408`) plus `duplicate_span_conflict` (`:462`): at most 13 < 16 | `safety-bound` |
| `4C-existing-08` U28 | `MAX_LINEAGE_BYTES` 1,048,576: schema worst case at contract bounds is 64 references x (2 x 64 ids x (128 + 3) + 3 identifiers) = about 1.10 MB (arithmetic, `reviewed_plan_lineage.py:171-177,217`, `contracts.py:82-88`), above the bound; `encode_lineage` raises at `:390` | `defect` (R-M: schema-admissible record refused; latent while references are at most 13) |
| `4C-existing-08` U29 | `MAX_LINEAGE_ITEMS` 64: references are capped per route by `max_reference_images` (Gemini `le=13`, `config.py:2508` with `generation_registry.py:101-102`; Qwen 9; FLUX.2 Klein 4; wire 10, `config.py:2719`), all below 64 | `safety-bound` (re-check if the `REFERENCE_WIRE_MAX_IMAGES` cap is lifted) |
| `4C-existing-08` U35 | `MAX_ROUTE_A_ASSETS` 4,096: assets per pick come from the pool wire, capped at `MAX_WIRE_ASSET_IDS` 256 (`concept_retrieval_contracts.py:36,137-139`, `concept_pool_contracts.py:103`): 4,096 / 256 = 16 times | `protocol-bound` |
| `4C-existing-08` U36 | `MAX_ROUTE_A_RECORDS` 4,096: records are the sent allocations of one keyword (`route_a_evidence.py:141-143`); `GenerationBundle.allocations` has no `max_length` (`generation_references.py:529,930`) | stays `pending`: next check is the allocator's per-keyword send maximum (profile reference caps) |
| `4C-existing-10` X14 | `MAX_CANDIDATE_INDEX` 1,024: the index runs `0..len(route_chain)-1` (`candidate_coordinator.py:650,792`); `route_chain` = `ordered_service_ids` (`max_length=64`) + `fallback_service_ids` (`max_length=64`) (`config.py:8218-8220,8243-8245`), so at most 127 | `safety-bound` (8.1 times margin; the 64-route caps are profile counts capped in source, a separate `config.py` row) |
| `4C-existing-10` X6 | `MAX_RECORD_BYTES` of the WP8 run store: no path of a real WP8 record is named in the repository documents; `runs/` listing is outside R-STAT | stays `pending` |

## Handoff

- **Current status:** slice 4C-runtime-04 classified: 100 of 100 rows with one class (98 protocol-bound, 2 artifact-bound), 0 pending, 0 dead; 37 cap-like `Unregistered sites` (24 new: 6 defect, 6 safety-bound, 12 protocol-bound; 13 recorded earlier) and 15 path-allowlist occurrences. Job B: 8 of the 11 named pending sites closed (W49, U7, U22, U23, U28, U29, U35, X14); W42, U36, X6 stay pending with the missing measurement named. Evidence in this file and the three edited files; no source, test or registry change; scratch `.tmp/t93r04/` deleted.
- **What was already done:** every row read at its manifest line by AST; reference counts; the state machine, lease label set, public-runtime cross-checks and Final_Sigma code read; two name-scans for unregistered cap constants and `approved_directories`; sizes measured by `os.stat` under the R-STAT limit.
- **What the next agent must do:** the registry slice assigns the first classes of the 100 rows (rows 41, 65 `artifact-bound`); 4E repairs D-A to D-F; the PM rules N1 (row 100, decision 576); a reader closes W42 (an LMF-1 report path), U36 (allocator per-keyword maximum) and X6 (a real WP8 run record size).
- **What must not be repeated:** the two name-scans, the `os.stat` of the named `runs/` paths, the reads listed under Method.
