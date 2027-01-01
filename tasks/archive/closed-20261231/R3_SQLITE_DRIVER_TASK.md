> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite driver selection, part 1

Created from AGENT_TASK_TEMPLATE.md before runtime edits. Decisions 176b/177; base `4d3bee180c3962479133532db94880be4d2ab9cb`; branch `r3-sqlite-driver-20261008`.

## Task brief

- **Task name:** R3 SQLite driver selection part 1.
- **Responsible role:** Developer / storage implementation.
- **Task difficulty and assigned model:** High-risk storage/provenance; user assigned GPT-6.1 Sol on Codex. No model override or delegated agent was launched.
- **Reasoning effort and reason:** Assigned high; distinct native DB-API types, evidence identity, startup qualification and cross-process WAL behavior.
- **Preloaded skills:** Repository [config-audit](../.claude/skills/config-audit/SKILL.md) and [handoff-report](../.claude/skills/handoff-report/SKILL.md) applied.
- **Objective:** Explicit, fail-closed driver policy across the four assigned modules, with real engine evidence.
- **Current status:** REVIEWING; part-1 delta validated locally, independent reviews pending.
- **What was already done:** Canonical pysqlite3 installation was user-owned and unchanged. Supplied Gemini pre-mortem retained verbatim. N061 read with the assigned git-show command.
- **Scope and affected files:** Exact one-commit manifest below.
- **Expected output:** Adapter, required policies/profiles, caller wiring, health/run provenance, pinned dependency/CI setup, regressions and handoff.
- **Acceptance criteria:** No fallback/aliases; selected exceptions/constants; numeric fix/minimum gate before file creation; both-driver CPU probes; hash closure; configuration audit; targeted mutants.
- **Constraints and security cautions:** Canonical .venv read-only; no installs/GPU/models/provider/network calls, secrets inspection, commits/pushes, correction_jobs.py or PM-owned edits. AGENTS/CLAUDE unchanged and byte-identical. Parent AGENTS differs only in dispatch decisions 171/172; this explicit implementation assignment takes precedence.
- **What must not be repeated:** Reinstalling wheels, copying N061, full-suite worktree runs, archived mutant replays or treating compatibility probes as release qualification.

### Research required before code

- Resolve N061 fix/backport findings; inspect configuration/callers/manifests/CI and installed DB-API source.
- Verify the two doubtful hypotheses before acting: Windows import ordering and explicit BEGIN/in_transaction under isolation_level=None.
- Verify selected APIs/types with bounded native experiments, without changing the canonical environment.

### Configuration impact

- Required triples in **knowledge.store**, **correction.store**, **requirement_planner**, **vlm_diagnostic**: sqlite_driver, sqlite_minimum_version, sqlite_accepted_risk. Every non-null owner in 24 shipped profiles declares pysqlite3 / 3.51.3 / null. No source default.
- Separate ledger owners are necessary because planner/diagnostic entry points can run without correction jobs. Knowledge store policy also drives retrieval. Correction store fields are reserved for the expressly excluded part 2; they do not change CorrectionJobStore yet.
- Policies propagate into KnowledgeStoreLimits, HybridRetrievalSettings and mandatory GeminiCallLedger sqlite_policy, including all source/script callers. Test fixtures explicitly select a labelled legacy-risk policy.
- Paths, busy budgets, scheduling limits, journals, transaction/schema/commit semantics and cleanup remain existing settings. Model/family/task/artifact/device/dtype/GPU/RAM/VRAM/inference settings: no impact; SQLite is CPU storage, not inference.
- New identity/report fields and evidence inventories; requirements.txt platform pins and approved wheel verification in CI (index availability and hosted execution unverified; fail closed if unavailable). No installation occurred.

## Completion report

- **Work completed:** Lazy stdlib-only adapter; selected native exception classes/constants/Row/Connection/Cursor; real connection engine/source queries; pre-file and per-connection qualification; exact-origin checks; scoped wiring and caller migration; health/provenance; 24 profiles; dependency/docs/CI; 65 new cases and four killed mutants.
- **Result and evidence:** Checks below. Reports under `.tmp/sqlite1/reports/`. Windows CPython 3.12.10: stdlib DB-API 2.6.0 / SQLite 3.49.1; pysqlite3 distribution 0.6.1 / DB-API 2.6.0 / SQLite 3.53.4.
- **Important changes and reasons:** Module and distribution versions remain distinct from the measured engine. Import failures are precise SqliteSetupError results. No sys.modules aliases or exception wrappers. A lowered configured minimum never disables the independent fix check. Backports require an explicitly lowered minimum; a nonblank risk reason is the only bypass, and is recorded.
- **Problems, risks and remaining work:** R3 release is not ready: correction jobs still use stdlib; Linux/hosted CI and all-writer qualification remain pending. One inherited timing fixture fails unchanged at base (below). No quality/inference/performance qualification is claimed.

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| WAL-reset fixed engines | `git show r3-a3-20261007:docs/note/N061-sqlite-wal-reset-runtime.md`; linked SQLite WAL and 3.51.3 release documentation | Raw note | >=3.51.3; backports >=3.44.6 within 3.44 and >=3.50.7 within 3.50; other intermediate branches remain unqualified | documented via existing research |
| Installed DB-API surface | Canonical .venv pysqlite3/dbapi2.py 0.6.1; CPython 3.12.10; test_sqlite_driver.py | Raw source + native calls | connect(database, timeout, isolation_level, uri), execute/fetchone/fetchall, commit/rollback/context behavior and selected exceptions supported by both | source-verified / experiment |
| Type identity and result codes | Installed drivers; exception, busy, row, authorizer and backup probes | Native calls | Error/OperationalError/IntegrityError/Connection/Row are separate types. Primary busy code is the low byte. Selected constants work; cross-driver backup rejects with TypeError; same-driver backup passes | experiment |
| Progress/cancellation | Native set_progress_handler(callback, opcodes); store binding, retrieval and smoke probes | Native calls | Interrupted OperationalError maps through the selected driver's handlers; handles close; retained failure behavior is fail-closed | experiment |
| Hypotheses 1.3 / 2.4 | Before-code Windows probe; runtime-identity.json (includes compile options) | Native calls | stdlib-first loading preserves separate engines; explicit BEGIN sets in_transaction true, rollback clears it in both. No workaround implemented; Linux ordering execution pending | experiment |
| Engine/source identity | SELECT sqlite_version(), sqlite_source_id() on private and file connections | Native calls | 3.49.1 source 873d4e...; 3.53.4 source bf7c7f...; full IDs in runtime-identity.json. Static sqlite_version mutation cannot replace SQL evidence | experiment |
| FTS5 / RETURNING | Both native drivers; snapshot/commit regression paths | Native calls | FTS5 creation/search works; store commit generations retain Python int results and existing transactions | experiment |
| Wheel identity | Approved wheelhouse/pysqlite3 artifacts; wheels.json | Binary hashes | Both platform hashes match decisions 176b/177; installed Windows native binary also matches its approved wheel. Linux execution not_run | experiment / user decision |
| CI closure | requirements.txt, requirements-dev.txt, cpu-ci.yml | Raw | Dev includes base pin; CI downloads/verifies the approved wheel before installation; normal suite contains both-driver tests. Existing Ubuntu automatic / Windows manual schedule preserved | source-verified |
| Shared-file interoperability / GIL | Two spawned processes plus two-thread contention tests | Native calls | 60 writes/checkpoints survive, integrity_check ok; both selected drivers let the lock holder finish during busy waiting. These bounded probes do not prove absence of rare corruption | experiment |

### Configuration audit

Each triple is required and validated through SqliteSettings/SqlitePolicy; profile inventory is the exact YAML list in the manifest.

| Operational value | Configuration path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| Knowledge driver / retrieval | knowledge.store.sqlite_driver | closed Literal; package/origin/setup gate | dev, linux-h200, knowledge/embedding service profiles | test_profile_policy_and_override; test_wired_owner_dbapi_failures | configurable |
| Knowledge minimum | knowledge.store.sqlite_minimum_version | ASCII numeric triplet; live minimum plus fix gate | same | test_minimum_gate_precedes_store_file_creation; test_lowering_minimum_does_not_disable_fix_gate | configurable |
| Knowledge risk reason | knowledge.store.sqlite_accepted_risk | null or nonblank bounded string; evidence/degraded health | same | test_configuration_rejects_ambiguous_policy; test_health_reports_measured_store_engine | configurable |
| Shared Gemini ledger driver | requirement_planner.sqlite_driver | same; mandatory ledger policy | all non-null planner profiles | test_smoke_sql_helpers_translate_selected_exceptions; canonical ledger profile test | configurable |
| Shared Gemini ledger minimum | requirement_planner.sqlite_minimum_version | same numeric/live gate | same | test_fixed_version_boundaries; minimum/pre-file failure test | configurable |
| Shared Gemini ledger risk | requirement_planner.sqlite_accepted_risk | same reason validation; required evidence field | same | test_profile_policy_and_override; test_runtime_evidence_is_complete_and_consistent | configurable |
| Diagnostic ledger driver | vlm_diagnostic.sqlite_driver | same; diagnostic factory passes policy | dev | diagnostic script manifest and open-failure tests | configurable |
| Diagnostic ledger minimum | vlm_diagnostic.sqlite_minimum_version | same numeric/live gate | dev | test_configuration_requires_each_value; runtime evidence validator | configurable |
| Diagnostic ledger risk | vlm_diagnostic.sqlite_accepted_risk | same reason validation/serialization | dev | configuration rejection/override tests; diagnostic metadata tests | configurable |
| Correction jobs driver (reserved) | correction.store.sqlite_driver | required schema; execution migration explicitly part 2 | dev, linux-h200, correction service and route profiles | test_profile_policy_and_override; field/schema profile tests | configurable; part-2 gate |
| Correction jobs minimum (reserved) | correction.store.sqlite_minimum_version | required schema; no runtime enforcement until part 2 | same | numeric/missing-field and profile tests | configurable; part-2 gate |
| Correction jobs risk (reserved) | correction.store.sqlite_accepted_risk | required nullable reason; runtime reporting part 2 | same | rejection/override and profile tests | configurable; part-2 gate |
| Fix floors | adapter WAL_RESET_FIXED_VERSION / WAL_RESET_BACKPORTS | numeric branch-aware allowlist independent of configured minimum | not user settings | boundary + Hypothesis invariant tests; M1 | safety-bound |
| Version/reason/evidence parser limits | regex 1..3 ASCII digits/component; 1024 reason; 64 version labels; 256 source ID | bounded syntax/schema; no deployment default | SqliteSettings / SqliteRuntimeIdentity | ambiguous/missing/extra/inconsistent evidence tests | protocol-bound |
| DB-API names, primary-code mask, private :memory: probe, origin containment | adapter | selected native module/classes; low byte; close-on-error; project environment checks | no user choices | native exception/busy/Row/authorizer/backup tests; M2/M3 | protocol-bound (API/code); safety-bound (private probe/origin) |
| Report fields / health statuses / SQL identity queries | knowledge health; Gemini reports; diagnostic metadata/manifest | strict SqliteRuntimeIdentity; live queries; reference evidence engine comparison | existing evidence producers | health success/503 and evidence tests; M4 | protocol-bound |
| Dependency/platform and approved hashes | requirements.txt / cpu-ci.yml | CPython 3.12 Windows AMD64 or Linux x86_64; exact wheel SHA-256; binary-only install | wheelhouse instructions | requirement pin tests; wheels.json; CI execution pending | artifact-bound |
| Existing storage behavior | existing paths, timeouts, bounds, journals, schema/commit/lifecycle fields | existing validators unchanged; actual busy handling retained | existing profiles | touched store suites, two-thread/two-process probes | configurable (settings), protocol-bound (schema/units) |
| Test policy/data | tests/sqlite_support.py and new probes | explicit labelled CPU legacy risk; tiny synthetic records | tests only | both-driver fixtures; source-origin assertions | test-only |

