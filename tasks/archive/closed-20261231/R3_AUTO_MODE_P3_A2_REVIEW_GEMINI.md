> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Review Report: R3-AUTO-MODE P3 Attempt a2

## Opened files

- `notes/a1-review-claude.md` (findings F1 P2 and F2-F6 P3)
- `notes/a2-brief.md` (fix list and PM decision)
- `notes/task-file.md` (Attempt 2 section and completion report)
- `src/a2-src.diff` (source code delta)
- `src/a2-tests-docs.diff` (tests and documentation delta)

## Verdict

**PASS**

No blocking findings (P0-P2). The P2 lifecycle issue (F1) has been completely resolved as a class across all startup refusal sites in `recover()`. Findings F2, F3, F4, F5, and F6 are cleanly resolved and verified by focused tests, property tests, and updated documentation without regressions.

---

## Findings table

| ID | Sev | file:line | Bug class | Input / Trigger | Observed vs expected | Status |
|---|---|---|---|---|---|---|
| - | - | - | - | - | No P0, P1, or P2 blocking findings detected in the delta. | PASS |

---

## Notes

1. **F1 Defence-in-Depth in Dispatcher:** In `correction_jobs_api.py:515` (`src/a2-src.diff:115`), `if allow_work and settled.state is CorrectionJobState.CANDIDATE_QUEUED:` guards candidate launching. Because `settle_resting_automatic` with `allow_work=False` only settles G26 (yielding `FAILED`) or G36 (yielding `CANCELLED` or `TIMED_OUT`) and returns all other resting states untouched without transitioning to `CANDIDATE_QUEUED`, the check `allow_work and` in the dispatcher is redundant defence-in-depth, ensuring that even if an unexpected state were returned, candidate execution would never be triggered.
2. **F3 Stored ID Grammar and Allowlist:** The allowlist `not unicodedata.normalize("NFKC", value).isascii()` in `automatic_review.py:38` (`src/a2-src.diff:38`) intentionally marks all non-ASCII identities after NFKC as reserved. As noted in `notes/task-file.md:114`, because durable store reviewer IDs conform to ASCII grammar (`[A-Za-z0-9][A-Za-z0-9._:-]{0,127}` in `correction_jobs._IDENTIFIER`), human reviewer IDs are strictly ASCII. This makes the non-ASCII reservation a robust, fail-closed defence-in-depth barrier against any lookalikes or homoglyphs without needing an exhaustive UTS #39 table.
3. **M2 Stale-ETag Guard Verification:** In `tests/unit/test_automatic_p3_lifecycle.py:465-500` (`src/a2-tests-docs.diff:465-500`), `test_a_stale_etag_during_delivery_re_reads_without_a_fallback_write` instruments `store.transition` to monitor calls with `expected_etag == state["stale_etag"]`. It verifies `assert stale_fallbacks == []`, proving that the stale-ETag guard prevents writing a fallback `FAILED`/`TIMED_OUT` state using the stale ETag and correctly allows the bounded re-read to resolve the state concurrently.

---

## Coverage table

