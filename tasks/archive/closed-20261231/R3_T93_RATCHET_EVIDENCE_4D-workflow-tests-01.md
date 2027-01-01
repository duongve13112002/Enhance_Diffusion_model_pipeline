> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T93-RATCHET evidence, slice 4D-workflow-tests-01 (cluster C25, R-261)

**PM rulings (2026-11-24 08:2x):** N1: row 18 `PROFILE_TABLE` stays `test-only`: it asserts equality with the loaded profile, so a profile change fails loudly (R-COPY: defect only when a source change stays invisible). N3: row 8 `ENTRYPOINTS` is `defect` P3 under R-SCOPE: a hand list of config files lets a new file with `trusted_extra_principals` escape the check; repair in 4E turn E23 (derive the list from the files that carry the key). Row 40 `TABLE`: `defect` P3 accepted (R-COPY), repair E23. Census after rulings: 98 `test-only`, 2 `defect`. Slice 4D-workflow-tests-02 F1 (CI runs 10 of 60 tool test modules) is repaired in E22.

Reader: Claude Sonnet 5.5, read-only (decision 694), one pass, 2026-11-24. Manifest `tasks/R3_T93_RATCHET_SLICES.json` SHA-256 `5dafc6a0ba68aed5b1dce70bd0b1e35da349588bb87b06b26d7d7795186202bb` (re-hashed this turn with `sha256sum`: equal to the frozen value; file not edited). Assigned 100, completed (one class) 100, pending 0. Measured by script: all 100 rows have status `unregistered`, prior reason `null`, ordinal 1 (0 `dead`, so no dead-key search was owed); the entry counts of the 100 rows sum to 1,387. Keys drop `tools/agent-workflow/tests/`; "loads" are AST `Name` loads of the name in its owner module; the digest column is the first 8 hex characters of the manifest digest. No source, test, tool or registry change. Parallel slice 4D-workflow-tests-02 is owned by another reader; its file was not touched or read.

**Step 0 (read-only role, atop the report):** unknowns: none that block (every row has an assignment at its manifest line, found by AST 100 of 100, and a consumer in `tools/agent-workflow/tests/`). Plan: (1) locate each statement by AST and list its loads; (2) run the 0-reader and cross-test importer scan over src, tests, scripts, tools, docs, configs; (3) open every consumer and the tool or artifact it checks; (4) decisive checks by constant lookup or a stdlib probe; (5) one row per occurrence, census counted by script. Finish line: 100 rows with one class each, censuses reconcile, scratch deleted.

**PM rulings applied** (texts in earlier evidence files): R-COPY (4D-tests-01 and -03): a test copy of a runtime value is `defect` unless the same test asserts equality with the imported source value; decides row 40 (defect) and rows 18, 29-35 (equality asserted or the source is a pinned artifact, so `test-only`). R-ONESIDE (4D-tests-07): one-sided probe or case lists stay `test-only` and join the 4E list (rows 24, 66, note N2). R-SCOPE (4D-tests-14): a hand-listed or non-recursive scan scope that lets a new file escape a checker is `defect` P3; none of the 100 rows is a file-scan scope (the nearest is row 8 `ENTRYPOINTS`, a hand list of 3 config files that are parametrized, not scanned; kept `test-only`, raised as N3). R-PROT (4D-tools-02) concerns deny sets of `tools/`, none here. Decision 589/S27 (a checker or gate in `tools/` that hard-codes a project choice is `defect`): the 100 owners are test files, not runtime gates; the one candidate that hard-codes decided numbers, row 18 `PROFILE_TABLE`, asserts equality with the loaded profile (7 of 7 measured), so it stays `test-only` and is raised as N1 for the PM. R-576 (no word list in `src/`) concerns `src/` only; no owner here is under `src/`. R-U13X, R-HD97, R-MEAS, R-POLL, R-RETRY, R-TRUNC, R-LANG, R-APPLY, R-OVH, R-W9, R-STAT, R-DOCS, R-DOCS2, R-87, R-X33, R-DATA, R-PATH, R-DENY, R-PIN change no row. Result: **1 defect** (row 40, P3), 99 `test-only`, 0 pending.

**Configuration impact:** None: classifications only. No value, profile, validator or default changed. No row is `configurable`: every table is a test oracle, fixture, double or strategy domain of a tool under test; no user or deployment choice is introduced. No producer chain is owed.

