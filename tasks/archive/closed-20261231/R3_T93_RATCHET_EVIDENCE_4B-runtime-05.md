> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4B-runtime-05 (C13, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (measured with `sha256sum` this turn). Assigned 100, completed (one class) 100, pending 0. Every row: prior status `unregistered`, ordinal 1, null prior reason. No source, test or registry change. PM rulings P-1, P-2 (`..._4B-config-01.md`), the P-1 extension (`..._4B-runtime-02.md`), E5/G1 (`..._4B-runtime-03.md`) and the two rulings of `..._4B-runtime-04.md` applied (the H5 ruling decides rows 43 and 44).

## PM rulings (2026-11-24, pending user review), applied in the 4B-runtime-06 turn

- **R-K1:** a width defined only by this repository's own source, even if a schema version string such as `knowledge-v1` names the record, is not a cited external or persisted format unless a document or persisted file outside that source states the width. Applied: the policy question below is closed; family K1 stays `defect` (29 rows unchanged). Consequence applied in the 4B-runtime-07 turn: the licence-record widths of rows 45 and 46 (and 4B-runtime-04 rows 71, 73) had been put at `protocol-bound` on the licence-record precedent and no document or persisted file outside source states them (4B-runtime-06 finding M3 and 4B-runtime-07 finding S2 searched `docs/`, `contracts/`, `README.md`, `prompts/`, `configs/`); rows 45 and 46 are now `defect` (family K1). Census effect: protocol-bound 52 to 50, defect 46 to 48; total stays 100 (50 + 48 + 2 = 100; counted from the rows below by script).
- **R-95:** `MAX_CONFIG_BYTES` stays `protocol-bound`: it bounds the parser before any profile can be read, so it cannot be a profile value (bootstrap parser bound). Applied to row 95 (reason rewritten, the open question closed).
- **R-K4:** a source constant that clamps a profile value is a `defect` (decision 315). Applied: row 98 and finding K4 stay `defect`; the sibling `4B-runtime-04` row 100 is re-classed `defect` and that census updated (63 + 16 + 13 + 5 + 3 = 100 became 62 protocol-bound + 17 defect; still 100). This census is unchanged: protocol-bound 52, defect 46, configurable 2 = 100.

**Configuration impact:** None: classifications only. Each `defect` row names the wrong result and the repair slice 4E must make.

**Witness check (run, not assumed):** `scan_modules` + `cap_witnesses` over the 32 modules of 4B-runtime-01, -02 and -05 (353 caps scanned), scratch `.tmp/t93r05/wit.py`, through `test_slot.py` (project `.venv`, `-X faulthandler`, CPU, imports only `ast` support code, no `image_correction`): `files 32 caps 353 rows 300 bad 0`, i.e. all 300 manifest rows of the three slices have an identical `(key, ordinal)`, line and digest. The witness does not bind parameter defaults, callers of a parameter without a default or the enclosing branch; rows 58 and 100 (`max_bytes=<parameter>` or profile field) were traced by reading.

**Not run:** the focused test sets (`config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`): no source, test or registry changed (`git status --short src` is empty and `git log dd403267..HEAD -- src` is empty), and `config_profiles`, `digest_pins`, `changed_module_importers` have no test files of those names (4B-runtime-02). No `image_correction` import probe was started; zone/ID constants were read from source.

## Census (all 100 rows; reconciles with the manifest)

| Class | Rows |
| --- | ---: |
| protocol-bound | 50 |
| defect | 48 |
| configurable | 2 |
| safety-bound, artifact-bound, test-only, pending | 0 |
| Total (= manifest rows 100) | 100 |

By module (rows): `knowledge_api.py` 33, `knowledge_auto_bundles.py` 20, `knowledge_contracts.py` 20, `knowledge_curator_import.py` 17, `knowledge_concept_labels.py` 5, `knowledge_index.py` 4, `knowledge_infor_import.py` 1.

Defect rows (48): 4, 7, 8, 11, 12, 26, 34, 37, 39, 43, 44, 45, 46, 51, 52, 54, 55, 56, 57, 59, 62, 64, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 82, 84, 85, 86, 87, 90, 91, 92, 93, 94, 96, 97, 98. Configurable rows: 58, 100. Defects by finding: K1 31 (4, 7, 8, 11, 12, 26, 37, 39, 45, 46, 59, 62, 64, 68-78, 82, 85, 86, 90-93), K2 1 (34), H5-item 3 (43, 44, 94), K3 4 (51, 52, 96, 97), K4 1 (98), K5 3 (79, 80, 87), K6 1 (84), K7 4 (54-57); 31 + 1 + 3 + 4 + 1 + 3 + 1 + 4 = 48.

## Policy applied to the knowledge text widths (ruled R-K1: family K1 stays `defect`)

The P-1 test is a named consumer that needs the exact width; a second bare `max_length` at the same width is a coupled site, not a consumer (4B-config-01 reader criteria). I searched `docs/`, `contracts/` and the consumers for a width of the knowledge record text fields: only the conflict ceilings are documented (`docs/knowledge-platform.md:164`). The rest of the `knowledge-v1` free-text widths (reason 4,096, label 1,024, title 2,048, name 1,024, selector and locator 4,096, `activity_type` 128, tier 128, jurisdiction 256, method 1,024, facet value 1,024, bundle path 4,096) are named by no document and no consumer, so under the P-1 default they are `defect` (K1). The PM ruled (R-K1, top of this file) that the versioned `knowledge-v1` record schema is not a named format when only this repository's source states the width, so family K1 stays `defect`; the identifier, ceiling and closed-vocabulary rows do not change.

## Shared reasons

| ID | Reason |
| --- | --- |
| Q1 | Documented knowledge curation ceilings: `docs/knowledge-platform.md:164` ("Deployment limits may tighten the protocol ceilings (4096 regions, 256 combined links, 256 conflict members, 4096 summary characters, 65536 payload bytes)"). Constants `knowledge_contracts.py:46-49`; the profile `curation_limits` are required (`config.py:6516-6519`, `ge`/`le` at the ceiling) and the API refuses above the deployment limit (`knowledge_api.py:1302`, `:2079`, `:2083`); the stored payload validators repeat the ceiling (`knowledge_contracts.py:318-326`, `:349-351`). Producer, API body and payload agree. |
| Q2 | `RegistryId` identifier grammar `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$` (`knowledge_api.py:139`; `contracts.py:82-89`): the cap equals the grammar. |
| Q3 | `If-Match` carries the opaque ETag `"<sha256 hex>"` (`KnowledgeRecord.etag` is a SHA-256 hexdigest, `knowledge_contracts.py:441-442`; quoted at `knowledge_api.py:2191-2192`): 66 characters, so the 256-character header cap never binds a legal value. |
| Q4 | List cursor is a decimal offset (`str(next_offset)` `knowledge_api.py:2277`, parsed with `isascii()` and `isdecimal()` `:2282-2285`): at most 19 digits for a signed 64-bit count, so 32 never binds. |
| Q5 | `Idempotency-Key` header: `min_length=1, max_length=128, pattern=_REGISTRY_PATTERN` (6 of 6 sites, `grep -c` 6; pattern `{0,127}`): the cap repeats the identifier grammar. |
| Q6 | Record-id width 256 equals the retrieval index record schema (`reference_retrieval.py:184`); the upstream `KnowledgeRecord.record_id` is `RegistryId` (128), so the cap never binds (same as 4B-runtime-04 row 66). |
| Q7 | Auto-bundle query 4,096 equals `KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS` (`knowledge_auto_bundles.py:150`); the profile `index.max_query_characters` ceiling gap is G1/N1 (4B-runtime-04), not changed by this row. |
| Q8 | Filename component 255: `_check_plain_filename` refuses separators (`knowledge_curator_import.py:184-187`); 255 is the component limit of ext4 and NTFS (documented, not measured here). Producer and consumer agree on a plain name. |
| K1 | Family: free-text width with no named consumer on a `knowledge-v1` payload, its API body or the curator import profile (policy section above). Wrong result: a value above the width is refused (record import, API 422 or profile load), though nothing downstream needs the width. Repair: remove the width, or take it from a required `knowledge.*` profile value (a record schema loosening is additive; widths are not part of the payload hash, `etag` hashes the dumped value, `knowledge_contracts.py:442`). Witnesses: a value one character above the old width accepted; empty still refused. Coupled sites: the same width in the root payload, the API body and the import profile of a field (listed per row). Reachability with a real catalogue above any of these widths: `unmeasured`. |

## Findings (proposals only; slice 4E repairs)

| ID | Finding | Rows | Siblings (slice IDs) |
| --- | --- | --- | --- |
| K1 | See shared reason K1. Rows by module: API 4, 7, 8, 11, 12, 26; bundle 37, 39, 45, 46; contracts 59, 62, 64, 68-78; import profile 82, 85, 86, 90-93. Root payload with its coupled copies: `ReviewDecision.reason` (75) with `ReviewDecisionBody` (11), `SupersessionBody` (12), `ConflictDismissalBody` (4), `ConflictResolution` (68), `ConflictPayload.dismissal_reason` (64), `knowledge_curator_review.py:53`, `knowledge_concept_labels.py:77`; `AssetRegionPayload.label` (62) with `RegionCreateBody.label` (7); `FacetValue.value` (69) with `AutoBundleFacet.value` (39), `knowledge_index.py:127,135`; `PublisherPayload` (72-74) with `PublisherRule` (91-93); `SourceDocumentPayload.selector` (76) with the profile `selector` (85) and `knowledge_curator_import.py:691` (4,096); `source_title_template` (86) feeds `title` 2,048 (78); `LicenseRule.url` (90); `RetrievalRequest.language` (8) has no consumer: `RetrievalRequest` is only a type in `knowledge_api.py`, and no module reads `.language` (grep of `knowledge_production.py`, `reference_retrieval.py`); `search` (26) is a substring filter over record text of up to 4,096 characters (`knowledge_api.py:1054-1059`, `_search_text` `:2252`). | 4, 7, 8, 11, 12, 26, 37, 39, 45, 46, 59, 62, 64, 68-78, 82, 85, 86, 90-93 | 4B-runtime-04 rows 71, 73 (`license_id` 512, `rights_holder` 1,024 stay `protocol-bound` there and here, rows 45-46, on the recorded rights/licence format precedent); `references.py:174-176` constants (slice ID not looked up) |
| K2 | `_drop` slices `reason_codes` to the first 64 (`knowledge_auto_bundles.py:1397`, `[:_MAX_REASON_CODES]`) and the field is capped at 64 (:474): codes beyond 64 are dropped with no marker. No in-tree bound on `binding.reason_codes` was found (grep of the reference binding and gate modules for a width: none), so whether more than 64 can occur is `unmeasured`. Wrong result: evidence loss without refusal if it occurs. Repair: record all codes (width from the producer's own bound) or refuse. | 34 | none |
| H5-item | Duty items and count of a frozen rights policy. Ruling applied: no document or persisted-format spec names 32 or 1,024 (grep of `docs/`, `contracts/`, `README.md`, `prompts/` for the duty widths: none); the only occurrences are the coupled constants `knowledge_auto_bundles.py:158` and `:396`, `licence_provenance.py:41-42` and `generation_references.py:287`. The store policy has no width (`references.py:267`). The producer disagrees with the 1,024 item width: the curator import writes one duty as `"{author}; licence {id} ({url}); source {source_url}"` (`knowledge_curator_import.py:1041-1043`) with a licence URL of up to 512 (`:157`), a source locator of up to 4,096 (`knowledge_contracts.py:158`) and an author of up to 1,024 (`references.py:266` holder), so one duty can exceed 5,000 characters; `docs/generation-pipeline.md:159` states the entry carries the duty text "as the curator import wrote them". Wrong result: the asset imports into the store, then every bundle freeze containing it fails (fail closed, no silent drop). Repair: drop both widths at the bundle, the licence record and the generation record (rows 43, 44, `-04` row 70, `licence_provenance.py:41-42`). Witness: a 33-duty policy and a 2,000-character duty freeze and are recorded in full. | 43, 44, 94 | 4B-runtime-04 row 70 (the H5 ruling applied there); `licence_provenance.py:41-42`, `:63-65` (slice ID not looked up) |
| K3 | Embedding model and revision widths of 256 (H4 family): the profile identity is validated by `validate_openai_model_identifier(value)` (default 256, `openai_transport_safety.py:25`) and `_validate_revision` (hard 256, `reference_retrieval.py:1088-1092`), then copied into `AutoThresholdSet` (51, 52) and `IndexEmbeddingRequest` (96, 97). The identity is compared for equality to the served descriptor (`reference_retrieval.py:472-474`), which needs no width. Wrong result: a longer identity is refused at load. Repair: drop the widths at all sites. | 51, 52, 96, 97 | 4B-runtime-04 H4 (row 95); `reference_retrieval.py:146,150,1088-1092` (slice ID not looked up) |
| K4 | N2 of 4B-runtime-04 resolved: `max_records` of the index build is `store_limits.max_read_records` (`knowledge_production.py:2231`), a required profile value (`config.py:5651`, `Field(gt=0, le=SQLITE_COUNT_LIMIT_MAX)`), but `knowledge_index.py:340` refuses a projection above `min(max_records, _MAX_INDEX_DOCUMENTS)` with `_MAX_INDEX_DOCUMENTS` = 10,000 (`:231`), `_snapshot_database_max_bytes` and `_snapshot_manifest_max_bytes` size the snapshot by `min(max_read_records, 10,000)` (`knowledge_production.py:2935-2937`, `:2948-2950`) and `IndexEmbeddingRequest.texts` is capped at 10,000 (row 98). Wrong result: a store with more than 10,000 indexable records and `max_read_records` above that cannot build an index; the refusal text says "configured document bound" though the configured bound is larger. Repair: remove the three 10,000 sites; the profile value and the embedding service batch limit govern. **Sibling: 4B-runtime-04 row 100 (`BundleFreezeRequest.selected_record_ids` 10,000) was classed against this limit; ruled R-K4: `defect`, re-classed in that file.** Further sites of the same clamp: 4B-runtime-06 rows 11, 12 (`knowledge_production.py:2934-2951`, finding M1). | 98 | 4B-runtime-04 row 100 and N2; `knowledge_production.py:211` |
| K5 | Profile paths of 1,024 (H1 family): `table_file`, `approval_file` (79, 80; `ConceptLabelRule`) and `staging_dir` (87); the consumers (`resolve_project_path`, containment) bound the shape, not the width. Repair: remove the width, keep the containment and the network-locator refusal (`knowledge_curator_import.py:311-322`, `:417-422`). | 79, 80, 87 | 4B-config-01 path register; 4B-runtime-04 H1 |
| K6 | `refused_identity_patterns` is capped at 64 patterns (84; profile list of regular expressions) and each pattern at 256 characters (`knowledge_curator_import.py:396`, a coupled site and ceiling compare); the validator only compiles them (`:398-401`). No consumer needs either width. Repair: remove both. | 84 | 4B-config-01 row 79 (P-2 count shape) |
| K7 | Approval-file widths (E5 family; `concept-labels-approval-v1` is a per-run operator file pinned by `approval_sha256`): `decisions` at most 16 (54), `table_file` 255 (55), `quote` 512 (56), `scope` 1,024 (57, plus `check_text(max_chars=1_024)` at `knowledge_concept_labels.py:275`). `approval.table_file` is never read (only `table_sha256` is compared, `:337-338`), and the combined reason is checked against 4,096 separately (`approval_reason`, `:352-365`), so a 17th decision or a 600-character quote that fits the reason is refused. Repair: drop the four widths; the 4,096 reason check stays (it equals `ReviewDecision.reason`, family K1). | 54, 55, 56, 57 | 4B-runtime-03 E5 |
| N1 | Witness gap of the two `configurable` rows: the tests cited in rows 58 and 100 exercise the parser, the loader function and the profile validator; none drives `_scan_folder` (row 100) with a second non-default `max_infor_bytes`. The fields are required with `gt=0` and no ceiling, and refusal of 0 and negative values is tested. | 58, 100 | 4B-runtime-04 N4 |

## Evidence by occurrence

Key paths omit `image_correction/`; lines are the manifest lines (confirmed by the witness). Digest = first 12 hex of the manifest digest.

| Key and ordinal | Source line, digest | Actual consumer and governing contract or profile | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- |
| 1. `knowledge_api.py::ConflictCreateBody::member_record_ids::MAX_CONFLICT_MEMBERS` #1 | 423, 49292cdb9d38 | Request body; limit check `:2079` | protocol-bound | Q1 (256 members). |
| 2. `knowledge_api.py::ConflictCreateBody::member_version_ids::MAX_CONFLICT_MEMBERS` #1 | 424, a417c102e5ee | Pin map of the same members | protocol-bound | Q1. |
| 3. `knowledge_api.py::ConflictCreateBody::summary::MAX_CONFLICT_SUMMARY_CHARS` #1 | 427, 7b414e7d247b | Check `:2083` | protocol-bound | Q1 (4,096). |
| 4. `knowledge_api.py::ConflictDismissalBody::reason::4096` #1 | 442, d0bb9a6887cf | Becomes `ConflictPayload.dismissal_reason` 4,096 | defect | K1 (copy of row 64). |
| 5. `knowledge_api.py::RegionCreateBody::assertion_ids::MAX_REGION_LINKS` #1 | 414, 72236c5cad75 | Combined links checked at `:1302` | protocol-bound | Q1 (256 links). |
| 6. `knowledge_api.py::RegionCreateBody::concept_ids::MAX_REGION_LINKS` #1 | 415, 72236c5cad75 | As row 5 | protocol-bound | Q1. |
| 7. `knowledge_api.py::RegionCreateBody::label::1024` #1 | 411, 14ab6056771d | Becomes `AssetRegionPayload.label` | defect | K1 (copy of row 62). |
| 8. `knowledge_api.py::RetrievalRequest::language::64` #1 | 301, 1cc029bfd293 | Carried, never read by a consumer | defect | K1 (no consumer found). |
| 9. `knowledge_api.py::RetrievalRequest::query::4096` #1 | 300, d0bb9a6887cf | Retrieval query | protocol-bound | Q7. |
| 10. `knowledge_api.py::RetrievalRequest::requirement_id::128` #1 | 299, e55721d96be4 | Ledger lookup `knowledge_production.py:3140` | protocol-bound | Q2. |
| 11. `knowledge_api.py::ReviewDecisionBody::reason::4096` #1 | 394, b14ae9fbe4b9 | Becomes `ReviewDecision.reason` | defect | K1 (copy of row 75). |
| 12. `knowledge_api.py::SupersessionBody::reason::4096` #1 | 432, d0bb9a6887cf | Becomes the conflict resolution reason | defect | K1 (copy of row 68). |
| 13. `knowledge_api.py::SupersessionBody::superseding_record_id::128` #1 | 431, e7513de31f6e | Record id | protocol-bound | Q2. |
| 14. `create_knowledge_app.activate_index::if_match::256` #1 | 1752, 067b16ed86a4 | `If-Match` header | protocol-bound | Q3. |
| 15. `create_knowledge_app.audit_events::cursor::32` #1 | 1804, 9ecd2fa98d95 | Cursor | protocol-bound | Q4. |
| 16. `create_knowledge_app.commit_import::idempotency_key::128` #1 | 1149, 33fe5afa65af | Header | protocol-bound | Q5. |
| 17. `create_knowledge_app.create_conflict::idempotency_key::128` #1 | 1561, 33fe5afa65af | Header | protocol-bound | Q5. |
| 18. `create_knowledge_app.create_conflict::if_match::256` #1 | 1558, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 19. `create_knowledge_app.create_region::idempotency_key::128` #1 | 1249, 33fe5afa65af | Header | protocol-bound | Q5. |
| 20. `create_knowledge_app.create_region::if_match::256` #1 | 1246, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 21. `create_knowledge_app.decide_review::if_match::256` #1 | 1472, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 22. `create_knowledge_app.dismiss_conflict::if_match::256` #1 | 1692, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 23. `create_knowledge_app.freeze_bundle::idempotency_key::128` #1 | 1778, 33fe5afa65af | Header | protocol-bound | Q5. |
| 24. `create_knowledge_app.list_conflicts::cursor::32` #1 | 1538, 9ecd2fa98d95 | Cursor | protocol-bound | Q4. |
| 25. `create_knowledge_app.list_records::cursor::32` #1 | 1048, 9ecd2fa98d95 | Cursor | protocol-bound | Q4. |
| 26. `create_knowledge_app.list_records::search::1024` #1 | 1043, babd17962527 | Substring filter over record text (`:1054-1059`) | defect | K1 (a legal substring up to 4,096 is refused). |
| 27. `create_knowledge_app.list_regions::cursor::32` #1 | 1217, 9ecd2fa98d95 | Cursor | protocol-bound | Q4. |
| 28. `create_knowledge_app.resolve_conflict::if_match::256` #1 | 1617, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 29. `create_knowledge_app.start_index_build::idempotency_key::128` #1 | 1734, 33fe5afa65af | Header | protocol-bound | Q5. |
| 30. `create_knowledge_app.submit_review::idempotency_key::128` #1 | 1426, 33fe5afa65af | Header | protocol-bound | Q5. |
| 31. `create_knowledge_app.submit_review::if_match::256` #1 | 1423, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 32. `create_knowledge_app.update_record::if_match::256` #1 | 1088, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 33. `create_knowledge_app.update_rights::if_match::256` #1 | 1367, 067b16ed86a4 | Header | protocol-bound | Q3. |
| 34. `knowledge_auto_bundles.py::AutoBundleDrop::reason_codes::_MAX_REASON_CODES` #1 | 474, 1f5b7aabc53f | Producer slices to 64 at `:1397` | defect | K2. |
| 35. `AutoBundleDrop::record_id::256` #1 | 470, 6d77d5b59cdf | Candidate record id | protocol-bound | Q6. |
| 36. `AutoBundleEntry::record_id::256` #1 | 446, 6d77d5b59cdf | As row 35 | protocol-bound | Q6. |
| 37. `AutoBundleEntry::variant_tag::MAX_VARIANT_TAG_CHARACTERS` #1 | 458, a32348198028 | Copy of the asset tag bound `references.py:174` (128), the same constant as the producer | defect | K1 (tag is a curator label; no consumer for 128). |
| 38. `AutoBundleFacet::name::64` #1 | 204, 9d6f6a1783f2 | Membership in `AUTO_FACET_NAMES` is checked after parsing (:203) | protocol-bound | Closed vocabulary of 12 names (`knowledge_index.py:218-226`), longest `season_or_climate` (17 characters); 64 never binds. |
| 39. `AutoBundleFacet::value::_MAX_FACET_VALUE_CHARACTERS` #1 | 205, 8df9fa50303d | Stated facet value, matched against stored `FacetValue` 1,024 | defect | K1 (copy of row 69). |
| 40. `AutoBundleKeyword::facets::len(AUTO_FACET_NAMES)` #1 | 215, c52fc1b3e4a2 | One facet per gate name | protocol-bound | Closed vocabulary, 12 names counted from `_FACETS_BY_GATE`. |
| 41. `AutoBundleKeyword::query::_MAX_QUERY_INPUT_CHARACTERS` #1 | 214, 78d023c0b188 | Keyword query | protocol-bound | Q7. |
| 42. `AutoBundleRequest::keywords::_MAX_REQUEST_KEYWORDS` #1 | 239, 54f4e3ac3a28 | Wire request `auto-bundle-request-v3`, comment :147-149 | protocol-bound | Versioned request contract (256 keywords); the profile `max_keywords` load gap is G1 (4B-runtime-01), not this row. |
| 43. `AutoBundleRights::attribution_duties::1024` #1 | 396, d2e6d24f1bec | Duty item of the frozen rights policy | defect | H5-item (producer composes duties above 5,000 characters). |
| 44. `AutoBundleRights::attribution_duties::_MAX_ATTRIBUTION_DUTIES` #1 | 396, cf50e0e89b0f | Count of duties (32); H5 ruling | defect | H5-item (no named persisted format or wire field). |
| 45. `AutoBundleRights::license_id::512` #1 | 394, 79f6f18a69a0 | Copy of `RightsPolicy.license_id` 512 (`references.py:265`) | defect | K1 / R-K1 (4B-runtime-07 finding S2): as 4B-runtime-04 row 71, the width (`licence_provenance.py:39`, `:61`) is stated only by repository source. Wrong result: a licence string above 512 characters is refused when the bundle is frozen. Repair: remove the width at all sites (witness: 513 characters accepted). Previously `protocol-bound` (changed by ruling R-K1). |
| 46. `AutoBundleRights::rights_holder::1024` #1 | 395, 3b15be713f64 | Copy of `RightsPolicy.rights_holder` 1,024 | defect | K1 / R-K1: as row 45 and 4B-runtime-04 row 73. Previously `protocol-bound`. |
| 47. `AutoKeywordResolution::query_text::_MAX_QUERY_INPUT_CHARACTERS` #1 | 479, 78d023c0b188 | Echo of the keyword query | protocol-bound | Q7. |
| 48. `AutoProjectionEntry::record_id::256` #1 | 501, 6d77d5b59cdf | As row 35 | protocol-bound | Q6. |
| 49. `AutoReferenceBundleBody::keywords::_MAX_REQUEST_KEYWORDS` #1 | 526, 2c559abfb36d | One resolution per request keyword | protocol-bound | As row 42 (`min_length=1`). |
| 50. `AutoReferenceBundleBody::snapshot_id::128` #1 | 520, 3ee505d56257 | `snapshot-` plus 24 hex (`reference_retrieval.py:422`), 33 characters | protocol-bound | Producer shape; 128 never binds. |
| 51. `AutoThresholdSet::embedding_model::256` #1 | 303, 6d77d5b59cdf | Profile identity (`validate_openai_model_identifier`) | defect | K3. |
| 52. `AutoThresholdSet::embedding_revision::256` #1 | 304, 6d77d5b59cdf | Profile revision (`_validate_revision`) | defect | K3. |
| 53. `AutoThresholdSet::fusion_algorithm::64` #1 | 300, 9d6f6a1783f2 | Must equal `IMPLEMENTED_FUSION_ALGORITHM` = `weighted_sum_v1` (`reference_retrieval.py:73`, check `:453`) | protocol-bound | Implemented algorithm name (15 characters). |
| 54. `knowledge_concept_labels.py::ConceptLabelApproval::decisions::16` #1 | 287, ee5d8ad4fb10 | Operator approval file | defect | K7. |
| 55. `ConceptLabelApproval::table_file::255` #1 | 285, fc221a8a8850 | Never read; only the digest is compared | defect | K7. |
| 56. `_ApprovalDecision::quote::512` #1 | 263, 6174e30ef380 | Quote embedded in the 4,096-character reason | defect | K7. |
| 57. `_ApprovalDecision::scope::1024` #1 | 264, 58db8d0b41d4 | Approval scope text | defect | K7. |
| 58. `knowledge_concept_labels.py::_read_pinned::data::max_bytes=max_bytes` #1 | 308, 155fd3c0bcdf | Parameter; caller `load_label_inputs` passes `rule.max_table_bytes` for the table and the approval (:322-326) | configurable | Producer `ConceptLabelRule.max_table_bytes: StrictInt Field(gt=0)` (`knowledge_curator_import.py:308`), required, no ceiling; chain: profile YAML section, the `ConceptLabelRule` of the curator import profile, `rule.max_table_bytes`, `read_bounded_project_file`; no clamp (the profile attribute that holds the rule was not opened). Override and refusal: `test_knowledge_concept_labels.py:268-273` (a 16-byte bound refuses the table with `table_unreadable`), `:400` (`max_table_bytes=8` gives `table_too_large`), `:446-447` (0 and 1.5 refused at the profile). |
| 59. `knowledge_contracts.py::AssetPayload::bundle_path::4096` #1 | 256, 68946a009349 | Virtual relative POSIX path of the bundle; validator `:260-270` | defect | K1 (no filesystem path, no document names 4,096). |
| 60. `AssetRegionPayload::assertion_ids::MAX_REGION_LINKS` #1 | 318, 646b2da87663 | Link bound, validator `:326` | protocol-bound | Q1. |
| 61. `AssetRegionPayload::concept_ids::MAX_REGION_LINKS` #1 | 319, 646b2da87663 | As row 60 | protocol-bound | Q1. |
| 62. `AssetRegionPayload::label::1024` #1 | 314, 5e5917e45295 | Region label | defect | K1. |
| 63. `AssetRegionPayload::selector::4096` #1 | 317, 68946a009349 | Must equal `geometry.selector` (`"box:"` plus four floats, `:303-305`, `:323-324`) | protocol-bound | Derived string; the equality check bounds it far below 4,096. |
| 64. `ConflictPayload::dismissal_reason::4096` #1 | 353, f2206331a386 | Dismissal text | defect | K1. |
| 65. `ConflictPayload::member_record_ids::MAX_CONFLICT_MEMBERS` #1 | 349, 452b0a280a67 | Members | protocol-bound | Q1. |
| 66. `ConflictPayload::member_version_ids::MAX_CONFLICT_MEMBERS` #1 | 350, e59702a25fad | Pins | protocol-bound | Q1. |
| 67. `ConflictPayload::summary::MAX_CONFLICT_SUMMARY_CHARS` #1 | 351, 56865848fc73 | Summary | protocol-bound | Q1. |
| 68. `ConflictResolution::reason::4096` #1 | 333, 68946a009349 | Resolution text | defect | K1. |
| 69. `FacetValue::value::1024` #1 | 128, b7763f5530b2 | Facet value; coupled `knowledge_index.py:127`, bundle (row 39) | defect | K1. |
| 70. `ProvenanceActivityPayload::activity_type::128` #1 | 208, e735f824d69e | Free text type label | defect | K1. |
| 71. `ProvenanceActivityPayload::method::1024` #1 | 211, 5e5917e45295 | Import writes about 100 characters (`knowledge_curator_import.py:1067-1069`) | defect | K1. |
| 72. `PublisherPayload::authority_tier::128` #1 | 148, e735f824d69e | Free text | defect | K1 (copy: row 91). |
| 73. `PublisherPayload::jurisdiction::256` #1 | 149, 0bf57647b221 | Free text | defect | K1 (copy: row 92). |
| 74. `PublisherPayload::name::1024` #1 | 147, 5e5917e45295 | Free text | defect | K1 (copy: row 93). |
| 75. `ReviewDecision::reason::4096` #1 | 110, f2206331a386 | Review reason; coupled `knowledge_curator_review.py:53`, `knowledge_concept_labels.py:77` | defect | K1. |
| 76. `SourceDocumentPayload::selector::4096` #1 | 159, 68946a009349 | Free text selector | defect | K1 (copy: row 85). |
| 77. `SourceDocumentPayload::source_locator::4096` #1 | 158, 68946a009349 | https or urn locator (validator `:163-186`) | defect | K1 (URL widths are defects in 4B-config-01). |
| 78. `SourceDocumentPayload::title::2048` #1 | 155, 3b366dffe3e8 | Title text | defect | K1. |
| 79. `knowledge_curator_import.py::ConceptLabelRule::approval_file::1024` #1 | 302, 41552b7a449f | Profile path under the project (`resolve_project_path`) | defect | K5. |
| 80. `ConceptLabelRule::table_file::1024` #1 | 300, 41552b7a449f | Profile path | defect | K5. |
| 81. `CuratorImportProfile::aliases_separator::1` #1 | 357, f09a3d6eec70 | `values["aliases"].split(profile.aliases_separator)` (`:674`); tracked value `"\|"` (`configs/knowledge-curator-import.example.yaml:31`) | protocol-bound | One separator character is the catalogue format; width 1 is the meaning, not a limit. |
| 82. `CuratorImportProfile::applicability_facet::128` #1 | 355, 6cf79842c540 | Becomes a facet name; coupled `knowledge_contracts.py:233`, `knowledge_index.py:127` | defect | K1. |
| 83. `CuratorImportProfile::catalogue_filename::255` #1 | 358, 7cb402b201bc | Plain filename (`validate_catalogue_name`) | protocol-bound | Q8. |
| 84. `CuratorImportProfile::refused_identity_patterns::64` #1 | 346, fbbfcb85312e | Compiled patterns, validator `:392-402` | defect | K6. |
| 85. `CuratorImportProfile::selector::4096` #1 | 353, 5d04450c5439 | Becomes `SourceDocumentPayload.selector` | defect | K1. |
| 86. `CuratorImportProfile::source_title_template::512` #1 | 354, 96dae0fa60a2 | `template.format(concept=...)` into a 2,048-character title (`:1065`) | defect | K1. |
| 87. `CuratorImportProfile::staging_dir::1024` #1 | 361, 41552b7a449f | Profile path | defect | K5. |
| 88. `InforImportRule::infor_filename::255` #1 | 251, 7cb402b201bc | Plain filename (`_check_plain_filename`) | protocol-bound | Q8. |
| 89. `InforImportRule::variants_filename::255` #1 | 259, cdfad9d18c68 | Optional plain filename | protocol-bound | Q8. |
| 90. `LicenseRule::url::512` #1 | 157, 96dae0fa60a2 | Licence URL, written into the duty text | defect | K1 (URL width, 4B-config-01 family). |
| 91. `PublisherRule::authority_tier::128` #1 | 218, 6cf79842c540 | Becomes `PublisherPayload.authority_tier` | defect | K1. |
| 92. `PublisherRule::jurisdiction::256` #1 | 219, 21a311c6a1f6 | Becomes `PublisherPayload.jurisdiction` | defect | K1. |
| 93. `PublisherRule::name::1024` #1 | 217, 41552b7a449f | Becomes `PublisherPayload.name` | defect | K1. |
| 94. `RightsClassRule::duty::1024` #1 | 232, 41552b7a449f | Stored verbatim as a duty item; the bundle item width is also 1,024 | defect | H5-item (both widths go together). |
| 95. `load_import_profile::raw::max_bytes=MAX_CONFIG_BYTES` #1 | 471, 6f314ba8bf51 | `load_strict_yaml(max_bytes=262_144)` after a bounded read (`:468-471`); the constant is the main config loader's (`config.py:241`, `:15926`) | protocol-bound | Bootstrap parser bound (R-95): `MAX_CONFIG_BYTES` bounds the parser before any profile can be read, so it cannot be a profile value; refusal `CuratorImportError`. Measured: the tracked import profile is 10,069 bytes (`configs/knowledge-curator-import.example.yaml`), 26 times below the cap; `configs/dev.yaml` (126,838 bytes, main loader, not this row) is already 48% of the same constant. The main-loader row is outside this slice (slice ID not looked up). |
| 96. `knowledge_index.py::IndexEmbeddingRequest::model::256` #1 | 94, 157f469b4d14 | Profile identity | defect | K3. |
| 97. `IndexEmbeddingRequest::revision::256` #1 | 95, 157f469b4d14 | Profile revision | defect | K3. |
| 98. `IndexEmbeddingRequest::texts::10000` #1 | 98, a35b5f6f1165 | One document per projected record | defect | K4. |
| 99. `RequirementApplicabilityContext::target_entity_id::256` #1 | 113, 157f469b4d14 | Ledger entity id (`RegistryId`, 128); no in-tree producer builds this context (`grep` finds only the class) | protocol-bound | Identifier cap above the 128-character domain (as Q6); the producer is outside the tree, so the producer side is `unmeasured`. |
| 100. `knowledge_infor_import.py::_scan_folder::text::max_bytes=rule.max_infor_bytes` #1 | 413, e288e4c436ac | `parse_infor(data, max_bytes=rule.max_infor_bytes)` after `read_at_most(handle, rule.max_infor_bytes + 1)` (:412-417) | configurable | Producer `InforImportRule.max_infor_bytes: StrictInt Field(gt=0)` (`knowledge_curator_import.py:252`), required, no ceiling, in `knowledge-curator-import.example.yaml`; no clamp. Override and refusal: `test_knowledge_infor_import.py:195` (`max_bytes=len(data)-1` gives `infor_too_large`), `:963` (`max_infor_bytes=-1` refused at load). Gap N1: no test drives `_scan_folder` with a second non-default value. |

## Class sweep (siblings by slice ID)

| Defect | Same bound owner elsewhere |
| --- | --- |
| K1 free-text widths | 4B-runtime-04 rows 71, 73 (rights text, now `defect` under R-K1); 4B-runtime-07 rows 24-26, 28, 29, 31-33 (`references.py` owners); `knowledge_curator_review.py:53` and `knowledge_concept_labels.py:77` (`_REASON_MAX_CHARS`, bare constants, slice IDs not looked up); `knowledge_index.py:127,135` (comparisons, slice ID not looked up); `references.py:174-176` (constants) |
| K2 reason code slice | none found |
| H5-item duties | 4B-runtime-04 row 70; `licence_provenance.py:41-42,63-65` (slice ID not looked up) |
| K3 embedding identity 256 | 4B-runtime-04 H4 (row 95); `reference_retrieval.py:146,150,1088-1092`, `openai_transport_safety.py:25` (slice IDs not looked up) |
| K4 index document 10,000 | 4B-runtime-04 row 100 and N2; `knowledge_production.py:211,2935-2950` |
| K5 profile paths | 4B-config-01 path register; 4B-runtime-04 H1 |
| K6 pattern count | 4B-config-01 row 79 |
| K7 approval widths | 4B-runtime-03 E5 |

## Commands and checks

- Row dump (`.tmp/t93r05/dump.py`, project `.venv`, `-B -I`, no repo import): 100 rows, all `unregistered`, ordinal 1.
- Witness run: header (300 identical, 0 moved, 0 digest changes, 0 missing).
- Focused test sets: `not_run` (reason in the header). Scratch `.tmp/t93r05/` deleted at handoff.

## Handoff

- **Current status:** 4B-runtime-05 classified: 52 protocol-bound, 46 defect, 2 configurable, 0 pending; census equals the manifest (100); witness 100/100 identical. 4B-runtime-04 rulings applied (rows 31, 32 to defect; census 63/16/13/5/3); the 12 changed-digest rows of 4B-runtime-01 and -02 re-checked (class holds, cells updated). No source, test or registry change.
- **What was already done:** every row read at source and consumer; shared reasons Q1-Q8 and K1; findings K1-K7 and H5-item with wrong results and repairs; N2 resolved as K4.
- **What the next agent must do:** PM to rule family K1 (flip as a block if the `knowledge-v1` schema counts as the named format), the shared `MAX_CONFIG_BYTES` (row 95), and 4B-runtime-04 row 100 under K4; slice 4E repairs K2-K7 and H5-item; add the N1 tests.
- **What must not be repeated:** the source read of rows 1-100; the witness run over the three slices.
