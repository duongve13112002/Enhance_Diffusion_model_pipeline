> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 8: independent review (Claude Opus 5.5, second reviewer, decision 176c)

Agent review under user delegation, not human review. Scope: commit `61d3f4e`, delta `76a7a2c..61d3f4e` in worktree `r3-a3` (branch `r3-a3-20261007`), against the attempt-8 brief (invariants 1-10, D1-D8, acceptance list), the Sol and Gemini design reviews, the Fable advisory and the Astra research. I did not coordinate with the parallel Sol reviewer.

## Verdict: FAIL (one P2, pre-existing in base, in the D3 outcome class)

The B-bracket core holds in everything I could exercise on Windows. I found no P0 or P1. Both of the following hold, and none of my probes or my wider randomized two-process state machine broke them:
- lock order U -> B -> L, with no SQL, I/O or other lock under L;
- process-local and durable revocation linearized at H.

The one blocking item is **A8R-F1 (P2)**. A revocation that commits nothing gets the same API code as a committed one whose drain is still incomplete. The code predates attempt 8 (present at `71feac4`). It is a sibling of exactly the distinction D3 and the Sol design review asked for ("retention/owner revoke ... assert exact distinct outcomes"), and the attempt fixed only the BUSY instance. If the PM triages A8R-F1 as an out-of-scope residual or a separate task, I have no other blocking finding.

## Findings

| ID | Sev | Class | File:line | Steps | Observed vs expected | Evidence | Minimal fix |
|---|---|---|---|---|---|---|---|
| A8R-F1 | P2 | Outcome classification: a pre-D failure reported with the post-D code (sibling of D3) | `src/image_correction/correction_jobs_api.py:1014-1017` (mapping), `:1027-1034` (pre-D conflicts are `CorrectionJobStoreError` subclasses, `correction_jobs.py:81-87`); `correction_jobs.py:1938-1941`, `:2045-2057` (only BUSY is classified as not committed) | Probe `test_precommit_api_failure_shares_the_post_d_incomplete_code[stale-etag, missing-job]`. Use the in-memory ASGI app with a real store and prepared automatic use, built the same way as `test_auto_reference_use_guard.py::test_http_revocation_is_409_while_a_consumer_is_active`. POST `/v1/correction/jobs/{job}/automatic-references/revoke` with `expected_etag="0"*64` (stale) or an unknown job. | **Observed:** `409 {"error":"auto_reference_revocation_incomplete"}`, `auto_reference_purge_state == "none"`, and `prepared.use.require_current()` still succeeds, so automatic use stays authorized. **Expected:** a code distinct from post-D. The use-guard suite defines that code as "D committed, reads refused, drain pending", and the recovery sweep only finishes jobs that have a started marker. **Wrong outcome:** an owner who follows that meaning stops retrying, believing the rights are revoked. No marker exists, so no sweep ever revokes them and automatic bytes keep going to providers. Same class: `CorrectionJobLimitError` (capacity) and an unreadable-marker error raised by `_auto_reference_purge_reasons` before D. | reproduced (Windows, CPU) | Map `CorrectionJobConflictError` (stale ETag, missing job) to a distinct 409 or 404 code before the store-error branch. In `purge_auto_reference_images`, raise `AutoReferencePurgeNotCommittedError` for any failure before the started marker is durable. On a marker-write exception, re-read the purge state: `none` means not committed; unreadable means a distinct unknown code, never "incomplete". Add tracked API tests for stale ETag, missing job, the capacity limit and a malformed marker before D. |
| A8R-F2 | P3 | Refusal classification: a B-reservation failure escapes as a non-refusal | `correction_jobs.py:2648`, `:2676-2682` | Probe `test_reservation_open_failure_escapes_as_non_refusal`: make only `_connection(nonblocking=True)` raise `CorrectionJobStoreError`, then dispatch `release_to_transport`. Real triggers on that private connection include identity, generation or instance validation failures in `_validate_open_database`, and a WAL-recovery BUSY on its validation SELECT at timeout 0, which is wrapped as `CorrectionJobStoreError`. | **Observed:** a `CorrectionJobStoreError` escapes, `is_release_refusal()` is False, and nothing is sent. Consumers then map it as a provider failure: Images `_transport_failure` (`openai_images_editor.py:1548-1551`), Gemini `gemini_request_failed` with the ledger attempt settled "failed" (`gemini_editor.py:457-466`). **Expected:** a typed release refusal, as for every other pre-H failure. The outcome is fail-closed (no bytes sent) but misreported. | reproduced (with an injected failure; real trigger reasoned) | In `_handoff_reservation`, convert every non-interrupt failure before H, including `CorrectionJobStoreError` from the private connection, to `AutoReferenceRevokedError`. |
| A8R-F3 | P3 | Outcome classification, conservative direction | `correction_jobs.py:1941` then `:1975` (the second, idempotent D under U) | Reasoned path. The public purge commits D at `:1941` and acquires U. `_purge_auto_reference_images_locked` calls `_mark_auto_reference_purge` again at `:1975`. If another writer holds the write lock longer than `busy_timeout_ms`, that idempotent re-insert raises BUSY, which becomes `AutoReferencePurgeNotCommittedError`. | **Observed:** "not committed" although D is durable. **Expected:** revoked, drain incomplete. The wrong outcome is conservative (the caller retries), but it breaks D3's exact mapping. | reasoned | Skip the second marker when `started` already contains the reason, or classify BUSY under U as `AutoReferencePurgeError`. |

