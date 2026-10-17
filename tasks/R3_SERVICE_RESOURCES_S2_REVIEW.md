# R3-SERVICE-RESOURCES S2 review (Sonnet 5.5, fresh reviewer; decisions 112, 130, 384, 415; R-254, R-261)

Verdict: **RETURN** (three P2, all on S2-owned lines; no P0/P1). Read-only: no source change, no Git write, no `.secrets/` access.

Scope: `git diff 9830ade7 2386bcb5` in worktree `r3-svcres-s2` (S2 work `c59db0f0` plus the PM merge). One pass; Windows only (Linux SIGTERM row `not_run`).

## Step 0 (read-only role)

- Unknowns: none blocking. Plan: one pass over `service_drain.py`, `service_signal_front.py`, the eight service wirings, `config.py` (floor, ceilings), profiles, goldens, hash scopes, docs; run the changed tests once; one Hypothesis `explore` hunt; at most 3 mutants; probes under `.tmp/s2-review/`.
- Finish line: findings with proof, siblings, coverage table, verdict.

## Findings (most severe first)

### F1 P2 - an HTTP drain followed by SIGTERM expedites the drain (`reproduced`)

- Class: concurrent triggers / idempotence. `src/image_correction/service_drain.py:198-202`: `request()` sets `_expedited` for any later trigger that is not `"http"`, whatever the first trigger was.
- Input: `POST /v1/drain` (pre-stop hook), then the orchestrator's SIGTERM (kubelet, `docker stop`, systemd). Probe `probe_expedite.py` (controller, deadline 30 s): `http -> sigterm` closes 0.31 s after the second trigger; `http -> http` and `sigterm -> None` keep waiting. Expected: the SIGTERM after an HTTP drain keeps the deadline that started at the HTTP request (decision 415: `/v1/drain` "exits like SIGTERM", the deadline counts from the first request).
- Impact: the one realistic use of `/v1/drain` (hook, then signal) cancels every in-flight job and request at once. Jobs settle by decision 384 (never `passed`), so no wrong pass, but the whole graceful window is lost exactly where it is promised.
- Minimal fix: expedite only when the first trigger was an operator signal (`self._trigger != "http"`); an operator signal after an HTTP first request adopts the signal trigger without expediting. Add the order `http -> sigterm` to the tests; the Hypothesis scenario (`_scenario`) always starts with `sigterm`, so it cannot reach this order. Seed it with a first-trigger draw.

### F2 P2 - cancel and revoke are refused while draining (`reproduced` by the pinning test; no-work routes enumerated)

