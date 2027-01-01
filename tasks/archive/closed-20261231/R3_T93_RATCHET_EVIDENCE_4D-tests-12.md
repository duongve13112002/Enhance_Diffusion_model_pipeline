> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-tests-12 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (first 20 hex measured with `sha256sum` this turn: `5dafc6a0ba68aed5b1dc`, equals the frozen value). Assigned 100, completed (one class) 100, pending 0. All 100 rows are status `unregistered` (measured by script; 0 `dead`, so no dead-key search was owed); ordinal 1 for every key. Keys drop the `tests/` prefix; the digest column is the first 8 hex characters of the manifest digest. No source, test or registry change. The parallel slice 4D-tests-11 is owned by another reader; its file was not touched.

**PM rulings applied** (R-COPY from this brief; the earlier rulings change no row): every owner is a test file, so none of the 100 tables is a runtime cap, width, floor or hidden profile default. R-576 (no word list or per-language rule in `src/`) concerns `src/` only; the multilingual strings (rows 52, 66, 100) are fixtures fed to the code under test. R-COPY: a copy is `defect` only where a source change stays invisible (negative guard, bound, skip predicate without an equality assertion); loud oracles stay `test-only`. Result: 3 defects (rows 63, 66, 98; all P3), 2 unread fixtures (rows 43, 46; N1), 2 gap notes kept `test-only` (G1, G2).

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable` (each table is a fixture, expectation table, override or refusal witness, or a test-gate vocabulary), so no producer chain is owed. Rows 6 and 82 are the test-side non-default and refusal witnesses of profile fields owned by other slices.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line and digest are the manifest's own; the statement at each manifest line was found by AST (100 of 100).
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed.
- Row 66 measurement (`tests/unit/test_planner_required_fit.py -q -rs` through `test_slot.py`, 1 worker): started, no output after about 7 minutes (the limiter queue or a heavy import; cause not measured), stopped with `TaskStop`; `not_run`. How many of its cases skip today is therefore `unmeasured` (next check: rerun when a slot is free). The defect rests on the source of the skip predicate (:84-85), not on that count.
- No other pytest run, no mutant, no GPU, no network, no provider call.

## Method and measured results (scratch `.tmp/t12/`, project `.venv` CPython 3.12, stdlib `ast`, `re`, `json`; deleted at handoff)

- **Line and key check:** an AST scan found the assignment (or subscript store) at each manifest line: 100 of 100.
- **Import check (executable entry points):** 1,919 Python files of `src`, `tests`, `scripts`, `tools` parsed (name-level `ImportFrom` with module stem equal to the owner stem). Importers of a slice name exist for rows 11, 13, 15, 17, 21, 22, 26 (test_placement_na), 28 (test_planner_obs_text_paths), 44 (test_planner_obs_text_paths, test_planner_v7_interactions, test_text_binding), 53 (test_clarification_contract, test_planner_binding_invariants), 95 (test_claude_escalation, test_claude_ledger_recheck, test_generation_enhancement, test_vlm_gaps_1a_enhancement). **All importers are test files; 0 importers outside `tests/`** (the `tools/agent-workflow/tests` imports found import other `test_*` modules, none an owner of this slice). The attribute form `owner.NAME` was searched repo-wide as text: 0 hits for any of the 100 names.
- **0-reader scan (src, tests, scripts, tools .py and `.md/.yaml/.yml/.json/.toml/.txt/.cfg/.ini/.jsonl` of the repo, evidence/review files and the manifest excluded; 4,151 files; whole-word match):** 100 names; 98 have at least one AST `Name` load in their owner. **Two have none: row 43 `GREEN_BOWL_ITEMS` and row 46 `DEPENDENT`** (1 word hit each, the definition; no importer, no attribute form). Other word hits in other files (for example `KINDS`, `SHA`, `MANIFEST`, `TEXT`) are the same common word in unrelated modules; none imports the owner's name, so they were not used as reader proof.
- **Cap-like numeric sites inside the 100 statements** (AST: a keyword, dict key or two-element tuple whose string contains max/min/limit/timeout/bytes/size/seconds/floor/divisor/side/margin/tolerance/ceiling/chars/tokens/calls/retries/budget/width/height/length/pixels/attempts/span/group and a numeric constant; or `len(...)` compared with a number): **22 sites in 7 rows**: row 6 (9 override pairs), row 7 (3 `max_size`), row 69 (1), row 72 (3), row 82 (3: `ram_budget_bytes` 0 and 4.5, `idle_timeout_seconds` 30.0), row 96 (2), row 99 (1: `convrot_groupsize` 4). All are override or refusal witnesses, Hypothesis size bounds or fixture values; none is a source clamp (`test-only` 22, defect 0). The row-98 `64` is not inside its statement (it is in the consumer filters at :29-30) and is recorded under D3.
- **Pin-by-copy check (R-COPY):** tables restating a runtime value were read at their comparison site. Loud oracles: rows 2, 4, 20, 25, 34, 36-37, 39, 45, 68, 78, 79, 83-84, 93, 94 (equality or refusal assertions, read at file:line in the table). Row 35 `60` is the fixture's own `VlmArm.window_ceiling`, never read by the label function (`window_ceiling` occurs only in `vlm_arm.py:65,87,89,90`). Row 99 `4` is the parser minimum (`qwen21_component_mapping.py:148`) used as a valid fixture. Copies whose source change stays invisible: row 98 (`<= 64`, D3), row 66 (skip predicate, D2), row 63 (scan width, D1).
- **Row 63 measurement:** `test_planner_obs_text_paths.py:412` walks `SRC.glob("*.py")` (top level only); `find src/image_correction -mindepth 2 -name '*.py'` = 11 files, all in the one subpackage `test_ui/`; `grep -c "PlannerAttemptEvidence("` over `src/image_correction/test_ui` = 0 today, so the assertion `builders == {...}` (:423) is correct now and blind to a future caller there.
- **Row 66 reading:** `test_planner_required_fit.py:84-85` calls `pytest.skip("V27 token qualification not_run ...")` when `required and min(margins) < 0`; the `required=False` path asserts at :86. Another skip at :89-92 is unconditional (`test_required_mode_token_qualification_is_not_claimed_from_v24`, an honest `not_run` declaration). The prompt content is pinned by equality (`GOLDENS`, :49-64), so only the slot-fit margin is skip-guarded.
- **Row 98 reading:** `config.py:8219` `ordered_service_ids = Field(min_length=1, max_length=64)` and `:8221` `fallback_service_ids = Field(max_length=64)`; the test filters draws to `1 <= len(ids) <= 64` and `<= 64` and draws from 80 ids (`range(80)`). `grep -E "range\((65|66|70|100)\)|\* 65"` over `tests/unit` finds refusals at 65 only for other maps (`test_automatic_add_config.py:563`, `test_edit_batching_config.py:189`, `test_placement_mode_by_route.py:172`); none for these two fields (other spellings `unmeasured`). The key is not in `tests/fixtures/bound_scope_review.json` (grep, 0 hits for `service_ids`). Whether the source cap is itself acceptable under decision 315 belongs to the 4B config rows, not to this test row.

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

Check (`census.py`, scratch, deleted): reads the generated table, counts the Class and Prior columns, and matches each row to the manifest by key, line, 8-character digest prefix and status in order: 0 mismatches of 100.

| Prior status | Final class | Rows |
| --- | --- | ---: |
| unregistered | test-only | 97 |
| unregistered | defect | 3 |
| unregistered | configurable, protocol-bound, artifact-bound, safety-bound, pending | 0 |
| dead | dead (confirmed) or site found | 0 (no dead row in this slice) |
| total | | 100 (manifest rows 100) |

Shared-reason tally (counted by script from the Reason column): T1 5, T3 47, T4 22, T5 19, T7 2, N1 2, D1 1, D2 1, D3 1 = 100.

Unregistered sites (cap-like numbers inside the 100 statements, counted by script): 22 = test-only 22, defect 0, pending 0. 22 + 0 + 0 = 22. The three defect rows contain none of them; their defects are a scan width (row 63), a skip predicate (row 66) and a consumer filter (row 98).

## Shared reasons

- **T1** test-gate scan or discovery: a source scan, config read or script load by a gate-style test; runtime code never imports it.
- **T3** fixture or expected value (identifier, dummy digest, prompt, reply, request or profile body, image, language fixture) fed to the code under test; no source value copied unless a row says so.
- **T4** parametrisation, `hypothesis` vocabulary or bound that only the module's own tests read.
- **T5** expectation table or oracle compared with real source output, settings or a refusal by equality (or a refusal whose removal fails loudly); additions in source may be uncovered, said in the row.
- **T7** non-default override or refusal witness of a profile field (the config audit's override and refusal tests).
- **N1** unread fixture: defined, never loaded, no importer.
- **D1, D2, D3** defects: see the Defects section.

## Rows (one row per occurrence)

| Key and ordinal | Line, digest | Prior | Actual consumer and governing contract | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- | --- |
| 1 unit/test_placement_na.py::MOOD #1 | 75 `b08dc5e8` | unregistered | evidence text fed to `na_judge` (:88,:352,:374,:390,:572,:609) | test-only | T3. The not-applicable evidence string of the judge cases |
| 2 unit/test_placement_na.py::NA_BREAKERS #1 | 1190 `01d29f87` | unregistered | property at :1217-1228 | test-only | T5. Twenty-six scanner entries: each breaker is applied to the verified baseline (`na_judge().verified`, :1221) and must flip it to a refusal (:1226, merged :1228); loud on a loosened condition, a new condition is uncovered |
| 3 unit/test_placement_na.py::NA_POLICY #1 | 72 `d338acf4` | unregistered | policy with `global` exempt, passed as `policy=` (:97,:1289,:1293,:1295) | test-only | T3. Listed-verifier policy fixture; `replace(NA_POLICY, ...)` builds the listing variants |
| 4 unit/test_placement_na.py::NEVER_EXEMPT #1 | 77 `35bad994` | unregistered | `PlacementVerificationPolicy` refusal at :149-154, :1291-1293 | test-only | T5. `negative` and `count` must be refused as not_applicable kinds (`ValueError`, match at :151); a source loosening fails loudly, a third never-exempt kind added in source is uncovered (gap G1) |
| 5 unit/test_placement_na.py::OTHER_KINDS #1 | 78 `962bee28` | unregistered | parametrisation :138 and strategy :1232 | test-only | T4. Kind vocabulary whose judgement must be the same refusal (:144-146) |
| 6 unit/test_placement_profiles.py::SETTING_OVERRIDES #1 | 44 `e90a2507` | unregistered | tests :110-118 and :266-272; example profile `configs/linux-h200.yaml` | test-only | T7. Non-default value of each `placement_planning` key: `!= value` asserted against the committed profile (:112, :271), then the validated settings are read back; 9 test-owned cap-like pairs (fractions 0.01, 0.4, 0.1, 0.5, 0.1 and others), all override witnesses |
| 7 unit/test_placement_replan.py::ROUTE_FIELDS #1 | 403 `ba176a38` | unregistered | Hypothesis property :413-425 | test-only | T4. Malformed-route generator checked against an independent allowlist `valid` (:417-425, exactly three keys, int index >= 1); 3 test-owned `max_size` sites (8, 2, 8) |
| 8 unit/test_placement_replies_bound.py::DIGESTS #1 | 16 `964e9ab4` | unregistered | loads :17,:23,:56,:69,:71,:102 | test-only | T3. Dummy 64-hex digests of the replies |
| 9 unit/test_placement_replies_bound.py::STAGES #1 | 15 `afdd5dfa` | unregistered | default argument :22 | test-only | T3. Default stage list of the reply builder |
| 10 unit/test_placement_verification.py::ALL_KINDS #1 | 394 `41c1350b` | unregistered | draw at :451 | test-only | T4. Kind vocabulary of the generated facts |
| 11 unit/test_placement_verification.py::EDITS #1 | 577 `201d998d` | unregistered | :586 `stored_edits`; imported by test_placement_na | test-only | T3. One stored edit row |
| 12 unit/test_placement_verification.py::EXEMPTABLE_KINDS #1 | 393 `3e5156d6` | unregistered | draw :403; vocabulary of ALL_KINDS :394 | test-only | T4. Kinds a generated policy may list as not_applicable; a source rejection of one fails the draw loudly, a source addition is uncovered (gap G1) |
| 13 unit/test_placement_verification.py::HAIKU #1 | 25 `f4cdf15e` | unregistered | listed verifier identity (:26,:33,:34,:77); imported by test_placement_na | test-only | T3. Verifier identity fixture (`claude`, `claude-haiku-5-5`), the policy member and report verifier |
| 14 unit/test_placement_verification.py::IDENTITIES #1 | 388 `296f949e` | unregistered | draws :400,:401,:418 | test-only | T4. Identity vocabulary of the property |
| 15 unit/test_placement_verification.py::KINDS #1 | 578 `28fe2855` | unregistered | :587,:656; imported by test_placement_na | test-only | T3. Stored ledger kinds of the binding fixture |
| 16 unit/test_placement_verification.py::KINDS_OF_REQUIREMENT #1 | 708 `5171cc55` | unregistered | parametrisation :720; draw :884 | test-only | T4. Eight requirement kinds, each expected to reach the judge as its own stored kind |
| 17 unit/test_placement_verification.py::PLACER #1 | 24 `38165446` | unregistered | planner identity (:32,:61,:76,:96,:112,:124); imported by test_placement_na | test-only | T3. Placer identity fixture; `record["placers"] == [list(PLACER)]` at :76 |
| 18 unit/test_placement_verification.py::PLAN_STATUS_DRAWS #1 | 869 `f41d1db2` | unregistered | draw :885; invariant :914 | test-only | T4. Status vocabulary; `PLAN_STATUS_DRAWS[:4]` at :914 is the set a verified plan may carry, asserted inside the property: loud if the judge verifies another status |
| 19 unit/test_placement_verification.py::POLICY #1 | 26 `fa0fcf4c` | unregistered | policy fixture :60 | test-only | T3. Independent policy listing the Haiku verifier |
| 20 unit/test_placement_verification.py::REFUSALS #1 | 82 `3645dfa3` | unregistered | parametrised test :245-251 | test-only | T5. Sixty-six scanner entries: name -> (changes, closed reason); `judgement.reasons == (reason,)` and the reason is in `PLACEMENT_VERIFICATION_REASONS`; loud both ways for the listed conditions |
| 21 unit/test_placement_verification.py::REQUIREMENTS #1 | 572 `e63abbfb` | unregistered | :585,:625,:638,:660; imported by test_placement_na | test-only | T3. Stored requirement rows (id, status, kind) |
| 22 unit/test_placement_verification.py::SHA #1 | 23 `4a4525d2` | unregistered | loads :38,:48,:78,:432,:440,:542; imported by test_placement_na | test-only | T3. Dummy candidate digest (`"c" * 64`) |
| 23 unit/test_placement_verification.py::STATUSES #1 | 391 `fe29e93e` | unregistered | draw :441 | test-only | T4. Status strings incl. the case variant `Satisfied` |
| 24 unit/test_placement_verification.py::UNVERIFIED #1 | 27 `e3e77344` | unregistered | refusal case :85 | test-only | T3. Unverified-policy fixture of the `policy_unverified` refusal |
| 25 unit/test_placement_verification.py::VARIANTS #1 | 314 `a0a3ce15` | unregistered | parametrised test :336-340 | test-only | T5. Case, width and spacing variants of the placer id: each must stay `REASON_NOT_INDEPENDENT` (equality on `reasons`); loud |
| 26 unit/test_placement_verification_coordinator.py::LISTED #1 | 49 `aca95ea9` | unregistered | :223,:391; imported by test_placement_na | test-only | T3. Listed policy fixture of the coordinator suite |
| 27 unit/test_placement_verification_coordinator.py::VERIFIER #1 | 48 `d299335e` | unregistered | :49,:299,:355 | test-only | T3. Verifier identity of the visual report; `bound["verifier"] == list(VERIFIER)` at :299 |
| 28 unit/test_planner_attempt_detail.py::FIXTURES #1 | 67 `a80659da` | unregistered | reads :536,:549; imported by test_planner_obs_text_paths | test-only | T3. Path of `tests/fixtures/planner_obs` (`pre_detail_attempts.json`) |
| 29 unit/test_planner_attempt_detail.py::KINDS #1 | 725 `997d6ab7` | unregistered | draw :730 | test-only | T4. Kind vocabulary of the detail property |
| 30 unit/test_planner_attempt_detail.py::WORDS #1 | 714 `7dcc5524` | unregistered | draw :730 | test-only | T4. Excerpt vocabulary of the detail property |
| 31 unit/test_planner_attempt_detail_merged.py::CAT_CONFLICT #1 | 68 `131dcfe5` | unregistered | argument :77 | test-only | T3. Two conflicting cat items of the merged-detail case |
| 32 unit/test_planner_attribution_deciding.py::_non_atomic['non_visual'] #1 | 58 `8ec8eed8` | unregistered | subscript store :58; `CATCH_ALL = json.dumps(_non_atomic)` :59 | test-only | T3. Non-visual segment of the catch-all reply body |
| 33 unit/test_planner_attribution_precedence.py::_SCOPES #1 | 306 `bf003c78` | unregistered | parametrisation :313; kwargs :318 | test-only | T4. Attempt-field variants per scope (local, claude, escalation) fed to `attempt()` |
| 34 unit/test_planner_attribution_provider_labels.py::DISPLAY_LABEL #1 | 59 `94b42228` | unregistered | :154 | test-only | T5. Expected display label per provider id compared with the real `provider_label` by equality; loud |
| 35 unit/test_planner_attribution_provider_labels.py::HAIKU_ARM #1 | 674 `fc47a1bd` | unregistered | argument of `row_arm_label` (:693-712) | test-only | T3. Arm fixture; its call window `60` is the fixture's own field: `window_ceiling` is read only inside `vlm_arm.py:65-90` (grep, no other reader), so the label function never uses it and nothing here pins a runtime cap |
| 36 unit/test_planner_attribution_provider_labels.py::NOT_PROVIDER_IDS #1 | 58 `d43fe2ac` | unregistered | parametrisation :167-183; strategy :243,:619 | test-only | T5. Values that are not provider ids; each must read `unclassified` (equality :172-183); loud |
| 37 unit/test_planner_attribution_provider_labels.py::UNCLASSIFIED #1 | 55 `1a89cd5a` | unregistered | :156,:172-183 | test-only | T5. Label constant compared with `PLANNER_PROVIDER_LABELS` (:156) and with the real label; loud |
| 38 unit/test_planner_attribution_provider_labels.py::_OLD_DIAGNOSTIC_ROWS #1 | 546 `d5447bf8` | unregistered | merged into `_OLD_TABLE` :562; used at :384,:452 | test-only | T5. Frozen pre-change reasons used as the oracle of the old scope function (:407); loud on a reason moved |
| 39 unit/test_planner_attribution_provider_labels.py::_OLD_SCOPE_ROWS #1 | 503 `d5117cb5` | unregistered | :565-568 | test-only | T5. Equality `generated == _OLD_SCOPE_ROWS` of the real `LEDGER_CAUSE_TABLE` rows; loud both ways |
| 40 unit/test_planner_attribution_standing.py::LOCAL_FAILURES #1 | 199 `2543e890` | unregistered | parametrisation :232-245 | test-only | T5. Expected code per local failure outcome compared with the real attribution (merged route reads like the standalone one); loud |
| 41 unit/test_planner_attribution_standing.py::LOCAL_ID #1 | 53 `f45ac9c7` | unregistered | loads :102,:145,:190,:246,:298,:356 | test-only | T3. Local provider id fixture |
| 42 unit/test_planner_binding_invariants.py::CUP_ENTITIES #1 | 55 `6838b748` | unregistered | list :299 | test-only | T3. Base entity items of the binding property |
| 43 unit/test_planner_binding_invariants.py::GREEN_BOWL_ITEMS #1 | 49 `fb0d9c9b` | unregistered | no load in the owner or elsewhere | test-only | N1. Unread fixture: defined at :49, never loaded in the owner, no importer, 1 word hit repo-wide (the definition) |
| 44 unit/test_planner_binding_invariants.py::PROVIDERS #1 | 127 `5e5344d3` | unregistered | :155,:169,:179,:186; imported by test_planner_obs_text_paths, test_planner_v7_interactions, test_text_binding | test-only | T3. Provider factory table (claude, qwen) of the scripted binding repair |
| 45 unit/test_planner_binding_live_fix.py::BINDING_SIBLINGS #1 | 37 `e8bd089e` | unregistered | parametrisation :169-178; also :281 | test-only | T5. (failure, prevented): schema acceptance `is not prevented` and the validator error type `planner_binding_{failure}` by equality (:175-178); loud both ways |
| 46 unit/test_planner_binding_repair.py::DEPENDENT #1 | 50 `e0293d7c` | unregistered | no load in the owner or elsewhere | test-only | N1. Unread fixture: defined at :50, never loaded, no importer, 1 word hit repo-wide |
| 47 unit/test_planner_binding_repair.py::KINDS #1 | 49 `7dca3640` | unregistered | draw :199 | test-only | T4. Kind vocabulary of the repair property |
| 48 unit/test_planner_contract_v3.py::CHALKBOARD_ITEMS #1 | 82 `a3bc0c37` | unregistered | parametrisation :224 | test-only | T3. Item list of the chalkboard prompt |
| 49 unit/test_planner_contract_v3.py::DROPPED_VASE #1 | 787 `9a037f2e` | unregistered | :787,:875,:881,:884 | test-only | T3. Vase list with `three` and `red` removed (repair case) |
| 50 unit/test_planner_contract_v3.py::GLOBAL_VASE #1 | 771 `2413c2e2` | unregistered | :811,:846,:862,:863,:935 | test-only | T3. Global-only reply fixture |
| 51 unit/test_planner_contract_v3.py::PARTIAL_VASE #1 | 775 `19415357` | unregistered | :884,:897,:907,:912 | test-only | T3. Partial reply fixture (`complete=False`) |
| 52 unit/test_planner_contract_v3.py::UNICODE_CONTROLS #1 | 471 `f24fc308` | unregistered | :538 control `is_trusted(build(text, UNICODE_CONTROLS[text]))` | test-only | T3. Twenty-six scanner entries: prompt -> located items in mixed scripts, the positive control of the Unicode property (:534-538); fixture text, no source list (R-576) |
| 53 unit/test_planner_contract_v3.py::VASE_ITEMS #1 | 69 `3aadb9b5` | unregistered | loads :224,:693,:705,:719,:787,:846; imported by test_clarification_contract, test_planner_binding_invariants | test-only | T3. Vase item list |
| 54 unit/test_planner_effort_ab.py::SCRIPT #1 | 21 `196e68ba` | unregistered | :26 `spec_from_file_location` | test-only | T1. Path of `scripts/planner_effort_ab.py`, loaded and run by the test; runtime code never imports the test |
| 55 unit/test_planner_failure_capture.py::BLANK #1 | 74 `6e6844f4` | unregistered | loads :416,:418,:428,:452,:453,:623 | test-only | T3. Blank-excerpt reply body |
| 56 unit/test_planner_failure_capture.py::FLAGGED #1 | 66 `bb50d014` | unregistered | loads :95,:207,:211,:223,:323,:338 | test-only | T3. Flagged reply body with a secret excerpt (not logged) |
| 57 unit/test_planner_flag_replay.py::FIXTURE #1 | 25 `abcca67f` | unregistered | :32 `load_saved_reply(FIXTURE.read_bytes())` | test-only | T3. Path of `tests/fixtures/planner_flag/edit8_reply.json` |
| 58 unit/test_planner_obs_text_paths.py::ABSENT #1 | 69 `808e67b8` | unregistered | :230,:437 | test-only | T3. Absent-edge item |
| 59 unit/test_planner_obs_text_paths.py::EXCERPTS #1 | 432 `c8716ef1` | unregistered | draw :449 | test-only | T4. Excerpt vocabulary of the repeated-text property |
| 60 unit/test_planner_obs_text_paths.py::KINDS #1 | 433 `a10ec00a` | unregistered | draw :449,:457 | test-only | T4. Kind plus edge-shape vocabulary |
| 61 unit/test_planner_obs_text_paths.py::MERGED_TWICE #1 | 362 `6b180ea4` | unregistered | :370 | test-only | T3. Prompt with a twice-occurring text |
| 62 unit/test_planner_obs_text_paths.py::REMOVE_TWICE #1 | 74 `0b630c00` | unregistered | :230 | test-only | T3. Prompt with a text occurring twice |
| 63 unit/test_planner_obs_text_paths.py::SRC #1 | 75 `2f1ea760` | unregistered | scan :410-426: `SRC.glob("*.py")` (:412), exact-set assertion :423 | defect | D1. The test asserts the exact set of modules that call `PlannerAttemptEvidence(` but walks only the top level of `src/image_correction`; the subpackage `test_ui/` (11 files) is invisible (measured 0 hits there today) |
| 64 unit/test_planner_obs_text_paths.py::TEXT #1 | 68 `b20439ac` | unregistered | loads :136,:148,:161,:179,:188,:203 | test-only | T3. Text-edge item |
| 65 unit/test_planner_payload_builder.py::PROMPT #1 | 31 `2a2effe1` | unregistered | loads :34,:50,:58,:64,:91,:93 | test-only | T3. Prompt fixture |
| 66 unit/test_planner_required_fit.py::PROBES #1 | 32 `e4b471a8` | unregistered | margins :76-86; skip :84-85 | defect | D2. Probe prompts of the byte-bound check: for `required` profiles the test calls `pytest.skip` when the margin is negative (:84-85), so a profile or prompt change that exhausts the slot is a skip, not a failure |
| 67 unit/test_planner_schema_codes.py::ITEM #1 | 35 `fada6466` | unregistered | loads :42,:76,:83,:97,:111,:118 | test-only | T3. Valid item fixture |
| 68 unit/test_planner_schema_codes.py::ROWS #1 | 51 `7f1ee1c3` | unregistered | test :252-265; completeness :268-275, :344-350 | test-only | T5. Fifty-three scanner entries: (error type, location, code) must be among the real `planner_error_details` and the classifier must agree; the declared codes and every payload validator type are tied to the rows by subset or set equality (:343-350); loud on a new validator |
| 69 unit/test_planner_schema_codes.py::_CLARIFICATION #1 | 416 `4af73da3` | unregistered | strategy :426 | test-only | T4. Clarification dictionary vocabulary; 1 test-owned `max_size` (3) |
| 70 unit/test_planner_schema_codes.py::_FIELDS #1 | 371 `d5cc88ed` | unregistered | strategy :377 | test-only | T4. Top-level field vocabulary |
| 71 unit/test_planner_schema_codes.py::_ITEM_FIELDS #1 | 400 `bd454da9` | unregistered | strategy :414 | test-only | T4. Item field vocabulary |
| 72 unit/test_planner_schema_codes.py::_NESTED #1 | 421 `804fdb58` | unregistered | test :434 | test-only | T4. Nested payload strategy; 3 test-owned `max_size` sites (3) |
| 73 unit/test_planner_wire_v9.py::PRIVATE #1 | 77 `68e50482` | unregistered | loads :655,:662,:672 | test-only | T3. Sentinel asserted absent from every problem text |
| 74 unit/test_planner_wire_v9.py::PROMPT #1 | 75 `c8f3b0a1` | unregistered | loads :153,:359 | test-only | T3. Prompt fixture |
| 75 unit/test_planner_wire_v9.py::TAGS #1 | 523 `8506e361` | unregistered | draw :570 | test-only | T4. Language tag vocabulary |
| 76 unit/test_planner_wire_v9.py::WORDS #1 | 522 `adff31ee` | unregistered | strategy :534 | test-only | T4. Word vocabulary |
| 77 unit/test_planner_wire_v9.py::_DEPENDENT_KIND_VALUES #1 | 574 `9aa52280` | unregistered | loads :588,:606,:626 | test-only | T5. Dependent kinds read from the wire schema itself (`_RAW_BRANCHES[1]["properties"]["kind"]["enum"]`): a derived oracle, not a copy |
| 78 unit/test_planner_wire_v9.py::_ITEM_REQUIRED #1 | 575 `d5120f3e` | unregistered | :605-608 | test-only | T5. Required item keys; `wire_valid(mutated, schema) is (name not in required)` by equality; loud both ways |
| 79 unit/test_planner_wire_v9.py::_KNOWN #1 | 81 `ee60b76f` | unregistered | :107 | test-only | T5. Closed JSON-schema keyword set of the test validator; `set(schema) <= _KNOWN` fails loudly on a new keyword |
| 80 unit/test_polarity_authority.py::NON_REMOVAL #1 | 36 `381d8b9d` | unregistered | :61,:71 | test-only | T3. Authority decision fixture |
| 81 unit/test_pool_member_resources.py::MEMBER_CASES #1 | 98 `cadb6769` | unregistered | decorator :110,:134,:158 | test-only | T3. Parametrisation mark over the two members |
| 82 unit/test_pool_member_resources.py::REFUSED_RESOURCE_CHANGES #1 | 213 `0a245043` | unregistered | parametrised test :236-252 | test-only | T7. Thirty-two scanner entries: each one-key change of a valid committed member block must raise `ValueError` (no `match`; the block is valid except the one key); 3 test-owned cap-like sites (`ram_budget_bytes` 0 and 4.5, `idle_timeout_seconds` 30.0) are refusal witnesses |
| 83 unit/test_pool_member_resources.py::RERANK #1 | 96 `7b888b99` | unregistered | asserted :116-123 against the committed example profile | test-only | T5. Expected budgets of the reranker member (3 GiB VRAM, 6 GiB RAM) compared by equality with the validated resources; loud when the example profile changes |
| 84 unit/test_pool_member_resources.py::RESTORE #1 | 97 `8c261fab` | unregistered | asserted :116-123 | test-only | T5. Expected budgets of the restorer member (2 GiB, 4 GiB) compared by equality; loud |
| 85 unit/test_precision_owner_tree.py::_RUNNERS #1 | 137 `088b9a09` | unregistered | parametrisation :143-169 | test-only | T3. Runner and error type of the flux and editor smoke entries |
| 86 unit/test_preservation_label_kit.py::SCRIPT #1 | 44 `f733fe16` | unregistered | :673 `spec_from_file_location` | test-only | T1. Path of `scripts/preservation_label_round.py`, executed by `_cli` |
| 87 unit/test_preservation_metric.py::MANIFEST #1 | 34 `9518da0c` | unregistered | :115,:306,:334 | test-only | T3. Dummy calibration manifest digest |
| 88 unit/test_preservation_verifier_integration.py::MANIFEST #1 | 31 `113ca4f1` | unregistered | :103,:219,:233 | test-only | T3. Dummy calibration manifest digest |
| 89 unit/test_preservation_verifier_integration.py::Mode #1 | 32 `dfff841e` | unregistered | annotations :98,:110 | test-only | T3. Test-local type alias of the metric modes |
| 90 unit/test_process_origin.py::SCRIPTS #1 | 28 `a7645db7` | unregistered | :118-119 `SCRIPTS.rglob("*.py")` | test-only | T1. Operator-script root of the launcher sweep; full-width scan (`rglob`) |
| 91 unit/test_profile_json_roundtrip.py::STANDALONE_KINDS #1 | 70 `c724207c` | unregistered | parametrisation :77,:98,:110 | test-only | T4. One path per committed standalone kind from `BY_KIND`; `null` and `correction` are excluded from the Python-dump variant and stay covered by the all-profiles JSON test (:53-54) and `SERVICE_PROFILE_KINDS <= BY_KIND` (:49-50); the exclusion set is not asserted (gap G2) |
| 92 unit/test_profile_reader_strictness.py::DEV_TEXT #1 | 32 `784a875e` | unregistered | loads :74,:83,:88,:94,:96 | test-only | T1. Text of the tracked `configs/dev.yaml`, edited in memory by `with_limit` |
| 93 unit/test_profile_reader_strictness.py::NON_PROFILE_SAFE_LOADS #1 | 211 `8b261302` | unregistered | :241 | test-only | T5. `safe_load_files() == set(NON_PROFILE_SAFE_LOADS)`: equality; loud both ways |
| 94 unit/test_prompt_enhancement_modes.py::DRIFT_CASES #1 | 469 `81f694be` | unregistered | parametrised test :504-515 | test-only | T5. Twenty-four scanner entries: drift case -> expected closed fallback reason, compared by equality with the lineage; loud |
| 95 unit/test_prompt_enhancement_modes.py::FOX_ITEMS #1 | 55 `de4251b7` | unregistered | loads :133,:370,:403,:421,:443,:497; importers test_claude_escalation, test_claude_ledger_recheck, test_generation_enhancement, test_vlm_gaps_1a_enhancement | test-only | T3. Fox ledger items |
| 96 unit/test_prompt_enhancement_modes.py::WORDS #1 | 747 `396e18ab` | unregistered | strategy :750 | test-only | T4. Word strategy; test-owned `min_size` 1 and `max_size` 6 |
| 97 unit/test_prompt_value_registry.py::REGISTRY #1 | 13 `c5004fce` | unregistered | :27-30 | test-only | T1. Text of `prompts/README.md`; the registry rows are looked up by revision |
| 98 unit/test_quantity_caps_messages.py::_ROUTE_IDS #1 | 25 `eb9986b4` | unregistered | strategy :25; filters :29-30 | defect | D3. Route-id generator whose consumer restricts draws to `len(ids) <= 64`; 64 copies the source cap `max_length=64` on `ordered_service_ids` and `fallback_service_ids` (`config.py:8219,8221`), which no test in `tests/unit` refuses at 65 (grep): a raise or removal of the source cap stays invisible here |
| 99 unit/test_qwen21_component_mapping.py::_MARKER #1 | 14 `07221fad` | unregistered | :95-96 fed to the real marker parser | test-only | T3. Marker fixture; `convrot_groupsize` 4 is the smallest size the parser accepts (`qwen21_component_mapping.py:148` refuses `< 4`) |
| 100 unit/test_qwen21_editor.py::_PARITY_PROMPTS #1 | 988 `8638f0b8` | unregistered | loop :1026-1028 | test-only | T3. Prompts for the tokenizer parity check |

## Defects (recorded only; no source, test or registry change)

All three are P3 test-coverage gaps; none is a wrong runtime result today. Each needs a task template before any repair.

| ID | Rows | Wrong result | Repair |
| --- | --- | --- | --- |
| D1 | 63 | `test_only_the_known_modules_build_planner_attempts` (`test_planner_obs_text_paths.py:410-426`) scans `SRC.glob("*.py")`. A new `PlannerAttemptEvidence(...)` caller inside `test_ui/` (or a later subpackage) is not seen and the exact-set assertion (:423) still passes. Measured: 11 `.py` files below the top level, 0 hits there today. | `SRC.rglob("*.py")` with the relative path in the recorded set (as rows 30 and 34 of slice 4D-tests-10 do). |
| D2 | 66 | `test_current_off_prompt_byte_bound_in_each_configured_slot` (`test_planner_required_fit.py:76-86`) skips a `required` profile whenever its margin is negative (:84-85). A profile edit (context size, parallel slots, output tokens) or a prompt change that no longer fits the slot becomes a skip, not a failure; the goldens (:49-64) pin only prompt bytes. How many cases skip today is `unmeasured` (not_run above). | Replace the conditional skip with an assertion of the recorded margin (or a strict `xfail` carrying today's measured margin), keeping the unconditional not-claimed skip at :89-92. |
| D3 | 98 | `test_quantity_caps_messages.py:25-30` copies the route-chain cap 64 into the generator (`len(ids) <= 64`); the source cap (`config.py:8219,8221`, `max_length=64`) has no refusal test at 65 for these two fields (grep), so a raise or removal is invisible. | Import or derive the bound from the model field (`CorrectionCandidatePolicySettings.model_fields[...]` metadata), and add a 65-entry refusal test; the owning profile field for the cap itself is a 4B-row decision (decision 315). |

**Class sweep (sibling sites with the same owner, by slice ID):**
- D1: same owner, other rows (all slice 4D-tests-12, all `test-only`): rows 58-62, 64 (ABSENT, EXCERPTS, KINDS, MERGED_TWICE, REMOVE_TWICE, TEXT); none scans a directory. Same pattern in this slice's 38 owner files (script grep `glob("*.py")` without `r`): `test_process_origin.py:117` (`SOURCE.glob("*.py")` in `_sources()`, the source half of the launcher sweep; the scripts half at :118 uses `rglob`, row 90 `test-only`); whether a launcher can live in `test_ui/` is `unmeasured` (next check: grep `"-m", "image_correction` in `test_ui/`). Cross-slice siblings of the same shape were listed in 4D-tests-10 (D2 there, `test_ledger_fold_carrier.py:843`).
- D2: the owner `test_planner_required_fit.py` has no other manifest row (row 66 only). Other conditional skips in the 38 owner files (grep `skip`): `test_qwen21_editor.py:1008` (pinned processor files absent locally; an artifact-presence skip, not a source value) and `test_planner_failure_capture.py:274` (symlink creation, OS). Neither is conditioned on a source outcome.
- D3: the owner has no other manifest row. The same source cap shape (`max_length=64`) on other route lists is a 4B matter; copies of 64 or 65 in other owners are `unmeasured` here (the three 65-entry refusals found cover other maps, see Method).

## Notes (nonblocking, kept `test-only` under R-COPY)

- **G1 (rows 4, 12):** `NEVER_EXEMPT` and `EXEMPTABLE_KINDS` have no equality with the source's allowed or forbidden not_applicable kinds; a removal in source fails loudly, an addition is uncovered.
- **G2 (row 91):** the `{"null", "correction"}` exclusion of the Python-dump variant is not asserted; the two kinds stay covered by the JSON round trip of every committed profile.
- **N1 (rows 43, 46):** `GREEN_BOWL_ITEMS` and `DEPENDENT` are never read; deleting them changes nothing. Not blocking.

## Handoff labels

- **Current status:** slice 4D-tests-12 classified: 100 of 100 rows, test-only 97, defect 3 (rows 63, 66, 98), pending 0, dead 0 (no dead row in the slice); unregistered cap-like sites 22 = test-only 22.
- **What was already done:** every statement located by AST (100 of 100); consumers read at file:line; importer, 0-reader (4,151 files) and cap-like scans run; census and table-to-manifest match counted by script (0 mismatches); the row-66 pytest was started and stopped without output (`not_run`).
- **What the next agent must do:** record D1-D3 (P3) in the slice 4E repair queue with a task template; decide whether the two unread fixtures (N1) are deleted; measure how many `required` profiles skip at `test_planner_required_fit.py:84-85` when a test slot is free; check the D1 sibling (`test_process_origin.py:117`).
- **What must not be repeated:** the importer, 0-reader and cap-like scans (results above) and the cap/table witness (`not_run`, superseded; `tests/support/` is frozen).
