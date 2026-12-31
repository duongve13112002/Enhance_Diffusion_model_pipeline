> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUTO-MODE a2 delta review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `f9b4af1` against `5e0e864` (copies from an explicit directory allowlist; Gemini review not read). Verdict: **PASS** (no P0-P2; seven P3 notes).

## PM lead: `except CorrectionJobConflictError: continue` in `_recover_automatic_ambiguous`
Clean for the resting-job claim: it covers only `PLANNING` and `CANDIDATE_RUNNING` (interrupted work); resting `AWAITING_*` jobs go through `_settle_resting_automatic_locked`, which does not swallow errors (failures go to `record_background_failure`, bounded 3-attempt re-read). Injected always-conflict settler (probe on a copy): both rows stayed non-terminal after `recover_interrupted`, no startup abort, no double dispatch; the next restart with the real settler took them to `failed`. A persistent conflict leaves an ownerless non-terminal job until the next restart and logs nothing; no realistic trigger found (recovery runs under the dispatcher lock before the API serves). Reproduced (injected) -> N1.

## P3 notes
| ID | file:line | Observed vs expected | Class / sweep | Minimal fix | Evidence |
|---|---|---|---|---|---|
| N1 | `correction_jobs.py` `_recover_automatic_ambiguous` | silent skip on conflict (above) | silent skip in recovery; resting form clean | log it, or settle via `record_background_failure` | reproduced (injected) |
| N2 | `automatic_review.py:is_reserved_reviewer_id`, `correction_review_operator.py:466,927` | free-text `reviewer_id` (1-128 chars); NFKC, strip, casefold covered, format characters not (U+200B, U+00AD, Cyrillic homoglyph, U+202E probed) | namespace closed by a normalisation subset | refuse Cc/Cf (or ASCII identifier grammar) before the reserved test | reproduced |
| N3 | `correction_jobs_api.py:424-435`, `correction_jobs.py:2973` | `recover()` runs `recover_interrupted` first; more non-automatic interrupted rows than `max_recovery_jobs` raise `CorrectionJobLimitError` before any resting automatic job settles (loud) | human-queue bound before the must-drain set (F02 class, mixed backlog) | settle resting automatic jobs first, or catch the bound error | reasoned |
| N4 | `automatic_review.py:703-714` | expired deadline + hard-refusal gate (G15, G21, G34) ends `FAILED`; with a deliverable candidate `completed_unverified`; brief said `TIMED_OUT` | design choice | PM decision | reasoned |
| N5 | `candidate_coordinator.py:466-472, 680-686` (unchanged) | loop-top and in-run deadline exits end `TIMED_OUT` even with a deliverable candidate from an earlier route; settler would give `completed_unverified` | inconsistent precedence | route both exits through `settle_automatic_exit` | reasoned |
| N6 | `correction_jobs.py:1262-1263`, `automatic_review.py:_settle_once` | only `CorrectionJobConflictError` triggers the F6 fallback; `CorrectionJobStoreError` from `_placement_transition` propagates (only pre-existing placement-child rows exposed) | narrow exception handling | widen the catch to `CorrectionJobStoreError` | reasoned |
| N7 | `correction_pipeline.py:2215` | `frozen_registries` set for every mode in the in-memory result JSON; only the stored summary is mode-gated (`candidate_coordinator.py:2203`); public API returns `_receipt(result)` | claim wider than verified | gate the field on mode, or reword the claim | reasoned |

## Fix-list verification
| Item | Result |
|---|---|
| F1 ranking | fixed (`_frozen_flags` ties reports to frozen registries; mandatory count then fraction; report without registries excluded; ci and explore properties pass) |
| F2 reviewed forks | fixed as a class (fork, submit, import, placement fork, mint G36/G31, restart); frozen mode from the profile |
| F02/F01 resting jobs | fixed (cursor keyset scan incl. cancel-requested; capacity counts non-automatic only; once per job); N1, N3 |
| F03 cancel/deadline | verified by AST: 19 `_automatic_exit` calls with `expected_etag` + 2 runtime `settle_automatic_exit` = 21; other 13 runtime sites use the bounded re-read that re-decides cancel first; no missed site; N4, N5 |
| F3 grant expiry | fixed (`automatic_grant_expiry` single rule) |
| F6 store guard | fixed (`(1, 1, 0)` at `next_index`); N6 |
| F7 reserved ids | fixed on five paths; N2 |
| F04 boundary | documented and tested (`= 'automatic'` filters) |
| M2/M3, chained mint, literals | present and passing; caps removed; G33 not_run (no emission site) |

## Invariants
- Allowlist: an automatic job rests only in `AWAITING_PLAN_REVIEW` between planning and the mint; restart settles it; races, cancel during settle, deadline during mint, restart mid-batch hold; the store refuses human-state targets.
- R-192: `deployment_attests_no_masks` recorded with `config_sha256` in `REVIEWED_PLAN["automatic"]`; read from validated configuration; `refuse` raises G28 before SAM spend; `protected_masks=()` only under the declaration.
- R-189: not widened; foreign existing grant refused (G36); no relation, plural, placement or final-count attestation minted.
- Regression: the four a1-era test edits change fixtures only; assertions unchanged.
- Config: five profile diffs are one line each; five golden pins changed only for that line.
- Stale evidence: eight evidence-hashed modules changed; reports bound to `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` (micro-batch, capacity-one), `qwen21_qualification`; runtime digests of the five automatic profiles; in-flight jobs with another `config_sha256`. `test_evidence_hash_scopes.py` passes.

## Pre-existing errors
`test_reviewed_placement_store.py` 38 setup errors reproduce on `5e0e864`: the test stubs `image_correction.reviewed_placement` without `PendingPlacementEvidence` (`:59, :92`); the import is reached when a terminal `transition()` runs `_purge_auto_references_at_job_end` via `correction_gate` and `auto_reference_stage.py:97`. Not caused by a1 (files unchanged since `3bc0e2f`).

## Commands (slot limiter, `-n 2`)
Seven automatic modules: 304 passed. Hash scopes, golden, reviewed authorizations, production, wp12 profiles, review operator, jobs API, runtime: 441 passed, 22 skipped (profiles without an editor section). `--hypothesis-profile=explore` on ranking, mint, coordinator properties: 101 passed. Reviewer mutants M1 (guard `retained[0] != 1`), M2 (`current.candidate_index`), M3 (pre-mint deadline check dropped): all killed.

## not_run
Full suite, ruff, mypy; author mutants and M2/M3 replays; live, GPU, CI; `3bc0e2f` run of the pre-existing errors; exhaustive check of non-API consumers of the result JSON (N7).
