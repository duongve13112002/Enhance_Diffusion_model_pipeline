> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 attempt 8 fix round 1: delta re-review (Claude Opus 5.5, second reviewer, round 2)

This is an agent review under user delegation, not a human review. Scope: commit `f4864d3`, delta `0861f2b..f4864d3` in worktree `r3-a3` (branch `r3-a3-20261007`), against the PM-merged list in the task file ("Attempt 8 fix round 1"). Per decision 112 point 5, this re-review covers only the delta. I did not coordinate with the parallel Sol reviewer. No tracked file was changed (only this report was added), and nothing was committed or pushed.

## Verdict: FAIL (two reproduced P2 findings, both in the changed lines)

Four of the five merged items are fixed, and the retry loop keeps every invariant I probed. Two regressions block:
- **R2-C1 (P2):** the new phase classifier decides "D is durable" from a marker of *any* reason. A rights revocation that never commits on a job whose `job_ended` purge has already completed now reports "revoked, drain incomplete". At base it correctly reported "not committed". Nothing will ever finish that drain.
- **R2-C2 (P2):** the two new required store fields change `runtime_config_sha256` for every off-mode profile. The tracked golden test `test_auto_reference_off_golden.py` fails 9 of 11 cases. It passes at base.

## Per-item disposition

| # | Merged item | Disposition | Evidence |
|---|---|---|---|
| 1 | Revocation/purge outcome by phase | **Partially fixed.** Sol F1 (second-marker, retry-marker and completed-marker phases, store and API) is fixed. A8R-F1 (stale ETag, missing job, capacity, unreadable marker) is fixed. A8R-F3 is fixed: an existing marker no longer triggers a write. **New regression R2-C1** in the same class. | Tracked `test_real_peer_purge_phase_outcomes` (8), `test_pre_d_api_failures_never_claim_revoked` (4), `test_existing_marker_publication_is_nonwriting` and `test_every_post_d_ordinary_failure_is_drain_incomplete` all passed. My probe `test_rights_revoke_after_job_end_busy_claims_post_d[False,True]` fails on the candidate and passes on base `0861f2b`. |
| 2 | Typed release refusal when the reservation connection cannot open (A8R-F2) | **Fixed** | `_validate_handoff_files()` and `_connection(nonblocking=True)` now run inside the `try` (`correction_jobs.py:2716-2743`). Non-BUSY failures become `AutoReferenceRevokedError`; BUSY anywhere in the `__cause__` chain before BEGIN becomes `handoff_busy`; after reservation, a BUSY is a refusal and is not retried. Tracked `test_private_connection_open_failure_is_release_refusal` and `test_wrapped_open_busy_is_retryable_but_cleanup_busy_is_not` passed, as did the Gemini zero-budget `[open]` case. |
| 3 | Bounded, configurable handoff retry, capped by the deadline, with no Gemini budget spent | **Fixed in behaviour; R2-C2 in configuration identity** | See "Retry loop checks" below. Gemini `reserve`/`claim` moved inside `invoke` after H (`gemini_editor.py:381-414`); tracked `test_gemini_pre_h_refusal_spends_no_reference_evidence_or_attempt[busy,open]` passed. |
| 4 | Behavioural tests that kill MR1-MR3 | **Present and passing** | `test_during_durable_validation_peer_cannot_commit_d` (MR1), `test_marker_io_never_blocks_local_close` (MR2) and `test_off_loop_cancel_mutates_proxy_only_on_owner_loop` (MR3) passed. The author's mutant kills were not replayed (decision 111). |
| 5 | Truthful `cancel()` and `wait(None)` after an off-loop cancel (N4) | **Fixed** | `admitted_threads.py:227-261,316-327`: ownership waiters are notified by the backing object; `cancel()` returns the backing result or the pending proxy result. Tracked `test_wait_none_after_cancel_waits_for_backing_termination`, `test_pending_cancel_returns_true` and `test_off_loop_cancel_of_terminal_backing_returns_false_despite_copy_lag` passed. |

## Findings

