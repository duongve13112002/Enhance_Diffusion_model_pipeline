> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Delta re-review (fix round 1)

Fresh Sonnet 5.5 reviewer, `git diff bf35f900 HEAD` (4 files: `automatic_review.py`, `correction_jobs.py`, the B5 test file, the task file). Requirements R-261; decisions 112, 301d, 375, 376a, 384.

**Step 0 (read-only):** unknowns none; plan = read the delta, probe the implementer's open point (chained G21) end to end against `bf35f900` and HEAD, run the B5 files once, at most 2 mutants. Finish line: each finding fixed or not, the 301d result, new findings, verdict.

### Verdict: RETURN (one new P2 introduced by the P3-2 fix; all four earlier findings are otherwise fixed)

### Earlier findings

| Finding | Status | Evidence |
|---|---|---|
| P2-1 raw delivery names the unserved composite | **Fixed** | `_settle_once` now calls `_delivery_evidence` for every settled `completed_unverified`. When the stored DELIVERABLE sha differs from the ranking's, `_bound_to_served` sets the digest to the served one, zeroes `requirements_satisfied` / `mandatory_satisfied`, empties `satisfied_requirement_ids`, drops the verifier, and `partial_result_record` is built from that record, so `verified_requirement_ids == []` and the label is `nothing_verified`. `delivered_candidate.candidate_sha256` equals `X-Image-Sha256`. The headers and the deliverable label come from the DELIVERABLE record (unchanged); `read_automatic_pass` (`generation_correction.py:386-425`) needs `terminal_state == completed` and `passed_automated_checks is True`, so no raw delivery can reach it. Tests `test_g21_evidence_names_the_served_raw_bytes_and_credits_nothing` (plain and `allow_partial_result`, `read_partial_result` equality) pass. |
| P2-1 sibling `correction_jobs.py:1904` (B3a ranked gates) | **Fixed** by the same site | Test `test_an_uncertified_composite_delivered_by_a_ranked_gate_names_the_raw_bytes` passes. |
| P3-1 no ordinal-1 test | **Fixed** | `test_g21_after_a_normal_attempt_serves_the_second_attempts_raw_bytes` and `test_the_named_attempt_is_served_and_no_other_attempts_bytes` exist and pass. |
| P3-3 silent disposition when the report is unreadable | **Fixed** | Minimal record with the served digest and zero credit; `test_an_unreadable_raw_report_still_names_the_delivered_candidate` passes. |
| P3-2 store check binds the report source | **Fixed as written, but it regresses a delivery that must be made: see P2-2** | below |

### 301d result (the implementer's open point): CONFIRMED, and wider than the chain

Under P3-2 a chained G21 raw delivery is **refused**, not delivered `unverified`. The same happens for a downscaled route (decision 35).

### P2-2: the new source check withholds the raw candidate of every chained or downscaled composite route

- **Where:** `src/image_correction/correction_jobs.py:5031-5032` (`source_sha256 is not None and technical.get("source_sha256") == source_sha256`), used by `_raw_candidate_structurally_verified` from `_plan_candidate_deliverable` (`:1918-1920`) for every `uncertified_composite` completion.
- **Cause (documented in the code):** for a composite the check reads `summary["composite"]["raw_technical_report"]`. The `CompositeRecord` validator (`correction_pipeline.py:354-358`) fixes its source as `provenance.sent_source_sha256 or provenance.source_sha256`. So the raw report names the **sent (downscaled) source** on a decision-35 route (`test_composite_transforms.py:314` asserts it) and the **pass source** (the previous pass's final) on a decision-301d chain (`correction_pipeline.py:2827`, `candidate_coordinator.py:3296-3303`). Neither is the job's stored SOURCE_IMAGE.
- **Input (`reproduced`):** probe `.tmp/r3-review2/probe/test_probe_regress.py` (deleted), real pipeline objects, G21 forced as in `test_g21_delivers_the_raw_candidate_bytes_and_never_the_composite`, through `CandidateCoordinator.run_until_pause`:
  1. a real downscaled composite (`_compose(_strategy(max_resolution=MAX_RESOLUTION))`);
  2. a real 2-pass batched chain (`test_edit_batching_execution.execute(support_override=independent_request(), edit_batching=batching(maximum=1), editor=BoxEditor(repaint={2: "ed1"}), visual=BoxVisual())`, `chained_support == "whole"`, 2 passes).
- **Observed:**

  | Case | `bf35f900` (before) | HEAD |
  |---|---|---|
  | downscaled | `completed_unverified`, deliverable `raw_candidate` / `unverified` | `failed`, reason `composite_evidence_unbound`, **no deliverable** |
  | 2-pass chain | `completed_unverified`, deliverable `raw_candidate` / `unverified` | `failed`, reason `composite_evidence_unbound`, **no deliverable** |

  Report source digests: downscaled raw report `a9f608a333` vs stored source `4fbd52fa95`; chain raw report `a6ea704a21` (pass source) vs stored source and replay source `c6f348f502`.
- **Expected:** decisions 375, 376a and 384 say a stored, store-verified candidate is delivered with a label, and B5 exists so G21 never ends imageless. The raw candidate of both cases is a structurally sound image (outcome not `failed`, digest bound to the stored raw bytes); the base commit delivered it.
- **Impact:** B5's own goal is defeated for all decision-35 downscaled routes (large sources on the 8 GB profile) and all 301d chained jobs: they end `FAILED` with no image. No test covers either case (all 171 tests in the 4 files pass, so the regression is silent).
- **Minimal fix:** bind the source through the composite's own provenance instead of the bare stored source. In `_raw_candidate_structurally_verified`, when `summary["composite"]` is a dict, accept `technical.source_sha256 == (provenance.sent_source_sha256 or provenance.source_sha256)` (the validator's rule) **and** require the provenance source to be linked to the job's stored source: equal to it for a single pass, or, when `summary` has `chained_support`, linked through `_stored_chain_origin` / the stored chain origin (reuse of `candidate_coordinator.py:3404-3430`, as `_stored_composite_inputs` does at `:3502-3512`). Keep the bare `== stored source` comparison for the no-composite branch. Add two coordinator tests (downscaled and chained G21 deliver `unverified`) and keep `report_names_other_source` as the refusal case.
- **Bug class:** a fail-closed check that assumes one source digest for every report shape. **Siblings probed:** G15 (`composite is None`, `technical_report` branch) is gated by `_is_composite_failed_raw`, which already requires `technical.source_sha256 == replay_key.source_sha256`; a downscaled G15 is therefore still a refusal there, which is pre-existing and not changed by this round.

