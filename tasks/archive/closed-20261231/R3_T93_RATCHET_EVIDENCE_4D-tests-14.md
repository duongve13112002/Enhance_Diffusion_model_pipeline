> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-tests-14 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (re-hashed this turn with `sha256sum`: equal to the frozen value; file not edited). Assigned 100, completed (one class) 100, pending 0. All 100 rows are status `unregistered` (measured by script: 0 `dead`, so no dead-key search was owed); ordinal 1 for every key. Keys drop the `tests/` prefix; the digest column is the first 8 hex characters of the manifest digest; "loads" are AST `Name` loads of the name in its owner module (first 3 listed through line numbers; total in brackets). No source, test or registry change. Parallel slice 4D-tests-12 is owned by another reader; its file was not touched.

**PM ruling R-SCOPE (2026-11-24, pending user review), supersedes the reader's class for row 84.** A guard whose scan scope is hand-listed or non-recursive, so that a new source file escapes it, is `defect` P3, consistent with 4D-tests-08 row 25, 4D-tests-09 row 50, 4D-tests-10 row 24 and 4D-tests-12 row 63. Row 84 (`NEW_MODULES`, 4 hand-listed files scanned for decision-315 `Field` caps) is therefore `defect` P3; repair in 4E: derive the scanned set from the source tree. Slice counts after the ruling: 99 `test-only`, 1 `defect`, 0 pending. G1 (copied vocabularies used only as property domains) and G3 stay `test-only` and join the 4E finding list like 4D-tests-04 F1.

**Step 0 (read-only role, atop the report):** unknowns: none that block (every row has a statement at its manifest line and a consumer in a test module). Plan: (1) locate each statement by AST and list its loads; (2) run the 0-reader and importer scan over the repository; (3) open every consumer that could copy a source value (R-COPY); (4) write one row per occurrence and count the census by script. Finish line: 100 rows with one class each, censuses reconcile, scratch deleted.

