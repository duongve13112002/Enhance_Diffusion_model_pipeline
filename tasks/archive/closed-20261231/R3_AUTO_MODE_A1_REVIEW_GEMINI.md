> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Static Review of R3-AUTO-MODE Attempt a1

## Opened Files
- `notes/a1-brief.md`
- `notes/R3_AUTO_MODE_TASK.md`
- `notes/a1-src.diff`
- `src/automatic_review.py`
- `src/candidate_coordinator.py`
- `src/correction_jobs.py`

## 1. Verdict
**FAIL** — While the automatic authorization minting is strictly scoped and candidate ranking correctly implements Rule 4, the state machine violates the allowlist invariant (Rule 1) across restart recovery for cancelled jobs (P1) and capacity-bounded restarts (P1), and improperly masks cancellation and deadline races during authorization minting into generic `FAILED` outcomes (P2).

## 2. Allowlist Invariant: Paths to Human-Wait States (`NEEDS_REVIEW`, `AWAITING_*`)
| File:Line | State Reached | Trigger / Path | Classification |
|---|---|---|---|
| `src/correction_jobs.py:2897` | `AWAITING_*` | Restart recovery with `cancel_requested = 1`. `automatic_resting_jobs` filters `AND cancel_requested = 0`. Skipped by `recover_interrupted` and `runnable_jobs`; job rests in `AWAITING_*` indefinitely. | Defect (P1) |
| `src/correction_jobs_api.py:1198-1200` | `AWAITING_*` | Dispatcher recovery capacity check: `len(runnable) + len(resting) > self._capacity` raises `CorrectionRuntimeAdmissionError`, aborting recovery and stranding resting automatic jobs. | Defect (P1) |
| `src/correction_jobs.py:2909` | `AWAITING_*` | Recovery count limit: if resting automatic rows exceed `max_recovery_jobs`, raises `CorrectionJobLimitError`, aborting recovery. | Defect (P2) |
| `src/correction_runtime.py:1205-1210` | `AWAITING_PLAN_REVIEW` | Transient state entered by all automatic jobs before mint. Crash or unhandled failure before `authorize_automatically` leaves job in this state until recovered. | Residual R5 |
| `src/correction_jobs.py:2897` | `NEEDS_REVIEW` | Legacy pre-change rows already in `NEEDS_REVIEW` are ignored by `automatic_resting_jobs` (which only selects `AWAITING_*`). | Residual R1 |
| `src/candidate_coordinator.py:436, 445, 830, 836, 864, 965` | `NEEDS_REVIEW` | Pre-a1 rows where `candidate_review_mode IS NULL`. `automatic_exits` evaluates `False`; store bypasses `_AUTOMATIC_FORBIDDEN_TARGETS` (`:1358`), entering `NEEDS_REVIEW`. | Residual R2 |
| `src/correction_jobs.py:3007` | `NEEDS_REVIEW` | Restart recovery of ambiguous work for legacy rows with `candidate_review_mode IS NULL` transitions directly to `NEEDS_REVIEW`. | Residual R2 |

## 3. Authorization Scope & Distinguishability
| Dimension | Constraint & Verification | Status |
|---|---|---|
| Route Chain Bound | `automatic_route_bound`: capped by `ordered_service_ids[:max_edit_rounds]` (`correction_review_operator.py:1493, 1546`). | Enforced |
| Non-Production Route | Pre-mint loop validates `production_eligible` and `not evaluation_only` (`:1550-1553`); config guard `:6377-6380`. | Enforced |
| Capability Bound | Uses exact declared `composition.route_capability_ids[service_id]` and re-validates via `_require_selected_route`. | Enforced |
| Expiry Bound | `scope_expires_at = min(expiries)` starting with `job.deadline_at` and destination rights expiry (`:1668, 1727`). | Enforced |
| Job / Plan / Config Binding | SHA-256 digest binds `job_id`, `service_id`, `capability_id`, review bundle SHA, and `config_sha256`. Store keys by `(job_id, service_id)`. | Enforced |
| Replay Prevention | Hash binding and store checks prevent replaying minted authorizations on any other job or route. | Enforced |
| Distinguishability | Minted records carry `reviewer_id = "automatic-mode"`, `auth_id = auto-*`, and `reviewed_plan["automatic"]`. Operator path explicitly rejects `reviewer_id == "automatic-mode"` unless internal `_AUTOMATIC_OPERATOR_KEY` is present (`:1426-1430`). Distinguishable everywhere. | Enforced |