Literal inventory: new driver/profile values are configurable; import/DB-API names, SQL functions, error/status identifiers and parser limits are protocol-bound; upstream fix floors/private pre-file probe/origin containment are safety-bound; dependency versions/platform hashes are artifact-bound; all fixture limits/data/reasons are test-only. No new runtime defect literal is accepted. Correction store execution is deliberately incomplete under the user's part-2 exclusion.

### Pre-mortem disposition

Hypotheses are not promoted to findings without evidence. The original catalogue remains verbatim.

| Item | Disposition and evidence |
|---|---|
| 1.1 | Fixed scoped bypasses; AST linter traverses the package, with only the named correction_jobs.py temporary exception. |
| 1.2 | Fixed: real SQL engine/source identity in health and run evidence; M4 kills static metadata substitution. |
| 1.3 | Rejected for this Windows build by pre-code import ordering and native measurements; Linux not_run; gate still measures actual engine. |
| 1.4 | Rejected approach: no alias writes; sys.modules stdlib object remains unchanged. |
| 2.1 | Verified distinct types; correction rollback suppress site deferred to part 2, not claimed fixed. |
| 2.2 | Fixed selected integrity catches; real constraint/token failures map correctly; M3; part-2 job catch remains. |
| 2.3 | Verified real primary error codes; fixed selected busy predicate; non-busy errors refused; M2. |
| 2.4 | Rejected before code: in_transaction tracks explicit BEGIN correctly in both; real inserted rows disappear on rollback. |
| 2.5 | Fixed selected Error catches; native progress interruption translated in binding, retrieval and smoke paths. |
| 2.6 | Verified separate Row types; selected Row/Connection exposed. No custom adapter/converter registrations exist in the wired paths. |
| 2.7 | Verified cross-driver backup TypeError; same-driver backup works. No production backup call exists in the four wired modules. |
| 2.8 | Numeric action/return codes are protocol constants, not differing driver semantics; selected authorizer constants exercised. Job authorizer additions must be refreshed after A3. |
| 3.1 | Verified as a release hazard via N061, not reproduced corruption. Mixed-WAL 60-write probe passes but cannot qualify an unfixed writer. |
| 3.2 | Rejected for bounded Windows native execution: two-thread busy wait lets holder commit and waiter finish with both drivers. No performance/stress claim. |
| 3.3 | No native handle leak in selected store/probe paths; mixed test checkpoints/closes and fixture files delete. Existing test-only connection contexts were fixed to explicitly close handles. |
| 3.4 | Rejected for tested APIs: preserve isolation_level=None; BEGIN/commit/rollback and ledger paths pass both drivers. |
| 4.1 | Old N061 artifact uncertainty superseded: approved Windows/Linux hashes verified; installed Windows binary matches. No source builds/install attempted. |
| 4.2 | Fixed: environment/distribution/native-module origin checks; worktree and child/copy import assertions; user-site disabled. |
| 4.3 | Rejected for the installed Windows wheel by real FTS5 snapshot/search probes; Linux feature execution pending CI. |
| 4.4 | Schedule preserved per project rule; both-driver tests and approved-wheel verification added to the common CI path; hosted execution not_run. |
| 5.1 | Fixed: selected import failure is precise setup error, no fallback; tracked unavailable-driver regression. |
| 5.2 | Fixed: exact driver Literal rejects spelling/case/whitespace/unknown values; no normalization fallback. |
| 5.3 | Fixed scoped profiles: pysqlite3 / minimum / null risk explicit; correction execution is part-2 release blocker. |
| 5.4 | Fixed mandatory policy propagation in all current source/script constructors; spawn probe passes explicit driver and asserts origin; job workers deferred. |
| 6.1 | No store schema change; correction_jobs.py not edited. Existing scoped migration/reservation tests pass; A3 job migration qualification remains PM/part 2. |
| 6.2 | Rejected by native store commit/RETURNING paths, retaining Python int checks; no coercion of generation values. |
| 6.3 | Bounded interoperability/legacy migration succeeds; not a production recovery/all-filesystem qualification. |
| 7.1 | Fixed numeric parsing and branch-aware backports; Hypothesis/boundary tests; independent minimum preserved. |
| 7.2 | Fixed scoped constructors: qualify private real connection before file/directory creation; M1. |
| 7.3 | Fixed: nonblank explicit reason, required provenance, degraded health; no omitted/default override. |
| 7.4 | Selected driver unavailable fails before app/store construction; an existing health engine failure returns structured 503. No fake running service is produced. |

### Checks and exact commands

Common environment used for test/static runs:

```powershell
$env:PYTHONNOUSERSITE='1'; $env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH=(Get-Location).Path.Replace('\','/')+'/src'
New-Item -ItemType Directory -Force .tmp/sqlite1/temp | Out-Null
$env:TEMP=(Resolve-Path .tmp/sqlite1/temp).Path; $env:TMP=$env:TEMP
$env:MYPY_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite1/mypy'
$env:RUFF_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite1/ruff'
# Interpreter in every command:
# D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe
```

Pytest commands used `-q -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src` and `--basetemp=.tmp/sqlite1/<run>`; `-n 2` only for the grouped runs below, otherwise serial.

| Run / selected files or nodes | Outcome / class |
|---|---|
| pytest-stores: test_knowledge_store, test_gemini_call_ledger, test_reference_retrieval, test_gemini_reference_smoke, test_config, test_config_r1_edges, test_config_preservation, test_vlm_diagnostic_config, test_knowledge_runtime, test_knowledge_api, test_evidence_hash_scopes | Initial 928 pass / 3 fail / 4 skip / 13 teardown errors; all three delta failures and native-handle teardown leaks corrected. unit / mock_contract / CPU live |
| pytest-fixes: test_gemini_call_ledger, new driver file, two smoke alias-probe nodes | 100 pass / 1 symlink skip / 2 new-test timing failures; raised only the test bootstrap budget, kept real contention wait short. Existing ledger/smoke failures fixed. |
| pytest-evidence: new driver, test_gemini_reference_smoke, test_gemini_smoke, test_vlm_diagnostic, test_wp9_diagnostic_script, test_knowledge_server | 491 pass / 3 expected-dictionary failures; updated policy/provenance assertions, then those three pass in caller run. |
| pytest-callers: corrected WP9 nodes; test_gemini_editor, test_gemini_flash_lite_planner, test_gemini_requirement_provider, test_requirement_planner, test_correction_runtime, test_knowledge_index, test_editor_route_profiles, test_embedding_gemma2_config, test_wp12_service_profiles, test_wp12_a2_profiles, test_images_edit_mock_isolation | 534 pass / 20 skip / 4 fail; three subclass constructors fixed and pass below; fourth is proven inherited timing fixture. |
| pytest-final-delta: new driver file + three affected test_gemini_editor subclass nodes | 62 pass (59 driver cases + 3 subclass cases); final-delta.txt |
| pytest-binding-progress / pytest-linter-final / pytest-threaded | 4 pass; later linter + binding delta 5 pass; two-thread driver delta 2 pass. All 65 driver cases pass across these selections. |
| pytest-evidence-final: test_evidence_hash_scopes.py test_requirement_pins.py test_knowledge_digest_v2.py test_config.py | 348 pass; evidence-final.txt |
| python -m mypy (project configuration) | Initial four typing findings fixed; final success on 184 source modules. mypy-final.txt |
| python -m ruff format <33 changed/new Python files>; python -m ruff check --fix src tests scripts; python -m ruff format --check src tests scripts; python -m flake8 src tests | Author pass once: format 23 changed / 10 unchanged; Ruff 27 automatic fixes / 4 remaining corrected; format check 494 files; one Flake8 name finding fixed. Focused checks only on subsequently fixed/extended test files pass. No unjustified full rerun. |
| git diff --check; scoped exclusion diff; AGENTS/CLAUDE byte comparison | Pass; excluded/PM-owned files unchanged, no commits/pushes. |
| Source-origin asserts | Pass in live tests, spawned workers, every copied-source mutant and archived-base reproduction. |

A compile/import check is not represented as native-store or inference qualification. Symlink skips are Windows privilege limitations; 18 profile skips have no editor section.

### Reproduction commands

The tables above identify actual runs. Set the common environment, then:

```powershell
$sqlitePython='D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$sqliteSource='D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src'
& $sqlitePython -m pytest -q -n 2 -o "pythonpath=$sqliteSource" --basetemp=.tmp/sqlite1/pytest-stores tests/unit/test_knowledge_store.py tests/unit/test_gemini_call_ledger.py tests/unit/test_reference_retrieval.py tests/unit/test_gemini_reference_smoke.py tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_config_preservation.py tests/unit/test_vlm_diagnostic_config.py tests/unit/test_knowledge_runtime.py tests/unit/test_knowledge_api.py tests/unit/test_evidence_hash_scopes.py
& $sqlitePython -m pytest -q -n 2 -o "pythonpath=$sqliteSource" --basetemp=.tmp/sqlite1/pytest-evidence tests/unit/test_sqlite_driver.py tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_smoke.py tests/unit/test_vlm_diagnostic.py tests/unit/test_wp9_diagnostic_script.py tests/unit/test_knowledge_server.py
& $sqlitePython -m pytest -q -n 2 -o "pythonpath=$sqliteSource" --basetemp=.tmp/sqlite1/pytest-callers tests/unit/test_wp9_diagnostic_script.py::test_live_run_with_test_doubles_writes_a_complete_manifest tests/unit/test_wp9_diagnostic_script.py::test_ledger_busy_timeout_reaches_the_ledger_and_open_failure_is_refused tests/unit/test_gemini_editor.py tests/unit/test_gemini_flash_lite_planner.py tests/unit/test_gemini_requirement_provider.py tests/unit/test_requirement_planner.py tests/unit/test_correction_runtime.py tests/unit/test_knowledge_index.py tests/unit/test_editor_route_profiles.py tests/unit/test_embedding_gemma2_config.py tests/unit/test_wp12_service_profiles.py tests/unit/test_wp12_a2_profiles.py tests/unit/test_images_edit_mock_isolation.py
& $sqlitePython -m pytest -q -o "pythonpath=$sqliteSource" --basetemp=.tmp/sqlite1/pytest-final-delta tests/unit/test_gemini_editor.py::test_settlement_failure_cannot_return_a_successful_candidate_or_retry tests/unit/test_gemini_editor.py::test_pre_dispatch_rights_expiry_after_claim_charges_without_provider_send tests/unit/test_gemini_editor.py::test_cancellation_waits_for_ledger_settlement_without_second_send tests/unit/test_sqlite_driver.py
& $sqlitePython -m pytest -q -n 2 -o "pythonpath=$sqliteSource" --basetemp=.tmp/sqlite1/pytest-evidence-final tests/unit/test_evidence_hash_scopes.py tests/unit/test_requirement_pins.py tests/unit/test_knowledge_digest_v2.py tests/unit/test_config.py
& $sqlitePython -m mypy
& $sqlitePython -m ruff check --fix src tests scripts
& $sqlitePython -m ruff format --check src tests scripts
& $sqlitePython -m flake8 src tests
```

