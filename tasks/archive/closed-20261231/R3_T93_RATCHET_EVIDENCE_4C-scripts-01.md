> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4C-scripts-01 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (`sha256sum` this turn). Assigned 89, completed (one class) 89, pending 0 rows. Status counts measured by script: 68 `unregistered`, 20 `dead`, 1 `changed` (`window_stage.__all__`, 7 entries against 8 registered). Keys drop the `scripts/` prefix only where noted; the digest column is the first 8 hex characters of the manifest digest. The 33 owner files (28 with live rows, 5 with only dead keys) are all under `scripts/`. Each class comes from the source statement and its consumer. No source, test or registry change.

**PM rulings applied** (texts at the top of the earlier evidence files): R-PATH, R-DENY (`4C-existing-03`), R-DOCS2 (`4C-existing-07`), R-DATA, R-X33 (`4C-existing-09`), R-DATA2 (`4C-runtime-01`), R-U13X, R-MEAS (`4C-existing-04`), R-M, R-W1 (`4B-runtime-10`), R-K1, R-K4, R-S, R-ORPHAN2 (`4C-existing-06`), R-GAP. Decision 576 (no word list or per-language rule in `src/`) was checked on every row although this slice is under `scripts/`: the English tokens are machine labels, record keys and status values compared with files these scripts write themselves, never with user text. Row 11 (`NO_TEXT_ANSWER` `"NONE"`) is the answer word the reader prompt itself fixes.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No manifest row is `configurable` (each is a strict schema, a vocabulary, a label, a path area or a generated-artifact identity), so no producer chain or override test is owed. The one `defect` row (6) and the defect sites of `Unregistered sites` name the wrong result and the repair for slice 4E.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of the 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned source is unchanged since. Key, line and digest are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed.
- No `image_correction` import probe, no network, no test, no mutant. Not re-fetched: the Commons and Openverse anonymous API limits (S15-S17), HTTP status semantics (S5). Not read: the fields named by the 8 `le=1.0` ceilings of `lmf1_experiment.py` and the four fraction ceilings (C9-C12), the `Kind` type bounded by `generate_count_sets.py:229` (C13), the inputs read by `wp13_planner_score.py` (S21), the largest run directory for `MAX_JOBS` (S8).

## Method and measured results (scratch `.tmp/t93s01/`, project `.venv` CPython, stdlib `ast`, `re`, `json`, `subprocess` for read-only `git log`/`git show`; deleted at handoff)

- **Rows:** `rows.py` printed the AST statement at each manifest line: 69 of 69 live rows found (0 not found); 20 dead rows have no line. `refs.py`: word-boundary reference counts over `src`, `scripts`, `tests`, `tools` (class name for `model_config` and field rows; generic names such as `CORRECT`, `WRONG`, `TARGET`, `WRITER` count other holders of the name).
- **Dead keys:** `dead.py`/`dead2.py`: 0 hits of any of the 20 names inside their own file (and 0 hits of `_Unit` there), `git log -S<name> -- <file>` names the commit whose diff removes the defining line (and adds no line with the name): 18 in `737670bd`, 1 in `6e3e3d64`, 1 in `a092daaa`. Each key has a registry entry (`tests/fixtures/language_table_registry.json`: 16 `protocol-bound` `rights-wire` or `wire-vocabulary`, 3 `protocol-bound` `wire-vocabulary`, 1 `safety-bound` `security-parser`); the manifest carries the key as `dead`.
- **Changed row:** `allcheck.py`: `__all__` holds 14 names, all defined in the module (0 undefined), 7 letters-only (`DENSE FUSED LEXICAL STAGES WindowBest WindowSettings accept`) = the manifest's 7; the registry's 8 included `NEGATION_POLICIES`, which `e9f9fb95` added to `__all__` and `ab775062` removed (`git log -S'"NEGATION_POLICIES"'`).
- **Unregistered sites:** `unreg.py` scanned the 33 owner files: module- and class-level assignments (not inside functions) whose name contains `MAX LIMIT BYTES FLOOR SECONDS CHARACTERS CHARS ATTEMPT BOUND COUNT SIZE PIXELS NODES ITEMS WINDOW TIMEOUT DEPTH SIDE RETR BUDGET CAP CEILING MIN_ _MS PORT` and whose value holds a number: **87**; of them 23 are source numeric constants (S1-S23), 61 are `Field(ge=/gt=)` profile fields with a floor and no ceiling, 3 are zero-initial accumulators (`CallOutcome.seconds`, `ImageJob.attempt`, `RunResult.cooled_seconds`). Inline ceilings (`le lt max_length maximum max_items max_bytes`): 15 (C1-C15) of 180 inline bound keywords (the other 165 are floors `ge`/`gt`/`min_length`). `sweep.py`: **0 of the C13 manifest rows have a `scripts/` path**, so no cap or ceiling of `scripts/` is under the C13 ratchet (finding G2).
- **Scanner rule G1:** `tests/support/language_table_scan.py:18` `WORD = [^\W\d_]+` and `:47`, `:92` (read this turn): a string constant counts only when it is letters (spaces removed); a statement with 0 entries is dropped. `unreg.py` replica: **69 module/class-level statements** in 20 owner files whose strings are identifier-shaped but hold `_`, a digit or `-` and have 0 entries (invisible), and **39 statements** in 16 owner files where such strings sit beside a counted word (partly invisible). List in `Unregistered sites` E.
- **Credential shapes (job B):** `Grep` of `src/` for the key prefixes and `route_a_credential_shape` imports; no key value was read or printed.

## Census (counted by script from the Rows table below; reconciles with the 89 manifest rows)

protocol-bound 62, safety-bound 4, artifact-bound 2, defect 1, test-only 0, configurable 0, `dead (confirmed)` 20, pending 0; 89 = manifest rows 89. Status to class: `unregistered` 68 = protocol-bound 61 + safety-bound 4 + artifact-bound 2 + defect 1; `dead` 20 = `dead (confirmed)` 20 (one of them, row 73, is a moved key); `changed` 1 = protocol-bound 1 (row 86).

## Shared reasons

| ID | Reason |
| --- | --- |
| Z-M | `model_config = ConfigDict(extra="forbid", frozen=True, ...)` of a strict schema model (some add `strict=True`, `hide_input_in_errors=True` or `allow_inf_nan=False`): unknown fields refused, instance immutable. Schema behaviour, no value, no width (as `4C-runtime-08` Z-M). `protocol-bound`. |
| Z1 | Closed vocabulary or a member of one: a `Final` string written by one function of the script and compared, parsed or serialized by another (or by a test), or equal to a `src` wire token; no user-language word is interpreted. `protocol-bound`. |
| Z-LIB | A module bound by `importlib.import_module("<library>")`: Python library interface, not a table; scanner false positive (as `4C-runtime-05` rows 57, 88). `protocol-bound`. |

