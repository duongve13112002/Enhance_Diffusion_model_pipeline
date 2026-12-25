# R3-WINDOW-SHARE: a labelled, capped share of a named Claude window

- **Question:** how can the web test page run the round's own flow with typed prompts on the round's 500-call ledger, at most 120 calls, never as round evidence and without a new budget?
- **R-IDs / decisions:** R-267, R-261; decisions 1087, 1088.
- **Modules:** `claude_settings.py` (`ClaudeWindowShare`, `ClaudeNamedEditCallDemand`, `ClaudeNamedPrimaryRoles.unregistered_prompts`), `claude_call_ledger.py` (`_admit_share`, `_share_used`, `read_capacity_snapshot`, `read_ledger_share_calls`), `claude_arm_manifest.admit_primary_job`. Keys: [configs/README.md](../../configs/README.md#claude-window-share).
- **Verification:** code and CPU tests on synthetic ledgers (`tests/unit/test_claude_window_share.py`, two-process races, Hypothesis property, targeted mutants). No live call; the live round ledger was never opened.

## Rules

| Part | Rule |
|---|---|
| Who is tagged | Every reservation made through a profile that declares `window_share`: planner, reader, audit, verification, rewrite, reference check, concept selection and OCR, for a registered prompt too. The id comes from the ledger's own settings; a caller that names another id is refused. |
| Cap | Counted in the reservation's own `BEGIN IMMEDIATE` transaction, after every window, role, job, day, error and USD check. A full share raises `ClaudeWindowShareExhaustedError` (outward code `budget_exhausted`) and writes nothing. |
| What counts | Admitted attempts of tagged calls in every state but `cancelled`. Failed and ambiguous calls stay counted: they may have been billed. |
| Window | Unchanged. The share is outside the budget hash and only narrows its own profile, so a round profile and a share profile open one file. |
| Tables | `claude_call_shares(call_id, share_id)` and the append-only `claude_share_limits` (each cap a share was opened with or changed to, the use at that moment). Created by the first share reservation; a ledger without them keeps working and a round profile never adds them. |
| Integrity | A tag without its reservation refuses the operation (the file was altered). |
| Admission | `admit_primary_job` is the one rule of the four sites that ask a manifest (rewrite, reference verifier, concept selection, generation verifier). Registered: as before. Unregistered: only under `admit_in_share`, only for the named primary grant's own pinned manifest. Only the prompt's SHA-256 is read. |

The planner, reader and audit calls of a named window never ask for prompt registration. That was so before this change; it is why the ledger, not the four sites, applies the share.

## Leaving the share out of a round report

- `read_ledger_state_counts(path, settings, exclude_shares=True)`: rows per role and state without tagged calls. Without the flag it stays the whole window's spend, which a budget check needs.
- `read_ledger_share_calls(path, settings)`: `call_id -> share_id` of every tagged call; empty for a file without the table.
- SQL, on a file that has the table: `SELECT role, state, COUNT(*) FROM claude_call_reservations WHERE call_id NOT IN (SELECT call_id FROM claude_call_shares) GROUP BY role, state`.

## Reading what is left, without reserving

`read_capacity_snapshot(paths, claude.ledger)` opens the file `mode=ro` (a missing file reads as unused): `share_remaining`, `window_remaining`, `smallest_role_remaining` (`((purpose, role), calls)`, roles with a ceiling of 0 left out), plus `share`, `role_spend` and `role_ceilings`.

## Limits

- A new `share_id` starts a new count. The window's own limits still hold; whoever approves the profile approves the id.
- Never run the web page during a round job: the round runner's call delta counts whole-ledger rows, so a page call would be booked to that job.
- OCR rows follow the OCR `owner_profile`. A share profile with the Claude OCR reader must name itself there, or its OCR calls are not tagged. The web page checks this before an entry is ready (`ocr_service_profile`).
- The snapshot is a reading. Another process may reserve after it; only the reservation decides.
