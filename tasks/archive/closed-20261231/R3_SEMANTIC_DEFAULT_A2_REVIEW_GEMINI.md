> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-SEMANTIC-DEFAULT a2 Delta Re-Review

## Opened Files
- `notes/R3_SEMANTIC_DEFAULT_REVIEW_CLAUDE.md` (findings F1-F4 and notes)
- `notes/R3_SEMANTIC_DEFAULT_REVIEW_SOL.md` (its P3 / D1)
- `notes/pm-f4-table.md` (PM answers including F4 decision table; authoritative)
- `notes/a2-delta.diff` (the complete a2 change, source and tests)

## 1. Verdict
**PASS** — All blocking findings F1–F4 fixed as a class; F5–F6 addressed; no P0–P2 regressions in changed lines; user requirements (R-182, mode-free gate, durable job state, automatic pauses) verified; D1 / Sol P3 is non-blocking documentation drift.

## 2. Findings Matrix (F1–F6, D1, Sol P3)
| Finding | Fixed as Class | Diff Hunk & File:Line | Tracked Test | Sibling Forms Left Open |
|---|---|---|---|---|
| **F1** (P2: ignored deployment preservation) | Yes | `correction_runtime.py:115,384-419,1681`; `correction_jobs.py:202,606-630,715-732` | `test_semantic_default_a2.py:1176-1281`; `test_semantic_default.py:983-990` | None. Explicit request decides; profile only defaults omitted field; paired provenance stored durably. |
| **F2** (P2: unverified skips I1 count pause) | Yes | `candidate_coordinator.py:60-76,169` (pauses precede completion; all-regions-global enforced) | `test_semantic_default_a2.py:1541-1625` (`test_a2_real_stored_mixed_global_add_and_relation_pause_first`) | None. Relation envelopes and decision-148 final counts precede all completions; mixed plans rejected from unverified path. |
| **F3** (P2: vacuous inventory passes) | Yes | `structural_verification.py:689-700` (`objects` empty or no source entities -> `UNVERIFIED`) | `test_semantic_default_a2.py:1291-1322`; `test_global_structure.py:973-975` | None. Vacuous pass eliminated for empty inventories and missing protected source entities. |
| **F4** (P2: wrapper drops base reasons) | Yes | `result_gate.py:660-678` (gate mode-free, deduplicates base+structural); `candidate_coordinator.py:77-126` | `test_semantic_default_a2.py:1354-1386`, `:1388-1443` (`test_a2_each_base_review_reason_survives_structure`) | None. Every base review reason (technical, visual, mandatory, preservation, optional, uncertainty, trust) preserved. |
| **F5** (P3: unverified missing from allowlists) | Yes | `wp8_contracts.py:707-723` (`TERMINAL_STATES` & `_STATE_OUTCOMES`); `correction_jobs.py:336` | `test_semantic_default_a2.py:1627-1636`, `:1639-1696` | None. Both WP8 allowlists and placement completion proofs cover `completed_unverified`. |
| **F6** (P3: untested safety conjuncts) | Yes | `test_semantic_default.py:1008-1036` (M1: semantic attack); `test_semantic_default_a2.py:1508-1539` (M2), `:1488-1505` (M3) | Tracked refusal tests added for all 3 mutants (preservation!=semantic, unreadable plan, route eligibility) | None. |
| **D1** (P3: prompt registry omits global V03) | No | None (`prompts/README.md` unchanged in `a2-delta.diff`) | None | `prompts/README.md:22` registry documentation drift open; non-blocking per Sol review. |
| **Sol P3** (Registry doc drift) | No | Same as D1 (`prompts/README.md` unchanged) | None | Same as D1; deferred to PM integration. |

## 3. Regressions in Changed Lines Only
- **P0–P2 Regressions:** None. No wrong authorization, data loss, false pass, or missing gate identified.
- **P3 Observation (file:line `candidate_coordinator.py:108`):** When `route.production_eligible` is False or `evaluation_only` is True in automatic mode, coordinator transitions to `NEEDS_REVIEW` with `reason_code="global_structure_authorization_unbound"`.
  - *Scenario:* Evaluation-only route with unverified global structure in automatic mode.
  - *Observed vs Expected:* Job correctly pauses non-terminal in `NEEDS_REVIEW` (fail-closed, not auto-completed), but receives generic `global_structure_authorization_unbound` rather than route-ineligibility code.
  - *Bug class / fix:* Diagnostic precision only; minimal fix is returning route-specific reason code when route eligibility check fails.

## 4. User Requirements Check
| Requirement | Status | Evidence and Analysis |
|---|---|---|
| **R-182:** Explicit request `preservation_mode` decides either way; profile only defaults omitted field; no gate/permission relaxed | **PASS** | `correction_runtime.py:384-419` (`mode_source="request"` if field in `model_fields_set` else `"deployment_default"`). Runtime settings default applied only on omission. `_validate_request_policy` unchanged. Proved in `test_semantic_default_a2.py:1176-1281` across all profile/explicit combinations. |
| **Mode-free result gate:** Returns `needs_review` with all reasons for unproven cells | **PASS** | `result_gate.py:660-678`. Gate has no mode argument; unproven structural verdict yields `NEEDS_REVIEW` with deduplicated `decision.reason_codes + verdict.reason_code`. Proved in `test_semantic_default_a2.py:1354-1386`, `:1388-1443`. |
| **Automatic mode global unverified:** Becomes `completed_unverified`, never passed, only after mandatory pauses and on production routes | **PASS** | `candidate_coordinator.py:60-126`. Relation and I1 final-count pauses execute first; unproven global edit transitions to `COMPLETED_UNVERIFIED` only when technical passed, route is production-eligible, non-eval, and all regions global. Proved in `test_semantic_default_a2.py:1541-1625`, `:1488-1505`. |
| **Technical needs_review stays nonterminal** | **PASS** | `candidate_coordinator.py:80-125`. If `technical_report.outcome` is not `PASSED`, coordinator bypasses automatic completion and yields `NEEDS_REVIEW`. Proved in `test_semantic_default_a2.py:1456-1486`. |
| **Automatic ADD handling out of scope (R-186)** | **PASS** | Unaltered; ADD plans require `_requires_final_count` pause (`PLACEMENT_FINAL_COUNT_REQUIRED`); mixed global+ADD plans pause before completion. Proved in `test_semantic_default_a2.py:1541-1625`. |

## 5. What Could Not Be Checked
- Live GPU/VLM/provider execution (unauthorized; synthetic judge doubles evaluated).
- Execution of shell commands / pytest in this review session (strictly prohibited by task constraints).
- Execution on Linux or H200 platforms (unauthorized).
- Requalification of historical `runs/` evidence closure (unauthorized).
