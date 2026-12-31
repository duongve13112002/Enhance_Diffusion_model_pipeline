> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUTO-MODE P3 a1 review (Claude Opus 5.5, opus-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `d6baef2` against `0b2b79e`. Verdict: **FAIL** (one P2). Second reviewer (Gemini): PASS, `.tmp/pm-state/auto-p3-review-gemini-20261009.md`.

## Findings
| ID | Sev | file:line | Bug class | Probe | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `correction_jobs_api.py:406-411`, `:485-511` -> `correction_runtime.py:1439-1451` -> `correction_review_operator.py:1424-1441` | Lifecycle: work runs after a refusal | `test_the_human_bound_refusal_still_settles_the_resting_automatic_jobs` asserts `attempts == ["p3-n3-rest"]`: the automatic authorizer (`register_automatic_plan` -> `preview_reviewed_support(..., sam_executor=...)`, then `authorize_registered_candidates`) runs during a refused startup | Observed: SAM inference and durable grant minting while startup is refused; minted jobs parked `candidate_queued` behind the bound. Expected: no work after the refusal, nothing parked. The sibling test stubs `settle_resting_automatic` and hides it | On the refused path settle only outcomes needing no work (`awaiting_candidate_review` via G26; cancelled or past-deadline via G36); leave plan-review and route-authorization rests untouched and log them (PM decision); add a counting-authorizer test asserting zero calls | reproduced |
| F2 | P3 | `automatic_review.py:792-794` | Inaccurate disposition evidence | automatic job, hanging route, 0.15 s candidate timeout, job deadline 120 s away | TIMED_OUT with `deadline_expired=False` but `reason_codes` start with `job_deadline_exceeded` (also for candidate-unavailable) | prepend only when `current.deadline_expired or not gate.deadline` | reproduced |
| F3 | P3 | `automatic_review.py:226-286` | Reserved-id skeleton misses uppercase lookalikes and invisible letters | `"AU"+chr(0x0422)+"O-x"`, Greek Tau/Mu/Epsilon, Cyrillic Em, `chr(0x3164)+"auto-1"`, Braille blank, hair space, U+02D7/U+2043 as dashes | all return False (case folding precedes the table); not exploitable (stored ids must be ASCII) | treat any id not ASCII after NFKC as reserved (allowlist), or map before folding incl. uppercase | reproduced |
| F4 | P3 | `docs/note/N075-automatic-mode-gate-map.md:68` | Doc contradicts code | vs `candidate_coordinator.py:490-495,612-617,740-745` | N075 says non-automatic keeps NEEDS_REVIEW at the deadline; code ends TIMED_OUT | fix doc | reasoned |
| F5 | P3 | `tasks/R3_AUTO_MODE_P3_TASK.md:38` | False claim, missing test | deadline 3 s, shutdown 1 s, route0 not-completed with 2.3 s persist | "structurally unreachable" case is reachable; ends correctly `completed_unverified`, `candidate_deadline_unavailable`, G37 | correct claim; track the probe as a test | reproduced |
| F6 | P3 | `tests/unit/test_automatic_p3_lifecycle.py:361-384` | Test does not pin the change | M1: remove log call in `_recover_automatic_ambiguous` | survives (main loop logs the same event) | test where the main loop's bound raises first, or one event per loop | reproduced |

## Notes
- N6 guard `fresh.etag != current.etag` is redundant (M2 survives; fallback write fails its own ETag check); test name overstates.
- F2 (Gemini a1 claim) "no route is dispatched" holds only without an authorization; with an unreadable stored payload the pipeline's own check refuses (tracked test covers it).
- Unchanged-code residual (R-205): legacy automatic job resting at `awaiting_route_authorization` past its first route with kept candidates and an expired deadline reaches G36 (`correction_runtime.py:1374-1382`) and ends TIMED_OUT instead of `completed_unverified`; pre-automatic data only; reasoned.
- `implementation-notes.md` "never starts work" depends on F1.

## Coverage
G37 vs R-205 clean (F2, F5 P3); hard refusal never `completed_unverified` clean; non-automatic unchanged clean; N3 F1; double settlement/stranding clean; N2 F3 (explore 14 passed); N6 clean (note); N1 F6; N7 clean; `cddbb1a` pins, G34/G25, A2 fixture clean; R-190 clean; configuration audit clean; docs F4; lifecycle/secrets clean apart from F1.

## Mutants and commands
M1 survived (F6), M2 survived (note). Delta tests (6 modules) 325 passed; explore 14 passed; probes 12 + 1 passed. not_run: ruff/mypy, `test_auto_reference_*`, `test_candidate_coordinator.py`, author's other modules, full suite, live paths.

## Lesson
A test that replaces the code under test with a stub (`settle_resting_automatic`) can hide the work the invariant forbids; N3 needs a test with the real authorizer counting calls.
