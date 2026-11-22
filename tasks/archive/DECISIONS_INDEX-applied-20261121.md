# Decisions Index: applied and superseded rows archived 2026-11-21

Rows moved verbatim from [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (byte-identical to the live rows at commit feadf79d). Row 633 is superseded by 641 (2026-11-21).

| Id | Date | Rule | Marker | Area |
|---|---|---|---|---|
| 566 | 2026-11-05 | VL-2B 1024 text arm, cosine 0.42; FA shortfall, GPU remeasure. [full](archive/DECISIONS_INDEX-applied-20261031b.md) | applied: tests/unit/test_vl_dense_gate_profiles.py | merged `b9ed7841` |
| 568 | 2026-11-05 | No fix loops: root cause + class audit first (S31). [full](archive/DECISIONS_INDEX-condensed-rows-20261106.md) | applied: tools/agent-workflow/brief_lint.py | gate `root-cause` |
| 582 | 2026-11-06 | Gemini approach note goes to the implementer. | applied: .agents/ORCHESTRATION.md | scout |
| 583 | 2026-11-06 | Gemini out: Haiku writes notes; gate reviews stay Sonnet, Haiku extra only. | applied: .agents/ORCHESTRATION.md | S18 |
| 584 | 2026-11-06 | API (key, pipeline) differs from agent (CLI/agy, code). | applied: tasks/PM_POLICY.md | terms |
| 603 | 2026-11-08 | 98% stop; superseded by 611. [row](archive/DECISIONS_INDEX-condensed-rows-20261108.md) | applied: tasks/DECISIONS_INDEX.md | ops |
| 613 | 2026-11-08 | 5 busy, all families, no minimum. [row](archive/DECISIONS_INDEX-condensed-rows-20261108.md) | applied: docs/shared/AGENT_PEER_RULES.md | ops |
| 616 | 2026-11-08 | "5 nha ... tiết kiệm usage nhưng tối đa chất lượng code": 613 confirmed (5 busy, same as the caption project); fill idle slots only with work that raises code quality (scouts, reviews), never filler. | applied: docs/shared/AGENT_PEER_RULES.md | ops |
| 633 | 2026-11-08 | "Giờ đã 98% usuage rùi nha đừng xài claude nữa nha": no new Claude worker (Haiku, Sonnet, Opus) until the weekly limit resets; running Claude workers stopped; work goes to Codex (GPT 6.1 Sol) and Gemini; PM turns kept minimal. | applied: h-ncls-t4 stopped | ops |
