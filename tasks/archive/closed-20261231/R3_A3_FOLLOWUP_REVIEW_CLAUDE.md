> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3-FOLLOWUP a1: independent review (Claude Opus 5.5)

Agent review under user delegation. Delta `d44fb75..89be333` (one commit), worktree `.tmp/worktrees/r3-integration`. Single first review of the candidate (decision 112).

## Verdict

**PASS (no blocking finding).**
- R1 is fixed for the parent: the parent reason code, ETag and revoked flag stay unchanged.
- A real parent revocation or purge during a child call still refuses the child.
- The docstring is accurate. The rejection test is real (a reviewer mutant was killed).
- The eight inherited nodes pass with validators unchanged and the decision-148 gate exercised, not bypassed.
- **One new P3 (F1, reproduced):** the fix moved the false label from the parent to the child. A user cancellation of an in-flight child whose editor call fails is now recorded as `failed/auto_reference_authority_revoked` instead of `cancelled/cancellation_acknowledged`. The new tracked test asserts that label.

## Findings

### F1. P3 (non-blocking): a child's own cancellation is recorded as an authority revocation on the child (reproduced)

- **Bug class:** identity and binding / outcome labelling. This is the R1 class: a consumer-only refusal is written as rights-revocation evidence. Its target moved from the owner to the consumer.
- **Location:** `src/image_correction/correction_jobs.py:1992-1997` (`record_auto_reference_revocation(consumer)` in the failure branch of `auto_reference_use`) and `src/image_correction/candidate_coordinator.py:608-612`. The coordinator returns early on a terminal `auto_reference_authority_revoked`, which skips the cancel branch at 613.
- **Path:**
  1. `request_cancel_and_interrupt` sets `cancel_requested`, then calls `cancel_and_cleanup`, so the in-flight editor call fails.
  2. The post-error `check()` -> `_check_auto_reference_grant` -> `resolve` -> `resolve_placement` refuses a cancel-requested child (`reviewed_authorizations.py:525`).
  3. `record_auto_reference_revocation(child)` sets the child FAILED with reason `auto_reference_authority_revoked`.
  4. The coordinator returns that state.
  - For an ordinary job `resolve_placement` returns None, so the same cancellation ends CANCELLED.
- **Steps:** reviewer probe `test_probe_user_cancel_during_child_editor_call`.
  - It uses the tracked `inherited` fixture: real store, F4 and registry, with labelled editor doubles.
  - It monkeypatches `tests.unit.test_a3_synthesized_placement.release_to_transport` with a double that calls `runtime.request_cancel(child)` and then either raises or returns.
  - It then runs `runtime.run_candidates(child)`. The command and environment are given below.
- **Observed (new code):**
  - Failing editor call: `child=failed/auto_reference_authority_revoked`, parent unchanged.
  - Successful call with the same cancel (control): `child=cancelled/cancellation_acknowledged`.
- **Observed (pre-fix baseline, consumer forwarding removed in a copied tree):**
  - `parent=needs_review/auto_reference_authority_revoked`. This is R1.
  - `child=cancelled/cancellation_acknowledged`.
- **Expected:** parent unchanged and child `cancelled/cancellation_acknowledged`, the same as for an ordinary job and for the successful-call control.
- **Wrong outcome:**
  - The user cancelled, but the durable record of the job they acted on says FAILED because reference rights were revoked. No rights event happened.
  - The outcome depends on whether the aborted transport raised.
  - `test_child_own_editor_failure_never_revokes_parent[cancel_requested]` (`tests/unit/test_a3_synthesized_placement.py:477-478`) asserts this label.
  - The `[completed]` case also rewrites the reason on an already-terminal CANCELLED child.
- **Why P3:**
  - It is fail-closed. No authority is widened and no bytes are lost.
  - It is reachable only with `synthesize_absent_add` on, which is false in every tracked profile.
  - The parent-side harm from R1 is gone.
- **Minimal fix:**
  - In the failure branch, when `consumer_job_id` differs from the owner and no interrupt is propagating, re-raise `revoked` without recording. The coordinator then applies its ordered outcome: cancel, then deadline, then `authority_refused` -> FAILED revoked.
  - Keep the durable record for the interrupt path, where the coordinator does not transition.
  - Alternatively, record only when the owner-side check (`check_auto_reference_use(owner)` or parent material) fails.
  - Update the `[cancel_requested]` and `[completed]` expectations to the cancellation outcome, and keep the `editor_only` case.
- **Sibling sweep (probed or traced):**
  - A child deadline during a call: the watchdog cleanup fires before `publication.deadline_at`, so the check passes and the outcome is TIMED_OUT as before (traced).
  - A child claim or lineage change or a child authorization-margin expiry: these are real authority loss for the child, so the revoked label is acceptable.
  - A real parent revocation mid-call (probe): child FAILED revoked, `placement_parent_reference_revoked` True. Correct.
  - A real parent purge mid-call (probe): the purge returns `AutoReferencePurgeError` because the lease is held, purge state is `started`, and the child is refused. Correct.

