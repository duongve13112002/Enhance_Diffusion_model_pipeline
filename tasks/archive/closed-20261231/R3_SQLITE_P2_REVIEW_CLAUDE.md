> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SQLITE-P2 merge review, round 1 (Claude)

Agent review under user delegation: an independent Claude Opus 5.5 reviewer, high-risk, decision 176, single pass (decision 112). The candidate is `b658a46` (parents `59f5541` A3 and `54898a4` SQLite part 1, base `4d3bee1`). The handoff under review is [R3_SQLITE_P2_TASK.md](R3_SQLITE_P2_TASK.md). Scratch reports are under `.tmp/review-sqlmerge-claude/`.

## Verdict: PASS

No P0-P2 finding. Two P3 findings, both reproduced, do not block. The four conflict resolutions and `auto_reference_access.py` keep both sides' invariants.

## Findings

### F1 (P3, reproduced): cancellation waits out the handoff backoff in the owned worker

- **Bug class:** blocking backoff inside an owned worker is not cancellation-interruptible. The root cause is at `src/image_correction/auto_reference_access.py:517-543`. `prepare()` retries H with `time.sleep(delay)` in the worker. On owner cancellation, `_release_in_worker` drains the worker (`while not work.done()`). Busy H (`AutoReferenceHandoffBusyError`) is raised by `_handoff_reservation` before the local `_check_release`, so a revoked worker keeps sleeping and retrying through every remaining attempt. The A3 parent used `await asyncio.sleep(delay)` on the loop, which cancelled immediately.
- **Steps to reproduce:** run `.tmp/review-sqlmerge-claude/probes/test_probe_cancel_latency.py` serially. It uses a real store (`prepared_at`), a labelled fake Gemini SDK, `_handoff_reservation` forced busy, and `handoff_max_attempts=3` with `handoff_retry_backoff_seconds=2.0` (inside the validated bounds of 1-100 attempts and at most 60 s). It cancels the edit task 0.2 s into the first backoff.
- **Observed:** the merge waits **3.781 s** (`out-lat-merged.txt`). The exported A3 parent `59f5541` waits **0.000 s** (`out-lat-a3.txt`). Neither calls the SDK.
- **Expected:** cancellation latency stays bounded by one non-interruptible H attempt, as before the merge.
- **Impact:** fail-closed, with no dispatch. With shipped profiles (3 x 0.05 s) the extra latency is about 0.1 s. With a valid non-default policy, a cancelled Gemini, Qwen or Images automatic-reference call keeps holding its adapter semaphore, route transport slot or `_active_requests` slot. The wait can last up to (attempts - 1) x backoff, capped by the lease or job deadline (lease TTL 300 s in profiles). Nothing is dispatched wrongly, so this is not P2.
- **Minimal fix:** in `prepare()`, before each sleep and each retry, refuse when the worker's own admission is no longer live, for example `admission = current_admission(); if admission is None or not admission.live(): raise AutoReferenceRevokedError(...)`. Alternatively, sleep on a revocation-signalled event. Add the probe as a tracked regression.
- **Sibling sweep:**
  - The sync `release_to_transport` path sleeps on the dispatch thread. This is unchanged A3 behaviour with no async cancellation.
  - Gemini `run_non_abandonable_thread(pre_dispatch_prepare)` blocks for at most `busy_timeout_ms`. This is an accepted SQLite-side design and was not changed by the merge.
  - The Qwen and Images async paths share `_release_in_worker`, so the same latency applies to them.

### F2 (P3, reproduced): the default-path final union guard (Qwen/Images) has no killing tracked test

- **Bug class:** an acceptance criterion with no regression test, so mutation survives. In `src/image_correction/auto_reference_access.py:546-547`, the post-worker `validate_transport_release()` is the only check between worker H and the loop-side `invoke` for every caller that uses `final_admission_in_callback=False` (Qwen async, Images async).
- **Steps to reproduce:** create mutant MC by replacing those two lines with `pass` on a copied `src`. Run its focused selection serially: `test_r3_sqlite_merge.py`, `test_auto_reference_release_gate.py` and `test_auto_reference_consumer_lifetime.py`.
- **Observed:** **102 passed**; the mutant survives (`out-MC.txt`). Reviewer probe `probes/test_probe_default_guard.py` drops the lease locally after the worker's H and before the loop resumes. It passes on the merge (`AutoReferenceRevokedError`, no invoke) and fails on MC because the transport is invoked (`out-guard-merged.txt`, `out-guard-MC.txt`).
- **Expected:** a tracked test kills the removal of the final guard on the default path, as the Gemini path's tests do (author M2).
- **Impact:** the current code is correct, but a regression here would go unnoticed. The guard closes the new worker-to-loop window that the merge introduced.
- **Minimal fix:** add the probe, or an Images or Qwen equivalent, as a tracked test.

