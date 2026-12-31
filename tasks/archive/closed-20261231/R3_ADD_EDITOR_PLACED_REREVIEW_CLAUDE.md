> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ADD-EDITOR-PLACED attempt 2 delta re-review (Claude, `opus-edplaced-rerev`)

Reviewer: Claude Opus 5.5, effort high (decision 112 step 4). Delta `308a4647..40f9fe22` (19 files; src: `deterministic_composite.py`, `candidate_coordinator.py`, `correction_review_operator.py`, `support_assembly.py`, `correction_production.py`).

**Verdict: ACCEPT.** F1 is fixed as a class. All round-1 P3s are addressed. There is no regression on the changed lines. One new P3 is nonblocking.

## Findings

| Id | Sev | Location | Evidence | Observed vs expected | Impact | Minimal fix |
|---|---|---|---|---|---|---|
| R1 | P3 | `candidate_coordinator.py:1155,1502` (`_automatic_unsupported_reason`); mirrors the attempt-1 operator code at `correction_review_operator.py:1466` | **reasoned**: `route_ineligibility(strategy=native, supports_pixel_exact=False, preservation_mode="pixel_exact", editor_placed=True, mask_free=True)` returns `pixel_exact_unsupported` (`deterministic_composite.py:261-271`). No config or support check refuses `pixel_exact` for an editor-placed job (grep of `config.py`, `support_assembly.py`). | An all-skip editor-placed chain whose refusals are `pixel_exact_unsupported` ends G34 with the reason `editor_placed_route_mask_bound`. Expected: the reason of the refusal that applied. | The label is wrong, but the operator and coordinator agree, the job is FAILED, and each skip record keeps the exact `refusal`. No pass and no permission change. | Use `EDITOR_PLACED_ROUTE_MASK_BOUND` only when every skip refusal is that code; otherwise use `candidate_route_unsupported`. Or refuse `pixel_exact` for editor-placed requests. A separate task is fine. |

## F1 class check

| Item | Result |
|---|---|
| One predicate | Clean. `route_ineligibility` now takes the required keywords `editor_placed` and `mask_free`, and checks mask-bound first, which keeps the old support order. Four call sites use it: the operator `_first_eligible_service_id` (`:2016-2036`, whose private `continue` is gone), the coordinator run-loop skip (`:516-523`), `first_eligible_route_index` / `require_current_route_authorization` (`:1301`, `:1406-1415`) and support `_preflight` (`:715-722`). The automatic mint loop (`correction_review_operator.py:1450-1466`) mints only routes the shared predicate passes, so the coordinator never needs an authorization for a skipped route. |
| Missing fact counts as mask-bound | Clean. `CandidateRoute.mask_free` and `CandidateRouteCallbacks.mask_free` default to `False` and are type-checked. In production, `mask_free` comes from the same `_load_route_capabilities` (`correction_production.py:310,377`) that the operator reads. An unreadable stored plan gives `editor_placed=False`: no skip, so the fail-closed G09 path or the backstop applies. |
| `_may_advance` backstop | Clean. The pixel-exact branch `codes == {PIXEL_EXACT_UNSUPPORTED}` is equivalent to the old `<=` over the old one-element set. The new branch admits the mask-bound code only on a route that is not `mask_free`. `_is_eligibility_refusal` and `_UNSUPPORTED_SKIP_CODES` widen only by a code that support emits only for editor-placed plans. |
| Sweep (fallback, resume, replan, rounds, multipass) | Agree with the task file's sweep table. Resume re-enters `_run_admitted` at the cursor with the same skip. Replan and multipass are refused at config and in the pipeline. Rounds stay on the same route. |
| Chain tests | `test_editor_placed_coordinator.py:188-196` has 9 chains, including the round-1 sibling `(fail, bound, pass)`: route 0 runs, route 1 is skipped, route 2 runs. All-bound chains end G34 FAILED. |
| Operator/coordinator property | `test_property_operator_and_coordinator_pick_the_same_editor_placed_route`: an independent oracle, the production binder, a real store and run; no mask-bound call. |

## P3 follow-ups (round 1 and Gemini)

All are fixed or pinned:
- F2: stale list now includes WP9 and WP10.
- F3: settled `==` test.
- F4: placement-job G17 test.
- F5: rounds test (`test_a_second_round_verifies_against_the_original_source`).
- Gemini x2: `configs/README.md`.

The false claims "cannot disagree" (`candidate_coordinator.py:1300`) and in the routes-test docstring are now true.

## `complete_inline` (brief item 3)

**Test-only, no runtime regression.**

Both routes get `visual` from `visual_pipeline_verifier_from_settings` (`gemini_correction_route.py:294`, `openai_images_correction_route.py:428`). On both provider branches that function returns `PipelineVisualVerifier` (`visual_composition.py:805,826,864`). That class defines `complete_inline` (`:582`) and delegates it to the transport. Both production transports implement it: `QwenVisualVerifierTransport` (`:351`) and `ClaudeVisualVerifierTransport` (`claude_visual_transport.py:143`). The `VisualProviderTransport` Protocol requires it (`:414`).

The bind is lazy: it is evaluated only when `mask_transport is NONE` (`openai_images_correction_route.py:565-569`, `gemini_correction_route.py:451-455`). The added stubs are labelled raising doubles.

## Regression checks (changed lines)

| Area | Result |
|---|---|
| Authorization | Clean. The skip happens before the authorization lookup and records zero calls. `require_current_route_authorization` and the mint share the cursor rule. Nothing widens permissions. |
| Default path | Clean. For non-editor jobs `editor_placed=False`, so the predicate, the skip record shape (the extra keys are added only for editor-placed jobs) and the G34 reason are unchanged. |
| Evidence scopes and goldens | Clean. The changed modules are already in the implementation scopes (task file). The depth inventory change is only the rename to `_stored_plan_facts`. |

## Checks

All runs used the worktree `src`, with the import origin asserted, `-n 2` and `test_slot.py`.
- `--hypothesis-profile=explore` on `test_editor_placed_{routes,coordinator,support,pipeline}.py` and `test_native_only_routes.py`: **132 passed** (554.9 s).
- `test_openai_images_correction_route.py`, `test_gemini_correction_route.py`, `test_support_preview_attempt2.py`, `test_correction_production.py`, `test_candidate_coordinator.py` and `test_automatic_native_resolution.py` (default profile): **391 passed**.

Reviewer mutants ran on a scratch copy (`src tests prompts configs contracts scripts tasks pyproject.toml`), with focused tests and `-x`:

| ID | Mutation | Tests | Result |
|---|---|---|---|
| RM1 | `candidate_coordinator.py:1414` `editor_placed=False` (the implementer's not-run M5) | routes, coordinator | killed (2 failed) |
| RM2 | `support_assembly.py:721` `mask_free=True` | support, routes | killed (2 failed) |

## not_run

- Full suite and CI: worktree rule.
- Ruff and mypy: decision 111, no concrete suspicion.
- Live editor, VLM and GPU: not authorized.
- Whether the 51 route-test failures began at `e1e86e3c` or at the merge: not needed, because the production class has the method.

Scratch `.tmp/rerev` was deleted after a no-link check. No process is left running.
