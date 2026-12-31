> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4C-existing-01 (C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (measured with `sha256sum` this turn). Assigned 100, completed (one class) 100, pending 0. Every row is a registered key (status `unchanged`, ordinal 1, a prior class). The task file's "C13" wording for this chunk is a label slip: the slice cluster in the manifest is C25 (language tables). Digest column = first 8 hex characters of the manifest digest. Prior-class codes: P protocol-bound, A artifact-bound, S safety-bound, T test-only. No source, test or registry change.

**PM rulings R-PATH and R-DENY (2026-11-24, pending user review; text at the top of `..._4C-existing-03.md`)** applied to rows 17, 21, 22, 34, 39, 50: R-PATH, a path allowlist inside the project root or a project directory that CLAUDE.md section 6 or `docs/model-storage.md` names (`models/`, `.cache/`, `.tmp/`, `.venv/`, `wheelhouse/`, `runs/`, documented output directories) is `safety-bound`, an area no document names is `defect`. Measured this turn: CLAUDE.md lines 54 and 57 and `docs/model-storage.md` name no `configs/`, `data/`, `outputs/` or `evaluation-data/` (0 hits); `runs/` is named at CLAUDE.md line 57. Result: rows 17 (`runs`) stays `safety-bound`; rows 22, 34, 39, 50 become `defect`; row 21 is a placement-id allowlist, not a path or a policy placeholder, so neither ruling applies and it stays `safety-bound`. R-DENY does not touch this slice.

**PM rulings applied earlier** (text at the top of `..._4B-config-01.md`, `..._4B-runtime-02`..`-05`, `-08`, `-10` and `..._4B-existing-01`..`-03`): they rule on C13 caps and widths (P-1, R-K1, R-K4, R-PIN, R-95, R-SW and the like). None of the 100 tables is a width, count or floor, so none is `defect` by width. The same principles (a deployment value stated only by this repository's own source is `defect`; a closed vocabulary with a named consumer is bound; no hidden source default) were applied to the table content. CLAUDE.md section 10 and decision 576 (no natural-language word list in `src/`) were checked on every `src/` row (93-100): all hold structural identifiers, no user-language words.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable` (each table is a source vocabulary, not a profile value), so no producer chain or override test is owed. Each `defect` row names the wrong result and the repair for slice 4E.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is being edited by another worker; the e855bceb gate verified the manifest and the scanned source is unchanged since. Key, line and digest below are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; no source, test or registry changed.
- No `image_correction` import probe (heavy import avoided). Light measurements this turn, project `.venv` (CPython 3.12.10), scratch under `.tmp/t93-4c01/` (deleted): (a) AST check that every `__all__` name of rows 30, 62, 86, 87, 95, 97 is defined or imported (0 undefined in 28, 12, 7, 7, 4 and 9 names respectively); (b) AST literal equality of row 2 with `claude_call_ledger.py:76` (equal); (c) `pydantic_core` 2.46.5 `core_schema.ErrorType`: all 27 names of row 99 are in its 104-entry table (0 missing); (d) value-by-value presence of the 4 `ALLOWED_*` sets in `generate_label_page.py` (rows 56-59: every value found, 2-6 hits each); (e) `method_comparison._CASE_KEYS_V1` plus `{aspect_ratio, size}` equals `run_generation_e2e._CASE_KEYS` (row 51); (f) `concept_selection_schema.CONTEXT_NONE/SENTENCE` = `none`/`keyword_sentence` (row 33).

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

Check (scratch script `census.py`, deleted): 100 table rows against 100 manifest rows: key, ordinal, line and digest prefix equal for 100 of 100; the prior-class code of every row equals the manifest's legacy reason class (0 differences).

| Prior status | Prior class | Final class | Rows |
| --- | --- | --- | ---: |
| unchanged | protocol-bound (88) | protocol-bound | 78 |
| unchanged | protocol-bound | safety-bound | 2 |
| unchanged | protocol-bound | defect | 7 |
| unchanged | protocol-bound | test-only | 1 |
| unchanged | test-only (9) | protocol-bound | 7 |
| unchanged | test-only | test-only | 2 |
| unchanged | artifact-bound (2) | artifact-bound | 1 |
| unchanged | artifact-bound | protocol-bound | 1 |
| unchanged | safety-bound (1) | protocol-bound | 1 |
| unchanged | any | configurable, pending | 0 |
| total | | | 100 (manifest rows 100) |

Final (after R-PATH, 2026-11-24): protocol-bound 87, safety-bound 2 (rows 17, 21), test-only 3, defect 7 (rows 8, 22, 34, 39, 50, 74, 85), artifact-bound 1, configurable 0, pending 0 (87 + 2 + 3 + 7 + 1 = 100); counted by script from the table class column (verified this turn). First-pass census before the ruling: safety-bound 6, defect 3 (rows 22, 34, 39, 50 were `safety-bound`).

Defect rows (7): 8, 22, 34, 39, 50, 74, 85. Changed from the registry (19 rows): 7 `protocol-bound` to `defect` (8, 22, 34, 39, 50, 74, 85), 2 `protocol-bound` to `safety-bound` (17, 21), 1 `protocol-bound` to `test-only` (7), 7 `test-only` to `protocol-bound` (4, 6, 10, 13, 14, 76, 78), 1 `artifact-bound` to `protocol-bound` (80), 1 `safety-bound` to `protocol-bound` (82). The 81 unchanged-class rows keep the registry reason, re-checked against source and consumer.

## Shared reasons

| ID | Reason |
| --- | --- |
| S1 | Closed key or column set of a record or CSV that the same module reads or writes. The consumer compares set equality or the exact header and refuses a mismatch. The layout is the script's own pre-registered document format, and the table interprets no user language. `protocol-bound`. |
| S2 | `__all__` export list. AST check this turn: every listed name is defined or imported in the module (0 undefined). Python interface, no language decision. `protocol-bound`. |
| S3 | Pillow format, IANA media type and extension map for exactly the raster formats the pipeline accepts; the consumer refuses any other format. `protocol-bound`. |
| S4 | CLI dispatch or `choices` vocabulary of this script; argparse or the dispatcher refuses an unknown value. `protocol-bound`. |
| S5 | Project directory allowlist passed to `paths.resolve(..., approved_directories=...)`. `paths.py:73` requires the first component below the root to be in it and raises `ProjectPathError` otherwise (traversal, junction and foreign-drive refusals precede it). It only narrows `APPROVED_PROJECT_DIRECTORIES` (`paths.py:120`); the operator still supplies the path inside the area, so the area is a containment boundary, not a chosen location. **R-PATH (2026-11-24):** all members documented (`runs`, `.tmp`, `.cache`, `models`) = `safety-bound`; a set that lists an area no document names (`configs`, `data`, `evaluation-data`) = `defect`: wrong result, a path in a documented area outside the source's list (for example `.tmp/` or `build/`) is refused with `ProjectPathError` while the undocumented area is accepted only because the set lists it; repair (4E): take the approved areas from a required validated tool or profile field under the project root, or document the area in CLAUDE.md section 6 / `docs/model-storage.md` (PM call). Low severity. |

## Rows

| Key and ordinal | Line and digest | Prior | Consumer and contract | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- | --- |
| 1 `scripts/generate_knowledge_unicode_tables.py::NEUTRAL_SCRIPTS` #1 | 29 `034cb836` | A | `:44` asserts the pinned UCD labels of `ZYYY` and `ZINH` equal this set; `:62,64` exclude them from script families | artifact-bound | Unicode long script aliases `COMMON`, `INHERITED` checked against the pinned database at build time; not a language selection. |
| 2 `scripts/lmf1_experiment.py::_SPEND_STATES` #1 | 62 `753da700` | P | `:521` sums ledger spend by state | protocol-bound | Equals `claude_call_ledger.py:76` `_SPEND_STATES` as a set (AST check, 4 states). Second hand-kept copy; drift risk, repair optional: import it (nonblocking). |
| 3 `scripts/negation_vlm_spike.py::DRY_SCENARIOS` #1 | 805 `49925281` | T | `:819` selects scripted events; `:919` `--scenario choices` | test-only | Scripted dry-run doubles (name to events and batch count); only the spike's dry path calls it; no live evidence. |
| 4 `scripts/negation_vlm_spike.py::VERDICTS` #1 | 31 `efc52106` | T | `:229` response-schema `enum` sent to the VLM; `:180,278` validate gold and reply | protocol-bound | Changed from test-only: this is the wire vocabulary (`wanted`/`excluded`/`unclear`) of a real VLM call, not a fixture. |
| 5 `scripts/qwen21_condition_size_compare.py::ARMS` #1 | 68 `fb7626d7` | P | `:209-211` writes the policy into `qwen_image` and `qwen_prompt_contract`, then `LocalEditorSettings.model_validate` | protocol-bound | Both values exist in `qwen_condition_size.py` (4 literal hits) and an invalid value fails validation. A/B labels are this experiment's design (one run each, `:67`). |
| 6 `scripts/r3_a0/agreement.py::ANSWERS` #1 | 25 `c05e9294` | T | `:70,86,136,156` validate answers; same table as row 14 | protocol-bound | Changed from test-only: validates real judge and user answers; unknown becomes `unsure` or refusal. Duplicate of row 14 (same digest). |
| 7 `scripts/r3_a0/common.py::EDIT_SOURCES` #1 | 24 `7c6bbf29` | P | `:143-145` builds `PromptCase` for section III/V letters; `tests/unit/test_r3_a0_scripts.py:88` asserts it | test-only | Changed from protocol-bound: it is the fixture identity of the offline A0 prompt set (user-named images, comment `:22-23`), not a protocol. Not hash-pinned in this table (whether the prompt set pins them is unmeasured). Not a product path. |
| 8 `scripts/r3_a0/fold_risks_probe.py::ROLES` #1 | 56 `5856d2b9` | P | none: 0 uses of `ROLES` in the file; the other hits are unrelated names | defect | Orphan table. `:141-154` re-spell `order`/`depiction` inline, so no code enforces this vocabulary (`unsure` is never checked). Wrong result: a registered vocabulary with no consumer, so a reply role outside it passes unchecked if `row["role"]` is ever read. Repair (4E): delete it, or validate `role in ROLES` where rows are built. Low severity. |
| 9 `scripts/r3_a0/ocr_readers.py::_CACHE_VARIABLES` #1 | 24 `95d0b3d8` | P | `:28` adds `MODEL_CACHE_DIR` for surya and redirects each variable | protocol-bound | Environment names fixed by the libraries and the OS (`HF_HOME`, `HF_HUB_CACHE`, `XDG_CACHE_HOME`, `TORCH_HOME`, `TEMP`, `TMP`); the redirect keeps caches in the project (CLAUDE.md section 6). |
| 10 `scripts/r3_a0/ocr_review.py::CONFIRM_ANSWERS` #1 | 53 `cbd18676` | T | `ocr_v3.py:160` refuses an answer outside it | protocol-bound | Changed from test-only: validates real reader answers; same three values as the page exports (row 13). |
| 11 `scripts/r3_a0/ocr_review.py::MODES` #1 | 47 `49454625` | P | `:75-161` loop and key lookups; `ocr_v3.py:152,182,335` | protocol-bound | Record keys `lenient`/`strict` of the review lines. S1. |
| 12 `scripts/r3_a0/ocr_v3.py::FIELD_USES` #1 | 52 `527d5d06` | P | `:165` refuses a `use` outside it | protocol-bound | Field-use values of the v3 ground-truth record; S1. |
| 13 `scripts/r3_a0/text_confirm_page.py::CHOICES` #1 | 50 `66fda2fb` | T | `:147` renders buttons | protocol-bound | Changed from test-only. The three values equal row 10; the labels are Vietnamese display text "for the user (PM request)" per the comment at `:49` and exported values stay English. No lexical interpretation of the text, verbatim user-language UI (CLAUDE.md section 1). Not a per-language table. |
| 14 `scripts/r3_a0/vlm_judge_reader.py::ANSWERS` #1 | 25 `c05e9294` | T | `:42` maps the model token, else `unparsed` | protocol-bound | Changed from test-only: parser of a real judge reply; same table as row 6. |
| 15 `scripts/r3_a0/vlm_judge_reader.py::_MEDIA_TYPES` #1 | 74 `2e06ed44` | P | `:84,98` | protocol-bound | S3 with PNG/JPEG only (the service accepts WEBP too, `audit_provider_clients.py:103`); `:98` refuses WEBP explicitly. A narrower reader, not a deployment value. |
| 16 `scripts/r3_e2e/collect_references.py::RASTER_TYPES` #1 | 69 `82939eca` | P | `:767,772` refuse a mime outside it or a format mismatch | protocol-bound | S3. |
| 17 `scripts/r3_e2e/generate_count_sets.py::APPROVED_AREAS` #1 | 87 `754f88ee` | P | `:613` `paths.resolve(approved_directories=...)` | safety-bound | S5, R-PATH: `runs` only (CLAUDE.md line 57). Changed from protocol-bound. Operator passes the path inside `runs/`. |
| 18 `scripts/r3_e2e/generate_count_sets.py::COUNT_COLUMNS` #1 | 94 `9a190a13` | P | `:1197,1425` header check; `:1309,1393` writers; `tests/unit/test_count_set_generation.py:255-260` | protocol-bound | S1 (review CSV columns). The `language` column is a data column, not a table of languages. |
| 19 `scripts/r3_e2e/generate_count_sets.py::EDIT_COLUMNS` #1 | 109 `eecfc0c0` | P | `:1599` `read_csv_rows` header check | protocol-bound | S1. |
| 20 `scripts/r3_e2e/generate_count_sets.py::Kind` #1 | 124 `6ce1a27a` | P | `:229-241` unique `claim_kinds`, `:391` `kind`, pydantic-validated | protocol-bound | Count claim kinds of the count-set spec; invalid value fails validation. |
| 21 `scripts/r3_e2e/generate_label_page.py::PUBLIC_REGIONS` #1 | 1386 `e478ecaa` | P | `:1402-1409` `public_placement`: a placement outside the set (or a bad region) raises `Unprojectable placement`; `add_review.py:66` types `target_placement` as free `StrictStr` | safety-bound | Changed from protocol-bound. Fail-closed projection allowlist so the blind page shows only structured region ids (comment `:1376`). Caveat measured: no producer in `src/` emits these ids (`top_left` found only in this script and a test); the grammar is this page's own, and any other placement text is refused, never interpreted. Repair is not owed; if the PM wants it typed, 4E can make `target_placement` a schema enum. R-PATH and R-DENY (2026-11-24) do not apply: the set is a placement-id grammar, not a project path or a policy placeholder; class unchanged. |
| 22 `scripts/r3_e2e/judging_report.py::_READ_AREAS` #1 | 33 `caadb1d6` | P | `:58` `paths.resolve` | defect | S5, R-PATH. Changed from protocol-bound (first pass `safety-bound`). `runs` is documented (CLAUDE.md line 57); `configs` is named by neither CLAUDE.md section 6 nor `docs/model-storage.md` (0 hits); the directory exists at the repository root (measured). Wrong result: a judging input in a documented area outside the two listed (for example `.tmp/`) is refused at `:58`. Repair (4E): the area list from a required tool field under the project root, or document `configs/` (PM call). Low severity. |
| 23 `scripts/r3_e2e/knowledge_export.py::_EXTENSIONS` #1 | 105 `bd0c5002` | P | `:340` builds the bundle asset name | protocol-bound | S3 (media type to extension; same map as `test_ui/runs.py:45`). |
| 24 `scripts/r3_e2e/list_zero_reference_jobs.py::EXCLUDED_REASONS` #1 | 68 `03f30b04` | P | `:164` unknown reason reported as `unknown` | protocol-bound | `tests/unit/test_r3_list_zero_reference_jobs.py:415` asserts set equality with the `ExclusionReason` Literal plus the statuses. |
| 25 `scripts/r3_e2e/pcr2_items.py::_ITEMS_KEYS` #1 | 106 `808b316c` | P | `:383` `_document` | protocol-bound | S1 (items file). |
| 26 `scripts/r3_e2e/pcr2_items.py::_ITEM_KEYS` #1 | 107 `3681f250` | P | `:399` set equality | protocol-bound | S1. |
| 27 `scripts/r3_e2e/pcr2_items.py::_POOL_KEYS` #1 | 120 `82f52a8a` | P | `:356` set equality | protocol-bound | S1. |
| 28 `scripts/r3_e2e/pcr2_items.py::_SPEC_ITEM_KEYS` #1 | 95 `4d6e9825` | P | `:250` set equality | protocol-bound | S1. |
| 29 `scripts/r3_e2e/pcr2_items.py::_SPEC_KEYS` #1 | 87 `1feea9a6` | P | `:233` `_document` | protocol-bound | S1 (spec file). |
| 30 `scripts/r3_e2e/pcr2_items.py::__all__` #1 | 601 `aa5faff3` | P | module exports (28 names) | protocol-bound | S2 (0 undefined of 28). |
| 31 `scripts/r3_e2e/pcr2_measure.py::COMMANDS` #1 | 1281 `1b7b2c63` | P | `:1294` dispatch | protocol-bound | S4. |
| 32 `scripts/r3_e2e/pcr2_measure.py::COMPARED_RUN_FIELDS` #1 | 135 `da084e22` | P | `:1038` cross-run comparison | protocol-bound | S1 (run record fields compared across runs). |
| 33 `scripts/r3_e2e/pcr2_measure.py::CONTEXT_MODES` #1 | 104 `d5bd7cab` | P | `:238` | protocol-bound | Equals `concept_selection_schema.py:162` values (`none`, `keyword_sentence`, measured). Second copy. |
| 34 `scripts/r3_e2e/pcr2_measure.py::FILE_AREAS` #1 | 105 `7c295b0b` | P | `:264,271,287` `paths.resolve` | defect | S5, R-PATH. Changed from protocol-bound (first pass `safety-bound`). `runs` documented; `configs` and `evaluation-data` named by no document (0 hits in CLAUDE.md section 6 and `docs/model-storage.md`); both exist at the repository root (measured). Wrong result: a measurement file in a documented area outside the three listed is refused (`:264,271,287`). Repair (4E): as row 22. Low severity. |
| 35 `scripts/r3_e2e/pcr2_measure.py::_PROFILE_KEYS` #1 | 107 `414992d8` | P | `:213` set equality | protocol-bound | S1 (measure profile). |
| 36 `scripts/r3_e2e/pcr2_measure.py::_ROW_KEYS` #1 | 166 `825725d0` | P | `:1161` | protocol-bound | S1. |
| 37 `scripts/r3_e2e/pcr2_measure.py::_RUN_KEYS` #1 | 136 `045dd072` | P | `:1031,1182` | protocol-bound | S1. |
| 38 `scripts/r3_e2e/pcr2_measure.py::_SUMMARY_ROW_KEYS` #1 | 163 `03526765` | P | `:965` superset check | protocol-bound | S1. |
| 39 `scripts/r3_e2e/pm_verdict.py::INPUT_AREAS` #1 | 59 `38033e82` | P | `:143` refuses a source outside `data` or the evidence area | defect | S5-equivalent (`is_relative_to` refusal at `:143`, read this turn: `ToolError("original_input_outside_data_and_runs")`), R-PATH. Changed from protocol-bound (first pass `safety-bound`). `INPUT_AREAS = (Path("data"), EVIDENCE_AREA)` (`:59`); `data` is named by no document (0 hits), the directory exists at the repository root (measured). Wrong result: an original input in a documented area other than `data` and the evidence area is refused. Repair (4E): as row 22. Low severity. |
| 40 `scripts/r3_e2e/preflight_check.py::ARM_MODES` #1 | 218 `c20f7e9f` | P | `:1542` `.get(kind)` | protocol-bound | Maps the generation arm kind to the request mode `generate` (store `QUERY_MODES` has the same value). A script-internal map, not a profile field. |
| 41 `scripts/r3_e2e/preflight_check.py::CHECKS` #1 | 147 `a684f1d4` | P | `:2042` iterates | protocol-bound | Names of this tool's preflight checks (report keys). |
| 42 `scripts/r3_e2e/preflight_check.py::NOT_RETRIEVED_STATUSES` #1 | 191 `d2efe7d9` | P | `:1186` | protocol-bound | Status vocabulary; derived from row 43 plus `skipped`. |
| 43 `scripts/r3_e2e/preflight_check.py::NOT_RUN_STATUSES` #1 | 189 `fc0f87e0` | P | `:926` | protocol-bound | Retrieval status vocabulary of the job record. |
| 44 `scripts/r3_e2e/preflight_check.py::RETRIEVED_STATUSES` #1 | 188 `c5ccb350` | P | `:928` | protocol-bound | `references`/`text_only`; `text_only` also in 7 `src/` files (measured), so the writer emits it. |
| 45 `scripts/r3_e2e/preflight_check.py::TTL_KEYS` #1 | 222 `5ef92ac6` | P | `:724` set equality | protocol-bound | S1; `bundle_expires_at` also in `generation_pipeline.py`. |
| 46 `scripts/r3_e2e/preflight_check.py::VARIANT_CHOSEN_REASONS` #1 | 611 `3eb45eba` | P | `:638`; `tests/unit/test_r3_e2e_preflight.py:574` asserts equality | protocol-bound | `tie_highest_ranked` also in `variant_selection.py` (measured). |
| 47 `scripts/r3_e2e/preflight_check.py::VERIFIER_KEYS` #1 | 202 `e52ed4dc` | P | `:1357` subset check | protocol-bound | S1. |
| 48 `scripts/r3_e2e/previous_job_gate.py::GENERATION_MARKERS` #1 | 111 `cacebc07` | P | `:288,480` key presence marks a generation record | protocol-bound | Record key names `retrieval`, `prompt`. Consumer read; the producer was not re-read (reasoned). |
| 49 `scripts/r3_e2e/previous_job_gate.py::VERDICT_KEYS` #1 | 80 `19e90cf3` | P | `:316-318` | protocol-bound | S1. |
| 50 `scripts/r3_e2e/round_agreement.py::_DATA_DIRS` #1 | 48 `b4227805` | P | `:80,171` `paths.resolve` | defect | S5, R-PATH. Changed from protocol-bound (first pass `safety-bound`). `runs` documented; `evaluation-data`, `data` (and `configs` for reads) named by no document (0 hits); all exist at the repository root (measured). Wrong result: a round-agreement input outside the listed areas (for example `.tmp/`) is refused (`:80,171`). Repair (4E): as row 22. Low severity. |
| 51 `scripts/r3_e2e/run_generation_e2e.py::_CASE_KEYS` #1 | 149 `1c0f01a6` | P | `:368` set equality | protocol-bound | Equals `method_comparison._CASE_KEYS_V1 | {aspect_ratio, size}` (`method_comparison.py:306`, measured). |
| 52 `scripts/r3_e2e/run_generation_e2e.py::_EDIT_CASE_KEYS` #1 | 162 `02303e89` | P | `:407` | protocol-bound | Identical to `method_comparison.py:307`. |
| 53 `scripts/r3_e2e/run_generation_e2e.py::_EDIT_PLAN_KEYS` #1 | 158 `0afbe5ee` | P | `:475` | protocol-bound | Derived from row 55 minus `gemini_success_budget` plus two keys. S1. |
| 54 `scripts/r3_e2e/run_generation_e2e.py::_MEDIA_EXTENSIONS` #1 | 185 `d9e8e3cb` | P | `:913,989,1220` | protocol-bound | S3; same map as `generation_run.py:35`. |
| 55 `scripts/r3_e2e/run_generation_e2e.py::_PLAN_KEYS` #1 | 135 `d685dc99` | P | `:489` set equality | protocol-bound | S1 (plan `r3-e2e-generation-plan/2`). |
| 56 `scripts/r3_e2e/unblind_e2e_results.py::ALLOWED_ARTEFACT_SEVERITY` #1 | 71 `55f97b03` | P | `:392` | protocol-bound | Label-sheet values; all 3 found in `generate_label_page.py` (3-6 hits). |
| 57 `scripts/r3_e2e/unblind_e2e_results.py::ALLOWED_EXTERIOR_PRESERVATION` #1 | 72 `7ab3d087` | P | `:405` | protocol-bound | Same; 4 values found (2-4 hits each). |
| 58 `scripts/r3_e2e/unblind_e2e_results.py::ALLOWED_REQUIREMENT_FIDELITY` #1 | 70 `873fb605` | P | `:390` | protocol-bound | Same; 3 values found (2 hits each). |
| 59 `scripts/r3_e2e/unblind_e2e_results.py::ALLOWED_USABILITY` #1 | 75 `143d4e10` | P | `:392` | protocol-bound | Same; 2 values found (3 hits each). |
| 60 `scripts/r3_ocr/ocr_live_round.py::MEDIA_TYPES` #1 | 84 `056d4d34` | P | `:312` | protocol-bound | S3. |
| 61 `scripts/r3_ocr/ocr_reader_probe.py::PROBES` #1 | 279 `cc9bec97` | P | `:283-289` | protocol-bound | S4. |
| 62 `scripts/retrieval_eval/acceptance.py::__all__` #1 | 266 `fd3980c3` | P | exports (12 names) | protocol-bound | S2 (0 undefined of 12). |
| 63 `scripts/retrieval_eval/build_concept_cards.py::_LEDGER_UNCOUNTED_STATES` #1 | 93 `059f1613` | P | `:580,591` SQL placeholders | protocol-bound | `cancelled` is in the ledger vocabulary (`claude_call_ledger.py:80`) and not in its spend states (row 2). |
| 64 `scripts/retrieval_eval/concept_route.py::CONTEXT_COLUMNS` #1 | 33 `379f1107` | P | `:208` `_read_csv` | protocol-bound | S1. |
| 65 `scripts/retrieval_eval/concept_route.py::PREREG_KEYS` #1 | 41 `5972e820` | P | `:596`; `concept_route_claude.py:107`; `concept_route_cli.py:489` | protocol-bound | S1 (pre-registration file). |
| 66 `scripts/retrieval_eval/concept_route.py::REPORT_ONLY_KINDS` #1 | 40 `f5468c43` | P | `:488` | protocol-bound | Item-kind values of the pre-registered context set; only this module defines them. |
| 67 `scripts/retrieval_eval/concept_route.py::WINDOW_COLUMNS` #1 | 34 `854388c6` | P | `:226`; `concept_route_cli.py:195` | protocol-bound | S1. |
| 68 `scripts/retrieval_eval/concept_route_cli.py::SMOKE_CASES` #1 | 42 `60b68948` | T | `command_smoke` `:666` | test-only | Comment `:40-41`: synthetic smoke cases, never scored, none is a store concept. Vietnamese strings are a multilingual fixture (CLAUDE.md section 1). The caller is an operator CLI subcommand; its result is not evidence. |
| 69 `scripts/retrieval_eval/concept_route_prompts.py::RELATIONS` #1 | 22 `86a2a34c` | P | `:102,170,203` schema enum and validation | protocol-bound | Identical to `concept_selection_prompts.py:33`. |
| 70 `scripts/retrieval_eval/concept_route_prompts.py::ReplyKind` #1 | 25 `9900f2ee` | P | `:110` | protocol-bound | Identical to `concept_selection_prompts.py:39`. |
| 71 `scripts/retrieval_eval/concept_route_prompts.py::_CANDIDATES` #1 | 180 `4fc91835` | P | `:185` `REGISTRY` | protocol-bound | Prompt ids paired with a `ReplyKind`; `reading_relations` is also in `concept_selection_prompts.py`. |
| 72 `scripts/retrieval_eval/dense_calibration.py::IDENTITY_KEYS` #1 | 49 `bdb8af83` | P | `:172`; `tests/unit/test_retrieval_eval_dense_calibration.py:274` asserts keys | protocol-bound | Profile-to-calibration identity key map. |
| 73 `scripts/retrieval_eval/dense_calibration.py::QUERY_COLUMNS` #1 | 34 `bafa401b` | P | `:122` exact header; `concept_route.py:202` | protocol-bound | S1. |
| 74 `scripts/retrieval_eval/evaluate_concept_retrieval.py::SIDES` #1 | 122 `deba16fa` | P | none: 0 uses in the repository by that name (the `--side` choice comes from `SIDE_CHOICES`) | defect | Orphan table, same class as row 8. Wrong result: an unenforced vocabulary that implies a check which does not exist. Repair (4E): delete or use. Low severity. |
| 75 `scripts/retrieval_eval/rerank_pool.py::ORDERS` #1 | 125 `da32bb41` | P | `:338` | protocol-bound | Output ordering names. |
| 76 `scripts/retrieval_eval/rerank_pool.py::SIDE_CHOICES` #1 | 117 `d82e17f7` | T | `evaluate_concept_retrieval.py:1637` `--side choices` | protocol-bound | Changed from test-only: CLI vocabulary (S4) of the evaluation tool; duplicate of row 78 (same digest). |
| 77 `scripts/retrieval_eval/restore_prompts.py::GENERATED_STATUSES` #1 | 52 `42b3920f` | P | `:148` | protocol-bound | Restoration outcome statuses of this module. |
| 78 `scripts/retrieval_eval/restore_prompts.py::SIDE_CHOICES` #1 | 51 `d82e17f7` | T | `evaluate_concept_retrieval.py:1651` | protocol-bound | Changed from test-only; see row 76. |
| 79 `scripts/retrieval_eval/store.py::CONCEPT_KEYS` #1 | 63 `d88d406c` | P | `:459-460` | protocol-bound | S1 (`concepts.jsonl`). |
| 80 `scripts/retrieval_eval/store.py::GEMINI_BASE_FILES` #1 | 32 `525a1502` | A | `:250-261` reads each file and checks its `group` | protocol-bound | Changed from artifact-bound: file names and group to category map of the tune-query spec (comment `:31`); the files are read from a caller-supplied directory and are not pinned by hash or revision here, so there is no immutable artifact to cite. |
| 81 `scripts/retrieval_eval/store.py::GEMINI_BASE_KEYS` #1 | 37 `2d5bc64c` | P | `:258-259` | protocol-bound | S1. |
| 82 `scripts/retrieval_eval/store.py::MOCK_CATEGORIES` #1 | 75 `5489fa6c` | S | `:463` refuses an unknown category on a mock concept | protocol-bound | Changed from safety-bound: its registry reason (invisible or control characters) does not describe it. It is the store row enum, equal to the categories produced by row 80. |
| 83 `scripts/retrieval_eval/store.py::QUERY_KEYS` #1 | 46 `23ff41b8` | P | `:389,519` | protocol-bound | S1 (`queries.jsonl`). |
| 84 `scripts/retrieval_eval/store.py::QUERY_MODES` #1 | 62 `ea5fb196` | P | `:533-534` | protocol-bound | `generate`/`edit`: the two image-service modes. |
| 85 `scripts/retrieval_eval/store.py::STORE_PARTS` #1 | 26 `aa58b104` | P | `:122` `store_root(root)` is the only way to the store; no argument overrides it | defect | Changed from protocol-bound (comment `:25` calls it a protocol-bound layout; no cited format exists, so R-K1 applies). The evidence store location `runs/retrieval-eval` is a hard-wired output directory (CLAUDE.md section 5: directories are configuration); `configs/evaluation/r3-concept-cards.example.yaml:30` already carries its own `card_store_path`. Repair (4E): a required store path in the evaluation profile or CLI, validated under an approved area. Low severity (inside `runs/`). |
| 86 `scripts/retrieval_eval/vl_embed_scoring.py::__all__` #1 | 316 `ab475955` | P | exports (7 names) | protocol-bound | S2. |
| 87 `scripts/retrieval_eval/window_scoring.py::__all__` #1 | 20 `871a4ddc` | P | exports (7 names) | protocol-bound | S2. |
| 88 `scripts/verify_evidence_bindings.py::PASSING_STATES` #1 | 39 `2ea98a07` | P | `:61` `failed` property; `:143-144` returns `PLACEHOLDER` only for the all-zero digest | protocol-bound | Docstring `:5-6`: a placeholder passes by design; `PLACEHOLDER_SHA256` is the protocol marker (`:28-29`). |
| 89 `scripts/wp10_vlm_live_requalification.py::STAGE_ROLES` #1 | 72 `b8e44d8f` | P | `:123,479`; typed `VlmStageRole` | protocol-bound | Typed against `vlm_runtime.py:23`; mypy-checked. |
| 90 `scripts/wp13_planner_score.py::DEPENDENT_KINDS` #1 | 20 `cbb6d447` | P | `:164,174,253` | protocol-bound | Same six kinds as `requirement_ledger.py:2404` `_DEPENDENT_KINDS`. Hand-kept copy though the module already imports `requirement_ledger`; drift risk, repair optional. |
| 91 `scripts/wp8_editor_comparison.py::COMMANDS` #1 | 366 `07baef43` | P | `:393,431` | protocol-bound | S4. |
| 92 `scripts/wp9_gemini_diagnostic.py::STAGES` #1 | 88 `7796c67c` | P | `:206-207,244,381,460` | protocol-bound | Equals row 89 values (measured). Untyped copy. |
| 93 `src/image_correction/api.py::_PUBLIC_LOCATION_NAMES` #1 | 20 `c3b45f5a` | P | `:28-38` redacts unknown error-location parts to `<field>` | protocol-bound | `body`/`path`/`query` plus the `model_fields` of three public schemas, derived, not hand-listed. |
| 94 `src/image_correction/arm_window_store.py::_WITNESS_KEYS` #1 | 34 `cc2f38e0` | P | `:187` set equality | protocol-bound | S1 (window witness record). |
| 95 `src/image_correction/arm_window_store.py::__all__` #1 | 348 `49070c8c` | P | exports (4 names) | protocol-bound | S2. |
| 96 `src/image_correction/audit_provider_clients.py::_MEDIA_TYPES` #1 | 103 `dacf3e8f` | P | `:359` | protocol-bound | S3. |
| 97 `src/image_correction/audit_provider_clients.py::__all__` #1 | 752 `5ba79afd` | P | exports (9 names) | protocol-bound | S2. |
| 98 `src/image_correction/audit_reply_failure.py::AuditReplyCategory` #1 | 38 `0a094a56` | P | `:88`; `json_structure` and `payload_validation` also in 4 other `src/` modules (measured) | protocol-bound | Closed diagnostic label set. |
| 99 `src/image_correction/audit_reply_failure.py::_PYDANTIC_ERROR_TYPES` #1 | 44 `09bb3ec3` | P | `:123` an unlisted type becomes `other_validation` | protocol-bound | All 27 names are in `pydantic_core` 2.46.5 `ErrorType` (104 entries, 0 missing). Fail-closed: no input text is echoed. |
| 100 `src/image_correction/audit_reply_failure.py::_WIRE_KEYS` #1 | 77 `d2e08b8f` | P | `:101` joined with `_KNOWN_SCHEMA_LOCATION_PARTS`; unknown parts become `unknown` | protocol-bound | Wire key names of the audit replies; each of the 12 appears in at least one other `src/` module (counts 1-47, measured). Presence is weak evidence for the two keys with count 1 (`remove_count`, `indices`). |

## Class sweep (siblings with the same bound owner, by slice)

| Defect | Same-owner siblings |
| --- | --- |
| Orphan tables (rows 8, 74) | Both in `4C-existing-01`. Other orphans in other slices are `unmeasured`: a 0-use scan was run only for this slice's 100 names. Next check: run `srcdump.py`-style 0-use detection per slice. |
| Undocumented project area in a path allowlist (rows 22, 34, 39, 50; R-PATH) | `4C-existing-03` rows 70, 80, 87 (`defect`), rows 52, 69, 83 (`safety-bound`); `4C-existing-05` rows 77, 78 (`defect`), row 76 (`safety-bound`) and 14 inline sets; row 17 of this slice stays `safety-bound` (`runs`). Other slices (`4C-existing-07` `preservation_label_kit.py`, `4C-existing-08` `sam_count_sweep_profile.py`, `4C-existing-09`, `4C-existing-10`, `4C-scripts-01`): not classified here, keys listed in the `4C-existing-05` class sweep. |
| Hard-wired evidence location (row 85) | `4C-scripts-01`: `scripts/r3_e2e/list_zero_reference_jobs.py::EVIDENCE_ROOT` (line 46) and `scripts/r3_e2e/rebind_evidence.py::EVIDENCE_ROOT` (line 31), the 4E candidate in the Chunk 4 table. Not read in this turn. Same slice: `scripts/retrieval_eval/store.py::REAL_CATEGORY` (a vocabulary constant, not a location). |
| Duplicate hand-kept vocabularies (rows 2, 6/14, 33, 69, 70, 76/78, 90, 92) | Not defects (values equal, measured); drift risk only. |

## Handoff

- **Current status** 100 of 100 rows classified, 0 pending, 7 defects (rows 8, 22, 34, 39, 50, 74, 85; rows 22, 34, 39, 50 by R-PATH, 2026-11-24), 0 configurable.
- **What was already done** Every row read at source with its consumer and cross-checked (AST, library table, literal equality) where a numeric check was cheap. 19 classes changed from the registry (see census).
- **What the next agent must do** 4E: repair or delete rows 8 and 74, add a store path for row 85, repair rows 22, 34, 39, 50 per R-PATH. PM: decide the registry corrections (the prior reasons of rows 80 and 82 are wrong) and the `PUBLIC_REGIONS` typing question (row 21). Read `4C-scripts-01` rows for the `EVIDENCE_ROOT` siblings.
- **What must not be repeated** Re-deriving the shared reasons S1-S5; the 28 names of the `__all__` checks and the 27 pydantic error types are measured.
