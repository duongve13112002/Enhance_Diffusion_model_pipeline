> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review Report: R3-AUTO-MODE P3 Attempt a1

## Opened files

The following files were opened and reviewed in this session (and no other paths):
1. `notes/brief.md` (the task brief)
2. `notes/task-file.md` (handoff, configuration audit, research evidence, mutants)
3. `src/p3-src.diff` (source code changes)
4. `src/p3-tests.diff` (test suite additions and adjustments)

---

## Verdict

**PASS**

The implementation in `src/p3-src.diff` and verification in `src/p3-tests.diff` satisfy all requirements specified in `notes/brief.md`, including user requirements R-190, R-205, R-192, R-025, and R-172, as well as the merge resolutions and N1–N7 defect fixes. No P0–P2 blocking defects were identified.

---

## Findings table

| ID | Severity | File:Line | Bug Class | Input | Observed | Expected | Minimal Fix | Status |
|---|---|---|---|---|---|---|---|---|
| - | - | - | - | - | - | - | - | No blocking findings (P0–P2). All 6 review dimensions are clean. |

---

## Notes

1. **Structural reachability of `candidate_deadline_unavailable` with candidate (Observation, non-blocking)**:
   In `src/image_correction/candidate_coordinator.py:602-613` (`src/p3-src.diff:177-188`), the deadline check `timeout_seconds <= self._settings.shutdown_timeout_seconds` triggers `self._automatic_exit(job_id, "G37", "candidate_deadline_unavailable", ...)` when `automatic_exits` is active. As documented in `notes/task-file.md`, in ordinary scheduling the candidate work deadline is calculated as `remaining_job_seconds - shutdown_timeout_seconds`, meaning an earlier candidate will typically exit via loop-top `job.deadline_expired` or in-run `deadline_reached.is_set()` before hitting this branch. Testing this path exclusively without an earlier candidate is acceptable and sound, as the shared `_settle_once` logic for G37 handles both candidate presence and absence uniformly.

2. **UTS #39 Confusable Coverage Boundary (Design note, non-blocking)**:
   In `src/image_correction/automatic_review.py:223-272` (`src/p3-src.diff:44-75`), `_CONFUSABLE_CODE_POINTS` targets the exact visual lookalikes of letters comprising the reserved identities (`automatic-mode` and `auto-`). Characters outside this explicit table and outside standard NFKC folding are not mapped. This is a known and acceptable safety-bound design choice: it protects the critical namespace while avoiding an unbounded lookup table, and is backed by 4 Hypothesis property tests.

3. **Disposition reason accumulation on G37 timeout (Observation, non-blocking)**:
   In `src/image_correction/automatic_review.py:776-788` (`src/p3-src.diff:146-161`), when gate G37 times out without a candidate, the job's transition reason code preserves the caller's specific reason (e.g., `candidate_deadline_unavailable` or `candidate_deadline_exceeded`), while `JOB_DEADLINE_EXCEEDED` is prepended to the disposition record's `reason_codes`. This ensures that both the granular timeout phase and the overarching deadline expiration event are durably captured.

---

## Coverage table