Additional focused runs use test_sqlite_driver.py with -k store_binding_progress, -k 'import_chokepoint or store_binding_progress', and -k threaded_busy under their named basetemps. The fixes selection was test_gemini_call_ledger.py + test_sqlite_driver.py + the two smoke nodes test_canonical_ledger_limits_and_busy_timeout_follow_profile and test_snapshot_never_creates_or_writes_a_ledger. Mutation subprocess commands are verbatim in reports/mutants.json; only their target source expression differs from the copied src. Reproduction commands are documentation, not an instruction to rerun checks on unchanged bytes.

### Mutants

Copy only src into .tmp/sqlite1/mutants/<label>; set PYTHONPATH and pytest pythonpath to that candidate src; child asserts actual import origin before pytest. Canonical interpreter, user-site/bytecode disabled, task-local TEMP/basetemp; serial focused tests. Exact subprocess commands/replacements are retained in reports/mutants.json. The unmutated focused selections pass in final-delta.

| Label | Changed expression | Focused regression | Result |
|---|---|---|---|
| M1 | Minimum/fix guard -> false | test_minimum_gate_precedes_store_file_creation | killed: DID NOT RAISE |
| M2 | Ledger busy predicate -> false | test_real_busy_codes_and_integrity_mapping | killed: busy assertion, both drivers |
| M3 | Knowledge integrity catch -> OperationalError | test_knowledge_constraint_conflict_rolls_back | killed: raw integrity error, both drivers |
| M4 | Parse static module version instead of live SQL row | test_live_identity_gate_and_cleanup | killed: wrong setup refusal for pysqlite3 (stdlib risk case passes) |

No mutant survived; no archived mutant or full-suite replay.

### Self-review / residuals / not_run

| Dimension | Coverage / result |
|---|---|
| Correctness / API / type identity | All scoped connects/catches routed; native DB-API probes, store/caller regressions, real generation and integrity paths. |
| Configuration / literal audit | Required triples, all owning profiles, override/refusal tests and classifications above; correction execution explicitly deferred. |
| Security / provenance / secrets | Origins, exact native binary/wheel hashes, SQL engine/source identity, strict evidence, no alias/fallback; no credential inspection. |
| Lifecycle / concurrency / failure paths | Closing on setup failure, rollback/progress translation, bounded busy waits, owned thread/process completion, mixed WAL limits. |
| Evidence / docs / setup | Import-closure tests pass; producer identity fields and wheelhouse/CI docs updated; prior hashed evidence stale. |
| Git / scope | Only manifest files intended; no commit/push/install; correction jobs and PM files unmodified. |
| Quality / performance | No image/quality or throughput claim; extra live-identity query cost not benchmarked. |

Inherited residual: **test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values**, current and archived base 4d3bee1 both reject its 1120-second candidate-stage fixture before any SQLite work: candidate budget must cover support + editor worker startup + request deadline + cleanup. `git archive HEAD src configs tests` into .tmp/sqlite1/baseline, canonical child with candidate import-origin assert, then that single pytest node reproduces **1 failed** with the identical validation message. Evidence: reports/baseline-failure.txt. Not repaired outside this assignment's storage delta.

`not_run`: Linux native execution/import ordering; hosted Ubuntu/Windows CI; clean-environment installation (explicit no-install rule); full suite (worktree prohibition); GPU/cloud/model/quality/performance; paid/provider/network calls; correction-job/A3 contention/authority/recovery qualification; independent dual high-risk reviews (PM dispatch); two modified protocol-probe test files (constructor-only migration; avoid socket/provider scope).

Lessons for PM: Windows PowerShell strips embedded quotes from a direct python -c program; encode scripts and assert/compile writes. AST insertion at a closing parenthesis is unsafe around trailing comments/UTF-8 offsets; insert after the last syntactic argument. A connection transaction context does not close SQLite native handles; explicitly close test-owned connections. PM-owned LESSONS_LEARNED.md was not edited.

### Part 2: correction_jobs.py inventory at base 4d3bee1

Refresh after A3 attempt 9 merges; the file is unchanged here.

| Kind | Exact lines / call sites |
|---|---|
| Direct import | 14: import sqlite3 |
| Physical connect | 2005: sqlite3.connect in _connection |
| Open exception | 2010: except (OSError, sqlite3.Error) |
| Binding/read exception | 2056: except sqlite3.Error |
| Commit integrity exception | 2134: except sqlite3.IntegrityError |
| Rollback suppression | 3019: with suppress(sqlite3.OperationalError) in _rollback |
| Connection annotations | 818, 850, 860, 883, 949, 983, 1397, 1416, 1992, 2025, 2119, 2368, 2378, 2707, 2736, 2763, 3018 |
| Row factory / isinstance SQLite types / authorizer / progress / backup | No such raw call sites at this base; refresh A3 additions rather than guessing them. |

Part 2 must propagate correction.store.sqlite_policy through limits/factories/workers, gate before database preparation, select rollback suppression correctly, publish actual job-engine health/evidence, remove the named linter exception and qualify A3 concurrency/migration/recovery on both platforms.

## Handoff

- **Current status:** REVIEWING; part 1 ready for independent review, R3 release gated.
- **What was already done:** Scoped implementation/audit, 65 driver regressions, store/config/caller/evidence checks, four killed mutants, approved hashes plus installed Windows binary verified.
- **What the next agent must do:** Two fresh high-risk reviews; triage inherited timing fixture; merge A3/N061, implement part 2, then execute actual Ubuntu/Windows and all-writer qualification. Patch ignored local profiles with required triples before a live run.
- **What must not be repeated:** Installation/provider/GPU calls, copying N061, whole-suite worktree runs, old mutant replays or upgrading bounded interoperability to corruption/quality qualification.
- **Cleanup:** 569.88 MiB removed; reports retained. Protected fixture runs/models/.secrets/link trees were not entered/deleted; exact retained paths in reports/cleanup.json. Remaining synthetic run evidence is deliberately retained under the no-delete rule. All owned test processes finished; no service was started for this implementation.

### Exact paths for one future commit

No staging, commit or push performed. Include the supplied untracked pre-mortem; exclude all .tmp reports/fixtures and wheelhouse artifacts.

```text
.github/workflows/cpu-ci.yml
README.md
configs/README.md
configs/dev.yaml
configs/external-editor.example.yaml
configs/external-knowledge.example.yaml
configs/external-qwen.example.yaml
configs/external-sam3.example.yaml
configs/external-sglang-qwen-image-2-1.example.yaml
configs/external-vllm-omni-flux2-klein-9b.example.yaml
configs/external-vllm-omni-flux2-klein.example.yaml
configs/flux2-klein-native-mask.example.yaml
configs/linux-h200.yaml
configs/qwen-image-2-1.example.yaml
configs/r1-c06-three-route-evaluation.example.yaml
configs/r1-gemini-planner-e2e.example.yaml
configs/r1-private-flux-evaluation.example.yaml
configs/r1-white-mug-e2e.example.yaml
configs/services/correction.example.yaml
configs/services/embedding-b3-single-gpu.example.yaml
configs/services/embedding-b3.example.yaml
configs/services/embedding-gemma2.example.yaml
configs/services/embedding.example.yaml
configs/services/knowledge.example.yaml
configs/vlm-llamacpp.example.yaml
configs/vlm-sglang.example.yaml
configs/vlm-vllm.example.yaml
docs/dependencies-and-environments.md
docs/note/README.md
docs/note/sqlite-driver-part1.md
requirements.txt
scripts/wp9_gemini_diagnostic.py
src/image_correction/config.py
src/image_correction/flux2_private_http.py
src/image_correction/gemini_call_ledger.py
src/image_correction/gemini_reference_smoke.py
src/image_correction/gemini_smoke.py
src/image_correction/images_edit_served_evidence.py
src/image_correction/knowledge_api.py
src/image_correction/knowledge_runtime.py
src/image_correction/knowledge_store.py
src/image_correction/qwen21_qualification.py
src/image_correction/reference_retrieval.py
src/image_correction/requirement_runtime.py
src/image_correction/sqlite_driver.py
src/image_correction/vlm_diagnostic.py
tasks/R3_SQLITE_DRIVER_PREMORTEM_GEMINI.md
tasks/R3_SQLITE_DRIVER_TASK.md
tests/sqlite_support.py
tests/unit/test_correction_runtime.py
tests/unit/test_gemini_call_ledger.py
tests/unit/test_gemini_editor.py
tests/unit/test_gemini_flash_lite_planner.py
tests/unit/test_gemini_multimodal_protocol_probe.py
tests/unit/test_gemini_planner_protocol_probe.py
tests/unit/test_gemini_reference_smoke.py
tests/unit/test_gemini_requirement_provider.py
tests/unit/test_gemini_smoke.py
tests/unit/test_knowledge_api.py
tests/unit/test_knowledge_index.py
tests/unit/test_knowledge_store.py
tests/unit/test_reference_retrieval.py
tests/unit/test_requirement_planner.py
tests/unit/test_sqlite_driver.py
tests/unit/test_vlm_diagnostic.py
tests/unit/test_wp9_diagnostic_script.py
```

## Fix round 1

### Task brief

- **Task / role:** PM-triaged fix round 1; Developer; user-assigned GPT-6.1 Sol / high effort on Codex; no delegation or model override.
- **Objective / scope:** Fix eight merged classes in one attempt; runtime/tests/docs, sibling sweeps, 3-5 delta mutants and requested checks.
- **Current status:** IMPLEMENTING; both reviews read at HEAD e6e1238; candidate dbb8edb.
- **What was already done:** Part-1 implementation and two independent reviews; reuse pre-mortem/native research.
- **Expected output / acceptance:** Tracked reviewer regressions, whole-class fixes, row audit and exact commit manifest.
- **Constraints / what must not be repeated:** No installs/network/provider/GPU/models/secrets inspection/commit/push/local-profile or PM-owned live edits/full suite/correction_jobs.py edits.
- **Preloaded skills:** Repository config-audit and handoff-report.

### Research required before code

Reuse part-1 research; inspect owned-thread cancellation, DB-API identity/origin checks, health and evidence callers. No new external integration/API.

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| SQLite identity/origins | Part-1 research, both reviews, sqlite_driver.py at e6e1238 | Raw source / recorded probes | Keep private qualification, complete runtime binding and close-on-error | source-verified / reused experiment |
| Thread lifecycle | resources.py run_non_abandonable_thread, ledger async methods at e6e1238 | Raw source | Await owned worker completion before cancellation; preserve settlement ordering | source-verified |
| Health/evidence | knowledge_api/store, gemini_smoke/reference_smoke; review probes at e6e1238 | Raw source / probe summaries | Health uses setup identity; evidence compares runtime and policy | source-verified |

### Configuration impact

