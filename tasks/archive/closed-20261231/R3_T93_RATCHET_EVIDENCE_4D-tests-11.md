> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-tests-11 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (frozen value from the brief; the file was not re-hashed this turn, `unmeasured`, and not edited). Assigned 100, completed (one class) 100, pending 0. All 100 rows are status `unregistered` (measured by script: 0 `dead`, so no dead-key search was owed); ordinal 1 for every key. Keys drop the `tests/` prefix; the digest column is the first 8 hex characters of the manifest digest; "loads" are the lines of AST `Name` loads of the name in its owner module (first 3; count in brackets when larger). No source, test or registry change. Parallel slice 4D-tests-10 is owned by another reader; its file was not touched.

**Step 0 (read-only role, atop the report):** unknowns: none that block (every row has a statement at its manifest line and a consumer in a test module). Plan: (1) locate each statement by AST and list its loads; (2) run the 0-reader and importer scan over the repository; (3) open every consumer that could copy a source value (R-COPY); (4) write one row per occurrence and count the census by script. Finish line: 100 rows with one class each, censuses reconcile, scratch deleted.

**PM rulings applied** (texts in earlier evidence files; R-COPY from this brief): every owner is a test file, so no table is a runtime cap, width, floor or hidden profile default; R-U13X, R-HD97, R-MEAS, R-POLL, R-RETRY, R-TRUNC, R-PATH, R-DENY, R-LANG, R-OVH, R-W9, R-STAT, R-87, R-X33, R-DATA, R-DOCS2 change no row. R-576 (no word list or per-language rule in `src/`) concerns `src/` only: the Vietnamese, Japanese, Thai and Chinese texts in rows 10, 12, 13, 17, 18, 23 are test fixtures. R-COPY: a copy is `defect` only where a source change stays invisible (negative guard, bound, skip predicate without an equality assertion); loud oracles stay `test-only`. Result: 0 defects, 4 gap notes kept `test-only` (G1-G4, borderline, for PM decision), 0 unread fixtures.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable` (each table is a fixture, expectation table, override or refusal witness, or test-gate vocabulary), so no producer chain is owed. Rows 43 and 100 copy values of tracked profile or overlay files, not of a source constant (the profile owns them; the owning slices hold their `configurable` classes).

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line and digest below are the manifest's own; the statement at each manifest line was found by AST (100 of 100, 0 not found).
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed (no behaviour to re-verify).
- No `image_correction` import probe, no pytest run, no mutant, no GPU, no network, no provider call.

## Method and measured results (scratch `.tmp/t11/`, project `.venv` CPython 3.12, stdlib `ast`, `re`, `json`, `os` only; deleted at handoff)

- **Line and key check:** `scan.py` printed the AST statement at each manifest line: 100 of 100 found.
- **Import check (executable entry points):** `reader0.py` read 4,188 text files (1,956 `.py`) of the repository outside `.git`, `.venv`, `.tmp`, `models`, `runs`, caches and parsed the `.py` files (a file that failed to parse was skipped silently; their number was not counted, `unmeasured`). For the 43 owner modules, every `from <stem> import` or `import <stem>` in any `.py` file outside the owner: **0 importers outside `tests/`** (measured, 100 of 100 rows). Name-level test-to-test imports of a slice name (AST `ImportFrom`, listed in the rows): rows 1, 4, 5, 21, 22, 24, 25, 26, 28, 29, 50, 53, 55, 68.
- **0-reader scan (every module-level name of the slice; AST `Name` loads in the owner, plus word search over all text files incl. docs/configs):** 99 rows have at least one load in their owner. **One row has none: row 5 `HAT`** (generation wiring); it is read by `tests/unit/test_merged_vlm_escalation_identity.py` (name-level import), so it has a reader. No row is unread. Word hits for generic names (`CAT`, `GOLD`, `READER`, `SOURCES`, `LEDGER`, `FIXTURE`, `LIMITS`, `CONFIG`, `REPORT`, `SOURCE`, `PROFILES`) in other files are other bindings of the same identifier or prose, not readers of these rows.
- **Cap-like numeric sites inside the 100 statements** (AST: keyword or string dict key containing max/min/limit/timeout/bytes/size/seconds/floor/divisor/side/margin/tolerance/ceiling/chars/tokens/calls/retries/budget/width/height/length/pixels with a numeric constant): **30 sites** (rows and counts: 20: 2, 33: 1, 34: 2, 43: 4, 57: 1, 58: 2, 66: 1, 72: 2, 82: 3, 85: 2, 86: 1, 100: 9; counted by script, `scan.txt`). Sites with arithmetic values (rows 78, 79: `5 * GIB`, `8 * GIB`) are not constants and not counted. Numbers inside test bodies were not scanned (`unmeasured`). None is a source clamp: all are fixture settings, mutation inputs, `hypothesis` bounds or copies of profile values (`test-only`).
- **Pin-by-copy check (R-COPY):** every table that could restate a source value or structure was read at its comparison site: rows 19, 20, 43, 57-60, 62, 64, 66, 67, 71, 78, 79, 87, 91, 96-100 (opened). Findings: **no silent copy of a runtime cap or table.** Copies and their loudness: row 43 `COMMITTED_OFF` (8, 180, 16,777,216 twice) copies the values of tracked profile files and is compared by equality at `test_model_memory_config.py:384` and `:403` (loud both ways); row 100 `RUN_439_BLOCK` copies the run-439 overlay (3, 200, 32, 60.0, 90.0, 600, 1,048,576, 400, 512) and is compared by equality at `test_pcr2_measure.py:594-595` (loud, and deliberate per the comment at `:95-96`); row 57 `max_feather_pixel_passes` 1,073,741,824 is a fixture (source: `Field(ge=0)` at `config.py:8346` and the derived check at `config.py:9585-9592`; the number has 0 hits in `src/image_correction`); row 20 forges `"x" * 61` against the fixture limit 60 at `test_merged_vlm_references.py:90` (a change of that fixture fails `pytest.raises` loudly); row 71 copies the source answer key `"not applicable to an image"` (`observation_audit.py:106`, `:121`): a rename fails loudly at `test_observation_not_applicable.py:134` and `:138`, while the negative guard at `:167` alone would pass silently; row 99 copies two source reason codes (`candidate_coordinator.py:1404`, `:1645`; `wp8_contracts.py:1485-1486`), see G4.
- **Row 91 measurement (`roots.py`, AST over the four worker modules):** non-stdlib import roots of `ocr_worker_core.py`: PIL, torch; `ocr_worker_surya.py`: surya, torch; `ocr_worker_paddle.py`: PIL, torch, transformers; none is in `FORBIDDEN_ROOTS` (0 wrong pass today). The list is a superset of the contract text (decision 364: neither the package nor FastAPI/Pydantic).

## Census (counted by script from the generating table; reconciles with the 100 manifest rows)

Check (`census.py`, scratch, deleted): reads the table below, counts the Class column and the manifest row count, matches each table row to the manifest by key, line and 8-character digest prefix in order.

| Prior status | Final class | Rows |
| --- | --- | ---: |
| unregistered | test-only | 100 |
| unregistered | defect | 0 |
| unregistered | configurable, protocol-bound, artifact-bound, safety-bound, pending | 0 |
| dead | dead (confirmed) or site found | 0 (no dead row in this slice) |
| total | | 100 (manifest rows 100) |

Shared-reason tally (counted by script from the Reason column): G1 1, G2 1, G3 3, G4 1, T1 9, T2 2, T3 63, T4 6, T5 7, T7 7 = 100 (no N1 and no D1: no unread fixture, no defect).

Unregistered sites (cap-like numbers inside the 100 statements, counted by script): 30 = test-only 30, defect 0, pending 0.

## Shared reasons

- **T1** test-gate scan, discovery or path root: a source scan, profile discovery or path read by a ratchet-style or loader test; runtime code never imports it.
- **T2** labelled test double or synthetic registry data that only tests import.
- **T3** fixture or expected value (identifier, repeated-character digest, dummy key, prompt, reply, request, image, language text, path) fed to the code under test; no source value copied unless a row says so.
- **T4** parametrisation, mutation vocabulary or `hypothesis` strategy or bound that only the module's own tests read.
- **T5** expectation table compared with real source output, settings, profile files or a refusal by equality (or a membership whose removal from source fails loudly).
- **T7** non-default override, missing-field or refusal witness: a table of values proved to reach the settings or to be refused.
- **G1-G4** gap notes: the table is a hand list or vocabulary whose additions in source stay unexercised while removals fail loudly; kept `test-only` under R-COPY, the PM may promote them. G1 row 60; G2 row 87; G3 rows 22, 96, 97; G4 row 99.

## Rows (one row per occurrence)

| Key and ordinal | Line, digest | Prior | Actual consumer and governing contract | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- | --- |
| 1 unit/test_merged_vlm_gate_wiring.py::CAT #1 | 71 `bd1b1d77` | unregistered | loads :329, :345, :375 (+7); imported by test_edit_rewrite_gate, test_merged_vlm_region_replan | test-only | T3. Retrieved-concept fixture `cat_c` fed to `ConceptSourceDouble` (`:329`) |
| 2 unit/test_merged_vlm_gate_wiring.py::KHAN #1 | 74 `cf4f1366` | unregistered | loads :527, :550 | test-only | T3. Retrieved-concept fixture `khan_dong` |
| 3 unit/test_merged_vlm_gate_wiring.py::PHO #1 | 72 `f1f11782` | unregistered | loads :509 | test-only | T3. Retrieved-concept fixture `pho_bo` |
| 4 unit/test_merged_vlm_generation_wiring.py::CAT #1 | 102 `bd1b1d77` | unregistered | loads :508; imported by test_merged_vlm_escalation_identity | test-only | T3. Concept fixture fed to `_catalogue_plan` (`:508`) |
| 5 unit/test_merged_vlm_generation_wiring.py::HAT #1 | 103 `8d9e8820` | unregistered | 0 loads in owner; imported by test_merged_vlm_escalation_identity | test-only | T3. Concept fixture `hat_c`, read only by the importing test (so it has a reader); not an unread fixture |
| 6 unit/test_merged_vlm_plan_authority.py::CAT #1 | 51 `bd1b1d77` | unregistered | loads :76, :193 | test-only | T3. Default concept of `step_for` (`:76`) |
| 7 unit/test_merged_vlm_plan_authority.py::GOLD #1 | 53 `cb1114f5` | unregistered | loads :74, :227, :227 (+5) | test-only | T3. Gold verdict map fed to the `oracle` double (`:74`, `:227`) |
| 8 unit/test_merged_vlm_plan_authority.py::KHAN #1 | 52 `cf4f1366` | unregistered | loads :268 | test-only | T3. Concept fixture for the negation prompt run (`:268`) |
| 9 unit/test_merged_vlm_plan_authority.py::LONG_PROMPT #1 | 55 `0f9f2b3e` | unregistered | loads :123, :139, :286 | test-only | T3. English prompt fed to `_serve` (`:123`, `:139`) and to the strategy at `:286` |
| 10 unit/test_merged_vlm_plan_authority.py::NEGATION_PROMPT #1 | 54 `6932b2c1` | unregistered | loads :268 (2 loads) | test-only | T3. Vietnamese user prompt kept verbatim as a multilingual fixture (`:268`); R-576 concerns `src/` only |
| 11 unit/test_merged_vlm_plan_authority.py::PROMPTS #1 | 286 `5c6e065b` | unregistered | loads :292 | test-only | T4. `hypothesis` prompt strategy (`draw(PROMPTS)` at `:292`) |
| 12 unit/test_merged_vlm_plan_authority.py::WORDS #1 | 287 `6a84e373` | unregistered | loads :294 | test-only | T4. `hypothesis` excerpt-fragment strategy (9 words, incl. Vietnamese and Japanese test fragments); a fuzz vocabulary, not a source list |
| 13 unit/test_merged_vlm_prompt_enhancer.py::JA_CAT #1 | 455 `ea6dcbb6` | unregistered | loads :465, :521 | test-only | T3. Japanese concept fixture and expected descriptions fed to the enhancer (`:465`, `:521`) |
| 14 unit/test_merged_vlm_prompt_enhancer.py::NATURAL_ITEMS #1 | 58 `6a6996c7` | unregistered | loads :85, :189, :591 | test-only | T3. Trusted-ledger items fed to `trusted_ledger` (`:85`, `:591`) |
| 15 unit/test_merged_vlm_prompt_enhancer.py::PHO #1 | 385 `5993a1a8` | unregistered | loads :432, :490, :522 (+5) | test-only | T3. Concept fixture with a description containing "served with herbs" used by the leak tests (`:432`, `:490`) |
| 16 unit/test_merged_vlm_prompt_enhancer.py::PLAIN #1 | 386 `b637aee0` | unregistered | loads :533 | test-only | T3. Plain-word concept fixture (`:533`) |
| 17 unit/test_merged_vlm_prompt_enhancer.py::TH_CAT #1 | 454 `d1f914b7` | unregistered | loads :464, :520 | test-only | T3. Thai concept fixture, verbatim multilingual text |
| 18 unit/test_merged_vlm_prompt_enhancer.py::ZH_CAT #1 | 453 `d7a59607` | unregistered | loads :463, :519 | test-only | T3. Chinese concept fixture, verbatim multilingual text |
| 19 unit/test_merged_vlm_references.py::EXAMPLES #1 | 283 `1c5b1a9e` | unregistered | loads :367, :368 | test-only | T5. 31 entries (name, mode, prompt, gold, rule, kept, drops) run through the real contract, rule net and evidence (`:380-389`); `kept` and `drops` compared by equality, so a changed source outcome fails loudly |
| 20 unit/test_merged_vlm_references.py::FORGERIES #1 | 434 `520530a7` | unregistered | loads :469, :473 | test-only | T7. 29 forgery mutations (dict length, measured by AST); each forged record must raise `ValidationError` in `MergedConceptEvidence.model_validate` (`:474`). `"x" * 61` is relative to fixture limit 60 (`:90`); caps `calls` 0 and `max_reason_characters` 0 are forged values. Loosening a source rule fails loudly |
| 21 unit/test_merged_vlm_references.py::SHA_A #1 | 94 `ef13aa59` | unregistered | loads :173, :258, :848 (+14); imported by test_concept_authority, test_merged_vlm_evidence_hardening, test_merged_vlm_references_premortem | test-only | T3. Repeated-character ledger digest dummy |
| 22 unit/test_merged_vlm_references.py::VERDICT_NAMES #1 | 93 `b8b6e838` | unregistered | loads :181, :1202, :1267; imported by test_merged_vlm_references_premortem | test-only | G3. Verdict vocabulary (wanted, excluded, unclear) for parametrisation and strategies; removal in source fails loudly, a new verdict would be uncovered |
| 23 unit/test_merged_vlm_references_premortem.py::EDIT_TEXT #1 | 79 `cfd4258a` | unregistered | loads :418 | test-only | T3. Vietnamese edit prompt fixture fed to `envelope` |
| 24 unit/test_merged_vlm_repair_edit_flag.py::CONFLICT #1 | 90 `6278bb19` | unregistered | loads :109, :178, :192 (+3); imported by test_planner_attempt_detail_merged, test_planner_v7_interactions, test_text_binding | test-only | T3. Two conflicting reply items spliced into scripted replies |
| 25 unit/test_merged_vlm_repair_edit_flag.py::RUNNERS #1 | 49 `b931c6d5` | unregistered | loads :104, :126, :146 (+4); imported by test_planner_obs_text_paths, test_planner_v7_interactions, test_text_binding, test_text_e2d_review | test-only | T4. Parametrisation over the per-request and arm runners |
| 26 unit/test_merged_vlm_service.py::CAT #1 | 71 `b8516d2a` | unregistered | loads :98, :192, :518 (+16); imported by test_planner_failure_capture, test_route_a_runtime | test-only | T3. Concept fixture |
| 27 unit/test_merged_vlm_service.py::FAILURES #1 | 675 `1727b7dc` | unregistered | loads :700 | test-only | T4. `hypothesis` failure-kind strategy over 4 kinds, `sorted(MALFORMED_CODES)` and `too_large`; `MALFORMED_CODES[kind]` is compared with `outcome.failure` at `:199` (loud) |
| 28 unit/test_merged_vlm_service.py::GOLD #1 | 73 `3e5bfcfe` | unregistered | loads :111, :128, :222 (+18); imported by test_planner_failure_capture | test-only | T3. Gold verdict map for the doubles |
| 29 unit/test_merged_vlm_service.py::HAT #1 | 72 `0482f3e9` | unregistered | loads :98, :192, :192 (+12); imported by test_planner_failure_capture, test_route_a_runtime | test-only | T3. Concept fixture |
| 30 unit/test_method_comparison.py::CASES #1 | 59 `3cb4d4ea` | unregistered | loads :116, :626, :858 (+16) | test-only | T3. Three labelled fixture cases (`allow_cloud` False) fed to the run writers |
| 31 unit/test_method_comparison.py::DRIVER #1 | 53 `def9a10e` | unregistered | loads :250, :265 | test-only | T1. Path `scripts/r3_e2e/run_generation_e2e.py` read by two AST guards (`:250`, `:265`) |
| 32 unit/test_method_comparison.py::EDIT_CASES #1 | 729 `ca678be4` | unregistered | loads :798, :809, :850 (+1) | test-only | T3. Three edit-case fixtures with dummy sources and digests |
| 33 unit/test_method_comparison.py::EDIT_PLAN #1 | 738 `e9e1ee2f` | unregistered | loads :748 | test-only | T3. Plan document fixture written by `write_edit_run`; `max_extra_vlm_calls` 1 is a fixture value in a test plan, not a source clamp |
| 34 unit/test_method_comparison.py::FINISHED #1 | 412 `2d6d5f87` | unregistered | loads :427 | test-only | T4. `hypothesis` strategy (statuses, float seconds 0.0-5,000.0, bounds of the strategy) |
| 35 unit/test_method_comparison.py::PLAN_SHA #1 | 56 `8f6e4c64` | unregistered | loads :132, :151, :499 (+1) | test-only | T3. Repeated-character digest dummy |
| 36 unit/test_method_comparison.py::RUNTIME_A #1 | 54 `e40a8067` | unregistered | loads :104, :486 | test-only | T3. Digest dummy |
| 37 unit/test_method_comparison.py::RUNTIME_B #1 | 55 `7ddeb2af` | unregistered | loads :663, :762, :959 (+1) | test-only | T3. Digest dummy for the second run |
| 38 unit/test_method_comparison.py::V1_CASES #1 | 856 `102f43d2` | unregistered | loads :867, :906 | test-only | T3. CASES without the two newer keys, fed to the v1 plan schema tests |
| 39 unit/test_mint_two_route.py::PAIR_ITEMS #1 | 68 `ea4fcdde` | unregistered | loads :163 | test-only | T3. Five (kind, text) items for the pair case |
| 40 unit/test_mint_two_route.py::SINGLE_ITEMS #1 | 76 `57efcc38` | unregistered | loads :163 | test-only | T3. Three items for the single case |
| 41 unit/test_missing_object_placement.py::READ_ONE #1 | 309 `5b891610` | unregistered | loads :1001, :1589 | test-only | T3. `CountReading(UNQUANTIFIED, 1, "a")` fixture passed into `PlacementDecision` |
| 42 unit/test_model_artifacts.py::REVISION #1 | 61 `74290244` | unregistered | loads :144, :1202, :1244 (+5) | test-only | T3. 40-character dummy revision for a tmp cache snapshot (`:1202`); not the pinned artifact identity |
| 43 unit/test_model_memory_config.py::COMMITTED_OFF #1 | 361 `614d62b8` | unregistered | loads :384, :403 | test-only | T5. Copy of the committed `model_memory_pass` off block, compared by equality with each tracked full profile (`:384`) and with dev (`:403`); loud both ways. The values live in profiles, not in source (4 cap-like sites) |
| 44 unit/test_model_memory_pass.py::CAND #1 | 59 `4a6c6f45` | unregistered | loads :94, :104, :121 (+33) | test-only | T3. Two candidate digest dummies |
| 45 unit/test_model_memory_pass.py::CLAUDE #1 | 61 `62d18814` | unregistered | loads :62, :406, :431 | test-only | T3. Confirmer identity fixture (`claude`, `claude-haiku-5-5`); no provider call |
| 46 unit/test_model_memory_pass.py::ITEMS #1 | 63 `7ab265fc` | unregistered | loads :94, :103, :120 (+29) | test-only | T3. Two items (r1, r2) |
| 47 unit/test_model_memory_pass.py::LEDGER #1 | 57 `f37debfa` | unregistered | loads :100, :117, :392 | test-only | T3. Digest dummy |
| 48 unit/test_model_memory_pass.py::LOCAL #1 | 60 `ece0d249` | unregistered | loads :62, :322, :362 (+8) | test-only | T3. Local confirmer identity fixture |
| 49 unit/test_model_memory_pass.py::PROMPT #1 | 58 `91624a58` | unregistered | loads :101, :118 | test-only | T3. Prompt digest dummy |
| 50 unit/test_model_memory_stage.py::ITEMS #1 | 53 `b989b69c` | unregistered | loads :128, :152, :460 (+6); imported by test_vlm_gaps_1b_gemini_verifiers | test-only | T3. Two items |
| 51 unit/test_model_memory_stage.py::LEDGER #1 | 51 `f37debfa` | unregistered | loads :126, :150, :458 | test-only | T3. Digest dummy |
| 52 unit/test_model_memory_stage.py::PROMPT #1 | 52 `91624a58` | unregistered | loads :127, :151, :459 (+1) | test-only | T3. Prompt digest dummy |
| 53 unit/test_model_text_reader.py::READER #1 | 31 `f191afc6` | unregistered | loads :74, :90, :122 (+2); imported by test_model_text_reader_cloud, test_model_text_user_parity | test-only | T3. Reader identity fixture |
| 54 unit/test_model_text_reader.py::ROSTER #1 | 33 `074c8d81` | unregistered | loads :297, :513, :536 (+16) | test-only | T3. Two roster digest dummies fed to `replay` |
| 55 unit/test_model_text_reader.py::WRITER #1 | 30 `ac4a9e67` | unregistered | loads :36; imported by test_model_text_enhancement, test_model_text_plan, test_model_text_reader_cloud | test-only | T3. Writer identity fixture (default argument of `field`) |
| 56 unit/test_multi_owner_cleanup.py::COLLECTOR_KINDS #1 | 1935 `42e3f4ce` | unregistered | loads :1959 | test-only | T4. `hypothesis` scenario vocabulary of eight collector behaviours |
| 57 unit/test_native_only_routes.py::COMPOSITE_ENTRY #1 | 151 `031a8e79` | unregistered | loads :162, :443 | test-only | T3. Valid composite preservation entry used as base of the refusal tests (`:162`, `:390` via `ENTRIES`); `max_feather_pixel_passes` 1,073,741,824 is a fixture (see Pin-by-copy) |
| 58 unit/test_native_only_routes.py::DEFECTS #1 | 356 `03e37538` | unregistered | loads :382, :387 | test-only | T7. Eleven single-field defects, each refused with its message matched (`:391`); `max_feather_pixel_passes` 1 and `max_resolution` 1024 are mutation inputs |
| 59 unit/test_native_only_routes.py::NATIVE_ENTRY #1 | 140 `0ea18116` | unregistered | loads :162, :403, :434 (+1) | test-only | T3. Valid native entry base for the refusal tests |
| 60 unit/test_native_only_routes.py::PROFILE_TABLE #1 | 165 `79180929` | unregistered | loads :257, :262 | test-only | G1. Hand table of tracked profile to route to (strategy, drift mode) (`:259-270`); an unlisted tracked profile is never checked (measured: no glob in the file); a removed or renamed route fails at `:263` |
| 61 unit/test_negation_vlm_spike.py::LANGUAGES #1 | 21 `c2724fa2` | unregistered | loads :36, :278, :309 (+1) | test-only | T3. Three synthetic language codes (`xa`, `xb`, `xc`) for the spike cases; `set(result["by_language"]) == set(LANGUAGES)` at `:278` |
| 62 unit/test_no_hidden_profile_defaults.py::CASES #1 | 33 `101d1a4b` | unregistered | loads :38, :41, :50 (+2) | test-only | T5. Three settings classes with the dev block and the documented optional-field sets imported from `config` (`:27-31`); `has_default == defaulted` by equality (`:46`), and each required field omitted must be refused (`:54-57`) |
| 63 unit/test_no_lazy_given_test_imports.py::TESTS #1 | 15 `27bb3fed` | unregistered | loads :79 | test-only | T1. Root of the whole `tests` tree scanned by `rglob` (`:79`) |
| 64 unit/test_non_runtime_tool_profiles.py::OWN_LOADERS #1 | 26 `fe2f5365` | unregistered | loads :48, :54 | test-only | T5. Registry path to (block, loader); `set(NON_RUNTIME_TOOL_PROFILES) == set(OWN_LOADERS)` (`:48`) is loud both ways; each file must hold only its block and load through its own loader (`:56-57`) |
| 65 unit/test_noncomposable_profiles.py::SYNTHETIC_REASON #1 | 30 `7f40cf44` | unregistered | loads :49, :109, :115 (+1) | test-only | T2. Message of a synthetic registry entry installed with `monkeypatch.setitem` (`:48-52`); the real registry is untouched |
| 66 unit/test_object_fit_config.py::ENABLED #1 | 226 `21bce7b0` | unregistered | loads :233, :234, :235 (+16) | test-only | T7. Non-default enabled block (`factor` 1.3, `per_side_cap_px` 10) and 14 refusals around it (`:233-255`); the profile owns the values |
| 67 unit/test_object_fit_config.py::OFF #1 | 153 `5225e3bd` | unregistered | loads :167, :250, :251 (+1) | test-only | T5. `block == OFF` over every tracked profile (`:167`, loud) and the off-with-values refusals (`:250-252`) |
| 68 unit/test_object_fit_config.py::PROFILES #1 | 33 `146e9422` | unregistered | loads :161, :164; imported by test_store_transfer_config | test-only | T1. Tracked correction-profile discovery (overlays excluded); floor `len(PROFILES) >= 12` at `:161` fails loudly when profiles vanish; additions are exercised by the glob |
| 69 unit/test_object_fit_multi.py::(HOST_REQUEST, HOST_PLAN) #1 | 138 `a9893291` | unregistered | loads :162, :164, :182 (+1) | test-only | T3. Module-level request and plan built by the test helper `two_targets` |
| 70 unit/test_observation_not_applicable.py::FIXTURE #1 | 53 `06f788c3` | unregistered | loads :60 | test-only | T1. Path of `tests/fixtures/observation_8gb_replays.json` (exists), read at `:60` |
| 71 unit/test_observation_not_applicable.py::NOT_APPLICABLE #1 | 52 `8a1c045d` | unregistered | loads :138, :167, :173 (+2) | test-only | T5. Copy of the source answer key (`observation_audit.py:106`, `:121`); the positive assertions at `:134`, `:138` fail loudly on a rename; the negative guard at `:167` alone would pass silently |
| 72 unit/test_observation_not_applicable.py::SOURCE #1 | 54 `00c899ea` | unregistered | loads :130, :163 | test-only | T3. `ImageManifestEntry` fixture (64x64, dummy digest) |
| 73 unit/test_observation_verify.py::PRESERVATION #1 | 35 `ce0c987e` | unregistered | loads :57, :64 | test-only | T3. One preservation goal fixture |
| 74 unit/test_observation_verify.py::REQUIREMENTS #1 | 30 `c5bf705b` | unregistered | loads :57, :63 | test-only | T3. Three requirements fixtures |
| 75 unit/test_ocr_client.py::BAD_BODIES #1 | 720 `066a2b1d` | unregistered | loads :748, :754 | test-only | T7. Thirteen malformed response bodies, each refused by the client (`:754`) |
| 76 unit/test_ocr_client.py::IDENTITY #1 | 75 `abcc3532` | unregistered | loads :680, :750, :1095 (+3) | test-only | T3. Identity digest dummy sent as response header |
| 77 unit/test_ocr_client.py::READER #1 | 74 `31622f36` | unregistered | loads :111, :136, :144 (+4) | test-only | T3. Reader name `surya` as fixture default |
| 78 unit/test_ocr_device_admission.py::CONFIG #1 | 50 `a771b244` | unregistered | loads :79, :80, :81 (+3) | test-only | T3. Worker device config fixture (5 GiB cap, 1 GiB reserve); the worker rule equals the shared functions by a property test (`:68-71`, loud) |
| 79 unit/test_ocr_device_admission.py::REPORT #1 | 51 `2fece2cb` | unregistered | loads :79, :80, :81 (+2) | test-only | T3. Device report fixture (cap 5, total 8, free 7 GiB) with the refusal table at `:84-` |
| 80 unit/test_ocr_device_admission.py::SOURCES #1 | 23 `5bc20f0d` | unregistered | loads :34 | test-only | T1. Package root used to load a worker module by path (`:34`) |
| 81 unit/test_ocr_environment.py::AMBIENT #1 | 14 `ae595df2` | unregistered | loads :39, :117 | test-only | T3. Simulated host environment (dummy token `secret-token`, no real credential) fed to the environment builder |
| 82 unit/test_ocr_image.py::LIMITS #1 | 15 `9839a156` | unregistered | loads :50, :58, :71 (+13) | test-only | T3. Image-limit fixture (1,000,000 bytes, 40,000 pixels, long side 100) fed to `prepare_images`; test values (3 cap-like sites) |
| 83 unit/test_ocr_live_round.py::FRONT_VALUES #1 | 294 `e641df4b` | unregistered | loads :317 | test-only | T7. Complete command line for the front tool; every option omitted in turn must be refused (`:327-334`) |
| 84 unit/test_ocr_live_round.py::SCRIPTS #1 | 26 `9abc6352` | unregistered | loads :43, :48 | test-only | T1. Path `scripts/r3_ocr` of the tools loaded by path |
| 85 unit/test_ocr_resource_settings.py::CPU #1 | 16 `c262f866` | unregistered | loads :33, :55, :78 (+8) | test-only | T7. Valid CPU resource block; every key omitted in turn must be refused (`:55-59`) |
| 86 unit/test_ocr_resource_settings.py::CUDA #1 | 32 `3ef2d388` | unregistered | loads :49, :99, :103 (+2) | test-only | T7. Valid two-GPU block (`worker_count` 4 at `:49`) and base of the refusal cases (`:97-99`) |
| 87 unit/test_ocr_settings.py::PROFILES #1 | 30 `796e8609` | unregistered | loads :62, :72, :353 | test-only | G2. Hand list of 7 OCR profiles (the 7 `configs/services/ocr*.example.yaml` files, measured); a new `ocr*` profile would not be loaded or refused by these tests (no glob in the `test_ocr_*` files); removal fails at load |
| 88 unit/test_ocr_supervisor.py::FAKE #1 | 41 `1e93b90f` | unregistered | loads :116 | test-only | T2. Path of the labelled fake worker `tests/support/fake_ocr_worker.py` |
| 89 unit/test_ocr_vlm_reader.py::GROUNDED #1 | 31 `5e3c4daa` | unregistered | loads :71, :117 | test-only | T3. Scripted grounded reply with a sample box |
| 90 unit/test_ocr_worker_core.py::SOURCES #1 | 17 `5bc20f0d` | unregistered | loads :21, :58, :212 | test-only | T1. Package root for loading worker modules by path |
| 91 unit/test_ocr_worker_wire.py::FORBIDDEN_ROOTS #1 | 218 `2f0ee87c` | unregistered | loads :234 (2 loads) | test-only | T1. Negative import guard of the four worker modules (decision 364); measured 0 forbidden roots today (worker roots: PIL, torch, surya, transformers); the list is a superset of the contract text |
| 92 unit/test_ocr_worker_wire.py::SOURCES #1 | 19 `5bc20f0d` | unregistered | loads :224, :239 | test-only | T1. Package root of the worker files read by AST and text guards |
| 93 unit/test_openai_embeddings_images.py::DIGEST #1 | 23 `b642adf3` | unregistered | loads :117, :119 (2 loads) | test-only | T3. Identity digest dummy and its malformed variants (`:119`) |
| 94 unit/test_openai_images_editor.py::REPORT_SHA256 #1 | 72 `c39cbe6f` | unregistered | loads :148, :290 | test-only | T3. Digest dummy |
| 95 unit/test_optional_check_policy.py::ALL_ADVISORY #1 | 43 `e2da332b` | unregistered | loads :44, :117 | test-only | T3. Advisory policy fixture |
| 96 unit/test_optional_check_policy.py::PRESERVATION_STATUSES #1 | 47 `6c82ddc7` | unregistered | loads :85, :243 | test-only | G3. Preservation status vocabulary for the policy matrix (`:83-101`); removal in source fails loudly, a new status would be uncovered |
| 97 unit/test_optional_check_policy.py::REQUIREMENT_STATUSES #1 | 46 `57a80255` | unregistered | loads :84, :242 | test-only | G3. Requirement status vocabulary for the same matrix (same loudness) |
| 98 unit/test_optional_check_policy.py::UNREAD_ADVISORY #1 | 42 `c3b21cb3` | unregistered | loads :44, :105, :111 (+1) | test-only | T3. Policy fixture (unverifiable advisory, violated block) |
| 99 unit/test_out_of_region_labels.py::TOKENS #1 | 38 `96580679` | unregistered | loads :49, :50 | test-only | G4. `hypothesis` reason-code strategy; two entries copy source codes (`candidate_accepted_by_review`, `candidate_accepted_automatically`) next to opaque `x`; the property (never a pass label) holds for any token, so a source rename is silent but loses only discrimination; borderline, PM decision |
| 100 unit/test_pcr2_measure.py::RUN_439_BLOCK #1 | 97 `822a4a7b` | unregistered | loads :594, :595 | test-only | T5. Draft site confirmed: run-439 overlay copy compared by equality with the overlay file values (`:594`) and the resolved values (`:595`); loud, deliberate (`:95-96`); 9 cap-like sites are overlay values |

## Defects

None. No row names a wrong result or a silent copy of a runtime cap or table; class sweep: not applicable (0 defects). Gap notes G1-G4 are coverage gaps of hand lists (additions invisible, removals loud), recorded for PM decision; sibling hand-list tables of the same kind in other slices were not searched (`not_run`: no defect to sweep).

## Handoff

- **Current status:** slice 4D-tests-11 classified, 100 of 100 rows one class, 0 pending.
- **What was already done:** AST line check, repository-wide importer and word scan, consumer reads, census by script (this turn).
- **What the next agent must do:** the PM decides whether G1-G4 become findings (add a glob or discovery assertion for `PROFILE_TABLE` and the OCR profile list; import the status vocabularies and source reason codes in rows 22, 96, 97, 99); registry first classes for the 100 unregistered rows are the PM's step.
- **What must not be repeated:** the scan, the AST check and the consumer reads of this slice; the cap/table witness stays `not_run` until the `tests/support/` freeze is lifted.
