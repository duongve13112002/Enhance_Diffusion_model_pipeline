> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DAY-CEILING attempt 3 delta re-review (Claude)

- **Reviewer:** `opus-day-ceiling-rerev` (`opus-qa-high`), Claude Opus 5.5, effort high. Delta only: `git diff 40c60e92 ce716891` (decision 112 step 4).
- **Verdict: RETURN.** One P2 (F7): decision 322 still has one path where a count above 1 is accepted and ignored. F1-F6 are fixed. The fix is a few lines and a test.

## Earlier findings

| ID | Status | Evidence |
|---|---|---|
| F1 (P2) | fixed | `GEMINI_CALL_LIMIT_STORAGE_BOUND = 2**63 - 1` (`gemini_call_ledger.py:38`) replaces the 1,000 bound in config, the ledger, report parsers and generator budgets. New `test_limits_up_to_the_storage_bound_are_accepted` reserves and claims at 5,000 and at 2^63-1. Mutant M2 (drop the upper bound) was killed. |
| F2 (P3) | fixed | R-254 now names decisions 314 and 322, lists both counts as editable and marks the refusal above 1 "PM decision pending user review". |
| F3 (P3) | fixed | The N067 rows (1.16, 3.24, 9.2, 9.3, 9.5) and N069 `max_successful_calls` are updated. A grep finds no stale `(1-12)`, `(1-5)`, `(1-25)`, `1..60` or `SANITY_BOUND`. |
| F4 (P3, PM) | fixed | Handoff open point 1 lists both Claude keys for the same 12 files. |
| F5 (P3) | fixed | `test_diagnostic_report_refuses_usage_above_its_own_budget` covers 4/4 to 5. |
| F6 (P3) | fixed | The window comment now describes the float/REAL comparison, `max_seed_draws` is reclassified safety-bound, and `configs/README.md` explains that "per day" means per `escalation_window_seconds`. |

## New findings

| ID | Sev | Location | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F7 | P2 | `requirement_runtime.py:268-293` (builds `GeminiLedgerPlannerProvider` and reads `settings.correction.cloud_budget.max_safe_transport_attempts`, but not `max_planner_logical_calls`); `generation_run.py:110` | A profile with `correction.cloud_budget.max_planner_logical_calls: 2`, `requirement_planner.gemini_fallback.enabled: true`, `policy.allow_cloud: true` and an enabled generation pipeline, run with `generation-run`. | **Observed:** the config loads (also asserted by the implementer's `test_cloud_logical_call_counts_are_required_editable_profile_values`, where 5000 loads). Only `correction_settings_from_runtime` (`correction_runtime.py:194`) and `candidate_settings_from_runtime` (`candidate_coordinator.py:377`) refuse. The correction service builds both (`correction_production.py:302`) and the mounted generation service goes through that path (`generation_entry.py:104`). The one-shot `run_generation` calls only `requirement_audit_runtime_from_settings(resolved)`, which builds the Gemini planner fallback with no count check. The generation pipeline uses that planner (`generation_pipeline_runtime.py:1087`), so it runs with at most one reserved fallback call while 2 is configured. **Expected (decision 322):** a `CloudLogicalCallCapabilityError` before any effect. | An ignored setting, which fails the configuration gate under CLAUDE.md. The handoff's claim that "both settings objects refuse" does not cover this path, so `configs/README.md` and R-254 overstate it. Spend is not harmed (fewer calls than configured). | In `requirement_audit_runtime_from_settings`, when `settings.correction is not None`, call `require_supported_cloud_logical_calls("fallback planner", settings.correction.cloud_budget.max_planner_logical_calls)` before building the planner. Add one refusal test through `requirement_audit_runtime_from_settings` or `run_generation`. Sibling sweep: those are the only `GeminiLedgerPlannerProvider(` construction and the only two `requirement_audit_runtime_from_settings(` callers. | reproduced (probe: N=2 with fallback and cloud enabled validates; `correction_settings_from_runtime` raises `CloudLogicalCallCapabilityError`; `generation_run` and `requirement_runtime` contain neither the guard nor `max_planner_logical_calls`) plus full-path code inspection |
| N1 | P3 note | `claude_settings.py:133-135` | n/a | "Keeps that float exact": with a window near 2^62, `now - window` is rounded (the ulp at 4.6e18 is 1024 s). It is finite, and the cutoff is irrelevant at that scale. | Comment wording only. | "finite" instead of "exact and finite". | reasoned |
| N2 | P3 note | `contracts.py:45-46`, both routes | `context.max_logical_calls=0` | The route raises a bare `ValueError`, not the route error, because only `CloudLogicalCallCapabilityError` is wrapped. This cannot be reached: the context is built only from validated coordinator settings (`candidate_coordinator.py:732`). | none | optional | reasoned |

## Item 2: truth of the decision 322 claim

- "No route can make more than one reserved call" is **true**. The Gemini route (`gemini_correction_route.py:266-269`) and the Images Edit route (`openai_images_correction_route.py:461-466`) refuse a count other than 1 before the authorization lookup. The coordinator settings (`candidate_coordinator.py:377`) and the correction runtime settings (`correction_runtime.py:194`) refuse at construction. Each route reserves and sends one call per candidate.
- "Refused wherever otherwise ignored" is **false** for `generation-run` (F7). There is no other path: `max_editor_logical_calls` is consumed only through the coordinator, which every editor route needs.

## Item 3: regression check of the changed lines

| Check | Result |
|---|---|
| Storage bound in SQL | Clean. The only role limit bound as an SQL parameter is `sequence_number <= ?` (`gemini_call_ledger.py:871-878`), which fits int64. `limit + 1` is never bound. The `COUNT(*)` and reserve checks (`:677-690`, `:777`, `:828`) compare in Python. `GEMINI_CALL_LIMIT_STORAGE_BOUND - 1` and `max_length=2**63-1` are Python-only. |
| Generator budgets | Clean. `max_calls_per_job <= max_calls_total` (`generation_registry.py:441`). Per job, `n > max_calls_per_job` (`gemini_generator.py:367`, `generation_pipeline_runtime.py:394`); the ledger limit equals `max_calls_total` (`gemini_generator.py:209,262`). No arithmetic overflows. |
| `window_jobs` / `cooldown_jobs` | Clean. They are used as `LIMIT ?`, as `taken < cooldown_jobs` and stored as INTEGER columns (`claude_call_ledger.py:735-766`). Nothing is preallocated: `fetchall` returns at most the existing outcome rows, which were never pruned before either. A huge window only means "never enough jobs", which fails closed (no routing). |
| Docs vs code | Matches, apart from the F7 overstatement in `configs/README.md` and R-254 ("the runtime and both routes refuse"). |

## Checks (all through `test_slot.py`, `.venv`, `PYTHONNOUSERSITE=1`, import origin `.tmp/rev/copy/src` asserted)

- Probe `test_rev_probe_planner_count.py` on the scratch copy: 1 passed. It confirms F7.
- Mutants on the scratch copy (all killed):
  - M1 `count > SUPPORTED + 1` (accepts 2): route, runtime and coordinator tests failed 3 / passed 61.
  - M2: drop the storage upper bound in `_validate_limit`. `test_gemini_call_ledger.py` failed 3.
  - M3: delete the Gemini route capability call. `test_gemini_correction_route.py` failed 2.
- `not_run`: the full suite, Linux and Hypothesis explore (the CI is canonical; no grammar changed in the delta); ruff and mypy (the author ran them; no suspicion); live calls (none allowed).
- Scratch `.tmp/rev/` was deleted. The worktree `src` is unchanged (`git diff --quiet -- src`).