- Existing SqliteSettings/SqlitePolicy triples under knowledge.store, requirement_planner, vlm_diagnostic and correction.store: canonical minimum and visible accepted-risk validation; no fields/defaults/profile edits.
- knowledge.store.max_read_connections: health opens no connection; data admission unchanged.
- requirement_planner triple: bind producer ledger policy, config digest and runtime evidence; unavailable driver translates to refusal.
- Ledger busy timeout/lifecycle: unchanged budgets, owned off-loop provenance, cancellation waits; no extra settlement/retry.
- Models/providers/endpoints/devices/dtype/RAM/VRAM/workers/batch/inference/directories: unchanged. Test scratch under .tmp/sqlite-f1. Correction runtime remains part 2 / R3 release gate.

Completion dispositions, audit and checks follow below.

### Completion report

**Result:** READY for scoped delta review; R3 release remains gated. All eight merged items are addressed. Nineteen tracked paths changed; branch `r3-sqlite-driver-20261008`, HEAD unchanged at `e6e12382811603c04936dad64ef5241538a51a38`. No staging, commit or push.

### Per-item disposition and sibling sweep

| Item / class | Disposition and tracked regressions | Sibling sweep |
|---|---|---|
| 1 — Claude F1: liveness/integrity and connection bounds | Health reads `sqlite_engine_identity` from the qualified setup adapter, opens no file/connection, and catches only SqliteSetupError for SQLite 503. `test_health_after_rollback_does_not_signal_restart` and `test_health_held_read_slot_opens_no_connection` cover both drivers; original store stays poisoned even though health is 200. Restart demonstration retains the lost-commit hazard, never recommends restart. | Knowledge health is the only changed health route; existing GPU-cleanup 503 reasons preserved. Knowledge data/status paths retain admitted owned-thread reads; retrieval engine identity already returns setup identity. |
| 2 — SOL-1 / Claude N1: async blocking and ownership | New ledger `read_sqlite_identity` awaits the existing non-abandonable worker. Diagnostic settings/local results await it, translating GeminiCallLedgerError into VlmDiagnosticError even after settlement. Both-driver native DELETE/exclusive-lock heartbeat regression; pre/post-paid cancellation and failure tests assert no second settlement or dispatch. | Both generic smoke producers; reference setup/binding, per-call rows, report identity; SQLite-reading pre-dispatch witness callback now runs in an owned worker. The correction-route callback was inspected and its 19 tests pass. WP9 remains synchronous. |
| 3 — SOL-2: provenance admission | Concurrency loader compares all eight runtime fields, binds all three planner policy fields into config digest, translates unavailable driver into refusal; both producers reject a mismatched supplied ledger before dispatch. Positive unchanged-report admission precedes tamper tests. | Reference loader already compares complete identity: five mismatch regressions kill RA, and new unavailable-driver refusal test covers setup translation. `rg sqlite_identity src scripts` finds no additional evidence loader consuming the new field. Schema consistency still rejects a forged fix flag. |
| 4 — Claude F3: missing negative tests | Origin tests cover pysqlite3 project-prefix/distribution path, native-module parent and stdlib wrapper origin; both-driver file-connection identity mismatch asserts refusal and actual closure. RA/RB/RC are killed. | Each selected origin boundary and connection cleanup checked independently; no import fallback or exception alias introduced. Stdlib native-extension origin remains outside the existing wrapper-origin contract, as in the review. |
| 5 — Claude F2: untracked profile dependence | Profile test uses `git ls-files -- configs` and tracked YAML paths. A tracked regression forbids filesystem `rglob`; the archived old test function trips that guard without creating/editing a local profile. | No shipped or local profile changed; normal schema loading still validates any deliberately selected local profile. |
| 6 — validation: invisible reasons / noncanonical versions | Version components use canonical ASCII integers (0 or nonzero-leading, at most three digits). Risk reason must contain a visible ASCII glyph U+0021–U+007E; other Unicode text is retained verbatim, length bound unchanged. Hypothesis canonical/leading-zero, arbitrary-reason and invisible-only invariants pass. | Shared SqlitePolicy supplies all four SqliteSettings owners and runtime evidence validation. Existing invalid spelling/type/Unicode-digit/required-field tests also pass. Conservative visible alphabet is documented explicitly, with no hidden normalization. |
| 7 — import-linter bypass | AST alias resolution covers from-import/aliases, importlib and util aliases, find_spec, builtins import aliases, positional/keyword names and literal-name variables. Ten alias regressions; miniature scripts-tree regression proves scan coverage. | Scans src and scripts; only exact sqlite_driver.py chokepoint plus the named correction_jobs.py part-2 exception. No new production native imports outside the chokepoint. Arbitrary computed module names are not claimed resolved. |
| 8 — documentation | Deployment and architecture document every public health identity field, degradation, setup errors, no store reads, rollback refusal and GPU liveness. README sentence moved beside platform/setup context. N061 link replaced by a branch-resolving task research reference, explicitly noting r3-a3 / A3 merge arrival. Dependency heading spacing and note index updated. | Changed documentation agrees with implemented health/evidence/policy contracts; N061 is neither copied nor claimed present. |

Research supplement: retained Sol `probes.py` and `linter_probe.py` read in full (project-owned probe source at this HEAD). Claude probe files were deleted by that reviewer; their full recorded steps/results were read and reproduced as tracked tests. Current regression heartbeat releases the lock through the event loop, making loop availability observable rather than relying on elapsed-time tolerance.

### Configuration audit

All model/family/variant/task/format/provider/endpoints/device topology/dtype/RAM/VRAM/workers/batch/geometry/inference/seed/directory/retry/deadline values remain unchanged. Each existing policy owner is listed separately; profiles are the unchanged tracked inventory from part 1.

| Operational value / path | Validation / behavior | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|
| knowledge.store.sqlite_driver | Exact selected engine; health setup identity; origin gates | dev, H200, knowledge/embedding profiles | profile override; origin gates; both-driver health regressions | configurable |
| knowledge.store.sqlite_minimum_version | Canonical ASCII triplet; independent minimum/fix gates unchanged | same | canonical/leading-zero Hypothesis; existing minimum pre-file test | configurable |
| knowledge.store.sqlite_accepted_risk | Null or bounded reason containing visible ASCII; health degradation | same | arbitrary/invisible Hypothesis; health engine/degradation tests | configurable |
| requirement_planner.sqlite_driver | Producer policy equality; complete evidence comparison and digest binding | all non-null planner profiles | producer refusal; every-field tamper; unavailable-driver; hash override tests | configurable |
| requirement_planner.sqlite_minimum_version | Canonical triplet, digest and identity binding | same | version property; minimum tamper/hash override | configurable |
| requirement_planner.sqlite_accepted_risk | Visible reason, exact identity/digest binding | same | risk properties; risk tamper/hash override | configurable |
| vlm_diagnostic.sqlite_driver | Selected live provenance queried in owned worker | dev diagnostic block | both-driver exclusive-lock heartbeat before/after paid call | configurable |
| vlm_diagnostic.sqlite_minimum_version | Shared canonical validator; existing runtime gate | same | required-value/ambiguous policy and version properties | configurable |
| vlm_diagnostic.sqlite_accepted_risk | Shared visible-text validator; actual identity retained | same | risk properties; diagnostic provenance result assertion | configurable |
| correction.store.sqlite_driver | Required schema only here; runtime migration deferred | dev, H200, correction/route profiles | tracked policy inventory/override | configurable; part-2 release gate |
| correction.store.sqlite_minimum_version | Shared canonical validator; runtime gate deferred | same | version properties / required-value checks | configurable; part-2 release gate |
| correction.store.sqlite_accepted_risk | Shared visible-text validator; runtime provenance deferred | same | risk properties / required-value checks | configurable; part-2 release gate |
| knowledge.store.max_read_connections | Existing semaphore bounds data reads; health opens zero connections | dev / knowledge profiles | held max_read_connections=1 regression, both drivers | configurable |
| Ledger busy timeout / read and pre-dispatch lifecycle | Existing budgets; worker ownership until completion; unchanged settlement/transport order | existing planner/diagnostic profiles | 1000 ms contention probe; cancellation/failure settlement counts; editor/reference/route suites | configurable (budget); safety-bound (ownership) |
| Runtime evidence fields, health statuses, policy digest keys | Complete identity equality; strict schema; fixed public status/reason fields | report / health schemas | positive admission then per-field tamper; health setup 503; evidence hash scopes | protocol-bound |
| Canonical parser width, existing 1024 limit, visible alphabet | Bounded syntax and explicit acceptance allowlist, not deployment choices | policy docs | Hypothesis and ambiguity tests | protocol-bound (syntax/limit); safety-bound (visible acceptance) |
| Origin containment / per-connection recheck / close-on-error | Existing fail-closed gates retained | selected project environment | origin and actual-closure tests; RB/RC | safety-bound |
| Dependency pins / approved wheel hashes / fix floors | Unchanged artifact identity and upstream safety floors | requirements / CI / part-1 note | existing pins/floor tests in main run; wheel download/install not_run | artifact-bound (wheel); safety-bound (fix floors) |
| Test-only fixtures, clocks, native lock budgets and payloads | Labelled CPU/mock contracts; no provider qualification | tests only | focused suites; M4/M5 | test-only |

No new source default, ignored new setting or unclassified literal. Correction runtime omission is explicitly the requested part-2 release gate.

### Checks and exact commands

Common environment and command prefixes (canonical Python/pip and worktree import origin were asserted before tests; mutant children assert their own copied import origin):

```powershell
$env:PYTHONNOUSERSITE='1'; $env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src'
$env:TEMP=(Get-Location).Path+'/.tmp/sqlite-f1/temp'; $env:TMP=$env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY=(Get-Location).Path+'/.tmp/sqlite-f1/hypothesis'
$env:MYPY_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite-f1/mypy'
$env:RUFF_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite-f1/ruff'
$sqlitePython='D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$sqliteSource=$env:PYTHONPATH
# All pytest runs:
# -q -p no:cacheprovider -o "pythonpath=$sqliteSource" --basetemp=.tmp/sqlite-f1/<run>
# -n 2 only for initial/final/smoke selections and route-delta; remaining runs serial.
```

Main command: `& $sqlitePython -m pytest -q -n 2 -p no:cacheprovider -o "pythonpath=$sqliteSource" --basetemp=.tmp/sqlite-f1/final` followed by these exact paths:

```text
tests/unit/test_sqlite_driver.py tests/unit/test_knowledge_store.py tests/unit/test_gemini_call_ledger.py tests/unit/test_reference_retrieval.py tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_smoke.py tests/unit/test_vlm_diagnostic.py tests/unit/test_gemini_editor.py tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_config_preservation.py tests/unit/test_vlm_diagnostic_config.py tests/unit/test_knowledge_runtime.py tests/unit/test_knowledge_api.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_editor_route_profiles.py tests/unit/test_embedding_gemma2_config.py tests/unit/test_wp12_service_profiles.py tests/unit/test_wp12_a2_profiles.py tests/unit/test_knowledge_index.py tests/unit/test_requirement_pins.py
```

