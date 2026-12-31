> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX13: capped-job correction tests (CI 38924197690)

Requirements: R-261. Decision 410 (R3-SKIP-CAPPED `56f22ea6`). Base `4566eaa0`, branch `r3-ci-fix13-20261016`. Trivial; no Step 0.

## Cause

`test_a_capped_job_is_never_served_as_passed_after_a_verified_correction[n_incomplete|retrieval_unavailable|reference_not_assignable]` ran with the default `correct_when: not_passed`. Decision 410 skips correction for all-unliftable caps, so `corrector.calls` was empty (0 == 1). The product is right; the test assumed the old behaviour. Review miss of R3-SKIP-CAPPED (neighbour test not swept).

## Change (tests only, `tests/unit/test_generation_correction_caps.py`)

- `capped_job(..., correct_when)` builds settings via `corrected(correct_when=...)`.
- Invariant test now runs with `always`: correction runs, job is never `passed`.
- New twin `test_a_capped_job_skips_the_correction_under_not_passed_and_stays_unverified` (3 caps): status `skipped`, reason `correction_skipped_capped`, cap in `capped_by`, no corrector call, label `unverified`, no pass proof.

## Sweep

Grepped `corrector.calls`, `correct_when`, `caps`, `CAP_` in `tests/`. Files with correction expectations: caps (fixed), skip (already decision-410 aware), stage, lifecycle, deliverable, reference_verification_pipeline, config. Ran all except config (no job run) together: all pass, so the caps test is the only stale one.

## Checks

- `test_slot` pytest on caps, skip, stage, lifecycle, deliverable, reference_verification_pipeline: 216 passed.
- ruff check: All checks passed. `ruff format --check`: 1 file already formatted. flake8: clean.
- Mutants (scratch copy, removed): skip returns `None` always: KILLED; `capped_by` drops the cap: KILLED; invariant test switched back to `not_passed`: KILLED.
- Not run: full suite, GPU, network (per brief).

## Configuration audit

Configuration impact: `None`, test-only change; no runtime literal, default or setting touched. Classification of retained literals: `"always"` / `"not_passed"` = test-only.

## Labels

- Current status: fixed locally, uncommitted.
- Done: test fix, twin test, sweep, checks above.
- Next agent: PM commits and runs Ubuntu CI.
- Do not repeat: no product-code or allowlist change; the sweep is complete.