| Item | Requirement & Area | Verification & Evidence | Status |
|---|---|---|---|
| **1** | **F1 fixed as a class:** On every startup refusal site in `recover()` (recovery bound and runnable snapshot), no work happens (no authorizer, no SAM, no grant minting, no candidate start); only no-work outcomes settle (candidate-review rest via G26, stopped or past-deadline via G36); plan-review and route-authorization rests stay untouched and are logged; new tests use a real counting authorizer without stubbing settle; normal startup behaviour unchanged. | Verified in `correction_jobs_api.py:411, 437, 485, 508-515` and `correction_runtime.py:1430-1463` (`src/a2-src.diff:55-163`). Both `CorrectionJobLimitError` sites (`recover_interrupted` at line 411 and `runnable_jobs` at line 437) invoke `_settle_resting_automatic_locked(allow_work=False)`. `settle_resting_automatic` only executes G26 exit or cancelled/deadline G36 exit when `allow_work=False`; plan-review and route-authorization rests log `automatic_rest_deferred_startup_refused` at WARNING level and return the job untouched. Normal startup passes `allow_work=True` and proceeds as before. Verified by `test_a_refused_startup_runs_no_authorizer_and_defers_the_work_rests` with a real counting authorizer (`assert attempts == []`, `assert started == []`, rests untouched) and `test_only_a_startup_that_is_not_refused_authorizes_and_starts_candidates` parametrized over `["recovery", "runnable", "none"]` (`src/a2-tests-docs.diff:297-458`). | **PASS** |
| **2** | **F2:** `job_deadline_exceeded` prepended only when the job deadline expired or the gate is not a deadline gate; test both candidate-timeout and candidate-unavailable exits with far job deadline. | Verified in `automatic_review.py:796-797` (`src/a2-src.diff:43-52`): `if current.deadline_expired or not gate.deadline: reasons = _unique((JOB_DEADLINE_EXCEEDED, *reasons))`. Tested for candidate-unavailable exit in `test_a_candidate_window_shorter_than_the_cleanup_budget_times_out` (`assert record["reason_codes"] == ["candidate_deadline_unavailable"]`) and `test_a_window_that_closes_after_a_candidate_returns_it_unverified` (`"job_deadline_exceeded" not in record["reason_codes"]`). Tested for candidate-timeout in `test_in_run_deadline_without_a_candidate_times_out_in_every_mode` (`assert record["reason_codes"] == ["candidate_deadline_exceeded"]`) and `test_in_run_deadline_returns_the_earlier_candidate_unverified` (`assert "job_deadline_exceeded" not in record["reason_codes"]`) (`src/a2-tests-docs.diff:60-87, 139`). | **PASS** |
| **3** | **F3:** Any reviewer id not pure ASCII after NFKC is reserved; no ASCII false positive on ordinary ids; Hypothesis property real. | Verified in `automatic_review.py:38-41` (`src/a2-src.diff:38-41`): `if not unicodedata.normalize("NFKC", value).isascii(): return True`. Tested against all 10 Claude a1 probe spellings (Cyrillic Te, Greek Tau/Mu/Epsilon, Cyrillic Em, Hangul filler, Braille blank, hair space, modifier minus, hyphen bullet) in `test_the_reviewed_f3_probe_spellings_are_reserved` (`src/a2-tests-docs.diff:200-217`). Real Hypothesis property tests added: `test_property_any_non_ascii_insertion_makes_an_identity_reserved` (`@given` with `NON_ASCII_CHARACTERS`), `test_property_an_ascii_control_character_never_unreserves_a_reserved_spelling`, and `test_property_ordinary_ascii_identities_stay_unreserved` (`assert not is_reserved_reviewer_id(value)` for `ORDINARY_ASCII` and prefixed variants) (`src/a2-tests-docs.diff:219-265`). | **PASS** |
| **4** | **F5 and F6 tests, and kept stale-ETag guard test:** F5 window test and F6 single-log test assert what they claim; kept stale-ETag guard test distinguishes the guard. | Verified in `tests/unit/test_automatic_p3_lifecycle.py`: (a) F5 tracked test `test_a_window_that_closes_after_a_candidate_returns_it_unverified` (`src/a2-tests-docs.diff:89-141`) sets deadline 3 s, cleanup 1 s, and injects 2.2 s persist sleep, proving the window closes and returns candidate index 0 as `completed_unverified` via G37 with `candidate_deadline_unavailable` without dispatching route1. (b) F6 test `test_the_automatic_recovery_loop_logs_its_own_conflicted_settlement` (`src/a2-tests-docs.diff:148-176`) triggers `CorrectionJobLimitError` before the main loop, asserting exactly one `automatic_recovery_conflict_unsettled` event from the automatic loop (`assert [record.job_id for record in events] == ["p3-f6-auto"]`), killing mutant M1. (c) Kept stale-ETag test `test_a_stale_etag_during_delivery_re_reads_without_a_fallback_write` (`src/a2-tests-docs.diff:465-500`) asserts `stale_fallbacks == []` and job settles `CANCELLED` via re-read, distinguishing the re-raise from the fallback write and killing mutant M2. | **PASS** |
| **5** | **Docs consistent with code & no regression in changed lines:** Docs (N075, implementation notes) consistent with code; no regression in changed lines. | Verified in `docs/note/N075-automatic-mode-gate-map.md:9-16` and `implementation-notes.md:28-29` (`src/a2-tests-docs.diff:1-32`). N075 row 68 corrected: non-automatic deadline ends `TIMED_OUT` (fixing F4). N075 and `implementation-notes.md` updated to document G37 reason handling, the F3 ASCII allowlist, and the N3 PM decision (settling only no-work rests, logging deferred rests). All modified source lines in `automatic_review.py`, `correction_jobs_api.py`, and `correction_runtime.py` were inspected; no type regressions, unhandled exceptions, or unintended behavioral drifts introduced. | **PASS** |

---

## not_run

1. **No runtime commands executed:** In strict compliance with reviewer instructions ("run no commands unless the task says so"), no test suites, mutation scripts, or CLI commands (`pytest`, `mypy`, `ruff`) were executed in this environment.
2. **Author test execution accepted from logs/reports:** Test suite counts (1000 passed, 1 skipped over affected files; 80 passed on `test_automatic_p3_lifecycle.py`), mutant results (10 of 10 killed), and linter/formatter reports (`ruff format --check`, `ruff check`, `mypy src` clean across 227 files) were reviewed directly from `notes/task-file.md` and the diff files.
3. **No access to external/unlisted files:** Exactly the five named files were accessed. No `.secrets` paths, external networks, subagents, or unlisted workspace files were consulted or touched.

## PM triage (2026-10-10)
- PASS accepted; the sibling refusal site fix (runnable snapshot) is accepted as part of the F1 class fix. Ready to merge.
