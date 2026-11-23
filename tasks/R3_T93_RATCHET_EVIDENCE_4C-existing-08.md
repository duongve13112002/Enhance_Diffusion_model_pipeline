# T93-RATCHET evidence, slice 4C-existing-08 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (`sha256sum`, this turn). Assigned 100, completed (one class) 100, pending 0. Every row: prior status `unchanged`, ordinal 1, a prior class (reason IDs 11, 15, 20, 23, 24, 3, 53, 54). The slice cluster is C25 (tables of existing equal-count keys). Keys drop the `src/image_correction/` prefix; the digest column is the first 8 hex characters of the manifest digest. No source, test or registry change.

## PM rulings applied

Rulings at the top of the 4B-config-01, 4B-runtime-02..-05, -08, -10, 4B-existing-01..-03 and 4C-existing-02..-04 files (P-1, R-K1, R-K4, R-W, R-SW, R-U3, R-U13X, R-U18, R-M, R-TLS, R-PATH, R-DENY, R-95, R-X1, R-PINLEN, R-HD97, R-MEAS) and the shared reasons of the 4C-existing-01 and -03 files (S1-S6, orphan table). R-POLL, R-RETRY and R-TRUNC (not yet in the -05 file when read) were applied as the brief states them. **No row is a width, count or floor except row 1** (a 512-character width inside a reply schema) **and row 63** (the same width through `CONCEPT_MAX_CHARACTERS`); the other 98 rows are vocabularies, key sets, export lists, slot lists, struct layouts or directory sets. R-PATH decides rows 69, 70, 72; R-W/R-U3 decides rows 1, 63. R-DENY applies to no row. Shared reasons: **Z1** closed vocabulary of machine identifiers whose producer and consumer in this repository agree, no user-language word is interpreted; **Z2** `__all__` export list (AST check this turn over the 28 lists of this slice: 0 undefined, 0 duplicates); **S1** closed key set refused on mismatch; **S3** `check_capabilities` (`resource_settings.py`, 4C-existing-03 S3) refuses a name outside the set; **S5** R-PATH directory allowlist (4C-existing-03 S5, `paths.py:74-100`).

## Method and measured results (scratch `.tmp/t93c8/`, stdlib `ast` and text scans only; deleted at handoff)

