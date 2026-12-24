# Decisions Index: full text of condensed pending rows 2026-12-23

Verbatim copies of rows of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) whose rule cell was condensed (decisions 165, 263). Not read by `decision_rows.py`; searchable with `recall.py`.

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 823 | 2026-12-03 | User "Ok theo đề xuất nha" = option A for Q113-Q118. Q113: Vast profile embedding `time_shared` with max wait 30 s (exclusive GPU while running, queued turns); missing value refused. Q114: perf0 gets one extra fix round (F8 preflight written only after the stage check, F9 fixture). Q115: job cap 3 -> 4 in the dev and linux-h200 claude-merged-escalation example overlays; ledger window ceilings unchanged. Q116: explicit generation `n` ceiling 2 in the c11 laptop-3 gen overlay; missing ceiling refused. Q117: AUD-023, a frozen valid N/A requirement no longer blocks the final count check when every other evidence gate passes; turning an applicable requirement into N/A still goes to review. Q118: AUD-030, the Qwen-Image Safetensors result label comes from the selected bundle with a manifest check; GGUF path unchanged. Status: cifix12 Q115/Q116, afix-v23 turn B Q117/Q118, perf0 Q114, Vast profile Q113. | applied: pending | 819, 821 |