- Class: admission policy over-broad (refuse by method, not by effect). `service_signal_front.py:441-447` admits only GET/HEAD during `draining`; `correction_jobs_api.py` registers cancel (line 1419) and `automatic-references/revoke` (1455) as POST, so both answer 503 `service_draining`. `tests/unit/test_correction_signals.py:337-338` pins the refusal.
- Observed vs expected: decision 415 refuses "only work-creating requests". Cancel and revoke create no work; they stop or withdraw it.
- Impact: a user who cancels a running job, or revokes a rights authorisation (a safety action), during the drain window (up to the profile deadline, 300 s and more in committed profiles) is refused and the job keeps running, can finish and may deliver. A revoke refused during the window is a wrong-authorisation outcome for that window, so this blocks.
- Sibling routes that create no work and are refused while draining (all POST): correction `candidate-review` and `plan-review` decisions only if they persist a state change without compute (judge case by case, they write a durable decision and are better admitted while `state == draining`); knowledge `POST /imports/validate` (dry run) and `POST /retrieval` (a read-only query; the correction flow itself calls it, so an in-flight job's lookup gets 503 during a knowledge drain); the editor, SAM 3, DINO, OCR and embedding POSTs are all compute and are rightly refused.
- Minimal fix: let the service declare an effect-based allowlist (`DrainHooks.admitted_while_draining(scope) -> bool`) in addition to `reads_admitted`; correction lists cancel and revoke, knowledge lists `/retrieval` and `/imports/validate`. Admit them only in `draining` (not `closing`), as for reads. Change the pin at test_correction_signals.py:337-338 to expect 200/409 and add the refusal test for submit.

### F3 P2 - the load-time drain floor ignores the served end-to-end deadline (`reasoned`, config evidence from `probe_floor.py` over all committed profiles)

- Class: bound derivation. `config.py` `RuntimeSettings.drain_floor()` (about 8885-8915) takes `segmentation.request_deadline_seconds` and `editor.local*.request_deadline_seconds`, but the served request runs for `end_to_end_deadline_seconds` (cold worker start plus inference).
- Evidence: 17 committed profiles pass the floor while the drain deadline is below the end-to-end value: SAM 3 and the managed segmentation profiles 120 s against 300 s (`sam3.example.yaml`, `vlm-*.example.yaml`, `external-*.example.yaml`), `sam3-b3*.example.yaml` 420 s against 600 s, editor SDXL/FLUX.2 profiles 300 s against 480 s, `qwen-image-2-1.example.yaml` 600 s against 780 s.
- Impact: a cold request admitted just before the drain is cancelled (503 `drain_cancelled`, retryable, no data loss) before its own timeout, which is what decision 415's "at least the longest request or job-step timeout" floor is meant to prevent. Remaining risk is bounded to cold-start requests, hence P2 and not P1.
- Minimal fix: use `end_to_end_deadline_seconds` where the service request includes the worker start (or state in the docstring that start-up is excluded and say why); re-pin the profiles that fall below it; extend the refusal test to name the key.

### F4 P3 - `DrainGate` cancel path after a response has started is untested (mutant survived)

- `service_signal_front.py:494`: `if task is None or started or not drain.cancelled_by_drain(task): raise`. Mutant M3 (drop `started`) survives `test_service_drain`, `test_service_signal_front`, `test_correction_signals` (154 passed). Effect of the mutant: a cancelled streaming response would send a second `http.response.start` (ASGI protocol error). Fix: one test that cancels an app that has already sent its start message and asserts `CancelledError` propagates with no second start.

### F5 P3 - the knowledge cancel re-raise is untested (mutant survived; S1 carry-over)

- `knowledge_api.py:593` re-raises after `_drain_task_nonabandoning` (the carry-over defect, `return` instead of `raise`, is fixed in the base). Mutant M2 (`raise` to `return`) survives the S2 files and `test_knowledge_api`, `test_knowledge_close_deadline`, `test_service_admission_accounting` (144 + 65 passed). S2 does not change these lines; add the pin in the next touch. The other two carry-overs are fine: the VLM `return_slot` releases (`active -= 1`) before it reads the worker exception (`vlm_gateway.py:357-361`); the embedding middleware `_stop_owned` waits for the task.

### F6 P3 - docs/test hygiene

- `runs/editor-worker-logs/` residue: written by the existing `tests/unit/test_editor_process.py` (not changed by S2; `FixtureProcess(project_root)` writes `worker-<uuid>.log` under the project root, not `tmp_path`). Running that file once raised the count from 23 to 24; the 17 S2-changed files add none (count 23 before and after). Also `tests/unit/test_linux_process_ownership.py:1600` writes there with an unlink in `finally`. Not an S2 defect; fix is a `project_root` override to `tmp_path` in the fixture.
- `LocalEditorProcess` etc. aside, the `released` docstring in `correction_jobs_api.py` says a job cancelled by the close "keeps its durable non-terminal state, which the next recovery fails closed". Under 384, `_run_candidates` and `settle_automatic_exit` settle a stored-candidate job to `unverified` and `cancelled` is imageless; the docstring should say that recovery now only handles a hard kill.

## PM concerns

1. Cancel and revoke refused while draining: **F2 (P2, blocks)**; siblings listed there.
2. Jobs settled at the deadline: consistent with 384. `_run_candidates` CancelledError handler (about 1747-1781 of `correction_runtime.py`) and `settle_automatic_exit` ("unverified-else-terminal") never yield `passed`; planning-ambiguous goes to `_transition_planning_ambiguous`; `recover_interrupted` is now a hard-kill path. Only the doc wording (F6) is off.
3. CTRL_BREAK: a `signal.signal` SIGBREAK handler through uvicorn, no `SetConsoleCtrlHandler`, platform-neutral names (`drain_trigger_for_signal`, tests skip when the signal is absent). Clean. The Windows child test `test_windows_ctrl_break_drains_a_child_listener` passes; the Linux SIGTERM child test is `not_run` (skipped on win32).
4. Test hygiene: see F6 (writer named; the S2 files are clean).
5. S1 carry-overs: knowledge re-raise (F5, untested but correct), VLM release order (clean), embedding wait (clean).

## Sibling forms probed

- Trigger orders: sigterm-first (second signal expedites, by design), http-first then http (idempotent), http-first then signal (F1), signal then http (no expedite, correct).
- `/v1/drain` auth: unkeyed is 401 in correction/knowledge/SAM3/editor tests (`test_service_drain.py:388` and per-service tests); method and path variants are exact-match (`is_signal_request`), so `GET /v1/drain` and a trailing slash are not signal requests and are refused by the gate or the router, never run as a drain. Not in `public_paths`.
- Retry-After: `_advised` reads both string and object error shapes; `drain_cancelled` and `service_draining` are in `TRANSIENT_503_CODES`; the `/ready` handler sets its own advice. The merge lost no advice.
- Close once: `close_once` caches the close task; the lifespan `close_service` and `_run_composition` `finally` both route through it; a failed close gives exit 4 (`DRAIN_FAILED_EXIT_STATUS`).
- Release proofs: generic counters; SAM 3 and editor add `cleanup_verified` (process-backed only); correction `dispatcher.released and operations.released`; knowledge `active.count == 0`. Mutant M1 (proof ignored) killed by 3 tests.

## Checks run

- 17 changed/new test files once (`test_slot`, worktree cwd, `-n 2`, `--basetemp`, `ANTHROPIC_*` cleared): **1248 passed, 5 skipped, 0 failed** in 197 s (the three known `test_b3_cluster_smoke` worktree failures did not occur with `--rootdir`). Skips: Linux SIGTERM child, two Windows open-file store tests, two POSIX-only b3 tests.
- Hypothesis `--hypothesis-profile=explore` on `test_service_drain.py`: 57 passed, 1 skipped, no counterexample. Gap: the scenario never starts with `http` (F1).
- Mutants (scratch copy; `image_correction.__file__` verified under the scratch tree): M1 `release_proof` ignored: killed (3 failures). M2 knowledge `raise` to `return`: survived (F5). M3 drop `started` in `DrainGate`: survived (F4).
- Probes: `probe_expedite.py` (F1), `probe_floor.py` (F3).
- `not_run`: Linux SIGTERM child test (no Linux host); live GPU drain smoke (out of scope on CPU); VLM lease-wait chain wording in `docs/deployment.md` (read only); full-suite and Ruff/mypy (the author's and the Ubuntu CI's job, decision 111).

## Coverage table

| Dimension | Result |
| --- | --- |
| Drain ordering (stop admitting, finish, cancel at deadline, close once, proof, exit 4) | clean |
| Concurrent triggers | F1 |
| `/v1/drain` authorisation and variants | clean |
| Admission policy | F2 |
| Settlement at deadline (384) | clean (doc wording F6) |
| Retry-After / merge resolution | clean |
| Config: key in all 48 profiles, no source clamp, override and refusal tests | clean for presence; floor value F3 |
| Goldens (9 re-pins) and hash-scope rows (18) | clean (`service_drain.py` in the four manifests; golden tests pass) |
| Lifecycle / cleanup (editor `released`, SAM3, VLM, embedding) | clean |
| Windows signals (SIGBREAK) | clean |
| Tests / mutants | F4, F5 |
| Docs | F6 |
| Secrets | clean (not read) |

## Verdict

**RETURN.** Fix F1, F2 (blocking: wrong-authorisation on revoke), F3 in one attempt; F4-F6 are non-blocking and may ride along.
