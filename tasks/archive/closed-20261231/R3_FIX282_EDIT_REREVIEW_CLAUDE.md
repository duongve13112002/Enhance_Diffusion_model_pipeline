> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282-A attempt 2: delta re-review (opus-fix282-edit-rerev)

Reviewer: `opus-fix282-edit-rerev` (`opus-qa-high`), Claude Opus 5.5, effort high. Scope: `git diff 18146cae cf427eb7` (decision 112 step 4). Status: final.

**Verdict: RETURN.** Two blocking P2s:
- P3-6 is not fixed; the PM listed it as a required fix.
- The reference-overflow part of F4 is not fixed.

Both are the same class: a configured setting is silently ignored. F1-F3, F5-F7, P3-3, P3-4, Q4, Q1 and N084 are fixed. Q8 and I1 are acceptable as recorded.

## Findings

| ID | Sev | Where | Observed vs expected | Evidence | Minimal fix |
|---|---|---|---|---|---|
| RR1 (P3-6 unfixed) | P2, blocks | `candidate_coordinator.py:1513-1515` (`_eligible_routes` returns `self._routes[:1]` for placement jobs); `automatic_placement.py:228-229` (comment only) | **Fix list item 9:** "Wire the fallback chain into placement jobs, or refuse the configuration explicitly with a named reason. A configured fallback must never be silently ignored." **Attempt 2:** only adds a source comment and marks it "Verified" with an existing test (task file row P3-6). **Concrete case:** dev with the README:303-305 override `fallback_service_ids: [qwen-image-images-edit, sdxl-images-edit]`, plus `review.automatic_add` enabled. An automatic ADD job whose FLUX candidate fails ends at G10 `candidate_routes_exhausted`, and Qwen and SDXL are never tried. A non-ADD job on the same profile does fall back. No load-time refusal, no reason code, no config doc. `configs/README.md:73` documents the route-0 rule for F4 only. | reasoned, full path; code read | **Either:** refuse at load `review.automatic_add.enabled` with a non-empty `fallback_service_ids`, by a named error. **Or:** record a named reason (for example `automatic_add_fallback_not_applicable`) on route exhaustion of a placement job. Document it beside `fallback_service_ids` and in the automatic ADD section, and add a failure test. |
| RR2 (F4 "same root" unfixed) | P2, blocks | `reference_pass_execution.py:167` `rounds = effective_edit_rounds(...) if sequential else 1`; `:312` `retryable = sequential and ...`; `edit_rounds.py:76,79` unchanged | **Fix list item 4:** "Rounds apply in both modes". Round-1 F4 named the reference-overflow multipass ("same root") and the silent `sent_resize` exit, asking for rounds or at least `edit_round_scope_unsupported`. **Attempt 2:** the changed line 167 hard-codes 1 round for a non-sequential multipass, with no reason code. **Concrete case:** a profile with `references.multipass.enabled: true` (an operator override; it is off in every tracked profile) and `execution.max_edit_rounds: 2`. A request has more references than the route cap, and the last pass is violated only on its own requirement. It ends NOT_COMPLETED after one edit, with no round and no reason naming the skip. `_pass_retryable` is mode-agnostic, so the sequential logic already fits this case. `round_scope` still returns `None` silently when `sent_resize` is set. | reasoned, full path; code read | Drop the `sequential` gates at lines 167 and 312, so every multipass gets the rounds through `_pass_retryable`. Or record `edit_round_scope_unsupported` there and on the `sent_resize` exit. Add one test per case. |
| RR3 | P3 | `audit_service.py:490-497` | The deadline counts `elapsed` from the start of the audit, not from the start of the planning stage. If requirement planning used up part of `planning_timeout_seconds` first, a placement call can start and then be cut off by the stage timeout, instead of being refused as `placement_deadline_exceeded`. Fails closed, but under a less specific reason. | reasoned | Pass the stage start, or the remaining stage budget, into the audit. |
| RR4 | P3, residual | `add_counts.reading_supported` / `prompt_numerals_covered` | A span that carries a numeral may cite another noun's numeral. Example: "add 3 mugs next to the 5 plates", read as DELTA 5 with span "5 plates", is accepted. The coverage check runs only when some reading is digit-free. A deterministic layer cannot bind a numeral to its noun, and full coverage would refuse incidental numerals, so record this as a residual, not a fix. | reasoned | Residual note in N084 (VLM-trust boundary). |
| RR5 | P3 | `observation_audit.PlacementSession._admit_chunk` | For chunk replies, `forbidden_conflict`, anchor and scene fields are ignored, and the merged check uses the first reply's scene. Batches are sized by input bytes only. An oversized reply fails closed as `RESPONSE_INVALID`. | code read | Optional: compare the chunk's scene fields with the first reply's. |
| RR6 | P3 | `tasks/R3_FIX282_EDIT_TASK.md:270` | The hash table still lists `docs/note/N083-...`, a file that no longer exists after the rename. | grep | Update the row or mark it historical. |

