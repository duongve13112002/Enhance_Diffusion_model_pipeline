# R3-ALWAYS-IMAGE B5 review (fresh Sonnet 5.5 reviewer, `48ce0ee6..6629cbce`)

Requirements: R-261; decisions 375, 376a, 378 (Q4), 382, 384. High-risk: pixel integrity, evidence binding, authorization.

## Step 0 (read-only role)

- Unknowns: none blocking. The open point of the implementer (raw quality drift delivered `unverified`) is answered by decision 378 Q4 ("an uncertified composite delivers the raw editor candidate labelled").
- Plan: read the diff and S0.4/S0.6/B5 text; run the four test files once; probe evidence binding; 3 mutants on a scratch copy; write this file. Finish line: findings with proof, coverage table, verdict.

## Verdict: RETURN (one P2, three P3)

## Findings

### P2-1: the raw delivery's evidence (disposition and API `partial_result`) names the unserved composite

- **Where:** `src/image_correction/automatic_review.py:921` (`best = _ranking_or_none(...)`), `:951` (`delivered = best`), `:954` (`partial_result_record(delivered, ...)`), fed by `_delivered_hash` (`:468-474`, returns the composite `final_sha256` whenever the report has a `composite`). Exposed by `correction_jobs_api.py:1571-1583` (`CorrectionPartialResult.candidate_sha256`, `verified_requirement_ids`).
- **Input:** automatic job, one composite route, `composite_result(...)`, `_has_automatic_composite_evidence` forced False (the G21 test setup), with and without a REQUEST artifact `{"policy": {"allow_partial_result": true}}`.
- **Observed (`reproduced`, scratch probe):** served deliverable sha = raw sha (`f3b51772...`, correct, label `unverified` + `composite_not_certified`). But `disposition["delivered_candidate"]["candidate_sha256"]` = composite sha (`6788b1b6...`), with `pipeline_status: passed_automated_checks`, `satisfied_fraction: 1.0`, `satisfied_requirement_ids: ['q1']`. With `allow_partial_result`, `read_partial_result` returns `{label: partial, candidate_sha256: 6788b1b6..., verified_requirement_ids: ['q1']}`: requirements are credited as verified for pixels that are not served, and the digest does not equal `X-Image-Sha256`.
- **Expected:** every evidence record bound to a delivery names the delivered bytes. For a raw delivery the composite's verifier credit must not be attached to the raw hash, and the hash must be the raw sha.
- **Impact:** evidence-binding break on a high-risk path (CLAUDE.md section 10: evidence binds to the served bytes). A client or the e2e digest reading `partial_result` is told "q1 verified" for the composite while holding the raw image. The label itself is still never `passed` (`passed` is constant false), so this is not a false pass, but it is a false verified claim.
- **Minimal fix:** in the `raw_delivery` branch replace the ranking with `dataclasses.replace(ranking, candidate_sha256=<raw sha256 of the delivered artifact>, verifier=None)` (untrusted: `partial_result_record` then moves the satisfied ids to unmet and labels `nothing_verified`), or set `delivered` to a record without verified credit. Add a test that compares `delivered_candidate.candidate_sha256` with the deliverable sha and with `allow_partial_result` asserts `verified_requirement_ids == []`.
- **Bug class:** evidence names a different artifact than the served one. **Siblings probed:** B3a `completed_unverified` with an uncertified composite served as raw by `_plan_candidate_deliverable` (`correction_jobs.py:1904-1920`) has the same hash source and so the same defect; it predates B5 (not counted against it) but the same fix site covers it. `read_ranking` for non-composite reports is correct (hash = candidate).

### P3-1: no test names an ordinal other than 0 (another attempt's bytes)

- **Where:** `tests/unit/test_composite_raw_delivery.py` (all coordinator and settler tests use one attempt, ordinal 0); `candidate_coordinator.py:1181`.
- **Proof (`reproduced`, mutant):** changing the G21 call `raw_ordinal=ordinal` to `raw_ordinal=0` leaves 68 of 68 tests (new file + `test_automatic_coordinator.py`) green. Production code is correct today; the invariant "never another attempt's bytes" is untested.
- **Fix:** one test with a first normal attempt (ordinal 0) then a G21 attempt (ordinal 1); assert the deliverable is attempt 1's raw bytes.

### P3-2: the store check does not bind the report's source digest to the job's stored source

