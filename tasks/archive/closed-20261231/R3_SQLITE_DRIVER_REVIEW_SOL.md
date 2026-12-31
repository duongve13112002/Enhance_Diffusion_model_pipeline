> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite driver part 1 — Sol review, round 1

**Verdict: FAIL.** Two reproduced P2 defects; no P0/P1 finding. Reviewed `4d3bee1..dbb8edb` at HEAD `dbb8edbb98b90dd055992c99aaac173a3742d21c`, branch `r3-sqlite-driver-20261008`, Windows CPU. User-assigned GPT-6.1 Sol / high effort / fresh reviewer. No delegated reviewer, runtime edit, install, commit or push. The requested report is the only non-ignored file created by this reviewer; the concurrently appearing `R3_SQLITE_DRIVER_REVIEW_CLAUDE.md` was left untouched and unread.

## Research evidence

| Source/version | Evidence class | Review conclusion |
|---|---|---|
| Task brief/audit and supplied Gemini pre-mortem | assignment / author claims | Reviewed every disposition; hypotheses kept separate from defects. |
| N061 via `git show r3-a3-20261007:docs/note/N061-sqlite-wal-reset-runtime.md` | existing primary-source research, not independently refreshed online | Numeric fix floors/backport branches match the recorded SQLite research. Old wheel uncertainty is superseded by decisions 176b/177 and local hashes. |
| Canonical CPython 3.12.10, installed pysqlite3 0.6.1 `dbapi2.py`, native probes | source inspection / CPU live | Distinct native types; stdlib engine 3.49.1, pysqlite3 engine 3.53.4. Both import orders preserve engine identity in the tested Windows build. |
| Approved Windows/Linux wheels and installed Windows native binary | current binary measurement | SHA-256 matches both approved values; installed Windows `.pyd` matches its wheel. Linux execution is not established by its hash. |

## Blocking findings

### SQLITE-SOL-1 — P2 — synchronous provenance reads block async callers

- **Class/root cause:** concurrency/lifecycle regression. The new `GeminiCallLedger.sqlite_identity` property opens and queries a durable database synchronously. Async callers invoke it directly rather than through the existing non-abandonable worker-thread mechanism.
- **Locations:** `src/image_correction/vlm_diagnostic.py:1098`, reached from `_local_failure` at `:1141` and `_dispatch` at `:1330`; property at `src/image_correction/gemini_call_ledger.py:189`.
- **Reproduction:** [probe source](../.tmp/review-sqlite-sol/probes.py), `blocking_probe`. Construct a real ledger with each selected driver and `busy_timeout_ms=1000`; use a labelled failing secret-loader double and a forbidden provider factory. A separate thread holds a native exclusive read-blocking lock in DELETE journal mode for 350 ms. Schedule a 20 ms async heartbeat, then call the public `GeminiDiagnosticStageClient.complete` credential-failure path. No credential file or provider is accessed; `_record` is a result-returning test double.
- **Observed:** heartbeat runs at **359 ms for stdlib and 359 ms for pysqlite3**; result is `credential_failure`, `paid_call_dispatched=false`. The new provenance read stalls unrelated coroutines until the lock clears. Output: [probes.txt](../.tmp/review-sqlite-sol/probes.txt). These two reproductions completed before an unrelated initial evidence-probe setup error in that invocation.
- **Expected/impact:** a waiting ledger read must leave the event loop available to deadlines, cancellation and independent requests. SQLite busy budgets or slow filesystem reads must not become event-loop stalls, including local refusal paths.
- **Sibling sweep:** the same direct synchronous read appears inside async `run_gemini_live_diagnostic` (`gemini_smoke.py:435`), `run_gemini_live_qualification` (`:561`) and `_run_reference_qualification` (`gemini_reference_smoke.py:1870`). Those sibling paths are reasoned from the identical property call. Knowledge health correctly uses `_run_owned_thread` at `knowledge_api.py:819`; the WP9 script is synchronous.
- **Minimal fix:** provide/await a non-abandonable async identity read (or obtain the measurement through an existing owned worker), then pass the captured identity into synchronous result builders. Fix all async consumers; add both-driver contention/heartbeat and cancellation regressions without dropping live measurement.

### SQLITE-SOL-2 — P2 — Gemini concurrency evidence ignores the recorded SQLite policy/runtime

