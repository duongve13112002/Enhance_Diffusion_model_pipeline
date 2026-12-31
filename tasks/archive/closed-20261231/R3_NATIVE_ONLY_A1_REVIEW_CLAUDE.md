> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-NATIVE-ONLY a1 review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `6f40e9d` against `50979e3`. Verdict: **FAIL** (one P2, F1). The per-route configuration invariant and strategy binding are sound; no pixel-integrity defect found.

## F1 (P2, reasoned; coordinator half reproduced by mutant): `pixel_exact` on the dev chain parks on the native route and never reaches the composite SDXL route
- Locations: `correction_review_operator.py:1139-1148`, `support_assembly.py:704-710`, `candidate_coordinator.py:452-470` and `:1818-1831`, `configs/dev.yaml` preservation (Qwen native).
- Wider than the implementer's report: the operator authorizes only the current route (`_require_selected_route`, `correction_review_operator.py:1457-1482`, requires `ordered_service_ids[job.candidate_index] == service_id`) and runs `_preflight(support, strategy)` first; a native route without `supports_pixel_exact` returns `pixel_exact_unsupported` (`support_assembly.py:704-710`) and the operator raises `OperatorReviewError`. Qwen/FLUX Images Edit never advertise it (`qwen21_editor.py:893` rejects it). The job stays in `AWAITING_ROUTE_AUTHORIZATION` at index 0 (`candidate_coordinator.py:456-470`); FLUX (1) and SDXL (2) cannot be authorized out of order. The `_may_advance` PREFLIGHT-only gate is the same defect seen on a stored result.
- Probe: `test_native_only_routes.py::test_pixel_exact_request_pauses_at_a_native_route_instead_of_reaching_the_composite` passes and pins the pause (`NEEDS_REVIEW`, `candidate_outcome_not_retry_safe`, only `flux` called). Mutant admitting `UNSUPPORTED` at `SUPPORT` with `editor_result is None` and reason `pixel_exact_unsupported` reaches the composite route (ends `candidate_outcome_ambiguous` only because the test's composite callback returns `None`). Operator half code-traced, not run.
- Observed vs expected: base dev Qwen composed, so `pixel_exact` was authorized and delivered an exact-outside composite final; now it parks on Qwen and SDXL is never authorized. Expected under R-025: an eligible composite route in a mixed chain satisfies `pixel_exact`.
- Impact: an explicit `pixel_exact` request (R-182) on the shipped dev profile never completes (parked in `AWAITING_ROUTE_AUTHORIZATION`, no operator path); also conflicts with R3-AUTO-MODE (no review rest). Fails closed (no wrong pixels).
- Bug class: route capability/strategy mismatch treated as a chain stop instead of a per-route skip. Siblings: global edit with `pixel_exact` on a composite route hits the same SUPPORT refusal (pre-existing, now more reachable); `linux-h200.yaml` is native-only and unaffected.
- Minimal fix: decide route/mode compatibility per route before authorization: a `CandidateRoute` fact "can satisfy the job's effective mode" (native without `supports_pixel_exact`, or global edit on composite = cannot); the coordinator skips such a route through `_persist_unsupported_skip` / `candidate_route_unsupported` (`:488-513`) before the authorization check at `:452`; the operator authorizes the first compatible route; `_may_advance` admits the zero-editor-call SUPPORT refusal as a backstop. Alternatives (SDXL first; document `pixel_exact` unsupported on dev) rejected as weaker.

## Non-blocking notes
- N1 (P3, reproduced): removing the `route.preservation_strategy is DETERMINISTIC_COMPOSITE` disjunct from `composite_automation` (`candidate_coordinator.py:690`) survives `test_native_only_routes.py` plus `test_candidate_coordinator.py`. Add an AUTOMATIC-mode test: composite route plus native-labelled passing result never reaches `COMPLETED`.
- N2 (P3): the three properties pin `max_examples=40`, overriding the `explore` profile; reviewer ran them at 1500 examples each on a copy, all pass.
- N3 (P3, docs): `configs/README.md` (~`:157-169`) still says automatic mode is refused while any route uses `deterministic_composite`; code refuses only non-production routes (`config.py:6377-6380`).
- N4 (P3): `r1-private-flux-evaluation.example.yaml` and `r1-c06-three-route-evaluation.example.yaml` keep FLUX native with `outside_support_mode: off`; the recorded-evidence pin justification was not verified by the reviewer.
- N5 (awareness): in automatic mode a passing native candidate completes with report-mode drift recorded only, as R-172 states.

## Pre-existing a3 "hang"
Not a hang. On a base `50979e3` copy, `test_parent_bound_dispatch_rechecks_every_parent_state` passes all six params in 89 s (`stale_rights` alone 18 s); per-test fixture cost of 15-18 s under slot load sums past the 420 s file timeout. Slow-file task, not a stuck await.

## Evidence scope and digests
- Three changed pins (`dev.yaml`, two vLLM-Omni examples) match the changed profiles only; `linux-h200`, `services/correction.example.yaml`, R1 pins unchanged.
- Hash scopes containing `config.py`: `capacity-one`, `flux-http`, `gemini-reference`, `qwen-http`, `served` (base and service scopes do not). Evidence bound to those implementation digests needs requalification.
- `runtime_config_sha256` changes for `dev.yaml` and three examples (SGLang example has no pin); reviewed authorizations bound to the old hash go stale (intended fail-closed).

## Coverage
| Dimension | Result |
|---|---|
| Per-route allowlist invariant (`config.py:5033-5057`, `:5374-5400`; properties at 1500 examples) | clean |
| Native never reaches composite verifier/evidence/copy (mutants M-A..C) | clean |
| Retries, fallback order, reviewed forks, automatic exits | clean except F1 |
| Mixed-chain binding | clean |
| `outside_support_mode` (`gate` refused) | clean |
| Evidence binding / digests | clean |
| Configuration audit (11 rows) | clean |
| Profiles (all load except the SGLang example, same error on base) | clean |
| Tests (86 + 4329 related pass) | clean; N1, N2 |
| Docs | N3 |

## Commands (all through `test_slot.py`)
`test_native_only_routes.py` + `test_config_preservation.py`: 86 passed; 15 dev-profile files `-n 2`: 4329 passed (138 s); base a3 parent-bound test: 6 passed (89 s); `ruff format --check` on 8 changed files: `8 files already formatted`; `ruff check` on `config.py` and the new test: `All checks passed!`. Mutants: `_may_advance` SUPPORT admit (F1 evidence), verifier report branch gated on threshold (killed), composite_automation disjunct removed (survived, N1).

## not_run
Full suite; live, GPU and endpoint tests; operator authorization end to end (F1 operator half code-traced); whole a3 file and the three base-timeout files; SGLang example load (fails on base); evidence requalification (PM).