## 4. Attestation Minting Check
| Attestation Type | Can Mint Automatically? | Implementation Evidence |
|---|---|---|
| Relation | **NO** | `evidence.relation_envelopes = ()` (`correction_review_operator.py:1663`); G32 refusal (`:1485`); G16 unverified delivery. |
| Plural | **NO** | `plural_candidates = {}` (`:1654`); `RegionSelection.ALL` triggers G29 `AUTOMATIC_PLURAL_APPROVAL_UNAVAILABLE` (`:1574`). |
| Placement | **NO** | `approved_placement_region_ids = frozenset()` (`:1657`); placement regions/child trigger G31 (`:1544, 1572`); G02 on ADD parent. |
| Final Count | **NO** | Never invoked by automatic runtime; coordinator pauses via G17 `PLACEMENT_FINAL_COUNT_REQUIRED` (`candidate_coordinator.py:760`). |
| Protected Evidence | **NO** (in profiles) | Committed profiles set `automatic_protected_evidence: refuse`, failing closed via G28 (`:1576`). Minting with empty masks requires explicit user setting `deployment_attests_no_masks`. |

## 5. Verification of `completed_unverified` and Ranking (Rule 4)
- **`completed_unverified` never carries a pass:** `write_disposition` raises `AutomaticReviewError` if `passed_automated_checks` is true on non-`COMPLETED` job (`automatic_review.py:532`). `settle_automatic_exit` hardcodes `passed_automated_checks = False` (`:632`).
- **Best-candidate ranking follows Rule 4:** `CandidateRanking.sort_key` orders by `(-satisfied_count, -satisfied_fraction, drift, ordinal)` (`:328-336`). Technical failures excluded (`:494`). Violated checks or failed preservation return `completed_unverified` with defect reasons (`:339-345, 611`).

## 6. Findings
| ID | Sev | File:Line | Input | Observed vs Expected | Bug Class | Minimal Fix |
|---|---|---|---|---|---|---|
| F01 | **P1** | `src/correction_jobs.py:2897` | Job in `AWAITING_*` with `cancel_requested = 1` on restart. | **Obs:** `AND cancel_requested = 0` skips job; never settled, rests in `AWAITING_*` indefinitely. **Exp:** Job transitions to `CANCELLED`. | State machine recovery omission | Query without `cancel_requested = 0`; in `settle_resting_automatic`, transition cancelled jobs to `CANCELLED`. |
| F02 | **P1** | `src/correction_jobs_api.py:1198-1200` | Recovery when `len(runnable) + len(resting) > capacity`. | **Obs:** Raises `CorrectionRuntimeAdmissionError`, aborting recovery and leaving resting jobs in `AWAITING_*`. **Exp:** Resting jobs settle without aborting restart. | Recovery admission overcounting | Settle terminal/unverified resting jobs before capacity admission check, or count only admitted queued jobs. |
| F03 | **P2** | `src/correction_runtime.py:1869-1885`, `src/correction_review_operator.py:1538` | Cancel requested or deadline expired during planning handoff to mint. | **Obs:** `register_automatic_plan` raises `OperatorReviewError`; caught as generic `Exception` at `:1874`, settling G36 to `FAILED` (`automatic_authorization_refused`). **Exp:** Cancel wins `CANCELLED` (`cancellation_acknowledged`); deadline wins `TIMED_OUT` (Brief hazard 6, H03). | Race condition / exception masking | In `authorize_automatically`, check `job.cancel_requested` and `job.deadline_expired` before/after authorizer call, transitioning to `CANCELLED` or `TIMED_OUT`. |
| F04 | **P2** | `src/candidate_coordinator.py:436, 805-847` | Job with `candidate_review_mode = NULL` evaluated under `review.mode: automatic`. | **Obs:** `automatic_exits` is `False`; coordinator falls through to lines 830, 836, 864 and enters `NEEDS_REVIEW`. **Exp:** Explicit resolution of whether pre-a1 rows adopt profile mode or remain manual. | Legacy mode ambiguity | Harmonize legacy row handling with profile fallback or document as immutable boundary. |

