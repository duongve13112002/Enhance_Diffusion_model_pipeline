> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-NATIVE-ONLY a2 delta review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `aa80e98` against `f2c2c11` (sources identical at `431a187`; Gemini review not read). Verdict: **PASS** (no P0-P2; three P3 test gaps, four notes).

Requirements checked: R-024, R-025, R-034, R-172, R-182 (quoted from `.tmp/pm-input/REQUIREMENTS.md`); a `pixel_exact` request on the dev chain reaches SDXL and nothing is relaxed.

## Findings (P3, residuals)
| # | Where | Finding | Evidence |
|---|---|---|---|
| T1 | `correction_review_operator.py:1116-1125`, `:1383-1392` | Wiring in `register_human_reviewed_plan` and `fork_reviewed_child` untested (tests call `_require_first_eligible_route` directly). Mutant `global_edit=False` at `:1124` survived 122 tests; `_preflight` still refuses, so the job parks instead of ending FAILED (no wrong authorization). | reproduced (survivor) |
| T2 | `correction_review_operator.py:1491` | Operator window `ordered[:max_edit_rounds]` not pinned against the coordinator's `_eligible_routes`; mutant `ordered[:len(ordered)]` survived 112 tests; both use `execution.max_edit_rounds` (`candidate_coordinator.py:1255`, `:1765`), so code is correct today. | reproduced (survivor), reasoned |
| T3 | `candidate_coordinator.py:2004` | Dropping `result.editor_result is None` from the `_may_advance` SUPPORT branch survives 280 tests; defense in depth only. | reproduced (survivor) |
| N-a | `candidate_coordinator.py:485` | Skip summary records `global_edit: false` when the fact is unknown; no decision depends on it. | reasoned |
| N-b | `candidate_coordinator.py:1138-1168` | Global-edit fact read from the stored route authorization; with none stored, a composite route on a global `pixel_exact` job would park. Unreachable today; R3-AUTO-MODE must compute the fact from the plan. | reasoned |
| N-c | `deterministic_composite.py` `route_ineligibility` | Skipped zero-call routes consume `max_edit_rounds` positions; a chain longer than the budget can end unsupported with a later route configured. Consistent across operator and coordinator. | reasoned |
| N-d | `test_native_only_routes.py:1529` | NaN test covers request validation, not a NaN measurement. | read |

## Objective results
- **F1 invariant:** `route_ineligibility` (`deterministic_composite.py:227`) is used by the SUPPORT preflight (`support_assembly.py:706`), the coordinator skip (`candidate_coordinator.py:470`), `first_eligible_route_index` behind `require_current_route_authorization` (`:1044`) and the operator (`correction_review_operator.py:1524`); the `_may_advance` backstop shares `ROUTE_ELIGIBILITY_REFUSALS` with extra conditions. Equivalent to the old rule. Zero editor calls; eligibility recomputed from durable facts; operator authorizes only the first eligible route; all-ineligible ends FAILED / `candidate_route_unsupported` (`UNSUPPORTED`). Wrong-outcome hunt (request field, legacy mode `None`, unreadable plan, global composite, unknown mode, unauthorized route) all negative.
- **Sibling sweep:** only `pixel_exact_unsupported` is route-decidable; dilation refusals (`:685`, `:751`, `:1135`) unreachable with dilation 0; reference refusals (`:1494`, `:1498`, `:1524`) are residual stops with no named wrong outcome in dev, but would rest a job under R3-AUTO-MODE (carry as an AUTO-MODE residual).
- **Other deliverables:** N1 guard test, Gemini drift tests, N2 pins removed, N3 README matches `config.py:6377-6380`, N4 re-pins justified by `outside_support_mode: report` alone (old digests unreferenced), dev.yaml digest unchanged.
- **Evidence stale until requalified:** hash scopes `capacity-one`, `flux-http`, `gemini-reference`, `qwen-http`, `served` (names from the brief); the two R1 example full-config hashes (`044d885b…`, `7f356847…`). Dev profile hash and editor-scoped serving evidence not stale.

## Coverage
Shared rule, coordinator skip, operator/fork/authorization, backstop, failure paths, security, evidence, configuration audit, lifecycle, tests, docs: clean apart from T1-T3.

## Commands (slot limiter, `-n 2`)
Native, coordinator, semantic-default a2, off golden (`-k "not property"`): 401 passed. Operator, reviewed fork, support preview operator, production, runtime, support assembly, reviewed placement: 265 passed. Explore properties: 4 passed. Reviewer mutants T1-T3: all survived (no wrong result named).

## not_run
Full suite, ruff, mypy (author-run); the author's other affected files and inherited failure files; live, GPU, provider; hash-scope verification; production-serialized authorization payload probe.

## Labels
User-confirmed: R-024, R-025, R-034, R-172, R-182, R3-AUTO-MODE. PM proposals: nine-item triage. Agent findings: T1-T3, N-a..N-d. Live evidence: none (CPU unit, property, mutant).
