> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 GEN-PIPELINE attempt 2: delta review (Claude)

- **Reviewer:** Claude Code, Opus 5.5 (`claude-opus-5-5`), effort medium, QA role. I did not write this code. Gemini reviews the same delta in parallel.
- **Scope:** `git diff a18373b 1e26ca9` (24 files). I read the attempt 2 section of `tasks/R3_GEN_PIPELINE_TASK.md`, the first review (F1-F9), decisions 245 and 247, and every changed source hunk.
- **Verdict: FAIL.** F1-F5 are fixed as classes. The pass invariant holds: only `_terminal_for_verdict` (`generation_pipeline.py:414`) names `COMPLETED`; `:1797` is a read-only result set; a pass is demoted on any fallback write. One new P2 blocks (A2-1, reproduced): the restored-wait selection path, which this attempt added, can lose a job on a transient read error. This is the F2/F3 class "a job is never stranded or lost". Three P3 test gaps come from surviving mutants.

## Findings

### A2-1 (P2, reproduced): a manual choice on a restored wait loses the job if the candidate read raises anything other than `GenerationJobStoreError`

- **Where:**
  - `generation_pipeline.py:1634`: `_select_restored` pops the wait and cancels its timer before any I/O.
  - `:1664-1670`: `_conclude_restored` catches only `GenerationJobStoreError` around `store.read_artifact`.
  - `generation_jobs.py:884-904`: `read_artifact` lets `sqlite3.OperationalError` (for example `database is locked` after `busy_timeout`) through unwrapped, and also `PermissionError` and other `OSError`s from `path.open` (on Windows, a sharing violation from a scanner or indexer).
- **Steps:** scratch probe `test_review_a2_probes.py`, run on a copied allowlist tree through the slot limiter. It uses the attempt-2 helpers `waiting_job` and `restarted`, calls `start()`, makes the first `store.read_artifact` call raise, then calls `select(ACTOR, job, 1)` twice.
- **Observed:**
  ```
  PROBE OperationalError first= RAISED OperationalError second= RAISED GenerationPipelineError job_not_awaiting_selection db_state= awaiting_selection restored= [] stranded= [] count_open= 1
  PROBE PermissionError first= RAISED PermissionError second= RAISED GenerationPipelineError job_not_awaiting_selection db_state= awaiting_selection restored= [] stranded= [] count_open= 1
  ```
  - The first select returns a 500.
  - The retry gets 409 `job_not_awaiting_selection`.
  - The timer was cancelled, so the selection deadline never ends the job.
  - `cancel` cannot end it either: with no restored wait, pending entry or run, it only sets `cancel_requested` (`generation_pipeline.py:905-927`, `generation_jobs.py:605-617`).
  - The job stays `awaiting_selection` until the next process start. It counts in `count_open`, so it holds an admission slot, and it is not in `_stranded`, so nothing reaps it.