| ID | Sev | Class | File:line | Steps | Observed vs expected | Evidence | Minimal fix |
|---|---|---|---|---|---|---|---|
| R2-C1 | P2 | Outcome classification: the durable-D test uses any reason's marker, not the revocation in progress (sibling of Sol F1 / A8R-F1) | `src/image_correction/correction_jobs.py:2084` (`durable = bool(started or completed)`) and `:2104` (same in the reconcile re-read); the API maps it at `correction_jobs_api.py:1018-1019` | 1. `prepared_at(root)`, then `add_artifact("job-1", TECHNICAL_REPORT, "application/json", b'{"probe":1}')` (a derived output). 2. `purge_auto_reference_images("job-1", reason="job_ended")`, the same call `_purge_auto_references_at_job_end` makes. State is now `completed`; started and completed are both `{"job_ended"}`. 3. Set `busy_timeout_ms` to 20 ms. 4. A spawned peer (`peer_for`, `hold-b`) holds B. 5. Call `purge_auto_reference_images("job-1", reason="rights_revoked")`, or POST `/v1/correction/jobs/job-1/automatic-references/revoke` through the in-memory ASGI app (`revoke_http`). 6. Release the peer and inspect the durable state. | **Observed (candidate):** `AutoReferencePurgeError`, `reason_code="revoked_drain_incomplete"`; the API returns `409 auto_reference_revocation_incomplete`. Durable state: no `rights_revoked` marker (started and completed stay `{"job_ended"}`), the derived output file still exists, and `"job-1" not in auto_reference_purge_targets()`, so the retention sweep never visits it. **Expected (and observed at base `0861f2b`, same probe):** `AutoReferencePurgeNotCommittedError` / `409 auto_reference_revocation_not_committed`. This also matches the handoff's own phase table ("First marker write ... reread proves no marker -> not_committed"). **Wrong outcome:** the owner is told the rights revocation is durable and its drain is pending. In fact the rights marker never committed, and the derived outputs of the revoked material (rights purges drain `_AUTO_REFERENCE_DERIVED_KINDS`, which normal job cleanup keeps) stay on disk. No recovery path finishes them, so an owner who trusts the code stops retrying. Any pre-commit failure triggers it: BUSY beyond `busy_timeout_ms`, capacity, an artifact-write `OSError` such as a full disk. `purge_revoked_references` (which includes retained outputs) raises the same misclassified error to the operator. | reproduced (Windows CPU, real store, spawned SQLite peer, ASGI without a socket); base control reproduced | Make durability reason-aware in both places: `durable = bool((started \| completed) - {"job_ended"}) or reason in started \| completed`. A rights reason then counts as durable only when a rights-level marker exists; `job_ended` counts any marker. I validated this as reviewer mutant MX3: the fix1 module, `test_auto_reference_revocation.py` and all my probes pass (83 passed). Add a tracked store and API test for "rights revoke after a completed job_ended purge, peer holds B". |
| R2-C2 | P2 | Configuration identity / evidence binding: a new required setting changes the off-mode runtime digest (AC1, invariant I1) | `src/image_correction/config.py:4430-4431` (new fields on `CorrectionStoreSettings`); all ten profiles; the digest is `reviewed_authorizations.py:1795-1799` (`model_dump` of all settings) | Run `pytest -q -n 0 tests/unit/test_auto_reference_off_golden.py` on the candidate, then on `git archive 0861f2b` (extracted under reviewer scratch, base `src` origin asserted). | **Observed:** candidate 9 failed, 30 passed (with `test_editor_route_profiles.py`); for example `dev.yaml` digest `cb68f6b9...` != pinned `7014ea22...`. At base the module gives 11 passed. **Expected:** off mode stays byte-identical to base (the module docstring, AC1/I1, acceptance item 12). **Wrong outcome:** the tracked suite fails, so Ubuntu CI goes red. Every off-mode deployment also gets a new `runtime_config_sha256`, and that digest binds reviewed placement proposals (`reviewed_placement.py:464`), operator children (`correction_review_operator.py:1219`) and WP8 live profiles (`wp8_live.py:1166`, `wp8_live_process.py:763`). Records bound before the upgrade therefore refuse after it, although off mode never runs a handoff. The handoff's "parsed-profile delta equality" check did not run this module. | reproduced (candidate and base) | Follow the existing R3-A1 pattern (`config.py:1942-1949`, `:2700-2707`): a wrap `model_serializer` that leaves the two inert handoff fields out of the dump when `correction.references` is absent or `mode == "off"`. Otherwise the PM must approve a deliberate re-pin, computed base-versus-head, and record the evidence-binding invalidation. Rerun `test_auto_reference_off_golden.py` either way. |

## Retry loop checks (item 3 and the changed lines)