### Neighbour fix

Clean. `_delivery_evidence` returns the ranking unchanged when no DELIVERABLE record exists. Mutant M1 (bind with `None` in that case) is **killed** by 9 tests in `test_partial_result.py` and `test_automatic_mode.py`, not by the B5 file alone, so the neighbour files must stay in the PM's CI set. `partial_result_record` can return `partial` or `nothing_verified`, never `passed`; no new writer of `passed`.

### New P3 findings

- **P3-4 (`reasoned`):** `_bound_to_served` keeps `pipeline_status` of the attempt, so a raw delivery's `delivered_candidate.pipeline_status` can still read `passed_automated_checks` while `passed_automated_checks` is false at the top level. It credits nothing (no reader treats the field as a pass: `read_automatic_pass` needs `terminal_state == completed`), so this is cosmetic. Fix if wanted: record `completed_unverified` for the rebound record.
- **P3-5 (`reproduced`, mutant M2):** `_stored_source_sha256` with `len(digests) >= 1` instead of `== 1` leaves 44 of 44 tests in the B5 file green; the "several sources fail closed" claim of the fix report is untested. Add one case with two SOURCE_IMAGE artifacts.

### Coverage (delta only)

| Dimension | Result |
|---|---|
| Evidence binding (disposition, `partial_result`, headers, review view) | Clean after the fix; P3-4 cosmetic |
| Pixel integrity | Clean; served bytes unchanged by this round |
| False pass | Clean; no new writer of `passed`; Hypothesis property covers it (default `ci` profile) |
| Refusals kept (376a) | Hard refusals unchanged; **P2-2** withholds legitimate raw deliveries |
| Chained / downscaled G21 | **P2-2** |
| Tests | Honest; gap: no chained or downscaled G21 case, P3-5 |
| Configuration / literals | Clean; no new user choice, `nothing_verified` and the zero counts are protocol-bound / safety-bound |

### Evidence

- B5 files + `test_correction_jobs.py` (`test_composite_raw_delivery`, `test_deliverable_label`, `test_automatic_coordinator`, `test_correction_jobs`), once through the limiter, `-n 2`, `-o pythonpath=<worktree>/src`: **171 passed, 1 skipped** (directory links unavailable on this host).
- Probe, both cases, against a scratch `src` with `bf35f900` versions of `correction_jobs.py` and `automatic_review.py` and against HEAD: results in the P2-2 table.
- Mutants (scratch copy): M1 `_delivery_evidence` binds with `None` when no DELIVERABLE exists: killed (9 failures in `test_partial_result.py` / `test_automatic_mode.py`; the B5 file alone does not kill it). M2 `_stored_source_sha256` `>= 1`: **survived** (P3-5).
- Not run: ruff, mypy (no concrete suspicion; the implementer reported them), the full suite (CI), `--hypothesis-profile=explore`, GPU, network. Probe, scratch copies and `.tmp/r3-review2/` removed; nothing left running.