| Dimension | Description | Status | Evidence / Analysis |
|---|---|---|---|
| **1. Gate G37 (Deadline settlement)** | New gate G37 for every automatic deadline exit with/without candidate; non-automatic jobs unchanged; conforms to R-205. | **Clean** | `AUTOMATIC_GATES["G37"]` configured with `GateOutcome.UNVERIFIED_ELSE_TERMINAL` and `deadline=True` (`src/p3-src.diff:29-32`). In `_settle_once` (`src/p3-src.diff:146-158`), deliverable candidate transitions to `COMPLETED_UNVERIFIED`, whereas no candidate transitions to `TIMED_OUT` with the specific caller reason. Hard refusals bypass `expired` (`gate.outcome is not GateOutcome.HARD_REFUSAL`, `src/p3-src.diff:147-149`) and settle to `FAILED`. Non-automatic branches in `candidate_coordinator.py` (`src/p3-src.diff:174-176, 189-191, 201-203`) remain untouched and transition directly to `TIMED_OUT`. Verified by `test_loop_top_deadline_*`, `test_a_candidate_window_*`, and `test_in_run_deadline_*` in `src/p3-tests.diff:687-812`. |
| **2. `CorrectionJobLimitError` in `recover()`** | Resting automatic jobs settle without candidate execution when startup is refused, then re-raise; no stranded/double-settled jobs. | **Clean** | In `DurableCorrectionDispatcher.recover()` (`src/p3-src.diff:352-357`), `CorrectionJobLimitError` triggers `await self._settle_resting_automatic_locked(start_candidates=False)` before re-raising. `_settle_resting_automatic_locked` guards dispatch with `if start_candidates and settled.state is CorrectionJobState.CANDIDATE_QUEUED:` (`src/p3-src.diff:383-384`). Resting jobs transition terminally or to queued without invoking `_start_candidates_locked`. Verified by `test_the_human_bound_refusal_still_settles_the_resting_automatic_jobs` and `test_a_refused_startup_starts_no_candidate_work_but_a_normal_one_does` (`src/p3-tests.diff:1071-1132`). |
| **3. Reserved-id folded skeleton & Hypothesis** | Rejection of Unicode format characters (Cf class, ZWSP, soft hyphen), dashes (Pd, minus sign), confusables; Hypothesis properties. | **Clean** | `_reserved_skeleton` (`src/p3-src.diff:82-101`) decomposes via NFKC, casefolding, and NFKD, strips `_INVISIBLE_CATEGORIES` (Cf, Cc, Cs, Co, Cn, Mn, Me), normalizes Pd and `\u2212` to `-`, and maps `_CONFUSABLE_LETTERS` to ASCII. `is_reserved_reviewer_id` (`src/p3-src.diff:117-118`) checks equality with `AUTOMATIC_REVIEWER_ID` or prefix `AUTOMATIC_REVIEWER_PREFIX`. Rigorously tested by property tests covering all Unicode Cf characters, all Pd/minus variants, table permutations, and unreserved base identities (`src/p3-tests.diff:982-1054`). |
| **4. ETag re-raise, conflict log & `frozen_registries`** | Stale ETag re-raises for bounded retry; store refusal falls back to FAILED `candidate_not_deliverable`; structured conflict log; `frozen_registries` gated to automatic mode (N1, N6, N7). | **Clean** | In `_settle_once` (`src/p3-src.diff:127-138`), catching `CorrectionJobStoreError` re-checks `fresh.etag != current.etag` and re-raises on stale ETag, while an unmutated row falls back to FAILED with `CANDIDATE_NOT_DELIVERABLE`. In `CorrectionJobStore` (`src/p3-src.diff:313-331`), conflicts during recovery log `automatic_recovery_conflict_unsettled`. In `CandidateCoordinator` (`src/p3-src.diff:215-220`), `frozen_registries` is dropped (`None`) for non-automatic modes. Verified by `test_a_conflicted_recovery_settlement_*`, `test_a_store_refusal_of_the_delivery_*`, `test_a_stale_etag_*`, and `test_frozen_registries_reach_only_an_automatic_result` (`src/p3-tests.diff:939-964, 1137-1217`). |
| **5. Ineligible route pins & reference refusal routing** | Ineligible cursor routes skipped (no grant); chain of only ineligible routes exits G34 FAILED; skip after real attempt takes G25 `completed_unverified`; reference refusal routing (G34, G23) preserves reasons. | **Clean** | Pinned in `CandidateCoordinator` (`src/p3-src.diff:245-283`): unsupported chains take G34 with `CANDIDATE_ROUTE_UNSUPPORTED`, whereas chains with earlier real attempts take G25 with `candidate_routes_exhausted`. Reference refusals (`src/p3-src.diff:223-243`) route `PipelineStatus.UNSUPPORTED` to G34 and `PipelineStatus.NEEDS_REVIEW` to G23 terminal, passing `extra_reasons=result.reason_codes`. Mint and cursor routes tested in `test_automatic_native_resolution.py` and `test_automatic_p3_lifecycle.py` (`src/p3-tests.diff:153-222, 471-573, 858-935`). |
| **6. Assertion quality, literal audit, config impact & docs** | Tests are real assertions; all retained literals classified; Configuration impact `None` verified; documentation consistent. | **Clean** | All test functions in `src/p3-tests.diff` contain concrete, non-tautological assertions on job states, reason codes, disposition metadata, and call traces. Retained literals in `notes/task-file.md:55-68` are classified as `protocol-bound`, `safety-bound`, `configurable (derived)`, or `test-only`, with zero defects or unclassified literals. No new configuration settings were introduced (`Configuration impact: None` is true). Profile digests remain pinned (11 passed). Docs updated in N075, implementation notes, and lessons learned. |

---

## not_run

As an independent second reviewer operating under workspace and tool constraints:
1. **Live command / test execution**: Per user review rules ("run no commands unless the task says so"), no test commands (`pytest`, `ruff`, `mypy`) were executed locally; claims are verified via static code analysis of `src/p3-src.diff` and `src/p3-tests.diff`.
2. **Subprocess/limiter runs**: Machine-wide test slot limiter runs and mutant re-runs (`pm-scripts/test_slot.py`) were not executed.
3. **Hardware-specific execution**: No live GPU execution (8 GB or H200) was performed; all logic evaluated is platform-neutral CPU unit/contract logic.
4. **Omitted test files**: Per brief objective 31 and handoff notes, `test_auto_reference_use_guard.py` and `test_auto_reference_authority.py` were not run by the implementer (unchanged and slow), and full multi-OS CI matrix runs are left to the CI pipeline.

## PM triage (2026-10-09)
- PASS accepted; notes 1-3 are observations (no residual beyond the task file).
