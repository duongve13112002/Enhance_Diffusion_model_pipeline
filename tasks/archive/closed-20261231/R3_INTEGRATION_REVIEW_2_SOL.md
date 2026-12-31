> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 integration attempt 2: independent Sol delta review

2026-10-08; independent reviewer, requested GPT-6.1 Sol / high effort. Reviewed branch `r3-integration-20261008`, HEAD `49c52e3a8e8086cba3ae6de458fecd2f062d31c2`, delta `79dccbc..49c52e3`. This reviewer did not implement the delta. Scope and PM triage follow the user's review brief and [attempt 2](R3_INTEGRATION_TASK.md#attempt-2-windows-handle-ownership); no delegation or implementation edits.

## Findings

None: no reproduced or reasoned P0–P3 defect in the authorized delta. READY applies only to this test-owned Windows handle repair, not the whole R3 integration or live requalification.

## Coverage and sibling sweep

| Dimension / bug class | Evidence and result |
|---|---|
| Scope / production behavior | Read the complete five-file test diff and task additions. `git diff --name-only 79dccbc..49c52e3 -- src tests/conftest.py pyproject.toml` is empty. No production, strict teardown, configuration or dependency change. |
| SQLite ownership / transaction semantics | API: 2/2 raw connections use `closing`; knowledge store: 27/28, including both backup acquisitions; correction jobs: 18/18. Transaction contexts still exit before `closing`, retaining commit/rollback and propagating errors. Original post-context `close()` siblings remain harmlessly idempotent. |
| Store-owned connections / failures | `knowledge_store.py:628` closes in nested `finally`, including binding rejection; `_connect:640` closes on opening validation failure. `correction_jobs.py:1992` closes in `finally`, including validation failures. Store instances retain identity/state, not a persistent SQLite connection. No test substitutes broad cleanup for these owners. |
| Partial acquisition / exceptional exits | `_copy_knowledge_database:1037` and correction `_backup:411` enter the first closing context before opening the second; a second-open or backup failure closes the first. `closing` does not suppress a transaction-exit or close failure. Verified by source inspection; no additional fault-injection run claimed. |
| Unchanged connection siblings | Knowledge-store migration blocker at `:930` closes in its own `finally:948`. Reader proxy at `:669` forwards `close` to the store-owned real connection; `original_connect` wrappers at `:714/:915` transfer ownership to the store context. Concurrent-opener, older-writer, unknown-schema and rollback siblings all ran in the scoped module run. [Inventory](reports/r3-integration-review2-sol/handle-inventory.json) / [AST audit](reports/r3-integration-review2-sol/static-audit.json). |
| Lease ownership / stranded-state preservation | Opt-in fixture `test_embedding_server.py:575` captures actual successful `_try` results, releases in `finally`, asserts release, and depends on `project_tmp`, so release precedes strict deletion. Both test bodies still observe held GPU IDs, unhealthy state and refusal before release. Managed client shutdown runs before fixture teardown. Synthetic backend allocates no GPU resources. |
| Lease siblings / failure paths | Dedicated-conflict test `:554` releases its external holder in `finally`; successful backend cleanup releases the service lease. Failed unload without a lease retains cleanup-error assertions. `_try` owns partial descriptor acquisition; `_LeasedBackend.aclose` still strands the real lease on failed unload. CPU-only `_ClosingBackend` is a labelled resource-free double. |
| Client / service / concurrency lifecycle | Embedding `TestClient` contexts own lifespan/portal shutdown; exceptional-shutdown helper wraps `__exit__` only, retaining body failures. Runner tests inject a recording runner, starting no server. Knowledge API bare in-process clients create and close a portal per request; entered clients close lifespan/portal via their context. Production-service fixtures here are resource-free doubles. Pools use context managers and reader threads are joined; no new lifecycle defect in these siblings. |
| Strict R3-RESID / real leak detection | Shared `_remove_project_tmp` still calls `shutil.rmtree` directly; its errors propagate. New regressions hold usable SQLite / actual lease handles, observe WinError 32, then close their own deliberate leaks in `finally`. M1/M2 below independently prove reachable leaks still cause teardown errors; M3 proves neither new regression passes with early release. |
| Assertions / non-vacuity / skips | AST comparison against `79dccbc` preserves all 531 existing assertions, all existing `pytest.raises` calls, all test functions and skip/xfail calls. The fixture adds one release assertion. No prior failure path is removed; Windows-only markers apply solely to the two new OS-specific deletion regressions. |
| Configuration / literals / research | Attempt-2 impact, research, per-test root causes, checks, audit and handoff inspected. Audit below has no runtime setting delta; new literals are test-only. No model identity, timeout, lease policy or deployment default changes. |
| Security / evidence / platform | Canonical venv used read-only, user site and bytecode disabled; source origin asserted inside pytest at session start/finish in controller and workers. Copied-test mutants leave all five originals and conftest hashes unchanged. No secrets access, installs, provider/network calls, GPU/model execution or Git writes. Windows evidence only; Linux not inferred. |
| Docs / typing / residuals | User's PM triage governs: configured mypy `files = ["src/image_correction"]`; legacy-test typing debt is not this gate. Inspected author's diagnostic comparison (zero added/removed); no new diagnostic alleged and no lint/mypy rerun. I3 and 18 owned-venv prerequisites remain outside this acceptance. |

