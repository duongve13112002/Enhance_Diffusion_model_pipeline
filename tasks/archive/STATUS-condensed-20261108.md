# STATUS rows moved verbatim on 2026-11-08 (character budget, decision 263)

Live file: [STATUS.md](../STATUS.md). Both items are merged; their open P3 points stay valid.

| Demo-2 fixes (T-V20-ENH, T-PURGE-LEFTOVERS, T-SCHEMA-DIAG, T-REF-SCOPE, T-PLANNER-FLAG) | 547, 548, 551, 553, 554; R-261, R-236, R-262 | All merged (last `9de5f1d1`, planner V21); rows verbatim in [archive](archive/STATUS_R3_2026-10-31.md). Open P3: CI flake `test_cancelling_during_the_call_settles_the_ledger_row`; `merged_concept_source.py` turns a concept 403 into "no concepts". Next: FLUX requal 1031e, demo 2 edit9 (<= 2 calls), e2e-027 retest (547) | |
| T-AUDIT-NEUTRAL | 555, 454; R-093, R-261 | Merged `65098e36`. Open P3: no cloud placement-lineage fixture; capture dir not checked vs `claude.evidence_directory`; edit-call existence unverifiable for violated plans; intermittent `test_cloud_audit_features` gemini replan under `-n 2`. Next: FLUX + Qwen-Image requal, demo 2 on Haiku (<= 6 calls), 1A tasks. Full row: [archive](archive/STATUS-condensed-20261106.md) | [task](R3_AUDIT_NEUTRAL_TASK.md) |
