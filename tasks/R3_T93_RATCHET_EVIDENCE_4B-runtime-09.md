# T93-RATCHET evidence, slice 4B-runtime-09 (C13, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (measured with `sha256sum` this turn; the 100 rows were dumped by a scratch script, deleted). Assigned 100, completed (one class) 98, pending 2 (rows 58, 59). Every row: prior status `unregistered`, ordinal 1, null prior reason. Keys drop the `image_correction/` prefix; the digest column is the first 8 hex characters of the manifest digest. No source, test or registry change (`git status --short src` empty). PM rulings P-1, P-2, the P-1 extension, E5/G1, H5/H7, R-K1, R-95, R-K4 (text at the top of `..._4B-config-01.md`, `..._02`, `..._03`, `..._04`, `..._05`) and R-W / R-TLS (top of `..._4B-runtime-08.md`) applied.

**Configuration impact:** None: classifications only. Each `defect` row names the wrong result and the repair slice 4E must make.

**Not run (reason):**
- Cap witness (`scan_modules` + `cap_witnesses`): `not_run`, superseded. `tests/support/` is being edited by another worker; the e855bceb gate verified the manifest and `src` is unchanged since. Key, line and digest below are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; no source, test or registry changed.
- No `image_correction` import probe (heavy import avoided): every constant, field and caller was read from source. Sizes of the stored freeze record against `max_rows` (rows 58, 59): `unmeasured`.

## Census (reconciles with the 100 manifest rows; counted by a scratch script from the table below, deleted)

| Class | Rows |
| --- | ---: |
| protocol-bound | 47 |
| defect | 30 |
| configurable | 17 |
| safety-bound | 2 |
| artifact-bound | 2 |
| pending | 2 |
| test-only | 0 |
| Total (= manifest rows 100) | 100 |

Defect rows (30): 5, 6, 7, 8, 9, 10, 16, 17, 19, 21, 25, 26, 27, 28, 33, 36, 39, 57, 62, 63, 79, 84, 85, 86, 90, 92, 97, 98, 99, 100. By finding: U1 7 (36, 79, 84, 85, 86, 90, 92), U2 4 (7, 9, 10, 33), U3 6 (5, 16, 19, 21, 25, 27), U4 3 (6, 8, 57), U5 4 (26, 28, 62, 63), U6 1 (39), U7 1 (17), U8 4 (97-100); 7 + 4 + 6 + 3 + 4 + 1 + 1 + 4 = 30. Pending (2): 58, 59. Configurable (17): 70-78, 83, 87-89, 93-96.

By module (rows): `wp8_evaluation.py` 59 (rows 38-96), `wp8_contracts.py` 27 (rows 11-37), `vlm_diagnostic.py` 7 (rows 4-10), `wp8_grounding.py` 4, `vlm_backend.py` 2, `visual_verifier.py` 1; 59 + 27 + 7 + 4 + 2 + 1 = 100.

## Shared reasons

