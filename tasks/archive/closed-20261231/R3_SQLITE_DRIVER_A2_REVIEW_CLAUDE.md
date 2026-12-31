> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 SQLite driver part 1, attempt 2: review (Claude)

**VERDICT: PASS.** No P0-P2 finding. Sol F1/F2 and Claude N1/N2 are fixed as classes. Five non-blocking notes follow.

- Candidate: `b4351d3`, delta `d9deac7..b4351d3`, branch `r3-sqlite-driver-20261008`.
- Reviewer: Claude Opus 5.5, round 1 of the attempt-2 chain, high-risk second reviewer (decision 176c). This is an agent review under user delegation. I did not read the Sol review of this delta.
- No tracked file was changed except this report. I made no commit or push.

## Per-invariant disposition

| Invariant / item | Disposition | Evidence |
|---|---|---|
| 1. Final admission runs synchronously on the loop, right before the SDK call | **Holds** | `gemini_editor.py:341-356`: `await run_non_abandonable_thread(prepare)`, then `task.cancelling()`, then sync `pre_dispatch_validate()`, then `task.cancelling()`, then `client.aio.interactions.create(...)`. Nothing between the last check and the call creates a coroutine, so there is no await, thread hop, callback or scheduling point. Route guard `gemini_correction_route.py:347-365` checks `owned.cancelled`, the in-memory `dispatch_cancel_requested`, both deadlines (`>=`), then `admit_destination_dispatch` (no I/O; the `threading.Lock` is held only for a dict pop), then rechecks the live controls. All durable reads (`load_request_assets`, `validate_destination_now`, durable `cancel_requested`) moved to `prepare_dispatch` and run off-loop. |
| Sol's three schedules (revocation, cancel flag, deadline) plus support deadline | **Closed** | Tracked `test_real_route_resume_gap_refuses` (4 modes) and the 12 seeded interleavings pass. MA (validate moved before prepare) is killed by 5 tracked tests. |
| Sibling: revocation during the off-loop read, with the **real** registry token | **Refused** | Probe `test_real_registry_revocation_during_offloop_prepare`, 3 schedules: (a) a loop callback queued by `call_soon_threadsafe` after mint; (b) another thread revoking after mint; (c) another asyncio task on the same loop. Each one gives `gemini_destination_revalidation_failed` with no transport entry and closed clients. Revocation during `validate_destination_now` itself is refused at mint (tracked). |
| Sibling: token identity, single use, deadline and expiry equality | **Refused** | Probe: a valid token dispatches once (`admit`, `dispatch`), and a replay raises. Expiry with `now == expires_at` raises. Deadline equality uses `>=` in the route guard (source). Tracked: wrong registry, wrong authorization, forged, reused, expired, plus a weak-reference drop and a pickle refusal. |
| Sibling: cancellation exactly at dispatch | **Refused when visible at the check** | Tracked: `task.cancel()` inside the final callback and inside client creation. Probe: `call_soon_threadsafe(task.cancel)` from another thread inside admission gives `CancelledError` at the SDK's first suspension (see note N1). `owned.cancel()` sets its `threading.Event` before it queues `task.cancel`, so the rechecks after admission see it. |
| Final admission reads no store | **Holds** | Probe `test_final_admission_reads_no_store`: every public `CorrectionJobStore` method is patched to fail, and `admit_destination_dispatch` still succeeds. Tracked coordinator test: `dispatch_cancel_requested` does not call `get_job`. |
| SOL-1 class: the loop does not block on SQLite or preparation | **Holds** | Probe: a 400 ms blocking `prepare`, with a heartbeat every 10 ms, has a maximum gap of 16 ms. Tracked reference test `reference_ledger_reads_all_run_off_loop` passes in the scoped suite. |
| Caller sweep | **Complete** | `rg pre_dispatch_*`: the correction route is the only validate user, and the reference smoke is the only prepare user (the witness write is unchanged in substance). `gemini_smoke.py:314`, the planner, diagnostic and protocol probes do not use these hooks and are not touched. Missing `dispatch_cancel_requested` refuses (`gemini_correction_route.py:244-246`). The coordinator is the only producer. |
| 2. Whole-string risk-reason allowlist | **Holds** | `sqlite_driver.py:57-69`: every char must be in U+0020..U+007E, at least one non-space, at most 1024. `strip_whitespace=False` overrides `FrozenConfigModel.str_strip_whitespace=True` in both fields (verbatim retention verified). Tracked Hypothesis tests under `--hypothesis-profile=explore`: 45 passed. Reviewer property with an independent regex oracle `[\x20-\x7e]{1,1024}` plus non-space: 4000 examples over full Unicode and an edge alphabet. `SqliteSettings` accept/refuse matches the oracle, and accepted text round-trips verbatim through the qualified `SqliteRuntimeIdentity`. 15 more sibling probes refuse: DEL, NEL, NBSP, fullwidth A, tag char, emoji, U+180E, ALM, U+2061, U+E0001, VS16, VT, FF, CR, US. Empty and space-only reasons refuse in policy and settings. MA/M3-class: the author's M3 (all becomes any) was killed. |
| 3. Linter keeps the attribute rule plus the new forms | **Holds** | `tests/unit/test_sqlite_driver.py:92-104` restores the attribute-name rule alongside qualified aliases. My predecessor's three N1 forms (`loader = importlib; loader.import_module`, `self.importer.import_module`, `importlib.__import__`) plus `self.importer.find_spec` are tracked and pass. 14/14 alias tests and the chokepoint scan pass. Computed names remain outside scope (documented). |
| 4. Docs wording (N2) | **Fixed** | `docs/architecture.md:109` and `docs/deployment.md:305`: setup errors stop store and app creation, and the 503 is described as defensive. This matches `knowledge_api.py:819-830`. The note and index match the code (token is process-local, revocation is local, final guard reads no database). |