- **Class/root cause:** incomplete provenance binding / ignored configuration during evidence admission. `SqliteRuntimeIdentity` checks internal consistency, but the concurrency loader never compares it with the configured/current ledger runtime. Its config hash also excludes `requirement_planner`'s SQLite policy.
- **Locations:** new field at `src/image_correction/gemini_smoke.py:194`; admission at `:591`–`:618`; hash payload at `:794`–`:807`.
- **Reproduction:** `evidence_probe` in [probe source](../.tmp/review-sqlite-sol/probes.py). Load unchanged dev policy (`pysqlite3`, `3.51.3`, null risk) into a test-owned root. Generate a structurally valid report/candidates using labelled in-process editor doubles and a real **stdlib** ledger carrying `review legacy risk`. Call the public `load_gemini_concurrency_evidence`. Repeat admission after changing just distribution version, SQLite source ID, minimum version, or accepted-risk reason in that report. No network/provider or credential-file call occurs. Fake editor responses establish mock-contract evidence only; their harness's `cloud_live` JSON label does not establish a live run.
- **Observed:** loader returns `observed_concurrent_requests=2` for the mismatched stdlib report and for **all four** identity-field changes. Output: [evidence-probes.txt](../.tmp/review-sqlite-sol/evidence-probes.txt). Reproduced; successful invocation exit 0.
- **Expected/impact:** a profile requiring pysqlite3 with no accepted risk must refuse evidence from an unfixed stdlib/risk-accepted ledger or a different measured runtime. Present behavior advertises qualified overlap using incompatible storage evidence, and changes to the new policy fields do not stale its config hash.
- **Sibling sweep:** `gemini_reference_smoke.py:2068`–`:2071` already compares complete recorded identity with the current selected adapter; generic Gemini concurrency admission does not. Diagnostic/live producers record actual identity, but recording alone does not enforce binding. Both generic live producer APIs also accept an independently supplied ledger without matching its policy to the profile; the reproduction exercises that path.
- **Minimal fix:** bind the relevant planner ledger policy in the Gemini config digest; compare the complete recorded identity with the selected runtime on admission and translate setup failures into the loader's refusal contract. Validate supplied producer ledger policy against the resolved owner policy, and update test fixtures to declare their intentional stdlib override explicitly. Add mismatch cases for every identity field and unavailable selected runtime.

## Non-blocking note

**SQLITE-SOL-N1 — P3, import-linter blind spot.** `tests/unit/test_sqlite_driver.py:64`–`:83` detects attribute `import_module` calls and bare `__import__`, but misses `from importlib import import_module; module = import_module("sqlite3")`. One AST-only reviewer mutant inserted that form in an otherwise permitted miniature source tree; the actual linter passed. [Source](../.tmp/review-sqlite-sol/linter_probe.py), [result](../.tmp/review-sqlite-sol/linter.txt). Current production source has no such bypass, so this does not block this attempt. Track imported function aliases and add a regression; scripts are currently outside the linter's package scan and were swept manually.

## Coverage

