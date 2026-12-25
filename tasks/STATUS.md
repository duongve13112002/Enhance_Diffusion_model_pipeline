# Implementation Status

Current state only. Keep one short row per active, blocked or pending item ([character budgets](../tools/agent-workflow/doc_budgets.json), decision 263). Archives: [2026-12-15](archive/STATUS-condensed-20261215.md), [2026-12-13](archive/STATUS-condensed-20261213.md), [2026-12-08](archive/STATUS-condensed-20261208.md), [2026-12-07](archive/STATUS-condensed-20261207.md), [2026-11-29](archive/STATUS-condensed-20261129.md), [2026-11-06](archive/STATUS-condensed-20261106.md). [Decisions](DECISIONS_INDEX.md), [snapshot](PROJECT_CONTEXT.md), [plan](IMPLEMENTATION_PLAN.md), PM state `.tmp/pm-state/next-tasks.md`.

## Current state

- **1041, Dec 21.** R3 implementing. The PM continues the [approved queue](IMPLEMENTATION_PLAN.md) across milestones. See [the pre-reconciliation snapshot](archive/STATUS-before-1041.md) for the original 36 entries, decisions and remaining historical issues. PM ownership and target times are in the local tracker.
- **Workers and merge** Claude PM with Claude Code interactive CLI workers, Codex secondary (1043), one fresh reviewer per task. PM owns CI repairs through promotion and private restoration (1028).
- **Dec 24, 17:19 ICT.** `main` = `r3-batch-20261011` = e99b7f8f (CI run 51529338577 green on Ubuntu and Windows; private verified 15:37). Merged Dec 23-24, each after one review READY, CPU doubles only: editor-text slice 3 and HARNESS-1 (1064), PLANIMG (1069), REWRITECHK (1071), T5C, KNOWPRIME, ROUNDFIX. SDXL and Qwen reports need requalification with their next run (HARNESS-1 key). [Archived detail](archive/STATUS-condensed-20261224.md).
- **Dec 25, 06:52 ICT (branch 208b1077 pushed; `main` e99b7f8f until CI run 51689402385 is green).** Dec 24 merges (POOLFIX, EDREASON, 1074, 1075, FLUX r9): [archived](archive/STATUS-condensed-20261225.md). **Round stopped at 4 jobs, 0 automatic passes, no false pass, Haiku ledger 47 of 500:** G02 and R01 meet the prompt by PM eye; R03 (attempt 4) changed the roof correctly but relit the whole scene, `not_completed`; G09 rerun got a ready catalogue yet 0 references, `completed_unverified`. X01, X03 `not_run` (every job ran without a trusted plan). **Root cause G09 and R01:** one planner item that fails binding empties the whole ledger, so untrusted retrieval has no entity quotes; the fresh planner call is not due for an empty ledger; "nón quai thao" has no concept of its own in the store. **Built on CPU doubles, not merged:** COLDSTART (review READY; Q162 answered, 1076, 1077), PLANFRESH (NOT-READY, two P2; Q164, Q165 answered, 1076, 1077), QUOTEKEEP (NOT-READY, three P2). FLUX r9 evidence is stale for HEAD; no live job before r10.
- **Accepted by the user (1073)**, kit and laptop local profiles only: `job_seconds` 7300 with bundle ages 12400; reader timeouts 60 s; the kit accepts exactly the 2 explained `ambiguous` reader rows (both count as spent); only FLUX steps 06 and 07 rerun; kit service-start waits 900/600 s.
- **PM decisions pending user review:** kit waits for one `ok` pool before the editor starts; live RAM gate 12288 MB; a rerun gets its own idempotency key; one review ran as a native subagent while Windows Terminal could not open consoles.

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| L40S kit | R-218, R-249, R-250, R-261, R-267 | **Not ready to rent.** Paused until the user reopens it (1044, 1065). Independent flows, ordinary admission, rental clock and edit proof binding passed offline review and integration. Hosted receipt matching passed independent QA and joined CPU tests. Qwen4 measurement setup, registered input staging and same-rental Qwen HTTP qualification passed delta QA and integrated Windows checks. Supervised evidence return passed focused review. Actual store receipts, measurements and source approvals are pending. | [Readiness](R3_L40S_READINESS.md) |
| Rented model authority | 691, 706, 712, 942, R-261 | All three composed flows refused offline without eligible authority. The standalone 27B measurement profile passed CPU checks and QA. A qualifying result still requires real inference. No model run. | [Language evidence](R3_L40S_READINESS.md) |
| 439 historical benchmark | 861, 867, 478, 491, R-261 | Load-only contrast passed in memory, no file change. Automatic retrieval needs a second reader. The original profile assigns it no calls. Adding a grant on a different ledger is outside 861. The conditional 867 go has not been exercised. Keep 500 cap. | [Original scope](R3_GEN_RERUN_439_TASK.md) |
| Sources and labels | 485, 444, 184b | 30 FLUX.2 sources need individual approval or substitution after 439. Bound plans and human blind labels cannot be inferred from laptop study results. | [Vast prep](R3_VAST_PREP_TASK.md) |
| One L40S round | 505, 508, 1018, R-261 | Paused until the user reopens it (1044, 1065). Last, after readiness, user rental and go. 30 jobs per flow minimum. No measurement yet. Retain original quality and latency criteria. | [Requirements](REQUIREMENTS.md) |

