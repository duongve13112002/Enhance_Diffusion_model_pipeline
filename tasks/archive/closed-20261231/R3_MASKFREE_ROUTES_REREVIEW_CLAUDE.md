> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MASKFREE-ROUTES attempt 3 delta re-review (Claude Opus 5.5, `opus-maskfree-rerev`, effort high)

Scope: `git diff 1b9cb7b5 b3f5c4fa` (round 2 of 2, decision 112), delta only. Decision 300 is read from `tasks/DECISIONS_INDEX.md:67` in the main checkout.

**Verdict: ACCEPT.** F1, F3 and F4 are fixed. No new P0-P2 finding.

## Round-1 findings

| ID | Status | Evidence |
|---|---|---|
| F1 (P1) | **Fixed as a class** | `route_ineligibility` (`deterministic_composite.py:278`) refuses `editor_placed_only and not editor_placed` before the semantic early return. The fact comes from config (`RuntimeSettings.route_serves_editor_placed_only`, `config.py:7932`: any Images Edit binding at capacity 1) and reaches every dispatch entry (sweep below). The executor backstops the plan (`openai_images_correction_route.py:467`) and every request (`:518`, allowlist on `EDITOR_PLACED`; `EditRequest.regions` has `min_length=1`, so an empty request cannot pass vacuously). |
| F2 (P3) | Known, PM recomputes at merge | not a finding (brief) |
| F3 (P3) | Fixed | `test_no_ordering_sends_a_job_to_a_route_that_may_not_serve_it` validates real `dev.yaml`-derived payloads (`qualified_payload()`) per chain permutation and fallback. It checks dispatch through the real `_first_eligible_service_id` against an independent oracle (first mask route of the window), not the predicate's own conjunction. Mutant R3 below: 14 failed. |
| F4 (P3) | Fixed | The test drives `execute` into a gate deadline (4 s). It shows the typed `ImagesEditAdmissionTimeoutError` with route, capacity and reason, `TIMED_OUT` / `editor_timed_out`, `mock.requests == []` and `_calls == {}`, and that the waiter holds no slot (the holders' releases empty `_active` exactly). |

## F1 dispatch sweep (implementer's table plus entries checked independently)

| Entry | Guard on the capacity-one route | Result |
|---|---|---|
| Coordinator `run` loop (automatic, reviewed, resume from `candidate_index`, rounds) | `route_ineligibility` before the authorization lookup, zero calls, skip summary names the code | clean; tested per kind (7) |
| `first_eligible_route_index`, `require_current_route_authorization` | 4-field `RouteFacts` | clean; a non-ADD authorization for global is refused |
| `candidate_routes_from_runtime` | config fact | clean |
| Operator `_first_eligible_service_id` (automatic mint `register_automatic_plan`, reviewed `_require_first_eligible_route`, resume, re-plan) | config fact for every route | clean; a mint with no eligible route raises G34 `candidate_route_unsupported` |
| F4 placement child (`_eligible_routes` → `routes[:1]`) | skip → FAILED `candidate_route_unsupported`, named skip | clean (operator test plus code read) |
| `_accept_automatic_placement` / `_publish_pending_placement` (`correction_production.py:664, 893` bind `ordered_service_ids[0]`) | not exempt: any child they create runs through the coordinator skip and the executor plan check | box placement cannot arise with global first: `editor_placed_mode` is keyed by route 0, and a box-mode route 0 makes the capacity-one route unorderable |
| `_replan_automatic_placement` (`chain[index]`, index ≥ 1) | `replan` makes the global route unorderable (`primary_only` required) | unreachable |
| Fallback list | `fallback_service_ids` cannot repeat an ordered ID (`config.py:5544`); the global route must be `route_chain[0]` | clean |
| Support preflight | passes `editor_placed_only=False`; the coordinator and the executor hold the fact | see N1 |

## Implementer decision (pending user review)

- **Decision 300 / decision 56.** Honoured in effect: the route runs only as index 0 for an editor-placed ADD. Every other capacity-one ordering still fails at load: not first in the chain, not `primary_only`, not editor-placed, or a projection that is not `qualified`. Mutant R1 confirms the "first in chain" clause is pinned. One interpretive point remains for the PM/user: the global route now sits in the profile's ordered list for every job, and non-ADD jobs reach the mask route through a recorded zero-call skip. It is not "ordered only for ADD jobs" literally. This is already logged as pending user review, and I agree it is the conservative, reversible reading.
- **No silent fallback.** Reproduced with probe `.tmp/rev/probe_fallback.py` (real `CandidateCoordinator`, chain `[global, native]`, an editor-placed ADD authorized on global):
  - global ends in a retained technical failure: `calls ['global']`, `failed`, `candidate_routes_exhausted`, skip at index 1 `editor_placed_route_mask_bound`;
  - global raises: `calls ['global']`, `failed`, `candidate_outcome_ambiguous`.

  An unqualified or inert global route fails profile load. If the capability is not mask-free, the job skips with `editor_placed_route_mask_bound` and ends at G34. The native-mask route is never called for an editor-placed job.

## New findings (none blocking)

| ID | Sev | Location | Finding | Evidence |
|---|---|---|---|---|
| N1 | P3 | `deterministic_composite.py:268-273` docstring, `support_assembly.py:725` | The docstring says the coordinator, operator and support preflight "cannot disagree". The preflight passes `editor_placed_only=False`, so on this fact it can disagree. The executor plan check covers the gap, and the coordinator skip comes first, so there is no wrong result. Fix: qualify the sentence. | reasoned |
| N2 | P3 | `openai_images_correction_route.py:467`, `candidate_coordinator.py:806-823` | A plan refusal raised by `execute` reaches the coordinator as G14 `candidate_outcome_ambiguous`, not as the named `capacity_one_route_editor_placed_only`. It fails closed, never advances and is never retried, but the reason is less specific. It is reachable only if the coordinator skip were bypassed. The request-level path does name `editor_error:capacity_one_route_editor_placed_only`. | reasoned from the code plus the "raise" probe row |
| O1 | P3, pre-existing, outside the delta | `candidate_coordinator.py:1787-1797`, `configs/README.md:457` | An editor-placed job is not a `_is_placement_job` (it has no AUTOMATIC_PLACEMENT record). It therefore walks the whole chain, although the docs say "`primary_only` runs the first route only". With `[global, native]` the next route is skipped as mask-bound (probe above), so there is no effect. A future `[global, <mask-free route>]` profile would run the ADD on that route after a global technical failure: a recorded attempt, not on the capacity-one route. The PM may want the decision-300 ruling to say whether editor-placed jobs may continue past the primary. | reproduced (advance to index 1) / reasoned (mask-free case) |

## Coverage

| Dimension | Result |
|---|---|
| Authorization scope | clean: no widening. The ordering relaxation (sole route → primary) is offset by the per-job refusal at every entry and the executor backstops. |
| Silent fallback / false pass | clean (probe) |
| Concurrency, section 8 | clean: non-ADD jobs never wait on the capacity-one gate. Editor-placed ADD jobs serialize by approved design, with typed admission. |
| Lifecycle | clean: refusals happen before the runtime, SAM or gate is acquired (plan) or before the gate (request); no slot leak (F4 test) |
| Configuration | clean: no new key. The fact is derived from `max_concurrent_requests`. The refusal code is protocol-bound. Audit rows are present. |
| Tests | per-job tests per kind, the binder, the property, the executor plan, request and timeout paths |
| Docs | `configs/README.md`, `R3-auto-add.md` and the `dev.yaml` comment match the code (N1 is a docstring only) |
| Secrets | none in the diff; `.secrets/` not touched |

## Commands (limiter, project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src`, import origin asserted)

- `pytest -n 2 tests/unit/test_capacity_one_per_job.py`: **21 passed in 13.90s**. This repeats the implementer's run on the same bytes; it was run as the mutant baseline.
- `pytest tests/unit/test_capacity_one_per_job.py -k no_ordering_sends --hypothesis-profile=explore`: **1 passed in 9.31s**.
- Probe `.tmp/rev/probe_fallback.py`: output quoted above.

## Mutants (scratch copy `.tmp/rev/mut`: src, tests, prompts, configs, contracts, scripts, tasks, pyproject.toml; `-n 2`; sources verified restored with `cmp`)

| # | Mutation | Tests | Result |
|---|---|---|---|
| R1 | `config.py:3429` `tuple(route_chain[:1]) == (route_id,)` → `route_id in tuple(route_chain)` | per-job + `test_flux_global_route.py` | killed (ordering table `chain2`), 1 failed / 40 passed |
| R2 | `openai_images_correction_route.py:519` allowlist → denylist (`is RegionSupportKind.GLOBAL`) | per-job `-k executor` | killed, 1 failed / 1 passed |
| R3 | `deterministic_composite.py` per-job clause moved after the `semantic` early return | per-job + `test_flux_global_route.py` | killed (property and per-kind), 14 failed / 27 passed |

## not_run

- Ruff, mypy, format: the author ran them once and I had no concrete suspicion.
- Full suite and CI: worktree rule.
- GPU and live listener: not authorized.
- Implementer mutants M1-M9 replay: their targets are unchanged.

## Handoff labels

- **Current status:** delta re-review complete, ACCEPT.
- **What was already done:** F1 sweep including the placement acceptor, publisher and replan entries; probes of the editor-placed fallback; the explore property; 3 killed mutants.
- **What the next agent must do:**
  - PM: commit; recompute the golden pins (F2).
  - PM/user: rule on the per-job reading of decision 300 and on O1.
  - Optional: fix N1 and N2 as P3 work.
- **What must not be repeated:** the 21 per-job tests, the explore property and mutants R1-R3 on these bytes.
