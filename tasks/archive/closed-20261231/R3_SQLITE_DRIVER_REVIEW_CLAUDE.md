> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite driver part 1: review (Claude, round 1)

Agent review under user delegation (high-risk second reviewer, decision 176c). Reviewer: Claude Opus 5.5 on Claude Code. Candidate: branch `r3-sqlite-driver-20261008`, commit `dbb8edb`, delta `4d3bee1..dbb8edb`. Brief and audit: [R3_SQLITE_DRIVER_TASK.md](R3_SQLITE_DRIVER_TASK.md). Independent of the Sol review.

## Verdict

**FAIL**: three P2 findings (F1-F3). The adapter core (explicit selection, no alias or fallback, selected exception classes, live SQL identity, version and fix gate before file creation) is correct on Windows, and the cross-driver probes agree with it.

## Findings

### F1 (P2, reproduced): knowledge `/health` opens a full store connection

- **Location:** `src/image_correction/knowledge_api.py:818-834`; `src/image_correction/knowledge_store.py:290-294` (`sqlite_identity` uses `_connection()`).
- **Bug class:** identity and binding, plus a bypassed resource bound. Store-integrity failure is conflated with engine availability.
- **Root cause:** to report the engine, the public liveness route runs the full store open and binding validation, outside the read-slot admission.
- **(a) Integrity becomes a restart signal.** A store that detects a rollback or reused generation (poisoned identity) now answers `/health` with 503 `sqlite_runtime_unavailable`. The documented liveness contract says a 503 needs a restart (docs/architecture.md:107; embedding_server.py:321). A restart re-derives the commit mark from the file, so the restored file is then served as healthy and the lost commit goes undetected. Before this delta, `/health` stayed 200 while data requests stayed refused.
  - **Steps:** run `probe2.py` (reviewer scratch, now deleted). With a pysqlite3 policy: create record 1, back up the database, create record 2, restore the backup in place through the SQLite backup API, call `/health`, then construct a new store on the same file.
  - **Observed:** `read after tamper: refused -> knowledge database commit generation rolled back`, then `health after tamper: 503 {'status': 'unhealthy', ..., 'reason': 'sqlite_runtime_unavailable'}`. After the restart: `publisher-2 (lost commit) present: False` and `after restart health: 200`.
  - **Expected:** liveness does not ask for a restart because of a detected integrity failure, and the reason is not mislabelled as an engine failure.
- **(b) Read-slot bypass.** The health connection is opened outside `_connection_slot(self._read_slots)`, so the configured `knowledge.store.max_read_connections` does not bound it.
  - **Steps:** `probe1.py`, store with `max_read_connections=1`. One thread holds `read_snapshot()`, then call `get_current` and `sqlite_identity`.
  - **Observed:** `ordinary read refused: knowledge read concurrency is saturated`, yet `health identity while read slots saturated: 3.53.4`. Unauthenticated callers can open extra connections, up to the API admission limit.
- **Minimal fix:** report the store's qualified engine identity without opening the store file, for example a `KnowledgeStore.sqlite_engine_identity` returning `self._sqlite.identity`. That value is measured on a real connection and re-verified on every file connection. Catch only `SqliteSetupError` for the 503. Alternatively, take a read slot non-blockingly and map `KnowledgeStoreError` to a distinct status that does not ask for a restart.
- **Tests to add:** health on a poisoned store; health while the read slots are saturated.
- **Sibling sweep:**
  - The other `sqlite_identity` consumers are evidence paths, where a ledger error fails closed: `vlm_diagnostic._request_settings`, `gemini_smoke`, `gemini_reference_smoke` and the wp9 manifest. See note N1.
  - `HybridReferenceRetriever.sqlite_identity` already returns the probe identity.

### F2 (P2, reproduced): a tracked test reads ignored machine-local profiles

