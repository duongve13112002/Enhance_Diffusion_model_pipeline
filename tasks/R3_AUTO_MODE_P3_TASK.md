# R3-AUTO-MODE P3 follow-up a1

## Task brief

- **Task name:** R3-AUTO-MODE P3 follow-up a1 (native-only resolution pins, deadline exits, N1-N7, A2 fixture, reference refusals)
- **Responsible role:** Developer
- **Task difficulty and assigned model:** Claude Code, Sonnet 5.5, `sonnet-implementer-high`
- **Reasoning effort and reason:** default of the agent definition; lifecycle and gate logic over several modules
- **Preloaded skills:** `config-audit`, `handoff-report`
- **Objective:** requirements R-190, R-205, R-192, R-025, R-172: pin the PM merge resolution `cddbb1a` with tracked tests, move automatic deadline exits through the settler, close N1-N3 and N5-N7, fix the A2 fixture, end reference refusals terminally, classify literals, document once.
- **Scope and affected files:** worktree `.tmp/worktrees/r3-auto-p3` (branch `r3-auto-p3-20261009`, base r3-integration `0b2b79e`). Source: `automatic_review.py`, `candidate_coordinator.py`, `correction_jobs.py`, `correction_jobs_api.py`. Tests: new `test_automatic_native_resolution.py`, `test_automatic_p3_lifecycle.py`; changed `test_automatic_mint.py`, `test_automatic_mode.py`, `test_candidate_coordinator.py`, `test_semantic_default_a2.py`. Docs: N075 and its index row, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`.
- **Constraints:** no commit; PM-owned files untouched; no new setting (a fix needing one stops the task).
- **What must not be repeated:** the working-tree edit of unicode escapes (see lessons); full-suite runs (CI owns it).

### Research required before code

Where the store forbids automatic rests; how `route_ineligibility` decides; which reference codes `support_assembly` returns; which Unicode categories hide or fold characters. Answers are in the table below.

### Configuration impact

None. Only gate selection, terminal-state routing, reason codes and a reserved-namespace comparison change. No model, provider, path, device, concurrency, inference, timeout or lifecycle setting is added, read or reinterpreted; the job deadline is the existing per-job value. Profile digests are unchanged (`test_auto_reference_off_golden.py`: 11 passed, no pin recomputed).

## Completion report

- **Work completed:** every objective of the brief (1-7). Details per objective below.
- **Result and evidence:** 920 passed, 1 skipped (directory links unavailable on this host) over 17 affected files through the slot limiter (2 workers); golden pins 11 passed; ruff format/check and mypy clean (227 source files); 11 of 11 targeted mutants killed by the intended test.
- **Important changes and reasons:**
  1. Pins: `test_automatic_native_resolution.py` (15 tests): mint grants only eligible routes, ineligible cursor route gets no grant, all-ineligible chain refuses G34 and settles `FAILED` with the hard-refusal disposition, skip after a real attempt takes G25 (`completed_unverified`), a person cannot name a chain index (cursor binding), a lying prefilter cannot end the job from the mint guard, F2 (see below), N-b.
  2. F2: `_stored_scope_facts` returning `(None, None)` is fail-closed by test: no route is dispatched and the job ends `FAILED` at G09. No code change.
  3. N5 (R-205): new gate G37 (`AutomaticGate.deadline`) for the loop-top, `candidate_deadline_unavailable` and `candidate_deadline_exceeded` exits; deliverable candidate -> `completed_unverified`, none -> `TIMED_OUT`, hard refusal -> `FAILED`. Non-automatic path unchanged (tests for both).
  4. N1: the silent conflict skip during recovery logs `automatic_recovery_conflict_unsettled` (error) in both recovery loops.
  5. N2: `is_reserved_reviewer_id` compares a skeleton (NFKC, removal of categories Cf/Cc/Cs/Co/Cn/Mn/Me, dash categories and U+2212 folded to `-`, bounded confusable table) with `automatic-mode` and `auto-`. Hypothesis properties: format-character insertion, dash variants, table confusables, ordinary ids stay unreserved.
  6. N3: a `CorrectionJobLimitError` from `recover_interrupted` still settles resting automatic jobs (`start_candidates=False`), then re-raises: startup stays refused and automatic jobs are never parked behind the human bound.
  7. N6: the delivery fallback catches every `CorrectionJobStoreError` except a stale ETag (re-raised for the bounded re-read), falling back to `FAILED` `candidate_not_deliverable`.
  8. N7: `frozen_registries` is written only for the automatic mode (test: other modes carry `None`).
  9. A2 fixture: `[automatic-*]` rows moved to `policy_selectable`/`always_review` parents with the assertion unchanged; a new test proves an automatic parent refuses placement.
  10. Reference refusals (R-190): unsupported reference codes -> G34 `FAILED`, review codes -> G23 `FAILED` with the precise code kept via `extra_reasons`; N-b the global fact comes from the stored reviewed plan, the mint's source (test).
- **Problems, risks and remaining work:** the unavailable-window deadline with an earlier candidate is structurally unreachable (work deadline = deadline - shutdown budget), so only the no-candidate case is tested. The confusable table is a bounded subset of UTS #39: a spelling outside it (and outside NFKC folding) is not detected; the effect is limited to a person being allowed an id that merely resembles the reserved prefix (residual, recorded; the table can be extended without a setting). No live evidence; all tests are CPU unit tests.

### Research evidence

| Question | Source (file plus version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which transitions may an automatic job never rest in? | `src/image_correction/correction_jobs.py:505,512,1359` at base `0b2b79e` | raw | `_AUTOMATIC_FORBIDDEN_TARGETS` rejects NEEDS_REVIEW/AWAITING_* for automatic jobs; extras allow the settle paths | source-verified |
| When is a route ineligible? | `src/image_correction/deterministic_composite.py:229,256` | raw | only `pixel_exact`: uncertified native route, or composite route on a global edit; first eligible index starts at the cursor | source-verified |
| Which reference refusals exist? | `src/image_correction/support_assembly.py:1522,1524` and the codes asserted in `test_automatic_p3_lifecycle.py` | raw | `reference_rights_review` is NEEDS_REVIEW, `reference_role_unsupported` is UNSUPPORTED; a source-code test pins the code list | source-verified |
| Which characters hide or fold? | CPython 3.12.10 `unicodedata` (Unicode 15.0.0); UTS #39 confusables (summary) | summary | categories Cf/Cc/Cs/Co/Cn/Mn/Me render as nothing or combine; Pd plus U+2212 are dashes; script lookalikes need a table (NFKC does not fold them) | documented, experiment (Hypothesis 6.168.3 properties) |
| How do concurrent updates fail? | `automatic_review.py` `_settle_once`, ETag compare-and-set (reviewed in place) | raw | a stale ETag is the only refusal the caller can retry; any other store refusal leaves the row unchanged | source-verified |
| Existing gate map | [N075](../docs/note/N075-automatic-mode-gate-map.md) | reused | G01-G36 table extended with G37 and the P3 section | documented |

### Configuration audit

Retained literals in the changed paths (objective 6). `Configuration path` is `none` for every row: no setting exists or was added (see Configuration impact).

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `candidate_coordinator.py` ~484-488 gate `"G37"`, reason `"job_deadline_exceeded"` | none (job deadline is the existing per-job value) | `AUTOMATIC_GATES` allowlist; unknown gate raises | n/a | `test_a_candidate_window_shorter_than_the_cleanup_budget_times_out[automatic]` and the G37 deadline tests | protocol-bound |
| `candidate_coordinator.py` ~1155-1164 human review guards (`AWAITING_CANDIDATE_REVIEW`, "not human-reviewable", ACCEPT branch) | none | unchanged human path; error text is a wire message | n/a | existing `test_candidate_coordinator.py` review tests; human path stays bound to the cursor route (`test_automatic_native_resolution.py`) | protocol-bound |
| `correction_review_operator.py` ~1491 `reviewed_by=AUTOMATIC_REVIEWER_ID`, `reviewed=True`, `frozen=True` | none | reserved namespace compared by skeleton; same record schema as a human grant | n/a | N2 row table and Hypothesis properties | protocol-bound |
| `correction_review_operator.py` ~1354-1355 allowed states `AWAITING_PLAN_REVIEW`, `AWAITING_ROUTE_AUTHORIZATION` | none | state check before any mint | n/a | mint tests refuse other states | safety-bound (mint only before execution) |
| `correction_review_operator.py` ~1388-1389 `cloud_editor=route_uses_cloud_boundary(routes[cursor])` | `editor` routes of the validated profile | derived, no literal | existing profiles | cloud boundary tests of the mint (existing) | configurable (derived) |
| `automatic_review.py` `G37` row `deadline=True` | none | `AutomaticGate` dataclass | n/a | `test_automatic_mode.py` G01-G37 assertion | protocol-bound |
| `_MAX_SETTLE_ATTEMPTS = 3` | none | bounded ETag re-read | n/a | stale-ETag re-read test (ends CANCELLED) | safety-bound (bounded retry) |
| `_CONFUSABLE_CODE_POINTS`, `_INVISIBLE_CATEGORIES`, `_DASH_CATEGORY`, `_MINUS_SIGN` | none | reserved-namespace skeleton | n/a | N2 rows plus Hypothesis properties; mutant M6 | safety-bound (fail-closed reserved namespace) |
| `_reserved_skeleton` target strings `automatic-mode`, `auto-` | none | same prefix as `AUTOMATIC_REVIEWER_ID` | n/a | ordinary ids stay unreserved (property) | protocol-bound |
| `correction_jobs.py` log name `automatic_recovery_conflict_unsettled` | none | log event name | n/a | N1 log test | protocol-bound |
| Test literals (deadline seconds, lookalike `chr()` values, job ids) | none | n/a | n/a | n/a | test-only |

No literal is a `defect`; no ignored field; no hidden default.

### Mutants (targeted, copied allowlist tree, 2 workers, focused files only)

| Mutant | Killed by |
|---|---|
| M1 mint guard always receives the job | `test_the_mint_guard_never_ends_the_job_it_only_refuses` |
| M2 eligible prefilter dropped | `test_the_mint_skips_an_ineligible_cursor_route_and_grants_it_nothing` |
| M3 `gate.deadline` ignored | `test_a_candidate_window_shorter_than_the_cleanup_budget_times_out[automatic]` |
| M4 `frozen_registries` not gated | `test_frozen_registries_reach_only_an_automatic_result[None]` |
| M5 `start_candidates` ignored | `test_a_refused_startup_starts_no_candidate_work_but_a_normal_one_does[True]` |
| M6 Cf removed from invisible categories | `test_property_a_format_character_never_unreserves_a_reserved_spelling` and the ZWSP row |
| M7 G34/G25 swapped at the last-route backstop | `test_a_backstop_refusal_on_the_last_route_is_a_hard_refusal_for_an_automatic_job` |
| M8 `extra_reasons` dropped | `test_a_reference_review_refusal_ends_terminal_with_its_precise_reason[...]` |
| M9 mint refusal G34 -> G25 | `test_a_chain_nothing_can_serve_is_refused_g34_and_settles_failed` |
| M10 store-refusal catch reduced to re-raise | `test_a_store_refusal_of_the_delivery_falls_back_to_failed_never_rests[CorrectionJobIntegrityError]` |
| M11 limit error not settled | `test_the_human_bound_refusal_still_settles_the_resting_automatic_jobs` |

### Checks

- Tests: `tests/unit/test_automatic_{config,coordinator,dispatch,mint,mode,native_resolution,p3_lifecycle,ranking_and_store,recovery_and_stops}.py`, `test_correction_jobs.py`, `test_correction_jobs_api.py`, `test_native_only_routes.py`, `test_candidate_coordinator.py`, `test_semantic_default_a2.py`, `test_reviewed_fork.py`, `test_correction_review_operator.py`, `test_reviewed_placement.py`: 920 passed, 1 skipped; `test_auto_reference_off_golden.py`: 11 passed.
- `ruff format --check`, `ruff check`, `mypy`: clean.
- `not_run`: `test_auto_reference_use_guard.py`, `test_auto_reference_authority.py` (unchanged, per brief); full suite (CI owns it); any live, GPU or provider path; Windows plus Ubuntu CI.

## Handoff

- **Current status:** all objectives implemented and tested in the worktree, uncommitted; docs updated once (N075 and index, implementation notes, lessons).
- **What was already done:** the items above; scratch trees under the worktree `.tmp/auto-p3` removed except this task file's cited reports.
- **What the next agent must do:** review the delta (correctness of G37 against R-205, the N3 design, the N2 skeleton), then the PM commits and integrates; no profile digest was touched.
- **What must not be repeated:** the full affected-set run, the 11 mutants, and ruff/mypy on these bytes; do not write invisible or confusable characters as escapes through the editor tools.
