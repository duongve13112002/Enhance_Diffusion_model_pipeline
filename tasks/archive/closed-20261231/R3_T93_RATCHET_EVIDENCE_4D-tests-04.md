> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-tests-04 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (measured with `sha256sum` this turn, equals the frozen value). Assigned 100, completed (one class) 100, pending 0. All 100 rows are status `unregistered` (no registry class yet; no `dead` row in this slice, so no dead-key search was owed); ordinal 1 for every key. Keys drop the `tests/` prefix (`unit/` = `tests/unit/`); the digest column is the first 8 hex characters of the manifest digest; "loads" are the lines of AST `Name`/`Attribute` loads of the name in its owner module (first 5). No source, test or registry change.

**PM rulings applied** (texts at the top of the earlier evidence files; R-DOCS2, R-DATA, R-X33 in `..._4C-existing-07.md`): every owner is a test file, so none of the 100 tables is a runtime cap, width, floor or hidden profile default; R-U13X, R-HD97, R-MEAS, R-POLL, R-RETRY, R-TRUNC, R-PATH, R-DENY, R-LANG, R-OVH, R-W9, R-STAT, R-87 and R-X33 change no row. R-576 (no word list in `src/`) concerns `src/` only: the English, Vietnamese, Russian, Arabic, French, German, Thai and CJK tokens of rows 36, 39, 54, 58-61, 89, 98 are test fixtures, read by tests only (0 importers of the 39 owner modules in `src`, `scripts` or `tools`; see Method). R-DATA: `data/` appears only as the string `./data/knowledge.jsonl` inside a refused-block fixture (row 68), never as a write area.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable` (each table is a test fixture, expectation table, hypothesis vocabulary or test-gate vocabulary), so no producer chain or override test is owed.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line and digest below are the manifest's own; the statement at each manifest line was found by AST (100 of 100).
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed (no behaviour to re-verify).
- No `image_correction` import probe, no pytest run, no mutant, no GPU, no network, no provider call.

## Method and measured results (scratch `.tmp/t93-4d04/`, project `.venv` CPython 3.12, stdlib `ast`, `re`, `json` only; deleted at handoff)

- **Line and key check:** a script printed the AST statement at each manifest line: 100 of 100 found (0 `NOT FOUND`); the statement is the named table in every row (row 87 is the dataclass field `answer` of `NegationDouble`).
- **Import check (executable entry points):** 1,919 Python files of `src`, `tests`, `scripts`, `tools` parsed (0 parse failures); for the 39 owner modules, every `from <module> import` / `import <module>` was matched by module stem. Result: 0 importers outside `tests/`. Test-to-test imports of a name of this slice: 9 rows (15, 21, 58, 59, 60, 88, 92, 93, 99), listed in the table.
- **0-reader scan (src, tests, scripts, tools .py via AST; docs `.md`, configs `.yaml/.yml/.json` via word search; 2,317 text files):** 100 names; every name has at least one AST load in its owner module (minimum 1), and every name has at least 2 word hits in its own file (definition plus a use). **0 names with no reader.** Module-level sibling names of these owners were not enumerated (`unmeasured`; the scan covers the 100 manifest names).
- **Cap-like numeric sites inside the 100 statements (AST: keyword or dict key containing max/min/limit/timeout/bytes/size/seconds/floor/divisor/side/margin/tolerance/ceiling/chars/tokens/calls/retries/budget/width/height/length and a numeric constant):** 14 sites in 7 rows (24: 1, 28: 1, 43: 1, 44: 1, 47: 8, 79: 1, 88: 1). All 14 are test-owned fixture or double values; none is a source clamp (class `test-only`). Numbers outside those statements (test bodies) were not scanned (`unmeasured`).
- **Pin-by-copy check (the brief's special question):** every table that restates a runtime value was read at its comparison site. A copy is a finding only where a source change passes silently. Result: 3 findings (F1-F3, all P3, all coverage gaps) and 6 copies that fail loudly or are test-internal (N-list after the table).
- **Sample reads:** `configs/claude-vlm.example.yaml:225-232` (ledger role limits 60/60/60/0), `src/image_correction/claude_schema.py:12-27`, `claude_settings.py:745-747`, `requirement_ledger.py:821-822`, `config.py:460,3103,6856-6857,8346`, `knowledge_text_projection.py:86`; the 6 profile paths of row 27 exist.

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

Check (scratch `gen.py`, deleted): the 100 table rows come from the manifest rows in order (key, line, 8-character digest prefix, prior status), so they equal the manifest by construction; the class and shared-reason tallies below were counted from the generated table with `grep -c`.

| Prior status | Final class | Rows |
| --- | --- | ---: |
| unregistered | test-only | 100 |
| unregistered | configurable, protocol-bound, artifact-bound, safety-bound, defect, pending | 0 |
| dead | dead (confirmed) or site found | 0 (no dead row in this slice) |
| total | | 100 (manifest rows 100) |

Shared-reason tally (counted by script): T1 6, T2 1, T3 75, T4 9, T5 9 = 100.

Unregistered sites (cap-like numbers inside the 100 statements, counted by script): 14 = test-only 14, defect 0, pending 0 (rows 24, 28, 43, 44, 47, 79, 88).

## Shared reasons

- **T1** test-gate vocabulary or path: a name set, class set or repository path read by a ratchet or registry test; runtime code never imports it.
- **T2** labelled test double (a dataclass default of a double that only tests import).
- **T3** fixture or expected value (identifier, digest of repeated characters, dummy key, prompt, reply, profile or request body, mutation table) fed to the code under test; no source value copied unless a row says so.
- **T4** parametrisation or `hypothesis` vocabulary that only the module's own tests read.
- **T5** expectation table compared with real source or settings by equality, or a subset whose removal from source fails loudly; a source change cannot hide behind it (additions may be uncovered, said in the row).

## Rows (one row per occurrence)

| Key and ordinal | Line, digest | Prior | Actual consumer and governing contract | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- | --- |
| 1 unit/test_claude_ledger_recheck.py::UNCOVERED_ITEMS #1 | 64 `b3e63d7d` | unregistered | loads :121,:217 | test-only | T3. Items fed to the ledger recheck replies; no source value copied. |
| 2 unit/test_claude_ledger_window_roles.py::ENABLED_DEFAULT #1 | 41 `c7654188` | unregistered | loads :78 | test-only | T3. Test helper default per role fed to `window_profile`; `:110` asserts the built `ClaudeSettings` carries `(5000, 5)`. Test-owned, not read from a committed profile (`configs/claude-vlm.example.yaml:225-232` holds 60/60/60/0); the docstring at `:416` says 'committed ceilings', a stale word (nit N3) |
| 3 unit/test_claude_ledger_window_roles.py::ROLE_LIMITS #1 | 363 `5d27011f` | unregistered | loads :370,:386,:387,:390,:392 (+1) | test-only | T4. Fixture ceilings (reader 4, verification 3) fed to `window_profile` and compared with the in-test spend counter; hypothesis vocabulary at `:370`. Test-internal, no source copy |
| 4 unit/test_claude_ledger_window_roles.py::SHARED_LIMITS #1 | 411 `ff57f677` | unregistered | loads :418,:475,:495 | test-only | T3. Fixture ceilings fed to the profile builder (`:418`); `:495` asserts the validated sum 5005 equals this table by value (loud on a validator change). Test-owned |
| 5 unit/test_claude_merged_escalation.py::CAT #1 | 73 `97fb272b` | unregistered | loads :567,:640,:668 | test-only | T3. fixture or expected value fed to the code under test |
| 6 unit/test_claude_merged_escalation.py::GOLD #1 | 75 `3e5bfcfe` | unregistered | loads :625,:659 | test-only | T3. fixture or expected value fed to the code under test |
| 7 unit/test_claude_merged_escalation.py::HAT #1 | 74 `b53193f1` | unregistered | loads :567,:640,:668 | test-only | T3. fixture or expected value fed to the code under test |
| 8 unit/test_claude_merged_escalation.py::SCHEMA #1 | 77 `73ecdab2` | unregistered | loads :112 | test-only | T3. fixture or expected value fed to the code under test |
| 9 unit/test_claude_merged_escalation.py::_DROPPED #1 | 578 `ee7efce4` | unregistered | loads :612,:613 | test-only | T5. Six of the 12 keywords of `claude_schema.py:12-27` `_LOCAL_ONLY`, asserted present in the rendered schema and absent from the projection (`:612-613`). A keyword the source stops dropping fails loudly; one added to `_LOCAL_ONLY` is never sampled (coverage gap only) |
| 10 unit/test_claude_reference_verifier.py::CONCEPT_REPLY #1 | 271 `35671dcb` | unregistered | loads :282 | test-only | T3. fixture or expected value fed to the code under test |
| 11 unit/test_claude_reference_verifier.py::REPLY #1 | 77 `64cb3881` | unregistered | loads :110,:222,:420,:515,:519 | test-only | T3. fixture or expected value fed to the code under test |
| 12 unit/test_claude_reference_verifier.py::SCHEMA #1 | 71 `a754e848` | unregistered | loads :130 | test-only | T3. fixture or expected value fed to the code under test |
| 13 unit/test_claude_usd_all_calls.py::HISTORY #1 | 307 `faf573cc` | unregistered | loads :332,:337,:383 | test-only | T3. fixture or expected value fed to the code under test |
| 14 unit/test_claude_usd_all_calls.py::SOURCE_ROOTS #1 | 565 `d2272479` | unregistered | loads :572 | test-only | T1. Directory roots scanned by the all-calls inventory (`:572`). Silent on additions: a new top-level code directory is never scanned (finding F2). Measured: the only other `.py` outside `src`, `scripts`, `tools`, `tests` is `evaluation-data/r3-concept-route-a-set2/check_overlap.py`, 0 matches for `reserve`, `anthropic`, `ClaudeCallLedger` |
| 15 unit/test_claude_usd_budget.py::UNIT_ROW #1 | 67 `28f2a443` | unregistered | loads :99,:806; imported by test_claude_usd_all_calls | test-only | T3. fixture or expected value fed to the code under test |
| 16 unit/test_claude_usd_budget.py::USD_ROWS #1 | 141 `629a0194` | unregistered | loads :173,:176,:178 | test-only | T5. Per-leaf valid/invalid values for the USD profile. `:173` asserts the committed profile's leaf set equals the table keys (loud on a key change). `'x' * 65` copies the width `max_length=64` of `ClaudeUsdBudget.time_zone` (`claude_settings.py:745-747`): raising the width fails loudly (65 accepted), lowering it passes silently (finding F3) |
| 17 unit/test_claude_window_ceiling_raise.py::CHAIN_READ_CHECKS #1 | 538 `48cb707a` | unregistered | loads :557,:572 | test-only | T3. In-test mutation table of the window-chain record; `5001` is the in-file default total 5000 (`:74`) plus one, `5` the floor under the in-file `named_escalation_role_limits` (`:82`). Duplicates inside the test file, not a source copy (nit N4) |
| 18 unit/test_claude_window_ceiling_raise.py::ROLES #1 | 647 `9549fc01` | unregistered | loads :682,:690 | test-only | T3. Role order zipped into `role_limits` (`:682,:690`) and fed to the profile model; whether a role added to the model fails this zip is unmeasured |
| 19 unit/test_claude_window_ceiling_raise.py::ROMAN_L_KEY #1 | 70 `2bc27c57` | unregistered | loads :406 | test-only | T3. `chr(0x217C)` is a look-alike Unicode key proving the window key is matched by exact text; fixture |
| 20 unit/test_claude_window_escalation.py::Role #1 | 51 `c2c5fcb2` | unregistered | loads :118,:131,:784 | test-only | T3. Annotation alias (`:118,:131,:784`): a type-check aid with no runtime check; runtime role strings go to the source as plain strings |
| 21 unit/test_cloud_audit_service.py::EDIT_REPLY #1 | 57 `7a94dbe0` | unregistered | loads :119,:145,:327; imported by test_audit_receipt_binding, test_cloud_audit_features, test_cloud_audit_lifecycle | test-only | T3. fixture or expected value fed to the code under test |
| 22 unit/test_cold_start_harness.py::ALL_FLAGS #1 | 532 `e8eafa9d` | unregistered | loads :563,:572,:1029 | test-only | T3. CLI argv fixture for `cold_start_harness` (every flag; parametrised drop list after the table); values test-owned |
| 23 unit/test_cold_start_harness.py::LISTENER #1 | 229 `701ce2d8` | unregistered | loads :236,:379,:408,:478,:665 (+7) | test-only | T3. Listener tuple with the path string `.secrets/x.api-key`; a fixture string, never opened (no `.secrets` access) |
| 24 unit/test_cold_start_harness.py::MUTATIONS #1 | 818 `2b0ac102` | unregistered | loads :833,:844 | test-only | T3. Mutation table of the harness report fields; the one numeric cap-like site (`total_after`) is a test value |
| 25 unit/test_cold_start_harness.py::OTHER_SHA #1 | 50 `0d770a31` | unregistered | loads :297,:329,:819 | test-only | T3. fixture or expected value fed to the code under test |
| 26 unit/test_cold_start_harness.py::PROBE #1 | 52 `f304e969` | unregistered | loads :238,:381,:393,:394,:396 (+11) | test-only | T3. fixture or expected value fed to the code under test |
| 27 unit/test_cold_start_harness.py::PROFILES #1 | 591 `09a677aa` | unregistered | loads :601,:683 | test-only | T5. Six committed example profile paths; measured: all 6 files exist (`configs/services/*.example.yaml`); a deleted file fails the parametrised test loudly |
| 28 unit/test_cold_start_harness.py::REFUSALS #1 | 291 `1a3ef68f` | unregistered | loads :316 | test-only | T3. Expected failure codes and fake-clock values for the harness doubles; the one numeric cap-like site (`ready_after` 10000.0) is a double-clock value |
| 29 unit/test_cold_start_harness.py::SHA #1 | 49 `faf7dab7` | unregistered | loads :118,:239,:252,:382,:411 (+11) | test-only | T3. fixture or expected value fed to the code under test |
| 30 unit/test_cold_start_probe.py::MUTATIONS #1 | 415 `86aa8dc3` | unregistered | loads :424,:429 | test-only | T3. Probe-field mutation table (parametrised invalid values); test data |
| 31 unit/test_composite_transforms.py::FULL_CANDIDATE #1 | 1025 `1f4c92c0` | unregistered | loads :1057,:1066,:1069,:1131,:1133 | test-only | T3. fixture or expected value fed to the code under test |
| 32 unit/test_composite_transforms.py::RESIZE #1 | 1027 `91422dd6` | unregistered | loads :1069,:1072,:1073,:1074,:1076 (+4) | test-only | T3. fixture or expected value fed to the code under test |
| 33 unit/test_composite_transforms.py::SENT_CANDIDATE #1 | 1026 `dbb2ac2d` | unregistered | loads :1080,:1083,:1085,:1148 | test-only | T3. fixture or expected value fed to the code under test |
| 34 unit/test_concept_authority.py::Form #1 | 306 `bb29d356` | unregistered | loads :313,:341 | test-only | T3. fixture or expected value fed to the code under test |
| 35 unit/test_concept_authority.py::POOL #1 | 421 `37b71dfc` | unregistered | loads :510 | test-only | T3. fixture or expected value fed to the code under test |
| 36 unit/test_concept_authority.py::PROMPTS #1 | 288 `d62ce38c` | unregistered | loads :373,:375,:382,:384,:403 | test-only | T3. Multi-language prompt fixtures (English, Vietnamese), verbatim. R-576 concerns `src/`; 0 importers in `src`, `scripts`, `tools` (measured) |
| 37 unit/test_concept_authority.py::_POLARITY #1 | 154 `04436b5c` | unregistered | loads :169 | test-only | T4. fixture or expected value fed to the code under test |
| 38 unit/test_concept_authority.py::_STATUS #1 | 155 `d0cc70d5` | unregistered | loads :170 | test-only | T4. fixture or expected value fed to the code under test |
| 39 unit/test_concept_cards.py::NAME #1 | 300 `311a845e` | unregistered | loads :307 | test-only | T4. Hypothesis name vocabulary with Vietnamese diacritics; test data, R-576 not applicable (tests) |
| 40 unit/test_concept_cards.py::SHA #1 | 51 `faf7dab7` | unregistered | loads :431,:453 | test-only | T3. fixture or expected value fed to the code under test |
| 41 unit/test_concept_catalog.py::FOLDED #1 | 60 `dcef1b3b` | unregistered | loads :548,:576 | test-only | T3. fixture or expected value fed to the code under test |
| 42 unit/test_concept_catalog.py::SHA #1 | 59 `faf7dab7` | unregistered | loads :129,:146 | test-only | T3. fixture or expected value fed to the code under test |
| 43 unit/test_concept_decision.py::IDENTITY #1 | 508 `112f6708` | unregistered | loads :527,:541,:542,:546,:547 (+3) | test-only | T3. fixture or expected value fed to the code under test |
| 44 unit/test_concept_decision.py::_CHANGES #1 | 521 `c865c972` | unregistered | loads :537 | test-only | T3. `512` and `1024` repeat the in-file `IDENTITY` values (`:508-518`) so a drawn value differs; the cap-like site (`max_length_tokens` up to 32768) is a strategy bound (nit N4) |
| 45 unit/test_concept_decision.py::channel_names #1 | 78 `8960709d` | unregistered | loads :80 | test-only | T4. Free channel labels for the RRF property test; `trigram_folded` is not in `src` (0 matches), so nothing is copied |
| 46 unit/test_concept_pool_config.py::INVALID #1 | 93 `54540e82` | unregistered | loads :214 | test-only | T4. Invalid-value list for the pool config; `MAX_WIRE_TEXT_CHARACTERS + 1` is imported, not copied. Every row is a refusal case |
| 47 unit/test_concept_pool_config.py::OVERRIDES #1 | 79 `efeb47ac` | unregistered | loads :186,:189,:192,:193,:205 | test-only | T3. Non-default override values (8 cap-like numbers) for the pool profile; each is a test-owned profile value reaching validation; no source ceiling is copied (a non-default witness) |
| 48 unit/test_concept_pool_scoring.py::SHA #1 | 46 `4a4525d2` | unregistered | loads :199,:201,:292,:293,:295 (+3) | test-only | T3. fixture or expected value fed to the code under test |
| 49 unit/test_concept_pool_service.py::DIGESTS #1 | 50 `6d43366b` | unregistered | loads :177,:649,:650,:653 | test-only | T3. fixture or expected value fed to the code under test |
| 50 unit/test_concept_pool_service.py::PLAIN_DIGESTS #1 | 51 `71abc2ee` | unregistered | loads :177,:651,:652 | test-only | T3. fixture or expected value fed to the code under test |
| 51 unit/test_concept_qualification.py::GEMINI_FIELDS #1 | 820 `bff4f7d6` | unregistered | loads :843,:907 | test-only | T5. Written-out Gemini window field names; `:906-909` assert two-way set equality with the translator identity, so a dropped or added field fails loudly |
| 52 unit/test_concept_qualification.py::IDENTITY_CASES #1 | 840 `0e6083ac` | unregistered | loads :877 | test-only | T3. fixture or expected value fed to the code under test |
| 53 unit/test_concept_qualification.py::INFERENCE_FIELDS #1 | 819 `1f1cce7b` | unregistered | loads :842 | test-only | T5. Same contract as row 51 (`:906-909`) |
| 54 unit/test_concept_qualification.py::PHRASES #1 | 80 `e1f054d7` | unregistered | loads :116,:249,:491,:520 | test-only | T3. fixture or expected value fed to the code under test |
| 55 unit/test_concept_retrieval_client.py::SHA #1 | 27 `1329207f` | unregistered | loads :268,:298,:333 | test-only | T3. fixture or expected value fed to the code under test |
| 56 unit/test_concept_retrieval_contracts.py::SHA #1 | 26 `faf7dab7` | unregistered | loads :29,:30,:31,:32,:33 (+1) | test-only | T3. fixture or expected value fed to the code under test |
| 57 unit/test_concept_retrieval_service.py::SHA #1 | 49 `f46b8a1f` | unregistered | loads :50,:207 | test-only | T3. fixture or expected value fed to the code under test |
| 58 unit/test_concept_retrieval_stack.py::CONCEPTS #1 | 35 `492ae103` | unregistered | loads :52,:170,:175; imported by test_concept_retrieval_service | test-only | T3. Four-concept catalogue fixture (one CJK name); imported by `test_concept_retrieval_service.py` |
| 59 unit/test_concept_retrieval_stack.py::FOLDED #1 | 66 `811a4594` | unregistered | loads :177; imported by test_concept_pool_service, test_concept_retrieval_service | test-only | T3. Lexical-form block fed to the catalogue config; `exact_folded_unicode_v2` is a member of `LexicalForm` (`knowledge_text_projection.py:86`); a renamed form is refused when fed, loud |
| 60 unit/test_concept_retrieval_stack.py::SCRIPTED_MENTIONS #1 | 42 `ad88a9e1` | unregistered | loads :191; imported by test_concept_retrieval_service | test-only | T3. Scripted mentions per prompt (Latin and Vietnamese text) for the retrieval-stack double; imported by `test_concept_retrieval_service.py`; R-576 not applicable (tests) |
| 61 unit/test_concept_retrieval_stack.py::WORDS #1 | 474 `e0e17b46` | unregistered | loads :482 | test-only | T4. Hypothesis word vocabulary (Latin and CJK) for the stack property test |
| 62 unit/test_concept_selection_prompts.py::relation_values #1 | 324 `5f595b81` | unregistered | loads :336 | test-only | T4. Hypothesis sampler built from `shipped.RELATIONS` (imported, not copied) plus four invalid extras |
| 63 unit/test_concept_wiring_config.py::INVALID_NESTED #1 | 292 `6ad9084e` | unregistered | loads :311 | test-only | T3. Invalid nested values for the wiring config, one refusal case each (parametrised) |
| 64 unit/test_concept_wiring_config.py::INVALID_TOP #1 | 325 `3eff306e` | unregistered | loads :352 | test-only | T3. `66` is `pool.documents` (65) plus one: the cap is profile-derived (`config.py:6856-6857`, not a constant) and `:141` asserts the committed `documents == 65`, so a profile change fails loudly |
| 65 unit/test_concept_wiring_config.py::OVERRIDES #1 | 168 `40c670a7` | unregistered | loads :223,:225,:246,:282,:284 | test-only | T3. Non-default override values per wiring key (9 sites); test-owned profile values |
| 66 unit/test_concept_wiring_config.py::RETIRED_KEYS #1 | 715 `682a681c` | unregistered | loads :726 | test-only | T3. Retired keys with sample values, each refused by name; fixture |
| 67 unit/test_concept_wiring_config.py::STACK_READERS #1 | 180 `f0e0c0a2` | unregistered | loads :231,:234,:246 | test-only | T3. fixture or expected value fed to the code under test |
| 68 unit/test_config.py::REMOVED_RETRIEVAL_BLOCK #1 | 1233 `d9ff1594` | unregistered | loads :1243 | test-only | T3. Legacy `retrieval:` block expected to be refused (`:1243-1250`); fixture |
| 69 unit/test_config.py::_EXTERNAL_SAM3 #1 | 1968 `e340f01a` | unregistered | loads :2036 | test-only | T3. External SAM 3 profile block fixture (deployment mode, endpoint, key-path string `.secrets/sam3-service.api-key`, never opened) |
| 70 unit/test_config.py::_FLUX_POLICY_COUPLING #1 | 2702 `104e461b` | unregistered | loads :2723,:2753 | test-only | T5. Expected error text of `config.py:3103`; a message change fails the `match=` at `:2723,:2753` loudly |
| 71 unit/test_config.py::_REFUSED_WEELLM_REVISIONS #1 | 425 `fe62dd88` | unregistered | loads :444,:471 | test-only | T5. Refused WeeLLM revisions; `f9330d1edf9c` is a prefix of the current pin `WEELLM_REVISION` (`config.py:460`); `:457` asserts the full pin by equality, so a pin move fails loudly first |
| 72 unit/test_config_hidden_defaults.py::CLASSES #1 | 32 `c7333a88` | unregistered | loads :95 | test-only | T1. Registry class vocabulary of `config_default_registry.json` (`:95`); omits `configurable` by design (it lists non-profile defaults only) |
| 73 unit/test_config_hidden_defaults.py::REGISTRY #1 | 30 `1b610217` | unregistered | loads :49 | test-only | T1. Registry fixture path under `tests/fixtures/` |
| 74 unit/test_config_key_effect.py::DECISIONS_ARCHIVE #1 | 30 `4145feb2` | unregistered | loads :122 | test-only | T1. Repository path under the root (`tasks/archive`), read only |
| 75 unit/test_config_key_effect.py::DECISIONS_INDEX #1 | 29 `1d4d65df` | unregistered | loads :122 | test-only | T1. Repository path (`tasks/DECISIONS_INDEX.md`), read only |
| 76 unit/test_config_key_effect.py::FINDINGS_NOTE #1 | 28 `dc61b7fd` | unregistered | loads :706,:738 | test-only | T1. Repository path (`docs/note/R3-config-effect-findings.md`), read only |
| 77 unit/test_config_key_effect.py::GATE_SITE_KINDS #1 | 33 `8c083319` | unregistered | loads :341 | test-only | T5. Scanner site kinds the gate accepts (`:341`); kinds come from `tests/support/config_effect_scan.py:1116`; a renamed kind leaves the 'scan sees no gate read' problem list non-empty, loud |
| 78 unit/test_config_preservation.py::COMPOSITE_COLOR #1 | 52 `eb53b1d1` | unregistered | loads :88 | test-only | T5. Expected composite-colour tag per committed profile; compared with the loaded profile, loud on a change |
| 79 unit/test_config_preservation.py::COMPOSITE_ENTRY #1 | 169 `326f229b` | unregistered | loads :204 | test-only | T3. Profile entry with `max_feather_pixel_passes` 1073741824 (2^30): a test-owned value of a required field `Field(ge=0)` (`config.py:8346`) with no source ceiling; non-default witness |
| 80 unit/test_config_preservation.py::NATIVE_ENTRY #1 | 123 `cb1cfc23` | unregistered | loads :184,:204,:440 | test-only | T3. Native-only profile entry fixture (composite fields `None`) |
| 81 unit/test_contracts.py::SHA #1 | 17 `faf7dab7` | unregistered | loads :25 | test-only | T3. fixture or expected value fed to the code under test |
| 82 unit/test_correction_api.py::CONFIG_SHA256 #1 | 72 `d3526ede` | unregistered | loads :192,:210,:216,:250 | test-only | T3. fixture or expected value fed to the code under test |
| 83 unit/test_correction_gate.py::CONFIG_SHA #1 | 71 `acc6401b` | unregistered | loads :636 | test-only | T3. fixture or expected value fed to the code under test |
| 84 unit/test_correction_http_client.py::ETAG #1 | 43 `8eb35b45` | unregistered | loads :83,:349,:528 | test-only | T3. fixture or expected value fed to the code under test |
| 85 unit/test_correction_http_client.py::PROFILE_SHA #1 | 44 `f3dc9031` | unregistered | loads :109,:122,:239,:286,:325 (+1) | test-only | T3. fixture or expected value fed to the code under test |
| 86 unit/test_correction_negation_judgement.py::LEDGER #1 | 82 `b47b019b` | unregistered | loads :201,:262,:280 | test-only | T3. Mode dicts fed to the negation-judgement config; fixture |
| 87 unit/test_correction_negation_judgement.py::NegationDouble.answer #1 | 94 `6f1cbdd8` | unregistered | loads :127,:490 | test-only | T2. Dataclass field default of the labelled `NegationDouble`; no importer outside tests |
| 88 unit/test_correction_negation_judgement.py::VLM #1 | 81 `01f0306e` | unregistered | loads :203,:211,:259,:280,:304 (+1); imported by test_merged_vlm_references | test-only | T3. `timeout_seconds` 30 is a test-owned config value; imported by `test_merged_vlm_references.py` |
| 89 unit/test_correction_negation_judgement.py::_MULTILINGUAL #1 | 364 `95d638e1` | unregistered | loads :374 | test-only | T3. Multilingual negation fixtures (Vietnamese, Russian, Arabic and others), verbatim, not translated; R-576 not applicable (tests) |
| 90 unit/test_correction_negation_judgement.py::_SHA #1 | 497 `8a017e37` | unregistered | loads :500,:520,:525,:538,:544 (+7) | test-only | T3. fixture or expected value fed to the code under test |
| 91 unit/test_correction_negation_judgement.py::_VERDICT #1 | 511 `4f52cda5` | unregistered | loads :514 | test-only | T4. fixture or expected value fed to the code under test |
| 92 unit/test_correction_pipeline.py::CONFIG_SHA256 #1 | 78 `d3526ede` | unregistered | loads :187; imported by test_reference_downscale | test-only | T3. fixture or expected value fed to the code under test |
| 93 unit/test_correction_pipeline.py::PROMPT #1 | 76 `36d3ca39` | unregistered | loads :77,:88; imported by test_reference_downscale | test-only | T3. fixture or expected value fed to the code under test |
| 94 unit/test_correction_signals.py::DUMMY_KEY #1 | 26 `a94b335d` | unregistered | loads :27,:64 | test-only | T3. Owned dummy key (`test-owned-dummy-key-` + 24 `k`); no real credential |
| 95 unit/test_correction_signals.py::KEY #1 | 27 `9428b2c6` | unregistered | loads :102,:122,:161,:167,:177 (+13) | test-only | T3. fixture or expected value fed to the code under test |
| 96 unit/test_count_agreement_rule.py::_BASES #1 | 19 `ca184106` | unregistered | loads :50 | test-only | T3. Exact copy of `CountBasisName` (`requirement_ledger.py:821`, 7 values), sampled at `:50`; a value added to the Literal is never sampled (finding F1) |
| 97 unit/test_count_agreement_rule.py::_UNITS #1 | 20 `59b7a021` | unregistered | loads :53 | test-only | T3. Exact copy of `CountUnitName` (`requirement_ledger.py:822`, 6 values), sampled at `:53`; same silent-addition gap (finding F1) |
| 98 unit/test_count_agreement_rule.py::_WORDS #1 | 25 `377df35f` | unregistered | loads :148 | test-only | T3. Number-word fixture in several languages; the module comment at `:24` states the source has no such table; test data |
| 99 unit/test_count_attestation.py::PEARS #1 | 432 `8499f3f1` | unregistered | loads :441,:657; imported by test_claude_count_attestation | test-only | T3. fixture or expected value fed to the code under test |
| 100 unit/test_count_attestation.py::PLANS #1 | 438 `eb2840c9` | unregistered | loads :472,:486,:494 | test-only | T3. fixture or expected value fed to the code under test |

## Findings

No row is a manifest `defect`: each table is test-owned, and the three findings below are coverage gaps (the test passes silently on one kind of source change), class P3, rows stay `test-only`. All three are recorded only; no test or source changed.

| ID | File:line | Copies | Silent on source change? | Repair (4E, no config field: a test edit) |
| --- | --- | --- | --- | --- |
| F1 | `unit/test_count_agreement_rule.py:19-20` (rows 96, 97) | the 7 values of `CountBasisName` and the 6 of `CountUnitName` (`requirement_ledger.py:821-822`) | A value added to either Literal is never sampled by the property tests (`:50,:53`): **silent**. A removed value stays fed; `CountReading.basis` and `.unit` are plain `str` (`language_fields.py:78,81`), so whether the outcome changes is `unmeasured` | Build the lists with `typing.get_args(CountBasisName)` and `get_args(CountUnitName)`; the module already imports `RequirementPlannerPayload` from `requirement_ledger`. Refusal test: none needed (the vocabulary comes from the source) |
| F2 | `unit/test_claude_usd_all_calls.py:565` (row 14) | the four code roots `src`, `scripts`, `tools`, `deploy` | A new top-level code directory is never scanned: **silent**. Measured today: `deploy` has 0 `.py` files; the only unscanned non-test `.py` is `evaluation-data/r3-concept-route-a-set2/check_overlap.py`, with 0 matches for `reserve`, `anthropic`, `ClaudeCallLedger`, so no unpriced reserve is hidden now | Assert that every top-level directory holding `.py` files other than `tests` is in `SOURCE_ROOTS` or in a named allowlist with a reason |
| F3 | `unit/test_claude_usd_budget.py:142` (row 16) | the width 64 of `ClaudeUsdBudget.time_zone` (`claude_settings.py:745-747`, `max_length=64`) as `"x" * 65` | Raising the width fails loudly (65 accepted); lowering it (below 65) **passes silently** | Derive the over-width from `ClaudeUsdBudget.model_fields["time_zone"]` metadata (`max_length + 1`) |

**Loud or test-internal copies (not findings):**

| ID | File:line | Copies | Why not silent |
| --- | --- | --- | --- |
| N1 | `unit/test_claude_merged_escalation.py:578` (row 9) | 6 of the 12 `_LOCAL_ONLY` keywords | A keyword the source stops dropping fails `:613`; additions are a coverage gap only |
| N2 | `unit/test_config.py:425` (row 71) | `f9330d1edf9c`, the 12-character prefix of `WEELLM_REVISION` | `:457` asserts the full pin by equality, so a pin move fails first |
| N3 | `unit/test_claude_ledger_window_roles.py:416` (row 2) | docstring says "committed ceilings", but the values 1/1/5/5000 are test-owned (`configs/claude-vlm.example.yaml:225-232` holds 60/60/60/0) | Stale word only; no value is pinned. Nit |
| N4 | `unit/test_claude_window_ceiling_raise.py:538` (row 17), `unit/test_concept_decision.py:521` (row 44) | in-file duplicates (`5001` = default total + 1; `512`, `1024` repeat `IDENTITY`) | Test-internal, not a source copy. Nit: derive from the in-file constant |
| N5 | `unit/test_concept_wiring_config.py:325` (row 64) | `66` = committed `pool.documents` 65 + 1 | `:141` asserts `documents == 65` by equality, so a profile change fails loudly |
| N6 | rows 51, 53, 59, 70, 77, 78 | field-name, form, message, site-kind and tag tables | Two-way set equality, a rejected renamed value, or a `match=` text: loud |

## Class sweep (for each finding, sibling sites with the same owner, by slice ID)

| Finding | Same owner, this slice | Same owner, other slices | Same bug class (one-sided copy of a source vocabulary) |
| --- | --- | --- | --- |
| F1 | `test_count_agreement_rule.py` rows 96, 97 (row 98 is a language fixture, not a source copy) | none seen: rows of `test_count_agreement_rule.py` are all in `4D-tests-04` (96-98); other rows of that file are `unmeasured` (manifest lists only this slice's three keys for it) | `4D-tests-02` C1 and N2 (`AuditReplyCategory`, `PROVIDER_IDS`, `STAGE_*`); other slices `unmeasured` |
| F2 | none (one site) | none | none seen |
| F3 | none in this slice (rows 3-4 widths are test-owned profile values) | none | width-by-copy sites in other slices `unmeasured`; next check: grep `"x" * N` against `max_length` in the owners of each slice |

## Handoff

- **Current status:** slice 4D-tests-04 classified: 100 of 100 rows with one class, 0 pending, 0 dead; census 100 `test-only` (T1 6, T2 1, T3 75, T4 9, T5 9), 0 `defect`, 0 configurable, 0 protocol-bound, 0 artifact-bound, 0 safety-bound (counted by script). 14 cap-like in-statement numbers, all `test-only`. 0 names without a reader; 0 importers outside tests. Three P3 coverage findings F1-F3 (rows 96, 97, 14, 16) and six loud or test-internal copies recorded. Evidence in this file only; no source, test or registry change; scratch `.tmp/t93-4d04/` deleted.
- **What was already done:** every row read at source with its consumer lines (AST loads) and, for value-restating tables, the comparison site and the source constant (`claude_schema.py`, `claude_settings.py`, `requirement_ledger.py`, `config.py`, `knowledge_text_projection.py`, `configs/claude-vlm.example.yaml`); 100 statement-at-line checks, 39-module importer check, 100-name 0-reader scan, 14-site cap-like scan, 6 profile-path existence checks.
- **What the next agent must do:** registry slice: admit the 100 `test-only` keys with reasons T1-T5; 4E: fix F1-F3 and optionally N3, N4 (test edits, no runtime change); readers of other slices: run the same 0-reader and pin-by-copy scan; when `tests/support/` is released run the cap/table witness and the six focused sets.
- **What must not be repeated:** the line check, importer check, reader scan, cap-like scan and the source lookups above (unchanged source); the witness and focused sets stay `not_run` until `tests/support/` is released.
