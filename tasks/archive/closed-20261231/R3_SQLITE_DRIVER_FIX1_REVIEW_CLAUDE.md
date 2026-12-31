> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite driver part 1, fix round 1: delta re-review (Claude, round 2)

Agent review under user delegation (high-risk second reviewer, decision 176c). Reviewer: Claude Opus 5.5 on Claude Code. Candidate: branch `r3-sqlite-driver-20261008`, commit `ee4aa4a`, delta `e6e1238..ee4aa4a`. Scope: delta only (decision 112 point 5). Independent of the Sol re-review.

## Verdict

**PASS.** Every merged item is fixed. No P0-P2 finding in the changed lines, and no P0/P1 review miss in unchanged code. Five non-blocking notes follow (N1 is a P3 linter regression).

## Per-item disposition

| Item | Disposition | Evidence |
|---|---|---|
| F1(a) rollback turns `/health` into a restart signal | **Fixed** | `/health` reads `store.sqlite_engine_identity` (the setup identity, `knowledge_store.py:296-300`). Probe P2 replays the predecessor's probe2 without forbidding `_connect`, on both drivers: backup, publish, restore, then `/health` returns 200 with 0 connections opened, and the store still refuses `publisher-2` with "rolled back". The tracked `test_health_after_rollback_does_not_signal_restart` passes. |
| F1(b) read-slot bypass | **Fixed** | Probe P3 (`max_read_connections=1`, slot held, 20 `/health` calls): all 200, 0 connections, both drivers. The tracked held-slot test passes. |
| F2 profile test reads ignored local profiles | **Fixed** | `git ls-files -- configs` replaces `rglob`. `test_profile_inventory_ignores_local_files` passes. |
| F3 untested safety checks (RA/RB/RC) | **Fixed** | Predecessor mutants replayed on ee4aa4a and all **killed**: RA 5 failed / 1 passed; RB 2 failed (both drivers); RC 1 failed / 3 passed (the prefix case kills it; the distribution case is also refused by the surviving native-parent gate). |
| SOL-1 synchronous ledger reads on the loop | **Fixed** | `GeminiCallLedger.read_sqlite_identity` uses `run_non_abandonable_thread`. Every async consumer moved: diagnostic `_request_settings`, both smoke producers, and the reference report. Reference `_binding`, `_open_ledger` and `_ledger_rows` reads and the pre-dispatch callback also run in owned workers. The native-lock heartbeat tests (both drivers, before and after the paid call) pass. |
| SOL-2 concurrency evidence ignores the runtime and policy | **Fixed** | The loader compares the complete identity and translates `SqliteSetupError` into a refusal. The digest binds all three policy fields. Producers refuse a mismatched ledger before dispatch. Probe P9: a real stdlib report loaded under a pysqlite3 profile is refused end to end, and is still refused with `_config_sha256` patched to match. So the identity comparison alone refuses. |
| Visible-text accepted-risk reason | **Fixed as specified** | Invisible-only, format, bidi, combining, NUL, ESC-only and non-ASCII-only reasons are refused (P5). Reasons that contain any ASCII glyph are accepted verbatim (see N3). The explore-profile Hypothesis run passes 4/4. |
| Canonical minimum version | **Fixed** | Leading zeros, `+`, embedded whitespace, fullwidth, Arabic-Indic, ZWSP and 4-digit forms are refused (P6). Leading and trailing ASCII whitespace is stripped by the pre-existing `FrozenConfigModel` `str_strip_whitespace` before validation (`" 3.51.3"` becomes `"3.51.3"`). This is harmless normalization, not new. |
| Wider import-linter forms, including `scripts/` | **Fixed, with a partial regression (N1)** | All ten new alias forms are detected and `scripts/` is scanned. Three forms that the old linter caught are now missed. |
| `/health` body documented | **Fixed (wording note N2)** | Both `docs/architecture.md` and `docs/deployment.md` list every field. |

## Requested siblings