| ID | Reason |
| --- | --- |
| Z1 | Plan item bound 512; as Z1 of `..._4B-runtime-08.md` (`contracts/REQUIREMENT_PLANNER.md:106`). |
| Z6 | Identifier grammar with an explicit `{0,N}`: job id `_IDENTIFIER` `{0,127}` (`correction_jobs.py:97`, `_validate_identifier` `:5487`), reason code `_REASON` `{0,127}` (`:98`), run id `_RUN_ID` `{0,63}` (`wp8_evaluation.py:218`), diagnostic case id `{0,63}` (`vlm_diagnostic.py:128`), profile id `{0,95}` (`wp8_evaluation.py:217`), `RegistryId` 1-128 (`contracts.py:82-86`). A cap at or above the grammar maximum never binds. Precedent for reviewer and actor ids: `..._4B-runtime-02` rows 61, 74 (C10) and `..._4B-config-01` rows 11, 35. |
| Z8 | Derived harness-made strings. Row slug (`RowKey.slug`, `wp8_contracts.py:914-919`): `<stratum>--<case>--<variant>--<route>--<arm>--<phase>--<N>px`; by hand the longest is 12 + 128 + 1 + 23 + 15 + 12 + 8 + 12 separator characters = 211 (stratum `cancel_probe` 12, case id `RegistryId` 128, route id fixed to the family table `_FAMILY_ROUTE_IDS` `:238-242`, longest `flux2-klein-images-edit` 23, arm `verification_on` 15, phase `continuation` 12, `<N>px` taken as at most 8), below 256. Unit id (`unit_id_for`, `wp8_evaluation.py:1494-1499`): `thinking--<arm>--<suite>--<case>` = 8 + 2 + 15 + 2 + 15 + 2 + 128 = 172, below 200. Generated profile path (`wp8_evaluation.py:1106`): `configs/evaluation/wp8-<run_id>-<profile_id>.local.yaml` = 23 + 64 + 1 + 96 + 11 = 195, below 512. Stored plan copy `plan/<unit_id>.json` (`:2338`) = 5 + 172 + 5 = 182. Timestamps are `datetime.isoformat()` strings (at most 32 characters; `ScoreRecord.aware_time` parses them, `wp8_contracts.py:1800-1809`). |
| Z9 | R-95 bootstrap parser bound: the WP8 settings file is read before any of its values are known (`prepare_run` `wp8_evaluation.py:1597`, `load_frozen_run` `:2038`); `MAX_SETTINGS_BYTES` 262,144 (`wp8_contracts.py:70`) against the measured example `configs/evaluation/wp8.example.yaml` 10,461 bytes. A runtime profile file (`MAX_PROFILE_BYTES` 262,144, `wp8_evaluation.py:195`) equals `MAX_CONFIG_BYTES` 262,144 (`config.py:241`), the loader's own bound, so a larger profile is refused at config load whatever this site says; measured `configs/dev.yaml` 126,838 bytes, `configs/linux-h200.yaml` 89,459. |
| Z10 | Profile chain `correction.service.max_metadata_bytes` (`config.py:7415`, `StrictInt Field(ge=1)`, no ceiling; `tests/unit/ceiling_free_int_fields.py:49`): the resolved profile of each editor route is copied at `wp8_evaluation.py:1192` into `ProfileRecord.max_metadata_bytes` (`:278`, `ge=1`), read back by `run.profile(id)`, and passed as `max_bytes` to `read_reviewer_file` (`:2415-2421` -> `RunStore.read_bytes` `:547-551`, refusal `len(data) > max_bytes`), to `parse_reviewed_fork_packet` and `parse_operator_review_decision` (`correction_review_operator.py:3584-3615`: `type(max_bytes) is int`, `len(payload) > max_bytes`; no `min(...)` clamp, unlike the D8 clamp in `strict_placement_json`) and to `load_strict_json` (`wp8_contracts.py:822-826`). Gap N1: the tracked example profile carries 2,097,152 (`tests/unit/test_wp8_evaluation.py:743`); the only non-default value located is 4,096 (`tests/unit/test_wp8_live_io.py:462`, effect on a refusal not verified); no located test sends a reviewer file above 1 MiB through `bind_comparison` or `load_comparison`. |

## Findings (proposals only; slice 4E repairs)

