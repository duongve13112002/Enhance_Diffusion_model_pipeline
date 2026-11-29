# Decisions Index: closed rows 2026-11-29

Rows moved verbatim out of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (decisions 165, 263). Read by `tools/agent-workflow/decision_rows.py`; change only through `decisions_archive.py`.

[full]: DECISIONS_INDEX-full-pending-20261124.md

<!-- manifest ids=654,743,754,721,713,715; sha256=d4b24ddd86f09171dd9d66d54882e0c7d95f3b76f6a5c57b3b99af650c3ed578 -->

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 654 | 2026-11-22 | Option A: keep the 614 writer-boundary check; trust exactly the measured capability SID in the Git-ignored local Codex profile only, never in committed defaults; sha256 pin stays. [full] | applied: .tmp/pm-state/codex.local.json | ops |
| 743 | 2026-11-26 | User "2. 740 ok": an auto-bundle size refusal (`retrieval_failed:<size code>`) is waivable at the S25 gate only through the decision-728 resolution (fix commit + hashed evidence, code listed in the gate config); without it the gate fails `references_zero`. | applied: scripts/r3_e2e/resolution_check.py | 728, 740, S25 |
| 754 | 2026-11-27 | User "Ok nha" to the PM's Q50 + Q53 (2026-11-27 06:5x): agy reviews use Gemini Hydrogen (Neon is gone); the agy guard's profile-configured read-only exception for the own worktree's `.agents/skills` (commit 8333c078) is approved. Same message: the r6d C11 image "chỉ hơi giống áo dài thôi chứ thấy ko đúng lắm á" (agrees with the PM verdict `intent_not_met`). | applied: tools/agent-workflow/hooks/agy_guard.py, tools/agent-workflow/agy_profiles.json, .tmp/pm-state/agy.local.json | 742, 746 |
| 721 | 2026-11-25 | Q30 A: cost CSV, then purge retired transcripts > 3 days. [full] | applied: .tmp/pm-state/worker_costs_721.csv | S32 |
| 713 | 2026-11-24 | agy: user account + peer hook guard. [full] | applied: tools/agent-workflow/hooks/agy_review_guard.py, tools/agent-workflow/gemini-review.ps1 | 708, 710 |
| 715 | 2026-11-25 | Q26 A: 2 pytest if >= 12 GiB free. [full] | applied: tools/agent-workflow/test_slot.py, tools/agent-workflow/test_slot.json | 703 |
