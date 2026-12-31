> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review (Sonnet) of commit 4e92c0b5, decision 658 window roles

Read-only single-pass review (decision 112), R-261. Diff read: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/winroles/notes/winroles.diff`. Read in full: `claude_call_ledger.py` (1-560, 1005-1160, 1320-1552 plus a grep of every `_SPEND_STATES`/`api_error`/`max_api_errors` site), `claude_settings.py` (296-410, 985-1076), `tests/unit/test_claude_ledger_window_roles.py` (296 lines). Model/effort: Sonnet 5.5 (`claude-sonnet-5-5`), effort not explicitly set.

## Step 0 (read-only role)

- Unknowns: none blocking. Questions Q1-Q5 were answered by the PM in the task file; I did not re-open them.
- Plan: read the diff and both modules, run the focused suites once, probe the `api_error` rule, sample 3 mutants on scratch copies, write this review. Finish line: findings, coverage table, verdict, scratch removed.

## Verdict: ACCEPT (0 P0, 0 P1, 0 P2; 4 P3, all nonblocking)

## Findings

| # | Sev | File:line | Class | Evidence |
|---|---|---|---|---|
| 1 | P3 | `tests/unit/test_claude_ledger_window_roles.py` (gap); rule at `claude_call_ledger.py:1383-1387` | Test gap: window-wide `max_api_errors` stop across roles is unpinned in a named window | `reproduced` |
| 2 | P3 | `tests/unit/test_claude_ledger_window_roles.py:371-376`; rule at `claude_settings.py:1066-1067` | Test gap: `planner_fallback` as the enabled planner is never exercised | `reproduced` (mutant M2 survives) |
| 3 | P3 | `tests/unit/test_claude_ledger_window_roles.py` (gap); `claude_call_ledger.py:1386` | Test gap: attempt weight against a role ceiling in a shared window | `reproduced` (mutant M3 survives) |
| 4 | P3 | `configs/overlays/demo-8gb-store-reader.yaml:40-41` | Stale doc: comment says the named window "is dedicated to the reader role (claude_settings validator)"; that validator rule no longer exists | `reasoned` (file read) |

### 1. `max_api_errors` across roles (behaviour correct, test missing)
- Input: window total 5000, reader 5000, verification 5, `max_api_errors=3`; settle 3 `api_error` verification calls, then reserve a 4th verification call and a reader call.
- Observed (scratch probe, scratch tests only): verification admitted 3, the 4th raised `ClaudeBudgetExhaustedError`, `counts()` = `api_errors 3, consumed_or_held 0`; the reader reservation was also refused (`True`). Expected: the same. The code is right: `errors_held` (`claude_call_ledger.py:1383`) sums `reserved`, `dispatch_started` and `api_error` rows of every role, not per row role.
- Mutant M1 (error-held count restricted to reader rows in a named window) survives: 42 passed (22 new + 20 in `test_claude_call_ledger.py`). The new `test_api_error_spends_the_window_for_the_reader_only` uses `errors=9` and 3 errors, so it never reaches the stop; the property test uses `errors=50` and at most 14 calls.
- Impact: a later edit that makes the error stop per role (the very bypass question (2) asks about) would pass the suite. Minimal fix: one test, `errors=3`, 3 verification `api_error` settles, assert the 4th verification and a reader reservation are refused.

### 2. `planner_fallback` gap
- Mutant M2 (the finite-ceiling gate reads `planner_primary.enabled` only for `planner`) survives: 42 passed. The parametrized refusal test builds `planner` through `planner_primary` only (`window_profile` sets `roles["planner_primary"]`, never `planner_fallback`).
- Impact: a fallback planner with a `null` ceiling in a named window would load if someone narrowed the gate. Today the code uses `self.roles.allows(role)` (`claude_settings.py:339-341`), which covers both. Minimal fix: one case enabling `planner_fallback` with `planner=None`, `total=None`, expecting `role_limits.planner must be a finite ceiling`.

### 3. Attempt weight
- Mutant M3 (`role_spent + 1` instead of `+ weight` in the role ceiling, line 1386) survives: 42 passed. Every new test reserves with the fixture's weight; none uses `attempts_per_call > 1` against a role ceiling in a shared window.
- Impact: with `sdk_max_retries > 0` a role could spend more attempts than its ceiling if the weight were lost (the total check still uses `weight`, so the window cap would remain). Minimal fix: one test with a 2-attempt call, verification ceiling 3, expect the 2nd call refused. Possibly killed by other files in the repo (not run; outside the stated suites).

### 4. Stale comment
- `configs/overlays/demo-8gb-store-reader.yaml:40-41` still says the window is dedicated to the reader and that this is why escalation is off. Escalation is still refused in a named window (`claude_settings.py:1061-1065`), so the effect is right, the stated reason is not. Minimal fix: reword to "a named reader window cannot host the escalation budget (decision 658)". Not edited (read-only). Risk: the overlay may be digest-pinned (test set `digest_pins`, `not_run` by me); the PM should re-pin if so.

## Answers to the five questions

1. **Over-admission.** No sequence found. `reserve` runs under `BEGIN IMMEDIATE` (`claude_call_ledger.py:465`) and counts, in the same transaction, `role_spent + weight <= role ceiling`, `spent + weight <= max_successful_calls` and `errors_held < max_api_errors` (lines 1384-1388). A crash between reserve and record leaves a `reserved` row, which is in `_SPEND_STATES` (line 69), so it keeps counting; a retry weighs `attempts` (line 81); only `cancelled` before dispatch releases spend (`settle`, line 1095). Concurrent reservations are serialized by the immediate transaction. A role without a ceiling: at load, an enabled role with `null` is refused (`claude_settings.py:1066-1071`); a finite window total also refuses a `null` role via `limits_fit` (line 390). Not enabled: the ledger itself does not check enablement. Probe (scratch): window total `null`, verification off with `null` ceiling: 30 of 30 verification calls admitted at the ledger layer. The enablement gate is the client (`claude_client.py:656-658`, `roles.allows`), the same as before this commit, so this is pre-existing and outside the diff (`reasoned`, P3 observation, no change requested).
2. **`api_error` rule.** The non-reader error storm does not bypass `max_api_errors` (finding 1 probe: stop at 3 for all roles). Versus the old window-wide rule: old counted every role's `api_error` as spend; new counts only reader rows. The only difference is for non-reader rows, which could not exist in a named window before (the validator refused them and the budget hash binds `reader_window`), so nothing the old rule refused is now admitted. Reader-only window: old `states` = spend states + `api_error` for every row; new `spends` = same for `stored_role == "reader"`; with only reader rows the two sums are equal term by term (`reasoned` from lines 1368-1382 against the removed lines 1367-1371; the existing `test_the_reader_window_counts_only_reader_calls` passes). Unnamed window: `spends` reduces to `state in _SPEND_STATES`, identical to the old tuple.
3. **Load-time validation and decision 457.** No source default or ceiling: the new gate only reads profile values (`role_limits.<role>`) and adds no constant. `"reader"` and `"api_error"` are existing vocabulary (protocol-bound, decision 589). Escalation refusal is a safety/regime rule, classified in the task file. Pre-existing and not changed: a `verification`/`planner` ceiling below `attempts_per_call` loads and then admits nothing (fails closed), because `config.py:12430` and `12532` check only the audit and reader ceilings. Not an over-admission (P3 observation).
4. **Mutants (3, scratch copy under `.tmp/winrev/m`, focused: new file + `test_claude_call_ledger.py`, `-n 2`).** M1, M2, M3 all survived (42 passed each). The author's 7 mutants are in the task file; I did not rerun them. Honest count: 0 of 3 killed by the focused suites (findings 1-3).
5. **Docs vs code.** `configs/README.md` paragraph matches the code (role-named finite ceiling, `<=` window total when it is finite, sum may exceed, escalation refused, reader-only `api_error`, budget hash unchanged). Mismatch: finding 4. `implementation-notes.md` entry matches. Minor wording: "Each ceiling must be `<=` the window total" holds only when the total is finite (`fits_within`, `call_limits.py:97-102`: a `null` total fits any ceiling).

## Checks (measured)

- Focused suites, one command through the slot limiter (`-n 2`, `-p no:cacheprovider`, basetemp under `.tmp/winrev/bt`): `test_claude_ledger_window_roles.py` + `test_claude_call_ledger.py` + `test_claude_arm_ledger.py` + `test_claude_ledger_recheck.py` = 176 passed, 10 failed in 31.55 s. All 10 failures are in `test_claude_ledger_recheck.py` (the prompt-enhancer recheck, e.g. `assert result.enhanced_prompt == EQUIVALENT` got `None`); that file has no `reader_window` or `role_limits` use (grep) and runs an unnamed ledger, where the changed `spends()` is identical to the old code, so I attribute them to something else (`reasoned`; base not rerun, the import-origin guard of `tests/conftest.py` blocked a base overlay run). The new file and the two ledger files passed in full (22 + 20 + arm ledger).
- Mutant runs: 42 passed each (M1, M2, M3).
- Test sets `config_profiles`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `digest_pins`, `changed_module_importers`: `not_run` (the brief limits suites to the new file and the ledger tests); the author reports a 176-profile sweep with 0 changes (not re-measured).

## Coverage table

| Dimension | Result |
|---|---|
| Over-admission: role ceiling, window total, retries, crash, concurrency | clean (reasoned from `BEGIN IMMEDIATE` and state sets; no over-admission found) |
| Role not enabled / no finite ceiling | load gate clean; ledger layer does not check enablement (pre-existing, client gate) |
| `api_error` per-row-role rule | clean (reader-only byte-identical; storm bounded by `max_api_errors`; probe 3 of 3) |
| Budget hash | clean (`_evaluation_budget_hash` untouched) |
| Load validation, decisions 315/457 | clean (no constant, finite-ceiling per enabled role, escalation refused, message names the role) |
| Store-transfer check sees other roles' spend | clean (`test_the_store_transfer_check_sees_the_spend_of_the_other_roles`) |
| Tests fail when the rule is reverted | partial: 0 of 3 of my mutants killed (findings 1-3) |
| Docs match code | one stale comment (finding 4) |
| Secrets, lifecycle, network | clean (no process, no network; tests use tmp ledgers) |

## Class sweep

- Finding 1: bug class "per-role accounting split without a matching test of the shared cap"; siblings probed: error stop (probe, correct), total cap (`test_the_window_cap_is_reached_before_the_reader_ceiling`, killed by the author's M4), role cap (author's M3), reader-only `api_error` (author's M1/M2). Only the error stop is unpinned.
- Finding 2: "role-enabled predicate narrowed to one switch"; siblings: `audit`, `verification`, `reader` are single switches, so only `planner` has two.
- Finding 3: "weight dropped on one of two caps"; the total cap uses `weight` (line 1385), so only the role cap is exposed.
- Finding 4: "single-role comment survives a rule change"; sibling comments: `configs/README.md` (updated), `tests/unit/test_demo_overlay_655.py:92` (updated), `test_demo_overlay_655.py:102` ("No second paid role: only the reader is on") is a statement about the committed overlay and stays true.

## Cleanup

- Scratch `.tmp/winrev/` (scratch tree of 48 MB, mutate script, probe test, basetemps) removed before handoff; no process started.

## Handoff

- **Current status:** review complete, verdict ACCEPT, 4 P3 findings.
- **What was already done:** full read of both modules and the new tests, focused suites, 3 mutants (all survived), 1 probe of the error stop, doc cross-check.
- **What the next agent must do:** optionally add the three tests (findings 1-3) and reword the overlay comment (finding 4; re-pin if the overlay is digest-pinned).
- **What must not be repeated:** the ledger source read; the three mutants M1-M3 (replace the tests, then rerun them).