## Checks and evidence (Windows CPU, unit/native SQLite/mock_contract)

| Check | Result |
|---|---|
| Parents, merge base and authored paths | `b658a46^1=59f5541`, `^2=54898a4`, base `4d3bee1`. A three-way `git merge-file` of all 22 intersecting paths is byte-identical to `b658a46` for the 18 non-conflict paths. Only the four handoff conflicts differ. Single-side paths equal their parent, except `auto_reference_access.py` and five A3 tests. The merge-only paths are the new test and the task file, so exactly the twelve authored paths. |
| Removed-line audit vs each parent (4 conflicts) | No SQLite-side behaviour dropped: the conflicts only replace `.data` with `explicit_bytes`, adopt the A3 `runtime_settings_identity_payload` digest, and move preparation/validation into the callback. No A3 behaviour dropped: the smoke witness becomes `pre_dispatch_prepare` and the selected driver replaces `sqlite3`. |
| Delta tests, `-n 2`, faulthandler on | **399 passed in 306.30 s, 0 crashes** (`out-delta.txt`). Files: `test_r3_sqlite_merge`, `test_auto_reference_release_gate`, `_consumer_lifetime`, `_a8_fix1`, `_off_golden`, `_reader_inventory`, `test_reviewed_authorizations`, `test_gemini_editor`, `test_gemini_correction_route`, `test_gemini_reference_cancellation`. Origin is asserted to the worktree `src`, with user site disabled and no bytecode writes (`origin-delta.txt`). |
| Off-golden claim | An independent probe (`probes/golden_digests.py`) computed `runtime_config_sha256` of the nine profiles from the exported `54898a4` tree and from the merge. They are **identical** and equal the new pins (`golden-*.json`). |
| Residual `test_correction_runtime.py:1025` | `ValidationError` at line 1025 on the merge, `59f5541` and `54898a4` alike (`out-rt-*.txt`). **Confirmed pre-existing**; test-only. |
| Residual `test_qwen_client.py:1270` | `qwen_client.py` and its test are byte-identical to `59f5541`. `AsyncManagedQwenClientPool.lease` uses `asyncio.to_thread`, and no merged file is on that path. The 100 ms wall-clock assertion competes with 1 ms thread polling. It passes serially (`out-qwen-serial.txt`). **Confirmed timing residual, by reasoning.** |
| Windows access-violation episode | **Explained, with an instrumentation cause.** The author's stack dumps carry the `Timeout (0:00:20)!` header, which identifies `faulthandler.dump_traceback_later(20, repeat=True)`. The crash dumps contain no `Current thread` marker, so the faulting thread had no Python frame (the C watchdog). Reviewer probe `probes/watchdog_stress.py` reproduced it with pure stdlib (no project code, no SQLite) on the canonical CPython 3.12.10: a repeating 5 ms watchdog with thread churn ended with **exit -1073741819 (0xC0000005)** and "Windows fatal exception: access violation" after 21 dumps (`watchdog-report.txt`). The ordinary runs (author's and reviewer's) had zero crashes. This is not a runtime defect. Keep the "do not repeat the timer" rule. |
| Reviewer mutants (copied `src`, origin asserted, focused tests only) | **MA:** `await asyncio.sleep(0)` before `call(blocks)` is killed by `test_gemini_editor.py::test_final_admission_and_dispatch_have_no_loop_gap`. **MB:** removing the cancellation drain is killed by `test_cancel_during_reference_worker_revokes_and_drains` (`assert not task.done()`). **MC:** survived (F2). See `mutants.json`. |
| Secrets/artifacts | The merge diff adds no credential pattern, `.secrets` path, weights, wheels or DB files. `.secrets/` was never opened. |

### Invariant trace (reasoned from source)

- **A3 single gate.** Automatic bytes are produced only by `_Release._resolve` in the worker, and `hand_off` is unchanged: one B reservation per attempt, `require_current` (U), then `_check_release` (L) inside B. Gemini reserves its role and claims its attempt only after H, so a safe retry repeats H, preparation and final admission. The store door (`read_auto_reference_image` with a lease) is unchanged. The final guard rechecks scope, lease, grant, dispatch owner, operation admission and lease/request/monotonic deadlines under L. It reads no database, then rechecks pending cancellation. Decision 176a's boundary after H is unchanged.
- **SQLite part 1.** Route preparation runs off-loop. Single-use token consumption runs inside the synchronous guard, ahead of L, with no lock nesting (`_dispatch_lock` is released before `AUTHORITY_LOCK`). The `validate_dispatch` cancellation and deadline checks before and after consumption are retained. No await separates the guard from `client.aio.interactions.create` (MA proves this). The A3 modules, `gemini_editor`, `reviewed_authorizations` and `gemini_reference_smoke` contain no direct `sqlite3` or `pysqlite3` import. Every implementation inventory that lists the A3 modules also lists `sqlite_driver.py`.