## Research evidence

| Source / version | Read | Finding | Class |
|---|---|---|---|
| Attempt-2 research table; project owners at `49c52e3`; CPython 3.12.10 / SQLite 3.49.1 | Raw task and owner code | SQLite transaction context is not closure; stores already close; outer `closing` preserves the transaction boundary. | source-verified; documented evidence reused |
| Installed Starlette 1.6.0 `testclient.py:349/:423/:679/:708`; HTTPX 0.28.1 | Raw installed source | Unentered in-process requests own temporary portals; entered clients own lifespan/portal context cleanup. No provider transport is involved. | source-verified |
| `gpu_lease.py:184/:327/:494`, `tests/conftest.py:190/:198` at `49c52e3` | Raw | Real leases retain descriptors on unload failure; strict filesystem deletion exposes them; only opted-in synthetic owners release after assertions. | source-verified |
| Scoped Windows run and three reviewer mutants below | Raw logs | Ownership omissions fail strict teardown; early release fails both leak regressions. | experiment |

## Checks and exact execution

Evidence directory: [reports/r3-integration-review2-sol](reports/r3-integration-review2-sol/). Windows CPython 3.12.10; pip 25.0.1, pytest 9.1.1, xdist 3.8.0, SQLite 3.49.1. Interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.

Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, `R3_EXPECTED_SRC=<worktree>/src`; `TEMP=TMP=TMPDIR=<worktree>/.tmp/review-int2-sol/temp`; Hypothesis and XDG caches under that same scratch root. Every pytest invocation uses the same forward-slash source path in `-o pythonpath` and two workers. [Origin guard](reports/r3-integration-review2-sol/review_origin.py.txt) and [entry](reports/r3-integration-review2-sol/pytest_entry.py.txt) are archived; origin JSON records are retained.

```powershell
$w = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-integration'
$py = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
& $py .tmp/review-int2-sol/pytest_entry.py -p review_origin `
  -o "pythonpath=$w/src" -o cache_dir=.tmp/review-int2-sol/pytest-cache `
  -n 2 --basetemp="$w/.tmp/review-int2-sol/basetemp" -q -ra `
  --junitxml=tasks/reports/r3-integration-review2-sol/scoped.xml `
  tests/unit/test_embedding_server.py tests/unit/test_knowledge_api.py `
  tests/unit/test_knowledge_store.py tests/unit/test_correction_jobs.py `
  tests/unit/test_r3_handle_ownership.py
& $py .tmp/review-int2-sol/run_mutants.py
& $py .tmp/review-int2-sol/static_audit.py
& .tmp/review-int2-sol/cleanup.ps1
```