**PM rulings applied** (texts in earlier evidence files; R-COPY from this brief): every owner is a test file, so no table is a runtime cap, width, floor or hidden profile default. R-U13X, R-HD97, R-MEAS, R-POLL, R-RETRY, R-TRUNC, R-PATH, R-DENY, R-LANG, R-OVH, R-W9, R-STAT, R-87, R-X33, R-DATA, R-DOCS2 change no row. R-576 (no word list or per-language rule in `src/`) concerns `src/` only: the Vietnamese, Chinese, Arabic and Spanish texts in rows 65, 66, 74, 75, 78, 79, 81, 86, 88, 90-95 are verbatim test fixtures. R-COPY: a copy is `defect` only where a source change stays invisible (negative guard, bound, skip predicate without an equality assertion); loud oracles stay `test-only`. Result: **0 defects**, 3 gap notes kept `test-only` (G1-G3, borderline, for PM decision), 0 unread fixtures.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable` (each table is a fixture, expectation table, override or refusal witness, test-gate path or vocabulary), so no producer chain is owed. Rows 34, 55, 68 hold override values proved to reach tracked settings; the owning source slices hold the `configurable` classes of those settings.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line and digest below are the manifest's own; the statement at each manifest line was found by AST (100 of 100, 0 not found).
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed (no behaviour to re-verify).
- No `image_correction` import probe, no pytest run, no mutant, no GPU, no network, no provider call.

## Method and measured results (scratch `.tmp/t14/`, project `.venv` CPython 3.12, stdlib `ast`, `re`, `json`, `os` only; deleted at handoff)

- **Line and key check:** `scan.py` printed the AST statement at each manifest line: 100 of 100 found (0 `NOTFOUND`).
- **Import check (executable entry points):** `reader0.py` read 4,232 text files (1,956 `.py`) of the worktree outside `.git`, `.venv`, `.tmp`, `models`, `runs` and caches. For the 40 owner modules (`tests/unit/test_*.py`), every `from <stem> import` or `import <stem>` in any `.py` file outside the owner: **0 importers outside `tests/`** (measured, 100 of 100 rows); a second text search (`stemhits.py`) for each owner stem in non-test `.py`, `.yml`, `.yaml`, `.toml`, `.json`, `.ps1`, `.sh` files found only a comment (`configs/overlays/demo-8gb-generation-flow.yaml:14` for `test_r3_gpu_runbook_profiles`) or hash-manifest entries (`MANIFEST.json`, e.g. line 1731, for `test_reference_bundles`, `test_reference_retrieval`, `test_references`). Name-level test-to-test imports of a slice name (AST `ImportFrom` in `tests/`): rows 67 (`APPLES`: `test_claude_count_attestation.py`, `test_sam_count_attestation.py`), 70 (`EN`) and 72 (`SOURCE`) (both: `test_count_source_english.py`); no other slice name is imported by another module.
- **0-reader scan (every module-level name of the slice; AST `Name` loads in the owner, plus word search of every non-test text file incl. docs and configs):** 99 rows have at least one load in their owner. **1 row has none:** row 3 `EscalationSpy.runtime_revision`, read by attribute in `src/image_correction/prompt_enhancement.py:743`, `:1609`, `:1979` (`escalation.runtime_revision`). No row is unread. Word hits for generic names (for example `SOURCE`, `SHA`, `CLAUDE`, `GEMINI`, `TEXT`, `KEY`, `HOOKS`, `TOOLS`, `FILES`, `IDENTITY`, `BASE`, `CASES`, `RELATION`, `SCHEMA`, `REQUIREMENTS`, `VERDICTS`, `PLAIN`) in `src/`, `scripts/`, `tools/`, `tasks/reports/` or docs are other bindings of the same identifier or prose: no non-test module imports any owner (0 importers above), so none can read a slice name through an import.
- **Cap-like numeric sites inside the 100 statements** (AST: keyword or string dict key containing max/min/limit/timeout/bytes/size/seconds/floor/divisor/side/margin/tolerance/ceiling/chars/tokens/calls/retries/budget/width/height/length/pixels with a numeric constant): **20 sites** (rows and counts: 17: 2, 34: 3, 43: 1, 49: 5, 50: 1, 83: 1, 85: 3, 96: 2, 98: 1, 99: 1; counted by script, `scan.txt`). None is a source clamp: all are fixture settings, override witnesses, fuzz bounds (`hypothesis` `max_size`, `max_leaves`) or recorded identity values (`test-only`). Numbers inside test bodies were not scanned (`unmeasured`).
- **Pin-by-copy check (R-COPY):** consumers opened at their comparison sites: rows 3, 4, 5, 24, 34, 37, 45, 48, 55, 58, 59, 60, 63, 80, 82, 84, 98, 99 (the other rows are paths, digests or fixtures with no source counterpart). Finding: **no silent copy of a runtime cap, bound or skip predicate.** Copies and their loudness: row 45 `VERDICTS` is an exact copy of source `VERDICTS` (`generation_reference_verification.py:154`) used only as a generator (`test_reference_refill.py:688`), silent on an added verdict (G1); row 58 `_OUTCOMES` is an exact copy of `AttemptOutcome` (`region_replan.py:38`), generator only (`test_region_replan_evidence.py:188`), G1; rows 37, 59, 60, 80 are hand vocabularies, G1. Row 4 `OVERRUN_EXPECTED` is compared by equality with the source `ENHANCEMENT_OVERRUN_REASONS` (`test_r3_gen_enhance_deadline.py:1143`): loud. Row 24 `_CATEGORIES` is compared by equality with the tracked set's case ids (`test_r3_vast_job_sets.py:177`): loud. Row 48 `CODES` is G3 (loud on rename, silent on an added code). Row 55 pins today's profile value `region_replan_max_attempts == 1` (`:42`) and a floor `len(PROFILES) >= 12` (`:35`): both fail loudly when the tracked profiles change (and the dev profile accepts `(0, 2, 3, 1000)` at `:51`, so the source holds no clamp). Row 98/99 `max_length_tokens=8192` is a fixture identity value; the key set is compared with source `IDENTITY_KEYS` by equality (`test_retrieval_eval_dense_calibration.py:274`). Row 82 `ROWS` re-derives each pin by hash (`:54`, `:58`) and asserts `len == 26` (`:75`): loud. Row 84: G2. Skip predicates: none on a slice name; the one `skipif` in the owners (`test_r3_vast_job_sets.py:135`, absent gitignored `data/requirement_experiment/extra_cases.txt`) uses an inline path, not a row, and silently skips on a clean checkout (the other `skip` is a symlink-capability check, `test_r3_list_zero_reference_jobs.py:303`).

## Census (counted by script from the generating table; reconciles with the 100 manifest rows)

| Prior status | Final class | Rows |
| --- | --- | ---: |
| unregistered | test-only | 100 |
| unregistered | defect | 0 |
| unregistered | configurable, protocol-bound, artifact-bound, safety-bound, pending | 0 |
| dead | dead (confirmed) or site found | 0 (no dead row in this slice) |
| total | | 100 (manifest rows 100) |

Shared-reason tally (counted by script from the Reason column; a combined reason such as `T4+G1` counts once under each id): G1 6, G2 1, G3 1, T1 17, T2 1, T3 57, T4 19, T5 9, T7 4 (every row has at least one T reason; no unread fixture and no defect).

Unregistered sites (cap-like numbers inside the 100 statements, counted by script): 20 = test-only 20, defect 0, pending 0.

## Shared reasons

- **T1** repository path, script path or directory constant of this test module; only its tests read it; runtime code never imports the module.
- **T2** labelled test double whose attribute the code under test reads by name.
- **T3** fixture or expected value (identifier, repeated-character digest, text in any language, record, profile view, override value) fed to the code under test; no source value copied.
- **T4** parametrisation, `hypothesis` strategy or bound, vocabulary read only by the module's own tests.
- **T5** expectation table or oracle compared with real source output, a tracked profile or data file, or a refusal message by equality or `match=`; a source change fails loudly.
- **T7** non-default override, invalid-value or refusal witness.
- **G1** (gap note) a generator or parametrisation vocabulary that is a copy or hand subset of a source set (rows 45, 58 exact copies; 37, 59, 60, 80 hand lists). It is a positive generator, not a guard: a value added in source is never drawn, but nothing passes wrongly because of it.
- **G2** (gap note) row 84: the decision-315 negative guard scans a hand-listed `NEW_MODULES` (4 files); a new module with a `Field` cap is not scanned by this test. The cap scanner `tests/support/le_cap_scan.py` covers all of `src/`.
- **G3** (gap note) row 48: the expected-code table is loud when a code is renamed or its detection changes; a code added to source `REFERENCE_VERIFY_FAILURE_CODES` is not required to appear in the table.

## Rows (one row per occurrence)

| Key and ordinal | Line, digest | Prior | Actual consumer and governing contract (loads in the owner) | Class | Reason |
| --- | --- | --- | --- | --- | --- |
| 1 unit/test_r3_followup_edits.py::_EVALUATION #1 | 41 `fbc8b604` | unregistered | `configs/evaluation` directory path for the follow-up edit tests (7 loads: :61, :86, :94) | test-only | T1 |
| 2 unit/test_r3_followup_edits.py::_RUNNER #1 | 42 `a62a2f10` | unregistered | path of `scripts/r3_e2e/run_followup_edits.py`, loaded by the tests (1 loads: :49) | test-only | T1 |
| 3 unit/test_r3_gen_enhance_deadline.py::EscalationSpy.runtime_revision #1 | 985 `73d7b6a5` | unregistered | class attribute of the labelled `EscalationSpy` double; `prompt_enhancement.py:743`, `:1609`, `:1979` read `escalation.runtime_revision` by attribute (0 loads in the owner) | test-only | T2 |
| 4 unit/test_r3_gen_enhance_deadline.py::OVERRUN_EXPECTED #1 | 1092 `8b0233c6` | unregistered | expected overrun-reason set, compared by equality with source `ENHANCEMENT_OVERRUN_REASONS` at `:1143` and by membership at `:1135`; built from imported source constants (2 loads: :1143, :1135) | test-only | T5 |
| 5 unit/test_r3_gen_enhance_deadline.py::SWEEP #1 | 1099 `fc8d20f5` | unregistered | sweep table (arrangement, reason, timer, counted) of the parametrised test at `:1119`; reasons are imported source constants or literal reason ids; the source cap set is checked at `:1135` (1 loads: :1119) | test-only | T4+T5 |
| 6 unit/test_r3_gpu_runbook_profiles.py::CORRECTION_EXAMPLE #1 | 27 `8ffe2748` | unregistered | path of the correction example profile (`:163`) (1 loads: :163) | test-only | T1 |
| 7 unit/test_r3_gpu_runbook_profiles.py::EXAMPLE #1 | 24 `94b07ddf` | unregistered | path of the 8 GB example profile (`:88`) (1 loads: :88) | test-only | T1 |
| 8 unit/test_r3_gpu_runbook_profiles.py::RUNBOOK #1 | 23 `864a7c0a` | unregistered | path of the runbook markdown whose PowerShell arrays the test parses (`:50`) (1 loads: :50) | test-only | T1 |
| 9 unit/test_r3_list_zero_reference_jobs.py::UNRECORDED_COUNTS #1 | 161 `660ed8f4` | unregistered | invalid-count parameters (None, bool, negative, string, float ...) for the refusal test at `:173` (1 loads: :173) | test-only | T4+T7 |
| 10 unit/test_r3_memory_hooks_session.py::HOOKS #1 | 23 `662110eb` | unregistered | path `tools/agent-workflow/hooks` (4 loads: :181, :534, :549) | test-only | T1 |
| 11 unit/test_r3_memory_hooks_session.py::TOOLS #1 | 22 `82a7a14d` | unregistered | path `tools/agent-workflow` (3 loads: :23, :24, :35) | test-only | T1 |
| 12 unit/test_r3_memory_hooks_tools.py::NUDGE #1 | 23 `34809b49` | unregistered | path of `hooks/ctx_nudge.py` (2 loads: :713, :656) | test-only | T1 |
| 13 unit/test_r3_memory_hooks_tools.py::ROWS #1 | 45 `b6f7df6c` | unregistered | markdown rule-table fixture fed to the recall tool (3 loads: :65, :235, :231) | test-only | T3 |
| 14 unit/test_r3_memory_hooks_tools.py::TOOLS #1 | 21 `82a7a14d` | unregistered | path `tools/agent-workflow` (12 loads: :22, :23, :62) | test-only | T1 |
| 15 unit/test_r3_previous_job_gate.py::EXAMPLE #1 | 36 `fe3f2346` | unregistered | path of the tracked `r3-verdict-gate.example.yaml` (4 loads: :629, :625, :693) | test-only | T1 |
| 16 unit/test_r3_previous_job_gate.py::SOURCE_SHA256 #1 | 57 `3f41eec3` | unregistered | repeated-character digest fixture (2 loads: :88, :131) | test-only | T3 |
| 17 unit/test_r3_prov_238.py::ANY_JSON #1 | 745 `85c1a505` | unregistered | `hypothesis` recursive JSON strategy for the profile-key tests; `max_size=3`, `max_leaves=12` are fuzz bounds (2 cap-like sites) (2 loads: :755, :779) | test-only | T4 |
| 18 unit/test_r3_prov_238.py::ENTITIES #1 | 385 `e24910ad` | unregistered | fixture entity map for the provenance test (1 loads: :393) | test-only | T3 |
| 19 unit/test_r3_round_agreement.py::BASE #1 | 55 `7062bd5a` | unregistered | fixture judge protocol document (8 loads: :141, :147, :148) | test-only | T3 |
| 20 unit/test_r3_round_agreement.py::CASES #1 | 62 `30773535` | unregistered | fixture case ids per flow (5 loads: :86, :112, :129) | test-only | T3 |
| 21 unit/test_r3_round_agreement.py::RELATION #1 | 63 `cc9e3daf` | unregistered | fixture verification relation record (8 loads: :253, :180, :180) | test-only | T3 |
| 22 unit/test_r3_round_agreement.py::_SCRIPT #1 | 40 `05143ef4` | unregistered | path of `scripts/r3_e2e/round_agreement.py` (1 loads: :45) | test-only | T1 |
| 23 unit/test_r3_vast_job_sets.py::_BIND_SCRIPT #1 | 42 `5cc7c0c7` | unregistered | path of `scripts/r3_e2e/bind_edit_sources.py` (1 loads: :85) | test-only | T1 |
| 24 unit/test_r3_vast_job_sets.py::_CATEGORIES #1 | 76 `9c695744` | unregistered | expected category set compared by equality with the frozen case ids of the tracked set at `:177` (loud on any change of the data file) (1 loads: :177) | test-only | T5 |
| 25 unit/test_r3_vast_job_sets.py::_EVALUATION #1 | 41 `fbc8b604` | unregistered | `configs/evaluation` directory path (5 loads: :80, :232, :702) | test-only | T1 |
| 26 unit/test_r3_vast_job_sets.py::_FIELDS #1 | 494 `b5c927ac` | unregistered | `hypothesis` field-name strategy for the plan-check test (1 loads: :499) | test-only | T4 |
| 27 unit/test_reader_judges.py::CLAUDE #1 | 50 `caff0cc8` | unregistered | `ReaderIdentity` fixture (12 loads: :144, :109, :112) | test-only | T3 |
| 28 unit/test_reader_judges.py::GEMINI #1 | 51 `d6e0dd7e` | unregistered | `ReaderIdentity` fixture (1 loads: :110) | test-only | T3 |
| 29 unit/test_reader_judges.py::LOCAL_2B #1 | 48 `b5d34db3` | unregistered | `ReaderIdentity` fixture (27 loads: :143, :107, :124) | test-only | T3 |
| 30 unit/test_reader_judges.py::LOCAL_9B #1 | 49 `8bee488f` | unregistered | `ReaderIdentity` fixture (4 loads: :108, :113, :137) | test-only | T3 |
| 31 unit/test_reader_stage_and_veto.py::DIGEST #1 | 64 `a30aa477` | unregistered | repeated-character digest fixture (5 loads: :126, :140, :104) | test-only | T3 |
| 32 unit/test_reader_stage_and_veto.py::SCHEMA #1 | 65 `b50f6696` | unregistered | fixture JSON schema fed to the stage and veto code (2 loads: :96, :111) | test-only | T3 |
| 33 unit/test_reference_bundles.py::SHA #1 | 40 `1329207f` | unregistered | repeated-character digest fixture (1 loads: :104) | test-only | T3 |
| 34 unit/test_reference_generation.py::CLIENT_BLOCK #1 | 1620 `0d0d0088` | unregistered | client block with non-default override values (`max_reference_images` 3, `max_reference_bytes` 100000, `max_reference_pixels` 4096; 3 cap-like sites); equality witnesses `:1784`, `:1813`; the wire maximum is the imported `REFERENCE_WIRE_MAX_IMAGES` (`:920`) (11 loads: :1927, :1630, :1925) | test-only | T3+T7 |
| 35 unit/test_reference_generation.py::ENDPOINT #1 | 139 `6fb60975` | unregistered | `ImagesEditEndpointConfig` fixture (2 loads: :184, :586) | test-only | T3 |
| 36 unit/test_reference_image_channel.py::DIGEST #1 | 27 `a30aa477` | unregistered | repeated-character digest fixture (1 loads: :37) | test-only | T3 |
| 37 unit/test_reference_prompt_compiler.py::EDITORS #1 | 72 `28ee399f` | unregistered | editor-id vocabulary of the parametrised and property tests; source tag styles are `qwen_angle` and `picture_n` (`reference_prompt_compiler.py:54-55`), `flux` and `gemini` are not compared with a source set (13 loads: :336, :533, :545) | test-only | T4+G1 |
| 38 unit/test_reference_prompt_compiler.py::MASK #1 | 109 `2d01ec28` | unregistered | payload fixture of a native mask (1 loads: :273) | test-only | T3 |
| 39 unit/test_reference_prompt_compiler.py::NOUNS #1 | 904 `0f65d6c8` | unregistered | noun fixtures for the region-ending property (1 loads: :914) | test-only | T3 |
| 40 unit/test_reference_prompt_compiler.py::REGION_ENDINGS #1 | 909 `26d42a9b` | unregistered | suffix fixtures for the same property (1 loads: :917) | test-only | T3 |
| 41 unit/test_reference_prompt_compiler.py::REQUIREMENTS #1 | 864 `aabc2b31` | unregistered | requirement fixtures (1 loads: :896) | test-only | T3 |
| 42 unit/test_reference_prompt_compiler.py::SUBJECT_SETS #1 | 328 `8f9cd488` | unregistered | subject-count table (3 loads: :337, :339, :351) | test-only | T3 |
| 43 unit/test_reference_prompt_compiler.py::_FREE_TEXT #1 | 963 `ec83ab0d` | unregistered | `hypothesis` text strategy, `max_size=12` fuzz bound (1 cap-like site) (3 loads: :967, :986, :1014) | test-only | T4 |
| 44 unit/test_reference_prompt_compiler.py::_TOKEN_TEXT #1 | 965 `c4df8990` | unregistered | `hypothesis` token-text strategy (1 loads: :1014) | test-only | T4 |
| 45 unit/test_reference_refill.py::VERDICTS #1 | 683 `6ba758fd` | unregistered | exact copy of source `VERDICTS` (`generation_reference_verification.py:154`) drawn by the property at `:688`; the test imports nothing from the source for it, so a verdict added in source is never drawn (1 loads: :688) | test-only | T4+G1 |
| 46 unit/test_reference_retrieval.py::SHA #1 | 38 `faf7dab7` | unregistered | repeated-character digest fixture (1 loads: :122) | test-only | T3 |
| 47 unit/test_reference_scope_stacks.py::_SAMPLES #1 | 164 `1932493f` | unregistered | route samples built from the names `AUTO_BUNDLE_ROUTE_PREFIX` and `CONCEPT_RETRIEVAL_ROUTE` (1 loads: :179) | test-only | T3 |
| 48 unit/test_reference_verify_reply_failure.py::CODES #1 | 62 `71b168eb` | unregistered | input to expected-failure-code table; parser code must equal it (`:100`) and be a member of source `REFERENCE_VERIFY_FAILURE_CODES` (`:101`); loud on a rename, silent on a code added in source (4 loads: :95, :100, :96) | test-only | T5+G3 |
| 49 unit/test_reference_verify_reply_failure.py::CONTENT #1 | 232 `6165aa5e` | unregistered | `hypothesis` reply-content strategy, `max_size` 60 and 4 (5 cap-like sites) (1 loads: :246) | test-only | T4 |
| 50 unit/test_reference_verify_reply_failure.py::ENTRIES #1 | 220 `93160111` | unregistered | `hypothesis` entry strategy over imported `VERDICTS` and `MAX_VERDICT_REASON_CHARACTERS`; `max_size=4` fuzz bound (1 site) (3 loads: :234, :235, :236) | test-only | T4 |
| 51 unit/test_reference_verify_reply_failure.py::OK #1 | 54 `a09b4104` | unregistered | valid-entry fixture (19 loads: :55, :75, :76) | test-only | T3 |
| 52 unit/test_reference_verify_reply_failure.py::SCALARS #1 | 214 `0e2431e3` | unregistered | `hypothesis` scalar strategy (2 loads: :230, :228) | test-only | T4 |
| 53 unit/test_references.py::SHA #1 | 29 `1329207f` | unregistered | repeated-character digest fixture (4 loads: :43, :103, :308) | test-only | T3 |
| 54 unit/test_region_replan_audit.py::FIRST_EDIT #1 | 29 `c0b6f48e` | unregistered | fixture first-edit plan (7 loads: :51, :177, :41) | test-only | T3 |
| 55 unit/test_region_replan_config.py::PROFILES #1 | 21 `25f75e11` | unregistered | tracked-profile list: every profile with a `correction` block (`:38`); `len >= 12` (`:35`) fails loudly when profiles vanish; `value == 1` (`:42`) pins today's profile value, loud; override witness `(0, 2, 3, 1000)` at `:51` (2 loads: :38, :35) | test-only | T5+T7 |
| 56 unit/test_region_replan_evidence.py::SHA_A #1 | 27 `ef13aa59` | unregistered | repeated-character digest fixture (8 loads: :103, :34, :210) | test-only | T3 |
| 57 unit/test_region_replan_evidence.py::SHA_B #1 | 28 `3096029c` | unregistered | repeated-character digest fixture (3 loads: :45, :75, :76) | test-only | T3 |
| 58 unit/test_region_replan_evidence.py::_OUTCOMES #1 | 184 `65e8cd7f` | unregistered | exact copy of source `AttemptOutcome` (`region_replan.py:38`) drawn by the validity property at `:188`; a new outcome in source is never drawn (1 loads: :188) | test-only | T4+G1 |
| 59 unit/test_region_replan_gate.py::_CHOICES #1 | 572 `272103d7` | unregistered | hand script vocabulary of the loop property (`:581`); not a source set (1 loads: :581) | test-only | T4+G1 |
| 60 unit/test_region_replan_routes.py::_STEPS #1 | 102 `3ac40e45` | unregistered | hand step vocabulary of the route property (`:108`); not a source set (1 loads: :108) | test-only | T4+G1 |
| 61 unit/test_relation_envelope.py::CONFIG_SHA #1 | 216 `acc6401b` | unregistered | repeated-character digest fixture (3 loads: :454, :1714, :418) | test-only | T3 |
| 62 unit/test_relation_envelope.py::PROMPT #1 | 215 `68fb7b0e` | unregistered | prompt fixture (3 loads: :352, :405, :416) | test-only | T3 |
| 63 unit/test_relation_envelope.py::REGISTRY_RELATION_REFUSAL #1 | 2343 `d5077189` | unregistered | refusal-message text used as `match=` (`:2386`); loud on a message change (1 loads: :2386) | test-only | T5 |
| 64 unit/test_relation_fields.py::PROMPT #1 | 172 `1ba13245` | unregistered | prompt fixture (7 loads: :258, :260, :195) | test-only | T3 |
| 65 unit/test_relation_fields.py::ROWS #1 | 48 `71b2b54c` | unregistered | multilingual relation rows (en, vi, zh, ar ...) fed to the language-field code; verbatim fixture text (3 loads: :160, :234, :55) | test-only | T3 |
| 66 unit/test_relation_reader.py::CASES #1 | 49 `61c2f9ab` | unregistered | multilingual relation cases (36 entries); verbatim fixture text (11 loads: :167, :172, :272) | test-only | T3 |
| 67 unit/test_relative_count_method.py::APPLES #1 | 124 `1ef6d097` | unregistered | English instruction fixture; imported name-level by `test_claude_count_attestation.py` and `test_sam_count_attestation.py` (4 loads: :1033, :1244, :1062) | test-only | T3 |
| 68 unit/test_relative_count_method.py::CPU_SAM #1 | 125 `3a2a886f` | unregistered | CPU provenance fixture, `SAM` with device and dtype overridden (3 loads: :705, :776, :830) | test-only | T3+T7 |
| 69 unit/test_relative_count_method.py::DIGEST #1 | 121 `96330c49` | unregistered | repeated-character digest fixture (3 loads: :182, :759, :1765) | test-only | T3 |
| 70 unit/test_relative_count_method.py::EN #1 | 128 `43a062a3` | unregistered | language-set fixture `{'en'}`; imported name-level by `test_count_source_english.py` (7 loads: :131, :593, :164) | test-only | T3 |
| 71 unit/test_relative_count_method.py::KEY #1 | 814 `3302d88a` | unregistered | `hypothesis` key strategy, includes a fullwidth text case (comment at the statement) (2 loads: :828, :829) | test-only | T4 |
| 72 unit/test_relative_count_method.py::SOURCE #1 | 122 `36b3bc23` | unregistered | repeated-character digest fixture; imported name-level by `test_count_source_english.py` (12 loads: :584, :1265, :1310) | test-only | T3 |
| 73 unit/test_relative_count_method.py::TEXTS #1 | 339 `7cf2a3fd` | unregistered | instruction fixtures of the parser test (1 loads: :354) | test-only | T3 |
| 74 unit/test_removal_change_kinds.py::HAT #1 | 112 `18afb11e` | unregistered | multilingual removal fixtures; verbatim text (2 loads: :122, :138) | test-only | T3 |
| 75 unit/test_removal_change_kinds.py::WATERMARK #1 | 116 `ec07a1c9` | unregistered | multilingual removal fixtures; verbatim text (2 loads: :122, :138) | test-only | T3 |
| 76 unit/test_removal_flag_probe.py::FIXTURE #1 | 23 `3d0d6017` | unregistered | path of the tracked fixture `removal_flag_probe_v1.json` (1 loads: :38) | test-only | T1 |
| 77 unit/test_removal_flag_probe.py::SCRIPT #1 | 22 `904149b7` | unregistered | path of `scripts/removal_flag_probe.py` (1 loads: :27) | test-only | T1 |
| 78 unit/test_removal_requested_edit.py::IMPERATIVE #1 | 75 `3cdae4cd` | unregistered | multilingual removal fixtures (en, vi, es); verbatim text (3 loads: :109, :118, :285) | test-only | T3 |
| 79 unit/test_removal_requested_edit.py::KEEP #1 | 87 `de2a7460` | unregistered | fixtures of prohibitive negatives that must stay refused (`:129`); positive test input, not a vocabulary guard over source (1 loads: :129) | test-only | T3 |
| 80 unit/test_removal_requested_edit.py::OPERATIONS #1 | 524 `75a919fb` | unregistered | hand operation vocabulary of the property (`:527`); three operation names, not compared with a source set (1 loads: :527) | test-only | T4+G1 |
| 81 unit/test_removal_requested_edit.py::PLAIN #1 | 81 `e9b97130` | unregistered | fixtures of plain negatives that must stay refused (`:129`); positive test input (1 loads: :129) | test-only | T3 |
| 82 unit/test_repin_638.py::ROWS #1 | 26 `7d8eaa7f` | unregistered | rows of the 638 re-pin fixture `tests/support/repin_638.py::FIXTURE`; each row reproduces the branch pin by hash equality (`:54`, `:58`) and `len == 26` (`:75`); loud on a profile or source change (5 loads: :44, :72, :75) | test-only | T5 |
| 83 unit/test_reply_failure_evidence.py::TEXT #1 | 198 `f5b3515f` | unregistered | `hypothesis` text strategy, `max_size=300` fuzz bound (1 cap-like site) (5 loads: :202, :214, :215) | test-only | T4 |
| 84 unit/test_resource_admission.py::SRC #1 | 32 `2f1ea760` | unregistered | path of `src/image_correction`; read at `:130` by a negative guard that scans the hand-listed `NEW_MODULES` (4 files, `:33`) for `Field(le/lt/max_length)`; a new module is not scanned (1 loads: :130) | defect | T1+G2; PM ruling R-SCOPE (P3) |
| 85 unit/test_resource_admission.py::_claims #1 | 612 `d1f591a9` | unregistered | `hypothesis` claim strategy; member, share and budget bounds (`st.integers(0, 3)`, `(1, 20)`, 3 cap-like sites) are fuzz bounds (4 loads: :414, :627, :643) | test-only | T4 |
| 86 unit/test_retrieval_eval_cli.py::EMPTY_POOL_GOLD #1 | 287 `c88f23da` | unregistered | Vietnamese query-row fixture (40 repeated words) for the empty-pool test (1 loads: :1509) | test-only | T3 |
| 87 unit/test_retrieval_eval_cli.py::ENTAILMENT_INSTRUCTION #1 | 1290 `c27543c3` | unregistered | instruction fixture (8 loads: :1368, :2681, :2495) | test-only | T3 |
| 88 unit/test_retrieval_eval_cli.py::FIXTURE_VECTORS #1 | 87 `99bcd85f` | unregistered | Vietnamese text to concept-vector fixture (2 loads: :126, :245) | test-only | T3 |
| 89 unit/test_retrieval_eval_cli.py::INSTRUCTION #1 | 60 `80de1efc` | unregistered | instruction fixture (2 loads: :162, :917) | test-only | T3 |
| 90 unit/test_retrieval_eval_cli.py::MIXED_NEGATION #1 | 283 `e8c8c1a0` | unregistered | mixed-language negation query fixture (2 loads: :586, :1795) | test-only | T3 |
| 91 unit/test_retrieval_eval_cli.py::MODEL_MENTIONS #1 | 69 `68644cdd` | unregistered | fixture model-output mentions per text (35 entries) (1 loads: :300) | test-only | T3 |
| 92 unit/test_retrieval_eval_cli.py::QUERIES #1 | 101 `70db7c1a` | unregistered | query-row fixtures per file (5 loads: :249, :585, :824) | test-only | T3 |
| 93 unit/test_retrieval_eval_cli.py::RESTORER_SCRIPT #1 | 1716 `13573cca` | unregistered | restorer-script fixture: unaccented to accented text (8 entries) (1 loads: :1751) | test-only | T3 |
| 94 unit/test_retrieval_eval_cli.py::UNACCENTED_GOLD #1 | 1714 `79dacad2` | unregistered | unaccented gold query fixture (1 loads: :1796) | test-only | T3 |
| 95 unit/test_retrieval_eval_cli.py::UNACCENTED_NEGATION #1 | 279 `2c0d093d` | unregistered | unaccented negation query fixture (2 loads: :586, :1795) | test-only | T3 |
| 96 unit/test_retrieval_eval_cli.py::_CONCEPTS #1 | 2474 `5bee7534` | unregistered | `hypothesis` concept-id strategy; `min_size=1`, `max_size=8` (2 cap-like sites) (1 loads: :2477) | test-only | T4 |
| 97 unit/test_retrieval_eval_concept_route.py::FILES #1 | 28 `7fccea96` | unregistered | paths of the tracked concept-route data files; their digests are computed at run time by `_sha` (17 loads: :139, :153, :155) | test-only | T1 |
| 98 unit/test_retrieval_eval_dense_calibration.py::IDENTITY #1 | 54 `cc4fbac4` | unregistered | `ScoreIdentity` fixture; `max_length_tokens=8192` (1 cap-like site) is a fixture identity value compared with `SNAPSHOT_IDENTITY` by `check_identity` (`:284`); the key set is compared with source `IDENTITY_KEYS` by equality at `:274` (3 loads: :143, :284, :265) | test-only | T3+T5 |
| 99 unit/test_retrieval_eval_dense_calibration.py::SNAPSHOT_IDENTITY #1 | 67 `87b93766` | unregistered | snapshot identity fixture dict, `max_length_tokens` 8192 (1 site) (2 loads: :284, :108) | test-only | T3+T5 |
| 100 unit/test_retrieval_eval_metrics.py::_IDS #1 | 156 `4fb07479` | unregistered | candidate-id fixture list (2 loads: :162, :161) | test-only | T3 |

## Class sweep

No `defect` row, so no sibling list is owed. Gap-note patterns with siblings by slice ID: G1 (generator vocabulary copy) rows 37, 45, 58, 59, 60, 80 are all in this slice (owners differ: `test_reference_prompt_compiler.py`, `test_reference_refill.py`, `test_region_replan_evidence.py`, `test_region_replan_gate.py`, `test_region_replan_routes.py`, `test_removal_requested_edit.py`); the comparable source-copy gap notes of another slice are in `R3_T93_RATCHET_EVIDENCE_4D-tests-13.md` (G2, G3, G5); 4D-tests-12 is a parallel reader and was not opened. G2 row 84 (`test_resource_admission.py`) and G3 row 48 (`test_reference_verify_reply_failure.py`) have no sibling in this slice.

## Handoff

- **Current status** 100 of 100 rows classified `test-only`, 0 pending, 0 defects, 0 configurable; 3 gap notes (G1-G3) kept `test-only` under R-COPY for PM decision.
- **What was already done** Manifest SHA re-hashed (equal); 100 statements located by AST; 0-reader, importer and cap-like scans over the repository (0 importers outside `tests/`); consumers of the copy-risk tables opened and their loudness recorded; census counted by script.
- **What the next agent must do** Registry slice: add the 100 first classes (all `test-only`). PM: decide whether G1-G3 become defects (a source-derived list would replace the hand copies; for G2 a scan of all `src/` modules) or stay `test-only`.
- **What must not be repeated** The whole-repository text scan (`reader0.py`, about two minutes); the cap/table witness (superseded, `tests/support/` frozen); a rerun of the focused test sets without a changed source.
