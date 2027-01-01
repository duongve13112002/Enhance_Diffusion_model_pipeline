> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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
- **Problems, risks and remaining work:** (a1 claim corrected in Attempt 2, review F5: the unavailable-window deadline with an earlier candidate is reachable when persisting that candidate consumes the remaining window; it is now a tracked test.) The confusable table is a bounded subset of UTS #39: a spelling outside it (and outside NFKC folding) is not detected; the effect is limited to a person being allowed an id that merely resembles the reserved prefix (residual, recorded; the table can be extended without a setting). No live evidence; all tests are CPU unit tests.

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

## Attempt 2 (fix review findings; Sonnet 5.5 `sonnet-implementer-high`, effort high)

Reviews: `R3_AUTO_MODE_P3_A1_REVIEW_CLAUDE.md` (FAIL, F1 P2; F2-F6 P3), `R3_AUTO_MODE_P3_A1_REVIEW_GEMINI.md` (PASS). User words: "Tui nghĩ để default bật nha tại tui muốn service tự automation á"; "Trả ảnh tốt nhất, gắn nhãn chưa xác minh". Requirements R-070, R-071, R-072, R-160, R-205.

### Configuration impact (Attempt 2)

None. Gate selection, logging and a reserved-namespace comparison only. `allow_work` is an internal call parameter (refused startup yes/no), not a deployment setting; no model, path, device, concurrency, timeout, retry or lifecycle value is added or reinterpreted. Profile digests are untouched.

### Findings and fixes (class, sibling sweep)

| ID | Class and root cause | Fix | Sibling sweep | Tests |
|---|---|---|---|---|
| F1 P2 | Work after a refused startup: the recovery-bound refusal settled resting jobs through the full authorizer path. PM decision (conservative, reversible; pending user review): a refused startup settles only outcomes needing no work. | `settle_resting_automatic(job, *, allow_work=True)` in `correction_runtime.py`: with `allow_work=False` a candidate-review rest settles via G26, a stopped or past-deadline job via G36, any other rest (plan review, route authorization) is untouched and logged `automatic_rest_deferred_startup_refused` (job id, state). The dispatcher passes `allow_work=False` on both refusals. The `start_candidates` flag became `allow_work`. | The second refusal in `recover()` (runnable snapshot bound, `correction_jobs_api.py`) ran the same full settle and started candidates before raising: now `allow_work=runnable_error is None`. Other `raise` sites in `recover()` (capacity error) run after the settle on a non-refused startup. | `test_a_refused_startup_runs_no_authorizer_and_defers_the_work_rests` (real counting authorizer, no stub of the settle: zero calls, plan and route rests unchanged with equal ETags, deferred log for exactly those two, G26 / cancelled / late settled, no candidate started); `test_only_a_startup_that_is_not_refused_authorizes_and_starts_candidates[recovery,runnable,none]` (`authorize_automatically` is a labelled double of a successful mint; the settle is real). The a1 tests that asserted the authorizer ran, or stubbed `settle_resting_automatic`, are removed. |
| F2 P3 | Disposition evidence stated a fact that was false (`job_deadline_exceeded` when the job deadline was ahead). | `_settle_once` prepends it only when `current.deadline_expired or not gate.deadline`. | All G37 exits: loop top (expired, reason present), in-run timeout, window shorter than cleanup, window closed after a candidate (all reason absent). | Added assertions in the four existing G37 tests; `test_a_window_that_closes_after_a_candidate_returns_it_unverified`. A candidate-unavailable exit with a far job deadline is not constructible (settings require cleanup < candidate timeout), so "unavailable" is covered with the job deadline merely not yet expired. |
| F3 P3 | Denylist skeleton: lookalikes missed by case-fold-before-map and invisible letters. | Allowlist: `is_reserved_reviewer_id` returns True for any identity that is not pure ASCII after NFKC (stored ids are ASCII-only, `correction_jobs._IDENTIFIER`); ASCII identities keep the folded skeleton. The table is kept as defence in depth (comment updated). | Probe list of the review, Hypothesis over arbitrary non-ASCII insertions into reserved and ordinary bases, ASCII control characters (Cc) over reserved bases. | `test_the_reviewed_f3_probe_spellings_are_reserved` (10 rows), `test_property_any_non_ascii_insertion_makes_an_identity_reserved`, `test_property_an_ascii_control_character_never_unreserves_a_reserved_spelling`, `test_property_ordinary_ascii_identities_stay_unreserved`. The a1 assertion that a Cyrillic word is unreserved is inverted (`test_a_non_ascii_identity_is_reserved_even_when_it_resembles_nothing`). Residual: a legitimate non-ASCII reviewer id would now be refused as reserved; none can exist (store grammar). |
| F5 P3 | False claim "structurally unreachable". | Claim corrected above; reviewer probe tracked (deadline 3 s, cleanup 1 s, 2.2 s persist). | n/a | `test_a_window_that_closes_after_a_candidate_returns_it_unverified`: `completed_unverified`, `candidate_deadline_unavailable`, G37, candidate index 0, route 1 never dispatched. |
| F6 P3 | Test did not pin the change (main loop logged the same event). | New test where the whole-recovery bound raises before the main loop, so only the automatic loop can log. | n/a | `test_the_automatic_recovery_loop_logs_its_own_conflicted_settlement` (exactly one event). Kills a1 M1. |
| F4 P3 | Doc contradicted code. | N075 deadline row (non-automatic ends `TIMED_OUT`), N2 and N3 rows; `implementation-notes.md` N3 wording. | The same N075 rows were the only mentions. | docs |
| M2 note | Redundant-looking stale-ETag guard. | Kept; renamed test; the test now records that no FAILED/TIMED_OUT write uses the stale ETag. | n/a | `test_a_stale_etag_during_delivery_re_reads_without_a_fallback_write`; mutant M2 killed. |

