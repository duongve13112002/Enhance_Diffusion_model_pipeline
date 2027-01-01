> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-tests-07 (C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (computed with `hashlib` this turn; matches the frozen `5dafc6a0…202bb`). Assigned 100, completed (one class) 100, pending 0. Every row has prior status `unregistered` (counted by script: 100 of 100; no `dead` row, so no `dead (confirmed)` and no registry entry to confirm); every ordinal is 1 and every prior reason is null. 36 owner files, all under `tests/unit/` (`test_flux_prompt_tokens.py` to `test_generation_deliverable.py`). Keys carry their repository path; the digest column is the first 8 hex characters of the manifest digest, written by script. No source, test or registry change.

**PM ruling R-ONESIDE (2026-11-24, pending user review).** Watch rows W-A to W-D stay `test-only`. The W-B one-sided bound probes (rows 50, 67) join the 4E repair list exactly like 4D-tests-04 F3 (`"x" * 65` against `max_length=64`): 4E derives each probe from the source bound so a lowered bound fails loudly. W-D (SDK scan skips `evaluation-data`, `tasks`; 0 `genai` hits in 37 files today) joins the 4E scanner-coverage list. Z1 (rows 21, 63, 95, 97 unread fixtures) is cleanup in 4E.

**PM rulings applied.** R-576 (decision 576): all 100 rows are in `tests/`; `src`, `scripts` and `tools` import nothing from `tests` (counted this turn: 0 matches of `^\s*(from|import)\s+tests\b` in `src`, `scripts`, `tools`), so no table here reaches product behaviour; language rows are user-language fixtures fed to `src` (T4). R-COPY (accepted reading): a copy of a source value is `defect` only where a source change stays invisible (negative guard, bound, skip predicate without an equality assertion); a loud oracle stays `test-only`. Under that reading no row is `defect`; the one-sided bound probes (W-B) and three smaller coverage gaps (W-A, W-C, W-D) are watch rows that flip only under a strict reading. R-U13X, R-PATH, R-DOCS2, R-DATA, R-X33 and the other rulings rule on source widths, caps and defaults; no row here is a width, count, floor, timeout or retry in `src`.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable`, so no producer chain or override test is owed here; the configuration witnesses that rows 37, 38, 50, 66 and 67 hold are read, not run.

**Not run (reason):**
- Cap or table witness: `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line, digest prefix and entry count below are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; no source, test or registry changed, so there is nothing for them to find. The tests named in rows were read, not run.
- Heavy-import probes: none. No process of the reader is left running (the one scan stopped by task id was a duplicate of the scan that completed).
- Light measurements (stdlib `ast`, `re`, `json`, `hashlib`, `os`; scratch `.tmp/t07/`, deleted at handoff): (a) the statement at each manifest line printed (100 of 100 found by `ast` at the manifest line); (b) in-file uses outside the statement; (c) real importers by `ast` (`from <module> import NAME`, `<module>.NAME`) over `src`, `tests`, `scripts`, `tools`, `docs`, `configs`; (d) repository-wide mentions of each name; (e) the share of each statement's string constants found in one `src` module (a pointer only; rows with a high share were read against that module); (f) top-level directories that hold `.py` files (for W-D). Consumer regions opened and read: rows 2, 17, 20-21, 31, 33, 37, 39, 41-43, 47, 49-50, 54-58, 70, 76, 78, 81-84, 87, 90, 92-93, 98-99, and the src declarations they cite; rows 66-67 were read only at their numeric literals (`Grep`) and at `test_gemini_vlm_settings.py:895-953`. The other rows were judged from the statement, the use lines and the importer list, as each row states.

## Census (counted by script from the annotations below; reconciles with the 100 manifest rows)

| Prior status | Prior class | Final class | Rows |
| --- | --- | --- | ---: |
| unregistered | none | test-only | 100 |
| total | | | 100 (manifest rows 100) |

Final: test-only 100, defect 0, configurable 0, protocol-bound 0, artifact-bound 0, safety-bound 0, pending 0 (sum 100). By reason: T1 40, T2 13, T3 18, T4 3, T5 14, T6 8, Z1 4. Unregistered sites of the slice: 100 of 100 classified (manifest rows 100; registry rows 0; dead 0; 100 + 0 + 0 = 100). The script asserts 100 rows, prior status `unregistered`, ordinal 1, null prior reason and one annotation per row.

## Shared reasons

| ID | Reason |
| --- | --- |
| T1 | Fixture or double passed to validating src code or to a labelled double; the table asserts no runtime value. `test-only`. |
| T2 | Hypothesis strategy, alphabet or parametrize domain; the src code under test validates or refuses it. `test-only`. |
| T3 | Expected value or oracle compared with src output or a committed profile in the same test (loud on a src change). `test-only`. |
| T4 | User-language or adversarial text fixture (CLAUDE.md section 1, kept verbatim); input to src that must not be decided by a word list (decision 576). `src`, `scripts` and `tools` import nothing from `tests` (counted: 0). `test-only`. |
| T5 | Test-owned path or scan scope over repository files, consumed only by tests; every named file exists (measured this turn: 3 scripts, 6 fixtures, 1 overlay, plus the `src`, `configs` directories). `test-only`. |
| T6 | Placeholder digest of a sha256 hex width (protocol-bound input width); test input. `test-only`. |
| Z1 | Zero readers: no use outside the definition, no importer. A dead fixture, harmless; classed `test-only`, cleanup is nonblocking (finding Z1). |

## Findings (slice 4E or a PM decision)

| ID | Finding | Rows | Siblings |
| --- | --- | --- | --- |
| Z1 | 0 readers (counted by script and confirmed by `Grep` of the owner file): `test_fold_risks_live_analysis.py:131` `CLAUDE` (the same literal is repeated inline at :137-:139), `test_gemini_vlm_provider.py:103` `SPENT` (1 repository mention), `test_generation_deliverable.py:790` `DIGESTS` and `:793` `IDS`. Dead fixtures; removal is cleanup, no wrong result. | 21, 63, 95, 97 | none outside the slice measured |
| W-A | Watch (R-COPY strict reading only). Rows 54-56 copy the private src tuples `_TERMINAL_STATES`, `_ERROR_HELD_STATES` and `_SPEND_STATES` (`src/image_correction/claude_call_ledger.py:78`, `:77`, `:76`; identical membership by eye, not by import) as the oracle of the model-based ledger test (`tests/unit/test_gemini_vlm_ledger.py:1099-1130`). A removed or moved state makes the ledger disagree with the model (loud); a state added in src is never drawn (a coverage gap, not a false pass). Stays `test-only`; if flipped, import the names or assert equality once. | 54, 55, 56 | same family as W1 of `4D-tests-05` |
| W-B | Watch (R-COPY strict reading only): one-sided bound probes. These refusal rows copy a src bound plus one instead of importing it. Raising or widening the src bound turns the refusal test red (loud); lowering or narrowing it stays green (silent). In `tests/unit/test_gemini_generator.py`: `:158` `"x" * 513` (src `generation_registry.py:489` `max_length=512`), `:173` `1_119` (src constant `GEMINI_DOCUMENTED_DEFAULT_IMAGE_TOKENS = 1120`, `generation_registry.py:107`, not imported here), `:167` `14` (loud: the cap is asserted by equality in `test_gemini_editor.py:908-909`). In `tests/unit/test_gemini_vlm_settings.py`: `:447` `2**63` (SQLite integer domain), `:473` `2**62 + 1` (src `_DAY_WINDOW_BOUND = 2**62`, `gemini_vlm_settings.py:130`, not imported), `:484` `"1234567"` (src `GEMINI_VLM_DECISION = [0-9]{1,6}`, `:116`), `:496`/`:497` `"ab" * 31` and `"AB" * 32` (sha256 width 64, protocol-bound). The rows read hold no acceptance value at the bound itself for `:158`, `:173`, `:473`, `:484`. Repair if flipped: import the constant and add a row accepted at the bound; refusal at bound plus one. Same shape on both sides is already present for `max_images_per_call` 3600/3601 (`:905`, `:947`, outside the rows). P3. | 50, 67 | no sibling by slice ID measured beyond these two rows |
| W-C | Watch. Row 70 draws 5 hand-written (identity verdict, agreement) pairs; the oracle (`test_generation_acceptance.py:607-609`) treats only `("match", "consistent")` as complete. A pair added in src is never drawn (coverage gap; the oracle is loud for the pairs drawn). | 70 | |
| W-D | Watch (ratchet scope). Row 39 scans `src`, `scripts`, `tools` for an unpinned Gemini client (`test_gemini_client_pin.py:758`, `:884-:887`); row 41 names the SDK client classes (an external vocabulary). Measured: `.py` files also live in `evaluation-data` (1) and `tasks` (36), outside the scan; 0 occurrences of `genai`, `_api_client` or `BaseApiClient` in them today, so no wrong result exists now; a client built there later would pass unseen. A file selection, not a copied value, so `test-only`; nonblocking. | 39, 41 | |
| N1 | Numbers, not assumptions. Copies of src values in this slice that fail loudly (stay `test-only`): row 47 (13 colours = cap 13, equality at `test_gemini_editor.py:908-909`), row 17 (table size 36 pinned at `:405`), rows 22-23 (contract_version "3" asserted accepted: a bump turns the tests red), row 76 (record key set by equality), rows 31 and 33 (pinned fixture file hash `:20`, `:33`), row 49 (external documentation subset, `<=` at `:659`). Silent copies: none outside W-A to W-D. No test of the slice pins a runtime cap by copying it other than W-B. Numeric literals of 16 or more in the statements are sha widths (64, 32) or test sizes. | | |

Class sweep: no `defect` row, so there are no sibling sites to list by slice ID. Neighbouring slices (`4D-tests-06`, a parallel reader, and `4D-tests-08`) were not inspected.

## Rows

Prior status is `unregistered` for all rows. "(n)" is the manifest entry count of the occurrence. Reason IDs are above.

| Key and ordinal | Line and digest | Consumer and contract | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- |
| 1 `tests/unit/test_flux_prompt_tokens.py::TINY_CONFIG` #1 | 301 `c56c0c08` | (1) tokenizer-config double (bos/eos/model_max_length 8) of the FLUX prompt-token test; read at :320 | test-only | T1. |
| 2 `tests/unit/test_flux_reference_listener.py::_ImagesEdit.extension_fields` #1 | 55 `b5c9b145` | (1) duck-typed ManagedImagesEditSettings double (class attribute) read by attribute by the app under test; src/image_correction/config.py:3173 requires "seed" in extension_fields; no in-file use outside the class | test-only | T1. |
| 3 `tests/unit/test_fold_order_check.py::ADD_SPECS` #1 | 214 `ad4c2e08` | (7) add-object spec rows (text, kind, change kind, atomic, depends_on); builder input at :312, :313 | test-only | T1. |
| 4 `tests/unit/test_fold_order_check.py::CASES` #1 | 514 `eb2fecc7` | (1) (prompt, specs) domain of the subset property test: index drawn 0..len(CASES)-1 (:525), read at :532; the oracle is "verdict fold is a subset of the flag-only fold" | test-only | T2. |
| 5 `tests/unit/test_fold_order_check.py::CROSS_SPECS` #1 | 220 `ef9d0679` | (9) remove-object spec rows with a negation; builder input at :378, :384 | test-only | T1. |
| 6 `tests/unit/test_fold_order_check.py::DEPICTION_TEXT` #1 | 953 `19ada6eb` | (4) reply text double of a depiction verdict; read at :987; imported by test_fold_order_check_merged.py and test_fold_risks_live_analysis.py | test-only | T1. |
| 7 `tests/unit/test_fold_order_check.py::DOG` #1 | 169 `7842bf19` | (1) English prompt fixture "Add a dog catching a ball"; 5 in-file uses | test-only | T1. |
| 8 `tests/unit/test_fold_order_check.py::DOG_SPECS` #1 | 170 `0d4dea2b` | (6) spec rows of the DOG prompt; 5 in-file uses (:308-:311, :516) | test-only | T1. |
| 9 `tests/unit/test_fold_order_check.py::EDIT8_ROWS` #1 | 277 `1b71b1ff` | (3) shapes.Row tuples of the edit-8 case (Vietnamese spans); read at :400 | test-only | T1. |
| 10 `tests/unit/test_fold_order_check.py::EDIT_BOTH_DEPICTION` #1 | 276 `98300ec8` | (4) depiction verdicts over the Vietnamese edit prompt (Đổi, thành); read at :396, :399 | test-only | T4. |
| 11 `tests/unit/test_fold_order_check.py::EDIT_BOTH_ORDER` #1 | 275 `30571085` | (6) order verdicts over the Vietnamese edit prompt (bát mì); read at :395, :398 | test-only | T4. |
| 12 `tests/unit/test_fold_order_check.py::HAT_SPECS` #1 | 163 `973f1ecb` | (9) spec rows of the HAT prompt; 17 in-file uses; imported by test_fold_risks_fix1.py | test-only | T1. |
| 13 `tests/unit/test_fold_order_check.py::NON_ENTITY` #1 | 282 `c4d146ce` | (2) verdict double that takes no entity; read at :298 | test-only | T1. |
| 14 `tests/unit/test_fold_order_check.py::ONE` #1 | 567 `a0e82e3b` | (2) one-candidate tuple double; 17 in-file uses; not imported (test_ledger_fold_carrier.py mentions the module and the name but has no import) | test-only | T1. |
| 15 `tests/unit/test_fold_order_check.py::ORDER_TEXT` #1 | 952 `4e050a6f` | (4) reply text double of an order verdict; 7 in-file uses; imported by test_fold_order_check_merged.py and test_fold_risks_live_analysis.py | test-only | T1. |
| 16 `tests/unit/test_fold_order_check.py::SHA` #1 | 61 `faf7dab7` | (1) placeholder sha256 ("a" * 64); 4 in-file uses; imported by test_fold_risks_fix1.py | test-only | T6. |
| 17 `tests/unit/test_fold_order_check.py::STRUCTURAL` #1 | 289 `0311bd49` | (118) 36 named cases (build, verdict, expect "fold" or "keep") compared in test_structural_case: subset of the flag-only fold (:416) and equality when "fold" (:418); the table size is pinned by test_the_structural_set_has_36_cases (:405), so an edit of the table is loud | test-only | T3. |
| 18 `tests/unit/test_fold_risks_fix1.py::CONFIRMED` #1 | 110 `a54464cd` | (3) verdict double confirming the hat order; read at :114, :161 | test-only | T1. |
| 19 `tests/unit/test_fold_risks_fix1.py::SRC` #1 | 29 `2f1ea760` | (1) path of src/image_correction (exists) read at :69 | test-only | T5. |
| 20 `tests/unit/test_fold_risks_live_analysis.py::BASE_ARGS` #1 | 125 `187bf3d0` | (2) argv base of the live-analysis harness; read at :145 with SystemExit code 2 asserted (:146) | test-only | T1. |
| 21 `tests/unit/test_fold_risks_live_analysis.py::CLAUDE` #1 | 131 `d03c190d` | (1) zero readers: no in-file use outside the statement (the same literal is repeated inline at :137-:139) and no importer | test-only | Z1. |
| 22 `tests/unit/test_fold_risks_live_analysis.py::COVERED_REPLY` #1 | 466 `861398bc` | (9) planner reply JSON (HAT_REPLY plus one relation); asserted "trusted" at :495-:499 (a contract_version change turns it red: loud) | test-only | T1. |
| 23 `tests/unit/test_fold_risks_live_analysis.py::INCOMPLETE_REPLY` #1 | 484 `44a31bd0` | (8) planner reply with coverage_complete false; asserted planner_reply_parsed True and needs_review at :504-:508; copies contract_version "3" (a src bump turns it red: loud) | test-only | T1. |
| 24 `tests/unit/test_fold_risks_live_analysis.py::SCRIPT` #1 | 34 `63aa5f39` | (1) path of scripts/r3_a0/fold_risks_live.py (exists); 8 in-file uses (:41-:690) | test-only | T5. |
| 25 `tests/unit/test_fold_risks_probe.py::PATH` #1 | 19 `51919994` | (2) path of tests/fixtures/fold_risks_checker_probe_1.json (exists); 9 in-file uses | test-only | T5. |
| 26 `tests/unit/test_fold_risks_probe.py::PATH_2` #1 | 67 `0a419979` | (2) path of tests/fixtures/fold_risks_checker_probe_2.json (exists); 6 in-file uses | test-only | T5. |
| 27 `tests/unit/test_fold_risks_probe.py::PATH_3` #1 | 116 `7e3b78c5` | (2) path of tests/fixtures/fold_risks_checker_probe_3.json (exists); 3 in-file uses | test-only | T5. |
| 28 `tests/unit/test_fold_risks_probe.py::PATH_4` #1 | 149 `7cdad693` | (2) path of tests/fixtures/fold_risks_checker_probe_4.json (exists); read at :154, :155 | test-only | T5. |
| 29 `tests/unit/test_fold_risks_probe.py::SCRIPT` #1 | 20 `252b7ced` | (1) path of scripts/r3_a0/fold_risks_probe.py (exists); read at :25, :27, :33 | test-only | T5. |
| 30 `tests/unit/test_fold_risks_profiles.py::SCRIPT` #1 | 13 `5f801c42` | (1) path of scripts/r3_a0/fold_risks_profiles.py (exists); read at :17, :19, :25 | test-only | T5. |
| 31 `tests/unit/test_fold_risks_set.py::LANGUAGES` #1 | 21 `ef072fc2` | (8) expected language set of the pinned set file: Counter equality with nine per language (:39); the file hash is pinned (SET_SHA256 :20, test :33) | test-only | T3. |
| 32 `tests/unit/test_fold_risks_set.py::PATH` #1 | 18 `dba8a591` | (2) path of tests/fixtures/fold_risks_set_1.json (exists); imported by test_fold_risks_live_analysis.py | test-only | T5. |
| 33 `tests/unit/test_fold_risks_set.py::STRATA` #1 | 22 `3eaac641` | (4) expected stratum counts of the pinned set file: Counter equality at :40 | test-only | T3. |
| 34 `tests/unit/test_folded_lexical_retrieval.py::FOLDED` #1 | 28 `9ca6589d` | (2) retrieval profile overrides merged into retrieval_settings(...), which validates them; read at :36, :106 (the src validator owns the lexical form and weights) | test-only | T1. |
| 35 `tests/unit/test_g4_bar.py::REPLAYS` #1 | 28 `ebbf099d` | (1) path of tests/fixtures/observation_8gb_replays.json (exists); read at :47 | test-only | T5. |
| 36 `tests/unit/test_g4_bar.py::SATISFIED` #1 | 29 `1464de7c` | (1) literal status string "satisfied" used as a fixture value; read at :32, :123, :186 | test-only | T1. |
| 37 `tests/unit/test_g9a_required_fields.py::CASES` #1 | 35 `3c162732` | (7) 7 refusal cases of the G9a required fields: each deletes one key of configs/dev.yaml and expects ValueError (:51-:59); a field that gains a source default turns it red (loud); it does not enumerate new required fields (a coverage gap, not a hidden change) | test-only | T3. |
| 38 `tests/unit/test_g9b_required_fields.py::CASES` #1 | 50 `e1d26524` | (6) 6 refusal cases of the G9b required fields, same test shape as row 37 (:63) | test-only | T3. |
| 39 `tests/unit/test_gemini_client_pin.py::SCANNED_ROOTS` #1 | 758 `a58c68df` | (3) roots scanned by the SDK-client ratchet (test-owned scope); compared with itself at :887; see finding W-D | test-only | T5. |
| 40 `tests/unit/test_gemini_client_pin.py::SRC` #1 | 54 `2f1ea760` | (1) path of src/image_correction (exists) read at :686 | test-only | T5. |
| 41 `tests/unit/test_gemini_client_pin.py::_CLIENT_NAMES` #1 | 750 `66e25057` | (3) google.genai client class names of the ratchet; an external SDK vocabulary, not a src value (:826-:848); see finding W-D | test-only | T3. |
| 42 `tests/unit/test_gemini_edit_gate.py::LEGACY_SURFACES` #1 | 81 `df559cf5` | (3) 6 legacy Gemini surfaces, each set on a profile and asserted refused with REASON_PROVIDER_UNSUPPORTED (:100-:114): a positive refusal witness | test-only | T3. |
| 43 `tests/unit/test_gemini_edit_gate.py::STAGE_ATOMS` #1 | 194 `979a9cd1` | (1) stage atoms: imported GEMINI_VLM_STAGES (not copied) plus 4 invalid atoms; oracle derived from EDIT_ADAPTER_ROLES (:205-:207), loud | test-only | T2. |
| 44 `tests/unit/test_gemini_edit_planner.py::CAT` #1 | 69 `bd1b1d77` | (1) RetrievedConcept fixture; read at :142 | test-only | T1. |
| 45 `tests/unit/test_gemini_edit_planner.py::GOLD` #1 | 71 `3e5bfcfe` | (2) expected relations of the planner test (cat wanted, hat excluded); read at :99, :109, :254 | test-only | T3. |
| 46 `tests/unit/test_gemini_edit_planner.py::HAT` #1 | 70 `8d9e8820` | (1) RetrievedConcept fixture; read at :142 | test-only | T1. |
| 47 `tests/unit/test_gemini_editor.py::_REFERENCE_COLORS` #1 | 870 `d80b79b6` | (13) 13 colour names indexed by reference number (:888); the cap 13 is asserted by equality in test_gemini_editor.py:908-:909, so a cap change is loud (IndexError or the equality) | test-only | T1. |
| 48 `tests/unit/test_gemini_flash_lite_planner.py::FakeCandidate.finish_reason` #1 | 136 `be6a0baf` | (1) double attribute finish_reason "STOP" (Gemini wire value) on FakeCandidate; read at :1012 | test-only | T1. |
| 49 `tests/unit/test_gemini_flash_lite_planner.py::_JSON_SCHEMA_FIELDS` #1 | 52 `99e85763` | (17) Google responseJsonSchema field subset (documentation link at :51); the src schema must stay inside it (:659), so a new emitted field fails loud | test-only | T3. |
| 50 `tests/unit/test_gemini_generator.py::VALUE_ROWS` #1 | 148 `2996552e` | (11) 22 field rows (accepted value, refused values) of the Gemini generator settings; every model field must have a row (:181-:183); override test :186-:192, refusal test :195-:208; copies of three src bounds: see finding W-B | test-only | T3. |
| 51 `tests/unit/test_gemini_route_a_stage.py::SELECT_TEXT` #1 | 54 `859180f2` | (4) concept-selection reply JSON double; read at :104, :139, :149, :261, :271 | test-only | T1. |
| 52 `tests/unit/test_gemini_trust_env_blocks.py::CONFIGS` #1 | 48 `47c19303` | (1) ROOT / "configs" (exists); read at :49, :83 | test-only | T5. |
| 53 `tests/unit/test_gemini_trust_env_blocks.py::GENERATOR_OVERLAY` #1 | 49 `9f2fe3a4` | (1) configs/overlays/gemini-generator.example.yaml (exists); read at :83 | test-only | T5. |
| 54 `tests/unit/test_gemini_vlm_ledger.py::ENDS` #1 | 1102 `968e7e6a` | (3) terminal states drawn by the model-based ledger test (:1125); equals src ClaudeCallState terminal set claude_call_ledger.py:78 (by eye); finding W-A | test-only | T3. |
| 55 `tests/unit/test_gemini_vlm_ledger.py::HELD` #1 | 1101 `e07ed9ce` | (1) error-held states of the plain model (:1117); equals _ERROR_HELD_STATES claude_call_ledger.py:77 (by eye); finding W-A | test-only | T3. |
| 56 `tests/unit/test_gemini_vlm_ledger.py::SPEND` #1 | 1100 `79e9d10d` | (3) spend states of the plain model (:1112, :1114); equals _SPEND_STATES claude_call_ledger.py:76 (by eye); finding W-A | test-only | T3. |
| 57 `tests/unit/test_gemini_vlm_ledger.py::operations` #1 | 1122 `4c6969d7` | (4) Hypothesis operation strategy of the ledger property test; read at :1136 | test-only | T2. |
| 58 `tests/unit/test_gemini_vlm_manifest.py::CHOICES` #1 | 397 `de083de1` | (1) choice domain of the manifest property test; oracle table == BASE (:418-:419), loud | test-only | T2. |
| 59 `tests/unit/test_gemini_vlm_manifest.py::STRUCTURAL` #1 | 150 `428a5ceb` | (33) 33 manifest mutations (set_key or drop), each must be refused; read at :201 | test-only | T1. |
| 60 `tests/unit/test_gemini_vlm_provider.py::DUMMY_KEY` #1 | 82 `4ccabca6` | (1) owned dummy credential built from two literals (CLAUDE.md section 6: tests use owned dummies); 11 in-file uses; imported by gemini_edit_rig.py and 6 test_vlm_gaps_1a/1b modules | test-only | T1. |
| 61 `tests/unit/test_gemini_vlm_provider.py::REPLY_CASES` #1 | 1107 `c2502a72` | (9) 9 reply cases (name, response double, error code, imported PlannerAttemptOutcome); loud on a classification change | test-only | T3. |
| 62 `tests/unit/test_gemini_vlm_provider.py::SCHEMA` #1 | 85 `97a4106c` | (9) JSON schema double {pick}; 4 in-file uses; imported by test_cloud_candidate_check.py and test_vlm_gaps_1a_ledger_modes.py | test-only | T1. |
| 63 `tests/unit/test_gemini_vlm_provider.py::SPENT` #1 | 103 `c221e328` | (2) zero readers: the name occurs once in the repository (counted by script: 1 mention, its definition) | test-only | Z1. |
| 64 `tests/unit/test_gemini_vlm_provider.py::TRANSPORT_CASES` #1 | 1042 `f65b12ca` | (14) 14 transport cases (error double, outcome, ledger state, retryable flag); loud on a classification change | test-only | T3. |
| 65 `tests/unit/test_gemini_vlm_settings.py::OTHER_PRICE` #1 | 45 `69ebe43d` | (5) price table of another model (standard and long_prompt rows); 14 in-file uses; src validates it | test-only | T1. |
| 66 `tests/unit/test_gemini_vlm_settings.py::OVERRIDES` #1 | 155 `8e826b33` | (15) 15 non-default overrides (field, override, getter, expected value) asserting each reaches the settings (:351); a configuration witness | test-only | T3. |
| 67 `tests/unit/test_gemini_vlm_settings.py::REFUSALS` #1 | 391 `200b2471` | (69) 69 refusals of invalid or missing values (:653, :684); a refusal witness; copies of src widths: see finding W-B | test-only | T1. |
| 68 `tests/unit/test_gen_wire_residuals.py::FLUX` #1 | 31 `b50ea99d` | (1) backend selector "flux" compared inside the test (:40); 8 in-file uses | test-only | T1. |
| 69 `tests/unit/test_gen_wire_residuals.py::QWEN` #1 | 32 `e35e71bf` | (1) backend selector "qwen" compared inside the test (:50); 6 in-file uses | test-only | T1. |
| 70 `tests/unit/test_generation_acceptance.py::_IDENTITY_CHOICES` #1 | 523 `8c976a4b` | (10) 5 (identity verdict, agreement) pairs drawn by the property test; the oracle derives "complete" from ("match", "consistent") (:607) and asserts verdict.passed is complete (:609); finding W-C | test-only | T2. |
| 71 `tests/unit/test_generation_batch_e1b_pipeline.py::GUIDE` #1 | 63 `d46441b4` | (2) reference role and strength kwargs; read at :181 | test-only | T1. |
| 72 `tests/unit/test_generation_batch_e1b_pipeline.py::IDENTITY_TEXT` #1 | 53 `e8e67463` | (1) English identity text "Nike cap"; 5 in-file uses | test-only | T1. |
| 73 `tests/unit/test_generation_batch_e1b_pipeline.py::NAMED_ITEMS` #1 | 62 `d30dcb8f` | (3) items (kind, text, depends_on) of a named-place prompt; read at :218, :232 | test-only | T1. |
| 74 `tests/unit/test_generation_batch_e1b_pipeline.py::NIKE` #1 | 60 `48bb67e8` | (4) items of an identity prompt (cap, Nike); read at :72 | test-only | T1. |
| 75 `tests/unit/test_generation_batch_e1b_pipeline.py::STREET_ITEMS` #1 | 55 `5224e8f0` | (4) items of a street prompt with a negation; read at :207, :366, :374 | test-only | T1. |
| 76 `tests/unit/test_generation_concept_selection.py::RECORD_KEYS` #1 | 83 `45127e02` | (3) expected record keys compared by equality with the record document (:167): loud | test-only | T3. |
| 77 `tests/unit/test_generation_correction_adapter.py::Job.etag` #1 | 97 `0eb8decb` | (1) dataclass default etag of 64 hex characters, read by src generation_correction.py:343 (job.etag); no in-file use | test-only | T6. |
| 78 `tests/unit/test_generation_correction_adapter.py::UNVERIFIED_LABEL` #1 | 587 `af926ec6` | (1) DeliverableLabel fixture stored in the fake store and compared with outcome.delivered_label (:601); 5 in-file uses | test-only | T3. |
| 79 `tests/unit/test_generation_correction_caps.py::GOOD` #1 | 61 `da5fa03b` | (1) placeholder sha256 ("a" * 64); 12 in-file uses | test-only | T6. |
| 80 `tests/unit/test_generation_correction_caps.py::RESULT` #1 | 62 `19d3ae22` | (1) placeholder result sha256 ("e" * 64); read at :86, :193 | test-only | T6. |
| 81 `tests/unit/test_generation_correction_lifecycle.py::EVENTS` #1 | 39 `4a4dc93a` | (3) lifecycle events domain (shutdown, cancel, crash); parametrize at :178; positive terminal-mapping assertions | test-only | T2. |
| 82 `tests/unit/test_generation_correction_lifecycle.py::MODES` #1 | 41 `8609a2b1` | (2) (correct_when, generation passes) domain; parametrize at :177, :230 | test-only | T2. |
| 83 `tests/unit/test_generation_correction_lifecycle.py::PATHS` #1 | 38 `43a4239c` | (3) start-path domain (auto, manual, timer); parametrize at :179, :232 | test-only | T2. |
| 84 `tests/unit/test_generation_correction_stage.py::CLAIM_BREAKS` #1 | 786 `f7e4fe54` | (7) selector names of one deliberate claim break (test labels, compared at :839 and below); the test derives the expected outcome itself | test-only | T2. |
| 85 `tests/unit/test_generation_correction_stage.py::GOOD` #1 | 761 `da5fa03b` | (1) placeholder sha256 ("a" * 64); 21 in-file uses; test_generation_correction_caps.py mentions the module and the name but has its own GOOD (row 79) | test-only | T6. |
| 86 `tests/unit/test_generation_correction_stage.py::OTHER` #1 | 762 `7642277a` | (1) placeholder sha256 ("b" * 64); 5 in-file uses | test-only | T6. |
| 87 `tests/unit/test_generation_correction_stage.py::VERDICT_BREAKS` #1 | 765 `df6362ed` | (6) selector names of one deliberate verdict break; read at :805; the test derives the expected outcome itself | test-only | T2. |
| 88 `tests/unit/test_generation_count_reading_overlap.py::PROMPTS` #1 | 25 `f51f1ace` | (20) 5 language rows (en, vi, de, zh, ar) of text, noun and spans, kept verbatim; read at :70 | test-only | T4. |
| 89 `tests/unit/test_generation_count_reseed.py::LOCATED` #1 | 494 `8f999a5e` | (4) English text with entity and count spans; read at :539 | test-only | T1. |
| 90 `tests/unit/test_generation_count_reseed.py::RESEED` #1 | 64 `8b53d54e` | (1) profile-shaped count_reseed values merged over RESEED and validated by GenerationPipelineSettings.model_validate (:93-:94); 8 in-file uses; imported by test_generation_reference_send.py | test-only | T1. |
| 91 `tests/unit/test_generation_count_reseed.py::VERIFIER_STATUS_GATE` #1 | 126 `dbb8edca` | (2) GenerationCountGate fixture (verifier_status, vlm, local); read at :137, :503; imported by test_generation_reference_send.py | test-only | T1. |
| 92 `tests/unit/test_generation_degraded.py::SETUP_AND_PRECALL_REASONS` #1 | 318 `0b8a9441` | (1) 21 setup and pre-call fallback reasons; parametrize domain (:360) and property domain (:415) of the fail-closed cap test; the comment (:313-:317) says an unlisted reason is still capped | test-only | T2. |
| 93 `tests/unit/test_generation_deliverable.py::CLAIMS_PASS` #1 | 418 `250a2dc2` | (2) wire record of a claimed pass; demoted by the src chooser; read at :487 | test-only | T1. |
| 94 `tests/unit/test_generation_deliverable.py::CORRECTION_DIGESTS` #1 | 791 `89771e29` | (1) Hypothesis digest strategy; read at :809, :817 | test-only | T2. |
| 95 `tests/unit/test_generation_deliverable.py::DIGESTS` #1 | 790 `1028d4b2` | (1) zero readers: no in-file use outside the statement and no importer | test-only | Z1. |
| 96 `tests/unit/test_generation_deliverable.py::GENERATION_SHA` #1 | 88 `ebfa1321` | (1) placeholder generation sha256 ("a" * 64); 23 in-file uses | test-only | T6. |
| 97 `tests/unit/test_generation_deliverable.py::IDS` #1 | 793 `2028407a` | (1) zero readers: no in-file use outside the statement and no importer | test-only | Z1. |
| 98 `tests/unit/test_generation_deliverable.py::NOT_MET` #1 | 417 `e0edb774` | (2) wire record of a not_met label; read at :450 | test-only | T1. |
| 99 `tests/unit/test_generation_deliverable.py::OTHER_LABELS` #1 | 881 `0f0ad381` | (2) 5 label fixtures keyed by the imported LABEL_* constants; drawn at :926, read at :930-:936; positive property | test-only | T2. |
| 100 `tests/unit/test_generation_deliverable.py::OTHER_SHA` #1 | 89 `0d770a31` | (1) placeholder sha256 ("b" * 64); 11 in-file uses | test-only | T6. |

## Handoff labels

- **Current status:** slice 4D-tests-07 read in full: 100 of 100 rows `test-only` (4 of them zero-reader, Z1), 0 `defect`, 0 pending. Four watch findings (W-A to W-D) and one cleanup finding (Z1) await a PM reading or slice 4E. No source, test or registry change.
- **What was already done:** every statement printed at its manifest line; in-file uses, real importers and repository mentions measured by script; the consumer regions listed under "Not run" opened; the 0-reader scan covered `src`, `tests`, `scripts`, `tools`, `docs`, `configs`; census counted by script.
- **What the next agent must do:** PM: decide whether W-B (one-sided bound probes) and W-A, W-C, W-D flip to `defect` under a strict R-COPY reading; if yes, repair in slice 4E (import the constant, add a row accepted at the bound). Refresh the cap and table witness only after the user unfreezes `tests/support/`. Remove the four dead fixtures (Z1) only as cleanup.
- **What must not be repeated:** the full importer and mention scan (several minutes over the whole repository); the consumer reads of the rows listed; any rerun of the focused sets for this slice (nothing changed).
