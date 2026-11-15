# Verbatim text moved out of tasks/USER_STANDING_RULES.md on 2026-11-16 (decision 165 budget, to add S32)

Rows below keep their old check column; the live rows keep the same rules with a shorter check text.

S03 | Never re-ask a settled point: grep memory, DECISIONS_INDEX plus archive row, `recall.py search` first | decision 299e | `question_guard.py` G4 (a repeated option needs `reopens` + user words; warns, 503)
S05 | Paid run = per-run go; budgets are ceilings: Haiku 439 gen rerun 500 total, Gemini check after 439 max 10, no Vast spend without go | decisions 365, 478, 491, 480, 417 | ledger limits in the run profile
S06 | Questions: board plus Vietnamese `cau-hoi-cho-ban.md`, recommendation and example, end "Việc bạn cần làm:"; read the board every wake | agreement 2026-10-11, decision 503 | `question_guard.py` G4 (`checked_against` line, repeated options; warns, 503)
S08 | Each GPU test: one job, STOP, PM verdict per image after opening the ORIGINAL input | decision 439, memory gpu-per-image-review | G2 `previous_job_gate.py` + `pm_verdict.py` (required `--verdict-gate` of both e2e drivers refuses a run while an earlier job lacks a bound verdict)
S22 | Periodic audit: Haiku 5.5 high `scout`, one-shot, read-only; daily while active, before GPU rounds; met/not met/cannot tell + evidence; PM verifies "not met" | 2026-10-29 (verbatim: archive) | `audit_brief.md`, `audit_extract.py`
S23 | Config everything: no source constant for a limit, window, provider or model; an absent key is refused | decisions 315, 457 | config sweep tests; G3 `test_src_no_literal_tables.py` (literal grant tables ratchet, ceiling 0)
S25 | Facts from the store or the run record, never from memory; references 0 = pipeline bug | 2026-10-18 "bạn lại làm sai requirement và quên những gì đã disscuss" | G1 `preflight_check.py` `references_zero` (reasons only from `zero_reference_allowed_reasons`)

## tasks/AGENT_BRIEF_FOOTER.md condensed wording (same day, to add item 17)
- item 2 old tail: "Denied (permission/policy): report, do not retry or reword; your own malformed input (patch, syntax): fix it."
- item 5 old: "Mutants and probes run on a scratch copy of the trees they need, never in place."
- item 6 old tail: "Bound hangs by test timeouts; report crashes/hangs, never retry them away."
- item 10 old tail: "It allows 4 test commands at once (limit file `.tmp/pm-state/test-slots/max`, else 2); never bypass it."
- item 11 old: "(`pytest -q`, grep/tail; no whole files/diffs)"
- item 12a old tail: "(CPU: tiny doubles, unit tests)"
- item 14 old tail: "never re-ask a settled point." (still S03)

## AUTO PROGRESS 2026-11-08T21:46:12+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline):
  - `## r3-batch-20261011...origin/r3-batch-20261011`
  - `M tasks/USER_STANDING_RULES.md`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\pm-state\audit-w2\P7-haiku-w2.md`
- last assistant text: none recorded