| ID | Finding | Rows | Siblings (slice IDs) |
| --- | --- | --- | --- |
| U1 | Source byte caps on operator-authored files that the already-parsed WP8 profile names: rubric `MAX_RUBRIC_BYTES` 262,144 (measured file `wp8-rubric.yaml` 1,783 bytes), suite `MAX_SUITE_BYTES` 4,194,304 (`sprint4-cases.yaml` 19,934), supplement `MAX_SUPPLEMENT_BYTES` 262,144 (`wp9-diagnostic-cases.yaml` 1,722) and source image `MAX_SOURCE_IMAGE_BYTES` 33,554,432 (`wp8_evaluation.py:191-197`). The profile already has `limits` (`wp8_contracts.py:629-636`) but no key for these; the rubric and suite are digest-pinned by the profile (`rubric_sha256`, `suite_sha256`). No consumer needs the width. Wrong result (reasoned): a legal larger fixture is refused (reach `unmeasured`; the measured files use 0.5 percent of the suite cap, 0.7 percent of the rubric and supplement caps; no source image was measured). Repair: required profile values in `limits`, or no cap beyond the digest-bound read. Witness: a 262,145-byte rubric accepted under a larger value; refusal: 0 refused. | 36, 79, 84, 85, 86, 90, 92 | `..._4B-runtime-08` T3 (`vast_host.py` `MAX_MANIFEST_BYTES`), `..._4B-runtime-07` R1 |
| U2 | Case-file collection counts with only a source number: diagnostic cases 16 (`MAX_DIAGNOSTIC_CASES` `vlm_diagnostic.py:1793`) and the same 16 in `SuiteSettings.supplement_case_ids` / `MAX_SUPPLEMENT_CASES` (`wp8_evaluation.py:192`, used `:655`, `:670`); preservation goals 16 and `change_scope` entries 16 per case (`vlm_diagnostic.py:1811-1812`; the verifier input takes at most 512 goals, Z1). The tracked supplement file has 5 `case_id:` lines (`grep -c`). Wrong result: a 17th case or goal is refused though the plan and verifier allow 512 goals. Repair: profile value or removal; witnesses: 17 accepted; 0 refused. | 7, 9, 10, 33 | `..._4B-runtime-03` E5 family (suite caps) |
| U3 | Free text written by an operator, scorer or reviewer, bounded only by a source number (R-W, P-1 extension): scorer rationale 2,048 and 4,096 (`wp8_contracts.py:1768`, `:1774`, `:1797`), rubric anchor text 512 (`:755`), gallery column label 64 (`:648`, display only, T7 precedent), diagnostic case prompt 4,096 (`vlm_diagnostic.py:1822`; the plan prompt envelope is 65,536, `contracts.py:316`). `LimitSettings.max_review_text_characters` exists (`ge=16`) but governs only the candidate review (`wp8_live.py:2453`), not these. Wrong result: a legal longer text is refused. Repair: use the profile limit or the 65,536 envelope for the prompt; remove the others. | 5, 16, 19, 21, 25, 27 | `..._4B-runtime-08` T7 (display label), T9 |
| U4 | Operator-authored paths with a width of 512 and no consumer: diagnostic `source` and `candidate` (`vlm_diagnostic.py:1810`, `:1821`) and `ProfileRecord.source_profile` (`wp8_evaluation.py:267`; `_require_relative` bounds each segment to 64 characters, not the depth, `wp8_contracts.py:263-279`). Wrong result: a deeper legal path is refused. Repair: remove the width, keep containment. | 6, 8, 57 | `..._4B-runtime-02` E5 family and D4; `..._4B-runtime-08` T3 |
| U5 | Count caps coupled to the E5 suite width (`MAX_CASE_ITEMS` 64 expectations, 16 references, E5 of `..._4B-runtime-03`): `ScoreRecord.requirement_verdicts` and `preservation_verdicts` 64 (`wp8_contracts.py:1795-1796`) and the mismatch lists of `UnitPlanRecord` 256 (`wp8_evaluation.py:317-318`, filled from `score_expectation_ledger`, `wp8_live.py:758-760`). Today the domain is at most 64, so the caps never bind (reasoned); the moment E5 takes its width from a profile they clamp it. Latent, no reachable wrong result today. Repair with E5: derive from the case's own counts. | 26, 28, 62, 63 | `..._4B-runtime-03` rows 79-81, 85; `..._4B-runtime-08` T4 |
| U6 | `CandidateReviewFile.rationale` 65,536 (`wp8_evaluation.py:367`) is validated before the profile bound `limits.max_review_text_characters` (`ge=16`, no ceiling, `wp8_contracts.py:635`; checked in `parse_candidate_review` `:3074`). A profile value above 65,536 never takes effect (R-K4). Wrong result (reasoned): profile 100,000 and a 70,000-character rationale is refused as invalid. Repair: drop the source width, keep the profile check. Witness: 70,000 accepted at profile 100,000; 100,001 refused. | 39 | none |
| U7 | `DilationSettings.probe_widths` at most 4 (`wp8_contracts.py:553`): consumers loop over any count (`wp8_evaluation.py:1743`, `:3241`, `:3265`; call arithmetic `wp8_contracts.py:1371`); the budget is a profile value. Wrong result: a fifth probe width is refused. Repair: remove. | 17 | none |
| U8 | Grounding annotation and proposal counts: `admissible_regions` 16, `protected_boxes` and `kept_objects` 32 (`MAX_ANNOTATION_BOXES`), `instance_boxes` 8 (`MAX_PROPOSAL_INSTANCES`, `wp8_grounding.py:109-111`, `:262-301`). They describe hand-annotated evaluation data and a C2 proposal; the C2 placement code allows 64 final instances (`reviewed_placement.py:140`). Wrong result: a legal 9-instance proposal fails validation. The `expected_instances` `le=8` (`:262`) is the coupled site. Repair: bound by 64 or the profile. | 97, 98, 99, 100 | `..._4B-runtime-02` placement rows (MAX_FINAL_INSTANCES) |
| V1 | Rows 58 and 59: `RunStore.read_json` defaults `max_bytes` to `MAX_RECORD_BYTES` 4 MiB (`wp8_evaluation.py:199`, `:553-554`). The freeze record read with the default (`:2032`) holds one `slot_json` per matrix row plus the call sheet and an implementation closure of at most `MAX_CLOSURE_FILES` 2,048 entries (`:1844-1855`), so it grows with the profile value `limits.max_rows` (`ge=1`, no ceiling). By hand 4 MiB / about 300 bytes a row is about 14,000 rows (assumption: 300 bytes per row, `unmeasured`); the real matrix is a few hundred rows. Not run: build `freeze.json` for the tracked example profile and read its size and per-row slope (needs the image_correction import and `prepare_run`). Owner: 4E reader. If the default can clamp `max_rows`, row 58 and 59 become `defect` (R-K4: take the bound from `limits`). | 58, 59 | none |

## Evidence by occurrence

