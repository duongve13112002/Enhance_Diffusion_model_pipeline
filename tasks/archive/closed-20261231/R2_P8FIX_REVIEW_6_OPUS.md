> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2-P8FIX final integration-candidate review (Opus 5.5)

- Reviewer: Claude Code, Opus 5.5 (`claude-opus-5-5`), single final-candidate reviewer under decision 168. This is an agent review under user delegation. Implementer of attempt 5: Sonnet 5.5.
- Candidate: branch `r2-p8fix-20261007`, code commit `4240626`. Review records are at `d8c726c`, and `git diff 4240626 d8c726c -- src tests` is empty. Merge base with `main` is `450e2b3`.
- Scope: the whole P8FIX change, `git diff 450e2b3..4240626 -- src tests` (concurrency, SAM service, correction API, WP8 process/runtime, three test files). The focus was where the Gemini and Sol attempt-5 reviews could miss something: release only on completion evidence, owner-ordered buckets, interrupt precedence through chains, lock/join discipline, the restart-required state, and whether the tests prove the invariant.
- Byte binding: the SHA256 values of `concurrency.py` (`c70c29b3…40fe6a`), `sam3_service.py` (`8b24a769…7d8`) and `test_multi_owner_cleanup.py` (`0fe7c7bd…b593`) match the attempt-5 handoff.
- **Result: no P0-P2 finding.** There is one reproduced P3 (residual accuracy) and several non-blocking notes. The approved invariant holds at every changed release site.

## Findings

### F1 (P3, reproduced, non-blocking): the restart-required state is not visible, and it does not refuse work

- **Sites:** `concurrency.py:249-259` and `:366-381` (failed start keeps the record), `concurrency.py:367` (`missing` counts the retained record), `sam3_service.py:218-235` (`segment` does not mark the service unhealthy) and `:242-256` (health ignores the scheduler).
- **Bug class:** truthfulness of the fail-closed degraded state. Root cause: the retained never-started record counts as a live worker, but nothing records that the scheduler can no longer start one.
- **Steps:** I ran the reviewer probe `probe_opus.py` (scratch, now deleted) with the canonical `.venv`, `PYTHONPATH=<worktree>/src` and the origin asserted. The probe patches `threading.Thread.start` so that the first `inference-batch*` start raises `RuntimeError("can't start new thread")` before launch, which is the native-failure shape.
  1. `ConcurrentBatchScheduler(worker_count=1)`: `submit(1)` raises the start error. Then `submit(2, timeout_seconds=0.5)` is **admitted**.
  2. The same with `worker_count=2`, then `submit(2)`.
  3. `Sam3ManagedService` (the labelled `service_for({0: Adapter()})` double), `segment(work_item(0), timeout_seconds=0.4)`, then `lifecycle_snapshot()` and a second `segment`.
- **Observed:**
  1. With `worker_count=1`, the second submit raises `ServiceDeadlineError(work_continues=False)` after 0.50 s. `snapshot.worker_count=1` while 0 threads are alive, and `wait_until_idle` is False.
  2. With `worker_count=2`, the second submit **succeeds** at reduced capacity. The retained record stays in `worker_count`.
  3. For SAM: `healthy=True`, `closed=False`, `_unhealthy=False`, and the second segment fails only by deadline after 0.41 s.