| Check | Actual result |
|---|---|
| Five scoped files, one final-tree Windows run | **192 passed, 3 skipped**, 13.63 s, zero unexpected teardown errors. Existing symlink-privilege skips only; two Starlette deprecation warnings. [Log](reports/r3-integration-review2-sol/scoped.log), [XML](reports/r3-integration-review2-sol/scoped.xml). |
| M1: omit API rollback-count connection `closing` at `:1836` | Killed: **1 body passed, 1 teardown error**, exact WinError 32 on `knowledge-api.sqlite3`. [Log](reports/r3-integration-review2-sol/M1-api-rollback-close.log). |
| M2: omit fixture `leases.append(lease)` at `:585` | Killed: **2 bodies passed, 2 teardown errors**, exact WinError 32 on both GPU lock files. No early release or stranded-state assertion was changed. [Log](reports/r3-integration-review2-sol/M2-lease-capture.log). |
| M3: close SQLite / release lease immediately after live-handle assertions | Killed: **2 failed**, both `DID NOT RAISE PermissionError`; proves real held handles are necessary to both regressions. [Log](reports/r3-integration-review2-sol/M3-early-release-regressions.log). |
| Static structural audit / copied-test isolation | 531 existing assertions and prior failure/skip checks unchanged; no runtime/conftest/config diff; original hashes unchanged. [Audit](reports/r3-integration-review2-sol/static-audit.json), [mutant argv, edits, environment and hashes](reports/r3-integration-review2-sol/mutants.json), [runner](reports/r3-integration-review2-sol/run_mutants.py.txt). Initial audit helper included the new fixture assertion in equality; helper narrowed comparison to pre-existing functions, without changing reviewed bytes or repeating pytest. |
| Cleanup | Removed reviewer scratch plus three precisely recorded mutant residue trees, **204,628 bytes reclaimed**, zero residuals. Checked resolved containment and every entry for reparse points before native PowerShell deletion; protected trees untouched. [Report](reports/r3-integration-review2-sol/cleanup.json), [script](reports/r3-integration-review2-sol/cleanup.ps1.txt). |

## Configuration audit

Configuration impact: **None**; review and test-owner lifecycle only. No runtime settings, schemas or profiles changed.

| Changed value / behavior | Configuration path | Validation | Example/profile | Override or failure evidence | Literal class |
|---|---|---|---|---|---|
| Test SQLite closure / transaction order | None | Nested `closing`, transaction first on exit | N/A | Scoped errors/rollback/immutability tests; reviewer M1 | test-only |
| Backup partial-open closure | None | First owner entered before second acquisition | N/A | Source path inspection; scoped restore/migration tests | test-only |
| Captured synthetic stranded leases | None | Opt-in fixture; release after assertions, before project scratch deletion | N/A | Both stranded-state tests; reviewer M2 | test-only |
| Intentional-leak labels / proof table / GPU 0 / WinError 32 | None | Live handle and exact OS failure asserted; finally closes owner | N/A | Both new tests; reviewer M3 | test-only |
| Reviewer paths / two workers / source guard | Review environment only | Explicit worktree paths; origin assertions; reparse/containment cleanup checks | N/A | All scoped/mutant runs; retained argv and cleanup | test-only |

## Not run

- Author's mutants, lint, format and mypy: no concrete suspicion; no redundant reruns. Legacy-test mypy debt is outside the configured source gate.
- Full suite, other test modules, Linux execution, GPU/model/provider/network checks, performance/quality review, I3 environment update and 18 owned-venv prerequisites: outside this delta authorization.
- Additional mutants or dynamic second-open fault probe: three-mutant cap reached; partial acquisition verified from context entry/exit code.
- Git mutation, commit and push: prohibited. Initial tracked tree clean; reviewer adds only this report and its small evidence directory.

## Handoff

- **Current status:** DONE; independent scoped delta review READY, no findings.
- **What was already done:** reviewed owner and sibling classes, ran the five authorized Windows files, killed three distinct reviewer mutants, checked retained assertions/source isolation and deleted all reviewer scratch.
- **What the next agent must do:** PM combines this result with the other required independent review; retains I3/owned-venv/code-freeze and live requalification as their separate gates. No fix requested by this review.
- **What must not be repeated:** same-byte scoped tests, these mutants or author's checks; full suite in this worktree; secrets inspection, installs, real stranded-lease release, teardown masking or Git writes by this reviewer.

VERDICT: READY