- **Where:** `correction_jobs.py:4994-5022` (`_raw_candidate_structurally_verified`). It checks outcome, candidate sha vs the raw artifact, summary candidate sha; it does not compare `technical.source_sha256` with the job's SOURCE_IMAGE artifact. Only the coordinator predicate (`_is_composite_failed_raw`) compares it (`replay_key.source_sha256`), and the test `other_source` exercises only that predicate.
- **Impact (`reasoned`):** the G21 path (and any direct `transition(uncertified_composite=True)`) relies on the pipeline having produced `outcome != failed` only after `verify_raw_candidate` matched `expected_source_sha256` (`technical_verifier.py:252`). A forged or stale report is hash-bound to its record, so no concrete wrong outcome exists today. Defence in depth only.
- **Fix:** compare `technical.get("source_sha256")` with the stored source artifact sha in the store check and add a store-level `other_source` case.

### P3-3: disposition omits `delivered_candidate` when the raw ranking cannot be read

- **Where:** `automatic_review.py:921, 951`. `_ranking_or_none` returns None for an unreadable report; `outcome` is `completed_unverified`, a deliverable exists, but `delivered_candidate` is null and no partial record is written. Evidence is silent, not wrong. **Fix:** record a minimal delivered entry (ordinal, raw sha).

## Coverage (one pass)

| Dimension | Result |
|---|---|
| Pixel integrity: served bytes = raw of the named attempt, re-hashed, composite retained and unserved | Clean. `composite = None` when uncertified (`correction_jobs.py:1904`), plan binds artifact id + sha, `_verify_deliverable_plan` rechecks in the write transaction; test compares raw vs composite bytes and `sha256(data) == record.sha256`. Test gap: P3-1 |
| False pass | Clean. `edit_label_for(certified=False)` can never return `passed`; Hypothesis property extended and `certified` is a drawn input; no new writer of `passed` |
| Evidence binding of the delivery | **P2-1**, P3-3 |
| Refusals kept (376a) | Clean. Only `raw_delivery` gates accept `raw_ordinal` (guard raises otherwise); mutant removing both guards killed by `test_a_hard_refusal_without_a_composite_stays_imageless`; G15 with no record stays FAILED; missing or unservable raw -> `CorrectionJobConflictError` -> refusal |
| `_is_composite_failed_raw` / structural predicate | Sound against 375/378-Q4: structural `failed` (identity, size, digest, header, mime, canvas, decode) is withheld; quality drift delivered `unverified`. Mutant adding `failed` to the accepted set killed. Source mismatch: P3-2 |
| Lifecycle, concurrency | Clean. Automatic edge in the same transaction as the DELIVERABLE row; stale etag re-raises to the bounded re-read; cancel snapshot wins (`CANCELLED`, imageless), a cancel after the snapshot changes the etag and ends in the same state |
| E9 review view | Clean. Manual G21 passes `uncertified_composite=reviewable`; `awaiting_review` with the reason; owner-only comes from B3a routes and tests (unchanged) |
| Tests / S0.6 | Honest. The changed assert (`FAILED` -> `COMPLETED_UNVERIFIED`, `delivered_candidate is not None`) follows S0.4 row "G15/G21 -> raw candidate"; gate id, reason, `passed_automated_checks False`, no review state kept. Not a loosening. A leftover `tests/unit/test_zz_b5_debug.py` is not present in the tree or the diff |
| Decision 315 literals | Clean. The set `{passed, not_completed, needs_review}` is classified safety-bound, tokens protocol-bound, `raw_delivery` flag per gate is a protocol allowlist; no new user choice |

## Evidence (commands and results)

- Tests, once, through the limiter, `-n 2`, `-o pythonpath=<worktree>/src`: `test_composite_raw_delivery.py`, `test_deliverable_label.py`, `test_automatic_coordinator.py`, `test_correction_jobs.py`: 162 passed, 1 skipped (directory links unavailable on this host).
- Mutants (scratch copy, new file + coordinator tests): M-A `raw_ordinal=0` at the coordinator G21 call: SURVIVED (P3-1). M-B structural predicate accepts `failed`: killed. M-C drop the `gate.raw_delivery` checks: killed.
- Probe: the G21 scenario, with and without `allow_partial_result` (P2-1 output above).
- Not run: ruff, mypy (no concrete suspicion), full suite (CI), GPU, network. Scratch removed; nothing left running.
