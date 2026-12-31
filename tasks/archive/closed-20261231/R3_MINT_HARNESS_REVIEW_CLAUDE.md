> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-MINT-HARNESS review (Claude)

Reviewer `opus-mint-harness-rev` (Claude Opus 5.5, effort high). Scope: `git diff 678159d6 HEAD` (commit `56364093`: `tests/unit/test_mint_two_route.py`, `tasks/R3_MINT_HARNESS_TASK.md`). Gaps: EDIT-BATCHING N2 (`tasks/R3_EDIT_BATCHING_REREVIEW_CLAUDE.md:45`), COUNT-REMOVE N1 (`tasks/R3_COUNT_SAME_TARGET_TASK.md:122`).

**Verdict: ACCEPT.** No P0-P2 finding.

## Coverage

| Dimension | Result |
|---|---|
| Real code runs | `register_automatic_plan` (`correction_review_operator.py:1462`) and `assemble_correction_pipeline_input` run unpatched. All monkeypatches target test modules (`test_reviewed_fork`, `test_correction_runtime`), except `InterruptedRoute`, which wraps `register_human_reviewed_plan` for one route index and otherwise delegates to the real function. |
| Doubles labelled and not vacuous | The planner, auditor, SAM, selector and interruption doubles are labelled in the module docstring and in the class docstrings. The planner and auditor output passes through the real `planner_segments`, `ledger_from_planner_payload`, `assemble_audit_plan`, `AuditPlan.validate_payload` and `reconcile_audit_plan`. The selector returns `PICKS`, and the test asserts `PICKS`, but only after the real `bind_selection` at mint and its re-derivation at assembly. The union, requirement and editor-mask assertions are computed independently from the frozen preview and the plan. Reviewer mutant R2 shows that an assembly that is READY but edits the wrong mask fails on the exact-mask assert. |
| Gap N2 caught | Two counted removals mint on both routes. Each binding has its own requirement and union. Assembly is READY with a mask that is the union of both k-selections, and the edits are `edit_requirement_0` and `edit_requirement_2`. |
| Gap N1 caught | After a partial grant set, the resume reuses route 0's grant, re-derives the selection (`selector.asked` has 2 entries) and mints route 1. The `all`→`any` mutant is killed. |
| Hygiene | No `src` change (diff stat). No network: the tests pass with non-loopback `connect` and `getaddrinfo` blocked by a probe plugin. Runtime is about 1.8 s per test and 10.5 s for the module. |
| Configuration | No runtime setting. The F2 switch is set through validated `RuntimeSettings`. The literals are test-only. |

## Findings (non-blocking, P3)

- **N1 (P3, docs):** the docstring of `test_a_partial_grant_set_resumes_with_fresh_evidence_for_every_route` (`test_mint_two_route.py:317-318`) says the `any` mutant "would mint route 1 without a count selection and stop at registration". Reasoned from the code: under `any`, `resumed` is true, and route 1 has no record, so it raises G36 at `correction_review_operator.py:1798-1800` before any registration. The mutant is still killed. Only the wording is inaccurate.
- **N2 (P3, hygiene):** temp files go to the conftest `project_tmp` (`<worktree>/.tmp/tests/<owned>`, removed at teardown), not to the pytest basetemp. This is the same fixture that the reused sibling harnesses use (`test_automatic_mint`, `test_reviewed_fork`). It is project-local and cleaned up, and the run leaves `.tmp/tests` empty.
- **N3 (P3, limitation):** `route_capability_ids=dict.fromkeys(chain, capability_id)` gives the FLUX route the SDXL capability id. This is the same pattern as `test_automatic_native_resolution.py:67`. Capability binding is not what these tests target.

## Reviewer mutants (scratch copy `.tmp/rev/mut`, `test_mint_two_route.py` only)

| # | Mutant | Result | Killing test |
|---|---|---|---|
| R1 | `register_automatic_plan` resume check covers only `mints[:1]` (the cursor route) | killed | partial-set resume |
| R2 | `support_assembly.py:1038` `in chosen` → `not in chosen` (edits the kept instances) | killed (READY, wrong mask, `:303`) | N2 end to end |
| R3 | `_count_selection_approval` binds every region against the first SAM query (`results[:1]`) | killed | N2 end to end |

## Checks run

- Import origin: worktree `src/image_correction/__init__.py`.
- `pytest -q tests/unit/test_mint_two_route.py` through `test_slot.py`: `3 passed in 10.51s`.
- The same run with the no-network probe plugin: `3 passed in 10.38s`.

## not_run

- Ruff, flake8, the focused 400-test run and the implementer's mutants M1-M5: they ran on unchanged bytes (decision 111).
- Full suite: the PM's push CI is canonical.
- Live SAM, VLM and editor runs: the brief allows none, so only doubles ran.

## Labels

- **Current status:** review done; verdict ACCEPT.
- **What was already done:** the full-dimension review, 3 reviewer mutants (all killed) and the no-network probe. Scratch is deleted.
- **What the next agent must do:** the PM commits or integrates. Optionally fix the P3 docstring wording (N1).
- **What must not be repeated:** rerunning the implementer's checks or mutants on the same bytes.