- **Location:** `tests/unit/test_sqlite_driver.py:212-222`. The test runs `(ROOT / "configs").rglob("*.yaml")` and asserts the triple on every owner block.
- **Bug class:** platform, protocol and test environment. Test outcome depends on untracked state.
- **Steps:**
  1. Replay the same scan with `probe_profiles.py` and `count_local.py` against the canonical checkout. **Observed:** 124 ignored `configs/evaluation/*.local.yaml` files fail the scan (`KeyError`).
  2. In the worktree, create an ignored `configs/evaluation/review-probe.local.yaml` containing `requirement_planner: {enabled: true}` and run `test_profile_policy_and_override`. **Observed:** `1 failed ... KeyError` at line 220. The file was removed afterwards and `git status` is clean.
- **Wrong outcome:**
  - The PM's local code-freeze full suite on the canonical checkout fails falsely, while CI (no local files) passes.
  - The only local remedy is to rewrite 124 historical evaluation profiles that past evidence may bind by hash.
- **Minimal fix:** scan only tracked profiles (`git ls-files configs`), or skip `configs/evaluation/*.local.yaml`. Schema loading already refuses a local profile that lacks the triple when it is used.

### F3 (P2, reproduced by reviewer mutants): evidence-binding and origin gates have no tests

- **Bug class:** evidence binding, test adequacy.
- **Method:** each mutant ran in a copied `src` with the import origin asserted (`test_origin_probe.py` passed in every run).

| Mutant | Change | Focused run | Result |
|---|---|---|---|
| RA | `gemini_reference_smoke.py:2070` engine identity comparison removed from `load_gemini_reference_evidence` | `test_gemini_reference_smoke.py` | **survived**: 261 pass; the only failure is the copied-source origin test `test_d2x_import_origin` |
| RB | `sqlite_driver.py:202` per-connection identity re-check disabled | `test_sqlite_driver.py` (origin test deselected) | **survived**: 64 pass; `test_mixed_driver...` fails only on its worker origin assert (`queue.Empty`, confirmed) |
| RC | `sqlite_driver.py:106-108` pysqlite3 environment and distribution origin gate disabled | same | **survived**, same as RB |

- **Observed vs expected:** the tracked suite accepts a Gemini reference report recorded on a different ledger engine or policy, and an out-of-environment pysqlite3. Expected: both refused by a regression test.
- **Also untested:** the native-module location check (`sqlite_driver.py:112-116`) and the stdlib origin check (`:119-123`).
- **Minimal fix:** add these tests:
  - a reference report whose `sqlite_identity` differs (for example `sqlite_source_id` or `accepted_risk`) is refused;
  - monkeypatched `distribution.locate_file`, or a `sys.prefix` outside the environment, raises `SqliteSetupError`;
  - a native-module parent mismatch raises `SqliteSetupError`;
  - a stdlib `__file__` mismatch raises `SqliteSetupError`;
  - `connection_identity` returning a different identity on a file connection raises, and the connection is closed.

## Non-blocking notes