**Not run (reason):**
- Cap/table witness (`scan_occurrences` + `table_witnesses`): `not_run`, superseded. `tests/support/` is frozen pending a user decision (newer than the manifest because of 4A fix round 610882bd; expected); the e855bceb gate verified the manifest and the scanned sources are unchanged since. Key, line and digest below are the manifest's own; the statement at each manifest line was found by AST (100 of 100, 0 `NOTFOUND`).
- Focused sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run`; read-only slice, no source, test or registry changed (no behaviour to re-verify).
- No `image_correction` import, no pytest, no mutant, no GPU, no network, no provider call, no `agy`/`codex` call. Re-running the 100 owner tests: `not_run` (nothing changed; the tests are not the object of this slice).

## Method and measured results (scratch `.tmp/t93-4dwt01/`, project `.venv` CPython 3.12, stdlib only; 5 probe scripts ran through `test_slot.py`; deleted at handoff)

- **Line and key check (`scan.py`):** 100 of 100 statements found at the manifest line as `Assign`/`AnnAssign` (0 `NOTFOUND`).
- **0-reader and importer scan (`scan.py`, `check.py`):** text files of the worktree outside `.git`, `.venv`, `.tmp`, `models`, `runs`, caches (`.py .md .json .yaml .yml .toml .txt .ps1 .sh .cfg .ini .jsonl`; file count not recorded). **99 of 100 rows have in-owner loads; row 51 `pytestmark` has 0 AST loads and is read by pytest at collection** (so 0 rows are unread). Cross-test readers by `from test_x import` or `base.NAME`: `BARE` and `SHA` (rows 13, 14) by `test_cli_binary_checks.py`; `BLOCKED_BASH` and `BLOCKED_PS` (rows 54, 55) by `test_process_guard_consumers.py:244` (`base.`). Word hits of generic names in other files (for example 536 files for `SHA`, 1,620 for `PM`) are prose or other bindings of the same identifier, checked by name only. No module outside `tools/agent-workflow/tests/` imports an owner.
- **Pinned schema fixture (`check.py`, rows 27-35):** decoded `fixtures/model-request.command.input.schema.rust-v0.171.0.json.b64`; sha256 `5182c45dad9a6f6ece6ded590052323ccd80aaa9ae3649e04a107936fc7a13b0` equals the digest asserted by `test_codex_hooks.py:80-84`. `SamplingKind.enum` = `sampling, foreground_compaction, background_compaction` equals source `tools/agent-workflow/codex_hooks.py:78` (same order); `ModelRequestStatus.enum` = `completed, failed, cancelled`; the `PostModelRequest` required set has 14 fields and contains all 5 fields of row 29; `response_id` types are `string, null`.
- **Committed worker profiles (constant lookup, row 18):** `tools/agent-workflow/worker_profiles.json` holds 7 roles; window, nudge and TTL of `dev-large`, `dev-medium`, `dev-small`, `review`, `spike`, `scout`, `helper` equal `PROFILE_TABLE` (7 of 7).
- **Receipt fields (constant lookup, row 79):** `cli_worker.py:1507-1515` binds exactly `schema, platform, worker, host_pid, pid, created, state` (7), equal to `RECEIPT_FIELDS`.
- **Stored Codex row (constant lookup, row 24):** `codex_backend.py:787-891` checks 30 keys; `STORED_CODEX_KEYS` lists 23 of them; the 7 absent are `executable`, `acl`, `hook_table`, `hooks`, `disabled_features`, `hook_allowed_tools`, `hook_id`.
- **Protected names (constant lookup, row 66):** `purge_tmp.py:35-36` `PROTECTED_NAMES` has 7 members; `NAMES` (9 strings) contains 5 of them (`pm-state`, `models`, `.secrets`, `runs`, `cli-jobs`); `pm-archive` and `.venv` are absent. The test oracle reads the source set (`:390`).
- **Config files with principals (grep, row 8):** `trusted_extra_principals` appears in 3 JSON files of `tools/agent-workflow` (`agy_profiles.json`, `codex_profiles.json`, `guard_config.json`), exactly the 3 `ENTRYPOINTS`; and in 3 Python modules (`native_authority.py`, `worktree_acl.py`, `hooks/guard_config.py`).
- **Cap-like numeric sites inside the 100 statements (`capsites.py`, AST; keyword or string dict key containing max/min/limit/timeout/bytes/size/seconds/floor/divisor/side/margin/tolerance/ceiling/chars/tokens/calls/retries/budget/width/height/length/pixels with a numeric constant):** 9 sites, listed in the Unregistered sites block.

## Census (counted by script from the table below; reconciles with the 100 manifest rows)

| Prior status | Final class | Rows |
| --- | --- | ---: |
| unregistered | test-only | 99 |
| unregistered | defect | 1 |
| unregistered | configurable, protocol-bound, artifact-bound, safety-bound, pending | 0 |
| dead | dead (confirmed) or site found | 0 (no dead row in this slice) |
| total | | 100 (manifest rows 100) |

Shared-reason tally (counted by `gen.py` from the Reason column, first id of each row): T1 27, T2 10, T3 33, T4 14, T5 6, T6 9, C1 1 (sum 100). Second ids: N1 row 18; N2 rows 24, 66; N3 row 8; N4 rows 25, 26; N5 rows 89, 90.

Unregistered sites (cap-like numeric sites inside the 100 statements, counted by script): 9 = test-only 9, defect 0, protocol-bound 0, safety-bound 0, pending 0. They are: row 11 `max_size` 30 and row 47 `max_size` 40, row 81 `min_size` 1 and `max_size` 6, row 87 `min_size` 1 and `max_size` 30 (5 hypothesis strategy sizes, 6 sites in total), row 17 `timeout_minutes` 300 and rows 25, 26 `check_timeout_seconds` 30 (3 fixture values fed to a loader or a fake registry row). None is a source cap or a user choice enforced by a tool.

## Shared reasons

| ID | Reason |
| --- | --- |
| T1 | Oracle case table of the tool under test: inputs and expected verdicts (blocked/allowed, refused/accepted) fed to the real tool (`guard.classify`, `tool_guard` hook, loaders, validators) by a parametrized or property test. The real tool is the oracle; no runtime value is copied. Used only by tests. |
| T2 | Path or module-loader constant of the tool or script under test (hook file, hooks directory, wrapper script), used to import or spawn it. Used only by tests. |
| T3 | Fixture value or labelled double fed to the tool under test (dicts, text, digests, fake secrets, argument lists); not a user or deployment choice and not compared with a runtime profile. Used only by tests. |
| T4 | Hypothesis strategy or sample domain. Used only by tests. |
| T5 | Platform or tool discovery and skip markers (`shutil.which`, `skipif`, `pytestmark`). Platform-neutral: the tests skip, never fail, where the tool is absent. |
| T6 | Value derived from the hash-pinned Codex 0.171.0 hook schema fixture (row 27 pin measured equal), read only by `test_codex_hooks.py`. |
| C1 | R-COPY defect: a test copy of a runtime literal with no equality assertion against the source. |
| N1-N5 | Nonblocking notes in the findings block. |

## Rows

| Key and ordinal | Source line and digest | Prior status | Actual consumer and governing contract or profile | Class | Reason, evidence and next action |
| --- | --- | --- | --- | --- | --- |
| 1 conftest.py::HOOKS #1 | 22 `4ba5272b` | unregistered | `sys.path.insert(0, str(HOOKS))` :24, so hook files import siblings by name (1 load in owner) | test-only | T2 |
| 2 fake_codex.py::ENV_KEYS #1 | 25 `0bcdd7ec` | unregistered | test-double `env` report `{k: os.environ.get(k) for k in ENV_KEYS}` :100; read by `test_cli_worker_codex.py` env-allow tests (labelled double, :2678) (1 load) | test-only | T3 |
| 3 test_agy_binary_parity.py::MUTATIONS #1 | 360 `8ebb015c` | unregistered | `parametrize(sorted(MUTATIONS))` :379-381; each bad antigravity field must be refused by the PowerShell and the Python loader (2 loads) | test-only | T1 |
| 4 test_agy_binary_parity.py::POWERSHELL #1 | 26 `e2dca537` | unregistered | `shutil.which("powershell")`: skipif :30, argv :42, :448 (5 loads) | test-only | T5 |
| 5 test_agy_binary_parity.py::WRAPPER #1 | 428 `f8cd4461` | unregistered | path of the real `scripts/agy-runner/agy-job.ps1` (exists) run by `run_wrapper` :453 (1 load) | test-only | T2 |
| 6 test_agy_lib.py::GOOD_REPLY #1 | 296 `bafc2115` | unregistered | reply fixture of `incomplete(...)` :301, :311-314, :336 (5 loads) | test-only | T3 |
| 7 test_agy_lib.py::POWERSHELL #1 | 17 `e2dca537` | unregistered | `shutil.which("powershell")`: skipif :20, argv :27, :30 (3 loads) | test-only | T5 |
| 8 test_agy_round4.py::ENTRYPOINTS #1 | 16 `10a57eab` | unregistered | `parametrize(ENTRYPOINTS)` on 6 tests :93-150; `config_entry` maps each name to `guard_config.json` or `<name>_profiles.json` :64. Measured: those 3 files are the only JSON files in `tools/agent-workflow` that contain `trusted_extra_principals` (6 loads) | test-only | T1, N3 |
| 9 test_agy_round4.py::MALFORMED_SIDS #1 | 41 `6afaa011` | unregistered | refusal inputs of the real SID validators :94, :116, :218, :226, :233 (leading zeros, overflow past 2^32-1, whitespace, non-ASCII digits, 16 sub-authorities) (5 loads) | test-only | T1 |
| 10 test_agy_sanitize.py::LINT_PARTS #1 | 162 `99b93643` | unregistered | hypothesis `sampled_from` domain, joined into `PATHLIKE` :200 (1 load) | test-only | T4 |
| 11 test_agy_sanitize.py::PATHISH #1 | 135 `de95caa0` | unregistered | hypothesis domain of `@given(PATHISH)` :154 (1 load) | test-only | T4 |
| 12 test_audit_extract.py::RECORDS #1 | 46 `21f20a72` | unregistered | JSON lines fed to `audit_extract` :74; fixture transcript records, one Vietnamese user line kept verbatim (CLAUDE.md section 1) (1 load) | test-only | T3 |
| 13 test_cli_binary.py::BARE #1 | 24 `43c2a221` | unregistered | default fake binary name :27, :164, :176; also imported by `test_cli_binary_checks.py` (3 loads) | test-only | T3 |
| 14 test_cli_binary.py::SHA #1 | 23 `f46b8a1f` | unregistered | fixture digest (64 hex = the SHA-256 width of the recorded-binary schema); imported by `test_cli_binary_checks.py` (16 loads) | test-only | T3 |
| 15 test_cli_binary.py::WINDOWS_ONLY #1 | 120 `abd4c285` | unregistered | `skipif(sys.platform != "win32")` marker :126, :137 (2 loads) | test-only | T5 |
| 16 test_cli_binary_checks.py::COMMON_BAD #1 | 786 `5ea2702f` | unregistered | `parametrize(COMMON_BAD + ...)` :796, :804; each pair must raise `BinaryError` from `load_block` (2 loads) | test-only | T1 |
| 17 test_cli_worker.py::GOOD #1 | 367 `f50be3b9` | unregistered | valid profile fixture :439 and its mutated copies :398-429 (refusal table of `load_worker_profiles`); values are fixture, not compared with the committed file (15 loads) | test-only | T3 |
| 18 test_cli_worker.py::PROFILE_TABLE #1 | 358 `9359cd2a` | unregistered | `test_committed_profiles_match_decision_379` :385-391 asserts equality with `cw.load_worker_profiles()` for all 7 roles; :465 asserts a started worker records the same values. Measured this turn: 7 of 7 rows equal `worker_profiles.json` (window, nudge, ttl) (4 loads) | test-only | T3, N1 |
| 19 test_cli_worker.py::WORKER #1 | 31 `1e0dd9d5` | unregistered | worker dict fixture for `cw.build_command` :41-56 and :172, :183 (7 loads) | test-only | T3 |
| 20 test_cli_worker_codex.py::FORBIDDEN_INSERTS #1 | 490 `92850bed` | unregistered | `sampled_from` :542 and a loop :525; every insert at every flag boundary must make `cb.check_argv` exit `refused`; two entries use source constants `cb.SERVICE_TIER_PIN`, `cb.FAST_MODE_PIN` (2 loads) | test-only | T1 |
| 21 test_cli_worker_codex.py::REFUSALS #1 | 631 `e2fc572c` | unregistered | `parametrize` :691; the missing-field keys come from source `cb.RUNTIME_KEYS` and `cb.ROLE_KEYS` (:632-633), the rest are bad values (1 load) | test-only | T1 |
| 22 test_cli_worker_codex.py::ROLE #1 | 630 `62a18d45` | unregistered | path `["roles", "codex-dev"]` into the test-built config for `put`/`drop` :633-670 (15 loads) | test-only | T3 |
| 23 test_cli_worker_codex.py::RUNTIME #1 | 629 `831fc7fe` | unregistered | path `["runtime"]` into the test-built config (49 loads) | test-only | T3 |
| 24 test_cli_worker_codex.py::STORED_CODEX_KEYS #1 | 1954 `27573a77` | unregistered | `parametrize` :1981 (missing and wrong-type) and `sampled_from` :2050 against `cb.require_stored_codex`; hand list of 23 keys; source `stored_codex_problem` (`codex_backend.py:787-891`) also checks 7 keys it omits (`executable`, `acl`, `hook_table`, `hooks`, `disabled_features`, `hook_allowed_tools`, `hook_id`) (2 loads) | test-only | T1, N2 |
| 25 test_cli_worker_identity.py::CLAUDE_ROW #1 | 53 `30d39df2` | unregistered | worker fixture :72 (`worker(**extra)`); identical twin of row 26 (1 load) | test-only | T3, N4 |
| 26 test_cli_worker_live.py::CLAUDE_ROW #1 | 37 `89483f2f` | unregistered | worker fixture :82; identical twin of row 25 (1 load) | test-only | T3, N4 |
| 27 test_codex_hooks.py::MODEL_REQUEST_BYTES #1 | 31 `9afa251b` | unregistered | base64 decode of the committed fixture `fixtures/model-request.command.input.schema.rust-v0.171.0.json.b64`; test :80-84 asserts sha256 `5182c45d...13b0`; measured equal this turn (2 loads) | test-only | T6 |
| 28 test_codex_hooks.py::MODEL_REQUEST_DEFS #1 | 43 `8d5ffe9d` | unregistered | `definitions` of the pinned schema :50-53, :164; `TokenUsage.required` at :79 (5 loads) | test-only | T6 |
| 29 test_codex_hooks.py::MODEL_REQUEST_FIELDS_ADDED_IN_0171 #1 | 54 `526d3be5` | unregistered | hand set of the 5 fields added in Codex 0.171; test :129 deletes them and expects `shape` refusal. Measured: all 5 are in the pinned schema's required set (1 load) | test-only | T6 |
| 30 test_codex_hooks.py::MODEL_REQUEST_KINDS #1 | 50 `4053abb0` | unregistered | `SamplingKind.enum` of the pinned schema; parametrizes :91 and zip :285. Measured equal to source `codex_hooks.py:78` (3 values, same order) (2 loads) | test-only | T6 |
| 31 test_codex_hooks.py::MODEL_REQUEST_STATUSES #1 | 51 `55aaf6b0` | unregistered | `ModelRequestStatus.enum` (completed, failed, cancelled; measured) parametrizes :90 (1 load) | test-only | T6 |
| 32 test_codex_hooks.py::POST_MODEL_REQUIRED #1 | 49 `fab8f2ff` | unregistered | required set (14 fields; measured) :103, :115 (2 loads) | test-only | T6 |
| 33 test_codex_hooks.py::POST_MODEL_SCHEMA #1 | 44 `772bb9c4` | unregistered | the `PostModelRequest` branch of the pinned schema :49, :52 (2 loads) | test-only | T6 |
| 34 test_codex_hooks.py::RESPONSE_ID_DEFINITION #1 | 52 `b8282951` | unregistered | `$ref` of `response_id` :53 (1 load) | test-only | T6 |
| 35 test_codex_hooks.py::RESPONSE_ID_TYPES #1 | 53 `a4923cfa` | unregistered | `response_id` types (string, null; measured) :94 (1 load) | test-only | T6 |
| 36 test_ctx_nudge.py::HOOK #1 | 14 `fd39839b` | unregistered | hook file path :54, :433 (2 loads) | test-only | T2 |
| 37 test_ctx_nudge.py::PM #1 | 248 `5b4f7620` | unregistered | explicit CLI args `--role pm --thresholds 300000,350000` passed to `run(...)`; input to the hook, not a copy compared with a profile (14 loads) | test-only | T3 |
| 38 test_decision_rows.py::GOOD #1 | 82 `0abed95f` | unregistered | two-row index fixture :86-87, :103-104, :136-195 (8 loads) | test-only | T3 |
| 39 test_decision_rows.py::LONG #1 | 233 `e51be289` | unregistered | long rule text fixture :251-254, :295-304, :354 (7 loads) | test-only | T3 |
| 40 test_decision_rows.py::TABLE #1 | 23 `6412b6a8` | unregistered | header `\| Id \| Date \| Rule (one line) \| Where it lives now \|` builds every fixture index and shard :48, :65, :209. It copies the header literal of `decisions_archive.shard_text` (`decisions_archive.py:100`); no test asserts equality with it (measured: 0 comparisons; `decisions_archive.table_header` :72-76 keys only on the `\| Id \|` prefix and `decision_rows.py` reads no header, so this is the weakest R-COPY instance) (3 loads) | defect | C1 (R-COPY); finding F1 |
| 41 test_decision_rows.py::marker #1 | 434 `03af8d86` | unregistered | hypothesis `sampled_from` of marker strings; used in `indexes` :450 (2 loads) | test-only | T4 |
| 42 test_decision_rows.py::recall #1 | 37 `e87aa8c5` | unregistered | module alias `recall_t` loaded by path :37; used :123, :124, :143 (3 loads) | test-only | T2 |
| 43 test_guard_config.py::INVALID #1 | 60 `070f7dab` | unregistered | `parametrize(INVALID)` :131 against `gc.validate`; each (path, value) must raise `ConfigError` naming the path; 51 sites (2 loads) | test-only | T1 |
| 44 test_hook_robustness.py::HOOKS #1 | 14 `4ba5272b` | unregistered | hooks dir :19, :370 (2 loads) | test-only | T2, N4 |
| 45 test_native_authority.py::windows_only #1 | 363 `3006ec84` | unregistered | `skipif(sys.platform != "win32")` marker on 12 tests (12 loads) | test-only | T5 |
| 46 test_native_process_dispatch.py::PretendPosixOS.name #1 | 26 `5949e31f` | unregistered | class attribute `name = "posix"` of the double that replaces `os` in the module under test :31-36 (labelled double) (1 load) | test-only | T3 |
| 47 test_pm_invariants.py::FREE_TEXT #1 | 1086 `f4bddda2` | unregistered | hypothesis text strategy :1092, :1102, :1110 (5 loads) | test-only | T4 |
| 48 test_pm_invariants.py::MARKERS #1 | 1089 `e75cc080` | unregistered | hypothesis `sampled_from` of 3 marker names, passed as the marker argument :1092, :1102; the property holds for any marker, the 3 names are not read from source (2 loads) | test-only | T4 |
| 49 test_pm_invariants.py::PROJECT_ROOT #1 | 1084 `5da508ca` | unregistered | `os.sep`-built project root (platform-neutral) :1085, :1106 (2 loads) | test-only | T3 |
| 50 test_pm_supervisor.py::POWERSHELL #1 | 21 `a5c375ca` | unregistered | `shutil.which("powershell") or shutil.which("pwsh")`: skipif :22 and argv :53 (2 loads) | test-only | T5 |
| 51 test_pm_supervisor.py::pytestmark #1 | 22 `547fc859` | unregistered | `pytestmark` read by pytest at collection (0 AST loads); skips the module when no PowerShell | test-only | T5 |
| 52 test_precompact_snapshot.py::HOOK #1 | 12 `6456c5b7` | unregistered | hook file path :17 (1 load) | test-only | T2, N4 |
| 53 test_process_guard.py::ALLOWED_BASH #1 | 141 `8fd8c39f` | unregistered | `parametrize(ALLOWED_BASH)` :236; `guard.classify(cmd, "Bash")` must be `None` (1 load) | test-only | T1 |
| 54 test_process_guard.py::BLOCKED_BASH #1 | 25 `4cad68fc` | unregistered | `parametrize(BLOCKED_BASH)` :226; reused as `base.BLOCKED_BASH` by `test_process_guard_consumers.py:244` for the parse-failure test (1 load) | test-only | T1 |
| 55 test_process_guard.py::BLOCKED_PS #1 | 97 `eeeb9555` | unregistered | `parametrize(BLOCKED_PS)` :231; reused as `base.BLOCKED_PS` by `test_process_guard_consumers.py:244` (1 load) | test-only | T1 |
| 56 test_process_guard.py::CONTEXT_ALLOWED #1 | 565 `ac0df541` | unregistered | `parametrize(CONTEXT_ALLOWED)` :592; text that is not a command must classify `None` (1 load) | test-only | T1 |
| 57 test_process_guard.py::HOOK #1 | 15 `8a336114` | unregistered | hook file path :16, :303 (spawned for the end-to-end case) (2 loads) | test-only | T2, N4 |
| 58 test_process_guard.py::LOGGED_FALSE_POSITIVES #1 | 474 `51398776` | unregistered | `parametrize` :503 and the end-to-end hook run :598 (2 loads) | test-only | T1 |
| 59 test_process_guard.py::NEGATIVE_TWINS #1 | 508 `d1edc287` | unregistered | `parametrize(NEGATIVE_TWINS)` :560; each must still classify as blocked (1 load) | test-only | T1 |
| 60 test_process_guard.py::tails #1 | 655 `85ed0820` | unregistered | hypothesis `sampled_from` of tails :665 (1 load) | test-only | T4 |
| 61 test_process_guard_consumers.py::(B, P) #1 | 29 `5ceee26f` | unregistered | tool-name labels `"Bash"`, `"PowerShell"` (hook payload `tool_name`) (30 loads) | test-only | T3 |
| 62 test_process_guard_consumers.py::CODE_CONSUMERS #1 | 155 `f1f523c4` | unregistered | `parametrize(CODE_CONSUMERS)` :184; a heredoc for each consumer must be parsed as code (1 load) | test-only | T1 |
| 63 test_process_guard_consumers.py::DATA_OR_INTERPRETER_CONSUMERS #1 | 201 `7ddecf58` | unregistered | `parametrize(DATA_OR_INTERPRETER_CONSUMERS)` :223; a heredoc for each must be skipped (1 load) | test-only | T1 |
| 64 test_process_guard_consumers.py::EVALUATOR_BLOCKED #1 | 72 `f77a549b` | unregistered | `parametrize(EVALUATOR_BLOCKED)` :91; text reaching an evaluator must be blocked (1 load) | test-only | T1 |
| 65 test_process_guard_consumers.py::guard #1 | 26 `eefbe794` | unregistered | module loaded by path `hooks/process_guard.py` :26 (21 loads) | test-only | T2 |
| 66 test_purge_tmp.py::NAMES #1 | 351 `9ef0742e` | unregistered | hypothesis `sampled_from` :363; the oracle is source `pt.PROTECTED_NAMES` (:390). The 9 names hold 5 of its 7 members (`pm-archive`, `.venv` absent) (1 load) | test-only | T4, N2 |
| 67 test_push_guard.py::BLOCKED #1 | 77 `ec93b82e` | unregistered | `parametrize(BLOCKED)` :90, :99 against the `tool_guard` push rule (2 loads) | test-only | T1 |
| 68 test_push_guard.py::WORD_PARTS #1 | 374 `cb273146` | unregistered | hypothesis `sampled_from` :379 for `_moves_head` (1 load) | test-only | T4 |
| 69 test_question_guard.py::ANSWERED_0649 #1 | 40 `5a727313` | unregistered | answered-question fixture :110, :449-475; verbatim text of a recorded user question (5 loads) | test-only | T3 |
| 70 test_question_guard.py::ARCHIVE #1 | 51 `ec4362c5` | unregistered | archive fixture text :103 (1 load) | test-only | T3 |
| 71 test_question_guard.py::CHECKED #1 | 29 `21bc17c0` | unregistered | `checked_against` fixture :56, :207, :385 (3 loads) | test-only | T3 |
| 72 test_question_guard.py::DECISIONS #1 | 50 `e4aefd71` | unregistered | decision index fixture text :101 (1 load) | test-only | T3 |
| 73 test_question_guard.py::FULLWIDTH_SMOKE #1 | 37 `45da318c` | unregistered | computed full-width string :425 (built, no ambiguous source characters) (1 load) | test-only | T3 |
| 74 test_question_guard.py::OPTIONS #1 | 28 `66f1bddc` | unregistered | options fixture :56, :205-207 (4 loads) | test-only | T3 |
| 75 test_question_guard.py::RULES #1 | 52 `d4f1dcc3` | unregistered | standing-rules fixture text :105 (1 load) | test-only | T3 |
| 76 test_question_guard.py::SMOKE_OPTION #1 | 32 `9236fac9` | unregistered | option fixture :47, :403-534 (9 loads) | test-only | T3 |
| 77 test_recall.py::FAKE_AIZA #1 | 19 `c64f7e29` | unregistered | fake secret assembled from two parts, redaction input :165 (owned dummy) (1 load) | test-only | T3 |
| 78 test_recall.py::FAKE_HF #1 | 18 `c3d1b5e3` | unregistered | fake secret assembled from two parts :164, :222, :229 (owned dummy) (3 loads) | test-only | T3 |
| 79 test_recover_tree_native.py::RECEIPT_FIELDS #1 | 573 `26c7cfb8` | unregistered | `sampled_from` :589; measured: the 7 names equal the receipt fields bound by `cli_worker.py:1507-1515` (schema, platform, worker, host_pid, pid, created, state); the test's own comment calls it an independent statement of what binds (`receipt_binds`) (1 load) | test-only | T4 |
| 80 test_run_approval_gate.py::BASE #1 | 36 `2d8de4b1` | unregistered | resolved-profile fixture flattened :56 (`route a`, `device cuda:0` are fixture strings) (1 load) | test-only | T3 |
| 81 test_run_approval_gate.py::KEY #1 | 244 `c149e28b` | unregistered | hypothesis key strategy :252 (1 load) | test-only | T4 |
| 82 test_session_context.py::DECISIONS #1 | 116 `81216d80` | unregistered | decision index fixture :125, :168, :198 (3 loads) | test-only | T3 |
| 83 test_session_context.py::HOOK #1 | 12 `032352f0` | unregistered | hook file path :17 (1 load) | test-only | T2, N4 |
| 84 test_shared_file.py::PADDING #1 | 28 `9d2cac06` | unregistered | `"Việt" * 2048` payload :307, :361 (multilingual fixture, verbatim) (2 loads) | test-only | T3 |
| 85 test_standing_rules.py::GOOD #1 | 20 `0662f002` | unregistered | rules fixture :36, :156 (2 loads) | test-only | T3 |
| 86 test_standing_rules.py::HOOK #1 | 18 `7515fb4d` | unregistered | hook file path :33-233 (6 loads) | test-only | T2, N4 |
| 87 test_standing_rules.py::RULE_FIELD #1 | 162 `09577f50` | unregistered | hypothesis strategy :172 (3 loads) | test-only | T4 |
| 88 test_tool_guard.py::CFG #1 | 31 `100bac73` | unregistered | `{**gc.load(), push_guard.mode: "off"}` derived from the shipped config; default of `verdict(cfg=...)` :43 and 5 other loads (6 loads) | test-only | T3 |
| 89 test_tool_guard.py::FR1_CASES #1 | 870 `a59785d0` | unregistered | `parametrize(FR1_CASES)` :1090; (case, mode, tool, command, expect) rows of reviewer probes through the real hook (2 loads) | test-only | T1, N5 |
| 90 test_tool_guard.py::FR2_CASES #1 | 1100 `e4b49351` | unregistered | `parametrize(FR2_CASES)` :1176 (2 loads) | test-only | T1, N5 |
| 91 test_tool_guard.py::GIT_PS_WORKER_CASES #1 | 314 `197898a9` | unregistered | `parametrize(GIT_PS_WORKER_CASES)` :326 (2 loads) | test-only | T1 |
| 92 test_tool_guard.py::GIT_WORKER_CASES #1 | 241 `ef751dd4` | unregistered | `parametrize(GIT_WORKER_CASES)` :308 (2 loads) | test-only | T1 |
| 93 test_tool_guard.py::INLINE_CASES #1 | 424 `afcf494f` | unregistered | `parametrize(INLINE_CASES)` :481 (2 loads) | test-only | T1 |
| 94 test_tool_guard.py::LAUNCH_OPTIONS #1 | 1190 `f67e62c5` | unregistered | hypothesis domain :1205; built from source tables `pg.SHELL_C_OPTS`, `pg.PS_COMMAND_NAMES`, `pg.PS_COMMAND_ALIASES`, `pg.PS_FILE_NAMES`, `pg.PS_EXE_VALUE_OPTS` plus hand spellings (1 load) | test-only | T4 |
| 95 test_tool_guard.py::LAUNCH_PREFIXES #1 | 1185 `8e0ed2ed` | unregistered | hypothesis domain :1204; `sorted(pg.SHELLS)` plus 8 hand launchers (1 load) | test-only | T4 |
| 96 test_tool_guard.py::MERGE_CASES #1 | 334 `a2e551d7` | unregistered | `parametrize(MERGE_CASES)` :361 on a worktree fixture (2 loads) | test-only | T1 |
| 97 test_tool_guard.py::PLACEHOLDER_WRAPPERS #1 | 1312 `7344fee2` | unregistered | `sampled_from` :1336 (1 load) | test-only | T4 |
| 98 test_tool_guard.py::PM_CASES #1 | 378 `7bff6619` | unregistered | `parametrize(PM_CASES)` :398 (2 loads) | test-only | T1 |
| 99 test_tool_guard.py::PYTEST_CASES #1 | 492 `a5d2f57a` | unregistered | `parametrize(PYTEST_CASES)` :538 (test-slot rule) (2 loads) | test-only | T1 |
| 100 test_tool_guard.py::READ_CASES #1 | 547 `d20ae772` | unregistered | `parametrize(READ_CASES)` :566 (read router, warn only) (2 loads) | test-only | T1 |

## Findings, class sweep and notes

| ID | Row | Severity | Finding | Repair | Siblings with the same owner or class |
| --- | --- | --- | --- | --- | --- |
| F1 | 40 `TABLE` | P3 | C1 (R-COPY): the test copies the index-table header literal of `decisions_archive.shard_text` (`decisions_archive.py:100`) and builds every fixture index and shard from the copy (:48, :65, :209) with no equality assertion against the source. Wrong result: if the source header gains, renames or reorders a column, the tests keep feeding the old header and nothing fails. Weak instance: the only source reader of the header, `table_header` (`decisions_archive.py:72-76`), matches the `\| Id \|` prefix, and `decision_rows.py` reads no header, so no wrong decision follows today (reasoned from both readers). | Build the header from a source constant (export it from `decisions_archive.py` and use it in `shard_text`), or assert once that the test header equals `arch.shard_text("", "", [], None)`'s last two lines. | Same owner `test_decision_rows.py`: rows 38 `GOOD`, 39 `LONG`, 41 `marker`, 42 `recall` copy no source value (rows built from the `row(...)` helper, a strategy, a loader). Same class (R-COPY) in `4D-tests-01` rows 1, 39, 71. Rows of this slice checked for the class and found clean: 18 (equality asserted), 29 (artifact fact, subset of the pinned schema), 30 (equals source), 66, 79 (oracle reads source or equals it), 24 (case list, not a value copy). Slice 4D-workflow-tests-02 (parallel): `unmeasured`, not read. |

Notes (nonblocking, class unchanged):

- **N1 (PM ruling wanted, decision 589/S27).** Row 18 `PROFILE_TABLE` hard-codes the decision-379 windows, nudge thresholds and TTLs of 7 roles in a test. It stays `test-only` because the test asserts equality with the loaded source value (7 of 7 measured) and the runtime reads `worker_profiles.json`, not this table. If the PM reads 589/S27 as covering tests, row 18 becomes `defect` (P3): a profile change decided by the user forces a source edit of the test; repair: keep only structural assertions (nudge below window, TTL in the allowed set) and read the numbers from the profile.
- **N2 (R-ONESIDE, 4E list).** Row 24 omits 7 of the 30 keys the source checks (listed in the row); row 66 holds 5 of 7 protected names. A new protected name or stored key is not exercised by these case lists. Repair: derive the list from a source constant, as row 21 does with `cb.RUNTIME_KEYS`.
- **N3 (R-SCOPE look, PM).** Row 8 `ENTRYPOINTS` is hand-listed. Measured today: 3 of 3 config files that carry `trusted_extra_principals` are listed, so nothing escapes now; a fourth profile file carrying the field would. Kept `test-only` because the table parametrizes validators, it does not scan files. If the PM rules otherwise it is `defect` P3; repair: discover the config files by glob and parametrize over the result.
- **N4 (duplicates).** Identical statements with identical digests in two owners: `HOOKS` rows 1 and 44 (`4ba5272b`), `POWERSHELL` rows 4 and 7 (`e2dca537`), `CLAUDE_ROW` rows 25 and 26 (same 12 entries); five more `HOOK` path constants (rows 36, 52, 57, 83, 86). A drift between twins is not asserted anywhere. Cleanup in 4E (one shared helper).
- **N5 (oracle binds the shipped allowlist).** The guard case tables of rows 89-100 build their config from `gc.load()` (row 88) and expect `.tmp/` writes allowed and `docs/` writes blocked (for example `:1343-1344` and cases `F16-6` :1061, `N7-10` :1142). A change of `allowed_dirs` in `guard_config.json` fails these tests by design; no source value is copied into them.

## Hand-off

- **Current status:** 4D-workflow-tests-01 classified: 99 `test-only`, 1 `defect` (row 40, P3), 0 pending, 0 dead rows. Census and unregistered-site counts reconcile (100 rows; 9 sites, all `test-only`), counted by script.
- **What was already done:** AST location (100 of 100), 0-reader and cross-test importer scan, every consumer and the tool or artifact behind it opened, decisive constant lookups (profiles, receipt fields, stored keys, protected names, pinned schema hash and enums); the final table was re-checked against the manifest by script (100 of 100 key, line, digest prefix and status equal; census 99 + 1); 5 probe scripts ran through `test_slot.py`; scratch deleted.
- **What the next agent must do:** registry first classes for the 100 unregistered rows are the PM's step; the PM rules on N1 and N3 and on whether row 40 stays a defect (weak instance); repair F1 under a configuration-template task; 4E takes N2 and N4.
- **What must not be repeated:** the 0-reader scan, the constant lookups and the schema-hash check (promoted to numbers above); no cap or table witness until `tests/support/` is unfrozen.
