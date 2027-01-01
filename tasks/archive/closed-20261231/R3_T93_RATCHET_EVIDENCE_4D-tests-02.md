> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-tests-02 (cluster C25, R-261)

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (measured with `sha256sum` this turn, equals the frozen value). Assigned 100, completed (one class) 100, pending 0. All 100 rows are status `unregistered` (no registry class yet; no `dead` row in this slice); ordinal 1 for every key. Keys drop the `tests/` prefix (`support/` = `tests/support/`, `unit/` = `tests/unit/`); the digest column is the first 8 hex characters of the manifest digest. No source, test or registry change.

**PM rulings applied** (texts at the top of the earlier evidence files; R-DOCS2, R-DATA, R-X33 in `..._4C-existing-07.md`): none of the 100 tables is a runtime cap, width, floor or hidden profile default (every owner is a test file), so R-U13X, R-HD97, R-MEAS, R-POLL, R-RETRY, R-TRUNC, R-PATH, R-DENY, R-LANG, R-OVH, R-W9, R-STAT, R-576 and R-87 change no row. R-576 (no word list in `src/`) concerns `src/` only: the English and Vietnamese tokens of rows 35, 36, 53, 54, 58-60, 63, 68, 78, 89 are test fixtures, never read by runtime code (an AST import check found 0 `src`, `scripts` or tool-runtime importers of any of the 64 owner modules; see Method). The orphan-table family (`4C-existing-01` rows 8, 74; `4C-existing-03` row 25; `4C-existing-04` row 17; `4C-existing-06` row 77) was applied to row 36.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable` (each table is a test fixture, test double, expectation table or test-gate vocabulary), so no producer chain or override test is owed.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line and digest below are the manifest's own.
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed.
- No `image_correction` import probe (heavy import avoided); no pytest run, no mutant, no network, no provider call.

## Method and measured results (scratch `.tmp/t4d02/`, project `.venv` CPython 3.12, stdlib `ast`, `re`, `json` only; deleted at handoff)

- **Line and key check:** a script printed the AST statement at each manifest line: 100 of 100 found (0 `NOT FOUND`); the statement is the named table in every row.
- **Import check (executable entry points):** for the 64 owner modules, every `from ... import`/`import` of the module stem was searched over `src`, `tests`, `scripts`, `tools`. Result: 0 importers in `src`, `scripts` or tool runtime code. The only non-test-tree hits were `scripts/retrieval_eval/vl_embed_*.py` importing their own relative `.vl_embed_plan` (a different module from `tests/support/vl_embed_plan.py`, which itself imports the script module; the arrow points from test to script). `support/ocr_front_probe.py` has 0 importers but is run as a subprocess by `unit/test_ocr_supervisor.py:816`.
- **Reader count (AST Name/Attribute loads in the owner module plus loads in importing modules), 100 names:** 99 have at least one reader; **1 has none**: row 36 `ENGLISH_TAGS` (0 own loads, 0 loads elsewhere; the whole-tree word search over `src`, `tests`, `scripts`, `tools`, `docs`, `configs` finds only the definition `count_qualification_doubles.py:62`; not in any `__all__`). Sweep of the 22 module-level names of that owner: only `ENGLISH_TAGS` has at most one whole-tree word hit.
- **Cap-like numeric sites inside the 100 statements (AST: keyword or dict key containing max/min/limit/timeout/bytes/size/seconds/floor/divisor/side/margin/tolerance and a numeric constant):** 25 sites in 11 rows (12: 6, 21: 1, 22: 1, 23: 1, 25: 1, 37: 1, 55: 9, 56: 1, 57: 1, 67: 1, 73: 2). All 25 are fixture values or mock facts (class `test-only`); none is a source clamp. The 100 owner files outside those statements were not scanned for cap-like sites (`unmeasured`; test bodies carry thousands of fixture numbers and none reaches `src`).
- **Tables that name runtime fields (rows 33, 34):** `CEILING_FREE_INT_FIELDS` has 379 rows (379 unique; 38 optional, 341 required), `CAPPED_INT_FIELDS` has 16 rows (16 unique; widths `SQLITE_COUNT_LIMIT_MAX` 7, `UINT32_MAX` 4, `INT32_MAX` 3, `CONCEPT_WIRE_TEXT` 2), 0 overlap; all 395 (module, class, field) triples resolve to a class with that annotated field in `src/image_correction/<module>.py` (AST, 0 unresolved). The manifest `entries` (617, 30) is the scanner's count, not the row count; its counting rule is `unmeasured` and does not change a class.
- **Pin-by-copy check (the brief's special question):** the tables that restate a runtime value were each read at the comparison site. A copy is a finding only where a source change would pass silently. Result: 1 finding class (C1 below) plus 3 non-silent copies and 2 in-test duplicates, listed after the table.

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

Check (scratch `census.py`, deleted): the 100 table rows against the 100 manifest rows: key, line and digest prefix equal for 100 of 100; prior status of every row is `unregistered`.

| Prior status | Final class | Rows |
| --- | --- | ---: |
| unregistered | test-only | 99 |
| unregistered | defect | 1 (row 36, orphan fixture constant) |
| unregistered | configurable, protocol-bound, artifact-bound, safety-bound, pending | 0 |
| total | | 100 (manifest rows 100) |

Unregistered sites (cap-like numbers inside the 100 statements, counted by script): 25 = test-only 25, defect 0, pending 0 (rows listed in Method).

## Shared reasons

- **T1** test-gate vocabulary: a name set or schema of a ratchet scanner or registry that only tests import; the scanner reads source syntax, runtime code never imports it. Class `test-only` (test-only schema).
- **T2** labelled test double of an external server or of a repository seam; the module docstring or its name says test-only, and an isolation test or the import check shows no runtime importer.
- **T3** fixture or expected value (identifier, digest of repeated characters, dummy key, prompt, profile or request body) fed to the code under test; class `test-only`.
- **T4** parametrisation or property-test vocabulary (`pytest.mark.parametrize`, `hypothesis` strategies) that only the module's own tests read.
- **T5** expectation table compared with the real source or settings by exact equality, so a source change fails the test loudly (it does not hide a change).

## Rows (one row per occurrence)

| Key and ordinal | Line, digest | Prior | Actual consumer and governing contract | Class | Reason, evidence, next action |
| --- | --- | --- | --- | --- | --- |
| 0 support/le_cap_scan.py::BOUND_KEYWORDS #1 | 29 `3bf7bfec` | unregistered | `le_cap_scan.py:135` (`kw.arg in {CAP_KEYWORD, MAXIMUM_KEYWORD, *BOUND_KEYWORDS}`), `support/bound_scan.py` | test-only | T1. Keyword spellings the cap scanner counts (structural AST names, no natural-language word). Coverage limit, not a defect: a cap spelled with another keyword is not seen by this scanner (sibling scanners `bound_scan.py`, `ceiling_compare_scan.py` cover other forms; unmeasured here) |
| 1 support/le_cap_scan.py::CAP_KEYWORD #1 | 22 `7d4e49f7` | unregistered | `le_cap_scan.py:46,135` | test-only | T1 (the keyword `le`) |
| 2 support/le_cap_scan.py::MAXIMUM_KEYWORD #1 | 27 `039f8a7f` | unregistered | `le_cap_scan.py:135`, `support/bound_scan.py` | test-only | T1 |
| 3 support/le_cap_scan.py::POSITIONAL_CAP_CALLEES #1 | 28 `416f97b7` | unregistered | `le_cap_scan.py:55,137` | test-only | T1 (positional `Le(x)` callee) |
| 4 support/literal_table_scan.py::ACTIONS #1 | 31 `e81143a3` | unregistered | `unit/test_src_no_literal_tables.py` (registry action check) | test-only | T1: action vocabulary of the literal-table registry (`keep`, `remove` per class); a test-only schema |
| 5 support/literal_table_scan.py::ROW_FIELDS #1 | 38 `8973ab53` | unregistered | `unit/test_src_no_literal_tables.py`, `unit/test_bound_scope_ratchet.py` | test-only | T1: required column set of a registry row |
| 6 support/merged_vlm_double.py::Behaviour #1 | 22 `d3a1c0d4` | unregistered | `merged_vlm_double.py:47,48,80` (script and default annotations of the double) | test-only | T2: modes of the merged-VLM double (`oracle`, `wrong`, `outage`, `malformed`) |
| 7 support/merged_vlm_double.py::MergedVlmDouble.default #1 | 48 `260ffef7` | unregistered | dataclass field default read by the double's reply path; 16 importing test modules build the double | test-only | T2: default behaviour `oracle` is a test setting of a labelled double, not a runtime default |
| 8 support/model_text.py::FIXTURE_READER #1 | 20 `87ffe7c5` | unregistered | `model_text.py:24` (default argument `identity=`) | test-only | T3: reader identity `local` / `fixture-reader` |
| 9 support/model_text.py::FIXTURE_WRITER #1 | 19 `240ca6d0` | unregistered | 5 test modules (`test_a3_synthesized_placement`, `test_auto_reference_stage`, `test_auto_reference_synthesis`, `test_merged_vlm_prompt_enhancer`, `test_vlm_selection`) | test-only | T3: writer identity `local` / `qwen35-2b`, the model alias of the committed 8 GB profile used as a fixture |
| 10 support/network_guard.py::_PAIR_FUNCTIONS #1 | 29 `ed4b1ed2` | unregistered | `network_guard.py:39` (frame function names exempt from the socket guard) | test-only | T1/T2: test-process socket guard; names of two CPython socketpair helpers |
| 11 support/ocr_front_probe.py::FAKE #1 | 30 `1e93b90f` | unregistered | `ocr_front_probe.py:65`; the probe is a subprocess script launched by `unit/test_ocr_supervisor.py:816` (0 importers) | test-only | T2: path of `support/fake_ocr_worker.py`; entry point checked, not an orphan |
| 12 support/qualification.py::TEST_FIXTURE_PLAN #1 | 5 `f1e6e603` | unregistered | `qualification.py:45` (`TEST_QUALIFICATION`) into `QualificationFixturePlan` (`src/image_correction/qualification_settings.py:39-60`: 17 required fields, no default, validator refuses floors at or above 1 and divisors at or below 2); 9 test modules | test-only | T3. The 6 numeric values (8, 0.5, 0.2, 4, 16, 2) are explicit test-owned profile values, a non-default witness of a required-field model; the source holds no copy of them |
| 13 support/reviewed_fork_profile.py::JUDGE_READER_FORK_LEAVES #1 | 74 `8a6159b6` | unregistered | `reviewed_fork_profile.py:106,116`: sets exactly these 3 profile leaves in a deep copy, then refuses (`:116-117`) if any other leaf changed | test-only | T2/T5: labelled test-only fork variant; the profile validators (docstring `:92-95`) tie the three leaves, so a source change fails loudly |
| 14 support/runtime_settings_dicts.py::REQUIRED_SERVICE_KEYS #1 | 17 `59865155` | unregistered | `runtime_settings_dicts.py:24` (copies 3 keys of the dev profile dict) | test-only | T3: key names of the committed profile; a missing key raises `KeyError` |
| 15 support/runtime_settings_dicts.py::_DEV_PROFILE #1 | 16 `96d1c46b` | unregistered | `runtime_settings_dicts.py:23` (`yaml.safe_load` of `configs/dev.yaml`) | test-only | T3: repository path under the root, read only |
| 16 support/source_root.py::REPOSITORY_SOURCE #1 | 8 `a86b70a3` | unregistered | `source_root.py:19` (fallback when no source root is configured); 15 importers | test-only | T3: repository `src` path |
| 17 support/vl_binding_history.py::NEW_MANAGED #1 | 48 `36c8da49` | unregistered | `vl_binding_history.py:73`: `assert {key: embedding[key] ...} == NEW_MANAGED` on the committed profile | test-only | T5: history table of the pre-560 digest pins (docstring `:1-14`); copies the committed managed-embedding values (revision `9f2f7e71...`, snapshot path, dtype) and asserts equality, so a profile change fails loudly (not silent). Drift-by-copy noted as N1 below |
| 18 support/vl_binding_history.py::OLD_MANAGED #1 | 35 `12b88789` | unregistered | `vl_binding_history.py:74,98` (`embedding.update(OLD_MANAGED)`) | test-only | T5: the older 0.6B binding put back to reproduce earlier digest pins; revision `97b0c614...` is a historical fixture value |
| 19 support/vl_embed_plan.py::CONFIRM #1 | 17 `a6a94e4c` | unregistered | `unit/test_vl_embed_extension.py` (14 uses) | test-only | T3: concept ids of the extension block of the committed example plan data |
| 20 support/vl_embed_plan.py::tag #1 | 14 `94075837` | unregistered | `vl_embed_plan.py:15` builds `QUERIES`; read by `unit/test_vl_embed_eval.py:24`, `unit/test_vl_embed_extension.py:21` | test-only | T3: `mix:` tag grammar restated from `scripts/retrieval_eval/vl_embed_queries.py:25` (`mix_family`); a prefix change makes the fed rows fail the script's own validator. Not a `src/` word list (R-576 does not apply) |
| 21 support/vlm_backend_doubles.py::SGLANG_MODELS_BODY #1 | 67 `649f8d6b` | unregistered | `vlm_backend_doubles.py:107` (`/v1/models` reply); 4 importers | test-only | T2: SGLang v0.5.20 reply shape; `max_model_len` 28672 mirrors `configs/dev.yaml:126` `context_size` by value; 0 `src` readers of `max_model_len` (Grep: no match), so nothing is pinned |
| 22 support/vlm_backend_doubles.py::SGLANG_SERVER_INFO_BODY #1 | 59 `c23eaa45` | unregistered | `vlm_backend_doubles.py:108` (`/server_info`) | test-only | T2 (`tp_size` 1, `version` 0.5.20 fixture) |
| 23 support/vlm_backend_doubles.py::VLLM_MODELS_BODY #1 | 28 `a8d1733a` | unregistered | `vlm_backend_doubles.py:101` (`/v1/models`) | test-only | T2 (vLLM v0.30.0 `ModelCard` shape, `max_model_len` 28672 as row 21) |
| 24 support/vlm_chat_mocks.py::ChatRuntimeName #1 | 41 `919ffac2` | unregistered | `vlm_chat_mocks.py:89` (profile field type) | test-only | T2: the two mocked runtimes (`vllm`, `sglang`) |
| 25 support/vlm_chat_mocks.py::SGLANG_PROFILE #1 | 105 `449b80ee` | unregistered | `unit/test_vlm_chat_mock_contract.py`, `unit/test_qwen_sglang_prompt_contract.py` | test-only | T2: emulates pinned SGLang 0.5.20 (docstring `:1-25`: `repetition_penalty` in (0, 2], `top_k` 0 refused). `repetition_penalty_maximum=2.0` is the external server's limit as a test assumption; the source range is `(0.0, inf)` (`vlm_gateway.py:109`), so the mock does not copy a source cap. Isolation: docstring says no source module may import it |
| 26 support/vlm_chat_mocks.py::VLLM_PROFILE #1 | 97 `7f3f4d99` | unregistered | `unit/test_vlm_chat_mock_contract.py` (11 uses) | test-only | T2 (vLLM v0.30.0 profile; `repetition_penalty_maximum=None`) |
| 27 support/vlm_chat_mocks.py::_COMMON_FIELDS #1 | 62 `a99b2237` | unregistered | `vlm_chat_mocks.py:99,107` (declared request fields of both profiles) | test-only | T2: 17 request field names the mock accepts |
| 28 unit/audit_provider_rig.py::PROVIDERS #1 | 52 `e493ccc7` | unregistered | `unit/test_cloud_audit_features.py`, `test_cloud_audit_lifecycle.py`, `test_cloud_audit_service.py` | test-only | T4: cloud audit providers (`claude`, `gemini`); a subset copy of `PROVIDER_IDS` (see N2) |
| 29 unit/auto_reference_doubles.py::LEDGER_SHA #1 | 76 `11887ca4` | unregistered | `unit/test_auto_reference_client.py` (3 uses) | test-only | T3 (`"b" * 64`, a SHA-256-shaped digest of repeated characters) |
| 30 unit/auto_reference_doubles.py::Ref.concept_state #1 | 131 `a4736dea` | unregistered | dataclass default of the `Ref` double; 37 test modules build `Ref` | test-only | T2/T3 (`active`) |
| 31 unit/auto_reference_doubles.py::Ref.transfers #1 | 120 `bf3330a6` | unregistered | same `Ref` double | test-only | T2/T3 (`frozenset({"geometry"})`) |
| 32 unit/auto_reference_doubles.py::ScriptedJudge.default_consistency #1 | 596 `69345c44` | unregistered | `ScriptedJudge` double, 13 importing modules | test-only | T2 (`consistent`) |
| 33 unit/ceiling_free_int_fields.py::CAPPED_INT_FIELDS #1 | 397 `5ec07ff4` | unregistered | `unit/test_int_ceilings.py` (`test_width_bounded_int_field_accepts_its_width_and_refuses_one_more`); width names resolve through `_WIDTHS`, which imports `MAX_WIRE_TEXT_CHARACTERS`, `INT32_MAX`, `UINT32_MAX`, `SQLITE_COUNT_LIMIT_MAX` from `src` | test-only | T5. Names fields, never a width value: the widths are imported, not copied (measured: 16 rows, 16 of 16 triples resolve in `src`). Not a pin-by-copy finding. Coverage note: a new width-capped field is tested only if added here |
| 34 unit/ceiling_free_int_fields.py::CEILING_FREE_INT_FIELDS #1 | 10 `590492aa` | unregistered | `unit/test_int_ceilings.py` (two parametrised tests: no `Le`/`Lt`, floor kept, huge values accepted, `None` refused unless optional) | test-only | T5: 379 rows, 379 of 379 triples resolve in `src` (Method). Same coverage note as row 33; no value is copied |
| 35 unit/count_qualification_doubles.py::ENGLISH_SIGNATURES #1 | 61 `c5ebc469` | unregistered | `:401` default argument; 6 test modules | test-only | T3 (language signature set `{{"en"}}` fed to the code under test) |
| 36 unit/count_qualification_doubles.py::ENGLISH_TAGS #1 | 62 `33d416a4` | unregistered | **none**: 0 loads in the owner module, 0 loads in any importer, 0 other hits in `src`, `tests`, `scripts`, `tools`, `docs`, `configs` | defect | Orphan fixture constant (orphan family, as `4C-existing-01` rows 8, 74). Wrong result: a dead table in a shared double module suggests a tag fixture that no test uses, and nothing checks it. No runtime effect (a test file). Repair (4E): delete `count_qualification_doubles.py:62`; or wire it to the test that needs it. Severity P3. Sweep: the other 21 module-level names of the same file each have at least 2 whole-tree hits; no other row of that owner is in another slice (manifest search) |
| 37 unit/count_qualification_doubles.py::LOCAL_COUNT_VLM #1 | 294 `a3d1e152` | unregistered | `:320` (`document.setdefault("local_vlm", dict(LOCAL_COUNT_VLM))`) | test-only | T3: local VLM block of a route document (`timeout_seconds` 120.0 is a fixture value) |
| 38 unit/count_qualification_doubles.py::REPORT_SHA256 #1 | 57 `677da58d` | unregistered | `:404,:426` (report digest of the route fixture) | test-only | T3 (`"a" * 64`) |
| 39 unit/count_qualification_doubles.py::ROUTE_NONE #1 | 283 `bee05a6f` | unregistered | `unit/test_count_qualification.py`, `unit/test_count_routes.py` | test-only | T3: the `route: none` document (relative-count method `unverified`, no `sam`, no `local_vlm`; comment cites decision 659) |
| 40 unit/count_qualification_doubles.py::ROUTE_SHA256 #1 | 58 `40264b7c` | unregistered | `:405` | test-only | T3 (`"b" * 64`) |
| 41 unit/count_qualification_doubles.py::ScriptedVerifier.provider_id #1 | 144 `e591b53f` | unregistered | the `ScriptedVerifier` double; 9 importing modules | test-only | T2 (`qwen`, the verifier's id; the word is a test provider label) |
| 42 unit/gemini_edit_rig.py::EDIT_MODE #1 | 35 `d62f187e` | unregistered | `gemini_edit_rig.py:68,166` (default `mode=`) | test-only | T3 (`edit`) |
| 43 unit/gemini_vlm_fixtures.py::MODE #1 | 28 `bf1a93ea` | unregistered | `gemini_vlm_fixtures.py:118,188`; `unit/test_gemini_vlm_ledger.py`, `test_gemini_vlm_manifest.py` | test-only | T3 (`generate`) |
| 44 unit/generation_acceptance_doubles.py::COUNT_ITEMS #1 | 165 `aa816ce8` | unregistered | `generation_acceptance_doubles.py:181` (default argument `items=`) | test-only | T3: three (kind, text) count items (`horses`) |
| 45 unit/generation_acceptance_doubles.py::LISTED_GATE #1 | 80 `2ddadbb0` | unregistered | `unit/generation_pipeline_doubles.py`, `test_dino_identity_client.py`, `test_generation_acceptance.py`, `test_generation_verification_escalation.py` | test-only | T3: a `GenerationCountGate` listing `local` and `claude` (non-default `attesting_providers` witness) |
| 46 unit/generation_pipeline_doubles.py::COLORS #1 | 86 `9303d115` | unregistered | `generation_pipeline_doubles.py` (5 uses), `unit/test_generation_pipeline_gemini.py` | test-only | T3/T4 (6 colour words generate prompts) |
| 47 unit/ledger_fold_shapes.py::EDIT10 #1 | 35 `764983e4` | unregistered | `unit/test_fold_order_replay.py`, `unit/test_ledger_fold.py` | test-only | T3: fold-shape rows (kind, span, change kind, negation flag, links) |
| 48 unit/ledger_fold_shapes.py::EDIT10_V22_VERB #1 | 75 `bed11c10` | unregistered | `unit/test_fold_order_check.py`, `test_fold_order_replay.py`, `test_ledger_fold.py` | test-only | T3 |
| 49 unit/ledger_fold_shapes.py::EDIT9 #1 | 44 `190f00c0` | unregistered | `unit/test_fold_order_replay.py`, `test_ledger_fold.py` | test-only | T3 |
| 50 unit/ledger_fold_shapes.py::GENERATION #1 | 92 `ece094ba` | unregistered | `unit/test_fold_order_replay.py`, `test_ledger_fold.py`, `test_ledger_fold_classes.py` | test-only | T3 |
| 51 unit/legacy_powershell.py::POWERSHELL_PIPE_ENCODING #1 | 28 `5c492f78` | unregistered | `legacy_powershell_acl_reader.py`, `legacy_powershell_acl_writer.py`, `test_powershell_path_transport.py`, `test_windows_acl_writer.py` | test-only | T2: encoding (`ascii`) of the legacy Windows PowerShell pipe emulated by the test helper |
| 52 unit/legacy_powershell.py::POWERSHELL_PIPE_ERRORS #1 | 32 `a3ad1bd2` | unregistered | same four modules | test-only | T2 (`replace`) |
| 53 unit/merged_vlm_service_doubles.py::EDIT_PROMPT #1 | 88 `80a362ef` | unregistered | `unit/test_merged_vlm_plan_authority.py` (the owner module itself loads it 0 times) | test-only | T3: Vietnamese edit prompt kept verbatim (CLAUDE.md section 1: multilingual fixture) |
| 54 unit/merged_vlm_service_doubles.py::GEN_PROMPT #1 | 89 `e3501afb` | unregistered | 8 test modules (`test_merged_vlm_service`, `test_claude_arm_service`, ...) | test-only | T3 (`a red cat`) |
| 55 unit/merged_vlm_service_doubles.py::SETTINGS #1 | 65 `87ea214d` | unregistered | `merged_vlm_service_doubles.py:107` (`MergedVlmSettings.model_validate({**SETTINGS, **updates})`); `test_merged_vlm_assembly`, `test_merged_vlm_generation_wiring`, `test_merged_reference_leak` | test-only | T3. Explicit profile fixture; 9 cap-like numbers (1, 6.0, 9.0, 8, 600, 160, 24, 15.0, 512) are validated by the real model at every use, so a source change fails loudly. Duplicate: `LEAK_SPAN = 24` (`:87`) restates `reference_leak_min_span_bytes` inside the test module (N3) |
| 56 unit/merged_vlm_service_doubles.py::SUMMARY #1 | 335 `cfef10af` | unregistered | `test_merged_vlm_gate_wiring.py`, `test_r3_e2e_preflight.py` | test-only | T3: `RetrievalSummary` ok (sent 1, seconds 0.5) |
| 57 unit/merged_vlm_service_doubles.py::UNBOUND #1 | 344 `31b935b1` | unregistered | `test_merged_vlm_gate_wiring.py`, `test_count_entities_plumbing.py` | test-only | T3: failed summary with failure `identity_unbound` |
| 58 unit/number_forms.py::_IRREGULAR_ORDINAL #1 | 17 `907fe9f8` | unregistered | `number_forms.py` (own ordinal builder; 1 importing module) | test-only | T3: English ordinal oracle of a test helper, never imported by `src` (R-576 concerns `src/`) |
| 59 unit/number_forms.py::_TENS #1 | 14 `15be3145` | unregistered | same helper | test-only | T3 |
| 60 unit/number_forms.py::_UNITS #1 | 9 `1944cadc` | unregistered | same helper; `unit/test_count_agreement_rule.py` | test-only | T3 |
| 61 unit/out_of_region_fixtures.py::PROMPT #1 | 46 `859fceae` | unregistered | `unit/test_out_of_region_pipeline.py` | test-only | T3 (`Fix item`) |
| 62 unit/out_of_region_fixtures.py::_THIRD #1 | 64 `b8950524` | unregistered | `out_of_region_fixtures.py:79` | test-only | T3 |
| 63 unit/reviewed_placement_fixtures.py::TEST_GUARD #1 | 60 `04035b05` | unregistered | `reviewed_placement_fixtures.py:255` (`semantic_guard=`); 8 test modules | test-only | T3: a `PlacementSemanticGuardSettings` with `supported_languages=("en",)`, an explicit labelled profile value; `src` holds no such default (required field) |
| 64 unit/route_a_doubles.py::ORIGINAL_SHA #1 | 49 `625ff6dc` | unregistered | `test_generation_concept_selection.py`, `test_route_a_pipeline.py` | test-only | T3 (`"a" * 64`) |
| 65 unit/route_a_doubles.py::SHA #1 | 52 `1329207f` | unregistered | `route_a_doubles.py:145-148` | test-only | T3 (`"b" * 64`) |
| 66 unit/test_a2_integration_seams.py::_LEGACY_GOLD #1 | 164 `9e2a4b09` | unregistered | the same module (2 loads) | test-only | T3: a legacy gold record |
| 67 unit/test_a2_quote_offsets.py::unicode_text #1 | 31 `14b43383` | unregistered | the same module (3 loads, `hypothesis` strategy; `max_size=24`) | test-only | T4 |
| 68 unit/test_accepted_alternative_counts.py::ENTITIES #1 | 43 `694343cd` | unregistered | same module (5 uses); `unit/test_count_rescoring.py` imports it | test-only | T3 (`cups`) |
| 69 unit/test_artifact_publish_race.py::_PUBLISH_PRIMITIVES #1 | 41 `9cd2d00e` | unregistered | `:96` loop over the 3 OS publish primitives patched by the race test | test-only | T4 |
| 70 unit/test_attest_listing_paths.py::ESCALATION_REFUSAL #1 | 59 `026cad97` | unregistered | `:84` (`pytest.raises(..., match=ESCALATION_REFUSAL)`) | test-only | T3: expected refusal text of a profile validator; a text change in `src` fails the test loudly |
| 71 unit/test_attestation_listing_resolve.py::SITES #1 | 127 `a1bd72cc` | unregistered | `:142,:156` parametrisation of 10 settings builders | test-only | T4 |
| 72 unit/test_audit_failure_capture.py::ALLOWED_CATEGORIES #1 | 45 `c2ec4f7e` | unregistered | `:453` (`assert label.category in ALLOWED_CATEGORIES`) | test-only | T4/T5 with a finding: the 4 values restate `AuditReplyCategory` (`src/image_correction/audit_reply_failure.py:38`) by value (finding C1) |
| 73 unit/test_audit_plan_count.py::_LOWER #1 | 166 `5766c68d` | unregistered | same module (2 loads; `hypothesis` text strategy, `min_size=1`, `max_size=10`) | test-only | T4 |
| 74 unit/test_audit_receipt_binding.py::PROVIDERS #1 | 52 `ffc64049` | unregistered | `:109,:110` (two stacked `parametrize`) | test-only | T4. Restates `PROVIDER_IDS` (`src/image_correction/vlm_provider_ids.py:35`) by value (N2) |
| 75 unit/test_audit_receipt_binding.py::STAGES #1 | 516 `6b0ea40d` | unregistered | `:520` (`st.sampled_from(STAGES)`); oracle `producible` is written independently | test-only | T4. The 5 stage names equal `STAGE_*` in `audit_receipt.py:62-66`; the extra `x` is an invalid-stage probe (N2) |
| 76 unit/test_audit_reply_failure_codes.py::GEMINI_KEY_SHAPE #1 | 32 `5d3d583b` | unregistered | same module (1 load) | test-only | T3: an owned dummy key shape ("AIza" + dummy text), never a real credential (CLAUDE.md section 6: tests use owned dummies) |
| 77 unit/test_audit_reply_failure_codes.py::TEXT #1 | 33 `8adb5747` | unregistered | same module (9 loads) | test-only | T3 |
| 78 unit/test_auto_bundle_outlives_job.py::AO_TU_THAN #1 | 488 `c5353484` | unregistered | same module (2 loads) | test-only | T3: Vietnamese concept `áo tứ thân` kept verbatim (CLAUDE.md section 1) |
| 79 unit/test_auto_bundle_v3.py::OTHER_POOL #1 | 53 `48bf1ef0` | unregistered | same module (4 loads) | test-only | T3 (`"b" * 64` pool id) |
| 80 unit/test_auto_bundle_v3.py::POOL #1 | 52 `224e29bb` | unregistered | same module (11 loads) | test-only | T3 (`"a" * 64`) |
| 81 unit/test_auto_bundle_v3_service.py::OTHER_POOL #1 | 49 `48bf1ef0` | unregistered | same module (3 loads) | test-only | T3; same digest as row 79 (identical statement in a sibling module) |
| 82 unit/test_auto_bundle_v3_service.py::POOL #1 | 48 `224e29bb` | unregistered | same module (8 loads) | test-only | T3; same digest as row 80 |
| 83 unit/test_auto_bundle_v3_service.py::QUERY #1 | 50 `ea68ce7a` | unregistered | same module (4 loads) | test-only | T3 (`unrelated landmark`) |
| 84 unit/test_auto_reference_atk_table.py::_MODULES #1 | 432 `36e7d3c1` | unregistered | `:442` (`_MODULES.get(alias, ...)`) | test-only | T4: alias to test-module name map of an attack-table test |
| 85 unit/test_auto_reference_audit.py::CANDIDATE #1 | 34 `944bdcc7` | unregistered | same module; `unit/test_auto_reference_use_guard.py` | test-only | T3: inline PNG fixture |
| 86 unit/test_auto_reference_audit.py::SOURCE #1 | 33 `fb0698fb` | unregistered | same module (1 load) | test-only | T3 |
| 87 unit/test_auto_reference_client.py::AUTHORIZATION #1 | 49 `3ab39058` | unregistered | same module (5 loads) | test-only | T3: `Bearer` header from `DUMMY_KEY`, an owned dummy |
| 88 unit/test_auto_reference_client.py::FACETED #1 | 681 `4d0bd3b9` | unregistered | same module (3 loads) | test-only | T3 |
| 89 unit/test_auto_reference_client.py::KEYWORDS #1 | 95 `ec5e8699` | unregistered | same module (3 loads) | test-only | T3: request keyword pairs (`red hat`, `cat`) fed to the client; not a `src` list |
| 90 unit/test_auto_reference_client.py::REQUEST #1 | 96 `eb14ef5a` | unregistered | same module (10 loads) | test-only | T3 |
| 91 unit/test_auto_reference_dispatch_cost.py::GRID #1 | 173 `5f1d4fb8` | unregistered | `:206` (`parametrize("state", GRID)`) | test-only | T4: 5 authorization states exercised; the strings occur in no `src` file (Grep of `revoked_owner`, `revoked_blob`, `authorization_gone`: 0 matches), so they name test scenarios, not a source vocabulary |
| 92 unit/test_auto_reference_linearization.py::EVENTS #1 | 613 `cc96b1ff` | unregistered | `:724,:736` | test-only | T4 (`cancel`, `close`, `purge`, `parent`) |
| 93 unit/test_auto_reference_linearization.py::POINTS #1 | 614 `d084316c` | unregistered | `:628,:724,:735` | test-only | T4 (`before`, `check`, `invoke`) |
| 94 unit/test_auto_reference_off_golden.py::_A1_IDENTITIES #1 | 847 `55e366a2` | unregistered | `:869,:871` (asserts the recomputed profile digest and the declared pre-A1 digest equal this fixture) | test-only | T5: reads `tests/fixtures/audit_a1_profile_identity.json`; a profile change fails loudly |
| 95 unit/test_auto_reference_reader_inventory.py::EXPECTED_SEAMS #1 | 111 `79b9f709` | unregistered | `:346-347` (`assert thread_seams(trees) == EXPECTED_SEAMS`), `:358` | test-only | T5: exact two-way equality with the AST thread-seam inventory of `src`; an added or removed seam fails (not silent) |
| 96 unit/test_auto_reference_reader_inventory.py::GATE_EXPECTED #1 | 57 `da152f91` | unregistered | `:83` (`GATE_NAMES`), `:346` (`gate_sites(trees) == GATE_EXPECTED`) | test-only | T5 (same equality contract) |
| 97 unit/test_auto_reference_reader_inventory.py::PRODUCER_EXPECTED #1 | 132 `52f3adc9` | unregistered | `:419` (`test_every_producer_reference_is_inventoried`) | test-only | T5 |
| 98 unit/test_auto_reference_reader_inventory.py::RELEASE_BUFFER_EXPECTED #1 | 176 `ae0bc457` | unregistered | `:314` release-buffer inventory comparison | test-only | T5 |
| 99 unit/test_auto_reference_reader_inventory.py::RELEASE_METHODS #1 | 174 `65abb54f` | unregistered | `:361` (`test_release_recipe_exposes_no_byte_returning_method`), `:315` | test-only | T5: the 5 allowed methods of the release recipe |

## Findings

**D1 (defect, P3, row 36):** `ENGLISH_TAGS` is an orphan fixture constant (above). Siblings with the same owner by slice: none (all `count_qualification_doubles.py` rows are in `4D-tests-02`: rows 35-41). Sibling orphans in this slice: 0 of 99 (reader count over all 100 names). Orphans in other slices: `unmeasured` (this 0-reader scan ran over this slice's 100 names only); next check: the same script over each slice's names. Repair has no config field (a deletion); no profile or refusal test is owed.

**Pin-by-copy review (test restates a runtime value instead of importing it):**

| ID | File:line | Copies | Silent on source change? | Verdict |
| --- | --- | --- | --- | --- |
| C1 | `unit/test_audit_failure_capture.py:45` (row 72) | the 4 values of `AuditReplyCategory` (`audit_reply_failure.py:38`) | **Removal of a category is silent** (a subset check, `:453`); an added category fails | Finding (P3, coverage). Repair (4E): compare with `typing.get_args(AuditReplyCategory)` by equality, or assert the emitted set equals it |
| N1 | `support/vl_binding_history.py:35,48` (rows 17, 18) | committed managed-embedding revision, path, dtype | No: `:73` asserts equality with the profile, a change fails | Not a finding (history table of older pins) |
| N2 | `unit/test_audit_receipt_binding.py:52,516`, `unit/audit_provider_rig.py:52` (rows 74, 75, 28) | `PROVIDER_IDS` (`vlm_provider_ids.py:35`), `STAGE_*` (`audit_receipt.py:62-66`) | A renamed value fails (explicit literals are fed to the code); an added provider or stage is never sampled | Coverage gap only, not a silent pass; optional 4E: build the lists from the source constants |
| N3 | `unit/merged_vlm_service_doubles.py:87` vs `:73` (row 55) | `LEAK_SPAN = 24` and `reference_leak_min_span_bytes: 24` in one module | Test-internal duplicate, not a source copy | Nit; derive one from the other |
| N4 | `support/vlm_backend_doubles.py:39,77` (rows 21, 23) | `context_size` 28672 of `configs/dev.yaml:126` as `max_model_len` | Nothing reads `max_model_len` in `src` (0 matches) | Not a finding (served-metadata fixture shape) |
| N5 | rows 95-99, 33, 34, 94 | expected inventories and field-name tables | No: exact equality or parametrised field resolution; widths are imported (`test_int_ceilings.py:113-126`, `_WIDTHS`) | Not a finding (a ratchet by design) |

## Class sweep (for each defect, sibling sites with the same owner, by slice ID)

| Defect | Siblings |
| --- | --- |
| D1 `count_qualification_doubles.py::ENGLISH_TAGS` | same owner: rows 35, 37-41 of `4D-tests-02` (reader count 1 or more each, class `test-only`); no row of that owner in another slice |
| C1 one-sided copy of a `Literal` vocabulary (not a manifest defect) | same bug class in `4D-tests-02` rows 74, 75, 28 (N2, additions only); other slices `unmeasured` |

## Handoff

- **Current status:** slice 4D-tests-02 classified: 100 of 100 rows with one class, 0 pending; census 99 `test-only`, 1 `defect` (row 36, orphan fixture constant), 0 configurable, 0 protocol-bound, 0 artifact-bound, 0 safety-bound (counted by script). 25 cap-like in-statement sites, all `test-only`. One coverage finding C1 and four non-silent copies recorded. Evidence in this file only; no source, test or registry change; scratch `.tmp/t4d02/` deleted.
- **What was already done:** every row read at source with its consumer; AST checks of 100 statements, 64 owner-module importers (0 runtime importers), 100 reader counts, 395 table triples against `src`, 25 in-statement numeric sites, and a whole-tree orphan sweep of the one owner with a defect.
- **What the next agent must do:** registry slice: admit the 99 `test-only` keys with reason T1-T5 and file the one `defect` (row 36) for deletion; 4E: delete `ENGLISH_TAGS`, fix C1 by comparing with `get_args(AuditReplyCategory)`, optionally N2 and N3. Readers: run the 0-reader scan over the other `4D-tests-*` slices; run the cap/table witness and the focused sets when `tests/support/` is released.
- **What must not be repeated:** the line check, importer check, reader count and `CEILING_FREE_INT_FIELDS` resolution (unchanged source); the witness and focused sets stay `not_run` until `tests/support/` is released.
