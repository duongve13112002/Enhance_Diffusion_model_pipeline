> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-CORRECT a1: first full review (Claude)

- Reviewer: `opus-review-gencorrect` (QA, Claude Opus 5.5, effort high), 2026-10-10. Single pass (decision 112).
- Diff: `ac07c7cb..ab9b596d` (merge base `1a247c26`). The two `tasks/R3_INT_GENPIPE_FIX*` "deletions" in the diff exist only on INT (`ac07c7cb`), so they are not branch changes; a 3-way merge keeps them.
- Requirements: R-008, R-165, R-233; decision 253; Q-3.

## Verdict: FAIL (one P2: F1)

The false-pass core holds. `_terminal_for_verdict` is the only writer of `completed`. A correction claim counts only when it is echo-bound (source, ledger, bundle id, bundle digest), verified and uncapped. The adapter proves a pass only from the correction job's own `automatic_disposition`, whose delivered digest must be one of that job's stored final images. Neither I nor the property test could break this.

The one blocking defect is the restart mapping on a **graceful** restart. It contradicts decision 253 and the existing `aclose` contract. Everything else is P3 or a residual.

## Findings

| ID | Sev | Location | Input / command | Observed vs expected | Minimal fix | Evidence | Bug class and sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `src/image_correction/generation_pipeline.py:2052-2059` (`_run_correction` swallows the owner's `CancelledError`), `:965-986` (`aclose`), `:1779` (timer path pops `_pending` before `_conclude`) | Probe A: `corrected()` (`not_passed`), `failing_stages`, `StubCorrector(mode="block")`; after `corrector.entered`, `await service.aclose()`. Probe B: manual selection with `correct_when="always"`; `select(…, 0)` as a task; `aclose()` while the corrector blocks. File: `.tmp/rv-claude-report/test_probe_review_claude.py` | **A observed:** `not_completed` / `candidate_not_completed`, correction `interrupted` / `service_closing`. The tracked test `test_a_service_closing_during_correction_keeps_the_generation_result` asserts `COMPLETED` for `always`.<br>**B observed:** `aclose()` returns with the row still `correcting`, the corrector not cancelled (`cancelled 0`, `running 1`). The job later ends `completed` when the handler is cancelled.<br>**Expected:** decision 253 says a restart during correction ends `failed` / `correction_interrupted` and keeps the generation output. A crash does give that (recovery, `generation_jobs.py:681-691`). A graceful stop-and-start, the same operator action, gives the generation terminal instead. `aclose` also says running jobs "end failed: interrupted". | On shutdown (`run.shutdown`), return a `shutdown` marker. `_conclude` then either writes nothing, leaving the row `correcting` as a crash would so recovery maps it, or writes `FAILED` / `correction_interrupted` with the same record as recovery.<br>`aclose` must also cancel every `run.correction_task` in `self._runs`, not only `self._tasks`: the manual-select and deadline-timer paths run `_conclude` outside `_tasks`.<br>Update the test that asserts `COMPLETED`. | reproduced (probes A and B); timer path reasoned (line 1779 pops the wait, and `aclose` cancels only `_tasks` and timers still in `_pending`) | Lifecycle / interrupt-policy divergence. Sweep: (1) auto path, owner cancelled by `aclose`: diverges (A). (2) manual `select()` path: `aclose` does not reach it. In production `operations.close()` cancels it after `shutdown_timeout_seconds` and it then diverges like A (B). (3) deadline-default timer path: not reached by `aclose`; it ends only at loop teardown, nondeterministically. (4) Crash: correct (`correction_interrupted`). (5) Caller cancel: by design (LIFE-01), not a defect. (6) Job deadline: does not reach `_conclude` (per-stage scopes only), no divergence. |
| F2 | P3 | `generation_pipeline.py:1130-1146` (`cancel`) | Probe C: manual path, `cancel()` during a correction started by `select()` | The cancel reply returns `correcting` (stale), because `owner` is `None` on the select path and the reply is read before `_conclude` finalizes. The final state is `completed`. | Wait on the conclude coroutine (track it on `_Run`), not only `_tasks`. | reproduced | Stale reply after async hand-off; same root cause as F1 (2) and (3). |
| F3 | P3 (test gap) | `generation_pipeline.py:2113` | Reviewer mutant R2: `and outcome.state == "completed"` → `and True`; stage file | Survived (39 passed). A corrector that reports `passed=True` with a non-`completed` state would be recorded `corrected`. The adapter never does this, so it is defence in depth only. | Add a stage case: `StubCorrector(state="awaiting_review")` with `echo={"passed": True}` gives `not_corrected` and no completion. | reproduced (mutant survived) | Unpinned conjunct of the pass allowlist. Sweep: `passed`, result-digest format and caps conjuncts are pinned by the property; only `state` is not. |
| F4 | P3 (test gap) | `generation_pipeline.py:1918` | Reviewer mutant R3: `if decision.state is FAILED:` → `if False:` | Survived. No test pins `generation_not_deliverable`, and none pins the `handoff_material_unavailable` or `correction_pass_unverified` reason strings (grep finds 0 hits in `tests/`). With the mutant, a job with `verdict_cap_mismatch` would still run a correction (wasted GPU work). The terminal stays `failed`, so there is no false pass. | Add stage cases for the three reason codes. | reproduced (mutant survived; grep) | Untested refusal paths. |
| F5 | P3 | `generation_correction.py:346` | Read | `delivered.get("candidate_sha256") or delivered.get("result_sha256")`: in `automatic_review.py:396-398`, `result_sha256` is the FINAL_REPORT digest, not an image digest. The `finals` membership check refuses it, so this fails closed, but the fallback is semantically wrong. | Use `candidate_sha256` only. | reasoned (`automatic_review.py:443-449, 561-563`) | Field-meaning confusion. Sweep: `candidate_sha256` is the composite final when one exists (`_delivered_hash`), else the raw candidate. Correct. |
| F6 | P3 | `generation_correction.py:359-365` | Read | `_cap_reasons` is best effort: an unreadable planning-evidence record is skipped and can give `()`. This is not a false pass, because the correction gate itself turns caps into `NEEDS_REVIEW` (`correction_gate.py:371-385`, `:535`), so no automatic pass disposition exists with caps. Still, it is a fail-open read in a pass path. | Treat an unreadable evidence record as capped (return a sentinel cap). | reasoned | Fail-open read. Sweep: `_verified_pass` reads fail closed (returns `None`). |
| F7 | P3 | `correction_jobs_api.py:377, 610-623` | Read | `_priors` is popped only in `_plan_then_authorize`. If the planning factory raises, or the start never runs, the prior (ledger plus blob bytes) stays in memory until the process exits. | Pop in the `except` branch of `_start_planning_locked`, and on close. | reasoned | Resource leak on failure path. |
| F8 | P3 (residual) | `correction_jobs_api.py:496-525` | Restart while the correction job is `candidate_queued` or resting for automatic settle | The generation job ends `failed` / `correction_interrupted`, but the correction job resumes candidates and finishes orphaned. That is GPU work nobody reads; its outputs land under the failed job's directory. | Record as a GEN-RESUME input, or cancel reserved-namespace jobs at recovery when their generation job is terminal. | reasoned | Orphaned child work after a parent terminal. |
| F9 | P3 (docs) | `configs/README.md:370`; `generation_jobs.py:96-97`; `generation_pipeline.py:966`; `tasks/R3_GEN_CORRECT_TASK.md:94` | Read | (a) README: "The correction output nests in `<store.artifact_root>/<job id>/correction`". Only `output_dir` writes (VLM raw replies under `…/correction/vlm`) nest there. The corrected images live in the correction job store (`correction_jobs.py` never reads `output_dir`). Also, "A restart … ends the job `failed`" holds only for a crash (F1).<br>(b) The `TERMINAL_STATES` comment says the job "always ends in the generation verdict's own terminal state", which is turn-1 wording, now false.<br>(c) The `aclose` docstring conflicts with F1.<br>(d) The task file PLAT-01 row still describes the turn-1 sibling path `runs/gen/jobs-correction`. | Fix the wording at integration. | reasoned | Stale docs after a turn-2 behaviour change. |

## Coverage

| Dimension | Result |
|---|---|
| No false pass: capped / unverifiable / foreign job / digest mismatch / stale disposition / `completed` without own disposition / other candidate / unstored image | Held. `_correction_pass_is_bound` and `_correction_record` (echo of 4 digests). Adapter `_verified_pass`: schema, job id, automatic mode, gate, outcome, terminal, zero mandatory violated/unverifiable/preservation-failed, digest in this job's `COMPOSITE`/`RAW` artifacts; uses the latest disposition (`ORDER BY created_at`). Reviewer mutant R1 (job-id check off) KILLED. Notes F3, F5, F6. |
| Single terminal writer | Held: one `_finalize` per `_conclude`; `_correct` never raises; a `_finalize` failure goes to `_finalize_incident` from `correcting` (legal). |
| Reuse without re-retrieval or re-planning | Held: gate prior branch skips `planner.plan`; `_use_frozen` never calls `_retrieve`; same ledger object; bundle re-parsed and re-bound (id, digest, request, job, ledger); the restart of a reserved job fails closed (`correction_jobs_api.py:606-609`, then `record_background_failure`). |
| Source bytes = selected candidate | Held: re-hash in `_correct` and the adapter `_build`; readback from the stored `SOURCE_IMAGE` artifact. |
| Expired bundle | Held: `frozen_bundle_expired` gives cap `bundle_expired`; naive clock fails closed; exclusive boundary. |
| Dual output | Held: `job_document.generation` view keeps `generation_passed`; the recovery and `correcting` rows keep the result. |
| Lease release | Held on every corrector path (`finally` plus `shield(release)`); the adapter cancels running correction jobs. F1 sweep (2) and (3): no release during `aclose` on the manual and timer paths until those tasks end. |
| Restart mapping | Crash: correct. Graceful: **F1**. |
| `correct_when` both modes | Held (stage `pol01` and `pol02` tests; F4 gap for the FAILED skip). |
| Artifact nesting / containment / purge | Load-time lexical check (`config.py` `generation_correction_output_root`); the actual writes resolve through `ProjectPaths.resolve(approved_directories={"runs"})` (`audit_service.py:640`, `claude_audit.py:255`); the generation purge unlinks recorded files only (`generation_jobs.py:930-958`). Docs F9a. |
| Store triggers | Held: drop and recreate the allowlist inside `BEGIN IMMEDIATE`; terminal-immutable set unchanged; `legal_transition` allows only `verifying`/`awaiting_selection` → `correcting`. Note: a downgraded build cannot load a `correcting` row (schema version unchanged); residual. |
| Evidence scopes | `test_evidence_hash_scopes.py` unchanged (not in the diff) and passes; the new imports in scoped modules are already-scoped modules; the adapter is imported lazily from `generation_entry`. |
| Configuration audit / literal classes | Rows complete and classified; every field must be declared; an absent block stays off and is excluded from the dump; refusal tests present. No new defect. `provider_profile_id` has no cross-check, which predates this task. |
| Hypothesis property | Read: 600 examples, independent oracle, one break per side; inherits the derandomized `ci` profile. Sound. |
| Mutants | Author: 23/23 killed (not replayed, decision 110). Reviewer: R1 killed; R2 and R3 survived (F3, F4). |
| Security / secrets | Nothing new: no secret paths; log lines carry types only. |
| Docs truthfulness | F9. |

## Checks run

| Check | Result |
|---|---|
| Delta tests (slot limiter, `-n 2`): the 6 new files, the scope test, `test_generation_run`, the golden, `test_json_depth` | **413 passed** |
| Probes A, B, C (copied allowlist tree) | 3 ran; F1 and F2 reproduced |
| Mutants R1, R2, R3 (copied tree, focused file, `-x`) | R1 killed; R2 and R3 survived |
| `ruff format --check` / `ruff check` / `mypy` | not_run: the author ran them on the same bytes (decision 111); no concrete suspicion |
| Full suite, GPU/live, Windows+Ubuntu CI | not_run (out of reviewer scope; CI is canonical) |

Scratch removed. Kept: `.tmp/rv-claude-report/test_probe_review_claude.py` (the probe source cited above).

## Delta re-review (a2)

- Reviewer: `opus-review-gencorrect` (Claude Opus 5.5, high), 2026-10-10. Delta only: `git diff 4b9151eb..2ca81162`, read against the "Attempt 2" section of `tasks/R3_GEN_CORRECT_TASK.md`.

### Verdict: FAIL (one P2: D1, a sibling of F1 that the a2 sweep missed)

Most of the delta is correct.
- A graceful stop now maps to `failed` / `correction_interrupted` on every start path while the correction task exists.
- `aclose` cancels correction tasks, waits for conclusions, drains the corrector, then the stages.
- The terminal is still written once.
- My P3 items are fixed.

One window remains in the class F1 belongs to (a conclusion not fully owned by `cancel`/`aclose`): a cancel or stop that lands while the `correcting` row is being written, after the new pre-stage checks and before `run.correction_task` exists.

### Findings

| ID | Sev | Location | Input / command | Observed vs expected | Minimal fix | Evidence | Bug class and sibling sweep |
|---|---|---|---|---|---|---|---|
| D1 | P2 | `generation_pipeline.py:2070` (pre-stage `run.cancel` check), `:2073` (`await self._advance(…CORRECTING…)`), `:2143` (`_run_correction` re-checks `run.shutdown` only), `:1196-1201` (`cancel` cancels the owner task when `correction_task` is still `None`), `:1022` (`aclose` cancels owner tasks even mid-conclusion) | Probe `.tmp/rv-claude-report/test_probe_review_claude_a2.py`: wraps `service._advance` so that the `CORRECTING` write parks on an event (this widens the real window, the DB write's await); `correct_when="always"`; `StubCorrector(mode="sleep")`; `cancel()` or `aclose()` during the park, then release | **Manual select, cancel:** `cancel_requested=True`, but the correction still runs (1 call, 0 cancelled). The job ends **`completed` / `all_automated_checks_passed`**, correction `corrected` (deliverable = correction), and the cancel reply waited for the whole correction. Expected (LIFE-01): the correction is stopped and the generation delivered beside a cancelled correction.<br>**Automatic, cancel:** the owner task is cancelled mid-conclusion. The job ends `cancelled` / `cancelled_by_caller`, and the terminal record still says correction `status: "running"`. Expected: the generation terminal with correction `cancelled`.<br>**Automatic, `aclose`:** `failed` / **`interrupted`** with correction `status: "running"`. Expected (decision 253): `failed` / `correction_interrupted`.<br>**Manual, `aclose`:** correct (`failed` / `correction_interrupted`, 0 calls). | (1) In `_run_correction`, change `if run.shutdown: task.cancel()` to `if run.shutdown or run.cancel.is_set(): task.cancel()`; the `task.cancelled()` branch already maps a non-shutdown cancel to `cancelled_by_caller`.<br>(2) In `cancel()` and `aclose()`, a job registered in `_concluding` must never have its owner task cancelled: set `run.cancel` / `run.shutdown`, cancel `run.correction_task` if present, and wait for the concluding event. The conclusion then writes the single terminal itself.<br>(3) Add the two probe cases (cancel and stop during the `CORRECTING` write, on all three paths) to `test_generation_correction_lifecycle.py`. | reproduced (4 probe runs: manual and automatic × cancel and `aclose`; the outputs are quoted above) | Lifecycle ownership: a flag checked before an await is not re-checked after it, and the owner task is cancelled at an arbitrary await inside the single-writer conclusion.<br>Sweep: shutdown is re-checked after the await (`:2143`), but cancel is not. The owner-task cancel on the automatic path can land at any `_conclude_job` await (bundle read, `get_job`, `_advance`, `_finalize`). Before `correcting` is written it gives the pre-existing incident mapping, which is fine. After it, it gives a terminal whose record says `running` and, for `aclose`, the wrong reason code. The timer path behaves like manual select (no owner task). Restored waits skip correction, so they are unaffected. |

### Delta coverage

| Item | Result |
|---|---|
| F1 / FIND-01..03, shutdown on auto, manual and timer, task already started | Fixed: `aclose` cancels every `run.correction_task`, `_run_correction` maps cancel-on-shutdown to `interrupted`, and `_conclude_job` overrides to `failed` / `correction_interrupted`. Lifecycle matrix (33 cases) passes. D1 is the remaining pre-task window. |
| Cancel on every path | Fixed after the task exists, and the reply is now terminal. D1 covers the window before the task exists. |
| Crash mapping and link | Fixed: recovery merges the previous correction record (keeps `correction_job_id`); `start()` abandons orphan child jobs, best effort, logs the error type only, does not block startup. |
| `aclose` order; nothing running after it returns | Holds once the task exists: cancel tasks and correction tasks → gather owners → wait for conclusions → `corrector.aclose()` (drains `_actors` via `_stop`, bounded by `wait_job_idle`) → `stages.aclose()`. The lifespan closes the generation service before the correction dispatcher. |
| Single terminal writer; never the generation terminal after an interrupted correction | Holds for tasks that started. D1 automatic `aclose` gives `failed`/`interrupted`: the state is right, the reason is wrong. |
| `_concluding` registry races | Registration is synchronous at coroutine entry (no gap after the `_pending.pop` in `select` or the timer). The identity check on removal is correct. `aclose` snapshots the events after gathering owners. A `select` that arrives after that snapshot is not awaited, but it sees `run.shutdown` and writes `correction_interrupted` without calling the corrector. In production `operations.close()` runs first, so this is a note only. D1 is the real race. |
| P3 items: mutant pins, digest fallback, unreadable cap, planning-factory release, orphan abandonment, docs | All fixed. `candidate_sha256` only, with precise `unverified_reason`. Unreadable cap record → `cap_record_unreadable` (fail closed, catches `Exception`). Prior popped on any start failure and cleared on close. README, `TERMINAL_STATES` comment, `aclose` docstring and PLAT-01 row are now accurate. |
| Configuration audit | No setting added. The new literals are classified (`_CAP_RECORD_UNREADABLE` safety-bound; reason and cause codes protocol-bound). Agreed. |

### Checks

| Check | Result |
|---|---|
| Delta tests (slot limiter, `-n 2`): `test_generation_correction_lifecycle.py`, `_stage`, `_adapter`, `test_correction_in_process_submit.py` | **130 passed** |
| D1 probes (copied allowlist tree) | 4 runs, outputs quoted in D1. Cleanup note: the scratch tree was removed before the probe file was archived, so the kept `.tmp/rv-claude-report/test_probe_review_claude_a2.py` is a reconstruction (same logic, setup factored into `_setup`) and was **not re-run in that form** |
| Reviewer mutants | not_run: the author's 14 mutants cover the changed lines, and the probes found the gap directly |
| ruff / mypy / full suite | not_run (decision 111; CI is canonical) |