| # | Note |
|---|---|
| N1 | `vlm_diagnostic._request_settings` (line 1098) opens the ledger synchronously on the event loop for every stage result, including after a paid dispatch and settle (line 1330). A `GeminiCallLedgerError` there would escape untranslated before the evidence write. `gemini_smoke` (lines 435, 561) and reference smoke (line 1870) also measure synchronously inside async functions. Measure once per run, or through the ledger's thread helper. |
| N2 | Unicode class: invisible-only accepted-risk reasons (U+200B, U+FEFF, U+3164, U+2800) count as "nonblank" and bypass the gate (`probe1` C, reproduced). Explicit operator action is still needed, but consider requiring a visible alphanumeric character. |
| N3 | The minimum version accepts leading zeros (`03.051.003`, `3.51.03`) and the evidence records it verbatim. Consider `(0\|[1-9][0-9]{0,2})` per component. |
| N4 | The import linter misses `from importlib import import_module; import_module("sqlite3")` and non-constant names, and does not scan `scripts/`. No current violation (grep: only `correction_jobs.py`). |
| N5 | CI `pip download` takes the index's best-ranked wheel. Another compatible Linux tag, or approved wheels that are not index artifacts, would turn CI red (fail-closed). A hashed requirement with both sha256 values lets pip pick the approved artifact. Index availability was not verified (offline). `requirements.txt` has no hashes, so a local install is unverified; the runtime gate still measures the engine. |
| N6 | The stdlib origin check covers only `sqlite3/__init__.py`, not the `_sqlite3` extension; the pysqlite3 path checks both. The live version gate still applies. |
| N7 | `warnings.catch_warnings()` in `SqliteDriver.__init__` is process-global and not thread-safe; drivers are also built in worker threads. Low impact. |
| N8 | Docs (PM-fixable): <ul><li>`docs/deployment.md` section 6 and `docs/architecture.md:107` do not describe the new public `/health` body (engine version, source ID, operator risk text, `degraded`). WP12-A1 said "no store, index or identity detail".</li><li>The README sentence sits under the D5 heading.</li><li>The heading in `dependencies-and-environments.md` lacks a blank line before it.</li><li>The note links to N061, which is absent on this branch (acknowledged), and the note has no N-number.</li></ul> |
| N9 | `correction.store` triple is validated but ignored at runtime. This is the documented part-2 gate and remains an R3 release blocker. |
| N10 | <ul><li>`gemini_reference_smoke._ledger_rows` and `_experiment_grant` repeat the planner lookup and `assert` (lines 1184-1189, 1248-1253).</li><li>`test_wired_owner_dbapi_failures[smoke]` does not reach smoke code.</li><li>`_wal_worker`'s origin assert sits outside its `try`, so a failure shows up as a 20 s `queue.Empty`.</li></ul> |
| N11 | The `gemini_smoke._implementation_sha256` scope now includes `config.py` and `gemini_call_ledger.py` but not their imports, so it is still a partial scope. |
| N12 | Reasoned: SQLite writes its library version into header offset 96, so retrieval snapshot `database_sha256` differs by driver. Any evidence that pins snapshot bytes is stale after the switch. |

## Coverage

| Dimension | Checked how | Result |
|---|---|---|
| Adapter correctness / failure paths | Read `sqlite_driver.py` in full; `probe1` (cross-driver catch, busy predicate, high minimum refusal) | Correct; no finding |
| Remaining direct `sqlite3` use | `git grep sqlite3\|pysqlite3` over `src` and `scripts` | Only `correction_jobs.py` (part 2) |
| Except clauses / `isinstance` / busy / progress / authorizer / backup / row factory / datetime binding | Diff read; sweep of the wired modules; tests run with both drivers | Selected classes everywhere; no raw `isinstance`, adapters or converters; ISO strings only |
| Cross-driver exception mismatch | `probe1` A/B; `test_sqlite_driver` with both drivers | The stdlib clause does not catch pysqlite3 errors; each adapter judges only its own codes |
| Full lifecycle on pysqlite3 | `probe3` (ledger reserve/claim/settle/budget/identity), `probe2` (knowledge create/read) | Pass (pre-mortem 2.4, 3.4 and 6.2 rejections confirmed on Windows) |
| Configuration validation and audit | Schema read; required-field and ambiguity tests; explore-profile Hypothesis (20 pass); all 40 worktree YAML replayed | Triples explicit in all 24 owners; F1(b) bypass; F2; N2, N3, N9 |
| Evidence and identity binding | Traced each `sqlite_identity` producer and consumer; mutant RA | Identity comes from real connections; F3 (untested compare), N1 |
| Evidence hash scopes | `test_evidence_hash_scopes.py` run; scope lists read | Pass; N11 |
| Dependency pins and CI | `requirements.txt` markers, `cpu-ci.yml` step, wheelhouse listing, decision 177 | Hash-checked, binary-only, no-deps; N5 |
| Import-linter strength | AST logic read | N4 |
| Mixed-driver WAL test and conclusion | Test and note read; ran in the suite | Bounded claim stated correctly; not a qualification |
| Pre-mortem rejected items (1.3, 1.4, 2.4, 3.2, 3.4, 4.3, 6.2, 7.4) | Covered by the tests above, `probe2`/`probe3` and retrieval FTS5 with pysqlite3 | Rejections hold on Windows; Linux not_run |
| Windows/Linux neutrality | Path, sysconfig and marker logic read | No OS-specific shared logic found; Linux not_run; N6 |
| Security / secrets | No `.secrets` access; health exposure reviewed | N8 (public identity detail); no secret handling in the delta |
| Lifecycle / cleanup | Close-on-error paths read; probe connections closed | No leak found; scratch deleted |
| Docs | README, configs README, dependency doc, note and index read | N8 |