- **Line check:** a script printed the AST statement at each manifest line: 100 of 100 found (0 `NOT FOUND`).
- **Reference counts** (word-boundary scan over `src/image_correction`, `scripts`, `tests`, `tools`, per name): every non-`__all__` name has at least one reader outside its definition line (rows 24, 25, 29, 33, 37-39, 41, 47, 49, 57, 59 have exactly one, the typed field or check named in the row); 0 orphan tables in this slice.
- **`__all__` check:** 28 lists (rows 2, 3, 4, 7, 9, 12, 13, 14, 16, 21, 34, 44, 45, 46, 48, 50-54, 56, 58, 65, 68, 78, 79, 88, 90), 0 undefined names, 0 duplicates; the other 72 rows are not `__all__` lists.
- **Measured values:** `docs/` and `prompts/vlm/schema-repair.md:10-17` state no width for the repair reply `reason` (row 1); the parser refuses `len(reason) > 512` at `qwen_client.py:2189`. `config.py:1367` says the GPU id list has "no ceiling, because a deployment decides it" (unregistered site U25). `SQLITE_COUNT_LIMIT_MAX` = 2**62 (`wait_limits.py:110`). Largest committed profile `configs/dev.yaml` 126,838 bytes (`ls`); no committed sweep or reranker profile file exists (so U24, U43 are unmeasured).
- **Not run (reason):** cap/table witness (`tests/support/` is frozen pending a user decision; superseded: the e855bceb gate verified the manifest and the source is unchanged since; digests are the manifest's own, not recomputed); the sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers` (read-only slice, no source changed); no `image_correction` import probe (heavy import), no network, so Win32, HTTP, Unicode, Fetch Metadata and model-card documents were not re-fetched.

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

| Prior status | Prior class | Final class | Rows |
| --- | --- | --- | ---: |
| unchanged | protocol-bound (95) | protocol-bound | 87 |
| unchanged | protocol-bound | defect | 4 |
| unchanged | protocol-bound | artifact-bound | 2 |
| unchanged | protocol-bound | safety-bound | 2 |
| unchanged | artifact-bound (1) | artifact-bound | 1 |
| unchanged | safety-bound (4) | safety-bound | 4 |
| total | | | 100 (manifest rows 100) |

Final: protocol-bound 87, safety-bound 6, artifact-bound 3, defect 4, configurable 0, test-only 0, pending 0 (87 + 6 + 3 + 4 = 100). Changed from the registry (8 rows): 1, 63, 70, 72 `protocol-bound` to `defect`; 5, 6 to `artifact-bound`; 18, 69 to `safety-bound`. The other 92 rows keep the registry class, re-checked against source and consumer. No row is `configurable` (each table is a source vocabulary, not a profile value), so no producer chain or override test is owed.

## Rows

| # key | Line, digest | Prior | Consumer and contract | Class | Reason / next action |
| --- | --- | --- | --- | --- | --- |
| 1. qwen_client::_SCHEMA_REPAIR_ENVELOPE_SCHEMA | 348, 8eb1b931 | unchanged [protocol-bound] | sent as `response_schema` of the repair call (`:903`); the reply is parsed by `_parse_repair_envelope` (`:2183-2196`): exact keys, `1 <= len(reason) <= 512`, else `invalid_repair_response` | defect | **Changed from the registry.** The 3 keys and the status enum are the repair envelope (`prompts/vlm/schema-repair.md:16-17`), but the 512 width of the model-written `reason` is in no document (prompt file states none). R-U3/R-W. Wrong result: a repair reply with a valid `repaired` object and a 513-character `reason` is refused (`invalid_repair_response`), so the structural repair fails on a diagnostic string. Repair (4E): drop the width on `reason` (not used for any decision) or take it from a required profile value; witnesses: a 513-character reason accepted, an empty one still refused |
| 2. qwen_embedding_artifacts::__all__ | 173, 6ea2e917 | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 3. qwen_embedding_backend::__all__ | 663, 17f1750c | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 4. qwen_reranker_artifacts::__all__ | 135, 93ccaf68 | unchanged [protocol-bound] | 7 exports | protocol-bound | Z2 |
| 5. qwen_reranker_backend::(_NO_TOKEN, _NO_ID) | 62, 0437a275 | unchanged [protocol-bound] | `:447` `convert_tokens_to_ids("no") != 2152` refuses with `reranker_runtime_incompatible` ("differ from the pinned card") | artifact-bound | **Changed from the registry.** The id is a property of the pinned Qwen3-Reranker tokenizer, verified at load. The model card itself was not re-fetched (`unmeasured`) |
| 6. qwen_reranker_backend::(_YES_TOKEN, _YES_ID) | 61, 0fc2ffd8 | unchanged [protocol-bound] | `:447`, token `yes` id 9693 | artifact-bound | as row 5 |
| 7. qwen_reranker_backend::__all__ | 584, d8678e22 | unchanged [protocol-bound] | 7 exports | protocol-bound | Z2 |
| 8. qwen_smoke::_WindowsProcessMemoryCounters._fields_ | 55, 22785930 | unchanged [protocol-bound] | `ctypes.Structure` laid out for `GetProcessMemoryInfo` (`:852`, `:867`); 10 fields, one per member of the Win32 `PROCESS_MEMORY_COUNTERS` | protocol-bound | Native structure layout; the Win32 header was not re-fetched (from knowledge) |
| 9. reader_judges::__all__ | 377, 461d2e69 | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 10. reference_generation::_FILENAME_SUFFIX | 108, cdc483d8 | unchanged [protocol-bound] | `:645` a media type outside the 3 is refused; `:649` suffix of the stored reference | protocol-bound | S3 |
| 11. reference_generation::_REFERENCE_TEXT_FIELDS | 102, 698ef8d4 | unchanged [protocol-bound] | `:284` a multipart field outside this set and the canvas field is refused `unsupported_field` | protocol-bound | S1 (the Images Edit text fields this route accepts) |
| 12. reference_image_channel::__all__ | 148, a555505b | unchanged [protocol-bound] | 4 exports | protocol-bound | Z2 |
| 13. reference_judge_providers::__all__ | 523, 0f6933b3 | unchanged [protocol-bound] | 7 exports | protocol-bound | Z2 |
| 14. reference_pipeline::__all__ | 207, 0d5cb568 | unchanged [protocol-bound] | 5 exports | protocol-bound | Z2 |
| 15. reference_prompt_compiler::_ROLE_PHRASES | 96, fc0e0f93 | unchanged [protocol-bound] | `:540` `.get(role)` for a `ReferenceRole`; `:162` the phrases join a fixed phrase set | protocol-bound | Z1; English prompt text keyed by an enum, rendered into the compiled prompt, never matched against input (decision 576, CLAUDE.md section 1) |
| 16. reference_prompt_compiler::__all__ | 733, 4b59850d | unchanged [protocol-bound] | 21 exports | protocol-bound | Z2 |
| 17. reference_retrieval::_LEXICAL_COLUMN_NAMES | 92, 5e2653b1 | unchanged [protocol-bound] | `:398`, `:817` column id to FTS column (`searchable_text`, `searchable_folded`) | protocol-bound | Z1; keys equal `LexicalColumn` |
| 18. references::STANDARD_PROHIBITED_TRANSFERS | 339, e2ab6dcb | unchanged [protocol-bound] | `:375` a policy whose `prohibited_properties` lacks one of the 14 is refused; `:378` a property both allowed and prohibited is refused; consumers `knowledge_curator_import.py:88,452,1137,1372`, `scripts/r3_e2e/tool_config.py:27,324` | safety-bound | **Changed from the registry.** Fail-closed floor of reference transfer (a profile can never allow one of the 14 groups); `docs/note/N003-reference-knowledge-architecture.md:193` names the standard groups (the first 11 read; the full list was not compared). Whether a deployment may want to allow a group (for example `style`) is a PM question, not a defect here |
| 19. region_replan::AttemptOutcome | 38, 20406a79 | unchanged [protocol-bound] | typed field `:82` (4 members) | protocol-bound | Z1; same name as row 81 with other members (N1) |
| 20. reply_failure_evidence::REFERENCE_SCHEMA_FIELDS | 51, df4128d0 | unchanged [protocol-bound] | `:61` builds the codes `schema_violation:<name>` | protocol-bound | Z1 (field names of the reference verdict reply) |
| 21. reply_failure_evidence::__all__ | 156, 8aaca6b5 | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 22. requirement_ledger::CountBasisName | 821, 66491c69 | unchanged [protocol-bound] | `:851`, `:1235`; `planner_wire_schema.py:27,117`, `count_reading_carrier.py:42,62`, `visual_verifier.py:71,176` | protocol-bound | Z1 |
| 23. requirement_ledger::CountUnitName | 822, 9bb42643 | unchanged [protocol-bound] | `:856`, `:1238`; same consumers as row 22 | protocol-bound | Z1 |
| 24. requirement_ledger::FieldStatusName | 823, 314945a1 | unchanged [protocol-bound] | typed `status` `:894` | protocol-bound | Z1 |
| 25. requirement_ledger::OrderCheckOutcome | 402, a230b313 | unchanged [protocol-bound] | typed `outcome` `:424` (6 members) | protocol-bound | Z1 |
| 26. requirement_ledger::PlannerCaptureLabel | 95, 6bbf505f | unchanged [protocol-bound] | `:484`, `audit_reply_failure.py`, `planner_failure_capture.py` | protocol-bound | Z1 |
| 27. requirement_ledger::PolarityName | 826, 5d754a94 | unchanged [protocol-bound] | `:909`, `:1233`, `planner_wire_schema.py:29,115` | protocol-bound | Z1 |
| 28. requirement_ledger::RelationTypeName | 832, b1c5fa98 | unchanged [protocol-bound] | `:884`, `:1251`, `planner_wire_schema.py:30,131`, `tests/unit/test_relation_fields.py` | protocol-bound | Z1; the members `left of`, `right of`, `next to` are wire enum values (prompt contract), not matched against user text |
| 29. requirement_ledger::SegmentShapeName | 824, dab42cb6 | unchanged [protocol-bound] | typed `shape` `:925` | protocol-bound | Z1 |
| 30. requirement_ledger::_BINDING_MESSAGES | 1362, 327dfbe9 | unchanged [protocol-bound] | `:1336` `PydanticCustomError(code, _BINDING_MESSAGES[code])`; `tests/unit/test_planner_schema_codes.py:25,332` | protocol-bound | Fixed diagnostic text per error code |
| 31. requirement_planner::PLANNER_ILLUSTRATIONS | 1932, a0686857 | unchanged [protocol-bound] | `:1964` `_render_illustrations` renders the examples into the planner prompt; pinned by `tests/unit/test_planner_binding_invariants.py` and `test_prompt_value_registry.py` | protocol-bound | Versioned prompt text, English by default (CLAUDE.md section 1); examples are never matched against input |
| 32. reranker::RERANKER_REMOVED_KEYS | 67, 8d43cb17 | unchanged [protocol-bound] | `:152` `refuse_removed_resource_keys(...)`; `tests/unit/test_reranker.py:24,180,187` | protocol-bound | S4 of 4C-existing-03 (removed legacy keys refused with the new name) |
| 33. reranker::RerankerAttention | 80, ebabb1d6 | unchanged [protocol-bound] | typed `attention_implementation` `:133` (`eager`, `sdpa`) | protocol-bound | Z1; that the installed `transformers` accepts both values was not probed (`unmeasured`) |
| 34. reranker::__all__ | 260, 0a2fad3c | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 35. resource_admission::HostServiceKind | 54, 252f5c67 | unchanged [protocol-bound] | `:78`, `host_service_set.py:50,60`, `tests/unit/test_pool_member_resources.py` | protocol-bound | Z1 |
| 36. resource_admission::IdleResidency | 58, 23e6bf22 | unchanged [protocol-bound] | `:160` `idle_residency not in get_args(IdleResidency)` refuses | protocol-bound | Z1 |
| 37. resource_settings::ResourceCap | 33, fead8a62 | unchanged [protocol-bound] | `cap` `:87` | protocol-bound | S3 |
| 38. resource_settings::ResourceDevice | 31, eda42e71 | unchanged [protocol-bound] | `device` `:79` | protocol-bound | S3 |
| 39. resource_settings::ResourceReleaseProof | 42, 35a2ee29 | unchanged [protocol-bound] | `release_proof` `:56` | protocol-bound | S3 |
| 40. resource_settings::ResourceShare | 32, 6b8e0dca | unchanged [protocol-bound] | `share` `:86`, `resource_admission.py:46,147,158` | protocol-bound | S3 |
| 41. resource_settings::ResourceUnload | 36, 4c149dfa | unchanged [protocol-bound] | `unload` `:54` | protocol-bound | S3 |
| 42. resources::PRECISION_ENTRYPOINTS | 1085, 2285cabf | unchanged [protocol-bound] | `:1149` an observed entrypoint outside it is refused; `:1208` refuses an unknown entrypoint; `sam_count_dump.py:103` | protocol-bound | Z1 (14 entrypoint names); equality with the real entrypoints is `unmeasured` |
| 43. result_gate::OptionalCheckMode | 50, 987ae145 | unchanged [protocol-bound] | `unverifiable` and `violated` `:79-80` (`block`, `advisory`) | protocol-bound | Z1 |
| 44. reviewed_authorizations::__all__ | 3243, 98f0348d | unchanged [protocol-bound] | 7 exports | protocol-bound | Z2 |
| 45. reviewed_plan_lineage::__all__ | 471, d31c772f | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 46. rights_classes::__all__ | 187, f06213e1 | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 47. round_agreement::_DECIDING | 38, 5987113a | unchanged [protocol-bound] | `:233` a round is not agreed unless both report keys `requirements` and `intent_met` read `meets` | protocol-bound | Z1 (key names of the judge report) |
| 48. route_a_context::__all__ | 197, 760a2e93 | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 49. route_a_credential_shape::_GAP_CATEGORIES | 62, fef56e73 | unchanged [safety-bound] | `:71` a character of these Unicode categories (`Cc Cf Cs Co Cn Mn Me Mc`) counts as a gap in a credential shape | safety-bound | Unicode General_Category codes, structure not a word list; refusal is the credential-shape check |
| 50. route_a_credential_shape::__all__ | 121, f238e30f | unchanged [protocol-bound] | 5 exports | protocol-bound | Z2 |
| 51. route_a_evidence::__all__ | 164, 567fb23f | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 52. route_a_provider::__all__ | 151, a26e5f24 | unchanged [protocol-bound] | 12 exports | protocol-bound | Z2 |
| 53. route_a_reply_capture::__all__ | 178, c45e4f96 | unchanged [protocol-bound] | 5 exports | protocol-bound | Z2 |
| 54. route_a_reply_failure::__all__ | 177, 4322a7d8 | unchanged [protocol-bound] | 5 exports | protocol-bound | Z2 |
| 55. safe_artifact_io::_NO_CLOBBER_PUBLISHERS | 106, a5c18917 | unchanged [protocol-bound] | `:64` `.get(os.name)`; `None` raises `NoClobberPublishUnsupportedError` (`:65-68`, "no fallback to a replacing rename"); `tests/unit/test_artifact_publish_race.py` | protocol-bound | Implemented primitives of the two supported platforms (CLAUDE.md section 4); no silent fallback |
| 56. safe_artifact_io::__all__ | 255, e025d333 | unchanged [protocol-bound] | 6 exports | protocol-bound | Z2 |
| 57. sam3_artifacts::_SAM3_TRANSFORMERS_FILES | 33, bf0348dc | unchanged [artifact-bound] | `:164` a manifest whose `(role, filename)` set differs is refused | artifact-bound | Exact file set of the pinned SAM 3 Transformers snapshot |
| 58. sam_count_dump::__all__ | 790, 6288563f | unchanged [protocol-bound] | 13 exports | protocol-bound | Z2 |
| 59. sam_count_dump_records::FooterStatus | 39, 5bea0852 | unchanged [protocol-bound] | `:194`, `sam_count_dump.py:68,148,700` | protocol-bound | Z1 |
| 60. sam_count_dump_records::VARIANT_KINDS | 38, 791869ac | unchanged [protocol-bound] | `:78` `set(self.phrases) != set(VARIANT_KINDS)` refuses | protocol-bound | Z1; equals rows 61, 74 (AST literal) |
| 61. sam_count_dump_records::VariantKind | 37, a7a876be | unchanged [protocol-bound] | `:74`, `sam_count_dump.py:75,221` | protocol-bound | Z1; N1 (duplicate of row 74) |
| 62. sam_count_route::CLEAN_SAM_COUNTS | 90, 48c0a14c | unchanged [protocol-bound] | `:693` a record with another status is not a clean count; `candidate_coordinator.py:2436,2473`, `sam_count_sweep.py:47,131,498` | protocol-bound | Z1 |
| 63. sam_count_route::CONCEPT_SCHEMA | 102, 79088df1 | unchanged [protocol-bound] | reply schema of the concept call (`:128`, `:166`, `:178`); `maxLength` = `CONCEPT_MAX_CHARACTERS` 512 for the model-written English noun phrase; `:140` refuses a longer reply | defect | **Changed from the registry.** Same width as unregistered site U39 and the T9 family of `..._4B-runtime-08.md` (R-W: a width on model-written free text). Wrong result (reasoned, reach `unmeasured`): a legal noun phrase above 512 characters is refused though the plan entity text allows 4,096. Repair (4E): as T9. The key set and `additionalProperties: false` are the schema itself |
| 64. sam_count_route::SamCountStatus | 76, cfb6529b | unchanged [protocol-bound] | `:465`, `:489`, `:546`, `count_qualification.py:145,939` | protocol-bound | Z1 |
| 65. sam_count_route::__all__ | 698, 97b0c629 | unchanged [protocol-bound] | 27 exports | protocol-bound | Z2 |
| 66. sam_count_sweep::CountStatus | 60, 2b8fbd1d | unchanged [protocol-bound] | `:119`, `:130`, `:267`, `language_fields.py:536` | protocol-bound | Z1 |
| 67. sam_count_sweep::Reading | 61, 91068218 | unchanged [protocol-bound] | `:221` return type of `reading_of`; 22 readers (`model_memory_pass.py` and others; same name, other uses not separated) | protocol-bound | Z1 |
| 68. sam_count_sweep::__all__ | 774, e98bdbcf | unchanged [protocol-bound] | 19 exports | protocol-bound | Z2 |
| 69. sam_count_sweep_profile::DUMP_DIRECTORIES | 47, 885e3fc1 | unchanged [protocol-bound] | `sam_count_sweep.py:759`, `sam_count_dump.py:574` `resolve_inside(paths, ..., DUMP_DIRECTORIES)`; `tests/unit/test_sam_count_sweep_profile.py:20,225` | safety-bound | **Changed from the registry.** S5, R-PATH: the only member `runs` is a documented area (CLAUDE.md section 6) |
| 70. sam_count_sweep_profile::INPUT_DIRECTORIES | 48, 86716abe | unchanged [protocol-bound] | `scripts/sam_count_sweep.py:56` `resolve(..., INPUT_DIRECTORIES, require_exists=True)` for the dump input | defect | **Changed from the registry.** R-PATH: `configs` and `data` are named by neither CLAUDE.md section 6 nor `docs/model-storage.md` (0 hits, 4C-existing-03). Wrong result: a dump input under `.tmp/` or `models/` is refused with `ProjectPathError` while `configs/` and `data/` are accepted only because this set lists them. Repair (4E): as S5 (required profile or tool field under the project root, or document the areas; PM call). Low severity |
| 71. sam_count_sweep_profile::OverlapMetric | 40, 9bc524e3 | unchanged [protocol-bound] | typed `metric` `:144` (`iou`, `containment`) | protocol-bound | Z1 |
| 72. sam_count_sweep_profile::RUNTIME_PROFILE_DIRECTORIES | 49, d6f45b1c | unchanged [protocol-bound] | `gpu_preflight.py:589` `approved_directories=RUNTIME_PROFILE_DIRECTORIES`; `gpu_preflight_profile.py:40` | defect | **Changed from the registry.** R-PATH as row 70 (`configs` undocumented). Wrong result: a runtime profile named under another documented area (for example `.tmp/` for a scratch profile) is refused. Repair: as row 70 |
| 73. sam_count_sweep_profile::SelectionMetric | 41, 7f312c79 | unchanged [protocol-bound] | typed `metric` `:173` (4 members) | protocol-bound | Z1 |
| 74. sam_count_sweep_profile::VariantKind | 39, a7a876be | unchanged [protocol-bound] | `:153`, `sam_count_dump.py:75,221` | protocol-bound | Z1; N1 (duplicate of row 61) |
| 75. secrets::_CURRENT_IDENTITY_ALIASES | 54, 55e07123 | unchanged [safety-bound] | `:374` an SDDL trustee alias resolves to a SID pattern (`S-1-5-18/19/20`, RID 500/501); `tests/unit/test_windows_identity_binding.py:96-101` | safety-bound | ACL integrity: an alias outside the table is not resolved. Windows well-known SIDs from knowledge, not re-fetched |
| 76. secrets::_DACL_ACE_TYPES | 41, 8be9e032 | unchanged [safety-bound] | `:155` `.get(fields[0])` classifies an ACE as granting or denying and as callback; `tests/unit/test_sddl_policy.py:298` | safety-bound | ACL integrity; the branch for an unknown ACE type (`None`) was not opened (`unmeasured`; next check `secrets.py:155-165`) |
| 77. service_boundary::_UNAUTHORIZED_BODY | 43, c70622ef | unchanged [protocol-bound] | `:215` content-length, `:220` the one 401 body `{"error":{"code":"unauthorized"}}` | protocol-bound | Fixed error envelope, no per-request data |
| 78. service_boundary::__all__ | 285, 548b6e12 | unchanged [protocol-bound] | 9 exports | protocol-bound | Z2 |
| 79. service_cold_start::__all__ | 228, 271ec739 | unchanged [protocol-bound] | 7 exports | protocol-bound | Z2 |
| 80. service_demand::DemandService | 26, dcf123b7 | unchanged [protocol-bound] | `:30` `DEMAND_SERVICES = get_args(...)`; `client_dispatch.py:33,194`, `endpoint_settings.py:32,118`, `sdk_dispatch.py:33,102` | protocol-bound | Z1 (the 5 service names) |
| 81. service_dispatch::AttemptOutcome | 42, 451d2de8 | unchanged [protocol-bound] | `:56`, `:65`; 31 typed uses (`client_dispatch.py`, `dino_identity_client.py`, `generation_http_client.py`, others) | protocol-bound | Z1; N1 (same name as row 19) |
| 82. service_dispatch::DispatchPolicy | 53, 388d2790 | unchanged [protocol-bound] | `:57`, `:190`, `endpoint_settings.py:33,64` | protocol-bound | Z1 |
| 83. service_dispatch::RetryClass | 41, e93ab801 | unchanged [protocol-bound] | `:55`, `:64`, `endpoint_settings.py:115,180` | protocol-bound | Z1 |
| 84. service_dispatch::RetryDecision | 43, d573102e | unchanged [protocol-bound] | return type `:69` | protocol-bound | Z1 |
| 85. service_drain::DrainState | 72, 65276ea4 | unchanged [protocol-bound] | `:169`, `:202`, `:450` | protocol-bound | Z1 |
| 86. service_drain::DrainTrigger | 73, 598aba2f | unchanged [protocol-bound] | `:74`, `:170`, `:232` | protocol-bound | Z1 |
| 87. service_drain::_SIGNAL_TRIGGERS | 74, 50222d56 | unchanged [protocol-bound] | `:79` operator triggers; `:374` signal name to trigger, an unknown name returns `sigterm` | protocol-bound | Z1 (POSIX and Windows signal names) |
| 88. service_drain::__all__ | 438, c811cdcf | unchanged [protocol-bound] | 20 exports | protocol-bound | Z2 |
| 89. service_signal_front::_STATE_REASON | 100, 17587a76 | unchanged [protocol-bound] | `:355` `_STATE_REASON[counters.state]` (4 of the 5 `ServiceState` values; `serving` has no entry) | protocol-bound | Z1 (state to error code); that `:355` is unreachable for `serving` was not opened (`unmeasured`) |
| 90. service_signal_front::__all__ | 750, 890dda0a | unchanged [protocol-bound] | 19 exports | protocol-bound | Z2 |
| 91. service_signals::CapacityUnit | 51, 7266b6fc | unchanged [protocol-bound] | `:81`, `service_signal_front.py:81,176` | protocol-bound | Z1 |
| 92. service_signals::ServiceState | 50, 8a43b19e | unchanged [protocol-bound] | `:68`, `service_signal_front.py:83,168`, `vlm_backend.py:49,642,648` | protocol-bound | Z1 |
| 93. service_signals::StoreInterface | 52, 81d6c10d | unchanged [protocol-bound] | `:183` `store not in get_args(StoreInterface)` refuses; `config.py:186`, `images_edit_qualification.py:228` | protocol-bound | Z1 |
| 94. sqlite_driver::SqliteDriverName | 19, 64afd2e5 | unchanged [protocol-bound] | typed `driver` `:50`, `:74` | protocol-bound | Z1 |
| 95. test_ui/app::_JSON_KEYS | 48, f1261d17 | unchanged [protocol-bound] | `:138` a body key outside the set for its kind (`run`, `gate`, `label`) is refused | protocol-bound | S1 |
| 96. test_ui/app::_SAFE_METHODS | 35, e51eb74b | unchanged [protocol-bound] | `:120` GET and HEAD skip the CSRF check | protocol-bound | HTTP safe methods (RFC 9110, from knowledge); OPTIONS and TRACE get the stricter path |
| 97. test_ui/app::_SAME_SITE | 45, baa68098 | unchanged [protocol-bound] | `:113` a `Sec-Fetch-Site` outside `same-origin`, `none` is refused | protocol-bound | Fetch Metadata values (from knowledge, not re-fetched) |
| 98. test_ui/ids::_RESERVED_STEMS | 22, e0eff904 | unchanged [safety-bound] | `:42` a name whose stem is a reserved Windows device name is refused | safety-bound | Comment `:21` "Safety-bound"; applied on every platform |
| 99. test_ui/labels::_CRITERION_VALUES | 36, 781386a6 | unchanged [protocol-bound] | `:80` a criterion value outside `pass`, `fail`, `na` is refused | protocol-bound | Z1 |
| 100. test_ui/labels::_VERDICTS | 34, ac45175d | unchanged [protocol-bound] | `:74` a verdict outside `pass`, `fail` is refused; `tests/unit/test_generation_polarity_admission.py`, `test_generation_polarity_per_item.py` | protocol-bound | Z1 |

## Findings

| ID | Finding | Rows | Class sweep (same owner, by slice) |
| --- | --- | --- | --- |
| D1 | The repair-reply `reason` width 512 refuses a whole structural repair (R-U3/R-W, row 1). | 1 | `4C-existing-02` U3 (same ruling); other widths in `qwen_client.py`: slice IDs not looked up |
| D2 | The concept reply width 512 (`CONCEPT_MAX_CHARACTERS`) in `CONCEPT_SCHEMA` (R-W/T9). Same constant at U39, U42. | 63 | `4B-runtime-08` T9 rows 12, 16, 17, 21; `4B-runtime-08` `SamQuery.text`, `SamConceptRecord.entity_text`, `SamImageCount.phrase` |
| D3 | R-PATH: `INPUT_DIRECTORIES` and `RUNTIME_PROFILE_DIRECTORIES` list `configs`, `data`, areas no document names. | 70, 72 | `4C-existing-01` rows 22, 34, 39, 50; `4C-existing-03` rows 70, 80, 87; `4C-existing-05` rows 76-78 (R-PATH) |
| N1 | Duplicate declarations of one vocabulary: `VariantKind` (rows 61, 74), `AttemptOutcome` with different members (rows 19, 81, a naming collision, not drift). Hygiene only. | 19, 61, 74, 81 | `4C-existing-06` N3 |
| N2 | Registry class changes: 1, 63, 70, 72 to `defect`; 5, 6 to `artifact-bound`; 18, 69 to `safety-bound`. Registry slice: update. | 1, 5, 6, 18, 63, 69, 70, 72 | none |
| N3 | Open checks (not defects): the `secrets.py:155` unknown-ACE branch (row 76); `_STATE_REASON` reachability (row 89); full list of `STANDARD_PROHIBITED_TRANSFERS` against N003 (row 18); the model-card ids of rows 5, 6. | 5, 6, 18, 76, 89 | none |

## Unregistered sites (R-GAP): cap-like constants of these 52 files that have no manifest row

Found by a script over module-level numeric constants (name contains `MAX`, `LIMIT`, `BYTES`, `FLOOR`, `SECONDS`, `CHARACTERS`, `CHARS`, `ATTEMPT`, `BOUND`, `COUNT`, `SIZE`, `PIXELS`, `NODES`, `ITEMS`, `WINDOW`, `TIMEOUT`, `DEPTH`, `SIDE`; value a constant or constant arithmetic) whose name appears in no C13 key of the same file: **52 sites in 30 of the 52 files** (22 files have none). **The scan is by name: inline literal bounds and constants without those words are not enumerated (`unmeasured`).** These are not manifest rows and are not admitted; the classes are the reader's proposals for the registry slice or 4E, from the source line and consumer read this turn. Owners: `qea` qwen_embedding_artifacts, `qeb` qwen_embedding_backend, `qra` qwen_reranker_artifacts, `qrb` qwen_reranker_backend, `qs` qwen_smoke, `rg` reference_generation, `rpc` reference_prompt_compiler, `rr` reference_retrieval, `rf` references, `rp` region_replan, `rl` requirement_ledger, `rk` reranker, `ra` resource_admission, `rs` resources, `gt` result_gate, `rpl` reviewed_plan_lineage, `rc` rights_classes, `ag` round_agreement, `re` route_a_evidence, `sa` safe_artifact_io, `sdr` sam_count_dump_records, `scr` sam_count_route, `ssp` sam_count_sweep_profile, `sb` service_boundary, `sd` service_dispatch, `sdn` service_drain, `ssf` service_signal_front, `tua` test_ui/app, `tui` test_ui/ids, `tul` test_ui/labels.

| ID | Site and consumer | Proposed class | Reason / next check |
| --- | --- | --- | --- |
| U1 | `qea:35` `QWEN3_EMBEDDING_SNAPSHOT_BYTES` 1,207,487,471 (`:166` the manifest sum must equal it) | artifact-bound | total size of the pinned snapshot |
| U2 | `qeb:49` `QWEN3_EMBEDDING_MAX_DIMENSIONS` 1,024 (`:522` a larger dimension is refused) | artifact-bound | model output dimension; model card not re-fetched |
| U3 | `qeb:50` `QWEN3_EMBEDDING_MODEL_WEIGHT_BYTES` 1,191,586,416 (`:582` weight size of the resource estimate) | artifact-bound | size of the pinned weight file |
| U4 | `qra:38` `QWEN3_RERANKER_SNAPSHOT_BYTES` 1,207,486,774 (`:128` manifest sum must equal it) | artifact-bound | as U1 |
| U5 | `qrb:49` `QWEN3_RERANKER_MODEL_WEIGHT_BYTES` 1,191,588,280 (`:548`) | artifact-bound | as U3 |
| U6 | `qs:139` `_CONCURRENCY_STARTUP_OVERHEAD_SECONDS` 5.0 (`:158` `startup_wait = startup + 5.0`) | defect | CLAUDE.md section 5 (timeouts are profile values): a hidden margin added to the profile startup wait of the live smoke runner. Wrong result: a profile startup of S seconds waits S + 5 whatever the deployment says. Low severity. Repair: a required smoke profile field |
| U7 | `rg:86` `QWEN21_MAX_CONDITION_IMAGES` 10 (`:95` `REFERENCE_WIRE_MAX_IMAGES` alias; comment `:83`) | pending (R-T analog) | `artifact-bound` only if the pinned Qwen-Image-2.1 pipeline accepts at most 10 condition images; no primary-source citation read this turn. Next check: `docs/note/N016`, `N030:164` and the diffusers Qwen-Image-2.1 page (citation owed, 4E) |
| U8 | `rg:95` `REFERENCE_WIRE_MAX_IMAGES` 10 (`:139`, `:157`, `:196`; `config.py:2719` `max_reference_images` `le=`) | defect | R-SW (S10 of `4B-existing-01`: `max_reference_images` 10 is a `defect`): a source constant clamps a profile capacity count. Sweep: `4B-existing-01` row 78 |
| U9 | `rpc:85` `_MAX_PROMPT_UTF8_BYTES` 262,144 (`:419`, `:499` refuse a longer compiled prompt; `flux_correction_prompt.py:25` same value) | pending (R-M) | equals 4 x 65,536 (UTF-8 expansion of the wire prompt cap), no headroom computed for the compiler additions. Next check: worst case compiled size = 65,536 characters x 4 + role phrases + references text |
| U10 | `rr:76` `_SNAPSHOT_VERIFY_CHUNK_BYTES` 1 MiB (`:875`, `:921`) | protocol-bound | read chunk of a snapshot hash; no result depends on it |
| U11 | `rf:172` `MAX_CONCEPT_DESCRIPTION_CHARACTERS` 8,192 (`:191`; `concept_pool_contracts.py:97`) | defect | R-K1 (width stated only by this source, operator-authored concept text; no document). Wrong result: a concept description of 8,193 characters is refused. Sweep: `4C-existing-06` W40 (`MAX_PROJECTION_CHARACTERS`, same value) |
| U12 | `rf:174` `MAX_VARIANT_TAG_CHARACTERS` 128 (`:304`; `knowledge_auto_bundles.py:79,461`) | defect (provisional, R-K1) | operator-written variant tag; if the PM reads the tag as a machine identifier, R-W makes it `protocol-bound` |
| U13 | `rf:176` `MAX_CONCEPT_LABEL_CHARACTERS` 1,024 (`:183`; `knowledge_concept_labels.py:189`) | defect | R-K1 as U11 (operator-authored label); 4B-runtime-04 K1 lists `references.py:174-176` as coupled constants |
| U14 | `rp:36` `MAX_AVOID_TARGETS` 16 (`:166` refuses a plan with more; `:219` `tuple(seen)[:MAX_AVOID_TARGETS]` keeps the first 16) | defect | R-SW (a capacity count in source) and R-TRUNC (the slice at `:219` drops targets without a refusal or a count). Wrong result: with 17 distinct SAM texts outside the region the 17th is silently not avoided. Repair: a profile value; report the dropped count |
| U15 | `rl:51` `MAX_LEDGER_REQUIREMENTS` 512 | protocol-bound | `contracts/REQUIREMENT_PLANNER.md:106` ("the existing 512-item protocol bound"); same family as Z1 of `4B-runtime-04` |
| U16 | `rl:52` `MAX_LEDGER_TEXT` 4,096 (`:238`, `:621`, `:651`; `correction_jobs_api.py:187`) | safety-bound | follows the precedent Z3 of 4B-runtime-07 (planner reply text, refusal at the schema). R-U3 re-check is left to the PM: the reply text is model-written |
| U17 | `rl:206` `DETAIL_MAX_ITEMS` 512 (`:1859`, `:1865` keeps the first 512 and records `omitted_items`) | safety-bound | diagnostic record bound with the drop counted and reported (R-U18 satisfied); the reply parser already caps items at 512 (`:201`) |
| U18 | `rl:207` `DETAIL_MAX_ISSUES` 2,048 (`:1860`, `:1866`, `omitted_issues`) | safety-bound | as U17 |
| U19 | `rl:208` `DETAIL_MAX_UNCOVERED` 2,048 (`:1861`, `:1867`, `omitted_uncovered`) | safety-bound | as U17 |
| U20 | `rl:814` `MAX_FIELD_COUNT_VALUE` 1,000,000 | safety-bound | R-X1 (`4B-existing-02` rows 28, 29): the bound sits on an untrusted model reply; a count above 999 is unverifiable |
| U21 | `rl:815` `MAX_FIELD_IMAGE_INDEX` 64 (`:870`, `:1197`; `planner_wire_schema.py:122`) | protocol-bound | wire-v10 `image_index` enum 1..64 (`contracts/REQUIREMENT_PLANNER.md:197`) |
| U22 | `rl:816` `MAX_PAYLOAD_LANGUAGES` 8 (`:940`, `:1309`; `count_reading_carrier.py:109`) | pending (R-W) | a count of language tags in a reply; no document names 8 (grep of `contracts/` and `docs/`: none), the wire schema does not carry it. Next check: whether the planner wire schema or a contract bounds the list (CLAUDE.md section 5 lists "language list" as a profile value) |
| U23 | `rl:834` `MAX_FIELD_REASONS` 16 (`:896`) | pending (R-W) | list of reason codes of a stored status; only this module bounds it. Next check: the producer's maximum number of reasons |
| U24 | `rk:64` `_MAX_PROFILE_BYTES` 262,144 (`:249`; `concept_model_pool.py:83` 65,536) | protocol-bound (R-95 analog, provisional) | bootstrap parser bound of the reranker profile, equal to `MAX_CONFIG_BYTES` (`config.py:241`); no committed reranker profile exists to measure (`unmeasured`); the largest committed profile is 126,838 bytes |
| U25 | `ra:51` `_MAX_HOST_GPU_ID` 99 (`:71` an id above 99 is refused) | defect | R-SW and CLAUDE.md section 8; `config.py:1367` says the id list has "no ceiling, because a deployment decides it". Wrong result: a host with a GPU index of 100 or more is refused. Sweep: `4C-existing-06` W11 (`_MAX_GPU_ID`) |
| U26 | `rs:1660` `_WEELLM_BUDGET_UNIT_BYTES` 1 << 30 (`:1666` bytes to GiB, `:1684` a budget below one unit is refused) | protocol-bound | unit of the weellm integer-GiB budget (from the code at `:1666`; the weellm side was not opened) |
| U27 | `gt:40` `MAX_GATE_REASONS` 512 (`:115`, `:118`, `:167`) | protocol-bound | the documented 512-item bound (`contracts/REQUIREMENT_PLANNER.md:106`, Z1 of 4B-runtime-04) |
| U28 | `rpl:45` `MAX_LINEAGE_BYTES` 1 MiB (`:390`, `:412`; test `:129`) | pending (R-M) | byte bound of a pipeline-written canonical record; the worst-case size is not computed. Next check: bytes of a lineage with 64 references at the contract bounds |
| U29 | `rpl:46` `MAX_LINEAGE_ITEMS` 64 (`:217`) | pending (R-SW) | coupled to U8: profile `max_reference_images` is capped at 10 today; if the U8 repair lifts the cap, 64 becomes a clamp. Next check: the producer's maximum references per plan |
| U30 | `rc:30` `MAX_RIGHTS_CLASSES` 64 (`:72`; `knowledge_curator_import.py:386` refuses a profile list above 64) | defect | R-SW: a count cap on an operator-authored profile list (the curator import profile `rights_classes`); no document names 64. Wrong result: a profile with 65 rights classes is refused |
| U31 | `ag:31` `MAX_REQUIREMENTS_BYTES` 4 MiB (`:82` `requirements_too_large`) | defect | R-U13X: the requirements file is operator-written from the prompt text (docstring `:78`); the comment "Protocol-bound parser limits" cites no protocol document. Wrong result: a requirements file above 4,194,304 bytes is refused |
| U32 | `ag:32` `MAX_REQUIREMENTS_PER_CASE` 64 (`:114`) | defect | R-U13X (entry bound of an operator file) |
| U33 | `ag:33` `MAX_REQUIREMENT_CHARACTERS` 512 (`:118`) | defect | R-U13X/P-1 (width of operator-written text) |
| U34 | `ag:34` `MAX_RECORD_DEPTH` 64 (`:167` refuses a deeper document) | safety-bound | nesting-depth refusal of an operator JSON document; `json_depth.MAX_STORED_JSON_DEPTH` was not compared |
| U35 | `re:47` `MAX_ROUTE_A_ASSETS` 4,096 (`:72`; equals `MAX_RECORD_ASSETS`, `concept_selection_schema.py:260`) | pending (R-K4) | profile `candidate_limit` is bounded only by `SQLITE_COUNT_LIMIT_MAX` = 2**62 (`config.py:5968`, `wait_limits.py:110`), so 4,096 can clamp a legal profile if one concept can bind more assets. Next check: the producer in `route_a_context.py` of `asset_ids` |
| U36 | `re:48` `MAX_ROUTE_A_RECORDS` 4,096 (`:73`) | pending (R-K4) | as U35 |
| U37 | `sa:13` `_BOUNDED_READ_CHUNK_BYTES` 1 MiB | protocol-bound | read chunk size; no result depends on it |
| U38 | `sdr:180` `MAX_ERROR_DETAIL` 1,000 (`:189`; `sam_count_dump.py:158` cuts the text) | protocol-bound | width of a diagnostic string in a dump record (comment `:180`); the exception type name is kept before the cut |
| U39 | `scr:59` `CONCEPT_MAX_CHARACTERS` 512 (`:109`, `:140`, `:488`) | defect | R-W/T9 as D2 (model-written noun phrase) |
| U40 | `scr:61` `SAM_COUNT_QUERY_MAX` 127 (comment `:60` `SamQuery.max_candidates` accepts at most 128) | defect | R-SW: a candidate count capped in source; the SAM service wire bound is the sender and receiver value, but the profile `max_count` is a deployment value. Sweep: `4B-existing-01` S1 rows |
| U41 | `scr:63` `_SAM_REQUEST_QUERY_MAX` 64 (`SamRequest.queries` holds at most 64) | defect | R-SW as U40 (`4B-existing-01` row 83 `SAM_REQUEST_MAX_QUERIES`, S1) |
| U42 | `scr:65` `_CONCEPT_REPLY_MAX` 512 (alias of `CONCEPT_MAX_CHARACTERS`) | defect | as U39 |
| U43 | `ssp:37` `MAX_PROFILE_BYTES` 262,144 (`:281-282`; `gpu_preflight_profile.py:37` 65,536) | protocol-bound (R-95 analog, provisional) | bootstrap parser bound of the sweep profile; no committed sweep profile exists to measure (`unmeasured`) |
| U44 | `sb:36` `MIN_INBOUND_KEY_CHARACTERS` 32 (`:138`; `images_edit_served_evidence.py:881`) | safety-bound | R-PINLEN: a floor on a credential length, refusal at `:138` |
| U45 | `sb:38` `MAX_TLS_FILE_BYTES` 1 MiB (`:145`) | protocol-bound | R-TLS (measured in `..._4B-runtime-08.md`: 101 times the largest single certificate) |
| U46 | `sd:60` `_RETRY_AFTER_MAX_CHARS` 128 (`:104`) | protocol-bound | parse bound of one `Retry-After` header value; behaviour above it (value discarded or refused) was not opened |
| U47 | `sdn:67` `DRAIN_STOPPED_RESIDENT_EXIT_STATUS` 5 (`:420` exit; `cold_start_harness.py:533` reads it) | protocol-bound | process exit code agreed between the server and its harness (comment `:143`) |
| U48 | `sdn:70` `_POLL_SECONDS` 0.05 (`:304` `asyncio.sleep`; `cold_start_harness.py:74` same name and value, `:393`) | defect | R-POLL: a source-chosen poll cadence used by a production caller (the drain loop). Wrong result: the drain wake-up latency is 50 ms whatever the deployment profile says. Repair: a profile value. Sweep: `cold_start_harness.py:74` (owner slice not looked up) |
| U49 | `ssf:128` `RETRY_AFTER_PEEK_BYTES` 4,096 (`:697` only a body of at most this size is inspected) | safety-bound | bounded peek of a response body before reading its `retry_after`; a longer body is not inspected, no data is dropped from the response |
| U50 | `tua:47` `_CSRF_BYTES` 32 (`:153` `secrets.token_urlsafe(32)`) | safety-bound | CSRF token entropy of 256 bits |
| U51 | `tui:20` `MAX_PATH_CHARACTERS` 240 (`:100` refuses a longer path; comment `:18-19`) | safety-bound | Windows `MAX_PATH` 260 less the NUL and a margin for the atomic-write suffix; applied on every platform so a result never depends on the platform |
| U52 | `tul:38` `_MAX_LABEL_BYTES` 65,536 (`:138-139` a larger label file reads as `None`, and `latest` tries the previous ordinal) | defect | R-U13X and R-TRUNC: an operator-written label file above 65,536 bytes is silently treated as absent and an older label wins. Wrong result: the newest verdict of a case is ignored. Reachability (the writer's own body bound) was not opened. Repair: refuse explicitly (an error naming the file) or take the bound from the profile |

Census of the 52 sites (counted by script from the table above): defect 17, safety-bound 10, artifact-bound 5, protocol-bound 12, pending 8 (52 = 17 + 10 + 5 + 12 + 8). The defect and pending counts include the provisional entries (U12; U24 and U43 are counted as `protocol-bound`).

## Handoff

- **Current status:** slice 4C-existing-08 classified: 100 of 100 rows with one class, 0 pending; census in the section above (counted from the table by script). Eight class changes against the registry (rows 1, 5, 6, 18, 63, 69, 70, 72). 52 cap-like `Unregistered sites` recorded; none is admitted. Evidence in this file only; no source, test or registry change; scratch `.tmp/t93c8/` deleted.
- **What was already done:** every row read at its manifest line by AST; 28 `__all__` lists checked; reference counts for 72 names; consumers read for the table, guard and width rows; the six PM-ruling families applied (R-U3/R-W, R-PATH, R-SW, R-U13X, R-POLL, R-TRUNC, R-95 analog).
- **What the next agent must do:** the registry slice updates rows 1, 5, 6, 18, 63, 69, 70, 72; 4E repairs D1-D3 and the defect sites U6, U8, U11-U14, U25, U30-U33, U39-U42, U48, U52; a reader closes the pending sites (U7, U9, U22, U23, U28, U29, U35, U36) with the named next checks and the open checks of N3.
- **What must not be repeated:** the AST line check, `__all__` check and reference counts for these 100 rows (unchanged source); the cap/table witness and the six focused sets stay `not_run` until `tests/support/` is stable.