| Check / exact selection | Actual result / evidence |
|---|---|
| Main requested selection above | 1470 passed, 24 skipped, 2 failed, 201.45 s; [tests.txt](../.tmp/sqlite-f1/reports/tests.txt). Failures: extra None broke a monkeypatched binding signature (fixed); existing 500 ms bootstrap deadline expired under xdist (no bootstrap change; serial passes). This was not a wholly green single invocation. |
| failure-delta: test_gemini_call_ledger.py::test_legacy_wal_bootstrap_waits_only_within_configured_budget; test_gemini_reference_smoke.py::test_ledger_change_between_snapshot_and_open_is_refused_before_any_reservation; ::test_reference_ledger_reads_all_run_off_loop | 3 passed, 4.08 s; [failure-delta.txt](../.tmp/sqlite-f1/reports/failure-delta.txt). Both main-run failures resolved in focused execution. |
| smoke-corrected: test_gemini_smoke.py | 24 passed, 6.95 s; [smoke-corrected.txt](../.tmp/sqlite-f1/reports/smoke-corrected.txt). Final positive admission and substantive tamper tests. |
| added: test_sqlite_driver.py::test_import_chokepoint_scans_scripts; test_gemini_reference_smoke.py::test_reference_unavailable_sqlite_runtime_refused | 2 passed, 3.37 s; [added.txt](../.tmp/sqlite-f1/reports/added.txt). Subsequent raw-regex lint correction does not change the tested path. |
| route-delta: test_gemini_correction_route.py, -n 2 | 19 passed, 5.71 s; [route-delta.txt](../.tmp/sqlite-f1/reports/route-delta.txt). Covers the second production pre-dispatch callback consumer. |
| Initial driver/smoke/reference/diagnostic files, -k 'sqlite or provenance or off_loop or producer_refuses' | 123 passed, 2 failed (test-only guard left active after health; fixed), 20.94 s; initial.txt retained. |
| Ruff: python -m ruff check src tests scripts | One broad sweep found four import-order errors; focused --fix corrected all four, output `Found 4 errors (4 fixed, 0 remaining).` Later edited/new test files received scoped checks; final outputs `All checks passed!` Logs: ruff.txt, ruff-fixed.txt, lint-delta.txt, lint-added.txt, lint-added-fixed.txt. |
| Format: python -m ruff format --check src tests scripts | **Exact output: `494 files already formatted`** ([format.txt](../.tmp/sqlite-f1/reports/format.txt)). Broad check once. Later source/test delta check: `2 files already formatted`; added test files were formatted, then linted. Initial changed-file formatting: 6 reformatted / 6 unchanged. |
| python -m flake8 src tests | No output; flake8.txt, broad run once. |
| python -m mypy | **`Success: no issues found in 184 source files`**; project pyproject.toml configuration, [mypy.txt](../.tmp/sqlite-f1/reports/mypy.txt), broad run once. Later conditional call preserves types; no broader type/API change. |
| git diff --check; scoped status/diff; AGENTS/CLAUDE bytes | Clean diff; excluded configs, correction_jobs.py and PM-owned live files unchanged; instruction copies byte-identical. |

Evidence classes: unit / mock_contract / Windows CPU native SQLite. Six skips require unavailable symlink privileges; eighteen profiles intentionally have no editor. No cloud/GPU/quality/performance claim.

Test-authoring corrections: one initial guard scope error; a scripted replacement assertion prevented a fixture edit (rerun corrected it); initial concurrency reports had zero real-clock overlap on Windows and gave vacuous refusals. Final tests use the existing logical-clock pattern and assert unchanged-report admission first. Only affected selections were repeated.

### Archived-candidate regressions and targeted mutants

No full-suite/base replay. Archived `dbb8edb` src and all mutant src stayed under the task scratch; every child asserted imported source before invoking pytest.

| Target / focused tests | Result |
|---|---|
| dbb8edb health rollback and held slot, both drivers; native diagnostic heartbeat pre/post paid, both drivers; canonical/invisible properties | 10 substantive failures / 9 pass in the initial archived selection (the initial concurrency cases were vacuous and are superseded below); [dbb8edb.txt](../.tmp/sqlite-f1/reports/dbb8edb.txt). |
| dbb8edb corrected concurrency identity cases | 7 failed / 1 passed (fix-flag inconsistency already rejected by schema); [dbb8edb-sol2.txt](../.tmp/sqlite-f1/reports/dbb8edb-sol2.txt). |
| dbb8edb producer policy refusals, diagnostic and qualification | 2 failed (DID NOT RAISE); dbb8edb-producers.txt. |
| dbb8edb original tracked profile test with forbidden rglob | AssertionError `ignored profile filesystem scan`; no local file created/edited; dbb8edb-F2.txt. |
| RA: remove reference engine comparison; five reference identity tamper cases | Killed: 5 DID NOT RAISE failures; RA.txt. |
| RB: disable per-connection identity check; both-driver mismatch/closure test | Killed: 2 DID NOT RAISE failures; RB.txt. |
| RC: disable pysqlite3 origin condition; four origin tests | Killed: project-prefix case DID NOT RAISE; 1 failed / 3 pass. Distribution/native/stdlib forms refuse at surviving gates; RC.txt. |
| M4: owned identity read becomes synchronous; four native heartbeat cases | Killed: 4 event-loop-heartbeat failures; M4.txt. |
| M5: remove concurrency identity comparison; corrected eight tamper cases | Killed: 7 DID NOT RAISE failures / 1 schema refusal; M5.txt. Initial vacuous 8-pass mutant run retained in delta-checks.txt as superseded, never counted as killed. |

Exact child commands/source replacements: [delta_checks.py](../.tmp/sqlite-f1/reports/delta_checks.py), [corrected_checks.py](../.tmp/sqlite-f1/reports/corrected_checks.py), corrected-mutations.json and producer-baseline.json. Target file hashes/results: [mutants.json](../.tmp/sqlite-f1/reports/mutants.json). RA/RB/RC/M4 were not replayed after unrelated binding-signature/test-clock fixes; their targeted bytes/selections are unchanged.

### Self-review, residuals and not_run

| Dimension | Disposition |
|---|---|
| Correctness / edge and failure paths | Complete merged-list/sibling sweep; setup vs integrity, positive evidence admission, native origin/refusal/close checks, no fallback. |
| Configuration / literals | Every affected triple, resource bound and lifecycle row above; no profile default changes; visible alphabet documented. |
| Security / evidence / secrets | Full identity/policy admission; new negative tests kill surviving mutants; no credential access, payload copying or authority expansion. |
| Concurrency / cancellation / lifecycle | Owned reads and callback drain; pre/post-paid heartbeat and cancellation/failure settlement assertions; editor/reference/correction-route tests. |
| API / platform / docs | Existing DB-API/thread APIs reused; Windows native evidence only; explicit health fields and valid branch-local research reference. |
| Tests / scope / Git | Required selection plus risk-focused additions; all observed failures addressed in focused runs; no full-suite/worktree/PM/part-2 publication work. |
| Quality / performance | Not measured; mock report labels never become provider qualification. |

Required residuals: CI still selects PyPI's best compatible wheel, so a later different compatible artifact can make CI fail closed at the approved hash check; `warnings.catch_warnings` remains process-global/non-thread-safe; correction_jobs.py part 2 remains an R3 release gate. Observed bootstrap timing sensitivity under two-worker load is retained as a test/environment residual; serial passed and bootstrap logic was not changed.

**not_run:** Linux native/import-order execution; hosted Ubuntu/Windows CI; wheel availability/download/installation; full suite; GPU/model/provider/network/paid calls; live quality/performance; correction-job/A3 all-writer migration/recovery; fresh independent delta reviews (PM responsibility). No unchanged wheel/native qualification or old author mutant replay.

**Cleanup:** removed 215.82 MiB of owned source copies, caches and disposable test scratch. Retained 179.72 MiB: small cited reports plus 477 protected ledger/run/model/credential/link entries (mostly synthetic test runs and ledgers); no protected tree was entered for deletion. [cleanup.json](../.tmp/sqlite-f1/reports/cleanup.json) lists exact retained entries. All owned workers/threads/process sessions finished; no server started. PM-owned LESSONS_LEARNED.md was not edited; test-authoring corrections above are the handoff lesson.

### Exact paths for one commit

Exclude all .tmp reports/fixtures; do not include the existing review commits as new file edits.

```text
README.md
docs/architecture.md
docs/dependencies-and-environments.md
docs/deployment.md
docs/note/README.md
docs/note/sqlite-driver-part1.md
src/image_correction/gemini_call_ledger.py
src/image_correction/gemini_editor.py
src/image_correction/gemini_reference_smoke.py
src/image_correction/gemini_smoke.py
src/image_correction/knowledge_api.py
src/image_correction/knowledge_store.py
src/image_correction/sqlite_driver.py
src/image_correction/vlm_diagnostic.py
tasks/R3_SQLITE_DRIVER_TASK.md
tests/unit/test_gemini_reference_smoke.py
tests/unit/test_gemini_smoke.py
tests/unit/test_sqlite_driver.py
tests/unit/test_vlm_diagnostic.py
```

### Handoff

- **Current status:** REVIEWING; fix round 1 READY for scoped delta review, R3 release gated.
- **What was already done:** Whole merged list fixed; required selection plus focused repairs/additions and caller sweep; configuration audit; five killed mutants; archived dbb8edb failures; permitted cleanup.
- **What the next agent must do:** Review only this delta and listed fixed classes; PM decides integration. Retain wheel/warning residuals and part-2/platform/all-writer gates.
- **What must not be repeated:** Provider/install/GPU/network calls, local-profile/PM-owned edits, full-suite worktree runs, unchanged mutant/base replay, protected-evidence deletion or treating synthetic cloud-shaped reports as live qualification.


## Attempt 2

### Task brief

- **Task name / role:** SQLite part 1 redesign, Developer; user-assigned GPT-6.1 Sol / high effort on Codex. No delegated implementation or review claimed.
- **Objective:** Close Sol F1/F2 and Claude N1/N2, preserving every confirmed fix.
- **Current status:** IMPLEMENTING; base d9deac7 (runtime/test bytes equal ee4aa4a).
- **What was already done:** Both reviews and retained Sol probe source read fully. Reused cross-family attack catalogue (Claude N1-N5 and Sol schedules).
- **Scope / expected output:** Editor/route/registry admission, reference witness preparation, risk validation, tracked regressions, docs and this append; exact manifest at completion.
- **Acceptance criteria:** Invariants below; requested scoped/static checks; 3-6 targeted mutants; old-candidate refusal regressions.
- **Constraints:** Read-only canonical venv; scratch .tmp/sqlite-a2; no installs/network/provider/GPU/model calls, secrets access, commits/pushes or PM-owned live-file edits.
- **Preloaded skills:** Repository config-audit and handoff-report.
- **What must not be repeated:** Unchanged review probes/mutants/full suite; doubles are not provider evidence.

### Invariants / plan

1. Blocking durable authorization, provenance and witness preparation finishes off-loop. Final task cancellation, candidate/request deadlines, destination expiry/revocation and one-use operation admission run synchronously on the loop immediately before SDK dispatch, without an await/thread/scheduling gap.
2. Risk reason is null or 1..1024 printable ASCII characters U+0020..U+007E with at least one non-space glyph; any disallowed code point anywhere refuses. Accepted text stays verbatim.
3. Preserve AST attribute-name detection plus aliases; health docs describe startup refusal.
4. Split preparation/admission hooks; mint registry-owned tokens after durable validation, bound to exact registry/authorization and revocation state. Sweep all Gemini async callers. N4 hardening optional.
5. Track three Sol schedules and randomized interleavings, task cancellation, preparation/refusal/retry, reference accounting, mixed Unicode properties and linter forms; replay regressions on ee4aa4a, mutate changed lines, run requested checks, self-review and owned cleanup.

