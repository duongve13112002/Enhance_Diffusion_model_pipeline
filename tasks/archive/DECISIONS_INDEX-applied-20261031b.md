# Decisions Index: applied rows archived 2026-10-31 (b)

Rows moved verbatim from [../DECISIONS_INDEX.md](../DECISIONS_INDEX.md) to make room for decision 556. Both are closed: 550 lives in `.agents/ORCHESTRATION.md` section 9; 552 was evaluated and not adopted (`docs/note/R3-graphify-evaluation.md`). 2026-11-04: 553 and 554 moved for decision 558 (both merged in code, cited files); 555 and 556 moved for decision 559 (both applied, cited files).

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 550 | 2026-10-31 | Related tasks go to one worker; another agent reviews. [full](archive/DECISIONS_INDEX-condensed-rows-20261031.md) | applied: .agents/ORCHESTRATION.md | ORCHESTRATION s9 |
| 552 | 2026-10-31 | Graphify trial: pinned, project-local, code-only, no LLM or hooks; adopt only if measured better. [full](archive/DECISIONS_INDEX-condensed-rows-20261031.md) | applied: docs/note/R3-graphify-evaluation.md | not adopted (user "ko ok thì ko dùng") |
| 553 | 2026-10-31 | Ref-stage failure label; demo-2 scope fix; rerun <= 2 calls. [full](archive/DECISIONS_INDEX-condensed-rows-20261031.md) | applied: src/image_correction/correction_gate.py | T-REF-SCOPE |
| 554 | 2026-10-31 | Planner flag sentence + replay test; demo timeout 60 s (local only); rerun <= 2 calls. [full](archive/DECISIONS_INDEX-condensed-rows-20261031.md) | applied: src/image_correction/requirement_planner.py | T-PLANNER-FLAG |
| 555 | 2026-10-31 | User "chọn option A2" (454 gap): the audit stage selects local, Claude or Gemini by config with one neutral receipt + invalid-reply capture; Qwen-only audit features work with every provider (2B); other stage gaps become tasks (1A); then demo 2 on Haiku <= 6 calls; Gemini "nếu cần thiết" (3B): <= 2 calls, audit check only. | applied: src/image_correction/audit_receipt.py | T-AUDIT-NEUTRAL |
| 556 | 2026-10-31 | User "Ok tui accept nha" (caption peer proposal): at most 3 busy CLI workers per project (each side 3); test slots stay 2. | applied: docs/shared/AGENT_PEER_RULES.md | peer pin 5FB544E5 |
