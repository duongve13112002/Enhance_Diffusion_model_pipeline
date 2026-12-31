> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-DOC-CONDENSE handoff

Docs only (decisions 165/263). Configuration impact: None (documents only; no runtime, config or profile change). `tasks/STATUS.md`, AGENTS.md, CLAUDE.md, code and configs untouched.

## Result

| File | Chars before | Chars after | Budget (95%) | Moved where |
|---|---|---|---|---|
| `tasks/DECISIONS_INDEX.md` | 58,700 | 33,245 | 35,000 (33,250) | 15 applied rows verbatim to [applied-20261016b](archive/DECISIONS_INDEX-applied-20261016b.md) (368, 369, 372, 379, 380, 383, 386, 390, 391, 393, 394, 398, 403, 404, 409; 353 and 356 were already in [applied-20261016](archive/DECISIONS_INDEX-applied-20261016.md)), one pointer row in the index. Full original text of 45 pending rows (341-408 subset) verbatim to [pending-full-20261016](archive/DECISIONS_INDEX-pending-full-20261016.md); each live row keeps `applied: pending`, its Remainder and a `[full]` link |
| `tasks/LESSONS_LEARNED.md` | 20,847 | 18,981 | 20,000 (19,000) | Whole pre-condense file verbatim to [pre-condense-20261016](archive/LESSONS_LEARNED-pre-condense-20261016.md); the three 2026-10-16 "Recent entries" verbatim to [entries-20261016](archive/LESSONS_LEARNED-entries-20261016.md), their prevention rules folded into the digest ("Copied-tree and worktree runs", "A CI shard that stalls") |
| `tasks/PM_POLICY.md` | 14,805 | 13,640 | 14,500 (13,775) | Whole pre-condense file verbatim to [pre-condense-20261016](archive/PM_POLICY-pre-condense-20261016.md). Dropped: the user quote in the CLI section, Codex/Sol routing of Claude-scarce mode (Codex ended, 209; 292c kept), duplicated compaction numbers (now "from the worker profile", 379), tool-list detail (link to the README), shortened headings |

"Before" is measured on `git show HEAD:tasks/<file>` with the budget checker's counting (utf-8-sig text length).

## Checks

- Budget measure (utf-8-sig length, same as `session_context.py`): all three under 95%.
- `decisions_applied.py check`: before bad 14, pending 41; after bad 0, pending 47 (rows 401, 402, 405-408 became single-line rows with a valid `applied: pending` marker).
- Both new decision archives checked row by row against `git show HEAD:tasks/DECISIONS_INDEX.md` with a scratch script: every archived row is a verbatim substring of HEAD.
- Link check (scratch script over relative links of the three files): no broken link. Anchors into PM_POLICY changed only for the Gemini one-line form (updated). The remaining `PM_POLICY.md#L..` mentions are line references inside closed review records, left as history.
- `tests/unit/test_r3_audit_nonhook.py -k "p11_real_decision_ids or p14"` through `test_slot.py`: 2 passed. `doc_id_unique.py` reports three duplicate note ids in `docs/note/` (N070, N072 and one more) that predate this task and are outside its scope.
- Not run: full suite (worktree rule), mutation testing (no code).

## Deviation to review

The brief asks to archive applied rows only, but only 15 rows were applied (about 8K chars) and the file needed to lose about 11K. I therefore also condensed pending rows with the existing "verbatim archive plus `[full]` link" convention. No pending row lost its marker or its Remainder; the full text is one click away. The PM may want to look at rows 341-408 once.

## Current status

Done and verified; not committed (no commit was requested).

## What was already done

Measured, condensed and archived the three files; verified archives and links; scratch under `.tmp/r3-doc-condense/` removed.

## What the next agent must do

PM: review the pending-row condensing, then commit. `tasks/STATUS.md` is still over budget and PM-owned (not touched here). Decision 373(7) vs PM_POLICY ("Haiku implements medium tasks") is a known text conflict recorded in the 373 row Remainder; this task did not change rules.

## What must not be repeated

Do not re-measure or re-condense these three files; do not move rows 365, 389, 395-397, 399-402 or 405 again (they stay live). Do not drop a `[full]` link when editing a pending row.

## Fix round 1

Gemini review `.tmp/agy-work/doc-condense-g/REVIEW.md` (mechanical, docs only):

- F1 (P2): `[full]` link appended to the Remainder cell of live rows 365, 388, 389, 395, 396, 397, 399, 401 and 402. Each verbatim original from `a5999d6b` was already in the archive; none was appended for this.
- F2 (P3): row 400 verbatim original from `a5999d6b` inserted into the archive before row 401; row 400 links to the archive too. The archive's "shortened only lightly" header now lists 400.
- F3 (P3): live header range corrected to `rows 341-408`.
- Checks: `tools/agent-workflow/decisions_applied.py check` bad 0; `DECISIONS_INDEX.md` 33,825 characters (budget 35,000, measured as in `session_context.py`), so no extra row was archived; script check: all 46 `[full]`-linked live rows have their id in the archive (ids 341-408).
- Not run: full suite (worktree rule); no code changed.