| Key and ordinal | Source line, digest | Actual consumer and governing contract or profile | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- |
| 1. `visual_verifier.py::VisualVerificationRequest::requirements::max_length=512` #1 | 341, d2b751ef | Requirement list of the visual verification request | protocol-bound | Z1. |
| 2. `vlm_backend.py::AttachedBackend._get::answer::max_bytes=PROBE_BODY_BYTES` #1 | 421, 41438c40 | Probe responses of an operator-attached backend; `PROBE_BODY_BYTES` 4 MiB (`:59`); `get_from_backend` raises `_ProbeTooLargeError` above it (`:286-287`) | safety-bound | Untrusted network response with a named refusal, read under a total deadline (`:266-292`). A health or model-list answer is a few KB (not measured). |
| 3. `vlm_backend.py::_HttpTransport.get::-::max_bytes=max_bytes` #1 | 519, 7b3080a2 | Parameter; the only project caller passes `PROBE_BODY_BYTES` (`:421-425`) | safety-bound | As row 2. |
| 4. `vlm_diagnostic.py::DiagnosticCase::case_id::max_length=64` #1 | 1819, 77351535 | Case id anchored on `_IDENTIFIER` `{0,63}` (`:128`, pattern at `:1819`) | protocol-bound | Z6: the grammar maximum is 64, equal to the cap. |
| 5. `DiagnosticCase::prompt::max_length=MAX_CASE_PROMPT_CHARACTERS` #1 | 1822, faf825af | Original prompt of a diagnostic case file (operator-authored); 4,096 (`:1794`) | defect | U3. |
| 6. `DiagnosticCase::source::max_length=512` #1 | 1821, 854be5ba | Stored source image path (operator file) | defect | U4. |
| 7. `DiagnosticCaseFile::cases::max_length=MAX_DIAGNOSTIC_CASES` #1 | 1828, 2b0cbcae | Cases of the operator file; 16 (`:1793`) | defect | U2. |
| 8. `DiagnosticVerificationInput::candidate::max_length=512` #1 | 1810, 854be5ba | Stored candidate image path (operator file) | defect | U4. |
| 9. `DiagnosticVerificationInput::change_scope::max_length=16` #1 | 1812, 085c0f39 | Change scope map of the operator file, copied into the verification request | defect | U2. |
| 10. `DiagnosticVerificationInput::preservation_goals::max_length=16` #1 | 1811, 92e60452 | Goals of the operator file become `VerificationPreservationInput` entries (`:1769-1782`, up to 512 by Z1) | defect | U2. |
| 11. `wp8_contracts.py::<module>::ReasonCode::max_length=128` #1 | 1515, 7d3dafbf | Reason code of planning and release evidence; job reason codes are `_REASON` `{0,127}` (`correction_jobs.py:98`) | protocol-bound | Z6. |
| 12. `<module>::RelativeArtifactPath::max_length=512` #1 | 1517, a2f6699b | `ArtifactRef.relative_path` (`:1533`), a run-root-relative copy path validated by `contained` (`:1537-1550`); entries come from `candidate_artifacts` (`wp8_evaluation.py:3150`) | protocol-bound | Z8-style: run-relative stored copies under the slug (211) and fixed file names; the builder of the candidate copy path was not opened, so the bound is reasoned (under 512 by the slug length plus a kind name). Differs from `..._4B-runtime-08` T5 (no output directory in the path). |
| 13. `<module>::RunId::max_length=64` #1 | 110, 769874e3 | Run id; `_RUN_ID` `{0,63}` (`wp8_evaluation.py:218`) | protocol-bound | Z6. |
| 14. `<module>::ServiceId::max_length=128` #1 | 113, 3e500447 | Route id (fixed to the family table, at most 23 characters) and the editor service id of an owned service (`:354`, matched to a configured listener, `wp8_evaluation.py:794-802`) | protocol-bound | Z6: 128 is the `RegistryId` width; route ids are fixed literals. |
| 15. `DeliverySettings::allowed_asset_formats::max_length=3` #1 | 640, 352efbf5 | `Literal["png","jpeg","webp"]`, uniqueness validated (`:652-657`) | protocol-bound | Closed vocabulary of 3 members; a unique tuple cannot exceed it. |
| 16. `DeliverySettings::column_labels::max_length=64` #1 | 648, 21ce40ea | Gallery column heading of each editor family (display only, operator-authored profile) | defect | U3. |
| 17. `DilationSettings::probe_widths::max_length=4` #1 | 554, f925d19d | Mask dilation widths probed per editor (`wp8_evaluation.py:1743`, `:3241`) | defect | U7. |
| 18. `PlanningEvidence::job_state::max_length=64` #1 | 1577, 9d6f6a17 | Job state name written by the harness from the job record (`CorrectionJobState` values, longest of the form `candidate_pending_review`, 24 characters) | protocol-bound | Closed vocabulary far below 64 (reasoned from the enum names; the full enum was not listed). |
| 19. `PreservationVerdict::rationale::max_length=2048` #1 | 1774, 68175162 | Scorer-written free text | defect | U3. |
| 20. `ReleaseEvidence::terminal_state::max_length=64` #1 | 1664, 9d6f6a17 | Terminal job state name | protocol-bound | As row 18. |
| 21. `RequirementVerdict::rationale::max_length=2048` #1 | 1768, 68175162 | Scorer-written free text | defect | U3. |
| 22. `RouteSettings::owned_services::max_length=4` #1 | 385, 2257d3a7 | Services a route starts; `ServeCommand` has 4 members (`:225-231`) and the consumer admits one correction (last), at most one editor (`len(editors) != 1`) and one SAM, and refuses `vlm-serve` (`wp8_evaluation.py:794-840`) | protocol-bound | At most 3 services are admissible, so 4 never binds. The contract itself does not forbid repeats; the consumer does. |
| 23. `RowRecord::artifacts::max_length=32` #1 | 1713, 109280c1 | One `ArtifactRef` per kind (10 `Literal` kinds, `:1521-1532`); built as a dict keyed by kind (`candidate_artifacts` `wp8_evaluation.py:3150`) | protocol-bound | At most 10 entries; 32 never binds. |
| 24. `RubricScale::anchors::max_length=5` #1 | 756, 1954b6a6 | One anchor per score 0 to 4 (`semantic`, `preservation`, `naturalness` are `ge=0, le=4`, `:1790-1793`; `min_length=5` too) | protocol-bound | Mathematical domain of the 0-4 scale; the cap equals the exact count. |
| 25. `RubricScale::anchors::max_length=512` #1 | 755, 7eae5221 | Anchor text of the operator rubric (measured file 1,783 bytes) | defect | U3. |
| 26. `ScoreRecord::preservation_verdicts::max_length=64` #1 | 1796, c44685c1 | One verdict per goal of the case | defect | U5. |
| 27. `ScoreRecord::rationale::max_length=4096` #1 | 1797, b317bfd9 | Scorer-written free text | defect | U3. |
| 28. `ScoreRecord::requirement_verdicts::max_length=64` #1 | 1795, ef7263af | One verdict per requirement of the case | defect | U5. |
| 29. `ScoreRecord::row_slug::max_length=256` #1 | 1782, 6d77d5b5 | Row slug | protocol-bound | Z8 (211 by hand). |
| 30. `ScoreRecord::scored_at::max_length=40` #1 | 1788, 43c1f510 | ISO-8601 time with offset, parsed by `aware_time` | protocol-bound | Z8 (at most 32 characters). |
| 31. `SuiteSettings::case_ids::max_length=14` #1 | 306, bc03b31d | The 14 pre-registered cases `C01`..`C14` (`EXPECTED_CASE_IDS`, `evaluation_cases.py:40`); `case_seeds` must name exactly them (`WP8Settings.cross_checks`, `set(case_seeds) != set(suite.case_ids)`) | artifact-bound | The pre-registered 14-case matrix (decision 344); as `..._4B-runtime-08` row 35. |
| 32. `SuiteSettings::reference_variant_case_ids::max_length=14` #1 | 307, 664a8e47 | Subset of `case_ids` (validator `:328-329`) | artifact-bound | As row 31 (a subset of 14 cannot exceed 14). |
| 33. `SuiteSettings::supplement_case_ids::max_length=16` #1 | 310, 10a30eb2 | Cases of the diagnostic appendix; `MAX_SUPPLEMENT_CASES` 16 (`wp8_evaluation.py:192`); tracked file has 5 cases | defect | U2. |
| 34. `ThinkingSettings::measured_stages::max_length=2` #1 | 569, e241b0c7 | `Literal["planner","audit"]`, uniqueness validated (`:579-580`) | protocol-bound | Closed vocabulary of 2 members. |
| 35. `WP8Settings::routes::max_length=3` #1 | 669, 041d4dd9 | Editor routes; `EditorFamily` has 3 members and "each editor family appears once" (`:679-682`) | protocol-bound | Closed vocabulary of 3 members. |
| 36. `parse_wp8_rubric::raw::max_bytes=MAX_RUBRIC_BYTES` #1 | 893, d92c1d30 | Operator rubric read by `load_strict_yaml` | defect | U1. |
| 37. `parse_wp8_settings::raw::max_bytes=MAX_SETTINGS_BYTES` #1 | 878, f2fae546 | The WP8 settings file itself | protocol-bound | Z9 (R-95). |
| 38. `wp8_evaluation.py::CandidateReviewFile::job_id::max_length=128` #1 | 362, af408a48 | Job id (`_IDENTIFIER` `{0,127}`) | protocol-bound | Z6. |
| 39. `CandidateReviewFile::rationale::max_length=65536` #1 | 367, a11a8658 | Reviewer free text; profile `limits.max_review_text_characters` checked after (`:3074`) | defect | U6. |
| 40. `CandidateReviewFile::reviewer_id::max_length=128` #1 | 365, af408a48 | Operator reviewer id | protocol-bound | Z6 (C10 precedent). |
| 41. `CandidateReviewFile::row_slug::max_length=256` #1 | 361, 10c4a4ed | Row slug | protocol-bound | Z8. |
| 42. `DebitRecord::authorization_id::max_length=128` #1 | 289, af408a48 | Authorization id (`RegistryId` in the contract, `wp8_contracts.py:1706`) | protocol-bound | Z6. |
| 43. `DebitRecord::created_at::max_length=40` #1 | 291, 88465928 | Harness timestamp | protocol-bound | Z8. |
| 44. `DebitRecord::job_id::max_length=128` #1 | 288, af408a48 | Job id | protocol-bound | Z6. |
| 45. `DebitRecord::row_slug::max_length=256` #1 | 285, 10c4a4ed | Row slug | protocol-bound | Z8. |
| 46. `ForkRecord::child_job_id::max_length=128` #1 | 342, af408a48 | Job id | protocol-bound | Z6. |
| 47. `ForkRecord::child_state::max_length=64` #1 | 344, 90bd6b4b | Job state name | protocol-bound | As row 18. |
| 48. `ForkRecord::created_at::max_length=40` #1 | 353, 88465928 | Harness timestamp | protocol-bound | Z8. |
| 49. `ForkRecord::parent_job_id::max_length=128` #1 | 341, af408a48 | Job id | protocol-bound | Z6. |
| 50. `ForkRecord::planner_model_id::max_length=128` #1 | 350, af408a48 | Model id of the planner attempt; ids are `RegistryId` | protocol-bound | Z6. |
| 51. `ForkRecord::reviewer_id::max_length=128` #1 | 351, af408a48 | Reviewer id of the fork packet (`correction_review_operator.py:1381`, same 128) | protocol-bound | Z6 (C10). |
| 52. `ForkRecord::row_slug::max_length=256` #1 | 338, 10c4a4ed | Row slug | protocol-bound | Z8. |
| 53. `ForkRecord::unit_id::max_length=200` #1 | 339, fa491b37 | Planning unit id | protocol-bound | Z8 (172 by hand). |
| 54. `ProfileRecord::development_actor_id::max_length=128` #1 | 274, af408a48 | Copy of `correction.service.development_actor_id` (`config.py:7406`, 128, job owner id grammar `{0,127}`; `..._4B-config-01` row 11) | protocol-bound | Z6; the record cannot exceed its source. |
| 55. `ProfileRecord::relative_path::max_length=512` #1 | 269, ffaf4968 | Generated profile path (`wp8_evaluation.py:1106`) | protocol-bound | Z8 (195 by hand). |
| 56. `ProfileRecord::route_id::max_length=128` #1 | 266, af408a48 | Route id (family table literal) | protocol-bound | Z6. |
| 57. `ProfileRecord::source_profile::max_length=512` #1 | 267, ffaf4968 | Operator-authored path `route.runtime_profile` | defect | U4. |
| 58. `RunStore.read_json::data::max_bytes=max_bytes` #1 | 556, 7c5b6580 | Parameter; default `MAX_RECORD_BYTES` 4 MiB; callers pass the profile `max_score_bytes` (`:3133`) and `max_manifest_bytes` (`:3668`) and otherwise the default (30 call sites, `grep read_json(`) | pending | V1: whether the default can clamp the freeze record that grows with `limits.max_rows`. Next check: measure `freeze.json` at the tracked example profile. Owner: 4E reader. |
| 59. `RunStore.read_json::value::max_bytes=max_bytes` #1 | 558, 45f4b07a | Same parameter into `load_strict_json` | pending | As row 58. |
| 60. `UnitPlanRecord::bundle_path::max_length=512` #1 | 309, 2599f080 | Stored copy of the plan bundle under `plan/` (`wp8_live.py:775`) | protocol-bound | Z8 (`plan/<unit_id>.json`-style, 182 by hand; the exact copy name was not opened, reasoned). |
| 61. `UnitPlanRecord::job_id::max_length=128` #1 | 303, af408a48 | Job id | protocol-bound | Z6. |
| 62. `UnitPlanRecord::mismatched_expectations::max_length=256` #1 | 318, 9c5ac9b1 | Expectation ids from `score_expectation_ledger` (`wp8_live.py:758-760`) | defect | U5. |
| 63. `UnitPlanRecord::missing_expectations::max_length=256` #1 | 317, 9c5ac9b1 | As row 62 | defect | U5. |
| 64. `UnitPlanRecord::planning_evidence_path::max_length=512` #1 | 313, 2599f080 | Stored copy of the planning evidence (`wp8_live.py:777`) | protocol-bound | As row 60. |
| 65. `UnitPlanRecord::reason_code::max_length=128` #1 | 306, 7e92c6c1 | Job reason code, `_REASON` `{0,127}` | protocol-bound | Z6. |
| 66. `UnitPlanRecord::settled_at::max_length=40` #1 | 322, 88465928 | Harness timestamp | protocol-bound | Z8. |
| 67. `UnitPlanRecord::state::max_length=64` #1 | 305, 90bd6b4b | Job state name | protocol-bound | As row 18. |
| 68. `UnitPlanRecord::submitted_at::max_length=40` #1 | 321, 88465928 | Harness timestamp | protocol-bound | Z8. |
| 69. `UnitPlanRecord::unit_id::max_length=200` #1 | 302, fa491b37 | Planning unit id | protocol-bound | Z8. |
| 70. `bind_comparison::-::max_bytes=run.profile(fork.profile_id).max_metadata_bytes` #1 | 2884, be7d0e3a | `read_reviewer_file` of the fork packet (`:2882-2886`) | configurable | Z10. Refusal: `RunStore.read_bytes` "exceeds its byte bound". |
| 71. `bind_comparison::-::max_bytes=...max_metadata_bytes#2` | 2903, c701c313 | `read_reviewer_file` of the decision (`:2903-2907`) | configurable | Z10. |
| 72. `bind_comparison::-::max_bytes=...max_metadata_bytes#3` | 2909, 4f42e692 | `parse_plan_decision` (`:2908-2912`) | configurable | Z10 (parser checks `len(payload) > max_bytes`, no clamp). |
| 73. `bind_comparison::packet::max_bytes=...max_metadata_bytes` #1 | 2891, bac39013 | `parse_fork_packet` | configurable | Z10. |
| 74. `fork_expectation::payload::max_bytes=profile.max_metadata_bytes` #1 | 2473, ac44eee7 | Stored planning evidence read (`:2473-2475`) | configurable | Z10; the stored copy is the harness's own copy of a job artifact. |
| 75. `load_comparison::-::max_bytes=limit` #1 | 3004, d299ccc8 | `limit` = profile value (`:3003`); packet read | configurable | Z10. |
| 76. `load_comparison::-::max_bytes=limit#2` | 3007, 276de85c | Decision read | configurable | Z10. |
| 77. `load_comparison::decision::max_bytes=limit` #1 | 3013, f30f592f | `parse_plan_decision(..., max_bytes=limit)` | configurable | Z10. |
| 78. `load_comparison::packet::max_bytes=limit` #1 | 3012, c11fed33 | `parse_fork_packet(..., max_bytes=limit)` | configurable | Z10. |
| 79. `load_comparison::suite_bytes::max_bytes=MAX_SUITE_BYTES` #1 | 3016, f9053fb3 | Suite file re-read (`:3016-3020`) | defect | U1. |
| 80. `load_frozen_run::settings_bytes::max_bytes=MAX_SETTINGS_BYTES` #1 | 2038, 439aec18 | The stored settings file path from the freeze record | protocol-bound | Z9. |
| 81. `load_profile_record::data::max_bytes=MAX_PROFILE_BYTES` #1 | 1208, 3d0b9257 | Generated per-run runtime profile read back (`:1207-1210`) | protocol-bound | Z9: equals `MAX_CONFIG_BYTES`; measured profiles 126,838 and 89,459 bytes. |
| 82. `load_profile_source::data::max_bytes=MAX_PROFILE_BYTES` #1 | 1112, be2d99fa | Operator runtime profile source read (`:1112`) | protocol-bound | Z9. |
| 83. `load_score::-::max_bytes=run.settings.limits.max_score_bytes` #1 | 3133, 56ebe348 | Score record read (`:3133`) | configurable | Producer `limits.max_score_bytes` (`wp8_contracts.py:633`, `StrictInt Field(ge=256)`, no ceiling, `ceiling_free_int_fields.py:378`); forwarded by `run.settings.limits` -> `read_json(max_bytes=)` -> `read_bytes` and `load_strict_json`; no clamp. Witness: non-default 256 refuses a larger score (`tests/unit/test_wp8_report.py:1068-1069`). Gap: no test accepts a score above 4 MiB under a larger value. |
| 84. `load_supplement::data::max_bytes=MAX_SUPPLEMENT_BYTES` #1 | 637, a94534c7 | Supplement file read | defect | U1. |
| 85. `load_supplement::image::max_bytes=MAX_SOURCE_IMAGE_BYTES` #1 | 684, 18afb76b | Supplement source image read; the editor profile's own `max_image_bytes` is the profile contract (`..._4B-runtime-02` C12) | defect | U1. |
| 86. `load_supplement::raw::max_bytes=MAX_SUPPLEMENT_BYTES` #1 | 646, f40f7d75 | Supplement parse | defect | U1. |
| 87. `parse_candidate_review::value::max_bytes=max_bytes` #1 | 3068, 902e94d5 | Parameter; the caller passes `profile.max_metadata_bytes` (`wp8_live.py:2449-2453`) | configurable | Z10. Witness: non-default `max_bytes=4_096` (`test_wp8_evaluation.py:2373`, `:2379-2382`, refusal cases). |
| 88. `parse_fork_packet::packet::max_bytes=max_bytes` #1 | 2592, 642ae78f | Parameter; callers pass the profile value (`wp8_live.py:1032`, `:1115`; `wp8_evaluation.py:2891`, `:3006`) | configurable | Z10. |
| 89. `parse_plan_decision::-::max_bytes=max_bytes` #1 | 2603, 00aadb15 | Parameter; callers as row 88 (`wp8_live.py:1852`; `wp8_evaluation.py:2908`, `:3199-3203`) | configurable | Z10. |
| 90. `prepare_run::rubric_bytes::max_bytes=MAX_RUBRIC_BYTES` #1 | 1625, 4543ae09 | Rubric read at preparation | defect | U1. |
| 91. `prepare_run::settings_bytes::max_bytes=MAX_SETTINGS_BYTES` #1 | 1597, 439aec18 | The settings file read before parsing | protocol-bound | Z9. |
| 92. `prepare_run::suite_bytes::max_bytes=MAX_SUITE_BYTES` #1 | 1613, 22bf541f | Suite file read at preparation | defect | U1. |
| 93. `read_reviewer_file::data::max_bytes=max_bytes` #1 | 2418, 18ef5f89 | Parameter; every caller passes the profile value (`wp8_evaluation.py:2884`, `:2903`, `:3005-3010`, `:3199`; `wp8_live.py:1030`, `:1111`, `:1851`, `:2449`) | configurable | Z10. |
| 94. `select_dilation::-::max_bytes=bound` #1 | 3200, cdade0b5 | `bound` = profile value (`:3199`); decision read | configurable | Z10. |
| 95. `select_dilation::decision::max_bytes=bound` #1 | 3203, c369c470 | `parse_plan_decision(..., max_bytes=bound)` | configurable | Z10. |
| 96. `validate_run::-::max_bytes=run.settings.limits.max_manifest_bytes` #1 | 3668, 36a37640 | Manifest read at validation | configurable | Producer `limits.max_manifest_bytes` (`wp8_contracts.py:630`, `ge=1_024`, no ceiling, `ceiling_free_int_fields.py:373`); forwarding as row 83. Witness: a non-default 1,024 refuses the seal (`test_wp8_evaluation.py:2274-2281`, the seal path; the validate path itself was not located). Gap: a test through `validate_run` and one above 4 MiB. |
| 97. `wp8_grounding.py::GroundingAnnotation::admissible_regions::max_length=16` #1 | 265, 434cfe44 | Hand-annotated regions | defect | U8. |
| 98. `GroundingAnnotation::kept_objects::max_length=MAX_ANNOTATION_BOXES` #1 | 267, 4fdff932 | Hand-annotated kept objects; 32 | defect | U8. |
| 99. `GroundingAnnotation::protected_boxes::max_length=MAX_ANNOTATION_BOXES` #1 | 266, d6f8d5c0 | Hand-annotated protected boxes; 32 | defect | U8. |
| 100. `PlacementProposal::instance_boxes::max_length=MAX_PROPOSAL_INSTANCES` #1 | 301, 85896aef | Instances the C2 code proposed; 8 against 64 final instances of the placement code | defect | U8. |

## Hand-off

- **Current status:** 4B-runtime-09 read in full: 98 classes, 2 pending (rows 58, 59, finding V1, named check). 4B-runtime-08 row 40 resolved and R-W / R-TLS applied (see that file).
- **What was already done:** every row's source and consumer read; shared reasons Z1, Z6, Z8-Z10; findings U1-U8 and V1 with siblings by slice ID; PM rulings applied; no witness run (superseded by the e855bceb gate).
- **What the next agent must do:** measure the freeze record for rows 58, 59; slice 4E repairs the 30 defects (U1-U8) with the named witnesses and refusal tests and adds the Z10 gap tests (a reviewer file above 1 MiB through `bind_comparison`, a score above 4 MiB); the PM rules on rows 2 and 3 (safety-bound on a backend probe) if it wants P-1 applied there.
- **What must not be repeated:** do not re-derive Z1 or the E5, T3, R1 families; do not re-read `correction_review_operator.py:3584-3615` for a clamp (none).