## Invariant and acceptance table

| Item | Status | Evidence (file:line, test) |
|---|---|---|
| Inv 1: H only inside B then L; B rolled back before transport; L is a leaf; allowed nesting only | Met | `auto_reference_access.py:375-384`; `correction_jobs.py:2635-2682`. Sweep of every `AUTHORITY_LOCK` site (`admitted_threads.py:62,80,85,117,131,135,141`, `auto_reference_access.py:234,336,377`, `correction_jobs.py:1662,1667,2657,3473,3479`): none runs SQL, I/O or another lock. Purge path: D (B), then U nonblocking; no B -> U. `storage::test_local_revocation_can_run_while_b_is_paused_in_store_io` passed. |
| Inv 2: durable predicates on connections opened after B and closed before it ends; no validator writes | Met | `require_current()` inside B (`auto_reference_access.py:376`). `storage::test_every_validator_connection_is_fresh_read_only_and_closed` with authorizer and cached-reader controls. My mutant MR1 (validation moved before B) was killed by that oracle. |
| Inv 3: local allowlist rechecked after the clock and after the datetime comparison | Met | `auto_reference_access.py:184-219`; `a8::test_reentrant_clock_rechecks_every_local_conjunct` (8 cases) passed. |
| Inv 4: file predicates (immutable rows, hash checks, deletion after D under U, unreadable marker fails closed) | Met (pre-existing mechanisms) | `correction_jobs.py:1711-1733`, `:1942-2043`; the Sol design review's file table re-verified by reading. |
| Inv 5: irreversible OPEN -> CLOSING; every consumer close calls `begin_close()` before drain | Met; partially tested | `admitted_threads.py:114-145`; closes at `openai_images_editor.py:926,1467`, `qwen_client.py:604,941`, `visual_composition.py:378`. REG five registration schedules passed. "Concurrent close" is not separately pinned (non-blocking). |
| Inv 6: terminal classification reads the backing task or future | Met | `admitted_threads.py:185-262,301-366`; A8 copy-lag matrix, pending-at-expiry and REG timers passed. |
| Inv 7: marker commit uses SQLite exclusion only, one idempotent method, no L; U tried once | Met in code; **not pinned by tests** | `correction_jobs.py:1941,1975,2045-2057`. My mutant MR2 (re-wrap D in `AUTHORITY_LOCK`) **survived** 96 focused tests (note N2). |
| Inv 8: one invocation owner, one H per release | Met | `auto_reference_access.py:373-383`; `storage::test_one_handoff_owner_cannot_reuse_the_release`. |
| Inv 9: originating-process binding | Met in code; Linux fork test `not_run` | PID on lease, scope, grant, admission, group and store (`correction_jobs.py:68,479,1560,2645`; `auto_reference_access.py:153-154,166,174`; `admitted_threads.py:54-76,110-119`; `reviewed_authorizations.py:310,722`). U unlock is guarded by PID (`correction_jobs.py:1810`). `a8::test_linux_fork_*` is skipped on Windows. |
| Inv 10: capacity permits may span H; never acquired under L | Met | `gemini_editor.py:357,398`; no semaphore use under L. |
| D3 distinct outcomes | Partially met | BUSY: `handoff_busy`, `not_committed` and `revoked_drain_incomplete` are distinct (peer matrix passed). Non-BUSY pre-D cases share the post-D code (A8R-F1), a post-D BUSY on the re-mark reports not committed (A8R-F3), and a B-open failure is not typed as a refusal (A8R-F2). |
| D5 schema 7 -> 8 | Met | Both gates (`correction_jobs.py:3041-3054`, `:3330-3357`); per-open check `:2745`; `storage::test_schema7_migration_*` and the future/corrupt tests passed. The "old binary" check is simulated in the tracked test; the implementer's real-binary script is untracked. |
| D6 clock recheck, D7 backing terminal | Met | As inv 3 and inv 6. |
| D8 B-hold measurement | Met (reported) | Task file D8 section; I did not re-measure. |
| Two-process D/H in both orders; crash releases B; committed D survives restart | Met | `a8::test_real_peer_*`, `test_d_before_h_*`, `test_crash_releases_*` passed. Wider randomized real driver (25 examples x 10 steps, plus a generic-write rule) passed. |
| Explicit and off behaviour matches `aeadc07` | Not re-verified (reused implementer evidence) | `not_run` by me per decision 111. |