### Research required before code

Inspect asyncio scheduling/cancellation, durable versus live registry checks and all async hook/provenance consumers. Reuse existing SQLite primary-source evidence and installed library source; online research is forbidden by this brief.

### Configuration impact

- SqlitePolicy/SqliteSettings tighten sqlite_accepted_risk in knowledge.store, correction.store, requirement_planner and vlm_diagnostic. Profiles (null reasons), selected drivers/minima, evidence fields and the 1024 bound stay unchanged.
- GeminiEditorSettings timeout/concurrency/retry values and CandidateExecutionContext candidate/support deadlines/cancellation stay explicit. Admission lifecycle changes; registry expiry/revocation/one-use ownership are safety invariants, no deployment default.
- Reference ledger/witness preparation stays off-loop through a separate hook. Provenance remains owned worker work.
- No model/family/variant/task/format/provider/endpoint/artifact/device/dtype/RAM/VRAM/worker/batch/geometry/inference/seed/retry/path/cache/output setting changes. Only test temp uses the assigned scratch. Correction-job migration remains part 2.

### Research evidence

| Question | Source/version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Worker scheduling / cancellation | resources.py and retained Sol probes at d9deac7; installed CPython 3.12.10 asyncio.to_thread / Task.cancel | Raw | to_thread awaits executor work; cancellation increments pending count immediately. Owned drain is separate from final admission | source-verified / recorded experiment |
| Durable vs live rights | reviewed_authorizations.py / correction_jobs.py at d9deac7 | Raw | Route authorization is immutable; validator reads artifacts/store. Expiry and in-process revocation must be live release checks | source-verified |
| Gemini siblings | editor, correction route, reference smoke, smoke and diagnostic source at d9deac7 | Raw | Route hook mixes durable/live checks; witness hook reads ledger/writes file; report provenance is not authority | source-verified |
| SQLite APIs / fix floors | docs/note/sqlite-driver-part1.md and part-1 research table | Raw | Existing pinned APIs/floors reused unchanged; no new installation claim | documented via existing research |
| Whole-string policy | User invariant; SqlitePolicy, SqliteSettings and evidence schema | Raw | Explicit ASCII choice avoids default-ignorable/category ambiguity; reject any outside code point | user requirement / source-verified |

### Completion report

Results follow after implementation and checks.


### Research supplement and per-item disposition

| Item / class | Disposition | Sibling sweep / tracked evidence |
|---|---|---|
| Sol F1, P1 authorization handoff | Fixed: owned worker preparation; synchronous on-loop admission immediately before SDK invocation. Final registry admission consumes an exact token, checks expiry/revocation, and performs no durable reads. | Real route revocation, cancellation flag, candidate and support deadlines refuse; 12 seeded queue-order interleavings refuse. Direct adapter proves same-loop check-to-dispatch order, pending task cancellation (with/without hook), cancellation during preparation, preparation failure and per-retry re-admission. |
| F1 cancellation reader sibling | Fixed: CandidateExecutionContext now carries an explicit in-memory dispatch_cancel_requested signal. Coordinator wires its existing cancellation/deadline events. Durable cancel_requested remains in off-loop preparation. Missing dispatch signal refuses. | Coordinator test forbids get_job while reading final signal; route probes forbid durable cancellation reads on the running loop. Context's nullable default means unknown authority, not an operational default/fallback. OpenAI route consumers retain existing behavior; sibling suite passes. |
| Sol F2 / Claude N3, P2 validation allowlist | Fixed: whole string printable ASCII U+0020..U+007E; minimum one non-space glyph; existing 1024 bound. Pydantic reason fields disable whitespace stripping so edge controls cannot disappear and accepted reasons remain verbatim. | Hypothesis mixed-string generator independently inserts every non-ASCII/control range; SqlitePolicy and SqliteSettings refuse. Eighteen explicit mixed Unicode/control/combining/private/surrogate/separator/filler siblings refuse. Bounds, spaces and edge controls; health/evidence accept only validated reasons. ee4aa4a accepts the forbidden forms. |
| Claude N1, P3 static inventory | Fixed: attribute-name rule restored alongside qualified aliases and literal-name variables. | loader assignment, self.importer.import_module, importlib.__import__, self.importer.find_spec; all 14 forms pass. Old function fails four new cases. Existing scripts scan/chokepoint tests retained. Computed arbitrary names remain outside this static inventory. |
| Claude N2, health docs | Fixed: setup errors prevent store/app construction; defensive 503 described conditionally. | architecture.md and deployment.md; no health runtime branch or existing confirmed health fix changed. |
| Claude N4, paid diagnostic evidence | Deferred residual, as permitted. | Post-settlement provenance read cancellation/error can still prevent stage evidence writing; accounting remains settled. Fixing the older settlement/client-close evidence-loss class is separate work; no N4 improvement claimed. |
| Claude N5 / other confirmed fixes | Retained. | Git-backed profile inventory still requires a checkout and git on PATH. Health setup-only identity, store read limits, origin checks/closure, policy/runtime evidence binding, canonical versions and owned read drain were unchanged and covered in requested selection. |

Async consumer sweep: correction route is the only final authorization callback; reference smoke is the only blocking witness callback (now preparation). Both smoke producers' identity reads and diagnostic _request_settings reads stay in owned workers and produce provenance, never dispatch authority. Reference binding/open/row/report reads remain off-loop. Gemini planner has no callback/provenance move in fix round 1 and is unchanged; broader A3 transport/lifecycle qualification is not claimed.

Additional primary-source evidence: installed CPython 3.12.10 WeakKeyDictionary pop/setitem (exact token identity, weak ownership), Pydantic 2.13.5 StringConstraints(strip_whitespace=False), and pinned google-genai 2.23.0 Interactions call contract checked by the existing installed-API test in the main selection. Raw local source/signature report: [local-api-source.txt](../.tmp/sqlite-a2/reports/local-api-source.txt). No external API invented; no online research or installs. Token __reduce__ uses Never and refuses serialization. Immutable persisted route authorizations have no replacement/revocation API; new revocation is explicitly local to the owning registry and permanently blocks that authorization's new/prepared tokens. Cross-process/durable revocation is not introduced.

### Configuration audit

Changed values/behavior only; driver/minimum, profiles, resource budgets, artifacts, provider and inference configuration remain the confirmed fix-round-1 audit above.

| Operational value / behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Knowledge accepted risk | knowledge.store.sqlite_accepted_risk | Shared whole-string ASCII policy, raw spaces retained | Existing dev/H200/knowledge/embedding profiles, null unchanged | mixed_disallowed_risk_reason_refused; only_validated_risk_reason_serializes, both drivers | configurable |
| Planner accepted risk | requirement_planner.sqlite_accepted_risk | Same shared policy | All non-null planner profiles unchanged | mixed property; profile_policy_and_override; smoke/evidence tests | configurable |
| Diagnostic accepted risk | vlm_diagnostic.sqlite_accepted_risk | Same shared policy | Existing dev diagnostic block | mixed property; config/diagnostic tests | configurable |
| Correction accepted risk | correction.store.sqlite_accepted_risk | Same shared schema; runtime remains part 2 | Existing correction/route profiles | mixed property; profile inventory/config tests | configurable |
| Risk evidence serialization / exact spaces | SqliteRuntimeIdentity.accepted_risk / SqliteSettings.sqlite_accepted_risk | Field-local strip_whitespace=False; whole policy before acceptance | Existing health/report schemas | risk_reason_preserved_verbatim_in_config_and_evidence; bounds_and_edge_controls_refused; health/evidence refusal | protocol-bound |
| Printable reason alphabet / visible minimum / length | Shared SqlitePolicy | U+0020..U+007E only, at least one non-space, <=1024 | Documented note | reason oracle/property, 18 mixed probes, ! and 1024/1025 boundaries | safety-bound (alphabet/minimum); protocol-bound (existing length) |
| Candidate and support deadlines | CandidateExecutionContext.deadline_monotonic / support_deadline_monotonic from candidate_policy | Live monotonic checks before/after token consumption, no yield | Existing correction route profiles | real_route_resume_gap_refuses deadline/support_deadline; M6; coordinator deadline tests | configurable |
| Final cancellation signal / missing signal | CandidateExecutionContext.dispatch_cancel_requested from coordinator-owned events | Required for Gemini release; no store read; None refuses | Internal contract, no profile choice | dispatch_cancel_signal_reads_no_store_and_tracks_cancel; missing_synchronous_cancellation_admission_refuses; route flag schedule | safety-bound |
| Task cancellation / operation ownership | Existing asyncio task / _OwnedGeminiCall | Pending cancelling count checked at final handoff; owned worker drains | Existing lifecycle, no new user field | pending_task_cancel; pending_cancel_without_callback; cancel_during_preparation; route cancellation tests; M2 | safety-bound |
| Destination token identity, single use, expiry/revocation | Registry + exact ReviewedExecutionAuthorization | Mint after durable checks; weak-key ownership; consume under lock; reject forged/cross-registry/reused/revoked/expired/wrong authorization | Existing immutable route authorization expiry; no deployment default | prepared_dispatch_admission_is_live_and_exact; revocation_during_preparation; cancelled token weak retention; M4/M5 | safety-bound |
| Preparation / witness read lifecycle | Existing ledger policy and reference accounting paths/busy timeout | Owned worker finishes before final loop check; cancellation retains drain/closure | Existing planner/reference profiles | reference_ledger_reads_all_run_off_loop; preparation failure/cancellation; reference suite | safety-bound |
| Concurrency, retries and request timeout | Existing GeminiEditorSettings and correction cloud budget | Unchanged settings; admission repeated on every safe retry | Existing Gemini/route profiles | safe_retry_repeats_preparation_and_final_admission; existing configured retry/timeout/overlap tests | configurable |
| Refusal labels / SDK arguments / static import names | Existing editor result and import contracts | No schema/status renaming; direct pinned SDK invocation | Existing reports/protocol | existing installed API/retry tests; linter aliases/chokepoint | protocol-bound |
| Test clocks, seed 130, 12 queue schedules, 30-second hang guards and dummy policies | Tests only | Explicit labelled doubles; bounded native SQLite and synthetic images | Tests only | focused regressions and old-candidate replay | test-only |

No material source default or ignored deployment field added. Model identity/format/provider/endpoints/device topology/dtype/RAM/VRAM/workers/batch/geometry/steps/guidance/strength/seed, deployment retries/timeouts and cache/temp/output directory settings are unchanged. Test TEMP/TMP/basetemp/caches are explicitly rooted under .tmp/sqlite-a2; existing project_tmp/registry fixtures retain their own .tmp/tests ownership and teardown.

### Checks, commands and results

Common environment (also inherited by every mutant/replay child):

~~~powershell
$env:PYTHONNOUSERSITE='1'; $env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src'
$env:TEMP=(Get-Location).Path+'/.tmp/sqlite-a2/temp'; $env:TMP=$env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY=(Get-Location).Path+'/.tmp/sqlite-a2/hypothesis'
$env:MYPY_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite-a2/mypy'
$env:RUFF_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite-a2/ruff'
$sqlitePython='D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
~~~

Canonical interpreter/pip confirmed: CPython 3.12.10 / pip 25.0.1; worktree image_correction origin asserted before tests. Every copied-source child asserts its own exact origin and sets both PYTHONPATH and -o pythonpath with forward slashes. All pytest commands use -p no:cacheprovider and task-local --basetemp; -n 2 is the maximum, focused/mutant runs serial.

