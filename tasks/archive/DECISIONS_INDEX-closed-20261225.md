# Decisions Index: closed rows 2026-12-25

Rows moved verbatim out of [DECISIONS_INDEX.md](../DECISIONS_INDEX.md) (decisions 165, 263). Read by `tools/agent-workflow/decision_rows.py`; change only through `decisions_archive.py`.

<!-- manifest ids=1066,1079,1084,1068,1067,1065,1064,1063,1061,1060,1059,1058,1057,1056; sha256=b822c3f1a1807bf34ae91bd5bf1cf6182a4093f7a9dda4e9702efdf147870c2d -->

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 1066 | 2026-12-23 | Q135-138 A: plan-less edit may carry an enhanced prompt or user selections; unusable planner reply (X03) is sent plan-less; planner-queue overrun still sends the original prompt; old runs stay paused "nhưng phải fix nha". [full] | applied: src/image_correction/generation_planning.py | 1061, 1065 |
| 1079 | 2026-12-25 | "Ok theo nhận xét thì đúng rùi nha": the user agrees with the PM's view of the four round jobs (G02 and R01 meet the intent; G09 and R03 do not). "Ok nếu mấy cái đó ko ảnh hưởng thì bạn xóa giùm nha": old scratch that nothing uses may be deleted (done: 1292 MB; `.tmp/cli-workers`, `.tmp/cli-jobs`, `.tmp/pm-archive` kept as still used). | applied: tasks/DECISIONS_INDEX.md | 1075, 1078 |
| 1084 | 2026-12-25 | "Ok vậy chọn A nha" (question 175): the periodic report-only audit runs on Haiku 5.5, as the shared peer rules say; S22 corrected from Codex high. | applied: tasks/USER_STANDING_RULES.md | 1022, S22 |
| 1068 | 2026-12-23 | "143 A": laptop local profiles `qualification.max_consecutive_missed_samples: 3` (max). "144 ok nha": 439 before G1-G4. "145 A nha": round after editor-text slice 3. | applied: tasks/STATUS.md | 1066, 1067 |
| 1067 | 2026-12-23 | Q139-142 "Ok theo đề xuất nha": PM reads the third STOPS-1066 fix itself; real round after both builds merge; FLUX start wait 600 s in local profiles; Codex guard kept as is. | applied: tasks/STATUS.md | 1066 |
| 1065 | 2026-12-22 | Q125-134: unobserved-target edit may be sent plan-less behind a key; Codex guard stays strict; real round continues after a good first batch; +400 Haiku calls (500 total); max 8 Codex check images per round; direct editor text in evaluation profiles only; mask after editor text; reviewed guard change may merge; delete `measure1041`; L40S paused. [full] | applied: src/image_correction/planning_dispatch.py | 1061-1064 |
| 1064 | 2026-12-22 | Editor text: user's sentence first; Q1-Q4 yes; Codex image check may replace FLUX.2. [full] | applied: src/image_correction/editor_projection.py | 1053 |
| 1063 | 2026-12-22 | Codex = second project task: every former role works after the guard fix. [full] | applied: tools/agent-workflow/interactive_worker.py | 1056 |
| 1061 | 2026-12-22 | "1-3 A": implied scope; tie delivers edit; unplanned violation sent. [full] | applied: src/image_correction/planning_dispatch.py | 1052 |
| 1060 | 2026-12-22 | "2. A": path B needs a typed edit instruction (`edit_job`). [full] | applied: src/image_correction/planning_dispatch.py | 1049 |
| 1059 | 2026-12-22 | "1. A": path B may deliver a `native_only` raw image, unverified. [full] | applied: docs/editors.md | 1049 |
| 1058 | 2026-12-22 | "B": path B also sends a safety-blocked audit job, once. [full] | applied: src/image_correction/planning_dispatch.py | 1049 |
| 1057 | 2026-12-22 | Codex guard checks only the fields it reads; rules stay strict; no version pin. [full] | applied: tools/agent-workflow/hooks/codex_guard.py | 1056 |
| 1056 | 2026-12-22 | Q125 A: adapt Codex hook to 0.179; then no further go. [full] | applied: tools/agent-workflow/hooks/codex_guard.py | 1043 |
