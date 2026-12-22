# Decisions Index: closed rows 2026-12-22

Rows moved verbatim out of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (decisions 165, 263). Read by `tools/agent-workflow/decision_rows.py`; change only through `decisions_archive.py`.

<!-- manifest ids=1043,1051,1044,1042; sha256=c11e1ea9b9a016686323c848aa4f226f5d398d6a58f083454ca59f986c3ffe85 -->

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 1043 | 2026-12-21 | PM moved to Claude after the Codex quota pause. User “gọi agent thì gọi qua CIL interative”, “codex chỉ là phụ ưu tiên sử dụng claude”, “nhớ giao task cho đúng agent và effort tương ứng”, and GPU notices go to the two peer Claude PM sessions. Workers are Claude Code interactive consoles (907 launcher), model and effort by task. Codex is secondary. Supersedes the native-Codex-only selection of 1022 and 1026. Review, scope and spend rules unchanged. | applied: CLAUDE.md, AGENTS.md, tasks/PM_POLICY.md, .agents/ORCHESTRATION.md, tasks/USER_STANDING_RULES.md | 907, 1008, 1022, 1026 |
| 1051 | 2026-12-22 | User: "bạn thay đổi opus 5.5 thành opus 5.6 và sonet 5.5 thành sonet 5.6 giùm tui nha khi giao task cho claude á vì mới ra mắt": Claude workers run Opus 5.6 and Sonnet 5.6. Runtime Haiku 5.5 roles unchanged. | applied: tasks/PM_POLICY.md, .claude/agents/opus-implementer-high.md | 1043 |
| 1044 | 2026-12-21 | Q111 "A": keep the legacy model marker upgrade (same manifest, full re-hash). Q112 "B nha tại tui thấy chưa ổn": pause L40S preparation; no 30-source list, cut proposal or rental work until the user reopens it. User: "còn nhiều task khác nữa", so the PM continues the other open plan items. | applied: tasks/STATUS.md | 1041, 1042 |
| 1042 | 2026-12-21 | Q110 A approved the [926 design](R3_L40S_READINESS.md#isolated-dino-measurement-924-926). Up to three registered jobs in order, first complete measurement, 30 min including release within 480. No retry, score, cut, rental or execution grant. | applied: tasks/R3_L40S_READINESS.md | 336, 505, 926 |