| Dimension | Evidence/result |
|---|---|
| Adapter selection, availability, aliasing and origin | Lazy adapter; no `sys.modules` patch or fallback. Missing driver refuses. Current imported wrapper/native origins verified; Windows native wheel match verified. No blocking finding. |
| Exception/type sweep across wired modules and callers | `rg` plus AST/native probes: no remaining stdlib SQLite catches or native type checks in migrated paths. Only unchanged `correction_jobs.py` retains direct stdlib use, as expressly deferred. Selected Connection/Row, integrity translation and primary/extended busy handling pass for both drivers. |
| Transactions, rollback, authorizer, progress, backup | Real constraint rollback, cancellation mapping, selected authorizer denial, same-driver backup pass. Cross-driver backup refuses with TypeError. Extra native probe performs 100 explicit BEGIN/ROLLBACK cycles per driver and checks integer RETURNING results. |
| Failure paths/pre-file gates | Knowledge, ledger, retriever and snapshot builder refuse minimum `999.0.0` before their destination paths exist; missing driver, malformed settings, independent fix floor, health 503 covered. |
| Configuration/profiles/literals | Required triples, exact driver spelling, numeric parsing, bounded risk reason and explicit profiles pass. Row audit below; evidence-admission defect SOL-2 blocks. Correction policy execution is a named part-2 exception. |
| Health/run identity and evidence | Health returns measured identity/degradation and structured engine failure. Producers record live SQL version/source separately from package version. SOL-1 and SOL-2 cover the new provenance defects. |
| Evidence hashes | Four changed broad inventories include `sqlite_driver.py`; tracked closure tests pass. Gemini live/WP9 producer inventories also include the new adapter. Existing evidence must be regenerated; no live requalification claimed. |
| Dependencies/CI | CPython 3.12 Windows AMD64/Linux x86_64 markers; dev includes base requirements. CI checks wheel count/hash, installs with `--no-index --no-deps --only-binary`, then resolves remaining dependencies. SQLite download is version-pinned; wrong artifact/source wheel fails hash verification. Both-driver tests are mandatory fixtures, not optional skips. Actual hosted download/install/execution not_run. |
| Concurrency/lifecycle/mixed WAL | Both-driver thread contention and mixed-process 60-write WAL/checkpoint/integrity test pass; connections/processes close. Bounded interoperability does not qualify an unfixed writer or prove absence of the WAL-reset race. SOL-1 blocks async callers. |
| Migration/existing data | Touched store/ledger/snapshot/index suites pass; no schema change. Correction-job/A3 migration/recovery remains excluded and unqualified. |
| Pre-mortem rejected hypotheses | 1.3 import ordering: Windows tested in both orders, Linux pending. 2.4 transaction flag and 3.4 explicit transaction behavior: native cycles and rollback tests reject them here. 3.2 GIL starvation: two-thread native test rejects bounded Windows scenario only. 4.3 FTS5: real snapshot/search and extra bm25 probe pass. 6.2 RETURNING: int results confirmed. All other items reconcile with the task's dispositions/deferred scopes; 7.3 is incomplete for generic concurrency evidence (SOL-2). |
| Security/secrets/platform | No secrets inspection, model/provider/network/GPU calls or installs. POSIX execution and privileged Windows symlinks remain unverified. No production storage/artifact identity substitution. |
| Tests/mutants/docs/scope | Focused suites pass; one new linter mutant survives as P3. Sampled author M1/M2/M3/M4 logs show intended failures; no redundant replay. Docs accurately retain part-2/Linux/CI gates. Tracked source unchanged; no commit/push. |

## Configuration audit

No runtime values were changed by this review. This verifies each new operational value in the implementation; `SqliteSettings`/`SqlitePolicy` supply validation and `SqliteDriver` supplies live gates. All shipped non-null owners declare their three fields; model/device/precision/inference/resources/directories/timeouts/schema settings are unchanged.

| Value/path | Validation | Profile/example | Override/failure evidence | Class/result |
|---|---|---|---|---|
| `knowledge.store.sqlite_driver` | closed Literal; explicit selected import/origin | dev, H200, knowledge/embedding/service profiles | `test_profile_policy_and_override`, both-driver wired store/progress/constraint tests | configurable; pass |
| `knowledge.store.sqlite_minimum_version` | ASCII triplet; live minimum + independent fix gate | same | minimum pre-file test; boundary/property tests; all-owner gate probe | configurable; pass |
| `knowledge.store.sqlite_accepted_risk` | required null or nonblank <=1024 | same | rejection/override tests; measured degraded health | configurable; pass |
| `requirement_planner.sqlite_driver` | same; mandatory ledger factory policy | every non-null planner profile | profile override; selected ledger/smoke SQL helper tests; SOL-2 mismatch probe | configurable; **FAIL evidence admission** |
| `requirement_planner.sqlite_minimum_version` | same numeric/live gates | same | boundary/pre-file tests; SOL-2 minimum mutation | configurable; **FAIL evidence binding** |
| `requirement_planner.sqlite_accepted_risk` | same required reason validation | same | ambiguous/missing/override tests; SOL-2 risk mutation | configurable; **FAIL evidence binding** |
| `vlm_diagnostic.sqlite_driver` | same; script forwards diagnostic policy | dev diagnostic block | config/owner tests; real native diagnostic refusal probe for both drivers | configurable; startup wiring pass; SOL-1 async defect |
| `vlm_diagnostic.sqlite_minimum_version` | same numeric/live gates | same | missing/invalid config tests; ledger pre-file gate | configurable; pass |
| `vlm_diagnostic.sqlite_accepted_risk` | same required bounded reason | same | required/malformed/override tests; identity evidence schema tests | configurable; pass |
| `correction.store.sqlite_driver` | required Literal only in part 1 | dev, H200, correction/route profiles | profile/schema/override tests | configurable; runtime deliberately part 2 |
| `correction.store.sqlite_minimum_version` | required numeric syntax only in part 1 | same | profile/missing/invalid tests | configurable; runtime deliberately part 2 |
| `correction.store.sqlite_accepted_risk` | required null/nonblank reason only in part 1 | same | profile/missing/invalid tests | configurable; runtime deliberately part 2 |
| Fix floors/backports/private qualification/origin containment | independent allowlist and actual connection | adapter safety rules | boundaries, property, native inventory; sampled M1 | safety-bound; pass |
| DB-API names, error-code mask, SQL identity/report fields/parser limits | selected native attributes; strict evidence model | adapter/report schemas | native exception/Row/progress/authorizer/backup; consistency tests; sampled M2–M4 | protocol-bound; binding failures above |
| Pin/platform markers/wheel SHA-256 | exact platform wheel and fail-closed CI comparison | requirements/workflow/dependency docs | requirement tests; both current hashes and installed native binary | artifact-bound; CI execution pending |
| Fixture policies, limits and synthetic data | explicitly labelled test-only risk | tests/sqlite_support.py and probes | focused suite/probes | test-only |

