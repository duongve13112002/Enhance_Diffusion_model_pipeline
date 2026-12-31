> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUTO-MODE a1 review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `671924b` against `3bc0e2f`. Verdict: **FAIL** (F1, F2 P2). No P0/P1; R-189 scope not widened; no relation, plural, placement, final-count or protected-evidence attestation minted.

## Findings
- **F1 (P2, reasoned): best-candidate ranking ignores the mandatory flag.** `automatic_review.py` `read_ranking` (about 332-356) and `defect_reasons` (about 239). `RequirementCheck` (`verification_contracts.py:61-66`) and the stored candidate summary (`_result_summary`) carry no mandatory flag; flags live only in the frozen request (`result_gate.py:223-226`). Rank 1 counts all satisfied checks, not mandatory ones (PM rule 4); `mandatory_requirement_violated` is emitted for an optional-only violation. Wrong outcome: a candidate with more optional passes but a violated mandatory check outranks one that satisfies more mandatory checks and is recorded as best (no false pass; outcome is `completed_unverified`). Siblings: drift and ordinal tie-breaks and technical-failure exclusion correct. Fix: persist frozen mandatory flags in the candidate summary, rank and report on them; test where optional and mandatory counts disagree.
- **F2 (P2, reproduced): reviewed-fork child is a human-wait state in automatic mode.** `correction_runtime.submit_reviewed_fork`, `correction_review_operator.fork_reviewed_child` (parent guard about 1575-1579). `submit()` freezes `candidate_review_mode` from the profile; `import_reviewed_fork` bypasses the mint. Probe: `FORK CHILD awaiting_plan_review automatic reviewed_fork_imported`; after a restart settle the child becomes `failed automatic_placement_attestation_unavailable` (G31; misleading reason). Operator-initiated only (fork parent AWAITING_PLAN_REVIEW with bundle, or legacy NEEDS_REVIEW). Fix: refuse reviewed-fork import under an automatic profile with a gate-specific reason (or freeze a non-automatic mode for fork children, or settle explicitly); tracked test.

## P3 (non-blocking)
- **F3:** minted record `expires_at` is the destination-rights expiry (`reviewed_authorizations.py:1217`, may be None); `scope_expires_at = min(..., job deadline)` is only reported in the REVIEWED_PLAN artifact; the test assertion is tautological. Coordinator deadline check enforces in practice. Fix: record `expires_at = min(destination expiry, job deadline)`.
- **F4:** a resting automatic job with `cancel_requested=1` is never settled (`automatic_resting_jobs` SQL excludes it; crash window between `request_cancel` and the CANCELLED transition).
- **F5:** cancel before the mint ends FAILED `automatic_authorization_refused` not CANCELLED; cancel during SAM ends FAILED `automatic_support_deadline_expired`; deadline before the mint ends FAILED not TIMED_OUT; `settle_automatic_exit` re-reads and uses a fresh etag (stale-etag guard of the human path gone); recovery of CANDIDATE_RUNNING/PLANNING with `cancel_requested` settles as completed_unverified or FAILED, not CANCELLED.
- **F6:** `settle_automatic_exit` can raise (`_placement_transition` `CorrectionJobConflictError` for COMPLETED_UNVERIFIED on a cancelled/expired placement child, `correction_jobs.py:1261-1262`); fallbacks retry the same transition so the job can stay CANDIDATE_RUNNING (legacy-automatic placement children only). New edges allow COMPLETED_UNVERIFIED from CANDIDATE_QUEUED, AWAITING_ROUTE_AUTHORIZATION, AWAITING_CANDIDATE_REVIEW with no store-level candidate-exists check.
- **F7:** reserved reviewer id `automatic-mode` guarded only in `register_human_reviewed_plan` (about 1022); unguarded in placement decision (about 2532, 2546), final-count attestation (about 2788), reviewed-fork `packet.reviewer_id` (about 1617, 1729); on placement accept the guard fires after storage. Authorization row `actor_id` is the job owner for both; distinction only in payload `reviewed_by` and REVIEWED_PLAN key; `auto-` prefix not reserved on the human path.

## Test adequacy
Authorization-scope property tests only the helper `automatic_route_bound`; `@settings(max_examples=40)` overrides the explore profile (about 15% of 258 combinations); mutants M2 (mint reuses any existing grant) and M3 (drop in-mint production-eligible check; config guard `config.py:6377-6380` still refuses) survived; no tracked test chains the real mint through `authorize_automatically` to CANDIDATE_QUEUED (probe shows it works); author-listed untested branches G04, G10, G18 non-pass, G21 durable, G33.

## Coverage
| Dimension | Result |
|---|---|
| Allowlist invariant | sound except F2; F4, F6 P3 |
| Authorization scope (R-189) | not widened; replay on another job fails; F3, F7 P3 |
| No minted attestations | sound |
| Outcomes | F1 P2; Q2 requirement conflict |
| Regression (always_review, policy_selectable, WP8 refusal) | sound |
| Evidence (hash scopes, goldens, four manifests) | sound; stale list below |
| Configuration audit | sound; no unclassified deployment literal found |
| Lifecycle | P3 only (F4-F6) |

## Stale evidence
Reports bound to the four changed manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` micro-batch and capacity-one, `qwen21_qualification` HTTP); anything bound to the old runtime config digests of the five changed profiles; in-flight job records with a different `config_sha256`.

## Views on Q1-Q6
Q1 `refuse` makes committed profiles inert (fail-closed, letter of R-189; user decides). Q2 ADD parents FAILED: fail-closed but R-163 unmet until a placement path exists (requirement conflict for the PM). Q3-Q6 fail-closed and acceptable.

## Commands
Via test_slot.py `-n 2`: 5 new modules 161 passed; Hypothesis explore with max_examples 400 in a copy 3 passed; hash scopes, golden, wp8_evaluation, config 362 passed; coordinator, jobs, runtime, jobs_api 341 passed 1 skipped; base `3bc0e2f` 9 failures (7 inherited, 2 copy-location artifacts). Mutants M1 killed, M2 and M3 survived.

## not_run
Full suite, live/GPU/H200, CI, author's mutants M4-M10, Ruff, mypy.
