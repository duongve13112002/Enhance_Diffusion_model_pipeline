> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282-A attempt 3: delta re-review (opus-fix282-edit-rerev3)

Reviewer: `opus-fix282-edit-rerev3` (`opus-qa-high`), Claude Opus 5.5, effort high. Scope: `git diff cf427eb7 5dd47f66` (decision 112 step 4, last round of the chain). Status: final.

**Verdict: ACCEPT.** RR1 and RR2 are fixed, with no silent skip left on any round path. RR5 and RR6 are fixed. There is no regression in the changed lines. No P0-P2 finding remains.

The remaining items are P3 and are listed below with their fail-closed status. RR4 is **not** deterministically fail-closed. The PM must record it as an open residual and must not record it as fail-closed (R3-1).

## Findings

| ID | Sev | Where | Observed vs expected | Evidence | Fails closed? | Minimal fix |
|---|---|---|---|---|---|---|
| R3-1 (RR4 residual, wording) | P3, residual, unchanged code | `add_counts.reading_supported` (l.221), `observation_audit._cross_kind_refusal` (l.4144); N084 RR4 bullet | **Wrong example in N084.** "add 2 cups and 3 plates", read as 3 cups, is in fact refused: both readings cite `3 plates`, `spans_overlap` is True, so the kinds get `TARGET_AMBIGUOUS`. **Real gaps:** (a) the swapped form: cups reads `3 plates` (value 3) and plates reads `2 cups` (value 2). Both readings are supported and the spans do not overlap, so both are accepted. (b) A single kind citing a context numeral: "add 3 mugs next to the 5 plates", read as DELTA 5. The final count binds to the read value (`automatic_placement.py:592`). The only backstop is the visual check of the plan requirements. | probe `.tmp/rerev3` (deleted): `reading_supported(DELTA 3, "3 plates", "add 2 cups and 3 plates")` = True, `spans_overlap` = True, context case = True | **No.** It depends on the VLM verifier. Only the overlapping-span sibling is refused deterministically. | Fix the N084 example and record it as an open VLM-trust residual. Possible follow-up, not verified: require each reading's span to lie inside its own kind's ledger source span. That check is language-neutral. |
| R3-2 | P3, note | `candidate_coordinator.py:1482-1488`; the human-mode `NEEDS_REVIEW` transitions at l.463 and l.582 | In automatic mode, a placement job's primary-route failure settles to `FAILED` or `COMPLETED_UNVERIFIED`, and the disposition names `fallback_not_applicable_to_placement`. It never reaches a human review state (R3-AUTO-MODE; the existing test `..._ends_terminal_not_in_review`). In human mode, the named code appears only on the `CANDIDATE_RUNNING` timeline event. The `NEEDS_REVIEW` event says `candidate_routes_exhausted`. | code read | Yes. The job is terminal or in review, and the code is named. | None needed. **PM question:** if "goes to review" in 287a means a human review state for automatic ADD, that conflicts with R3-AUTO-MODE and needs the user's call. |
| R3-3 | P3, wording | `edit_rounds.py:212-214`, `reference_pass_execution.py:407-409` | A whole-request failure on the last allowed round is named `edit_round_scope_unsupported`, not `edit_rounds_exhausted`. It is documented as such in `docs/editors.md`. | code read | Yes. It is `NOT_COMPLETED`, with a named reason. | Optional. |
| RR3 | P3, residual | `audit_service.py:490-497` (unchanged) | The task file's claim is accurate in effect. An overrun counted from the audit start refuses as `placement_deadline_exceeded`. An overrun that this check cannot see is cut off by the planning stage timeout under a less specific reason. | code read | **Yes.** | As recorded. |

## Listed findings