## Non-blocking notes

- **N1. Parent-lease binding for 190c children is not directly tested.**
  - Reviewer mutant MX2 takes `_auto_reference_lease` on the consumer instead of the owner. It **survived** the whole A3 module (18 passed).
  - In practice a parent rights purge is still blocked, because the T11 cascade purges the child first and fails on the child's held lease.
  - Two cases are left uncovered: owner-lease exclusion of concurrent uses of one parent bundle, and a `job_ended` drain.
  - The line is unchanged in this delta, so this is a residual. Suggest one test that holds a child use and asserts that a parent purge (any reason) cannot complete.
- **N2.** `test_correction_runtime.py:1058-1062` now compares the routes with the configured `ordered_service_ids` instead of a hardcoded pair, and uses `routes[-1]` for SDXL.
  - This still proves the factory keeps the configured order. It is correct for the current three-route dev profile.
  - It no longer pins a specific order. This is acceptable because the test does not override the order.
- **N3.** The handoff reports cleanup as blocked. The PM must remove `.tmp/a3followup1` except `reports/`.

## Coverage table

| Dimension | Checked how | Result |
|---|---|---|
| R1 parent unchanged | Tracked test plus reviewer probe on new code; baseline probe on a pre-fix copy | Fixed: parent reason, ETag and revoked flag unchanged |
| Real parent revocation, purge, expiry, cancel, deadline still refuse | Tracked parametrized attacks (6) pass; reviewer probes for revocation and purge during a failing call | Refused; child FAILED revoked; parent flag/purge correct |
| Owner vs consumer binding | Trace of `bound_auto_reference_lease` -> `auto_reference_use`; `reference_job_id == authorization.job_id` for ordinary jobs (bundle owned by the job), so the default is unchanged | Lease and purge checks on owner; record on consumer |
| Sibling sweep (child failure -> parent writes) | grep of every `record_auto_reference_revocation`, `transition`, purge and cascade caller; coordinator 394/605-673 | No remaining child -> parent writer; F1 found on the consumer side |
| Docstring (item 2) | Checked against the `config.py:5986` validator, `auto_reference_stage.py:146-149` (guard), `auto_reference_synthesis.py:739` (review_required) and the 190c dispatch recheck | Accurate |
| Rejection retention test (item 3) | Ran the test; mutant MX1 (drop the `decision != accept` gate) | Killed: `assert not True` |
| Candidate override (item 4) | `config.py` diff is docstring-only; validator at 5791/5800; 1440 >= 1420; job 4560 covers planning + 3 x 1440 | No validator relaxed |
| Placement fixtures (item 4) | Read the fixture: real `fork_reviewed_child`, `registry.resolve` and `resolve_placement`; `support_assembly.py:706-726` gate still runs (READY on the timely path, hook-fired assertion kept) | Gate exercised, not bypassed; no assertion weakened |
| Lifecycle/cleanup | Module fixture closes the runtime in `finally`; MonkeyPatch context scoped | OK |
| Config audit | Handoff table; no setting changed; literal classes plausible | OK (no new setting) |
| Security/secrets | Delta touches no credential path | N/A |
| Ruff/mypy | Not rerun (no concrete suspicion; decision 111) | not_run |

## Tests, probes and mutants (CPU, unit/mock_contract; labelled doubles)

Environment for all runs:
- Interpreter: canonical `.venv` Python through `test_slot.py`.
- Environment variables: `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`; `ANTHROPIC_BASE_URL` removed.
- Paths: `-o pythonpath=<src>`, TEMP/TMP/basetemp under `.tmp/a3fu-review`, `-X faulthandler`, `-n 0`.
- A reviewer plugin asserted the `image_correction` origin.

| Run | Source | Result |
|---|---|---|
| `tests/unit/test_a3_synthesized_placement.py`, `tests/unit/test_support_deadline_completion.py`, `test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values` | worktree `src` | **37 passed**, 275.9 s |
| Reviewer probes (4: cancel x {fail, ok}, parent revoked or purged mid-call) | worktree `src` | 3 passed, 1 failed = F1 reproduced |
| Cancel probes (2) | pre-fix copy | Shows R1 on the parent and the correct CANCELLED child |
| MX1: drop the rejection gate in `retain_placement_parent_references` | copy | Killed by the new rejection test |
| MX2: lease on the consumer instead of the owner | copy | **Survived** the A3 module (18 passed), N1 |

not_run:
- Author's affected selection (`test_correction_jobs`, `test_auto_reference_revocation`, `test_auto_reference_use_guard`): unchanged targets; the author's run is on the same bytes.
- Ruff and mypy: run by the author; no suspicion.
- Full suite, CI and Linux: out of scope.
- Hypothesis explore profile: no grammar or binding property changed.

All reviewer scratch (`.tmp/a3fu-review`) was deleted after the runs.
