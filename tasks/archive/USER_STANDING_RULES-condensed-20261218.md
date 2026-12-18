# User standing rules, verbatim originals condensed on 2026-12-18 (fix1007a)

Source cells and wording shortened in [USER_STANDING_RULES.md](../USER_STANDING_RULES.md) to meet its character budget (decisions 165, 263). Original lines, unchanged:

S15 source cell: 2026-10-28/29 (archive); 716 "27 A nha"
S21 source cell: 2026-10-28, 10-30 "thường xuyên kiểm tra plan"
S32 source cell: 2026-11-16 "Tui muốn nó trở thành quy tắc bắt buộc luôn nha"
S02 source cell: 2026-10-11 "đừng để tui giục"
S06 source cell: agreement 2026-10-11, decision 503
S27 source cell: decision 589, 2026-11-07

S33 | Numbers, not assumptions: each claim/report cites a measured value + source; unmeasured = "unmeasured" + planned measurement | 2026-11-22 "mọi thứ bạn làm cần có số liệu cụ thể nha ko dc assumption hay j cả" | footer item 3
S34 | Classify each defect: accepted limit (measured impact) or must-fix (blocks goal/core requirement); fix only must-fix; never defer hard tasks (e.g. agy dev), report blockers with numbers | 2026-11-29 "đừng chỉ sửa bug quá tiểu tiết", "rất hay né task khó" | remembered only
S35 | Check before acting, never assume; every repeated failure gets a gate | 2026-11-30 "rút kinh nghiệm ... fail lệnh liên tục, ko kiểm tra mà cứ assumption miết" | `.tmp/pm-scripts/dispatch_check.py` before every worker start/send and agy cell
S36 | Keep one next-tasks list (task, owner, deadline from `Get-Date`, done time), update it every wake and at every task change, tell the user the tasks and deadlines; told to both peer PMs | 2026-11-30 "ghi task bạn sẽ làm tiếp theo vô đâu đó kèm deadline", 07:06 "vụ next_task tui nghĩ là một luật luôn nha" | `.tmp/pm-state/next-tasks.md`