| Check | Result | How |
|---|---|---|
| U -> B -> L order; no SQL under L inside the loop | Holds | The loop is in `release_to_transport{,_async}` (`auto_reference_access.py:443-476`). Each `hand_off` opens B (`_handoff_reservation`), runs `require_current()` inside B, then `_check_release` under L, which does no SQL. Sleeps happen outside both. My probe `test_retry_sleep_holds_neither_b_nor_l_and_rechecks_durable_d` acquires L from another thread during the sleep (free), and the peer commits D during the sleep (B is free). |
| Each retry re-establishes the final authority recheck (176a) | Holds | Same probe: the peer commits D during the backoff, the next attempt is refused (`AutoReferenceRevokedError`, not busy), nothing is sent, and there are exactly 2 reservations (BUSY, then refusal). A second probe deactivates the scope locally during the backoff: refused, nothing sent. `handed` is set only under L on success, so there is at most one invocation per release. |
| Only BUSY is retried | Holds in code | `except AutoReferenceHandoffBusyError`. My mutant MX1 (catch `AutoReferenceRevokedError`) survived the 8 focused fix1 retry and refusal tests, and was killed only by `test_auto_reference_a8_storage.py::test_hardlinked_database_cannot_split_handoff_authority` (note N4). |
| Deadline arithmetic | Correct | The cap is `min(lease.deadline, job.deadline_at)` minus the aware clock, with a monotonic cap checked again in `hand_off`. Mutant MX2 (lease deadline only) was killed by `test_retry_backoff_is_capped_by_request_deadline`. Probe: `handoff_max_attempts=1` never sleeps, and gives `handoff_busy` after 1 count. |
| Configuration validation | Correct | Tracked: 0, `True`, 101, 0.0, NaN, inf all rejected. My probes: -1, `2.0`, `"3"`, -0.05, 60.0001 and `"0.05"` are rejected; missing either field fails `CorrectionStoreSettings`; the extremes 100 / 60.0 and 1 / 1e-9 are accepted. The non-default override reaches the factory (tracked test, 7 / 0.123). |
| Edited profiles load and agree | 9 of 10 load with 3 / 0.05 | `external-sglang-qwen-image-2-1.example.yaml` fails `load_runtime_settings` on an unrelated, pre-existing editor contract error (pinned by `test_the_pre_existing_sglang_profile_failure_is_unchanged`); its `correction.store` section validates on its own. The digest issue is R2-C2. |
| Phase table complete | Not quite | R2-C1 contradicts the table's first-marker row. The API 408 path (`correction_jobs_api.py:1012`, the deadline lapses while the non-abandonable purge thread may still commit D) is not listed; that code is unchanged, so it is residual N7. |

## Non-blocking notes

- **N1:** when the deadline expires during busy retries, the generator raises `AutoReferenceRevokedError("...retry deadline expired")`, not `handoff_busy`. It also refuses before any attempt if `job.deadline_at` has already passed, which is new and stricter. The outcome is fail-closed, but D3's busy-versus-revoked distinction blurs at the deadline.
- **N2 (reasoned):** for `IMAGE_EDIT` with `max_safe_transport_attempts > 1`, a pre-H refusal on attempt 2 after a recorded retryable failure leaves the ledger reservation unsettled: `transport_claimed` is reset, so `finally` does not settle. At base it was settled "failed". No budget is over-spent.
- **N3:** `_wait` registers a backing done-callback (`admitted_threads.py:250`) that is never removed. It costs one closure per `wait` call; production calls `wait` once per operation.
- **N4 (test gap):** no fix1 test pins "a non-BUSY refusal is not retried and is not reported as `handoff_busy`" (MX1). Add a reservation-count assertion to `test_private_connection_open_failure_is_release_refusal`.
- **N5:** production `CorrectionStoreSettings` now requires both fields, so ignored local profiles (`configs/evaluation/*.local.yaml`) with a `correction.store` block fail until they are updated. The documentation is due at acceptance.
- **N6:** `StrictFloat` rejects a YAML integer backoff (`1`). This is intended strictness and should be documented.
- **N7 (residual, unchanged code):** the revoke API returns 408 on timeout without a phase classification while the purge thread continues.

## Coverage

