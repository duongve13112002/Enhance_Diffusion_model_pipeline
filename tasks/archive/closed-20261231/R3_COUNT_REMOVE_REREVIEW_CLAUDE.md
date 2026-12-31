> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-REMOVE attempt 2 delta re-review (Claude, `opus-countremove-rerev`)

Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), effort high, role `opus-qa-high`. Delta `3ff95171..d40cbbea` (decision 112 round 2). The `editor_placed_permitted` inventory failure is known (`9add9ce4`) and is not a finding.

**Verdict: ACCEPT** (every listed finding is fixed; no new P0-P2 finding; one P3 test gap).

## Per-finding status

| Finding | Status | Evidence (delta and class siblings) |
|---|---|---|
| Gemini F-01 (P1) mixed plan shares the native mask | fixed | **Audit:** `observation_audit.py:729` sends `counted and len(violated) > 1` to review. The editor-placed branch (`:690`) already reviews any `existing_object` proposal, and `unresolved`/`unsupported` return earlier. **Plan:** `audit_plan.py:881` requires exactly 1 edit and 1 region. **Preflight:** `support_assembly.py:718` returns `count_removal_mixed_edit` before any union. **Rounds:** `edit_rounds.round_scope` only re-runs owner edits of the plan, which is that single edit with the same k-union mask. **Resume/fallback:** grants bind the same plan record, and every route gets the same one-edit plan. **Placement/replan:** `counted and placement_job` gives G29. **Reference multipass:** it needs ADD edits that have references. Mutants A4-A6 (implementer) are killed. |
| Opus F1 (P2) keep list | fixed | `KEEP_REQUIREMENT_KINDS` now covers all 6 instance kinds. GLOBAL and NEGATIVE name no instance. `removal_task` (`count_removal.py:312-322`) leaves out only the counted item and target ENTITY items (`depends_on` or NFKC-casefold match with `sam_text`). Over-keeping (for example an entity "cup" against SAM "cups") can only make the selection refuse, never remove more. Mutant M-r3 (below) is killed. |
| Opus F2 (P2) T2 passes without a typed count | fixed | `stored_plan_has_uncounted_removal` is True when the count edit's single requirement is not COUNT. T2 is exactly the non-COUNT branch of `_requested_k` (`count_removal.py:283`), and COUNT kind is always T1. This feeds `authorization_requires_final_count` (fail-closed: `AttributeError` added) and therefore `_requires_final_count`. `_count_attested` returns False before reading any COUNT item. All four coordinator sites gated on `_requires_final_count` (`candidate_coordinator.py:894-918`, `1000`, `1021`, `1269`) end in G17, review, or a human typed attestation. `_editor_placed_counts` needs an editor-placed policy, which a count plan never has. No automatic pass remains. |
| Opus F4 (P3) resume re-spends | fixed | `correction_review_operator.py:1599-1613`: the grant id still binds job/service/capability/plan-record/config. When every grant exists, SAM, global approval and selection are skipped. A grant lost after the check gives G36. The G28/G29/G31/G34 gates still run first. Not a widening: attempt 1 already reused these grants. |
| Opus F5 (P3) budget | fixed (documented) | Docstring `audit_service.py:610-614`; N087. |
| Opus F6 (P3) selector I/O | fixed | `correction_production.py:668-676` wraps the whole body (store, SOURCE path, assets, auditor, persistence `AuditExecutionError`). |
| Opus F7 (P3) evidence unchecked | fixed | `audit_service.py:674-686` re-reads the persisted file and checks both the record sha and the file bytes. `_persist_raw_responses` writes the raw content unchanged ("redacted" only wraps errors, `:914-921`), so the check cannot spuriously refuse a valid reply. |
| Gemini F-03 (P3) untested gates | fixed | `test_audit_plan_count.py:106`, `test_count_removal_support.py:696`. |
| Opus F3 / Gemini F-02 English-only T2 | planned (PM) | Not part of this delta. It stays fail-closed, and the scheduling is recorded in the task file. |

## New findings

| ID | Sev | Location | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|
| N1 | P3 | `correction_review_operator.py:1609` (`all(...)`), tests | Mutant `all` -> `any` survives the 4 count suites plus `test_automatic_mint.py` and `test_reviewed_authorizations.py` (389 tests). Every resume test has one route, so the documented "a mint missing a grant derives fresh evidence" branch is untested. | Test gap only. The mutant would fail closed (G36), so there is no widening. | Add a two-route resume test where only route 0 holds its grant, and assert one SAM preview and route 1 minted. | reproduced (M-r2) |

No regression in the changed lines: no widened authorization, and no new pass path.

## Commands and evidence

All commands ran through `test_slot.py` with `.venv` Python and `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH`/`-o pythonpath` set to the tested `src` (import origin asserted), `-n 2`, and basetemp/TEMP under `.tmp/rev/`.

- Properties, `tests/unit/test_count_removal.py tests/unit/test_count_removal_support.py -k property --hypothesis-profile=explore` on the worktree: **4 passed** (11.71 s).
- Mutants ran on a scratch copy (`.tmp/rev/mut`: src, tests, prompts, configs, contracts, scripts, tasks, pyproject.toml), with focused suites `test_count_removal.py test_count_removal_support.py test_audit_plan_count.py test_count_attestation.py -x`. Baseline: 236 passed.
  - M-r1: removed the `elif resumed: raise G36` branch. **killed** (1 failed).
  - M-r2: `resumed = all(` -> `any(`. **survived** (236 passed; `test_automatic_mint.py` + `test_reviewed_authorizations.py`: 153 passed) -> N1.
  - M-r3: dropped the `depends_on` exclusion of target entities. **killed** (1 failed).

## not_run

- Full suite: the worktree rule applies, and Ubuntu CI is canonical.
- Ruff/mypy: no concrete suspicion; the author ran both.
- Rerun of implementer mutants A0-A11 and of the new focused tests outside the mutant baseline: superseded (same bytes, decision 111).
- Live SAM/VLM/editor/GPU: none were run (no GPU, no paid calls).

## Cleanup

`.tmp/rev/` was removed. A first command expanded an empty path variable, and pytest tried basetemp `C:/Program Files/Git/.tmp/rev/bt`. The mkdir failed with `FileNotFoundError`, and `ls` confirms nothing was created there.