### Configuration audit (Attempt 2)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `allow_work` (refused startup runs no work) | none (internal parameter; the refusal is the existing `max_recovery_jobs` bound) | n/a | n/a | the two F1 tests above | protocol-bound |
| log name `automatic_rest_deferred_startup_refused` | none | n/a | n/a | F1 test asserts the event, job ids and states | protocol-bound |
| gate `"G36"` / `AUTOMATIC_NOT_ATTEMPTED` in the no-work settle | none | `AUTOMATIC_GATES` allowlist | n/a | stopped and late jobs in the F1 test | protocol-bound |
| `unicodedata.normalize("NFKC", ...).isascii()` allowlist | none | stored-id grammar `[A-Za-z0-9][A-Za-z0-9._:-]{0,127}` | n/a | F3 probes and properties; mutant M6 | safety-bound |
| `current.deadline_expired or not gate.deadline` | none | n/a | n/a | F2 assertions; mutant M5 | protocol-bound |
| Test literals (2.2 s persist, 3 s deadline, 1 s cleanup, `chr()` code points) | none | n/a | n/a | n/a | test-only |

No literal is a `defect`; no ignored field; no hidden default.

### Mutants (Attempt 2; copied allowlist tree, `test_automatic_p3_lifecycle.py`, 2 workers)

| Mutant | Killed by |
|---|---|
| M1 automatic recovery-loop log removed | `test_the_automatic_recovery_loop_logs_its_own_conflicted_settlement` |
| M2 stale-ETag guard removed | `test_a_stale_etag_during_delivery_re_reads_without_a_fallback_write` |
| M3 recovery-bound refusal runs work | `test_a_refused_startup_runs_no_authorizer_and_defers_the_work_rests`, `test_only_a_startup_that_is_not_refused_...[recovery]` |
| M4 runnable-bound refusal runs work | `test_only_a_startup_that_is_not_refused_...[runnable]` |
| M5 job-deadline reason always prepended | `test_a_candidate_window_shorter_than_the_cleanup_budget_times_out[automatic]` |
| M6 non-ASCII early return removed | `test_the_reviewed_f3_probe_spellings_are_reserved` |
| M7 stopped or late rest not settled without work | `test_a_refused_startup_runs_no_authorizer_and_defers_the_work_rests` |
| M8 deferred rest not logged | same test |
| M9 no-work branch calls the authorizer | same test and `[runnable]` |
| M10 control characters kept in the skeleton | `test_property_an_ascii_control_character_never_unreserves_a_reserved_spelling` |

Equivalent by construction (not a mutant row): the dispatcher's `allow_work and` start condition is defence in depth, because the no-work settle can no longer return `CANDIDATE_QUEUED`.

### Checks (Attempt 2)

- Delta tests through the slot limiter (`-n 2`): the 17 a1 affected files plus `test_correction_runtime.py`: 1000 passed, 1 skipped (directory links unavailable on this host). `test_automatic_p3_lifecycle.py` alone: 80 passed.
- `ruff format --check` on the four changed source/test files: `4 files already formatted` (after one `ruff format` of the test file); `ruff check`: `All checks passed!`; `mypy src`: `Success: no issues found in 227 source files`.
- `not_run`: `test_auto_reference_*` (unchanged), full suite (CI owns it), live/GPU/provider paths, Windows plus Ubuntu CI.

### Handoff (Attempt 2)

- **Current status:** TESTING complete, REVIEWING next; changes uncommitted in the worktree.
- **What was already done:** all fix-list items 1-7 with tests, mutants and checks above; scratch removed except this file.
- **What the next agent must do:** re-review the delta only (F1 no-work path and its sibling at the runnable refusal, F2 condition, F3 allowlist, new tests); the PM logs the F1 decision as pending user review and commits.
- **What must not be repeated:** the 17-file affected run and the 10 mutants on these bytes; ruff/mypy.