## Sibling sweep

- **Lock order (U/B/L/consumer locks, `CommitHighWater` mutex):** every L site checked (list above). `_handoff_busy_count` takes L only after a failed BEGIN, with no transaction. `dispatch` owner bookkeeping under L holds no SQL. Consumer mutexes are taken after `begin_close` or released before registration (Images sync and async, visual, Qwen). The `CommitHighWater` mutex never spans an SQLite wait. No cycle found.
- **Close vs registration:** `operation()` refuses after closing under L. Children from `submit_ephemeral_cpu_work` and `admit_task` inherit through the ancestor walk. Nested Qwen-in-visual admissions are refused through the visual group. `revoke_all` has no production caller left.
- **Cross-process purge vs in-process handoff:** both marker paths, the generic writer, and peer cancel during B gave BUSY or not committed, then committed after B with zero later handoffs. An in-process purge thread waits only on SQLite, holding no L. Retention, `job_ended` and owner revoke all reach the same `_mark_auto_reference_purge`.
- **Timer callbacks vs `set_result`:** `expire` reconciles before revoking. Owner resumption reports backing `done()`. Not covered by tests: the off-loop explicit cancel branch (MR3 survived) and `wait(None)` returning False after that cancel (N4). Neither has a production caller.
- **Revocation between recheck and transport:** allowed history under D1 (A8-11); not a finding.
- **Process binding:** scope, lease, grant, admission, group and store are all PID-bound. Pickled admissions carry the parent PID and are refused. `AutoReferenceUse` and lease are not picklable. Fork is Linux-only `not_run`.
- **Migration with in-flight rows:** version-only bump, rows and tokens preserved. An old process's open-time check refuses 8. An old process mid-transaction at migration time is the documented stop-all-processes residual (D5).
- **Outcome classification (my finding class):** BUSY is fixed. Not fixed: stale ETag, missing job, capacity limit and unreadable marker before D (A8R-F1); re-mark BUSY after D (A8R-F3); B-open validation failure (A8R-F2).
- **AdmittedWork API change, other users:** `openai_embeddings.py` uses `submit_ephemeral_cpu_work` and `_detach_operation`. `tests/unit/test_openai_embeddings.py` passed: 62.

## Non-blocking notes

- **N1 (availability, PM decision):** `handoff_busy` is never retried. The D3 premise "the consumer's existing bounded retry passes a fresh H" has no code backing: the pipeline returns FAILED `handoff_busy` (`correction_pipeline.py:1811-1818`), and Gemini settles its claimed ledger attempt as "failed" (`gemini_editor.py:462-467`), which consumes the single REFERENCE_EVIDENCE call. B is database-wide (78-105 ms measured), so any concurrent writer, including another job's, fails a handoff. This matters for CLAUDE.md §8 concurrency. I also found no lock cycle that waiting for B would create, so the zero wait is closer to an availability policy than a safety invariant. Worth confirming with the user (D3 is logged as pending user review).
- **N2 (test gap):** MR2 survived. No test pins invariant 7, the absence of L around the marker write. Its regression would stall every L user for `busy_timeout_ms` while a handoff holds B. Add a structural assertion on `_mark_auto_reference_purge`, or a behavioral close-during-purge-wait probe.
- **N3 (test gap):** MR3 survived. Nothing tests the off-loop cancel branch (`admitted_threads.py:319-321`, "all proxy writes on the owner loop").
- **N4 (contract quirks, reproduced):** after an off-loop cancel of a running thread, `wait(None)` returns False with no timeout given. An on-loop cancel of a pending thread returns `cancel() == False` although cancellation succeeded (`admitted_threads.py:316-318`). No production caller depends on either.
- **N5:** MR1 is killed only by the connection oracle. No behavioral pin commits D during the durable validation itself; pausing a peer inside `require_current` would make one.
- **N6:** `AuthorityModel` (pure) is tautological. Only the bounded real driver is behavioral evidence.
- **N7:** `raise failure from None` (`correction_jobs.py:2679,2682`) drops the original `__cause__` from diagnostics.
- **N8:** the API code `auto_reference_revocation_not_committed` is not in `docs/` yet. That is due at acceptance under lean delivery.
- **N9:** the implementer's scratch (`.tmp/a8`, about 403 MB, plus `.pytest_cache`) is still there; their cleanup was blocked by policy.

