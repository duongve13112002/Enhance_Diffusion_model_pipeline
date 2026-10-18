# Lessons learned: entries archived 2026-10-18

Verbatim entries moved out of `tasks/LESSONS_LEARNED.md` (token economy, decision 263).

- **2026-10-18 D7D8 and SAM 3 merges, hash scopes and doubles missed again (recurs):** `cli.py` imported a new module, so 15 `test_evidence_hash_scopes` tests failed at merge; a construction double in `test_r3_precision_fix1` lacked the new `counts_worker_loads` kwarg; neither implementer, reviewer nor Step 0 flagged that bound 06/07/07s evidence goes stale. Prevention: every brief touching a hashed file (`rg -l '"<file>.py"' src`) names `test_evidence_hash_scopes.py` and the requalification it causes; for a new constructor kwarg run `rg -l "<Class>" tests`.
- **2026-10-17 agy update, unreadable tool files:** grant `(OI)(CI)` on the folder only, `icacls <dir>\* /reset` for files (full text archived).

Digest bullet moved verbatim from "Environment, storage and cleanup":

- Check encoding before parsing Windows review artifacts (BOM: `utf-8-sig`), preserve archived bytes, keep create-only archive operations idempotent. Bundle verification, stale-evidence inventories and PowerShell Python snippets go in script files.
