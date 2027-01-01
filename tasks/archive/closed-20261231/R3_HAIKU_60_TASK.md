> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-60: widen the decision-412 Haiku arm window to 60 calls (decision 423)

Requirement R-261; decisions 315, 365, 412, 413, 423. Branch `r3-haiku-60-20261017`, base `2c9cfae5`. Sonnet 5.5 implementer; no Git writes.

## Step 0 (decision 336)

PM-read plan in the brief, no separate stop. Unknowns: none blocking. Finish line: ceiling 60 in the registry, 60 admitted and 61 refused, a changed ceiling still refused, overlay/docs at 60 and day caps 30/30, checks below.

## Configuration impact

The `AUTHORIZED_ARM_WINDOWS["412"]` ceiling (40 -> 60) and the example overlay values (`max_window_calls`, two day caps). No new key, no schema change. The authorizing decision stays `412` (the create-only manifest pins it).

## Changes

- `src/image_correction/claude_settings.py`: ceiling 60 plus a comment citing decisions 412 and 423.
- `configs/overlays/claude-haiku-primary-arm.example.yaml`: `max_window_calls: 60`, `max_calls_per_day: 30`, `max_calls_per_key_per_day: 30`, comments (60 calls take at least two days).
- Tests (`test_claude_arm_{config,ledger,labels,manifest,report}.py`): every 40 for decision 412 moved to 60; new `test_the_decision_412_ceiling_admits_sixty_and_refuses_sixty_one`, a 61-job manifest refusal, `60` added to the changed-ceiling refusal loop, `test_the_overlay_day_caps_follow_decision_423_and_are_profile_values`.
- Docs once: `docs/note/R3-haiku-primary-arm.md`, `docs/note/README.md` (index row), `CLAUDE.md` = `AGENTS.md` (byte-identical), `implementation-notes.md`. `configs/README.md` states no 40 for this arm (grep).

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does any source ceiling cap the day caps? | `claude_settings.py:384-403` (`ClaudeEscalationBudget`) | raw | Only `ge=1` and day <= key, job <= day; no constant ceiling | source-verified |
| How is the window ceiling stored and compared? | `claude_call_ledger.py:134-148, 680-696` | raw | `ClaudeArmAdmission` refuses a ceiling above the registry; the stored row `(arm_id, ceiling)` must equal the admission or `ClaudeLedgerError` | source-verified |
| Does an opened ledger refuse a changed ceiling? | `test_a_changed_ceiling_for_an_open_window_is_refused` | raw | Yes; mutant 3 removes the check and is killed | source-verified + mutant |
| Is a stored 40 window possible? | PM ledger check in the brief | summary | No `claude_arm_windows` table existed, so no stored ceiling conflicts | PM statement, not re-verified here |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Window ceiling 60 for decision 412 | `AUTHORIZED_ARM_WINDOWS` in `claude_settings.py` | `ClaudePrimaryVlmArm` and `ClaudeArmAdmission` refuse above it; unknown decision refused | n/a (registry) | `test_the_window_may_be_smaller_than_the_decision_but_never_larger`, `test_the_decision_412_ceiling_admits_sixty_and_refuses_sixty_one`, `test_a_ceiling_beyond_the_registry_or_not_an_int_has_no_admission` (61 and "60" refused) | safety-bound (user spend grant, source: decision index 412/423) |
| `max_window_calls` | `claude.escalation.primary_vlm_arm.max_window_calls` | int 1..ceiling, required | overlay: 60 | `ARM_VALUE_ROWS` (override 7; 0, -1, 61, "60", None refused) | configurable |
| `max_calls_per_day` | `claude.escalation.budget.max_calls_per_day` | int >= 1, <= key cap, >= job cap, required | overlay: 30 | `test_the_overlay_day_caps_follow_decision_423_and_are_profile_values` (12 accepted; 0 and 31 > key refused; missing refused) | configurable |
| `max_calls_per_key_per_day` | `claude.escalation.budget.max_calls_per_key_per_day` | int >= 1, required | overlay: 30 | same test (20 accepted; 0 refused) | configurable |

Retained literals in the changed path: `60` in the registry (safety-bound); tests' 60/61 (test-only).

## Checks

- Arm tests (`test_claude_arm_{config,ledger,labels,manifest,report,route,service}.py`) via `test_slot`: 380 passed (first run had one failure, a missed `range(41)` in the report test, fixed to 61).
- Siblings that hash or read the changed file (`test_evidence_hash_scopes`, `test_config_effect_gates/scan`, `test_auto_reference_off_golden`, `test_claude_config`, `test_claude_call_ledger`, `test_flux2_private_http`, `test_gemini_reference_smoke`, `test_images_edit_served_evidence`, `test_qwen21_qualification`): 762 passed, 3 skipped (Linux procfs; canonical `.venv` interpreter; absent diagnostic runs).
- `ruff check`: All checks passed! `ruff format --check`: 6 files already formatted.
- `mypy --platform win32` and `--platform linux` on `claude_settings.py`: Success: no issues found in 1 source file (each).
- `cmp CLAUDE.md AGENTS.md`: identical. CLAUDE.md is within its 27000-character budget (26376).

## Mutants (scratch copy, focused arm tests, `-x`)

| # | Mutant | Result |
|---|---|---|
| 1 | registry ceiling back to 40 | killed (2 failed) |
| 2 | `ClaudeArmAdmission` `<= grant.ceiling` -> `< grant.ceiling` | killed (2 failed) |
| 3 | ledger changed-ceiling comparison removed (`row[1] != arm.ceiling`) | killed (1 failed) |

## Not run

Full suite (8 GB window), live Claude call, key read, `.local.yaml` edits (PM patches the window profile), a H200 reconciliation of the 30-a-day key share.

## Handoff

- **Current status:** complete, awaiting two reviewers (authorization class). Nothing committed.
- **What was already done:** all items of the brief; the day caps 30/30 are a PM reading of the user's words, flagged in the overlay, note and implementation notes.
- **What the next agent must do:** review the delta; PM patches the `.local.yaml` window profile and commits.
- **What must not be repeated:** the arm and sibling test runs above; the mutants.
