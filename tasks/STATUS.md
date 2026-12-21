# Implementation Status

Current state only. Keep one short row per active, blocked or pending item ([character budgets](../tools/agent-workflow/doc_budgets.json), decision 263). Archives: [2026-12-15](archive/STATUS-condensed-20261215.md), [2026-12-13](archive/STATUS-condensed-20261213.md), [2026-12-08](archive/STATUS-condensed-20261208.md), [2026-12-07](archive/STATUS-condensed-20261207.md), [2026-11-29](archive/STATUS-condensed-20261129.md), [2026-11-06](archive/STATUS-condensed-20261106.md). [Decisions](DECISIONS_INDEX.md), [snapshot](PROJECT_CONTEXT.md), [plan](IMPLEMENTATION_PLAN.md), PM state `.tmp/pm-state/next-tasks.md`.

## Current state

- **1041, Dec 21.** R3 implementing. The PM continues the [approved queue](IMPLEMENTATION_PLAN.md) across milestones. See [the pre-reconciliation snapshot](archive/STATUS-before-1041.md) for the original 36 entries, decisions and remaining historical issues. PM ownership and target times are in the local tracker.
- **Quota handoff, 12:52 ICT Dec 21.** Paused at Dương’s request after current workers finished. Twelve local commits through 920202c8, private verified. No push, CI or live results for this batch. JOIN6 passed seven CPU checks. See `.tmp/pm-state/HANDOFF-20261221-PAUSE.md` for frozen worker changes and receiving lead instructions.
- **Live evidence** (R-206, R-242, R-247, R-260, R-261). [1038](R3_REFERENCE_ROOT_CAUSES_1037.md) on ee10dc31 recorded 16/20 generation and 1/18 edit dispatches, zero full automatic passes in 30 cases. Direct editing remains open. Keep the closed studies and [planner comparison](../docs/note/R3-flux-ref-laptop.md#model-and-pipeline-diagnosis-1030) distinct. No per-image laptop tuning (1017).
- **Released** [1040](R3_DISPATCH_PLAN.md) b4f27105, batch 50664062256 green on both OSes, automatic main 50674282458 green, private verified. Live after 1040 `not_run`. Previous CI holds superseded. 1011 named bindings and matching legacy mirrors (1025) remain in force. No model fallback.
- **Review** [1008 D](R3_LABELS_1008D.md) bilingual offline report passed independent review and browser round trip. CI pending. P3 custom Unicode separator limitation documented.
- **Workers and merge** App-native Codex only (1022, 1026), independent QA. PM owns CI repairs through promotion and private restoration (1028).

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| L40S kit | R-218, R-249, R-250, R-261, R-267 | **Not ready to rent.** Independent flows, ordinary admission, rental clock and edit proof binding passed offline review and integration. Hosted receipt matching passed independent QA and joined CPU tests. Qwen4 measurement setup, registered input staging and same-rental Qwen HTTP qualification passed delta QA and integrated Windows checks. Supervised evidence return passed focused review. Actual store receipts, measurements and source approvals are pending. | [Readiness](R3_L40S_READINESS.md) |
| Rented model authority | 691, 706, 712, 942, R-261 | All three composed flows refused offline without eligible authority. The standalone 27B measurement profile passed CPU checks and QA. A qualifying result still requires real inference. No model run. | [Language evidence](R3_L40S_READINESS.md) |
| Whole-project audit | 1006, 1008, R-261 | Source review of 878b5540 identified five findings. UI eligibility and language guides corrected. Direct edit admission passed review. Media grants and source text work continue. Seven CPU probes reproduced source-text misclassification and generator coupling. The occurrence matcher passed 131 tests. Attribution helper passed 50 tests and nine mutations. Dec 21: media grants passed review round 2 after one fix (edit-round report phases), joined with direct edit admission (365 tests in nine modules). Source-text attribution is wired into acceptance and the corrected-candidate check and passed one independent review (28 new tests, 561-test batch, 7 of 7 mutants). Guard repairs fixed three real defects (unbounded waits, limit-sized read, hidden quantization default); inventory batch 2937 passed. Zero real images, live reads, GPU or paid calls. Batch CPU CI of the joined commit: see the local tracker. | [Audit](R3_AUDIT_1041.md) |
| Optional cloud stages | 497, 755, 1038, R-242 | P1 reproduced in three CPU doubles. QA1 found a protected resized sample could still reach simulated cloud OCR through correction. FIX1 built on the worker tree. Independent delta review pending. The enhancer on a local generator and the reference OCR paths can use broader profile permission than the job or image grants. Verify with synthetic media, retain authorized local delivery and strict review status. No live incident established. | [Authorization](../docs/generation-pipeline.md#editing-a-supplied-canvas-with-samples-1038) |
| 439 historical benchmark | 861, 867, 478, 491, R-261 | Load-only contrast passed in memory, no file change. Automatic retrieval needs a second reader. The original profile assigns it no calls. Adding a grant on a different ledger is outside 861. The conditional 867 go has not been exercised. Keep 500 cap. | [Original scope](R3_GEN_RERUN_439_TASK.md) |
| Sources and labels | 485, 444, 184b | 30 FLUX.2 sources need individual approval or substitution after 439. Bound plans and human blind labels cannot be inferred from laptop study results. | [Vast prep](R3_VAST_PREP_TASK.md) |
| One L40S round | 505, 508, 1018, R-261 | Last, after readiness, user rental and go. 30 jobs per flow minimum. No measurement yet. Retain original quality and latency criteria. | [Requirements](REQUIREMENTS.md) |

## Open questions for the user

Q110 A approved the [isolated DINO design](R3_L40S_READINESS.md#isolated-dino-measurement-924-926) under 1042. The uncut estimate lacks 26 minutes at the cap. No run or cuts authorized. Q195, Q175, Q149, Q150, Q114 and Q187 have answers in decisions 930/985, 986, 886, 887/888, 941 and 922. Q128 cleanup remains guarded. Import 811 was resolved by 816, and 977 approved the local selector cap. These answers do not certify any outstanding experiment.

## PM decisions pending user review

- Dec 21, CI repair: `model_artifacts` again upgrades a model marker written before `weights_variant` existed, only for the same manifest and after every file is hashed again (the documented R3_REQUAL_DIAG recovery that afc77d60 had dropped). Alternative: retire that recovery and its test.

- **PM decision pending user review** Keep 439 and G1–G4 live execution paused pending matching current inputs and order. Historical documents disagree about order. Continue offline checks. Keep separate paid or GPU cohorts, including 446, pc_r2, Gemini 480/536, comparisons 799/986, laptop two-call 463/464, index re-embedding and stale proof refresh, outside the current offline work.
- **PM decision pending user review** Retain current L40S reference policy pending a qualified reader. The [in-memory catalogue contrast](R3_L40S_READINESS.md#reference-admission-experiment-dec-21) identifies a possible combined route. No change to merged mode or evidence requirements.
- Preserve [earlier dispositions and budget decisions](archive/STATUS-before-1041.md#pm-decisions-pending-user-review), including old previous-job resolutions, c13le removal and OCR limits. Existing hard thresholds stand. The optional external enhancer API remains future work (1039).

## User actions open

- Approve sources for their registered set, then rent and authorize the L40S after readiness. Judge the relevant cohorts including N082 preservation when available. Old app restart and ACL cleanup apply only to legacy workflows. Do not bypass protected directories.

## Open residuals

- Latest index snapshot `snapshot-9b4c96828089ec20eccff7bf` (277 links, zero empty) still needs scope verification. Retain [prior execution residuals](archive/STATUS-condensed-20261208.md#original-open-residuals-as-of-2026-12-07).
- Historical edits, 712 second reader and arm B remain measured failures. New scopes require their own evidence. CLI, Antigravity and post-R3 archival work are deferred. No deletion of preserved evidence or legacy branches.
- AUD-005 and the hosted AUD-042 cloud boundary shipped. Local store authority still needs proof. E3, served generation text checks and canonical offset handling landed. Earlier live parity and quality work remain unverified. [Historical context](archive/STATUS-before-1041.md#active-blocked-and-pending).
