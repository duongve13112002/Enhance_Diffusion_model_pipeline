# User standing rules (injected whole at every session start)

The user's decisions are in `tasks/DECISIONS_INDEX.md` (and `tasks/archive/DECISIONS_INDEX-*`). This list holds only rules the user stated, one per line: `Sxx | rule | source | check`. Check `remembered only` = no gate yet (the audit starts there). Rules in CLAUDE.md are not repeated. Budget: `doc_budgets.json`.

S01 | Never assume; unclear means ask. Ask only what is the user's: new product meaning, overriding a decision, paid calls beyond budget | 2026-10-22 "ko dc assumption j cả nha nếu ko rõ thì bắt buộc hỏi tui nha" | remembered only
S02 | Do every decidable next step yourself; the user must not chase | 2026-10-11 "đừng để tui giục" | remembered only
S03 | Never re-ask a settled point: grep memory, DECISIONS_INDEX plus archive row, `recall.py search` first | decision 299e | `question_guard.py` G4 (a repeated option needs `reopens` + user words; warns, 503)
S04 | Outcome-deciding defaults (route, verifier, deadline, fail-closed) go to the user with an example BEFORE an expensive run; smoke one job and read its record | 2026-10-18 "bạn hay tự quyết định sau đó nó lại fail và làm lại rất tốn usuage" | `run_approval_gate.py check`, `preflight_check.py`
S05 | Paid run = per-run go; budgets are ceilings: Haiku 439 gen rerun 500 total, Gemini check after 439 max 10, no Vast spend without go | decisions 365, 478, 491, 480, 417 | ledger limits in the run profile
S06 | Questions: board plus Vietnamese `cau-hoi-cho-ban.md`, recommendation and example, end "Việc bạn cần làm:"; read the board every wake | agreement 2026-10-11, decision 503 | `question_guard.py` G4 (`checked_against` line, repeated options; warns, 503)
S07 | GPU: `nvidia-smi` first, tell the peer "starting GPU job"/"GPU free", busy = recheck every 30 min and never kill, one heavy model | memory gpu-shared-wait-30, gpu-peer-agent; `docs/shared/AGENT_PEER_RULES.md` | `gpu_preflight.py` (memory, lease)
S08 | Each GPU test: one job, STOP, PM verdict per image after opening the ORIGINAL input | decision 439, memory gpu-per-image-review | G2 `previous_job_gate.py` + `pm_verdict.py` (required `--verdict-gate` of both e2e drivers refuses a run while an earlier job lacks a bound verdict)
S09 | Build every approved feature before the GPU round; requalify once | 298d "Tui nghĩ nên làm trước nha để test 1 lần luon" | remembered only
S10 | Round: laptop gen 10 + edit 10 (list shown first); Vast ONE L40S at most 480 min, all GGUF, is the R-261 gate | decisions 504-509 | remembered only
S11 | L40S VLM Qwen3.8-27B GGUF UD-Q2_K_XL + mmproj-F16; the 8 GB laptop's 2B is a VRAM stopgap (2B not OK = Haiku) | decisions 218, 408, 222, 236 | remembered only
S12 | Push freely to `r3-batch-20261011`; repo public only during an Actions run; never push during a run; main only after green CI, GPU round and audits; "merge" = into the batch | decisions 259, 260, 270, 277 | `push_guard`, `ci_wait_private.ps1`
S13 | Every user decision enters DECISIONS_INDEX in the same session with an `applied:` marker | memory stay-on-flow | `decisions_applied.py check`
S14 | Delegate per `.agents/ORCHESTRATION.md` (read it before each assignment); at most 8 running agents; workers only via `cli_worker.py` | decisions 500, 501 | `cli_worker.py`
S15 | Reuse warm agents; a LARGE new build gets a fresh worker when the warm one is above ~120K; retire above ~250K or on an area change; TTL expiry per ORCHESTRATION | 2026-10-28 "sau bạn retire agent mà ko cho agent tiếp tục dc sử dụng nhỉ ... hơi tốn token"; 2026-10-29 "những chia sẽ cua agent kia bạn note vô nha" | remembered only
S16 | Every brief: Step 0 then STOP, footer, `Kind:`, R-IDs (feature), class test sets (code), "`ANTHROPIC_BASE_URL` unset" | decisions 183, 336 | `brief_lint.py` via `cli_worker.py start/send`
S17 | Effort per task: high for builds, P2+ and high-risk reviews; medium for lint, merge, pins, P3 | decision 513 | remembered only
S18 | Reviews: Gemini first, else Sonnet; Haiku reviews only Haiku work; high-risk = pre-mortem plus 2 reviewers | decisions 377, 130 | remembered only
S19 | Relay every worker finding in full, conflicts with decisions first; check a cited decision verbatim before relaying a question | memory relay-all-findings | remembered only
S20 | Each own mistake gets a line with its prevention rule or gate | 2026-10-17 "Trước khi dừng hẳn bạn tự liệt kê lỗi sai đã làm dc ko nhỉ và note lại để khỏi tại phạm" | memory pm-mistake-log
S21 | Scout audit for forgotten plan items once per wave and before a long away | 2026-10-28 "bạn lại quên task rùi này nếu cần nhờ agent support bạn tìm những gì bạn quên nha"; 10-30 "thường xuyên kiểm tra plan" | `audit_brief.md`
S22 | Periodic audit: Haiku 5.5, effort high, profile `scout`, one-shot, read-only; daily while work is active, before every GPU round, once after T-MEM; input = `audit_extract.py` digest + this file; each rule met / not met / cannot tell with an evidence path; the PM verifies every "not met" | 2026-10-29 "gọi agent kiểm tra định kỳ ... tui suggest dùng haiku 5.5" | `audit_brief.md`, `audit_extract.py`
S23 | Config everything: no source constant for a limit, window, provider or model; an absent key is refused | decisions 315, 457 | config sweep tests; G3 `test_src_no_literal_tables.py` (literal grant tables ratchet, ceiling 0)
S24 | Lean live files within their character budgets; repo text English, replies to the user in Vietnamese | decisions 165, 263 | `doc_budgets.json` via `session_context.py`
S25 | Facts from the store or the run record, never from memory; references 0 = pipeline bug | 2026-10-18 "bạn lại làm sai requirement và quên những gì đã disscuss" | G1 `preflight_check.py` `references_zero` (reasons only from `zero_reference_allowed_reasons`)
S26 | Supervisor every 45 min while work is active, never 120 | memory supervisor-cadence-45 | `pm_invariants.py`
S27 | Multilingual: no per-language spelling or negation rules; prefer model-based checks | memory multilingual-no-rule-growth | remembered only
S28 | A status-update request also refreshes tracked `tasks/STATUS.md` | memory stay-on-flow | remembered only
S29 | Wait for the user only on a truly important decision, else keep working | 2026-10-28 "nếu quyết định nào quan trọng thực sự cần tui thì bạn mới chờ đợi tui còn ko cứ tiếp tục làm nha" | remembered only