## Findings

None at P0-P2.

## Non-blocking notes

| ID | Note |
|---|---|
| N1 | **Release-point semantics (residual, reasoned and probed).** The invariant ends at SDK invocation. The installed google-genai 2.23.0 `AsyncInteractions.create` then awaits `do_request_async` (connection setup) before any bytes leave. A change after the final check that is only a flag, a deadline or a revocation does not stop transmission. A task cancel does (the probe shows the fake transport entered, then `CancelledError` at the first suspension). This is inherent and matches the documented boundary. Cross-thread `request_cancel` is linearized by the event check, so a cancel that lands after the check counts as post-dispatch. |
| N2 | **Durable-only invalidations are checked only in off-loop preparation.** `revoke_destination_dispatch` has no production caller. Changes visible only in the store (a cancel written by another process, placement or claim records, review binding) are read in `prepare_dispatch`, so they keep a read-to-dispatch window. In-process cancel (coordinator `request_cancel` sets the event), deadlines and expiry are live. Documented as "cross-process revocation is not added". Track it with part 2 / A3 all-writer work. |
| N3 | **Test adequacy (P3).** Reviewer mutant MB (`self._now() >= expires_at` becomes `>` in `admit_destination_dispatch`, `reviewed_authorizations.py:645`) survives every tracked registry/route test. My expiry-equality probe kills it. Reviewer mutant MC (drop the post-admission live recheck, `gemini_correction_route.py:358-365`) survives the tracked route tests. That recheck guards only cross-thread events that land during admission. Suggest one expiry-equality test at `admit` and, optionally, one test that sets `owned.cancelled` from inside `admit`. |
| N4 | `SqlitePolicy` accepts a `str` subclass whose `__iter__` hides characters (probe: `"ok\u202e"` accepted). Only programmatic callers can reach this. Configuration and evidence go through pydantic and yield plain `str`. A `type(x) is str` check would close it. |
| N5 | My predecessor's N4 (diagnostic evidence loss after a paid call) and N5 (Git checkout inventory) are deferred as residuals, as permitted. I accept that. |

## Coverage

| Dimension | How checked | Result |
|---|---|---|
| Research gate | Attempt-2 research table and supplement present (CPython 3.12.10 asyncio/WeakKeyDictionary, Pydantic 2.13.5 `StringConstraints`, google-genai 2.23.0) | Present; I spot-checked the SDK `create` path in installed source |
| Correctness, invariant 1 | Line-by-line read of the editor, route, registry and coordinator; real-registry probes; tracked schedules | Holds |
| Edge and failure paths | Preparation failure, cancellation during preparation, retry re-admission, missing signal, forged/reused/cross-registry tokens, expiry equality | Pass |
| Concurrency and lifecycle | Loop heartbeat; cross-thread cancel; other-task revocation; client closure; weak token retention; `wait_non_abandonable_task` re-raises cancellation (`resources.py:16-45`) | Pass (N1, N2) |
| Security and authorization | Single-use registry-bound token, non-serializable; live revocation and expiry; no durable fallback | Pass (N2 residual) |
| Evidence binding | Accepted-risk identity round-trip; forged mixed-character identity refused (tracked); health and evidence serialization | Pass |
| Validation / Unicode | Explore profile, independent regex-oracle property, 15 extra siblings | Pass (N4 nit) |
| Linter | 14 tracked forms, chokepoint; predecessor N1 forms | Pass |
| Configuration audit | Rows below; diff literal scan | Pass |
| Tests and mutants | Scoped suite; 3 reviewer mutants | MA killed; MB and MC survive tracked tests (N3) |
| Docs | architecture, deployment, note and index against code | Pass |
| Secrets / scope | No `.secrets` access; worktree clean except this report | Pass |

