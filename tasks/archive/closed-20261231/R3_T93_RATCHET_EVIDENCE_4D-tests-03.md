> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-tests-03 (C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (measured with `sha256sum` this turn; matches the frozen value). Assigned 100, completed (one class) 100, pending 0. Every row has prior status `unregistered` (counted by script: 100 of 100; no `dead` row, so no `dead (confirmed)` and no registry entry to confirm); every ordinal is 1. 41 owner files, all under `tests/unit/` (`test_auto_reference_reader_inventory.py` to `test_claude_escalation.py`). Keys carry their repository path; the digest column is the first 8 hex characters of the manifest digest. No source, test or registry change.

**PM rulings applied.** R-576 (decision 576, no word list or per-language rule in `src/`): all 100 rows are in `tests/`; `src` and `scripts` import nothing from `tests` (counted by script: 0 matches of `^(from|import) tests`); the language rows (4, 5, 9, 10, 42-50, 77) are user-language or adversarial fixtures that the tests feed to `src` to prove no word list decides (`test_auto_reference_safety.py:63-67` comment 'Limit L4: no word list decides this'; `test_auto_reference_synthesis.py:905`). R-COPY (job B) is applied here as follows: a copy of a source value is `defect` when the test uses it where a source change stays invisible (a negative or disjointness guard, a bound, a skip predicate) and asserts no equality with the imported source value; a copy used as an oracle or expected value compared with src output or a committed profile fails loudly and stays `test-only`. Under that reading rows 71 and 80 are `defect`; four rows (72, 94, 96, 98) are strict-reading watch rows (W-DOM, below) that the PM may flip. The other rulings (R-U13X, R-PATH, R-DOCS2, R-DATA, R-X33 and the rest) rule on source widths, caps and defaults; no row here is a width, count, floor, timeout or retry in `src/`.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable`, so no producer chain or override test is owed. Two rows (71, 80) are `defect`; each names its wrong result and repair for slice 4E.

**Not run (reason):**
- Cap or table witness: `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line and digest below are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; no source, test or registry changed. The tests named in rows were read, not run.
- Heavy-import probes: none; no process started.
- Light measurements (stdlib `ast`, `re`, `json`; scratch `.tmp/t4d03/`, deleted at handoff): (a) the statement at each manifest line printed and read (100 of 100 are the named assignment); (b) word-boundary reference counts of each name in `src`, `tests`, `scripts`, `tools`, `configs`; (c) for each statement, the share of its string and number constants found in any one `src` module (rows with a share of 0.75 or more were read in full); (d) numeric literals of 16 or more and arithmetic literals per statement; (e) `tests` imports in `src` and `scripts`.

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

| Prior status | Prior class | Final class | Rows |
| --- | --- | --- | ---: |
| unregistered | none | defect | 2 |
| unregistered | none | test-only | 98 |
| total | | | 100 (manifest rows 100) |

Final: test-only 98, defect 2 (rows 71, 80), configurable 0, protocol-bound 0, artifact-bound 0, safety-bound 0, pending 0 (sum 100). Key, line, digest prefix and entry count of the table rows were written from the manifest by script, not retyped; the script asserts 100 rows, prior status `unregistered`, and one annotation per row.

## Shared reasons

| ID | Reason |
| --- | --- |
| Q1 | Test input domain: a Hypothesis strategy, parametrize list or scripted values of a double. The src code under test validates or refuses it; the table asserts no runtime value. `test-only`. |
| Q2 | Fixture value passed to a validating model, builder or double (the test's input, not an assertion of a runtime value). `test-only`. |
| Q3 | Expected value or oracle compared with src output or a committed profile in the same test, so a src or profile change turns the test red. `test-only`. |
| Q4 | User-language or adversarial text fixture (CLAUDE.md section 1, kept verbatim). Input to src that must not be decided by a word list (decision 576); `src` and `scripts` import nothing from `tests` (counted: 0 imports). `test-only`. |
| Q5 | Test-owned scanner vocabulary, path or schema: it reads `src` or the repository and is consumed only by the named test. It decides what a gate sees, not product behaviour. `test-only`. |
| Q6 | Override and invalid-value table of profile settings (non-default and refusal witnesses). Where a source bound is meant it is imported. `test-only`. |

## Findings (slice 4E or a PM decision)

| ID | Finding | Rows | Siblings |
| --- | --- | --- | --- |
| D1 | R-COPY. `tests/unit/test_change_kind_config.py:49` `OFF_UNTIL_MEASURED = {"identity", "age_or_gender", "expression", "viewpoint", "text"}` copies five values of `ChangeKind` (`src/image_correction/change_kinds.py:28-40`, the R-259 list) and is used only in `assert not kinds & OFF_UNTIL_MEASURED` (`:90`) over the committed profiles. The file imports `ChangeKind` (`:22`) but nothing ties the copy to it. Wrong result: if a kind is renamed in the enum, the profiles are renamed with it (the model refuses unknown kinds), the old strings no longer occur, and a profile that enables the renamed kind passes this guard (a kind that must stay off until measured is no longer guarded). Repair: write the set as `{ChangeKind.IDENTITY.value, ...}` or add one assertion in the same test that `OFF_UNTIL_MEASURED <= {kind.value for kind in ChangeKind}`; witness: a profile that enables `age_or_gender` fails the test; refusal: a renamed value fails the subset assertion. P3. | 71 | `4D-tests-01` findings C1 (rows 77, 78) and C3 (rows 1, 39, 71) are the same R-COPY family. `BASE` (row 70) is compared with profile content, so it is loud |
| D2 | `tests/unit/test_claude_arm_config.py:422` `ARM_VALUE_ROWS` probes `arm_id` with `"ab"` and `"a" * 65` (and `"Haiku_Arm"` and others). These copy the width of `CLAUDE_ARM_ID = re.compile(r"[a-z0-9_-]{3,64}")` (`src/image_correction/claude_settings.py:191`, used at `:561` and `:919`) instead of deriving it from the imported pattern. Wrong result: widening the pattern to {3,128} turns the test red (loud), but narrowing it (for example to {3,32}) leaves the test green because 65 and 2 characters are still refused, and no probe in the file accepts a 64-character id (the accepted value is `haiku-other-arm`, 15 characters), so the boundary 64 is pinned nowhere. Repair: import `CLAUDE_ARM_ID` and derive the probes from its bounds, or add accepted probes of 3 and 64 characters and refused ones of 2 and 65 with one assertion that ties them to the pattern. P3. The other long literals of the table (`"0" * 63/64/65`, `"A" * 64`, `"G" * 64`) are sha256 hex widths, protocol-bound. | 80 | Other test files that contain both `arm_id` and a `"x" * 65` probe: 1 (tests/unit/test_claude_arm_ledger.py; `tests/unit/test_claude_arm_ledger.py:409` carries the same `"ab"` and `"a" * 65` probes, same wrong result and repair, in a file outside this slice; the regex alone matches 32 test files, mostly hex widths). Row 88 has `"b" * 64` at `test_claude_config.py:57` (`capability_snapshot_sha256`, a hex width: protocol-bound) |
| W-DOM | Strict-reading watch rows (domain copies, no defect under the rule above): rows 72 (`OPERATIONS`, generation domain of `test_change_kinds.py`), 94, 96, 98 (rank oracles of the escalation merge, `test_claude_escalation.py:2196-2198`, also used as the status domain at `:2318-2320`). Each restates source vocabulary (`audit_plan.py` `RequirementStatus`, the preservation and structure verdicts) without asserting equality with the imported enum. A rename is refused by the validators (loud); a newly added source member is simply never generated (a coverage gap, not a false pass). If the PM reads R-COPY strictly (every copy without an equality assertion is a defect), these four rows become `defect` and row 58 (`ROLE_ROWS`, a copy of `CLAUDE_ROLES`, loud as shown in its row) joins the watch list. Repair if flipped: draw the domain from the imported enum or assert equality once. | 72, 94, 96, 98 | |
| N1 | Numbers, not assumptions: no test of this slice pins a runtime cap by copying it other than D2. Scan (d) listed the numeric literals of 16 or more per statement: rows 21, 53, 91 (sha and revision-length hex), 24 (Unicode), 60 (`max_api_errors: 1000` as input), 80 (D2), 88 (`"b" * 64` is a `capability_snapshot_sha256` hex width; overrides such as 4096 and 3600 are non-default inputs). | | |

## Rows

Prior status is `unregistered` for all rows. "(n)" is the manifest entry count of the occurrence. Reason IDs Q1-Q6 are the shared reasons above; extra text follows the ID.

| Key and ordinal | Line and digest | Consumer and contract | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- |
| 1 `tests/unit/test_auto_reference_reader_inventory.py::THREAD_SEAMS` #1 | 100 `0e443d01` | (4) call names of thread or task spawns searched in `src` by the reader-inventory scan (4 in-file uses) | test-only | Q5. |
| 2 `tests/unit/test_auto_reference_release_gate.py::EVENTS` #1 | 237 `1f4551d4` | (5) scripted fault-event kinds of the lifecycle property test (`:335`, `:348`) | test-only | Q1. |
| 3 `tests/unit/test_auto_reference_release_gate.py::POINTS` #1 | 238 `764fcb9b` | (4) injection points of the same test; own ordering oracle `POINTS.index` (`:255`, `:315`) | test-only | Q1. |
| 4 `tests/unit/test_auto_reference_safety.py::A1_SWEEP_FORMS` #1 | 23 `06dcfb29` | (4) 23 adversarial image-pointer spellings; every one must pass `free_text_is_safe` (`:56-60`), count asserted `:52-53` | test-only | Q4. `src/image_correction/auto_reference_safety.py` holds no word list (docstring lines 28 and 40 only) |
| 5 `tests/unit/test_auto_reference_safety.py::WORDS_ONLY_FORMS` #1 | 48 `e05067a0` | (3) 3 words-only spellings (`:63-67`, comment 'Limit L4: no word list decides this') | test-only | Q4. |
| 6 `tests/unit/test_auto_reference_synthesis.py::BENCH_EDIT` #1 | 130 `913f5682` | (1) plan fixture passed to `_decide` and `canonical_plan_sha256` (`:378`, `:386`) | test-only | Q2. |
| 7 `tests/unit/test_auto_reference_synthesis.py::BUNDLE` #1 | 106 `759f83b2` | (2) `build_bundle(...)` fixture (`:201`, `:228`) | test-only | Q2. |
| 8 `tests/unit/test_auto_reference_synthesis.py::POLICY` #1 | 102 `e19cf00a` | (1) `CorrectionPolicy.model_validate({**approved(), placement_approval: review_required})` (`:197`, `:361`) | test-only | Q2. |
| 9 `tests/unit/test_auto_reference_synthesis.py::_PLAIN_WORDS` #1 | 884 `67e3ed37` | (9) plain-word domain of the property test (`:889`) | test-only | Q1. The property asserts that no word list decides: the reader label controls the outcome (`:905` comment) |
| 10 `tests/unit/test_auto_reference_synthesis.py::_REFERENCE_LIKE_WORDS` #1 | 885 `c41dee8d` | (8) reference-like word domain, includes `二` (`:889`) | test-only | Q4. Same property as row 9 |
| 11 `tests/unit/test_auto_reference_synthesis.py::_SCENARIOS` #1 | 984 `29c86332` | (4) scenario name to builder and expected reason label, read at `:997` | test-only | Q3. |
| 12 `tests/unit/test_auto_reference_use_guard.py::COMPOSITE` #1 | 86 `ba7391e3` | (8) expected dispatch order of the composite flow, compared with the recorded calls (`:180`, `:351`) | test-only | Q3. |
| 13 `tests/unit/test_auto_reference_use_guard.py::ORDINARY` #1 | 85 `b77e9d95` | (7) expected dispatch order of the ordinary flow (`:180`, `:351`) | test-only | Q3. |
| 14 `tests/unit/test_auto_reference_use_guard.py::SELECTORS` #1 | 82 `e54b4073` | (1) selector names of the guard request, parametrized (`:323`, `:406`) | test-only | Q1. |
| 15 `tests/unit/test_auto_reference_use_guard.py::STAGES` #1 | 97 `8bf8b356` | (7) stop name to imported `PipelineStage` member, asserted `:289` | test-only | Q3. Members are imported, not copied |
| 16 `tests/unit/test_auto_references.py::ENTITIES` #1 | 83 `e24910ad` | (4) requirement id to entity map for `plan_double` (`:367`, `:499`) | test-only | Q2. |
| 17 `tests/unit/test_auto_references.py::QUERIES` #1 | 160 `e44153b2` | (4) requirement id to query map (`:177`) | test-only | Q2. |
| 18 `tests/unit/test_automatic_add_config.py::FIELDS` #1 | 27 `32d8b45e` | (1) committed `automatic_add` keys: `set(block) - ADD_PLACEMENT_FIELDS == set(FIELDS)` (`:60`), parametrized `:98` | test-only | Q3. |
| 19 `tests/unit/test_automatic_add_config.py::HAIKU_ENTRY` #1 | 340 `fd66ac75` | (1) Haiku verifier entry (`claude`, `claude-haiku-5-5`, the labelled identity of CLAUDE.md section 10) in duplicate and unknown-key refusals (`:370`, `:373`) | test-only | Q2. |
| 20 `tests/unit/test_automatic_add_receipt.py::MISMATCH` #1 | 20 `c5eb886f` | (1) expected refusal text used as `match=` (`:72`, `:79`); the same text is found by constant scan in `correction_review_operator.py` (line not measured) | test-only | Q3. |
| 21 `tests/unit/test_automatic_add_record.py::CONFIG_SHA` #1 | 53 `6217ecff` | (1) dummy sha256 `"e" * 64` (hex width of a sha256, protocol-bound input) | test-only | Q2. |
| 22 `tests/unit/test_automatic_add_selection.py::LIMITS` #1 | 43 `f27ac8b3` | (4) `AutomaticAddSettings` input with literal limits (`:69`, `:82`); copies profile values as an input, asserts none | test-only | Q2. |
| 23 `tests/unit/test_automatic_coordinator.py::KINDS` #1 | 705 `8a5152b6` | (4) scripted outcome kinds of the doubles in the property test (`:710`) | test-only | Q1. |
| 24 `tests/unit/test_automatic_p3_lifecycle.py::DASHES` #1 | 484 `cd031c4c` | (1) Unicode `Pd` code points from `unicodedata` over the full code space, plus U+2212; derived by the test, not copied | test-only | Q1. |
| 25 `tests/unit/test_automatic_p3_lifecycle.py::FORMAT_CHARACTERS` #1 | 481 `290247ca` | (1) Unicode `Cf` code points from `unicodedata`; derived | test-only | Q1. |
| 26 `tests/unit/test_automatic_p3_lifecycle.py::NON_ASCII_CHARACTERS` #1 | 558 `52c03028` | (1) Hypothesis strategy of non-ASCII characters (`min_codepoint=0x80`, NFKC filter) | test-only | Q1. |
| 27 `tests/unit/test_automatic_p3_lifecycle.py::ORDINARY_ASCII` #1 | 547 `b8147d37` | (2) reviewer and operator identifiers used as inputs | test-only | Q1. |
| 28 `tests/unit/test_automatic_ranking_and_store.py::SETTLING_GATES` #1 | 228 `ad8b083b` | (1) gate names derived from the imported `AUTOMATIC_GATES` (`:337`, `:352`) | test-only | Q3. Import, not a copy |
| 29 `tests/unit/test_b3_best_effort.py::budget_values` #1 | 301 `95a3815e` | (2) Hypothesis budget domain with `nan` and `inf` (mathematical probe) | test-only | Q1. |
| 30 `tests/unit/test_b3_response_boundary.py::TRANSPORT_ROOTS` #1 | 70 `c660abeb` | (3) library logger names (`openai`, `httpx`, `httpcore`) whose level restore is asserted (`:627`, `:679`, `:790`, `:811`) | test-only | Q5. |
| 31 `tests/unit/test_b3_service_resources.py::PRE_B3_WEELLM` #1 | 75 `a98a575c` | (2) pins of the pre-B3 values of committed profiles at 23a8bbd8 (own comment `:71-74`); parametrized `:127`, set equality `:147` | test-only | Q3. |
| 32 `tests/unit/test_b3_tls_qualifier.py::REFUSAL_CAUSES` #1 | 976 `cf095b6d` | (7) expected refusal causes of the TLS qualifier | test-only | Q3. |
| 33 `tests/unit/test_b3_tls_qualifier.py::_MANAGED_ONLY_FIELDS` #1 | 1257 `97d1ddc7` | (3) field names set to `None` to build an external listener from a managed profile (`:1313`) | test-only | Q2. 47 of 50 names also sit in `managed_service_server.py:560-600` (`generation_listener_digest`); a renamed field is refused by validation (reasoned) |
| 34 `tests/unit/test_b3_wire_lifecycle.py::CLOSING_CASES` #1 | 719 `1e773679` | (2) scripted wire endings of the server double | test-only | Q1. |
| 35 `tests/unit/test_b3_wire_lifecycle.py::DRIPS` #1 | 340 `0f8286e7` | (2) slow-drip schedule of the server double (`:367`) | test-only | Q1. |
| 36 `tests/unit/test_b3_wire_lifecycle.py::ESCAPED_BODIES` #1 | 94 `63064393` | (3) escaped-body builders of the SDK key-leak test (`:115`, `:121`) | test-only | Q1. |
| 37 `tests/unit/test_b3_wire_lifecycle.py::PHASES` #1 | 70 `4a3583fc` | (4) httpx timeout extension (`connect`, `write`, `read`, `pool` = 5.0) at `:394`, `:518`, `:557`; the name `PHASES` in `owned_service_events.py:47` is another table | test-only | Q2. |
| 38 `tests/unit/test_b3_wire_ownership.py::ANSWERS` #1 | 106 `d0192f9b` | (8) answers of the raw TLS server double (`:236`, `:241`) | test-only | Q1. |
| 39 `tests/unit/test_b3_wire_ownership.py::POOL_LOGGERS` #1 | 66 `1146d93a` | (1) `httpcore` logger names | test-only | Q5. |
| 40 `tests/unit/test_b3_wire_ownership.py::ROUTES` #1 | 74 `7fbaa3e0` | (1) route labels of the test (`service-info`, `sdk`) | test-only | Q1. |
| 41 `tests/unit/test_b3_wire_ownership.py::SUCCESS_REFUSAL` #1 | 125 `77c01936` | (2) expected refusal per answer, values read from the driver module | test-only | Q3. |
| 42 `tests/unit/test_batch_e1_units.py::BARE` #1 | 567 `e1e88b2a` | (1) Vietnamese label fixture (`bánh bột lọc` family) for the sidecar parse and tag tests (expected values `:600-601`) | test-only | Q4. |
| 43 `tests/unit/test_batch_e1_units.py::BARE_WORD` #1 | 569 `665c8075` | (1) Vietnamese label fixture (`bánh bột lọc` family) for the sidecar parse and tag tests (expected values `:600-601`) | test-only | Q4. |
| 44 `tests/unit/test_batch_e1_units.py::BASE_PROMPT` #1 | 570 `580367e7` | (1) Vietnamese label fixture (`bánh bột lọc` family) for the sidecar parse and tag tests (expected values `:600-601`) | test-only | Q4. |
| 45 `tests/unit/test_batch_e1_units.py::LEAF` #1 | 566 `3a32b105` | (1) Vietnamese label fixture (`bánh bột lọc` family) for the sidecar parse and tag tests (expected values `:600-601`) | test-only | Q4. |
| 46 `tests/unit/test_batch_e1_units.py::LEAF_WORD` #1 | 568 `03307ffe` | (1) Vietnamese label fixture (`bánh bột lọc` family) for the sidecar parse and tag tests (expected values `:600-601`) | test-only | Q4. |
| 47 `tests/unit/test_batch_e1_units.py::TAG_BARE` #1 | 587 `1e0a005c` | (1) Vietnamese label fixture (`bánh bột lọc` family) for the sidecar parse and tag tests (expected values `:600-601`) | test-only | Q4. |
| 48 `tests/unit/test_batch_e1_units.py::TAG_LEAF` #1 | 586 `1f862850` | (1) Vietnamese label fixture (`bánh bột lọc` family) for the sidecar parse and tag tests (expected values `:600-601`) | test-only | Q4. |
| 49 `tests/unit/test_batch_e1_units.py::TAG_WORDS` #1 | 577 `f43d23e4` | (5) Hypothesis domain mixing the Vietnamese words and ASCII words | test-only | Q1. |
| 50 `tests/unit/test_batch_e1b_units.py::NAMES` #1 | 42 `a734ebeb` | (1) proper-name fixture (`Landmark 81`, `Bitexco`) | test-only | Q4. |
| 51 `tests/unit/test_best_effort_edit_config.py::PROFILES` #1 | 26 `25f75e11` | (1) committed profiles that carry a `correction` block (`tracked_configs`, `is_partial_overlay`) | test-only | Q5. Same statement and digest `25f75e11` as row 76 (two files) |
| 52 `tests/unit/test_bound_scope_ratchet.py::EXPLICIT_AT_EVERY_CALL` #1 | 29 `c6069576` | (2) scan table of `src` constructors and the fields every runtime call must pass (`:199-210`): calls non-empty, no `**` expansion, `missing` empty; a renamed field makes `missing` non-empty (loud) | test-only | Q5. `config.py:7507-7508` declare both `CorrectionStoreLimits` fields without a default, while the test docstring still speaks of 'test-only default rows' (wording not investigated) |
| 53 `tests/unit/test_build_concept_cards.py::DESCRIPTOR` #1 | 102 `ff2136f7` | (1) descriptor double (`SimpleNamespace`) used at `:131` | test-only | Q2. |
| 54 `tests/unit/test_build_concept_cards.py::LEDGER_ROWS` #1 | 284 `b95cc7b5` | (10) ledger fixture rows (`:305`, `:611`) | test-only | Q2. |
| 55 `tests/unit/test_call_limit_null.py::CAP_ROWS` #1 | 1025 `5473748b` | (2) converted call-limit rows: asserts `cap.key in CALL_LIMIT_KEYS` and the committed number (`:1075-1081`), a non-default override and the imported `CALL_LIMIT_STORAGE_BOUND` (`:1084-1092`) | test-only | Q6. |
| 56 `tests/unit/test_call_limit_null.py::PRE_UNTRUSTED_STACK_SHA256` #1 | 1552 `75030001` | (1) expected digest pins of the pre-untrusted profile stacks | test-only | Q3. |
| 57 `tests/unit/test_call_limit_null.py::RESOLVED_STACK_SHA256` #1 | 1523 `07ea19c4` | (1) expected digest pins of the resolved profile stacks | test-only | Q3. |
| 58 `tests/unit/test_call_limit_null.py::ROLE_ROWS` #1 | 137 `ffefcaa2` | (4) 4 role names of `ledger.role_limits`, used as the skip predicate at `:177` | test-only | Q1. Copy of `CLAUDE_ROLES` (`claude_settings.py:50`) without an equality assertion; loud on change (`committed == set(LIMIT_ROWS)` at `:161`, and a new role's `0` probe stops being refused), so not a defect |
| 59 `tests/unit/test_call_limit_null.py::STACKS` #1 | 1316 `4f872d24` | (9) builders of the historical stacks (`:1350`, `:1633`) | test-only | Q2. |
| 60 `tests/unit/test_call_limit_null.py::UNLIMITED_LEDGER` #1 | 111 `df25d2b2` | (4) ledger settings with `None` limits and `max_api_errors: 1000` as input (`:485`, `:531`) | test-only | Q2. |
| 61 `tests/unit/test_call_limit_null.py::UNLIMITED_SPELLINGS` #1 | 911 `b513860b` | (6) YAML spellings; each must load as `None` through the src loader (`:919`) | test-only | Q1. |
| 62 `tests/unit/test_call_limit_null.py::_A1_STACK_PINS` #1 | 1548 `67b94bcc` | (1) pins loaded from `tests/fixtures/audit_a1_profile_identity.json`, compared at `:1641` | test-only | Q3. |
| 63 `tests/unit/test_call_limit_null.py::_CAPTURE_LEAF` #1 | 1596 `e948080b` | (6) leaves excluded when replaying historical stack pins (`:1627`) | test-only | Q5. |
| 64 `tests/unit/test_call_limit_null.py::_GRANTED_ROLES` #1 | 1614 `ff954f4d` | (7) roles excluded from the same replay (`:1634`, `:1732`) | test-only | Q5. |
| 65 `tests/unit/test_capacity_one_per_job.py::COORDINATOR_KINDS` #1 | 171 `a3f6eecb` | (25) expected (operation, region, visibility, review) rows, parametrized `:210-214` | test-only | Q3. |
| 66 `tests/unit/test_capacity_one_per_job.py::JOB_KINDS` #1 | 291 `6c12105e` | (1) Hypothesis job-kind inputs (`:305`) | test-only | Q1. |
| 67 `tests/unit/test_capacity_one_per_job.py::OPERATOR_KINDS` #1 | 136 `4834614d` | (3) expected capacity rows, parametrized `:148-152` | test-only | Q3. |
| 68 `tests/unit/test_ceiling_compare_ratchet.py::CLASSES` #1 | 27 `197b2bfe` | (1) class vocabulary of the ceiling-compare review registry (`:94`); a four-class schema of its own, not the six-class `le_cap_inventory.CLASSES` | test-only | Q5. |
| 69 `tests/unit/test_ceiling_compare_ratchet.py::REGISTRY` #1 | 24 `696ffab9` | (1) path of `tests/fixtures/ceiling_compare_registry.json` | test-only | Q5. |
| 70 `tests/unit/test_change_kind_config.py::BASE` #1 | 42 `95f824dd` | (17) expected `change_kind_ceiling` of committed profiles (`:99`, `:135`, `:222-244`), equality with profile content | test-only | Q3. |
| 71 `tests/unit/test_change_kind_config.py::OFF_UNTIL_MEASURED` #1 | 49 `c1013b7b` | (4) five `ChangeKind` values (`change_kinds.py:36-40`, `text` too) copied as strings into the negative assertion `not kinds & OFF_UNTIL_MEASURED` (`:90`); the file imports `ChangeKind` (`:22`) but never relates the copy to it | defect | Finding D1 (R-COPY): a renamed enum value silently disarms the guard; wrong result below |
| 72 `tests/unit/test_change_kinds.py::OPERATIONS` #1 | 398 `d2be38c5` | (6) Hypothesis domain of change operations (7 values plus random text) | test-only | Q1. Strict-reading watch row W-DOM (domain copy; a new src operation would not be generated) |
| 73 `tests/unit/test_ci_stall_diagnostics.py::SPLAT_NAMES` #1 | 265 `eca07515` | (3) names searched in the CI workflow text | test-only | Q5. |
| 74 `tests/unit/test_ci_stall_diagnostics.py::WORKFLOW` #1 | 29 `04b52c9d` | (1) path `.github/workflows/cpu-ci.yml` | test-only | Q5. |
| 75 `tests/unit/test_ci_test_shard.py::SCRIPT` #1 | 14 `6e049796` | (1) path `scripts/ci_test_shard.py` | test-only | Q5. |
| 76 `tests/unit/test_clarification_config.py::PROFILES` #1 | 25 `25f75e11` | (1) committed profiles that carry a `correction` block | test-only | Q5. Same statement and digest as row 51 |
| 77 `tests/unit/test_clarification_contract.py::ENTITY` #1 | 53 `d437490c` | (5) requirement dict with a Vietnamese excerpt (`:139`, `:187`) | test-only | Q2. |
| 78 `tests/unit/test_clarification_flow.py::NONE` #1 | 80 `730b2f2f` | (1) `PlannerClarification` fixture compared with the pipeline output (`:140`, `:144`) | test-only | Q3. |
| 79 `tests/unit/test_clarification_flow.py::USABLE` #1 | 81 `4a8c1bd2` | (1) `PlannerClarification` fixture compared with the pipeline output (`:150`, `:152`) | test-only | Q3. |
| 80 `tests/unit/test_claude_arm_config.py::ARM_VALUE_ROWS` #1 | 422 `39d53f22` | (10) override and invalid probes of the `primary_vlm_arm` keys, parametrized `:471`; the probes `"a" * 65` and `"ab"` copy the width of `CLAUDE_ARM_ID = [a-z0-9_-]{3,64}` (`claude_settings.py:191`) | defect | Finding D2 (copy of a source width, no import); wrong result below |
| 81 `tests/unit/test_claude_arm_config.py::VLM_ROLES` #1 | 192 `4eea0838` | (4) equality with `on.roles` / `off.roles` built by `vlm_arm` (`:203-204`, `:210`) | test-only | Q3. |
| 82 `tests/unit/test_claude_arm_report.py::DEFAULT` #1 | 70 `62576aa1` | (1) `VlmArm(ARM_DEFAULT_ROUTE, ...)` fixture with the imported route | test-only | Q2. |
| 83 `tests/unit/test_claude_arm_report.py::ROLES` #1 | 453 `d386591b` | (7) equality with the report payload roles (`:467`) | test-only | Q3. |
| 84 `tests/unit/test_claude_arm_report.py::RUNTIME_ENTRY_POINTS` #1 | 892 `3af0722e` | (1) entry-point names searched in `scripts/`; the exact runner list is asserted at `:913-923`, so a rename is loud | test-only | Q5. |
| 85 `tests/unit/test_claude_arm_report.py::SCRIPTS` #1 | 891 `aaca81c8` | (1) path `scripts/` | test-only | Q5. |
| 86 `tests/unit/test_claude_client.py::FIELD_REFUSED_TEXT` #1 | 845 `b645e88d` | (6) model response text fixture; compared with `error.refused_content` (`:863-864`); `contract_version` `3` is input | test-only | Q2. |
| 87 `tests/unit/test_claude_client.py::IDENTITY_TEXT_BOUND` #1 | 814 `1b6f9241` | (16) model response text fixture; sha compared at `:834` | test-only | Q2. |
| 88 `tests/unit/test_claude_config.py::OVERRIDES` #1 | 37 `b7b1985b` | (11) override and invalid values of `ClaudeSettings` keys (non-default and refusal witnesses) | test-only | Q6. |
| 89 `tests/unit/test_claude_config.py::ROLE_INFERENCE_ROWS` #1 | 77 `a4a6f413` | (7) override and invalid values of role-inference keys | test-only | Q6. |
| 90 `tests/unit/test_claude_count_attestation.py::JOB_PROMPT` #1 | 88 `0d785ae2` | (1) job prompt fixture, hashed at `:212` | test-only | Q2. |
| 91 `tests/unit/test_claude_count_attestation.py::TAMPERED` #1 | 663 `c2ee9d77` | (6) tamper builders of the count-route readings (`:682`, `:688`) | test-only | Q1. |
| 92 `tests/unit/test_claude_count_route.py::LENIENT` #1 | 99 `2d4eb30f` | (1) qualification thresholds as test input (`:115`); not a src cap | test-only | Q2. |
| 93 `tests/unit/test_claude_escalation.py::EXPECTED_DAY_SHARE` #1 | 482 `cf626ad9` | (1) expected day shares of committed profiles (`:511`, `:531`) | test-only | Q3. |
| 94 `tests/unit/test_claude_escalation.py::PRESERVATION_RANK` #1 | 2197 `08632d6d` | (3) merge oracle rank for preservation statuses; domain of `PRESERVATION` (`:2319`), compared at `:2373` | test-only | Q3. Strict-reading watch row W-DOM |
| 95 `tests/unit/test_claude_escalation.py::REQUEST` #1 | 149 `894c633a` | (1) `httpx2.Request` to `example.invalid` (`:1074`, `:1081`) | test-only | Q2. |
| 96 `tests/unit/test_claude_escalation.py::REQUIREMENT_RANK` #1 | 2196 `664f6a22` | (3) merge oracle rank for requirement statuses (`:2318`, `:2358`) | test-only | Q3. Strict-reading watch row W-DOM |
| 97 `tests/unit/test_claude_escalation.py::ROLES` #1 | 143 `49b68f29` | (2) roles iterated in `escalation.allows(role)` (`:464`, `:473`, `:597`) | test-only | Q3. |
| 98 `tests/unit/test_claude_escalation.py::STRUCTURE_RANK` #1 | 2198 `b761a1f4` | (3) merge oracle rank for structure verdicts (`:2320`, `:2385`) | test-only | Q3. Strict-reading watch row W-DOM |
| 99 `tests/unit/test_claude_escalation.py::SWITCH_ROWS` #1 | 312 `a6741445` | (1) escalation switch leaves, unioned into `ESCALATION_LEAVES` (`:342`), parametrized `:374` | test-only | Q3. |
| 100 `tests/unit/test_claude_escalation.py::VALUE_ROWS` #1 | 286 `aaf009d6` | (1) override and invalid values of escalation keys; `CLAUDE_ESCALATION_STORAGE_BOUND` is imported | test-only | Q6. |

## Class sweep (siblings with the same owner, by slice)

| Defect | Same-owner siblings |
| --- | --- |
| Row 71 (D1, copy of `ChangeKind` values in a negative guard) | `4D-tests-01` rows 1, 39, 71 (R-COPY, C3) and 77, 78 (C1). Other copies of `ChangeKind` strings in `tests/unit/` are `unmeasured` (next check: grep of the five strings against the enum values) |
| Row 80 (D2, copy of the `CLAUDE_ARM_ID` width) | 1 other test files with `arm_id` and a `"x" * 65` probe (list in D2); the `4D-tests-04` to `-17` slices hold the other `tests/unit/` tables (not looked up) |

## Handoff

- **Current status** 100 of 100 rows classified (test-only 98, defect 2: rows 71, 80), 0 pending, 0 dead. Job B rulings R-WAIVE, R-COPY and R-H1 are recorded and applied at the top of `R3_T93_RATCHET_EVIDENCE_4D-tests-01.md` (census there: test-only 93, defect 7).
- **What was already done** Every row read at its manifest line with its consumer (usage lines, imports, oracle or input role); the `src` constants of the likely copies (`change_kinds.py`, `claude_settings.py`, `managed_service_server.py`) read; the torch `fp32_precision` spellings checked in the installed torch source (see the 4D-tests-01 file).
- **What the next agent must do** Registry slice: add the 100 rows with their class (test-only 98, defect 2). 4E (tests only): D1 (row 71) and D2 (row 80). PM: decide whether the W-DOM rows stay `test-only` (R-COPY reading), and whether row 58 joins them.
- **What must not be repeated** The statement dump, the constant-share scan and the import counts (`src` unchanged); the cap or table witness and the focused sets stay `not_run` until `tests/support/` is released.
