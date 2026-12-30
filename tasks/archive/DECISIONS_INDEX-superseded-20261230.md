# Superseded worker-split rows, moved verbatim 2026-12-30 (replaced by 1178, 1179, 1190)

| # | Date | Rule | Status | Related |
|---|---|---|---|---|
| 1153 | 2026-12-28 | "bây giờ tui muốn codex ko main dev mà bạn tuần tự chia dev cho codex và claude code nha": Codex is no longer the main development worker; the PM hands development tasks to Codex and Claude Code in turn (replaces the worker order of 1099; Claude stays PM; only these two, interactive CLI, same rules). Reviewer: see 1154. | applied: CLAUDE.md, AGENTS.md, .agents/ORCHESTRATION.md, tasks/USER_STANDING_RULES.md | 1099, 1104, 1110 |
| 1154 | 2026-12-28 | 244 "Bên kia review (Recommended)": the tool that did not build a task reviews it (Codex builds, Claude Code reviews; Claude Code builds, Codex reviews); still one fresh reviewer per task. | applied: CLAUDE.md, AGENTS.md, .agents/ORCHESTRATION.md | 1153, 1022 |
| 1163 | 2026-12-28 | "tui muốn tiếp theo bạn tập trung và chế độ claude sẽ làm dev chính nha và codex sẽ làm QA nha": from now on Claude Code is the main development worker and Codex is the QA (review) worker; replaces the alternation of 1153 and the reviewer rule of 1154 (the reviewer is Codex); cap, interactive CLI, one fresh review and two rounds unchanged. | applied: pending | 1153, 1154, 1104 |
| 1176 | 2026-12-29 | "Bây giờ tui cần bạn bật mode codex only nha và gọi claude khi cần thiết nha": from now on worker tasks (development and review) go to Codex; a Claude Code worker is started only when needed (for example when the provider filter stops a Codex session, decision 1171, or a task Codex cannot do). Replaces the worker split of 1163. Confirmed the same evening ("Ok đúng rùi nha"): a Codex change is reviewed by a second fresh Codex session, and the two Claude workers already running finish their tasks. | applied: pending | 1163, 1171, 1153 |

Applied one-off row, moved verbatim 2026-12-30:

| # | Date | Rule | Status | Related |
|---|---|---|---|---|
| 1146 | 2026-12-27 | "Ok Pm sửa nha bên cạnh đó còn câu hỏi thì hỏi nha": while the terminal hold lasts, the PM itself repairs the pins, inventory rows and fixtures of the nine red tests of CI run 52109155085 at the root; a real runtime regression (the local receipt form) still goes to Codex; remaining questions go to the user. One-off for this CI repair, Codex stays the main dev worker. | applied: src/image_correction/planner_attribution.py, tests/unit/test_operation_retag.py, tests/unit/test_planner_source_image_scope.py, tests/unit/test_audit_receipt_binding.py, tests/unit/test_fix282_multi_kind.py, tests/support/literal_table_inventory.json | 1099, 1137 |
| 1147 | 2026-12-27 | "Ok terminal đã ổn rùi nha": the terminal hold of 20:20 is lifted; worker consoles and worker chats are allowed again. The user is away for a long time afterwards (1027 applies). | applied: pending | 907 |

Closed rows (one-time permission, two finished pauses), moved verbatim 2026-12-30:

| # | Date | Rule | Status | Related |
|---|---|---|---|---|
| 1161 | 2026-12-28 | "cỡ 8h tối nay mọi vc tạm thời dừng nha để tui restart app á do máy yêu cầu cập nhật window": around 20:00 on 2026-12-28 all work pauses for a Windows update and app restart: by then no GPU job, test run, push or CI wait is in flight, every worker console is finished or retired, and the resume state is written; work resumes when the user says so. | applied: pending | 1027 |
| 1165 | 2026-12-28 | "Ok cho phép sửa nha": one-time permission for the PM to mark the single stale row `g02rca` in `.tmp/pm-state/iworkers.json` as retired (its console PID 2460 was reused by a system process after the reboot, so `retire --force-unknown` was refused even from an administrator shell); no other row and no tool code changed; backup `iworkers.before-1165.json`. | applied: .tmp/pm-scripts/clear_stale_row.py | 907 |
| 1188 | 2026-12-30 | "Oh máy tui cần restart ý có gì cỡ 7h45 bạn ghi handoff kèm tạm dừng dc ko nhỉ" — hand off and pause work for a workstation restart by about 07:45 ICT. Preserve current evidence and partial work. The user controls restart and resumption. | applied: tasks/STATUS.md | 1184 |