## Coverage

| Dimension | Covered by | Result |
|---|---|---|
| Correctness (4 conflicts, `auto_reference_access`) | Diff vs both parents, removed-line audit, merge-file sweep, delta tests | No defect |
| Edge and failure paths | Refusal mapping (`is_release_refusal` re-raise; destination refusal becomes `gemini_destination_revalidation_failed`), logging-unsafe path, busy retry, cancel during worker | F1 (P3) |
| Concurrency and lifecycle | Drain/clear ordering, `_TRANSPORT_RELEASE` reset, worker admission revoke via `_OperationWaiter`, MB; no leftover processes | F1 (P3) |
| Security, authorization and evidence binding | U/B/L trace, token single use, explicit-plan admission check (`test_explicit_gemini_operation_close...`), golden digests, inventories | No defect; F2 is a test gap |
| Secrets | Diff scan | Clean |
| Configuration audit | Task audit rows checked against `config.py` bounds (`handoff_*` 1-100 attempts, at most 60 s) and profiles (3 attempts, 0.05 s) | No hidden default. Note N2 covers an unlisted behaviour row |
| Tests | Delta run, 3 mutants, 3 probes | F2 |
| Docs | `dependencies-and-environments.md` union, `docs/note/sqlite-driver-part1.md` | Notes N3 |
| Residuals and crash episode | Parent exports, byte comparison, watchdog probe | Confirmed and explained |

## Non-blocking notes

- **N1 (pre-existing, residual).** The `gemini_smoke.py` `_implementation_sha256` inventory lacks `auto_reference_access.py` and `admitted_threads.py`, although every `GeminiEditorAdapter` call goes through them (now including `validate_transport_release` for explicit plans). The same gap is already present at `59f5541`. Suggest adding both to the inventory.
- **N2 (audit wording).** The audit has no row for one behaviour change: the async Images `request_timeout_seconds` window, and the Qwen per-call timeout, now cover off-loop H preparation. The tests had to raise the fixture budget to `WAIT`. A timeout during H returns `openai_images_timeout_ambiguous` without any transport. The PM can add this row and the F1 interruptibility caveat at integration.
- **N3 (docs).** `docs/note/sqlite-driver-part1.md` says "Independent attempt-2 review remains pending", but `54898a4` records the Sonnet PASS. This is SQLite-side text inherited by the mechanical merge. The PM can fix it at integration.
- **N4 (test strength).** `test_gemini_union_gate_after_owned_preparation` asserts `"scheduled"` after `"admit"`, but does not record the SDK call order. The no-gap property is proven by `test_final_admission_and_dispatch_have_no_loop_gap` instead.

## not_run

- **Author's 54-file selection, author mutants, ruff/flake8/mypy.** Not rerun: same bytes, and decision 111 assigns them to the PM at integration.
- **`test_gemini_reference_smoke.py` and `test_sqlite_driver.py` (large).** Not rerun: the smoke resolution is an import union, `explicit_bytes` plus inventory, and is covered by the merge-file and removed-line audit and the author's run. The driver tests have no merge delta.
- **Hypothesis explore profile.** Not run: the merge adds no parser or grammar.
- **Linux, CI, GPU, provider, network and live runs.** Not run: out of scope.
- **Qwen timing residual under 2-worker load.** Not run: only the serial pass was run, and the classification is by reasoning.

## Handoff

- **Current status:** REVIEWING. The Claude round-1 verdict is PASS, with two P3 findings and four notes.
- **What was already done:** all items in the checks table. Scratch was reduced from 157.8 MB (6,842 files) to the 196 KB (40 files) of cited reports/probes in `.tmp/review-sqlmerge-claude/`. No processes are left running, and no tracked file was edited except this review.
- **What the next agent must do:** the PM merges this review with the Sol review and triages F1/F2. The P3 fixes are optional per decision 112. Apply N2/N3 at integration.
- **What must not be repeated:** the faulthandler repeating timer during suites (proven to crash CPython 3.12.10 on Windows without project code); a rerun of the off-golden comparison; or another parent check of the residuals.