## Open questions for the user

**Open Dec 25:** none (Q162-Q173 answered, 1076-1082). Owed unless done: import every picture of a store folder, representatives chosen by embedding diversity (1082); trace whether the slow start is a code defect (condition of 162 A); the multi-concept store (1080, 1081), each named concept retrievable alone and together (169 A); call reductions A, B, C now, D with that work, E later, each only with proof that quality does not drop (1081). Earlier text: [archived](archive/STATUS-condensed-20261225b.md).

- **Decided (1068).** Laptop local profiles tolerate 3 consecutive missed GPU or memory samples (committed profiles stay 0; never above 3; the whole FLUX chain uses one value; missed counts are quoted beside peaks). Of the old paused runs, 439 runs before G1-G4.

## PM decisions pending user review

- **Decided (1066): paused until the laptop round shows good images; their defects still get fixed.** Keep 439 and G1–G4 live execution paused pending matching current inputs; order: 439 before G1-G4 (1068). Continue offline checks. Keep separate paid or GPU cohorts, including 446, pc_r2, Gemini 480/536, comparisons 799/986, laptop two-call 463/464, index re-embedding and stale proof refresh, outside the current offline work.
- **PM decision pending user review** Retain current L40S reference policy pending a qualified reader. The [in-memory catalogue contrast](R3_L40S_READINESS.md#reference-admission-experiment-dec-21) identifies a possible combined route. No change to merged mode or evidence requirements.
- **PM decision pending user review (1071, 149 B design):** key `generation_pipeline.enhancement.untrusted_ledger` (`skip` in committed profiles); `same_intent_check` accepts a rewrite only on the judge's `same`; 3 Haiku calls per untrusted-ledger job; judge accuracy unmeasured. Residuals kept as follow-up candidates: no tracked test of enhanced keywords reaching an edit's keyword set; repair skipped for a prompt with a negation; a worse repair replaces the first ledger; resume does not recompose the sent text (old code); `retrieval.untrusted_ledger.windows` reads only `max_windows`.
- **Residuals of the Dec 24 merges, none blocking** ([detail](archive/STATUS-condensed-20261224.md)): preflight does not bind an accepted rewrite sent without a roster; the trusted path drops references when rewrite plus roster passes the generator limit; a rewrite-path timeout fails preflight; route-A 600 s stage has zero slack; the index build hides its exception and the reader clock pays for opening the client.
- Preserve [earlier dispositions and budget decisions](archive/STATUS-before-1041.md#pm-decisions-pending-user-review), including old previous-job resolutions, c13le removal and OCR limits. Existing hard thresholds stand. The optional external enhancer API remains future work (1039).

## User actions open

- L40S: paused until the user reopens it (1044, 1065). Judge the relevant cohorts including N082 preservation when available. Old app restart and ACL cleanup apply only to legacy workflows. Do not bypass protected directories.

## Open residuals

- Latest index snapshot `snapshot-9b4c96828089ec20eccff7bf` (277 links, zero empty) still needs scope verification. Retain [prior execution residuals](archive/STATUS-condensed-20261208.md#original-open-residuals-as-of-2026-12-07).
- Historical edits, 712 second reader and arm B remain measured failures. New scopes require their own evidence. CLI, Antigravity and post-R3 archival work are deferred. No deletion of preserved evidence or legacy branches.
- AUD-005 and the hosted AUD-042 cloud boundary shipped. Local store authority still needs proof. E3, served generation text checks and canonical offset handling landed. Earlier live parity and quality work remain unverified. [Historical context](archive/STATUS-before-1041.md#active-blocked-and-pending).
- The [1041 audit](R3_AUDIT_1041.md) fixes and the optional-cloud-stage fix (497, 755, 1038, R-242) shipped in 7148cee8 on CPU evidence only; live `not_run`.
- Qwen-Image and Gemini live evidence for the editor-text path (1064) needs a new recording ([contract](../docs/editors.md)).
- [1008 D](R3_LABELS_1008D.md) report, P3: custom labels containing U+2028 or U+2029 pass the single-line validator.
- The uncut L40S estimate plus the DINO diagnostic is 26 minutes over the 480 min cap ([readiness](R3_L40S_READINESS.md)); no run or cuts authorized.
- Q128 (guarded `agy-probe2` cleanup): no decision row answers it; the folder was absent on 2026-12-25.