### Code Path Reasoning for F01 & F03
- **F01 Path:** Process crash leaves job in `AWAITING_PLAN_REVIEW` with `cancel_requested = 1`. On restart, `automatic_resting_jobs` executes SQL with `AND cancel_requested = 0`, returning empty. Neither `runnable_jobs` nor `recover_interrupted` covers `AWAITING_*`. Job remains in `AWAITING_PLAN_REVIEW` forever.
- **F03 Path:** Client requests cancel during `PLANNING` (`cancel_requested = 1`). Planning finishes; `_plan_then_authorize` calls `authorize_automatically`. At `correction_review_operator.py:1538`, `job.cancel_requested` raises `OperatorReviewError`. At `correction_runtime.py:1874`, `except Exception:` catches it and calls `settle_automatic_exit(G36, "automatic_authorization_refused")`. Job transitions to `FAILED` instead of `CANCELLED`.

## 7. Assessment of Open Questions Q1–Q6
| Question | Assessment | Fail-Closed? | Consistent with Brief? |
|---|---|---|---|
| **Q1 (Protected Evidence)** | Committed profiles set `refuse` and fail closed (G28). Requires explicit deployment opt-in `deployment_attests_no_masks`. | **Yes** | **Yes** (PM Rule 2) |
| **Q2 (ADD vs D148/R-163)** | ADD parent ends `FAILED` (G02) before candidate execution; placement child ends `completed_unverified` (G17). | **Yes** | **Yes** (PM Rules 2, 3) |
| **Q3 (SAM Selection)** | Proceeds only on exactly 1 detected candidate; 0, >1, or ALL end in terminal `FAILED` (G29/G30). | **Yes** | **Yes** (PM Rules 2, 3) |
| **Q4 (Global Pass Metric)** | Committed profiles use `completed_unverified_only` (G20) until metric calibration is qualified. | **Yes** | **Yes** (PM Rule 5, R-028) |
| **Q5 (WP8 Collapse)** | WP8 rejects automatic mode in validation; receipts retain distinct state/reason codes. | **Yes** | **Yes** (PM Rule 7) |
| **Q6 (Retry Policy)** | Advances to next route only on `NOT_COMPLETED`; ambiguous/error outcomes exit immediately. | **Yes** | **Yes** (PM Rules 1, 6) |

## 8. What Could Not Be Checked
1. Live SQLite transaction behavior and concurrency under WAL contention (no test/command execution permitted).
2. Live SAM segmentation model inference via Transformers `Sam3Model` (no GPU or model execution permitted).
3. Live test execution of Hypothesis property tests and targeted mutants (no command execution permitted).
4. Code in unlisted files (`result_gate.py`, `support_assembly.py`, `reviewed_authorizations.py`) not included in review scope.

## PM triage (merged with the Claude Sonnet review; overrides both where they differ)
- Section 5 ranking claim rejected: the ranking key has no mandatory flag (Sonnet F1, reasoned from `verification_contracts.py:61-66` and `result_gate.py:223-226`); F1 stands as P2.
- F01 (resting job with `cancel_requested=1` never settled) = Sonnet F4: accepted as **P2** (a crash window leaves an automatic job resting forever, violating rule 1; no authorization or data harm, so not P1).
- F02 (recovery capacity check aborts restart) and the `max_recovery_jobs` row: accepted as **P2 to reproduce** in a2 (reasoned only); same class as F01: recovery must settle every resting automatic job, bounded, without aborting.
- F03 (cancel or deadline masked as FAILED at the mint) = Sonnet F5: accepted as **P2** (concrete wrong terminal state: cancel must win CANCELLED, deadline TIMED_OUT).
- F04 (pre-a1 rows with `candidate_review_mode IS NULL`): not a defect; rows keep their frozen non-automatic mode (immutable boundary); a2 documents it and adds a regression test.