## Commands and results

Environment for every run:

- Interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
- `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`.
- `PYTHONPATH` and `-o pythonpath` set to the worktree `src`, or to the mutant `src` for mutant runs.
- `TEMP`/`TMP` and `--basetemp` under `.tmp/review-sqlite-claude/`; `-p no:cacheprovider`.
- Import origin asserted; the pysqlite3 module was at `.venv/Lib/site-packages`, SQLite 3.53.4; stdlib SQLite 3.49.1; CPython 3.12.10.

| Run | Result | Class |
|---|---|---|
| `pytest -n 2` over 11 files: `test_sqlite_driver`, `test_knowledge_store`, `test_gemini_call_ledger`, `test_reference_retrieval`, `test_knowledge_api`, `test_config`, `test_evidence_hash_scopes`, `test_gemini_reference_smoke`, `test_gemini_smoke`, `test_vlm_diagnostic`, `test_knowledge_runtime` | 887 passed, 4 skipped (symlink privilege) | unit / mock_contract / CPU live |
| `probe1.py`, `probe2.py`, `probe3.py`, `probe_profiles.py` / `count_local.py`, ignored-profile reproduction | As quoted in F1, F2 and the notes | CPU live probes |
| `pytest --hypothesis-profile=explore -k "numeric_triplet or fixed_version or rejects_ambiguous"` | 20 passed | property |
| Mutants RA, RB, RC (focused, `-n 2`) | All three survived | mutation |

## not_run

- Ruff, mypy and Flake8: no concrete suspicion; the author ran them.
- The full suite: worktree rule.
- Linux, and hosted Ubuntu/Windows CI.
- PyPI availability of the pinned wheel: no network.
- The remaining caller-migration test files (`test_gemini_editor`, `test_requirement_planner`, `test_gemini_flash_lite_planner`, `test_gemini_requirement_provider`, `test_correction_runtime`, `test_knowledge_index`, `test_wp9_diagnostic_script`, `test_knowledge_server`, both protocol-probe files): constructor-only deltas.
- GPU, model, provider and network calls.
- Correction-job part 2.

## Handoff

- **Current status:** REVIEWING. Round 1 Claude verdict FAIL (F1-F3, all P2). The Sol review is independent.
- **What was already done:**
  - All dimensions above reviewed in one pass.
  - 887 targeted tests pass on Windows.
  - Both drivers verified for exceptions, busy codes, `in_transaction`, FTS5 and the full ledger lifecycle.
  - The three reviewer mutants survived.
  - Reviewer scratch deleted. Only this report remains.
- **What the next agent must do:** after PM triage, fix F1 and F2 and add the F3 tests in one attempt, recording a sibling sweep. The PM fixes N8 at integration, or records it as a residual.
- **What must not be repeated:**
  - Re-running this review's 11-file selection on unchanged bytes.
  - Re-running the RA/RB/RC mutants before tests are added.
  - Treating the mixed-WAL probe as qualification.
  - Editing the 124 ignored local profiles to satisfy F2.