| Item | Status | Evidence |
|---|---|---|
| RR1 | Fixed | `_placement_route_note` fires only when `len(self._routes) > 1` and the job is a placement job. The note is set on both `CANDIDATE_RUNNING` transitions (l.553, l.1400) and appended in `_automatic_exit` (l.1482-1488). That covers every automatic exit, G10 and G09 included. Automatic gates never PROCEED, so a passing job never carries the note. `transition` overwrites `reason_code` on each state change (`correction_jobs.py:1398`), so the note never leaks into a later state. `correction_runtime.py:1492` reads it only for `AWAITING_CANDIDATE_REVIEW`. No contract enum constrains reason codes (grep). Docs: `config.py` docstring, `configs/README.md`, `docs/editors.md`, N084. Tests: 3 failure kinds plus 2 no-note controls. Mutant X3 killed. |
| RR2 | Fixed; the sweep is complete | Both `sequential` gates are removed. `_pass_retryable` and `_re_edited` (`correction_pipeline.py:637`) are mode-agnostic. Overflow passes come from the same `plan_reference_passes` and `objects_from_plan` as sequential passes (one entity per pass), so no new scope class appears. Every exit is named: `round_skip_reason` returns non-None for every retry-shaped result whose scope is inexact or resized, and for a multipass non-retryable pass it is never None (`retryable` is False exactly when the skip reason is non-None). `rg` over `src`: only two production `binding.runner` callers, `gemini_correction_route.py:525` and `openai_images_correction_route.py:621`. Both return multipass results directly, never through `run_edit_rounds`. Every `round_scope`, `round_skip_reason` and `retry_shaped` site matches the 11-item list in the task file. Mutants X1 and X2 killed. |
| RR5 | Fixed | A chunk's `forbidden_conflict` gives `CONFLICTS_WITH_NEGATION`. An `anchor_keep_index` or anchor-presence change gives `COUNT_INCONSISTENT`. Both refuse (fail closed). Scene jitter remains a documented residual. |
| RR6 | Fixed | Row 270 is marked historical. |

## Coverage

| Dimension | Result |
|---|---|
| Correctness and edge paths | Clean except R3-1 to R3-3 (P3) |
| Security and secrets | No secret-bearing code in the delta; `.secrets/` not touched |
| Evidence binding | Record bytes are unchanged; the note travels only in the timeline and disposition. The hash-scope test passed. |
| Configuration audit | Clean. No new setting. Three wire reason codes, correctly classed protocol-bound. |
| Lifecycle and cleanup | Not touched by the delta |
| Tests and docs | Clean; the docs match the code |

## Tests and mutants

Environment: canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src` (import origin asserted), `ANTHROPIC_*` unset, `test_slot.py`, `-n 2 -p no:cacheprovider`, basetemp under `.tmp/rerev3/`.

- **Focused run:** the 66 `test_*.py` files that import `edit_rounds`, `reference_pass_execution`, `candidate_coordinator`, `correction_pipeline` or `observation_audit` (`tests/fixtures/*probe.py` excluded; `test_json_depth.py` is among them), plus `test_evidence_hash_scopes.py`. Result: **7221 passed, 2 warnings in 1573.85 s**, exit 0.
- **Mutants:** run on a scratch copy of `src tests prompts configs contracts scripts tasks`, focused files only.

| Mutant | Change | Result |
|---|---|---|
| control | unmutated | 96 passed |
| X1 | `run_edit_rounds` in-loop exit drops the named skip | killed: `test_a_round_whose_scope_turns_inexact_names_the_skip[3]` |
| X2 | multipass non-retryable exit names a skip with rounds off (`rounds > 1` dropped) | killed: `test_sequential_pass_that_loses_a_present_kind_is_not_re_edited[1-sequential/overflow]` |
| X3 | placement note with a single route (`> 1` changed to `>= 1`) | killed: `test_no_fallback_note_without_a_fallback_or_a_placement[True]` |

## not_run

- Ruff and mypy: the author ran them (decision 111), and I had no concrete suspicion.
- Full suite: the Ubuntu CI of the push owns it.
- `--hypothesis-profile=explore`: the delta touches no grammar or parser.
- GPU, live VLM and provider tests: out of scope.
- Mutants beyond 3: the brief limit.

Scratch `.tmp/rerev3/` was deleted.
