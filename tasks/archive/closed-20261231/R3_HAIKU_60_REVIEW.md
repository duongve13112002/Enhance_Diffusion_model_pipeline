> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-60 review (Sonnet 5.5, single pass, decisions 112, 130, 412, 423)

Delta `2c9cfae5..b9e7fcc1`. Read-only review; no Git writes. R-261.

## Verdict: READY

No P0-P2 finding. One P3 (nonblocking).

## Evidence status

- Tests: `not_run`. Free RAM was 17,840 MB, below the brief's 20,000 MB gate. No `step.ps1` was running.
- Own mutants: `not_run`, same reason.
- The "tests fail without the change" claim was checked by reading the diff only, not by running it. Every moved assertion pins 60 (`test_claude_arm_config`, `_ledger`, `_manifest`, `_report`, `_labels`), so with the registry still at 40 they fail. For example, `ClaudeArmAdmission("412","arm-one",60)` would raise and the 60-call loop would stop at the 41st call. Status: reasoned, not reproduced.
- The PM's statement that no `claude_arm_windows` table exists was not re-verified (no ledger access).

## Findings

| # | Sev | File:line | Finding |
|---|---|---|---|
| F1 | P3 | `src/image_correction/claude_settings.py:389` | The comment still says "Hosts sharing one key (8 GB 15, H200 10) split it, so their shares must sum to at most this value". The overlay now sets 30 for the host and 30 for the key. If the H200 also spends 10 that day, the shares exceed the key cap. The code does not enforce the sum (only day <= key), and the note already says the H200 share is the user's to reconcile. Nonblocking: fix the comment wording at the next touch. |

## Coverage table

| Dimension | Result |
|---|---|
| Only the 412 grant changed | Clean. Source diff is one registry value (40 -> 60) plus a comment. The key stays "412", and the ledger path, `ArmAuthorization` shape and `AUTHORIZED_ARM_CEILINGS` derivation are untouched. No other ceiling or new key. |
| 61 refused | Clean. `claude_call_ledger.py:145-146` refuses `ceiling > grant.ceiling`. `claude_settings.py:453` bounds the profile value to `<= ceiling`. `claude_arm_manifest.py:107` bounds the job count by the window size. Tests cover 60 admitted and 61 refused in the admission, profile, manifest and reservation paths. |
| Changed ceiling refused for an open window | Clean. `claude_call_ledger.py:693-694` raises when the stored `(arm_id, ceiling)` differs. The test loop adds 60. Because the window is not yet open, the 40 -> 60 change conflicts with no stored row. |
| Day caps: no source ceiling, day <= key | Clean. `ClaudeEscalationBudget` has only `ge=1`, day <= key and job <= day (`claude_settings.py:386-405`). The new test checks 30/30, a non-default 12/20, refusal of 0, 0 and 31/30, and a missing field. |
| No arm call outside window/ledger | Clean. No arm call-path code changed. Admission still goes through `ClaudeArmAdmission` and `_arm_used` in the same transaction (`claude_call_ledger.py:693-696`). |
| CLAUDE.md == AGENTS.md; both match the note | Clean. `cmp` reports them identical. The rule line says 60 and cites 423, matching the note and the overlay. The `implementation-notes.md` entry matches. |
| Stale 40 references | Clean. A grep of `src`, `configs` and the arm note finds only the intentional history mentions. `N067` row 9.8 (40 Gemini calls) is an unrelated decision-184c rule. |
| Decision-315 literal classes | Clean. The ceiling stays the one safety-bound literal (user spend grant, source decision index). `max_window_calls` and the day caps are profile values (configurable). The overlay's pinned manifest digest is unchanged. |
| Configuration audit rows | Clean. Rows are present, with override and refusal tests named. |
| Docs/comments consistency | One P3 (F1). |

Result: READY.

## Gemini review (second reviewer, delta to `8d9e274e`)

Verdict READY; no P0-P2; its only P3 is F1, already fixed in `8d9e274e`. Confirmed CLAUDE.md and AGENTS.md byte-identical and within budget.

## PM integration

F1 comment fixed by the PM. Merge tests: every test file importing `claude_settings` or `claude_call_ledger` (CI-FIX18 lesson).