## Listed findings

| Item | Status | Evidence |
|---|---|---|
| F1 (P1) count cross-check | Fixed | Probe `.tmp/rerev/p1.py` (deleted): `add 3 mugs` DELTA 50 with span `mugs` is unsupported, and UNQUANTIFIED 7 fails coverage. Still accepted: DELTA 3, ordinal `second mug`, `加两个杯子` DELTA 2. |
| F2 (P1) token anchoring | Fixed | `12`/`2`, `十一`/`十` and `1,200`/`200` are all refused. |
| F3 D4 chunking | Fixed | Non-final chunks have exactly 64 boxes, with the same reading and visible count, earlier boxes reserved and merged validation. Any refusal stops the kind; counts above 999 give `REPLY_BOUNDS`. The deadline is checked before every call. Mutant M1 killed. |
| F4 | Partly fixed | Sequential mode is fixed: same editor, from the failed candidate, and a lost present kind is not re-edited (mutant M3 killed). Reference-overflow multipass and the `sent_resize` exit are not (RR2). |
| F5 kind cap | Fixed | `vlm_reading` has no kind count. Kinds are batched by `max_placement_context_bytes`, with the `MAX_PLAN_KINDS` 64 ledger bound. |
| F6 hash scopes | Fixed | `test_evidence_hash_scopes.py` is in the focused run (below). |
| F7 regressions | Fixed | Focused run: 16866 passed, 1 failed. The failure is pre-existing at base: r3-gen-8gb example evidence pins are stale (see Tests). |
| P3-3 | Fixed | The correction runtime must state `execution.max_edit_rounds` (`config.py:7417`). The remaining `default=1` means rounds off, the conservative value. |
| P3-4 | Fixed | `configs/README.md` documents the rounds per profile. |
| Q4 deadline | Fixed | The check runs before every call, including the first. The constructor refuses `count_reading` without a budget. Mutant M2 killed. See RR3. |
| Q1, N084 | Fixed | N084 exists, and the index and links are updated. RR6 is a nit. |
| Q8 (283a) | Acceptable, blocked | `fallback_service_ids: []` on H200 is truthful and fails closed. The 283a routes are unqualified on H200, and automatic review refuses non-production routes at load. The config comment names the target chain (flux2-klein-4b, qwen-image-2.1, sdxl) as blocked. **What the config should state now:** keep `[]` with that comment, and have the PM record the blocker in `STATUS.md`. Ask the user to confirm the 283a reading: FLUX.2 as primary replacing SDXL, or SDXL primary with FLUX.2 and Qwen as fallbacks. Then set the list once the routes are qualified on H200. |
| P3-6 | **Not fixed** | RR1. |
| I1 `max_placements_per_audit` `le=1` | Real invariant, not a disguised cap | It now governs only the closed grammar and the human F4 path. Those have one placement group per audit, and their review and authorization artifacts bind a single group. The automatic `vlm_reading` path has no kind count, so decision 278 is not violated. `MAX_PLAN_KINDS` 64 and `COUNT_VALUE_MAX` 999 are protocol or parser bounds with named refusals. |