| Sibling | Result |
|---|---|
| Health during a held write lock | P1, both drivers: 200 in ≤16 ms, 0 connections. |
| Health during setup failure | P4: a store with minimum `999.0.0` raises `SqliteSetupError` before the file exists, so no app or health route is built. The health 503 branch is unreachable for a built store (N2). |
| Async read cancelled mid-flight | Own lifecycle probe: cancellation waits 0.14-0.16 s for the owned read to finish. No extra threads remain after `asyncio.run`, and the ledger file plus `-wal`/`-shm` are deletable on Windows, so no handle leaked (both drivers). The tracked pre-paid cancellation test passes. |
| Cancelled after a paid call | P7: ledger `completed` and exactly one settlement. The paid stage's evidence file is not written (N4). |
| Settlement ordering with two concurrent callers | P8: each caller settles before its identity read. Cancelling caller A during its post-paid identity read leaves caller B's result intact. Each reservation is settled exactly once; rows `(1, completed)`, `(2, completed)`. |
| Evidence under the other driver | P9 (concurrency, stdlib report under a pysqlite3 profile): refused. Reference: RA and the five tracked identity-mismatch cases refuse. |
| Unicode format, combining and bidi characters in the risk reason | P5: alone they are refused. Combined with ASCII they are accepted verbatim, for example `"a\u202eksir detpecca"` (N3). |
| Version strings with plus signs or whitespace | P6: as in the table above. |
| New owned worker threads | No new pool. The delta reuses the existing `run_non_abandonable_thread` (`asyncio.to_thread` on the loop's default executor, joined by `asyncio.run` and at interpreter exit like every existing ledger method). The correction route's `validate_dispatch` now runs in an executor thread inside the route's own `asyncio.run`. It touches only thread-safe state and the route's own revalidation, and the 19 route tests pass. |
| Bootstrap test timing | **Not made flaky by this delta.** `test_legacy_wal_bootstrap_waits_only_within_configured_budget` and the ledger bootstrap code are byte-unchanged in `e6e1238..ee4aa4a`. The test passed in this review's two-worker run. Its 500 ms busy budget against main-thread scheduling under load is a pre-existing environment residual. The delta's new native-lock tests add load but no code path. |

## Findings

None blocking.

## Non-blocking notes

| # | Note |
|---|---|
| N1 | **P3, reproduced (test-only linter regression).** The new `sqlite_imports` (`tests/unit/test_sqlite_driver.py:59-115`) matches only qualified alias names. Three forms the old attribute-name rule caught now pass: `loader = importlib; loader.import_module("sqlite3")`, `self.importer.import_module("sqlite3")` and `importlib.__import__("sqlite3")` (old=True, new=False in an in-process comparison). There is no current production violation. Minimal fix: also flag any `Call` whose attribute is `import_module`, `__import__` or `find_spec` with a literal sqlite name, as the old rule did. |
| N2 | Docs and dead branch (PM-fixable). `KnowledgeStore.sqlite_engine_identity` returns a plain attribute set in `SqliteDriver.__init__`, so `except SqliteSetupError` in `knowledge_api.py:821` cannot fire for a built store. `test_health_runtime_failure_is_structured` reaches it only by monkeypatching the property. The docs sentence "A SQLite driver setup error returns 503 ..." should say that setup errors stop the store and app from being created. Fail-closed either way. |
| N3 | The risk reason accepts embedded bidi overrides, ANSI escapes and NUL whenever one ASCII glyph is present. `/health` returns it verbatim (JSON escapes control characters, not U+202E). This meets the stated allowlist. Consider rejecting `Cc` and `Cf` categories outright. |
| N4 | A cancellation or ledger error during the post-settle `read_sqlite_identity` (`vlm_diagnostic.py:1334`) loses the paid stage's evidence file. The ledger keeps the correct `completed` accounting. The same loss class already existed for cancellation during `await settle` and `_close_client`, so this is not a new defect class. Minimal hardening: measure identity once before `reserve` and pass it to `_dispatch` and `_local_failure`. A `SqliteSetupError` from `connect` would also escape untranslated (`_connect` catches only `OSError` and `Error`); this is reasoned, practically unreachable in-process. |
| N5 | The profile test now requires `git` on PATH and a Git checkout. This is true in CI and the worktree, false in a copied-source tree. |

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| Each merged item | Diff read in full (src, tests, docs); tracked regressions run; predecessor probes and mutants replayed | All fixed |
| Correctness and failure paths | Probes P1-P9; loader, producer and policy paths traced | No defect; N2, N4 |
| Concurrency and cancellation | P7, P8, lifecycle probe, tracked heartbeat and cancellation tests | Ordering correct; no double settlement |
| Lifecycle and cleanup | Thread enumeration after `asyncio.run`; Windows file-deletion check for open handles; route callback threading read | No leaked threads or connections |
| Evidence binding | P9 (both isolated and end to end); RA; digest-binding tests | Complete identity plus policy binding |
| Configuration audit | Task audit rows checked against the diff. No new field or default. Tightened validation on the shared `SqlitePolicy`. Literals: visible alphabet safety-bound, regex widths protocol-bound. The planner-null Gemini editor profiles (`configs/services/editor-sdxl*.example.yaml`) have no shared ledger, so refusing evidence there is fail-closed and matches the reference loader. | Pass |
| Validation grammars | Explore-profile Hypothesis (4 passed); P5 and P6 sibling forms | Pass; N3 |
| Security and secrets | No `.secrets` access; risk text exposure reviewed | N3 |
| Tests and mutation | 3 reviewer mutants (RA, RB, RC replay), all killed; linter comparison | N1 |
| Docs | README, architecture, deployment, note and index delta read | N2 |
| Unchanged code | Callers of the changed APIs swept (`git grep`) | No P0/P1 miss |

## Commands and results

Environment: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (pip 25.0.1); `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`; import origin asserted; `TEMP`, `TMP`, basetemp and Hypothesis storage under `.tmp/review-sqlite2-claude/`; `-p no:cacheprovider`.

| Run | Result | Class |
|---|---|---|
| `pytest -n 2` over `test_sqlite_driver`, `test_knowledge_api`, `test_knowledge_store`, `test_gemini_call_ledger`, `test_gemini_smoke`, `test_gemini_reference_smoke`, `test_vlm_diagnostic`, `test_gemini_editor`, `test_gemini_correction_route`, `test_config`, `test_config_r1_edges`, `test_vlm_diagnostic_config`, `test_evidence_hash_scopes` | **1120 passed, 3 skipped** (symlink privilege), 249 s | unit / mock_contract / CPU native |
| Temporary probe module P1-P9 (deleted after the run) | 40 passed; observations as quoted | CPU native probes |
| `--hypothesis-profile=explore -k "visible_allowlist or noncanonical or invisible_only or numeric_triplet"` | 4 passed | property |
| Mutants RA, RB, RC (in place, restored byte-for-byte) | All killed | mutation |
| Lifecycle probe (cancelled owned read, both drivers) | 0 extra threads, files deletable | CPU native |
| Linter old-vs-new comparison | N1 | static probe |

## not_run

- Ruff, mypy and Flake8: no concrete suspicion; the author ran them.
- The full suite: worktree rule.
- Linux and hosted CI.
- GPU, model, provider, network and paid calls.
- The predecessor's original probe scripts: superseded by tracked tests and re-implemented here.
- Author mutants M4 and M5: sampled from the task report, not rerun.
- Correction-job part 2.

## Handoff

- **Current status:** REVIEWING. Claude round-2 verdict **PASS**. No P0-P2 findings; notes N1-N5 are non-blocking.
- **What was already done:**
  - Delta reviewed.
  - All merged items verified fixed.
  - Predecessor probes and mutants replayed: mutants killed, probes pass.
  - All requested siblings probed.
  - Reviewer scratch deleted. This report is the only file added.
- **What the next agent must do:**
  - PM: merge with the Sol re-review.
  - Fix N2 wording at integration.
  - Optionally take N1, N3 and N4 as a P3 follow-up.
  - Keep the part-2, Linux/CI and wheel residuals.
- **What must not be repeated:**
  - Rerunning this review's 13-file selection, RA/RB/RC or the P1-P9 probes on unchanged bytes.
  - Treating mock reports as live qualification.