## Rows

| # key | Line, digest | Prior | Consumer and contract | Class | Reason / next action |
| --- | --- | --- | --- | --- | --- |
| 1. generate_knowledge_unicode_tables.py::TARGET | 27, 7a02c87d | unregistered | `:214` `TARGET.write_bytes(render_module(...))`: the generator rewrites `src/image_correction/knowledge_unicode.py`; the inputs it was produced with are pinned beside it (`:24-26` `GENERATOR_REGEX_VERSION`, `GENERATOR_UNICODEDATA_VERSION`, comment "Artifact-bound") | artifact-bound | Path of the one committed generated table; a fixed artifact location, not a deployment choice; 2 own references (declaration, write) |
| 2. lmf1_experiment.py::EffortArm.model_config | 101, f1164fdd | unregistered | `EffortArm` is a field type of `Lmf1Profile` (`:160`) | protocol-bound | Z-M |
| 3. lmf1_experiment.py::Lmf1Profile.model_config | 121, f1164fdd | unregistered | `:215` `Lmf1Profile.model_validate(load_profile_yaml(...))`; 30 own, 75 test references | protocol-bound | Z-M |
| 4. lmf1_experiment.py::MergedArm.model_config | 88, f1164fdd | unregistered | field type of `Lmf1Profile` (`:154`) | protocol-bound | Z-M |
| 5. lmf1_experiment.py::Thresholds.model_config | 72, f1164fdd | unregistered | field type of `Lmf1Profile` (the `src` class of the same name, `count_qualification.py:1152`, is another class) | protocol-bound | Z-M |
| 6. lmf1_experiment.py::UNIT_LOST | 538, 23df7c48 | unregistered | **0 readers:** 1 reference in `src`, `scripts`, `tests`, `tools` (the declaration). The resume rule returns a `UnitOutcome` for a lost unit (`:1485-1486` `lost_outcome`), `run` tests `isinstance(decision, UnitOutcome)` (`:598`), and the evidence key is the literal `"lost"` (`:565`, `:423`, `:1192`) | defect | Orphan vocabulary constant (R-ORPHAN2 family): declares a resume state nothing emits or compares, beside `UNIT_RECORDED` which is used (`:595`, `:1484`). Wrong result: none at run time; a reader looking for the lost-unit state finds a name that is never produced. Repair (4E): delete it, or return it from `classify` and compare it in `run`. Low. Sweep: rows 2-5, 7, 8 of this slice (`lmf1_experiment.py`), `4C-existing-01` 1 row |
| 7. lmf1_experiment.py::UNIT_RECORDED | 537, 1df22e2d | unregistered | producer `:1484`, consumer `:595`; `tests/unit/test_lmf1_experiment.py:1002,1022` assert it | protocol-bound | Z1 (resume-rule token) |
| 8. lmf1_experiment.py::VerdictRule.model_config | 114, f1164fdd | unregistered | field type of `Lmf1Profile` (`:161`) | protocol-bound | Z-M |
| 9. negation_vlm_spike.py::SpikeProfile.model_config | 46, cc4a0624 | unregistered | `:140` `SpikeProfile.model_validate(raw)`; 9 own, 5 test references | protocol-bound | Z-M |
| 10. qwen21_condition_size_compare.py::psutil | 69, d949eed9 | unregistered | `:83-84` `psutil.net_connections(kind="inet")`, `psutil.CONN_LISTEN` | protocol-bound | Z-LIB |
| 11. r3_a0/common.py::NO_TEXT_ANSWER | 202, b8791f1d | unregistered | `:209` drops a reader line equal to it; `tests/unit/test_r3_a0_scripts.py:1065` asserts `f"answer exactly: {common.NO_TEXT_ANSWER}"` is in `judge.READER_PROMPT` | protocol-bound | The no-text answer word the reader prompt fixes (comment `:200-201`); producer (prompt) and consumer (parser) agree by that test. Recorded caveat from the comment: a sign that really reads `NONE` is lost |
| 12. r3_a0/fold_risks_live.py::PREREGISTRATION_LIST | 81, a748c321 | unregistered | `:89` `load_preregistration`; `:92-99` `require_preregistered` refuses a fixture unless its sha256 is committed for the set id (`:4`, `:17`) | artifact-bound | Path of the committed pre-registration list `tests/fixtures/fold_risks_preregistered.json` (entries: set id, sha256, kind, gate); the requirement is enforced at the consumer. 2 entries counted (`tests`, `fixtures`) |
| 13. r3_a0/label_page.py::QUALITY_KEY | 23, e77cdb4a | unregistered | producer `label_page.py:62` (form row key), consumer `agreement.py:154-161` (`from label_page import QUALITY_KEY`) | protocol-bound | Z1 (form and label-file key shared by import) |
| 14. r3_a0/ocr_review.py::_ALL_CERTAIN | 174, 59ec1f2b | unregistered | `:116` passed as the certainty map of a user-typed line; `"certain"` is the token read at `common.py:270`, `ocr_positions.py:236`, `ocr_review.py:90-95,127` | protocol-bound | Z1 (certainty label of the OCR reading record) |
| 15. r3_e2e/collect_references.py::BRACKETS | none | dead | search: 0 hits in the file | dead (confirmed) | removed in `737670bd` (diff line `-BRACKETS = bracket_class(...)`); no surviving site; registry `rights-wire` |
| 16. r3_e2e/collect_references.py::LICENCE_SENTENCES | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` (`-LICENCE_SENTENCES = phrases(`) |
| 17. r3_e2e/collect_references.py::LICENCE_STEMS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` (`-LICENCE_STEMS = re.compile(`) |
| 18. r3_e2e/collect_references.py::LICENCE_TOKENS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 19. r3_e2e/collect_references.py::OFFICIAL_SUFFIX | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 20. r3_e2e/collect_references.py::OPENVERSE_RIGHTS_KEYS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 21. r3_e2e/collect_references.py::PERMISSION_ATTRIBUTES | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 22. r3_e2e/collect_references.py::PERMISSION_TAGS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 23. r3_e2e/collect_references.py::RIGHTS_EVIDENCE_KEYS | none | dead | 0 hits in the file | dead (confirmed) | removed in `6e3e3d64` "Collector: drop licence and source attribution requirement (decision 635)" |
| 24. r3_e2e/collect_references.py::RIGHTS_FIELDS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 25. r3_e2e/collect_references.py::TEMPLATE_ATTRIBUTES | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 26. r3_e2e/collect_references.py::TEMPLATE_MARKERS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 27. r3_e2e/collect_references.py::TEMPLATE_NAME_TAGS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 28. r3_e2e/collect_references.py::TEMPLATE_TAGS | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 29. r3_e2e/collect_references.py::TEMPLATE_VOID | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` |
| 30. r3_e2e/collect_references.py::_Unit.markers | none | dead | the class `_Unit` has 0 references anywhere (`refs.py` own=0, src=0, scripts=0, tests=0) | dead (confirmed) | removed in `737670bd` (diff drops the 12-line comment and field of the identity markers) |
| 31. r3_e2e/generate_count_sets.py::ImageJob.state | 678, 593ee5d9 | unregistered | producer `:750` `_replaced(job, "done" if matches else "conflict", attempt)`; consumers `:916-917`, `:1688-1707`, `:1939`, `:1964-1973` | protocol-bound | Z1 (resume state machine of an image job: `pending`, `done`, `conflict`) |
| 32. r3_e2e/generate_count_sets.py::_Model.model_config | 133, cce2bf9e | unregistered | base of the plan and resource models (11 own references) | protocol-bound | Z-M |
| 33. r3_e2e/knowledge_export.py::DEPICTION_PREDICATE | 96, 5cda4ab1 | unregistered | `:308` `predicate=DEPICTION_PREDICATE`; equals the `src` token `references.py:75` `DEPICTS = "depicts"` and the projection frame `knowledge_text_projection.py:56` | protocol-bound | Z1; comment `:92-95`: the depiction claim with a placeholder facet that keeps the gate `UNKNOWN` (fail closed). Duplicate declaration of one value, drift risk only |
| 34. r3_e2e/list_zero_reference_jobs.py::EVIDENCE_ROOT | 46, eb7f3b7e | unregistered | `:251` `project_path(root, args.run_dir, area=Path(EVIDENCE_ROOT))` refuses a path outside `runs/` (`tool_config.py:63-` rejects traversal, links, device and secret paths); `:254` refuses the root itself. Siblings read: `JOB_FILE` `"job.json"` (`:45`), `MAX_RECORD_BYTES` (S7), `MAX_JOBS` (S8), `CAUSE_*` and `REASON_*` tokens (E list), `EXCLUDED_REASONS` (`:68-76`) | safety-bound | R-PATH: CLAUDE.md:57 names `runs/` as the evidence area; the tool reads recorded job evidence only; a path outside is refused, never redirected |
| 35. r3_e2e/list_zero_reference_jobs.py::REASON_UNKNOWN | 77, 88735c14 | unregistered | `:164` `row["reason"] if row.get("reason") in EXCLUDED_REASONS else REASON_UNKNOWN` | protocol-bound | Z1; comment `:65-67`: any string outside the closed set is reported `unknown` and never echoed (fail closed). Whether `EXCLUDED_REASONS` still equals the `src` `ExclusionReason` values plus two keyword statuses was not compared (`unmeasured`; row class does not depend on it) |
| 36. r3_e2e/pcr2_items.py::AMBIGUOUS | 65, abf8a19f | unregistered | producer `:508`, export `:73`, `:602`; `src/.../sprint4_evaluation.py:82` `AMBIGUOUS = "ambiguous_match"` is another value of the same name, not a copy | protocol-bound | Z1 (pick-outcome label) |
| 37. r3_e2e/pcr2_items.py::CORRECT | 61, 2483c924 | unregistered | producer `:503`, `:506`; consumers `:557`, `:566`, `:594-597`; export `:603`; the 17 `src` hits are the text `GEN-CORRECT`, not this name | protocol-bound | Z1 (verdict label) |
| 38. r3_e2e/pcr2_items.py::KIND_NEGATIVE | 56, 7d43af1e | unregistered | `:57` `KINDS`, `:271` consistency rule (negative with a tolerated pick) | protocol-bound | Z1 (item kind) |
| 39. r3_e2e/pcr2_items.py::KIND_OPTIONAL | 55, 6c4adf71 | unregistered | `:57` `KINDS`, `:174` `self.kind != KIND_OPTIONAL` | protocol-bound | Z1 |
| 40. r3_e2e/pcr2_items.py::KIND_POSITIVE | 54, e64d807a | unregistered | `:57`, `:271`, `:418` | protocol-bound | Z1 |
| 41. r3_e2e/pcr2_items.py::TOLERATED | 62, d40d9c30 | unregistered | `:504` `return TOLERATED if pick in item.tolerated else FALSE_PICK`; export `:70`, `:612` | protocol-bound | Z1 |
| 42. r3_e2e/pcr2_items.py::_OUTCOME_PICKED | 78, 68710b6c | unregistered | `:501` `if outcome == _OUTCOME_PICKED`; the same token is `concept_selection_schema.py:84` `PICKED = "picked"` | protocol-bound | Z1; wire token of the route-A outcome, equal by grep |
| 43. r3_e2e/pcr2_measure.py::KIND_JUDGE | 124, 5a5eb803 | unregistered | `:790` run header kind; read back by `COMPARED_RUN_FIELDS` (`:135`, includes `"kind"`) | protocol-bound | Z1 (run kind) |
| 44. r3_e2e/pcr2_measure.py::KIND_SMOKE | 125, 3a40c0fb | unregistered | `:840` `run_header(KIND_SMOKE, ...)`; compared via `:135` | protocol-bound | Z1 |
| 45. r3_e2e/pcr2_measure.py::STATUS_COMPLETE | 130, eb3e8cf5 | unregistered | producer `:608,619`; consumers `:996`, `:1032`, `:1172`, `:1177` | protocol-bound | Z1 (run status) |
| 46. r3_e2e/pcr2_measure.py::STATUS_PARTIAL | 131, 47d1acf3 | unregistered | producer `:1210`; consumers `:1032`, `:1087` | protocol-bound | Z1 |
| 47. r3_e2e/pcr2_measure.py::STOP_INTERRUPTED | 132, f8dece29 | unregistered | `:1214` `stop=STOP_INTERRUPTED if end is None else str(end.get("error", "aborted"))` | protocol-bound | Z1 (stop reason written into the report); the sibling `STOP_OUTCOMES` (`:121`) is in list E |
| 48. r3_e2e/preflight_check.py::ACCEPTED_STATUS | 160, 83f76eca | unregistered | consumers `:1342,1345`; `src/.../prompt_enhancement.py:1244` writes `"enhancement_status": "fallback"` (the same record, comment `:157-158`) | protocol-bound | Z1 (`enhancement_status` token of the rewrite record) |
| 49. r3_e2e/preflight_check.py::CLOUD_ROUTE | 184, 31f96ad1 | unregistered | consumers `:591`, `:768`, `:953` compare `record.get("generator_route")` | protocol-bound | Z1 (record value) |
| 50. r3_e2e/preflight_check.py::DELIBERATE | 230, cf88e029 | unregistered | `:247-252` maps six closed `dropped_*` codes to it | protocol-bound | Z1 (disposition class of a drop code; the codes are the keys of `DROP_OUTCOMES`, list E) |
| 51. r3_e2e/preflight_check.py::FALLBACK_STATUS | 161, fd277d7f | unregistered | `:1329` | protocol-bound | Z1 (as row 48) |
| 52. r3_e2e/preflight_check.py::KIND_EDIT | 198, 45e41c11 | unregistered | `:1851`, `:1988-1994`, `:2043-2044`; CLI `choices` `:2315` | protocol-bound | Z1 (job kind) |
| 53. r3_e2e/preflight_check.py::KIND_GENERATION | 197, 7aa98e4c | unregistered | `:218`, `:1986-1992`, `:2315`; 8 test references | protocol-bound | Z1 |
| 54. r3_e2e/preflight_check.py::KIND_UNKNOWN | 199, b8993e57 | unregistered | `:1995`, `:2015-2019` | protocol-bound | Z1 (refusal kind when the record is neither) |
| 55. r3_e2e/preflight_check.py::LOSS | 229, 8349fd6b | unregistered | `:254-259` and 9 more drop codes | protocol-bound | Z1 (as row 50) |
| 56. r3_e2e/preflight_check.py::RETRIEVAL_AUTO | 194, 034c66f2 | unregistered | `:875` `if retrieval_mode != RETRIEVAL_AUTO` | protocol-bound | Z1 (record value of the retrieval mode) |
| 57. r3_e2e/preflight_check.py::ROUTE_LOCAL | 211, d1154144 | unregistered | `:213` `VERIFIER_ROUTES`, `:1377`; `src/.../concept_selection_schema.py:62` declares `ROUTE_LOCAL: Final = "local"` | protocol-bound | Z1; second declaration of one value (drift risk only, equal by grep) |
| 58. r3_e2e/preflight_check.py::STORE_BLOBS | 173, 23610c79 | unregistered | `:2176` `KnowledgeStore(work, target, work / STORE_BLOBS, limits)`: blob directory of the gate's scratch copy of the store under `SCRATCH_AREA` (P3) | protocol-bound | Z1; layout name inside a scratch tree the gate creates; 2 own references |
| 59. r3_e2e/preflight_check.py::VERIFICATION_ROLE | 159, 5bcb2419 | unregistered | `:1428` `role.get("role") == VERIFICATION_ROLE` (arm file) | protocol-bound | Z1 |
| 60. r3_e2e/preflight_check.py::VERIFICATION_STAGE | 156, 7a545890 | unregistered | `:1515` `item.get("stage") == VERIFICATION_STAGE` over the job record timeline; `src/.../vlm_selection.py:45` `VERIFICATION_STAGE = "verification"` is imported by `qwen_client.py` | protocol-bound | Z1; second declaration of one value (equal by grep) |
| 61. r3_e2e/previous_job_gate.py::EVIDENCE_AREA | 103, 30b2d6ef | unregistered | `:385`, `:434` `project_path(root, ..., area=EVIDENCE_AREA)`; `pm_verdict.py:59,137`. Siblings read: `JOB_FILE`, `TERMINAL_FILE`, `PLAN_FILE` (`:98-102`), `CONFIG_READ_LIMIT` (S13), `GENERATION_MARKERS` (`:111`) | safety-bound | R-PATH: `runs/` named by CLAUDE.md:57; a path outside is refused by `project_path`. Sibling `pm_verdict.py:59` `INPUT_AREAS = (Path("data"), EVIDENCE_AREA)` is P4 |
| 62. r3_e2e/previous_job_gate.py::WRITER | 96, 61858f3a | unregistered | producer `pm_verdict.py:93` `"written_by": WRITER`, check `previous_job_gate.py:326` `document["written_by"] == WRITER` | protocol-bound | Z1: provenance tag of the verdict record (comment `:95`: the tool is the PM's). The 17 test hits are other `WRITER` names; no test pins this constant (`unmeasured`) |
| 63. r3_e2e/rebind_evidence.py::EVIDENCE_ROOT | 31, 83681e4a | unregistered | `:51-55` `_relative_runs_path` refuses a value not starting with `runs/`, with a backslash or a `.`, `..`, empty part. Sibling: `PLACEHOLDER_SHA256` (`:33`), `_CHUNK_BYTES` (S14) | safety-bound | R-PATH: `runs/` per CLAUDE.md:57; refusal explicit (`RebindError`) |
| 64. r3_e2e/review_references.py::USER_REVIEWER | 91, 4e5f7ba5 | unregistered | producer `:926`; consumer `knowledge_export.py:241` (`review.reviewer == USER_REVIEWER`); test `test_r3_e2e_knowledge_export_a8.py:532,548` | protocol-bound | Z1: reviewer id of a record the user decided (decision 238a, comment `:90`). Sibling `UserOverlay.decided_by: Literal["user"]` (`:801`) is the same schema constant |
| 65. r3_e2e/review_references.py::UserOverlay.schema_ | 800, 8372dfc6 | unregistered | `:831` `UserOverlay.model_validate(strict_json(overlay_bytes))` | protocol-bound | Wire key `schema` read through an alias (the attribute name avoids the pydantic `schema` method); schema field, no value |
| 66. r3_e2e/tool_config.py::LICENSES | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` (`-LICENSES = frozenset(`); added in `e45313ca` |
| 67. r3_e2e/tool_config.py::StrictModel.model_config | 103, aa548132 | unregistered | base of the collector, review and prompt-set models (10 own references; the 13 `src` and 34 `scripts` holders include other classes named `StrictModel`) | protocol-bound | Z-M |
| 68. raise_window_ceilings.py::APPROVAL_GATE | 30, 0c12c414 | unregistered | `:58` `spec_from_file_location("run_approval_gate", APPROVAL_GATE)`; `tests/unit/test_claude_window_ceiling_raise.py:763` loads the same path; a missing spec returns `False` (`:59-60`) | safety-bound | Comment `:29`: the approval checker ships with this repository and is never looked up under `--project-root`: a profile-side script cannot approve its own ceiling raise; no approval means no raise |
| 69. removal_flag_probe.py::SPAN_CATEGORIES | none | dead | 0 hits in the file | dead (confirmed) | removed in `737670bd` (`-SPAN_CATEGORIES = frozenset(`); registry `safety-bound` `security-parser` retires with it |
| 70. retrieval_eval/acceptance.py::AcceptanceProfile.model_config | 73, e4765e45 | unregistered | `:91` `AcceptanceProfile.model_validate(data)`; used by `evaluate_concept_retrieval.py:69` | protocol-bound | Z-M |
| 71. retrieval_eval/acceptance.py::StageFloors.model_config | 56, e4765e45 | unregistered | field type of `AcceptanceProfile` (`:77`) | protocol-bound | Z-M |
| 72. retrieval_eval/build_concept_cards.py::PLAN_STATUS | 85, 9a76b5cb | unregistered | producer `:721` writes `"status": PLAN_STATUS`; `:998` refuses a run unless the plan holds it (and `claude_call_role == "concept_card"`, `:999`); test `test_build_concept_cards.py:745` | protocol-bound | Z1; decision 367 status of a paid-run plan, compared with the file the script itself wrote. English text, but never matched against user text |
| 73. retrieval_eval/concept_route_prompts.py::PICK_RELATION_SETS | none | dead | 0 hits in the file; surviving site `src/image_correction/concept_selection_prompts.py:34` (`PICK_RELATION_SETS: Final = (("same",), ("same", "narrower"))`; consumer `:378-380`; test `test_concept_selection_prompts.py:71`) | dead (confirmed; moved) | removed from the script in `737670bd` (`-PICK_RELATION_SETS = (("same",), ("same", "narrower"))`); the registry also holds a `concept_selection_prompts` entry, so the moved table is registered under its `src` key (not looked up by slice) |
| 74. retrieval_eval/concept_route_prompts.py::V01 | 177, a3b46bab | unregistered | `SelectionPrompt(route.SELECTION_PROMPT_ID, route._SELECTION_SYSTEM, "picks")`; `src/.../concept_selection_prompts.py:356` builds `V01` with the same third argument; 27 test references | protocol-bound | Z1: the shipped prompt revision `V01` and its reply variant `"picks"`; equality of `route.SELECTION_PROMPT_ID` with `V01_ID` was not compared (`unmeasured`; parity tests cover `V01`) |
| 75. retrieval_eval/evaluate_concept_retrieval.py::ABSTAINED | 129, 35ed955a | unregistered | `:667` | protocol-bound | Z1 (outcome label, comment `:123`) |
| 76. retrieval_eval/evaluate_concept_retrieval.py::CORRECT | 124, 36e5da87 | unregistered | producer `:665`; consumers `:762` (`correct_top1`), `:1022` | protocol-bound | Z1 (outcome label) |
| 77. retrieval_eval/evaluate_concept_retrieval.py::OPTIONAL | 126, bde3f1dc | unregistered | `:669` | protocol-bound | Z1 |
| 78. retrieval_eval/evaluate_concept_retrieval.py::WRONG | 125, acff5f04 | unregistered | `:672`, `:767` `count(positives, WRONG, FORBID_HIT)` | protocol-bound | Z1 |
| 79. retrieval_eval/rerank_pool.py::PoolEmbedder.model_config | 133, c26101a7 | unregistered | field type `pool_embedder` (`:160`); the `src` `PoolEmbedder` (`concept_pool_service.py:68`) is a `Protocol`, another class | protocol-bound | Z-M |
| 80. retrieval_eval/rerank_pool.py::RERANKER_MEMBER | 116, 3e284699 | unregistered | `:796` `{RERANKER_MEMBER: load}`, `:799` `pool.use(RERANKER_MEMBER)` | protocol-bound | Z1 (pool member key; producer and consumer in one function) |
| 81. retrieval_eval/rerank_pool.py::RerankEvalProfile.model_config | 143, c26101a7 | unregistered | `:239` `RerankEvalProfile.model_validate(raw[PROFILE_KEY])` | protocol-bound | Z-M |
| 82. retrieval_eval/restore_prompts.py::RESTORER_LEASE_LABEL | 50, 00025075 | unregistered | `restore_prompts.py:199`, `concept_route_cli.py:219` (`label=` of the GPU lease) | protocol-bound | Z1 (lease holder label shared by import) |
| 83. retrieval_eval/store.py::REAL_CATEGORY | 76, f3d3e904 | unregistered | producer `store.py:439`, consumer `build_concept_cards.py:603` | protocol-bound | Z1 (store category beside `MOCK_CATEGORIES`) |
| 84. retrieval_eval/vl_embed_eval.py::VECTORS_DIR | 57, 0b08a13e | unregistered | write `:526`, read `:935-937`; test `test_lmf_plan_field_evidence_retrieval.py:342` | protocol-bound | Z1 (run layout directory) |
| 85. retrieval_eval/vl_embed_plan.py::PlanValue.model_config | 30, 1fe718a7 | unregistered | base of `QueryRow`, `SliceGroup`, `FusionGrid`, `NegativePolicy`, `EvaluationPlan` (`:33-75`) | protocol-bound | Z-M |
| 86. retrieval_eval/window_stage.py::__all__ | 27, 57f43b70 | changed | 14 exported names, all defined (AST); importers: `test_retrieval_eval_window_stage.py:16,145`, `test_retrieval_eval_cli.py:49`, `test_concept_stack_parity.py:41`, `rerank_pool.py`, `evaluate_concept_retrieval.py` read the `src` module of the same name, not this one | protocol-bound | Export interface (decision of `e9f9fb95`); entries 8 to 7 because `NEGATION_POLICIES` was removed in `ab775062` and the name is neither defined nor exported now. The registry count (8) is stale, not the source |
| 87. wp13_planner_score.py::ATOMIC_KINDS | none | dead | 0 hits in the file; repository hits only the manifest and registry | dead (confirmed) | removed in `a092daaa` (`-ATOMIC_KINDS = {"entity", "attribute", "count"}`) |
| 88. wp13_qwen_live.py::RunPlan.model_config | 71, 6ce62aef | unregistered | `:121` `RunPlan.model_validate(`; 17 `scripts`, 13 `tests` references (another `RunPlan` dataclass exists in `r3_e2e/run_generation_e2e.py:231`) | protocol-bound | Z-M |
| 89. wp13_qwen_live.py::SyntheticSource.model_config | 62, 6ce62aef | unregistered | field type of `RunPlan` (`:81`); `tests/unit/test_lmf_plan_field_evidence_validation.py:23,60` | protocol-bound | Z-M |

## Findings

| ID | Finding (wrong result, repair, reasoned not executed) | Sites | Class sweep (same owner, by slice) |
| --- | --- | --- | --- |
| D1 | Orphan constant `UNIT_LOST` (row 6): declared, never read; the lost-unit state is a `UnitOutcome`. Repair: delete or use. Low. | row 6 | `lmf1_experiment.py`: rows 2-5, 7, 8 (`4C-scripts-01`), 1 row in `4C-existing-01`; unregistered sites: S none, 13 profile floors, 8 ceilings (C1-C8) in this file |
| D2 | R-U13X: 11 operator-file size bounds chosen in source and refused above (S2, S4, S9-S13, S19, S21-S23): a plan, CSV, spec, config, profile or metric-target file above the byte count is refused whatever a profile says; no protocol document is cited (comments say "protocol-bound" or "safety-bound" only). Repair (4E): a validated profile or loader value, refused when absent (today's values in every committed profile); non-default and refusal tests. Low (operator scripts). | S2, S4, S9, S10, S11, S12, S13, S19, S21, S22, S23 | `generate_count_sets.py`: rows 31, 32 (`4C-scripts-01`), 4 rows `4C-existing-01`; `pcr2_items.py`: 7 here, 6 `4C-existing-01`; `pcr2_measure.py`: 5 here, 8 `4C-existing-01`; `preflight_check.py`: 13 here, 8 `4C-existing-01`; `previous_job_gate.py`: 2 here, 2 `4C-existing-01`; `tool_config.py`: 2 here; `wp13_planner_score.py`: 1 here, 1 `4C-existing-01`; `build_concept_cards.py`: 1 here, 1 `4C-existing-01`; `rerank_pool.py`: 3 here, 2 `4C-existing-01`. The imports of `MAX_PLAN_BYTES` (`run_followup_edits.py:88`, `run_generation_e2e.py:563`) and `CONFIG_BYTES` (`add_review.py`, `display_binding.py`, `unblind_e2e_results.py`) carry the same defect to those owners (not in this slice, slice not looked up) |
| G1 | **Scanner gap (as `4C-runtime-08` G1, now measured for `scripts/`):** 69 statements invisible and 39 partly invisible in the 33 owner files (list E). | E | the owner files; `src/` has the same rule (63 members in `4C-runtime-08`) |
| G2 | **Cap scan root:** the C13 cap scan runs over `src` only (manifest: 0 of the C13 rows have a `scripts/` path, `sweep.py`), so the 23 numeric constants, 15 ceilings and 61 floors of the 33 `scripts/` owner files have no manifest row; 11 are `defect` (D2). Decision for 4E: extend `le_cap_scan` to `scripts/` or record the scope as out of ratchet. | S1-S23, C1-C15 | all 33 owner files |

## Unregistered sites (R-GAP): cap-like constants, ceilings and path areas of these 33 owner files that have no manifest row

A. **Source numeric constants (23).** Name scan as in Method; derived names or non-module-level bounds are not enumerated (`unmeasured`). "Provisional" = a margin or an input was not measured.

| ID | Site and consumer | Proposed class | Reason / next check |
| --- | --- | --- | --- |
| S1 | `r3_e2e/collect_references.py:72` `MAX_BACKOFF_EXPONENT` 1023 (`:696` `2.0 ** min(attempt, MAX)`) | protocol-bound | mathematical domain: measured `2.0**1023` finite and `2.0**1024` raises `OverflowError` (CPython float, this turn) |
| S2 | `r3_e2e/generate_count_sets.py:89` `MAX_PLAN_BYTES` 4,194,304 (`:532,550`; also `run_followup_edits.py:88`, `run_generation_e2e.py:563`) | defect | R-U13X (D2): operator-authored plan and resource profile |
| S3 | `r3_e2e/generate_count_sets.py:90` `MAX_MANIFEST_BYTES` 4,194,304 (`:637`) | safety-bound (provisional, R-MEAS) | the manifest is written by this tool; refused, never cut; its worst size was not summed |
| S4 | `r3_e2e/generate_count_sets.py:91` `MAX_CSV_BYTES` 4,194,304 (`:1163`) | defect | R-U13X (D2): operator-authored CSV |
| S5 | `r3_e2e/generate_count_sets.py:120` `_RETRYABLE_STATUSES` `{429,500,502,503,504}` (`:813`) | protocol-bound | HTTP transient statuses; the retry count is not here (`unmeasured`: whether it is a profile value was not read) |
| S6 | `r3_e2e/knowledge_export.py:101` `ID_DIGEST_CHARS` 12 (`:146`, `:232`) | protocol-bound | leading hex digits of the image digest in a record id; the full digest stays in the asset field and a shared prefix is refused (`export_id_collision`, comment `:98-100`) |
| S7 | `r3_e2e/list_zero_reference_jobs.py:48` `MAX_RECORD_BYTES` 16 MiB (`:174`) | safety-bound (provisional, R-MEAS) | read bound of a job record the pipeline wrote; larger is refused, never cut (comment `:47`); real record size not measured |
| S8 | `r3_e2e/list_zero_reference_jobs.py:50` `MAX_JOBS` 10,000 (`:100` refuses a larger tree) | pending | the largest run directory was not counted. Next check: read-only count of `job.json` per run directory under `runs/` (R-STAT style); if below a 16-times margin it is `defect` (R-M) |
| S9 | `r3_e2e/pcr2_items.py:59` `MAX_FILE_BYTES` 4 MiB (`:205`) | defect | R-U13X (D2): spec and item files |
| S10 | `r3_e2e/pcr2_measure.py:119` `MAX_FILE_BYTES` 8 MiB (`:207`, `:265`) | defect | R-U13X (D2): operator profile; the run-file half would be safety-bound |
| S11 | `r3_e2e/preflight_check.py:178` `CONFIG_READ_LIMIT` 1 MiB (`:520`) | defect | R-U13X (D2): preflight YAML config |
| S12 | `r3_e2e/preflight_check.py:179` `PROFILE_READ_LIMIT` 16 MiB (`:2192`) | defect | R-U13X (D2): the profile read for its digest |
| S13 | `r3_e2e/previous_job_gate.py:113` `CONFIG_READ_LIMIT` 1 MiB (`:198`) | defect | R-U13X (D2): gate YAML config |
| S14 | `r3_e2e/rebind_evidence.py:39` `_CHUNK_BYTES` 1 MiB (`:69`) | protocol-bound | read-chunk size of a SHA-256 over a file; no effect on the digest (as `4C-runtime-08` N38). `verify_evidence_bindings.py:135` has its own `_CHUNK_BYTES` (not read) |
| S15 | `r3_e2e/tool_config.py:42` `COMMONS_MAX_PAGE_SIZE` 50 (`:119` `le=`) | protocol-bound (provisional) | anonymous Commons limit cited at `:38-41`; upstream not re-fetched (`unmeasured`) |
| S16 | `r3_e2e/tool_config.py:43` `OPENVERSE_ANONYMOUS_MAX_PAGE_SIZE` 20 (`:121` `le=`) | protocol-bound (provisional) | same; Openverse `restricted_features` not re-fetched |
| S17 | `r3_e2e/tool_config.py:44` `OPENVERSE_ANONYMOUS_MAX_DEPTH` 240 (`collect_references.py:1295`) | protocol-bound (provisional) | same (12 pages of 20) |
| S18 | `r3_e2e/tool_config.py:46` `SEED_MAX` `(1 << 63) - 1` (`:177`, `:188` `le=`) | protocol-bound | signed 64-bit seed envelope, inside the `manual_seed` range cited in `4B-existing-03` R-S |
| S19 | `r3_e2e/tool_config.py:47` `CONFIG_BYTES` 1 MiB (`:507,514,565`; `add_review.py`, `display_binding.py`, `unblind_e2e_results.py`) | defect | R-U13X (D2): operator config, prompt set, manifests and metric targets share one source bound |
| S20 | `removal_flag_probe.py:32` `MAX_INPUT_BYTES` 8,000,000 (`:49`) | safety-bound (provisional) | measured `os.path.getsize` of the committed fixture `tests/fixtures/removal_flag_probe_v1.json` = 7,276 B, so the guard is 1,099 times larger (R-M passes); whether another input path is accepted was not read |
| S21 | `wp13_planner_score.py:17` `MAX_INPUT_BYTES` 8,000,000 (`:38`) | defect (provisional) | R-U13X (D2): operator-supplied inputs; the files it reads were not stat'ed |
| S22 | `retrieval_eval/build_concept_cards.py:95` `_MAX_PROFILE_BYTES` 262,144 (`:138`) | defect | R-U13X (D2): card profile |
| S23 | `retrieval_eval/rerank_pool.py:127` `_MAX_PROFILE_BYTES` 65,536 (`:233`) | defect | R-U13X (D2): rerank evaluation profile (comment "Wire-bound ... small YAML", no document) |

B. **Inline ceilings (15; no C13 row because the scan root is `src`).**

| ID | Site | Proposed class | Reason / next check |
| --- | --- | --- | --- |
| C1-C8 | `lmf1_experiment.py:75,76,77,78,79,81,83,84` `le=1.0` | protocol-bound (provisional) | unit-interval ceiling of rate fields of `Thresholds`/`VerdictRule`; field names not read (next check: read `:72-84`) |
| C9-C12 | `tool_config.py:238` `le=1`, `:331` `lt=1`; `vl_embed_plan.py:24` `lt=1`, `:104` `le=1` | protocol-bound (provisional) | fraction domain; field names not read |
| C13 | `generate_count_sets.py:229` `max_length=2` on `claim_kinds` | pending | the bound equals the number of `Kind` values only if `Kind` has two; next check: read the `Kind` alias |
| C14 | `tool_config.py:283` `max_length=128` | protocol-bound | equals the `REGISTRY_ID` grammar `{0,127}` plus the first character (`:37`) |
| C15 | `qwen21_condition_size_compare.py:166` `max_bytes=selected.max_prompt_characters` | pending | a forwarded profile value, not a constant; producer chain not traced (next check: trace `selected`) |

C. **Profile floors (61).** `Field(ge=/gt=)` fields with no ceiling, so no source cap: `lmf1_experiment.py` 13, `negation_vlm_spike.py` 5, `collect_references.py` 1 (`ReferenceManifest.size_bytes`), `preflight_check.py` 4, `previous_job_gate.py` 3, `tool_config.py` 24, `rerank_pool.py` 6, `wp13_qwen_live.py` 5; sum 61. Two have a ceiling (`tool_config.py:119,121`, S15, S16). Whether each is a required field (no source default) was not checked for all 61 (`unmeasured`; the fields are declared without `=` defaults in the `unreg.py` output).

D. **Path areas read next to the EVIDENCE_ROOT-style constants (5 groups).**

| ID | Site | Proposed class | Reason |
| --- | --- | --- | --- |
| P1 | `tool_config.py:35` `PRIVATE_AREA` `Path("data/private/r3-e2e")` (21 callers: `add_review.py`, `collect_references.py`, `display_binding.py`, `generate_images.py`, `knowledge_export.py`) | safety-bound (R-DATA2) | a committed `docs/` file names it: `docs/note/N067-feature-configuration-matrix.md:198` and `:223` ("R3-E2E data location", decision 182; the note marks it planned); `configs/evaluation/r3-e2e-collector.example.yaml:26,27,38` use it. Caveat: N067 is a configuration matrix note, not CLAUDE.md |
| P2 | `generate_count_sets.py:85-87` `SET_AREA` `runs/count-verifier`, `EDIT_SOURCE_AREA` `runs/r3-e2e-edit/sources`, `APPROVED_AREAS` `{"runs"}` (`:598-613`) | safety-bound | `runs/` per CLAUDE.md:57; the two sub-areas are fixed output locations of the brief (comment `:84`) |
| P3 | `preflight_check.py:176` `SCRATCH_AREA` `Path(".tmp")` | safety-bound | `.tmp/` is named by CLAUDE.md section 6; "the only place the gate may write" |
| P4 | `pm_verdict.py:59` `INPUT_AREAS` `(Path("data"), EVIDENCE_AREA)` (not an owner file of this slice) | pending | R-DATA2: no `docs/` line names `data/` as a whole (N067 names the `data/private/r3-e2e/` subtree only), so a bare `data` area is `defect` unless it mirrors the edit driver's source areas as its comment `:58` says; next check: read the edit driver's area set |
| P5 | `list_zero_reference_jobs.py:46`, `rebind_evidence.py:31`, `previous_job_gate.py:103` | safety-bound | rows 34, 63, 61 |

E. **G1: identifier-shaped string constants the scanner cannot see (read only, 69 statements; `line name`).**

- `lmf1_experiment.py` (3): 56 `REPORT_KIND`; 58 `ARMS`; 60 `PLANNER_ARMS`
- `negation_vlm_spike.py` (1): 38 `PAID_CONFIRMATION`
- `r3_a0/fold_risks_live.py` (1): 49 `SET_ID`
- `r3_a0/ocr_review.py` (2): 48 `LOW`; 52 `CONFIRM_SCHEMA`
- `r3_e2e/collect_references.py` (1): 70 `SCHEMA`
- `r3_e2e/generate_count_sets.py` (1): 108 `ALTERNATIVE_COLUMNS`
- `r3_e2e/knowledge_export.py` (3): 89 `PACKAGE_FORMAT`; 91 `WHOLE_IMAGE_SELECTOR`; 97 `UNKNOWN_FACET`
- `r3_e2e/list_zero_reference_jobs.py` (7): 52 `CAUSE_SKIPPED`; 53 `CAUSE_NONE_SENT`; 54 `CAUSE_REFERENCES`; 57 `CAUSE_UNRECORDED`; 61 `REASON_NO_CONCEPT`; 62 `REASON_ALL_DROPPED`; 63 `REASON_UNRECORDED`
- `r3_e2e/pcr2_items.py` (11): 51 `SPEC_SCHEMA`; 52 `ITEMS_SCHEMA`; 53 `RUN_SCHEMA`; 63 `FALSE_PICK`; 64 `FALSE_REJECT`; 66 `REPLY_INVALID_VERDICT`; 67 `NOT_JUDGED`; 79 `_OUTCOME_NONE`; 80 `_OUTCOME_POOL_EMPTY`; 81 `_OUTCOME_AMBIGUOUS`; 82 `_OUTCOME_REPLY_INVALID`
- `r3_e2e/pcr2_measure.py` (4): 103 `PROFILE_SCHEMA`; 117 `_ARM_KEYS`; 121 `STOP_OUTCOMES`; 128 `JOURNAL_SCHEMA`
- `r3_e2e/preflight_check.py` (7): 212 `ROUTE_PRIMARY_CLOUD`; 221 `TTL_OUTCOME`; 225 `CONCEPT_SELECTION_KEY`; 233 `VERIFIER_DROP_OUTCOMES`; 245 `DROP_OUTCOMES`; 648 `DELIBERATE_PROOFS`; 662 `_REFERENCE_CODE_ORDER`
- `r3_e2e/previous_job_gate.py` (7): 117 `NOT_REQUIRED`; 120 `CODE_MISSING`; 121 `CODE_INVALID`; 122 `CODE_MISMATCH`; 123 `CODE_ZERO`; 124 `CODE_RECORD`; 125 `CODE_TOO_MANY`
- `r3_e2e/review_references.py` (1): 120 `ReviewRecord.review_kind`
- `removal_flag_probe.py` (1): 31 `FIXTURE_SCHEMA`
- `retrieval_eval/acceptance.py` (2): 44 `ACCEPTANCE_SCHEMA`; 45 `FIT_PROCEDURE`
- `retrieval_eval/build_concept_cards.py` (6): 83 `CARD_PROFILE_KEY`; 97 `HAIKU_ROUTE`; 98 `_CARD_ROUTES`; 103 `DEFER_ALREADY_ESCALATED`; 104 `DEFER_BUDGET`; 106 `_USAGE_KEYS`
- `retrieval_eval/concept_route_prompts.py` (1): 23 `PARSER_VERSION`
- `retrieval_eval/evaluate_concept_retrieval.py` (4): 127 `FORBID_HIT`; 128 `NO_CONCEPT`; 130 `FALSE_ACCEPT`; 133 `UNCOVERED_SCRIPT`
- `retrieval_eval/rerank_pool.py` (2): 115 `PROFILE_KEY`; 120 `_ADDED_SOURCES`
- `retrieval_eval/vl_embed_eval.py` (3): 62 `ARMS`; 63 `FREEZE_KIND`; 64 `REPORT_KIND`
- `wp13_planner_score.py` (1): 18 `ADVISORY_ISSUES`

Partly invisible (a counted word beside an identifier-shaped string), 39 statements by owner: `generate_knowledge_unicode_tables.py` 1, `lmf1_experiment.py` 1, `negation_vlm_spike.py` 1, `qwen21_condition_size_compare.py` 1, `r3_e2e/generate_count_sets.py` 2, `r3_e2e/list_zero_reference_jobs.py` 1, `r3_e2e/pcr2_items.py` 6, `r3_e2e/pcr2_measure.py` 8, `r3_e2e/preflight_check.py` 5, `r3_e2e/previous_job_gate.py` 1, `raise_window_ceilings.py` 1, `retrieval_eval/acceptance.py` 1, `retrieval_eval/concept_route_prompts.py` 2, `retrieval_eval/restore_prompts.py` 1, `retrieval_eval/store.py` 6, `retrieval_eval/window_stage.py` 1 (lines in `unreg.py` output, not kept).

**Census of the Unregistered sites (counted by script from the tables above; none is a manifest row):** A, 23 constants: defect 11, protocol-bound 8, safety-bound 3, pending 1; 23 = 23. B, 15 ceilings: protocol-bound 13, pending 2; 15 = 15. D, 5 path-area groups: safety-bound 4, pending 1; 5 = 5. C, 61 profile floors: not source caps, not classed one by one. E, 69 hidden plus 39 partly hidden statements: scanner coverage, not classed. Pending sites total 4 (S8, C13, C15, P4), each with its next check. Defect sites: 11 (D2).

## Handoff

- **Current status:** slice 4C-scripts-01 classified: 89 of 89 rows with one class (see Census), 0 pending rows; 20 dead keys confirmed by search and `git log -S`; 1 `defect` row (6); `Unregistered sites` listed with their census; `4C-runtime-08` row 1 PM note recorded in that file. Evidence in this file; no source, test or registry change; scratch `.tmp/t93s01/` deleted.
- **What was already done:** every live row read at its manifest line by AST with reference counts; the consumers of the 23 constants read; the 20 dead names searched in the tree and in git history; the `__all__` difference explained; the scanner rule read and replicated for G1; credential-shape regexes of `src/` listed.
- **What the next agent must do:** the registry slice assigns the first classes of the 68 `unregistered` rows, retires the 20 dead keys (PICK_RELATION_SETS lives on under its `src` key) and updates `window_stage.__all__` from 8 to 7 entries; 4E repairs D1 and D2 and decides G1 and G2; a reader closes the pending sites (S8, C13, C15, P4: the next check named in each).
- **What must not be repeated:** the dead-key search and pickaxe, the `__all__` AST check, the 87-constant name scan, the G1 replica, the reference counts.