Main command: python -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=.tmp/sqlite-a2/main followed by exactly:

~~~text
tests/unit/test_sqlite_driver.py tests/unit/test_knowledge_store.py tests/unit/test_gemini_call_ledger.py tests/unit/test_reference_retrieval.py tests/unit/test_gemini_reference_smoke.py tests/unit/test_gemini_smoke.py tests/unit/test_vlm_diagnostic.py tests/unit/test_gemini_editor.py tests/unit/test_gemini_correction_route.py tests/unit/test_reviewed_authorizations.py tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_config_preservation.py tests/unit/test_vlm_diagnostic_config.py tests/unit/test_knowledge_runtime.py tests/unit/test_knowledge_api.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_editor_route_profiles.py tests/unit/test_embedding_gemma2_config.py tests/unit/test_wp12_service_profiles.py tests/unit/test_wp12_a2_profiles.py tests/unit/test_knowledge_index.py tests/unit/test_requirement_pins.py
~~~

| Check | Actual result / report |
|---|---|
| Main requested scoped selection | **1647 passed, 24 skipped**, 234.32 s; [tests.txt](../.tmp/sqlite-a2/reports/tests.txt). Six unavailable Windows symlink privileges and eighteen profiles with no editor. |
| After cancellation-callback/serialization-type repair: test_candidate_coordinator.py, test_gemini_correction_route.py, test_reviewed_authorizations.py, test_openai_images_correction_route.py, test_evidence_hash_scopes.py; -n 2, cancellation-delta basetemp | **421 passed**, 92.77 s; [cancellation-delta.txt](../.tmp/sqlite-a2/reports/cancellation-delta.txt). No repeat of unchanged broad selection. |
| Final isolated route guards, randomized schedules and retry hook: route/editor -k 'safe_retry_repeats or real_route_resume_gap_refuses or randomized_route', final-probes basetemp | **6 passed**, 4.00 s; [final-probes.txt](../.tmp/sqlite-a2/reports/final-probes.txt). Deadline/cancel double isolated from revocation; durable cancellation forbidden on loop. |
| Initial new delta selection | **39 passed, 18 failed**, 7.05 s; [delta.txt](../.tmp/sqlite-a2/reports/delta.txt). Harness mistakes: wrong refusal-code expectation (10 cases), missing store-double route lookup (8). Corrected without runtime accommodation. |
| Corrected affected delta, -k 'final_admission or final_dispatch or resume_gap or randomized or preparation or prepared_dispatch' | **20 passed**, 4.34 s; delta-fixed.txt. |
| Added pending-cancel/owned-drain/space-boundary checks | **9 passed**, 2.16 s; additional.txt. Included in main selection. |
| python -m ruff check src tests scripts | **All checks passed!**; [ruff.txt](../.tmp/sqlite-a2/reports/ruff.txt). Preparatory scoped fix: one import-order error fixed; later changed files checked clean. |
| python -m ruff format --check src tests scripts | Exact output: **494 files already formatted**; [format.txt](../.tmp/sqlite-a2/reports/format.txt). Later changed-file check: **6 files already formatted**, format-delta.txt. |
| python -m flake8 src tests | No output, exit 0; flake8.txt (once broad). |
| python -m mypy (pyproject.toml configuration) | First run: token __reduce__ return annotation incompatible, 1 error / 184 files. Corrected to Never. Final: **Success: no issues found in 184 source files**; [mypy-final.txt](../.tmp/sqlite-a2/reports/mypy-final.txt). |
| git diff --check / scope / instructions | Clean; AGENTS/CLAUDE byte-identical and unchanged; configs, correction_jobs.py and PM-owned live files unchanged. HEAD d9deac7; no commit/push/staging. |

Evidence classes: unit, mock_contract, replay and Windows CPU native SQLite only. Health and evidence tests exercise both installed drivers without provider/model/network calls. No performance or editing-quality acceptance claimed.

### Archived candidate and targeted mutants

Exact runner, replacement counts, child command arguments and origin assertions: [targeted_checks.py](../.tmp/sqlite-a2/reports/targeted_checks.py), [mutants.json](../.tmp/sqlite-a2/reports/mutants.json). Only src was archived/copied; tests stay current. The fixture's compatibility branch allows the old CandidateExecutionContext to run the same route schedules, without masking behavior.

| Candidate / mutant | Focused result and substantive assertion |
|---|---|
| ee4aa4a src, three Sol schedules plus support deadline/randomized and mixed Unicode | **24 failed**: four route invalid transports + randomized invalid transport + mixed property + eighteen forbidden reasons accepted. ee4aa4a-regressions.txt; all failures inspected, no import/harness failure counted. |
| ee4aa4a AST function in current test module | **4 failed, 10 passed**; loader assignment/self.importer/importlib.__import__/attribute find_spec are missed. ee4aa4a-linter.txt. |
| M1: final callback returned to worker | **Killed, 1 failed**: on-loop/no-gap transport control refuses to complete. M1-worker-admission.txt. |
| M2: remove both pending-cancel checks | **Killed, 2 failed**: transport called despite task.cancel in hook/client creation. M2-pending-cancel.txt. |
| M3: whole-string all becomes any | **Killed, 18 failed**: forbidden mixed reasons accepted. M3-any-character.txt. |
| M4: consume pop becomes get | **Killed, 1 failed, DID NOT RAISE** for token reuse. M4-reusable-token.txt. |
| M5: omit final revocation check | **Killed, 1 failed, DID NOT RAISE** after revocation. M5-late-revocation.txt. |
| M6: omit both final candidate/support deadline checks | **Killed, 2 failed**: dispatch-invalid for each expired deadline. M6-late-deadlines.txt. |

No unchanged RA/RB/RC or prior author mutant replay. No broad suite on copied trees.

### Self-review, residuals and not_run

| Dimension | Final self-review |
|---|---|
| Correctness / failure paths | All four requested findings fixed; existing confirmed health/store/binding work retained. Missing prepared/synchronous authority fails closed. Retry and cancellation refusal retain ledger accounting and client closure. |
| Authorization / evidence | Registry identity/one-use/expiry/revocation, task and context cancellation checked at release. No SQLite/artifact/witness read in final guard. Reports remain measured engine evidence, not authority tokens. |
| Parsing / configuration | Whole-string ASCII invariant plus independent mixed-string property; raw configuration/evidence reasons retain spaces and reject edge controls. Every changed row/literal above classified. |
| Concurrency / lifecycle / cleanup | Worker drains on cancellation; weak registry token entries vanish when abandoned; consumed tokens cannot replay; clients/tasks/routes drain. No new executor/pool/server/subprocess service. |
| API / platform | Installed APIs inspected/tested; Windows CPU evidence only; no claim of Linux/native/CI/provider acceptance. |
| Tests / docs / scope | Requested selection plus delta sibling tests; old candidate and six mutants fail substantively. Note/index and health wording updated. PM-owned files untouched. |

Residuals retained: N4 post-paid diagnostic evidence loss; N5 Git-checkout inventory requirement; unchanged process-global warnings context; wheel-selection availability/fail-closed approved-hash behavior; inherited bootstrap timing sensitivity (passed in this run); correction-job part 2 and A3 all-writer qualification. Local token revocation is not a cross-process durable revocation protocol.

not_run: full suite (worktree rule); Linux execution and hosted Windows/Ubuntu CI; dependency/wheel installation/download; GPU/model/provider/network/paid calls; live quality/performance; correction-job/A3 all-writer migration/recovery; fresh independent attempt-2 reviews (PM responsibility). No new review chain launched.

Lessons for PM: the prior callback worker move mixed preparation with authority. Keep blocking evidence preparation and live final admission separate, including nested cancellation callbacks. Initial test harness failures above were fixed; no runtime was weakened to satisfy them. As instructed, PM-owned LESSONS_LEARNED.md and implementation-notes.md are unchanged; PM can record this acceptance-time lesson.


### Cleanup and exact paths for one commit

Removed **379.73 MiB**, 17,315 owned files, including archived/mutant source copies, disposable pytest scratch and tool caches. Retained only reports plus the main test scratch's 620 protected ledger/run/link entries; exact paths and removal counts are in [cleanup.json](../.tmp/sqlite-a2/reports/cleanup.json). No traversal through links, protected evidence, models or credentials. Mypy incremental-cache databases were explicitly identified as tool caches, not runtime ledgers, and removed. Existing fixture-owned .tmp/tests scopes clean themselves. All tool/process sessions finished; no service started.

The one broad Flake8 run was followed only by a check of the subsequently changed coordinator/route/registry/test files: exit 0, no output, flake8-delta.txt. No repeat on unchanged broad bytes. Final documentation-only task edits do not require runtime replay.

Future PM commit includes exactly the following **17 paths**; exclude .tmp reports/fixtures and the already committed reviews:

~~~text
docs/architecture.md
docs/deployment.md
docs/note/README.md
docs/note/sqlite-driver-part1.md
src/image_correction/candidate_coordinator.py
src/image_correction/config.py
src/image_correction/gemini_correction_route.py
src/image_correction/gemini_editor.py
src/image_correction/gemini_reference_smoke.py
src/image_correction/reviewed_authorizations.py
src/image_correction/sqlite_driver.py
tasks/R3_SQLITE_DRIVER_TASK.md
tests/unit/test_candidate_coordinator.py
tests/unit/test_gemini_correction_route.py
tests/unit/test_gemini_editor.py
tests/unit/test_reviewed_authorizations.py
tests/unit/test_sqlite_driver.py
~~~

Frozen current file hashes: [candidate-files.json](../.tmp/sqlite-a2/reports/candidate-files.json). No staging, commit or push. Branch r3-sqlite-driver-20261008, HEAD d9deac7085882df5d570470060d7406ab9a91d03.

### Handoff

- **Current status:** REVIEWING; **VERDICT: READY for independent attempt-2 review in the assigned CPU/source scope**. R3 release remains gated.
- **What was already done:** Sol F1/F2 and Claude N1/N2 fixed as classes; confirmed fixes retained. Required scoped suite (1647 passed/24 skipped), final affected delta (421 passed), isolated final schedules/retry (6 passed), static checks, archived candidate replay and six killed mutants; row-by-row audit and permitted cleanup complete.
- **What the next agent must do:** PM arranges fresh independent delta reviews and decides integration using the 17-path manifest/current hashes. Retain N4/N5 and part-2/platform/CI/all-writer gates; record the lesson in PM-owned files at acceptance.
- **What must not be repeated:** Broad checks or unchanged mutants on identical bytes; full-suite worktree runs; installs/network/provider/GPU/model calls; secrets/PM-owned/config changes; protected-evidence cleanup; publishing this branch; or treating synthetic cloud-shaped reports as live qualification.

## Attempt 2 P3 follow-up

### Task brief