## Coverage of the riskiest new code

| Area | Result |
|---|---|
| Shared placement-call schedule (`PlacementSession`) | Live calls and replay use one schedule. A missing, extra or unparsable replay reply gives `PROPOSAL_INVALID`. The first refusal stops the session, and undecided kinds become `NOT_ATTEMPTED`, which maps to `PROPOSAL_INVALID`. Evidence requires `len(reply_payloads) == session.calls`. Clean. |
| Planning deadline | Before each call: `elapsed + (1+repairs)*timeout > budget` refuses by name and never starts the call. Clean, except RR3. |
| 64-box chunking | Merge is deterministic, in call order. Any chunk failure (status, changed reading or visible count, wrong box count) refuses the kind. Deadline-bounded. Clean, except RR5. |
| Sequential same-editor rounds | Kinds already present are kept: `_pass_retryable` requires every violated requirement to be owned by this pass. Auto-references give `edit_round_scope_unsupported`. `_re_edited` admits a `NOT_COMPLETED` entry only before the same `object_id`. Clean. |
| Hypothesis `--hypothesis-profile=explore` | `test_fix282_numerals.py`, `test_fix282_count_reading.py` and `test_fix282_bounds.py`: 114 passed. |

## Tests and mutants

Environment for every run: worktree `src`, import origin asserted, `test_slot.py`, `-n 2 -p no:cacheprovider`, basetemp under `.tmp/rerev/`.

- Focused regression run: the 244 test files that import the touched modules, plus `test_evidence_hash_scopes.py` and `test_json_depth.py`, with `tests/fixtures/*probe.py` excluded. Result: **1 failed, 16866 passed, 67 skipped** in 3145 s.
  - The one failure is `test_r3_gen_8gb_profile.py::test_example_differs_from_dev_only_in_the_documented_fields`.
  - It is **not a regression of this fix.** The differing items are only editor evidence pins (`runs/r3-gpu/20261011-200332/...` in dev, older runs in `configs/evaluation/r3-gen-8gb.example.yaml`).
  - dev was rebound at base `88ce3fad` (GPU batch 2) and the example was not. `git diff 88ce3fad cf427eb7` touches 0 `runs/` or `sha256` lines in either file.
  - The PM should rebind the example at integration. The rest of the F7 regression list is green.
- Mutants, run on scratch copies of `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts` and `tasks`, focused tests only:

| Mutant | Change | Tests run | Result |
|---|---|---|---|
| M1 | `_admit_chunk` ignores a changed reading | `test_fix282_chunking.py` | Killed: 1 failed (`test_a_bad_chunk_refuses_the_kind[changes0-…]`) |
| M2 | No planning-deadline check | The deadline test, against an unmutated control | Killed: `test_a_call_that_cannot_fit_the_planning_budget_is_refused_by_name` (`calls` 1 ≠ 0). The control passes it. |
| M3 | `_pass_retryable` drops the scope `issubset` check | `test_fix282_edit_rounds.py`, `test_reference_pass_execution.py`, against a control | Killed: `test_sequential_pass_that_loses_a_present_kind_is_not_re_edited` (4 ≠ 2 requests). The control passes 56 of 56. |

Scratch under `.tmp/rerev/` was deleted after the run.

Mutant-harness caveat: with basetemp outside the scratch copy, two store tests (`test_record_round_trip_keeps_single_kind_bytes`, `test_a_selection_the_record_cannot_hold_is_refused_by_name`) fail on project-root containment in the control as well. They are harness artifacts, not kills.

## not_run

- Ruff and mypy: the author ran them (decision 111), and I had no concrete suspicion.
- Full suite: the Ubuntu CI of the push owns it.
- GPU, live and provider tests: out of scope.
- No mutants beyond 3 (brief limit).