| Dimension | Checked how | Result |
|---|---|---|
| Research evidence table (checked first) | Task file, fix-round section | Present |
| Item 1 outcome phases | Code trace of both purge entry points, `_mark_auto_reference_purge`, drain wrapper and API mapping; tracked phase tests; my probes against the candidate and the archived base | R2-C1 |
| Item 2 reservation refusal | Code read; tracked tests | Fixed |
| Item 3 retry and deadline | Code read; 3 probes; MX1 and MX2 | Holds (N1, N4) |
| Gemini accounting | Code read of the reserve/claim/settle path and ledger idempotence (`_reserve_sync` returns the prior record); tracked test | Fixed (N2) |
| Item 5 cancel and wait | Code read; tracked tests | Fixed (N3) |
| Lock order and 176a | Probes during the backoff; call-site read | Holds |
| Configuration audit | Schema, factory, ten profiles, invalid, missing and extreme values, digest golden test | R2-C2 (N5, N6) |
| Literals | 3 / 0.05 / 100 / 60, outcome codes, 503 code | Classified by the author; acceptable |
| Tests | Assigned files plus config modules; 3 reviewer mutants | Adequate except N4 |
| Secrets | No `.secrets/` access; dummy values only | None |
| Lifecycle and cleanup | Peers joined by the tests; reviewer scratch removed | OK |

## Commands and results

Environment: Windows 11, canonical `.venv` Python, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src` (or a mutant or base copy) with matching `-o pythonpath`. TEMP, TMP and basetemp were under `.tmp/review-a8fix1-claude/`. The `image_correction` origin was asserted in every run, and the peers assert it too.

| Command | Result | Class |
|---|---|---|
| `pytest -q -n 2` a8, a8_fix1, a8_regressions, a8_storage, consumer_lifetime, revocation, reader_inventory, correction_jobs, evidence_hash_scopes, config, config_r1_edges, wp12_service_profiles, auto_reference_config | 668 passed, 2 skipped (Linux fork; directory links), 282 s | unit / contract, CPU |
| Reviewer probes (25) on the candidate | 22 passed; 2 failed (R2-C1, store and API); 1 failed on the pre-existing sglang load error | probe, CPU two-process |
| The same R2-C1 probes inside the archived base `0861f2b` tree | 3 passed (`not_committed` / 409 `not_committed`) | base control |
| `pytest -q -n 0 tests/unit/test_auto_reference_off_golden.py tests/unit/test_editor_route_profiles.py` (candidate) | 9 failed (digest pins), 30 passed | unit |
| `test_auto_reference_off_golden.py` in the archived base tree | 11 passed | base control |
| MX1: retry catches `AutoReferenceRevokedError` | Survived 8 focused fix1 tests; killed by the wider a8, a8_storage, fix1 and revocation run (1 failed of 120) | mutant |
| MX2: lease deadline only | Killed (`test_retry_backoff_is_capped_by_request_deadline`) | mutant |
| MX3: proposed R2-C1 fix | fix1, revocation and probes: 83 passed | fix validation |

**not_run:** the Linux fork test and Ubuntu CI; fixed-SQLite qualification; the full suite; Gemini and Images adapter suites beyond the tracked fix1 Gemini case; ruff and mypy (no concrete suspicion, decision 111); the author's six mutants (reused); GPU, model, provider and network work.

## Handoff

- **Current status:** REVIEWING. Claude round-2 delta review FAIL on R2-C1 and R2-C2 (both P2, both reproduced, both in changed lines). This is the last review round of this attempt chain, so the PM decides next (decision 130).
- **What was already done:** dispositioned all five merged items; ran the assigned scope (668 passed); ran 25 probes and 3 mutants; ran base controls for both findings; validated the R2-C1 one-line fix as MX3. All reviewer scratch was removed.
- **What the next agent must do:** fix R2-C1 with reason-aware durability in both reads of `_mark_auto_reference_purge`, plus a tracked store and API regression for "rights revoke after a completed job_ended purge under B". Fix R2-C2 with a digest-preserving serializer for the two store fields when references are off, or get a PM-approved re-pin with the evidence-binding impact recorded; then rerun `tests/unit/test_auto_reference_off_golden.py`. Consider N4. Neither finding is a wrong-authorization defect. R2-C1 is fail-open only for retention of derived outputs; R2-C2 is fail-closed.
- **What must not be repeated:** re-proving items 2, 4 and 5 or the retry lock order; treating the sglang example's load failure as new; claiming CI-green on profile changes without running `test_auto_reference_off_golden.py`.