- **Task name / responsible role:** R3 SQLite part 1 A2 P3; implementer.
- **Task difficulty and assigned model / effort:** User assignment GPT-6.1 Sol, high effort; P3 documentation/test follow-up; no subagent assignment.
- **Preloaded skills:** None; task template and project checklists read directly.
- **Objective / expected output:** Document decision 176a and track expiry equality, post-admission controls and real-registry thread preemption without changing production behaviour.
- **Current status:** REVIEWING; checks complete, fresh reviewer pending.
- **What was already done:** Read both A2 reviews, route/editor/registry callers, fixtures, configuration and existing research. Verified branch r3-sqlite-driver-20261008, HEAD 17ba5666d34914dbdb59cb86e7f38f4f233c59c1.
- **Scope and affected files:** Route/registry docstrings, docs/architecture.md, tests/unit/test_gemini_correction_route.py, tests/unit/test_reviewed_authorizations.py, this task.
- **Acceptance criteria:** Three requested test classes, two substantive mutant kills, touched tests plus evidence-hash scopes, Ruff check/format, Flake8, configured mypy, scoped handoff/cleanup.
- **Constraints and security cautions:** No behaviour changes, installs, provider/network/model/GPU calls, secrets access, PM live-file edits, staging, commit or push. Scratch only .tmp/sqlite-p3; read-only canonical venv; at most two pytest workers.
- **What must not be repeated:** Prior broad suites/mutants, full suite, or an egress-owner redesign of the triaged Sol F1 residual.

### Research required before code

Confirm admission/recheck/SDK ordering, expiry comparison and preemption schedule from project source and A2 evidence. No new external integration; reuse installed-version research. Network research is forbidden.

### Configuration impact

None: production edits are docstrings only; no schema, profile, operational value, default or lifecycle implementation changes. Existing expiry, cancellation and deadline invariants gain tests. Synchronization bounds and fixtures are test-only.

### Research evidence

| Question | Source/version | Read | Finding | Evidence class |
|---|---|---|---|---|
| Admission/SDK ordering | 17ba566 route validate_dispatch, registry admit_destination_dispatch, editor edit | Raw | Token consumed under lock, controls rechecked, SDK entered without asyncio yield; lock does not span SDK entry | source-verified |
| Boundary/F1 disposition | User follow-up, decision 176a; both A2 reviews | Raw | Authority at handoff commit; later revocation may precede one invocation; durable-only cancellation read during preparation | documented / recorded experiment |
| Installed async/SDK lifecycle | A2 research tables and docs/note/sqlite-driver-part1.md (CPython 3.12.10, google-genai 2.23.0) | Recorded raw-source evidence | Reuse prior inspection; SDK egress is beyond invocation boundary | source-verified, reused |

### Completion report

- **Work completed / result:** Documented decision 176a in the final route guard, registry revoke docstring and architecture security section. Added three expiry cases, four post-admission control cases and the real-registry thread-preemption schedule. Production ASTs match HEAD after stripping docstrings.
- **Important changes and reasons:** Expiry equality kills Claude MB; post-admission cancellation/deadline tests kill Claude MC. Sol's schedule pins admit -> completed revocation -> exactly one SDK invocation, confirms recorded revocation and refuses a future token. Store/composer/SDK doubles are labelled; registry, route, editor and SQLite ledger are real.
- **Problems, risks and remaining work:** Sol F1 remains a decision-176a residual under PM triage pending user review. Store-only cross-process cancellation is preparation-only. No egress/recall guarantee or live-provider qualification. Initial harness checks failed on stale policy-evidence binding, a non-callable visual double and the wrong exception class; corrected only fixtures (initial: 3 passed/5 failed; subsequent: 5 failed, then 4 passed/1 failed).

### Checks and exact commands

Canonical interpreter: D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe, CPython 3.12.10; pip 25.0.1 confirmed without installation. Environment for every run:

~~~powershell
$env:PYTHONNOUSERSITE='1'; $env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src'
$env:TEMP=(Get-Location).Path+'/.tmp/sqlite-p3/temp'; $env:TMP=$env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY=(Get-Location).Path+'/.tmp/sqlite-p3/hypothesis'
$env:MYPY_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite-p3/mypy'
$env:RUFF_CACHE_DIR=(Get-Location).Path+'/.tmp/sqlite-p3/ruff'
$sqlitePython='D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
~~~

The parent asserted Path(image_correction.__file__).resolve().parent == Path.cwd()/'src'/'image_correction'. Copied-source children independently assert their exact origin; PYTHONPATH and -o pythonpath point at each copy using forward slashes; TEMP/TMP and basetemp stay in the owned mutant tree.

| Command after the environment above | Result / report |
|---|---|
| & $sqlitePython -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src --basetemp=.tmp/sqlite-p3/touched tests/unit/test_gemini_correction_route.py tests/unit/test_reviewed_authorizations.py tests/unit/test_evidence_hash_scopes.py | **205 passed**, 93.42 s; [touched.txt](../.tmp/sqlite-p3/reports/touched.txt) |
| After limiting trace discovery to the revocation case: & $sqlitePython -m pytest -q -p no:cacheprovider -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src --basetemp=.tmp/sqlite-p3/final-delta tests/unit/test_gemini_correction_route.py -k 'post_admission_live_controls or thread_revocation_after_admission' | **5 passed**, 2.99 s; [final-delta.txt](../.tmp/sqlite-p3/reports/final-delta.txt). Prevents trace discovery becoming a false mutant kill. No production byte changed after the 205-test run. |
| & $sqlitePython -m ruff check src tests scripts | Exit 0: **All checks passed!**; [ruff.txt](../.tmp/sqlite-p3/reports/ruff.txt) |
| & $sqlitePython -m ruff format --check src tests scripts | Exit 0, exact output: **494 files already formatted**; [format.txt](../.tmp/sqlite-p3/reports/format.txt) |
| & $sqlitePython -m flake8 src tests | Exit 0, no output; [flake8.txt](../.tmp/sqlite-p3/reports/flake8.txt) |
| & $sqlitePython -m mypy --config-file pyproject.toml | Exit 0: **Success: no issues found in 184 source files**; [mypy.txt](../.tmp/sqlite-p3/reports/mypy.txt) |
| Final test delta: Ruff check, Ruff format --check, Flake8 on tests/unit/test_gemini_correction_route.py | All exit 0; exact format output **1 file already formatted**; ruff-delta.txt, format-delta.txt, flake8-delta.txt under the same reports directory |
| Runtime AST comparison against git show HEAD:<path>, LF check, instruction comparison, git diff --check | Runtime edits are docstrings only; six files LF-only; AGENTS/CLAUDE byte-identical and unchanged; diff clean; [behavior-scope.txt](../.tmp/sqlite-p3/reports/behavior-scope.txt) |

### Two targeted mutants

Command: & $sqlitePython .tmp/sqlite-p3/reports/mutants_p3.py. Exact substitutions, child arguments, origin assertions and results: [runner](../.tmp/sqlite-p3/reports/mutants_p3.py), [mutants.json](../.tmp/sqlite-p3/reports/mutants.json). Unmutated selections passed above. Copies: .tmp/sqlite-p3/M1-expiry-equality/src and .tmp/sqlite-p3/M2-post-admission-recheck/src; no worktree production byte mutated.

| Mutant | Focused tracked test | Substantive result |
|---|---|---|
| M1: final registry expiry >= becomes > (one substitution) | test_prepared_dispatch_expiry_boundary_at_final_admission[0] | **Killed, 1 failed**: DID NOT RAISE ReviewedAuthorizationError; [M1 log](../.tmp/sqlite-p3/reports/M1-expiry-equality.txt) |
| M2: delete route post-admission cancellation and candidate/support deadline recheck (one block) | test_post_admission_live_controls_refuse_dispatch, 4 modes | **Killed, 4 failed**: observed ['admit', 'dispatch'], expected ['admit']; [M2 log](../.tmp/sqlite-p3/reports/M2-post-admission-recheck.txt) |

### Configuration audit

No new/changed deployment settings or production executable literals. Existing behaviour and new test literals are classified below; model/provider/device/resource/inference/path/profile changes are inapplicable because executable production ASTs and configuration files are unchanged.

| Operational value or behaviour | Configuration path | Validation | Example/profile | Override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Token expiry equality / one-use consumption | Registry authorization expires_at | Final live >=; consumed on refusal | Existing authorization protocol; no default added | New before/equal/after-expiry cases; M1 | safety-bound, existing |
| Candidate/support deadlines | Existing CandidateExecutionContext from correction.candidate_policy | Live >= recheck after consumption | Existing Gemini profiles unchanged | New candidate/support equality cases; M2 | configurable, existing |
| Owned cancellation / synchronous signal | Owned event / dispatch_cancel_requested | Both rechecked after admission | Internal contract | New owned_cancel/cancel_flag cases; M2 | safety-bound, existing |
| Local revocation / handoff boundary | Registry-local revoked IDs; decision 176a | Lock-guarded consumption; handed work not recalled | Architecture boundary paragraph | Real thread, exactly one invocation, recorded revocation, future token refused | protocol-bound, existing |
| Clock offsets, 30-second hang bound, fixture IDs/payloads, legacy-driver policy and test ledger path | Tests only | Event synchronization, joined thread, restored trace; explicit test-owned SQLite policy | Labelled fixtures | New tests; substantive mutant failures; owned cleanup | test-only |

### Self-review, cleanup and exact paths

Self-review covered correctness/failure paths, authority/evidence binding, expiry/deadline/cancellation siblings, thread schedule, thread/trace/client cleanup, configuration/literals, APIs, platform limits, docs and Git scope. CPython 3.12.10 test APIs (inspect.getsourcelines, sys.settrace/gettrace, threading.Event.wait, Thread/join/is_alive) were checked against installed signatures/source/docstrings; [test-api-source.txt](../.tmp/sqlite-p3/reports/test-api-source.txt). No unrun external/live evidence inferred.

Evidence: Windows CPU unit/native SQLite and mock contract only. **not_run:** full suite (worktree rule), unchanged old mutants/broad repeats, Linux/CI, GPU/model/provider/network calls, live quality/performance, part 2/A3 all-writer work, fresh independent P3 review (PM next step).

Cleanup removed **194,088,639 bytes (185.10 MiB), 397 owned files**: copies, basetemps, tool caches and disposable scripts. No protected ledger/link entries retained or service/thread/process sessions remain. Only cited reports remain at .tmp/sqlite-p3/reports/; [cleanup.json](../.tmp/sqlite-p3/reports/cleanup.json). No parent scratch or PM-owned file edited/deleted. The patch tool failed to write; scoped script replacements asserted exact counts and wrote LF without permission changes.

Exactly six changed tracked paths:

~~~text
docs/architecture.md
src/image_correction/gemini_correction_route.py
src/image_correction/reviewed_authorizations.py
tasks/R3_SQLITE_DRIVER_TASK.md
tests/unit/test_gemini_correction_route.py
tests/unit/test_reviewed_authorizations.py
~~~

Branch r3-sqlite-driver-20261008, HEAD 17ba5666d34914dbdb59cb86e7f38f4f233c59c1; no staging, commit or push.

### Handoff

- **Current status:** REVIEWING; **READY for the fresh P3 reviewer**, not an R3 release verdict.
- **What was already done:** Scoped boundary documentation and three tracked test classes; 205 touched/evidence tests plus 5 final-delta tests passed; requested static checks passed; both mutants killed; audit and owned cleanup complete.
- **What the next agent must do:** Review the six-path P3 delta and new tests/mutant reports; retain Sol F1 under the user-specified decision 176a boundary and return disposition to the PM.
- **What must not be repeated:** Same-byte broad checks/old mutants, worktree full suite, production redesign, installs/network/provider/GPU/model calls, secrets or PM live-file edits, protected cleanup, staging/commit/push.