No hidden source default or new unclassified literal found. Correction rows intentionally remain incomplete under the user's part-2 exclusion; they do not establish release readiness.

## Commands/results

All commands used canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (pip 25.0.1); `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, forward-slash worktree `PYTHONPATH`, worktree import-origin assertions, reviewer TEMP/TMP, and at most two pytest workers. Reviewer scripts/outputs are under `.tmp/review-sqlite-sol/`.

```powershell
$env:PYTHONNOUSERSITE='1'; $env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH=(Get-Location).Path.Replace('\','/')+'/src'
$env:TEMP=(Resolve-Path .tmp/review-sqlite-sol/temp).Path; $env:TMP=$env:TEMP
$reviewPython='D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$reviewSource='D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-sqlite-driver/src'
& $reviewPython -c "import sys, pip, pathlib, image_correction; print(sys.executable); print(pip.__version__); print(image_correction.__file__); assert pathlib.Path(image_correction.__file__).resolve().parent == pathlib.Path('src/image_correction').resolve()"
& $reviewPython -m pytest -q -n 2 -o "pythonpath=$reviewSource" --basetemp=.tmp/review-sqlite-sol/pytest tests/unit/test_sqlite_driver.py tests/unit/test_knowledge_store.py tests/unit/test_gemini_call_ledger.py tests/unit/test_reference_retrieval.py tests/unit/test_gemini_reference_smoke.py tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_config_preservation.py tests/unit/test_vlm_diagnostic_config.py tests/unit/test_knowledge_runtime.py tests/unit/test_knowledge_api.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_editor_route_profiles.py tests/unit/test_embedding_gemma2_config.py tests/unit/test_wp12_service_profiles.py tests/unit/test_wp12_a2_profiles.py
$env:HYPOTHESIS_STORAGE_DIRECTORY=(Get-Location).Path+'/.tmp/review-sqlite-sol/hypothesis'
& $reviewPython -m pytest -q -n 2 -o "pythonpath=$reviewSource" --basetemp=.tmp/review-sqlite-sol/pytest-extra tests/unit/test_knowledge_index.py tests/unit/test_requirement_pins.py
& $reviewPython -m pytest -q --hypothesis-profile=explore -o "pythonpath=$reviewSource" --basetemp=.tmp/review-sqlite-sol/pytest-property tests/unit/test_sqlite_driver.py::test_numeric_triplet_invariant
& $reviewPython .tmp/review-sqlite-sol/probes.py
& $reviewPython .tmp/review-sqlite-sol/probes.py --evidence-only
& $reviewPython .tmp/review-sqlite-sol/native_inventory.py
& $reviewPython .tmp/review-sqlite-sol/native_inventory.py --remaining-only
& $reviewPython .tmp/review-sqlite-sol/reverse_import.py
& $reviewPython .tmp/review-sqlite-sol/linter_probe.py
& $reviewPython .tmp/review-sqlite-sol/cleanup.py
rg -n 'sqlite3|pysqlite3|sys.modules' src scripts
git diff --check
git status --short
git rev-parse HEAD
```

| Run | Result / evidence class |
|---|---|
| Main focused suite | **1193 passed, 22 skipped**, 183.05 s; unit/mock_contract/CPU native. [Log](../.tmp/review-sqlite-sol/tests.txt). |
| Index/requirements | **75 passed, 2 skipped**, 12.94 s; unit/mock_contract. [Log](../.tmp/review-sqlite-sol/tests-extra.txt). |
| Explore property | **1 passed**, 1.67 s; invariant exploration. [Log](../.tmp/review-sqlite-sol/property.txt). Two earlier mistyped `-k` selections collected zero tests (exit 5), not passes; corrected to the exact node above. |
| Provenance probes | SOL-1 reproduced with both drivers; SOL-2 plus four sibling mismatches reproduced. Initial script setup mistakes (test import path, approved ledger path, copied-root config, and zero-duration fake overlap) were corrected; no product finding was inferred from those failures. Fresh `--tag=<alphanumeric>` isolates a reproducible rerun. |
| Native inventory/gates | Both drivers' identity, FTS5/bm25, RETURNING and explicit transaction checks succeeded. First invocation then stopped on an invalid helper project root; corrected remaining-only invocation completed retriever/snapshot gates and wheel checks, exit 0. [Initial log](../.tmp/review-sqlite-sol/native.txt), [remaining log](../.tmp/review-sqlite-sol/native-remaining.txt). |
| Reverse import order | Fresh process asserts neither native driver was loaded, imports pysqlite3 first and stdlib second, and confirms distinct 3.53.4/3.49.1 engines/exceptions; exit 0. [Log](../.tmp/review-sqlite-sol/reverse-import.txt). |
| Mutation | One reviewer AST-only linter mutant survives (P3). Author M1–M4 sampled from retained reports: intended gate/busy/integrity/static-identity failures present; original author results retained as author evidence, not new reviewer runs. |
| Git/static scope | `git diff --check` clean; HEAD/branch confirmed; AGENTS/CLAUDE byte identity confirmed. No tracked changes or commit/push. |

Total pytest execution: **1269 passed, 24 skipped**. Six symlink skips require unavailable Windows privileges; eighteen cases intentionally select profiles without an editor. No quality/performance/live inference claim.

## not_run / cleanup / handoff

- **not_run:** Linux native engine/import ordering, hosted Ubuntu/Windows CI and pinned download/install, clean-environment install, full suite, GPU/model/cloud/provider/network/quality/performance, correction-job/A3 all-writer migration/recovery qualification. Explicit scope/environment constraints apply. Ruff/mypy/author mutant replay not repeated without concrete suspicion. Other touched non-store caller suites and the author's inherited correction-runtime timing failure were not rerun; no fresh acceptance claim for them.
- **Cleanup:** removed **163.35 MiB** of owned scratch. Preserved 353 protected database/run-evidence entries; remaining reviewer directory measured **5.15 MiB**, including scripts/logs, synthetic candidates/reports and test-owned ledgers. Exact list: [cleanup.json](../.tmp/review-sqlite-sol/cleanup.json). Links/junctions and protected names were not recursively deleted. No service started; probe threads and spawned test workers completed. Retained reports are synthetic review evidence, never provider qualification.
- **Current status:** REVIEWING / FAIL; PM triage of SOL-1 and SOL-2 required.
- **What was already done:** exhaustive scoped review, row audit, focused tests, both-driver native probes, wheel/native binary verification, one linter mutant and scratch cleanup. Production files unchanged.
- **What the next agent must do:** deduplicate with the independent Opus review, triage severities, fix the two bug classes in one attempt, then review only the delta. Retain part-2 and platform/all-writer release gates; optionally harden the P3 linter.
- **What must not be repeated:** installs/provider calls/full-suite worktree runs, unchanged author mutants, broad rereviews of unchanged bytes, or interpreting a mixed-driver WAL pass/synthetic report/Linux wheel hash as live qualification. Recreate reviewer TEMP before running retained scripts.