## Coverage

| Dimension | Checked how | Result |
|---|---|---|
| Research evidence table (checked first) | Read the task file at 1807-1845 | Present |
| Correctness of the B-bracket, local allowlist, H | Line-by-line read of the runtime delta; targeted tests; probes; MR1 | No defect |
| Concurrency and lock order | Full `AUTHORITY_LOCK` and U/B call-site sweep; consumer lock order; wider real state machine | No defect |
| Close vs registration | Code read, REG tests | No defect (N3 test gap) |
| Cross-process purge vs handoff | Peer tests, widened randomized driver | No defect |
| Timer and owner-loop (FIX-F3) | Code read, A8 matrix, embeddings sibling, probes | No blocking defect (N4) |
| Revocation between recheck and transport | D1 trace | Allowed history |
| Process binding | Code read (Windows); fork `not_run` | Met in code |
| Schema migration and restart | Code read of both gates, migration and restart tests | No defect |
| Failure and interrupt paths | `_handoff_reservation` exception matrix, cleanup-failure tests, probe | A8R-F2 (P3) |
| Authorization and evidence binding, outcome reporting | API and store trace, ASGI probe | A8R-F1 (P2), A8R-F3 (P3) |
| Configuration audit (`configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/services/correction.example.yaml`) | Diff and audit rows | No new setting; three comments present; `busy_timeout_ms` still honoured; zero wait classified safety-bound by PM D3 (N1) |
| Literals | Diff scan: `0xFF`, sidecar suffixes, schema 8/7, `st_nlink`, reason and API codes, `timeout_ms = 0` | All classified in the audit |
| Tests | Ran the assigned files, embeddings sibling, 3 mutants | Adequate except N2, N3, N5 |
| Docs | `docs/dependencies-and-environments.md` delta; central docs due at acceptance | OK (N8) |
| Secrets | No secret path touched; no `.secrets/` access | None |
| Lifecycle and cleanup | Peer joins in tests; my scratch removed | OK (N9 for implementer scratch) |

## Commands and results (Windows 11, Python 3.12.10, SQLite 3.49.1, canonical `.venv`; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`; TEMP, basetemp and `project_tmp` under `.tmp/review-a8-claude/`; `image_correction` origin asserted as the worktree `src`)

| Command (pytest via the reviewer launcher) | Result | Class |
|---|---|---|
| `-n 2` a8, a8_regressions, a8_storage, correction_jobs, reader_inventory | 133 passed, 2 skipped (Linux fork; directory links), 109 s | unit / contract, CPU |
| `-n 2 tests/unit/test_openai_embeddings.py` (AdmittedWork sibling) | 62 passed | unit |
| Reviewer probes (6) | 6 passed: F1 x2 and F2 reproduced, N4 x2 reproduced, randomized real driver clean | probe, CPU two-process |
| MR1: `require_current()` moved before B | killed (oracle test) | mutant |
| MR2: `AUTHORITY_LOCK` around the marker `add_artifact` | **survived** (96 passed, 1 skipped) | mutant |
| MR3: off-loop cancel writes the proxy directly | **survived** (36 passed) | mutant |

**not_run:** the Linux fork test and Ubuntu CI; fixed-SQLite release qualification; the real old-binary script (untracked; reused implementer evidence); explicit and off `aeadc07` comparison (reused); ruff, format, flake8 and mypy (no concrete suspicion, decision 111); the full suite; GPU, model, provider and network work.

## Handoff

- **Current status:** REVIEWING. Claude second review FAIL on A8R-F1 (P2, pre-existing, D3 class). Two P3 findings and nine notes.
- **What was already done:** read the whole runtime delta against invariants 1-10 and D1-D8. Ran the assigned files, the embeddings sibling, 6 probes and 3 mutants. Removed all scratch.
- **What the next agent must do:** the PM merges this with the Sol review and triages A8R-F1 (fix in this chain, or log it as a pre-existing residual with a separate task). If fixed, fix it as a class (all pre-D failure sources, not only stale ETag) with tracked API tests. Consider pins for N2 and N3. Decide N1 with the user. Run the Linux fork test in CI.
- **What must not be repeated:** re-running the full suite or the implementer's nine mutants; treating A8-11 or ordinary-job cancel as findings; claiming the fork path verified from Windows.