- **Expected** (the PM's residual wording, decision 168): "the scheduler or SAM service refuses work and close until the process restarts".
- **Actual:** close does fail closed, which is correct. But work is admitted and each request holds an admission slot until its full deadline, and the published health stays `True`, so nothing signals that a restart is required. With 2 or more workers the service keeps serving at reduced capacity.
- **Why it matters:** this is not a false cleanup success. Post-close `worker_count == 0` qualification checks still fail closed. But an operator or orchestrator reading service info sees a healthy service that times out every request (with the single-worker 8 GB profile) and is never told to restart.
- **Minimal fix (choose one):**
  - Docs-only, no attempt cost: reword the O-P3-1 residual to "requests time out at their own deadline, health stays true, and with 2 or more workers capacity silently drops; restart required".
  - Small code follow-up: when `_ensure_workers_locked` raises, set a scheduler `start_failed` flag so later submits raise `ServiceBusyError` at once, and have SAM `segment` set `_unhealthy` on a non-busy, non-deadline submit failure. Each change needs a test.
- **Sibling sweep:** the editor service uses the same scheduler and has the same exposure (`editor_service.py:436-448` health ignores the scheduler). The worker-restart path (`concurrency.py:406-410`, start failure inside the dying worker) leaves queued requests to time out the same way. That was already disclosed by the implementer.

## Non-blocking notes (suspicions or unreachable paths; none blocks)

- **N1 (reproduced in a function probe; no project producer found):** in `raise_cleanup_failures` (`concurrency.py:105-114`), suppose a collected `BaseExceptionGroup` contains only the interrupt and carries its own `__cause__` or `__context__`. `subgroup` then returns `None`, so the group's own links are dropped. The probe returned the interrupt, with the group's `OSError` evidence unreachable, for both `__cause__` and `__context__`. No project cleanup call raises a group directly (`raise_cleanup_failures` never raises one, and grep finds no other `ExceptionGroup` producer in `src/`), so this is not a reachable loss today. Fix if wanted: when `remaining is None`, append the group's non-None `__cause__` and `__context__` to `others`.
- **N2 (reasoned):** two concurrent `Sam3ManagedService.close()` calls can both consume the same completed retained attempt (`sam3_service.py:504-526`). Both then raise the same interrupt object, and `raise interrupt from …` (`concurrency.py:115-118`) mutates the shared `__cause__` and `__traceback__` from two threads. An interleaving between reading `interrupt.__cause__` and the `raise` can drop one caller's attached group. This loses diagnostics only; ownership is unaffected, because removal is identity-checked. It was not reproduced, since there is no deterministic hook.
- **N3 (reproduced; unchanged pre-existing logic):** an owned scheduler worker that raises `SystemExit` or `KeyboardInterrupt` from the processor (`concurrency.py:476-488` catches only `Exception`) ends silently through the default thread excepthook. In the probe the caller got `ServiceDeadlineError(work_continues=True)` after 0.41 s, although no work continues. `on_late_completion` never fired, and `close()` then succeeded with `worker_count=0`. The interrupt is lost. In the SAM path the process leaf wraps interrupts as `Sam3AdapterError` and worker threads never receive signals, so only explicit raises reach this. I suggest recording it as a residual, together with the inherited `errors[0]` aggregators.
- **N4:** `Thread.start()` runs under SAM `_lifecycle_lock` (`sam3_service.py:489-500`, new since attempt 3) and under the scheduler `_condition` (pre-existing). Its acknowledgement wait has no bound. A native thread that launched but never bootstraps would block every later `close()` or `segment()` without a deadline. This is theoretical (an OS scheduling stall); there is no reproduction.
- **N5:** "owner order" is defined per collector. SAM `close()` is phase-major (close, unload, scheduler, unload, snapshot, verify), which is chronological. The scheduler's owner order is set-iteration order, and each worker's errors stay contiguous. Both are consistent with "first observed interrupt wins". The PM docs at acceptance should state this definition.
- **N6:** an asynchronous `KeyboardInterrupt` that lands between statements of a cleanup loop can still skip later owners; this is a CPython limit. WP8 `ServiceSession.stop` only reassigns `_started` after the loop, so this case keeps every owner (fail closed). The SAM and scheduler records likewise stay retained.
- **N7:** the production-collector property does not generate wait-phase or join-phase failures (Sol noted the same). Owner order for those phases relies on source review plus `test_sam_interrupted_wait_attaches_completed_operation_failure_and_attempts_rest`.

## Coverage

| Dimension | What I checked and how | Result |
|---|---|---|
| Release only on completion evidence | Read every removal site: scheduler `_prune_workers_locked`/`_run_worker` (gated on `done`), SAM `_cleanup_operations` (`done` check, then `continue`, then an identity-checked delete), `_release_adapter` (discard after unload and release return; identity-checked lease delete), WP8 `_started`/registry. Mutants R2 and R3 below. | Holds |
| Start failure keeps ownership | Both start sites have no drop branch. Native, interrupt-after-launch and pre-ident tests pass. Probe A confirms the record is retained and close fails closed. | Holds; F1 is about how visible the state is |
| Per-owner buckets, flattened in owner order, no loss or duplication | Traced construction, start, wait, operation and join paths into one bucket each, returned at `sam3_service.py:527`. One owner can report both `start_error` and `unverified`; those are distinct objects. A repeated `_unload_all` adds a fresh `unverified` per call, never the same object twice. | Holds; N1 and N2 are edge notes |
| Interrupt precedence through chains | `_first_interrupt` does a pre-order walk over members, cause and context, with a shared `seen` set and cycle safety. `raise_cleanup_failures` re-raises the exact object and keeps the prior `__cause__`. CancelledError: all three collectors are synchronous, and grep shows no asyncio producer inside them, so it is out of scope by design. Prior notes on implicit-context promotion (attempt-4 N1/N2) re-checked: `owned_services` runs stop in a `finally`, so promotion re-raises the in-flight Ctrl-C, which is the intended behaviour. | Holds |
| No deadlock; no lock held across join or wait | Scheduler joins and waits run outside `_condition`; SAM waits and joins run outside `_lifecycle_lock`. Lock order is slot lock, then lifecycle lock, everywhere, and no path takes lifecycle then slot. `start()` under a lock only waits for bootstrap. | Holds; N4 |
| Restart-required state refuses work | Probe A at scheduler (1 and 2 workers) and SAM level. | F1 (P3) |
| Lifecycle and cleanup | Bounded shared deadlines with zero clamps (SAM, scheduler, WP8). Close validates the timeout before changing state. Probe and mutant threads were released, and the processes exited. | Holds |
| Security and secrets | The delta has no credential, path, endpoint or authorization change. I did not open or list `.secrets/`. No network, provider, GPU or model call; no child process. | No issue |
| Evidence binding | Hashes match the handoff. The review-record commit has no code delta. WP8 and correction runtime files were last changed in attempts 3 and 1 and were reviewed then. Historical evidence is untouched; the PM must still handle the stale qualification scopes (as recorded). | No issue |
| Configuration audit | Literal scan of the whole runtime diff: 40 added lines. All are fixed error texts (protocol-bound or safety-bound), `0.0` clamps and the `close`/`unload`/`verify` phase keys (safety-bound), HTTP 422 and the getattr name `close` (protocol-bound). The attempt-5 delta adds only the moved `"SAM 3 adapter cleanup is unverified"` string. No new setting or hidden default. The attempt 1-5 audit rows cover the existing settings (`service_stop_timeout_seconds`, `shutdown_timeout_seconds`, scheduler `close(timeout_seconds)`, `max_deadline_seconds`). | Complete |
| Tests prove the invariant | 71/71 pass. Generated properties: the production collector (8 kinds, up to 4 owners) plus the attempt-3/4 ordered properties. A real CPython join interrupt and a real pre-ident launch are exercised. Author 7/7 and Sol 3/3 mutants were killed; my 3 mutants (release-site and join-reporting mutants R1-R3) were all killed by behavioural assertions. | Adequate; N7 |
| Docs | Code comments and docstrings match behaviour. Shared docs, residual wording (fix F1's wording) and the whole-session `service_stop_timeout_seconds` wording are PM work at acceptance (decision 113). The task file has the research table, the audit, the sibling sweep and the four labels. | PM action |
| Research gate | Attempt 4/5 tables reused (CPython 3.12.10 `Thread.start`, `_bootstrap_inner`, exception chaining). This review uses no new external API. | Present |

## Commands and results

Environment: canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (CPython 3.12.10, user site disabled), with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `CUDA_VISIBLE_DEVICES=-1`, `PYTHONPATH=<src under test>;<scratch plugin dir>`, and TMP/TEMP under `.tmp/opus-a5-final`. A scratch `opus_origin_guard` plugin asserted that the `image_correction`, `concurrency` and `sam3_service` origins match the expected `src` in the controller and in the xdist workers.

| Check | Class | Result |
|---|---|---|
| `python -m pytest -q -p no:cacheprovider -p opus_origin_guard -n 2 -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/opus-a5-final/pt-candidate --hypothesis-profile=ci tests/unit/test_multi_owner_cleanup.py` | unit / mock_contract | 71 passed, 0 skipped, 9.77 s |
| `probe_opus.py` (probes A, B, C above) | reviewer probe, labelled doubles | Observations as recorded in F1, N1 and N3 |
| R1: the scheduler close swallows a join exception (`errors.append(error)` replaced by `pass`); `-k scheduler`, `-n 2`, copied `src` | mutation | Killed: 5 failed, 8 passed (join-state matrix and real CPython join interrupt) |
| R2: remove `continue` after the SAM `unverified` append, so the record is consumed and deleted without `done`; `-k sam` | mutation | Killed: 9 failed, 22 passed (blocked cleanup, native, interrupt and pre-ident retention, A4-S2) |
| R3: the scheduler close checks `worker.is_alive()` instead of `done.wait(...)`; `-k scheduler` | mutation | Killed: 4 failed, 9 passed (real CPython join interrupt, shared budget, join-state) |
| `git diff --stat -- src tests` after the mutants | integrity | Empty; no tracked file edited |

`not_run`: full suite; `test_concurrency.py` and `test_sam3_service.py` (same bytes Sol already ran, no new question); WP8 and correction API test files (no delta since attempts 1 and 3, already reviewed); ruff, format, flake8 and mypy (hash-matched bytes, no concrete suspicion); the explore Hypothesis profile; Gemini and Sol probes and the author mutants; native OS signals or process lifecycle; GPU, model, provider or network calls; CI; Git staging, commit or push.

## Configuration audit (reviewer confirmation)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override or failure test | Class |
|---|---|---|---|---|---|
| Worker and SAM-operation retention on any start failure | Internal `_workers`/`_worker_done`, `_adapter_cleanup` | Release only on the owned `done` | None (safety invariant) | Native, interrupt and pre-ident tests; R2, R3 | safety-bound |
| Per-owner failure buckets and first-interrupt precedence | Internal collector, `raise_cleanup_failures` | Owner-ordered flatten; exact interrupt re-raised | None | A4-S2 and construction tests, collector property; R1 | safety-bound |
| Shared teardown deadlines | `Sam3ServiceConfig.shutdown_timeout_seconds`; scheduler `close(timeout_seconds)`; `ResourceSettings.service_stop_timeout_seconds` | Existing finite, non-negative and positive validators; unchanged | SAM and WP8 profiles unchanged | Shared-budget and invalid-timeout tests | configurable (unchanged) |
| Fixed cleanup texts, phase keys, 0.0 clamps | No user setting | Fixed vocabulary | None | Graph and message assertions | protocol-bound / safety-bound |

## Handoff

- **Current status:** REVIEWING, then READY for PM integration. The final candidate review is complete, with no blocking finding.
- **What was already done:** Reviewed the whole P8FIX diff `450e2b3..4240626` against the decision-168 invariant. 71 delta tests pass. Three reviewer mutants on release and join-reporting lines were all killed. Probes reproduced F1 (P3) and notes N1 and N3. Hashes match the handoff. My scratch `.tmp/opus-a5-final` was deleted, and no tracked file was changed.
- **What the next agent must do:** The PM integrates `4240626`. Fix F1 either by rewording the O-P3-1 residual (docs, no attempt cost) or by opening a small follow-up task to make the start failure surface as busy or unhealthy. Record N3 (worker-thread SystemExit is lost and the caller is told the work continues) and N1/N2 as residuals next to the inherited `errors[0]` aggregators. Update the shared docs once (whole-session `service_stop_timeout_seconds`, owner-order definition N5) and handle the stale qualification evidence.
- **What must not be repeated:** Same-byte runs of the 71 tests, my R1-R3 mutants, the probes A-C (their results are recorded here), the explore profile and the full suite in the worktree. Do not treat the approved fail-closed start-failure retention as a false-success defect.

VERDICT: READY