### Configuration audit (verified)

| Value / behaviour | Configuration path | Validation | Profile | Test evidence | Literal class |
|---|---|---|---|---|---|
| Accepted-risk reason, 4 owners | `knowledge.store`, `correction.store`, `requirement_planner`, `vlm_diagnostic` `.sqlite_accepted_risk` | Whole-string printable ASCII, non-space, ≤1024, verbatim | All tracked profiles null (git grep, 44 entries) | Tracked mixed property and 18 siblings; reviewer oracle property | configurable |
| Reason alphabet, minimum glyph and length | `SqlitePolicy` | As above | Note documents it | Same | safety-bound; length protocol-bound |
| `strip_whitespace=False` on reason fields | `SqliteSettings`, `SqliteRuntimeIdentity` | Field-local override of model strip | n/a | Verbatim spaces test; reviewer property round-trip | protocol-bound |
| Candidate and support deadlines at release | `CandidateExecutionContext` from `correction.candidate_policy` | Live monotonic `>=`, before and after admission | Existing route profiles | Tracked deadline/support_deadline schedules | configurable (existing) |
| `dispatch_cancel_requested` (None means refuse) | Internal contract | Required by the Gemini route | n/a | `missing_synchronous_cancellation_admission_refuses` | safety-bound |
| Token single use, expiry, revocation | Registry | Lock-guarded pop; live checks | n/a | Tracked plus reviewer probes | safety-bound |

No model, provider, endpoint, device, dtype, memory, worker, batch, geometry, inference, retry, timeout or path setting changed. No hidden material default was found.

## Commands and results

Environment for all runs: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (CPython 3.12.10); `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `-o pythonpath` set to `<worktree>/src` (the mutant copy for mutant runs); TEMP, TMP, basetemp and Hypothesis storage under `<worktree>/.tmp/review-sqlite-a2-claude/`; `-p no:cacheprovider`. The worktree import origin was asserted, and each mutant origin was printed.

| Run | Result | Class |
|---|---|---|
| Scoped: `-n 2` with test_sqlite_driver, test_gemini_editor, test_gemini_correction_route, test_candidate_coordinator, test_reviewed_authorizations, test_gemini_smoke, test_vlm_diagnostic, test_gemini_reference_smoke, test_config, test_config_r1_edges, test_config_preservation, test_vlm_diagnostic_config, test_evidence_hash_scopes | **1352 passed**, 195 s | unit / mock_contract / CPU native SQLite |
| `--hypothesis-profile=explore` on test_sqlite_driver `-k "risk_reason or mixed_disallowed or version"` | **45 passed** | property |
| Reviewer probes (`-p tests.conftest`, 27 cases) | **27 passed** (real-registry revocation ×3, valid token and replay, expiry equality, store-free admission, threadsafe cancel, loop heartbeat, Unicode ×18, str subclass observation) | mock_contract / unit |
| Reviewer regex-oracle property, 4000 examples | Pass | property |
| Mutant MA: validate moved before prepare (`gemini_editor.py`) | **Killed**, 5 failed | mutant |
| Mutant MB: expiry `>=` becomes `>` (`reviewed_authorizations.py:645`) | Survives tracked (8 passed); **killed** by reviewer probe | mutant |
| Mutant MC: drop post-admission recheck (`gemini_correction_route.py:358-365`) | Survives tracked (8 passed) | mutant |

**not_run:**
- Full suite, by the worktree rule.
- Ruff, mypy and flake8: no concrete suspicion; the author and the PM own these runs.
- The author's mutants and the ee4aa4a replay: unchanged bytes.
- Linux, CI, GPU, model, provider, network and live runs.
- Correction-job part 2 and A3 all-writer work.

**Cleanup:** all reviewer scratch (`.tmp/review-sqlite-a2-claude/`: probes, mutant copies, basetemps, Hypothesis storage, reports) was deleted after this report was written. No servers or subprocesses remain.

## Handoff

- **Current status:** REVIEWING. Claude attempt-2 review verdict: **PASS**, with non-blocking notes N1-N5.
- **What was already done:** Single-pass review of `d9deac7..b4351d3` covering all four invariants, Sol's schedules and the siblings, real-registry probes, Unicode properties, linter forms, configuration audit and docs. Scoped tests, explore profile and 3 mutants ran.
- **What the next agent must do:** The PM merges this review with the Sol review and decides on integration. Optionally, the PM adds the expiry-equality test at `admit` (N3) and records N1, N2 and N5 as residuals for part 2 and A3.
- **What must not be repeated:** Do not rerun this scoped selection or these probes on the same bytes, do not run the full suite in the worktree, and do not make provider, GPU or network calls.
