# Decisions Index: closed rows 2026-11-24

Rows moved verbatim out of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (decisions 165, 263). Read by `tools/agent-workflow/decision_rows.py`; change only through `decisions_archive.py`.

<!-- manifest ids=710,709; sha256=b11fef6204b7e7915e75805ed229b4b923b92b9cf12cc78f29e82284ef5b1ca6 -->

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 710 | 2026-11-24 | "Bạn cứ dùng nha tại vì bạn xài hoài có bị sao đâu miễn sao đừng spam quá là dc nha" (board Q22 = C); the account owner, relayed by the peer PM: at most 6 Gemini agents in total across the three sessions (2 concurrent agy jobs per PM). | applied: `.agents/ORCHESTRATION.md`, `tasks/PM_POLICY.md`, `tools/agent-workflow/README.md` | 695, 709 |
| 709 | 2026-11-24 | "mặc dù gemini mới ý thì chưa dev dc nhưng vẫn QA/check document/tìm đường trước dc nha do đó áp dụng luôn nha", "nhớ thay đổi document trong tools orchestator agent luôn nha", "càng sớm càng tốt nha nhưng ko dc quên target của project nha": Gemini 4 works now as reviewer, scout and docs checker through agy-runner; docs follow. | applied: `.agents/ORCHESTRATION.md`, `tasks/PM_POLICY.md`, `scripts/agy-runner/invoke-job.ps1` | 708 |
