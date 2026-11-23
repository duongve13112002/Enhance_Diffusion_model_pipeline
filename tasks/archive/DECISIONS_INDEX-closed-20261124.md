# Decisions Index: closed rows 2026-11-24

Rows moved verbatim out of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (decisions 165, 263). Read by `tools/agent-workflow/decision_rows.py`; change only through `decisions_archive.py`.

<!-- manifest ids=687,690; sha256=7b5c029249d2fd95c0064566e6cab6b897e56ab9aecfbc8451fb36df317ea24e -->

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 687 | 2026-11-23 | Role ceilings inside window `store-transfer-649` may be raised as the demo needs without asking again, as long as the window total stays within 5,000 calls; spend economically (repairs count). [full] | applied: src/image_correction/claude_call_ledger.py, scripts/raise_window_ceilings.py, configs/overlays/demo-8gb-store-reader.yaml | 649, 664, 669 |
| 690 | 2026-11-23 | `tasks/DECISIONS_INDEX.md` live budget raised from 35,000 to 55,000 characters so every pending rule stays live without loss; other budgets unchanged (user: "THeo bạn khuyến khích nha" = option A). | applied: tools/agent-workflow/doc_budgets.json | 165, 263 |