- **Expected:** a transient read error either leaves the wait armed, so the caller can retry and the deadline still applies, or ends the job terminally as a non-pass. This is what `_restored_timer` already does (`except Exception` leads to `failed internal_error`).
- **Why it matters:** decision 247 keeps restored waits alive. One transient lock turns a restored wait into a job that is neither selectable, cancellable nor terminal, and it consumes queue capacity. Repeats can fill the queue (429 for every actor). It is not a false pass.
- **Minimal fix:** in `_select_restored`, read and verify the candidate before popping the wait. On a non-`GenerationJobStoreError` exception, keep the wait and its timer and raise a retryable error (503). Alternatively, make `_conclude_restored` catch `Exception` and finalize `failed` (the timer path's rule). Add a test that pins both exception types.
- **Class:** an in-memory owner is removed before a fallible I/O step (lifecycle and liveness). **Sibling sweep:**
  - Normal `select` → `_conclude`: no I/O before `_finalize`, which never raises. Safe.
  - Both timers catch `Exception`. Safe.
  - `cancel` on a restored wait: the pop is followed only by `_finalize`. Safe.
  - `_restore_wait`: a config or state refusal goes through `_finalize`. Safe.
  - `_reap_stranded`: swallows. Safe.
  - `start()`: a raising `waiting_selection_jobs` aborts start, which is loud, not silent.

## P3 and notes (non-blocking)

- **A2-2 (P3, mutant MC survived): the demoted-pass record is not pinned.**
  - Mutant: replace `if fallback_state is state and isinstance(result, Mapping)` (`generation_pipeline.py:1729`) with `if isinstance(result, Mapping)`. A demoted pass then stores `result.passed: true` under `failed persist_failed`.
  - The current code is correct. `test_a_pass_that_cannot_be_persisted_is_demoted_never_kept_as_a_pass` (`test_generation_pipeline_attempt2.py:378`) checks only that `pass_proof` is absent.
  - Fix: also assert that `job.record.get("result", {}).get("passed")` is not `True`.
- **A2-3 (P3, mutant MA survived): the retrieval stop flag is not pinned.**
  - Mutant: remove `stop.set()` (`:1083`). The focused tests still pass, only slower (32 s vs 22 s): `SlowClient` runs its full 10 s instead of being stopped.
  - The "a stage overrun never reads as a job cancel" half is pinned by the text-only generation that follows.
  - Fix: assert that the overrun test finishes well inside the client's own bound, or that the client saw `cancelled()`.
- **A2-4 (P3, mutant MB survived): `failed_seeds` after a generation overrun.**
  - Mutant: remove the `if seed not in stored` filter (`:1464`); it survives because no test overruns a partly stored multi-seed call.
  - Seeds of calls that never started are not listed in `failed_seeds` either. `requested` vs `produced` still shows the gap, and `n_incomplete` is set correctly.
  - This affects evidence accuracy only.
- **Notes:**
  - `_stage` docstring: "if both fire at once the job deadline wins". This holds for a simultaneous expiry (both scopes' cancels unwind to the outer `TimeoutError`, pinned by the test). If the job deadline fires while `_blocking` waits for the stopped retrieval thread after an inner overrun, `asyncio.wait` is cancelled and the thread is no longer awaited. It still stops on its flag. Not a defect.
  - `waiting_selection_jobs` is bounded by `max_recovery_jobs` (1000 in profiles, far above the admission capacity). No validator ties it to `max_concurrent_jobs + max_queue_jobs`, so waits beyond the bound would stay unrestored until a later start.
  - PM decision 7 (`fail` keeps `timed_out` for a running job past its deadline): decision 247 says an interrupted running stage "fails". `timed_out` is a terminal non-pass, so I raise it only for PM confirmation.

## Finding-by-finding check of the first review

| First-review item | Fixed as a class? | Evidence |
|---|---|---|
| F1 stage overrun vs job deadline | yes | Two scopes (`_stage`/`_within_stage`). The outer scope covers the heavy-slot wait, and the inner starts after the slot is acquired (`test_a_stage_budget_starts_when_the_stage_runs…`). Each of the five stages has its own rule. A client `TimeoutError` becomes an overrun. The per-call stop flag replaces `run.cancel` (only call site: retrieval, `:1314`). |
| F2 bounded fields; fallback never keeps a pass; stranded never blocks | yes, with sibling A2-1 | `max_prompt_characters` 413 before a job exists. The record keeps digests only. Three-step terminal write; `pass_proof` forces `failed persist_failed`; the store guard (`generation_jobs.py:578`) also refuses `completed` without proof. Stranded jobs are excluded from the count and reaped on submit and get. Recovery uses `replace_record` and skips unwritable rows without looping. API receipts degrade the record. |
| F3 interruption policy, restored waits | yes, with A2-1 | The key exists in all five profiles; `resume` is refused at config and store. Under `fail`, running jobs end `failed interrupted` and waits are restored (decision 247). Re-hash is checked against the ranked digest; a config change and an unreadable state each end `needs_review`; a restored wait never reaches `completed`. A transient-error path was missing (A2-1). |
| F4 Claude verification escalation | refused at load (allowed by decision 247 for this attempt) | `RuntimeSettings._validate_generation_pipeline_enabled` refuses with a precise, searchable code. `ClaudeEscalationSettings.allows` requires `enabled` and the role switch, so it is never silent. Wiring remains R-243. |
| F5 bundle v3 | yes | The version is checked before schema validation. `AutoReferenceClientError` is a `RuntimeError`, so the `ValueError` handler does not turn it into `bundle_invalid`. `contract_version` is a top-level field of the flat `AutoReferenceBundle`. Correction and generation share the client parser. |
| P3 F6-F9 | yes | 404 kept and commented; CL-16, ID-12 and PP-07 pinned; M10 and M11 killers added; retention floor is 1. |

## Checks run

| Check | Result |
|---|---|
| Import origin | `image_correction` from the scratch-tree `src`; `no_user_site=1` |
| Delta tests (jobs, jobs_api, pipeline, failures, attempt2, config, runtime, wiring, properties, auto_reference_client, off_golden), slot limiter, `-n 2`, `--hypothesis-profile=explore` | `462 passed in 59.00s` |
| Probe A2-1 (2 cases) | reproduced (output above) |
| Mutants MA, MB, MC (copied tree, focused `attempt2` + `failures`, `-n 2`) | all 3 survived (`81 passed` each), recorded as A2-2 to A2-4 |
| ruff, mypy | not_run: no concrete suspicion (decision 111) |

## not_run

- Full suite, CI, and live, GPU or network runs (policy).
- `test_auto_reference_authority` and `test_auto_reference_use_guard` (known hang).
- The wider config group and `test_generation_run`, `test_correction_production`, `test_generation_registry`: not in the changed lines I probed. The author ran them, and decision 111 says not to repeat them.

## Coverage table

| Dimension | Result |
|---|---|
| Pass invariant (single `completed` writer, store proof guard, demotion on fallback) | holds; properties pass under `explore`; A2-2 is a test gap only |
| Deadlines (job vs stage, heavy-slot wait, client timeout, stop flag) | fixed; A2-3 test gap |
| Durable records (bounds, fallback, stranded, recovery paging) | fixed; A2-1 sibling |
| Restart policy (decisions 245 and 247), restored waits | implemented; A2-1 |
| Evidence binding (ranked digest re-hash, bundle v3, `escalation_job_id`) | holds; A2-4 accuracy note |
| Configuration audit (new keys in all profiles, refusals, golden re-pins) | holds; golden test passes |
| Security and secrets | no secret read; prompt text no longer stored; no finding |
| Lifecycle and cleanup (`aclose` leaves waits, timers cancelled, release in `finally`) | holds apart from A2-1 |
| Docs | `configs/README.md` and the task file match the code; the other docs follow at acceptance (decision 113) |

## Handoff

- **Current status:** review written, verdict FAIL on A2-1 (P2). Not staged or committed. Scratch tree removed.
- **What was already done:** delta tests under `explore`, probe A2-1, mutants MA-MC.
- **What the next agent must do:** fix A2-1 as a class: no in-memory owner is dropped before fallible I/O, and add a pinning test for both exception types. Optionally add the A2-2 and A2-3 assertions. The PM confirms decision 7.
- **What must not be repeated:** the 462-test delta run and the three mutants on these bytes.
