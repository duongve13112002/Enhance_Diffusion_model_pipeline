# Implementation Status

Current state only (budget in characters: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json), decision 263). One short row per active, blocked or pending item; no history. Closed history, verbatim: [archive/STATUS-to-20261011.md](archive/STATUS-to-20261011.md) (everything to the R3 code freeze, 2026-10-11), [archive/STATUS_R3_2026-10-08.md](archive/STATUS_R3_2026-10-08.md), [archive/STATUS_R3_2026-10-07.md](archive/STATUS_R3_2026-10-07.md), [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md), [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Live PM state (workers, supervisor): `.tmp/pm-state/pm-continuation.md`.

## Current state (2026-10-11 ~19:00)

- **Phase:** R3 `TESTING` and `REVIEWING` after code freeze (2026-10-11). Batch branch `r3-batch-20261011`; main = release 0.23 docs (untouched since 2026-10-07).
- **Mode:** Sonnet-first with Claude Code CLI workers (decisions 213, 232, 233); user present.
- **Merge rule (decision 260):** `r3-batch-20261011` -> main + push is pre-approved once branch CI is green AND the GPU batch is done. Anything that starts GitHub Actions needs the user's go-ahead (258); an approved CI run loops fix -> push -> redispatch until green (259).
- **Plan audit 2026-10-11** (`.tmp/planaudit/PLAN_AUDIT_20261011.md`, Opus): 20 follows, 11 deviations, 6 gaps, 9 risks; no product deviation from the decision gates; the drift is plan bookkeeping, skipped step-3 items and brief hygiene.

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| CI run 2 (Ubuntu + Windows; limits 120/90 min) | 258, 259, 261 | In progress on `r3-batch-20261011` (run 38124699782); run 1 (38113372201) cancelled on timeouts; fix loop approved | [R3_CIFIX_TASK](R3_CIFIX_TASK.md) |
| GPU batch run 2 (`sonnet-gpubatch2`) | 257 | Running: e2e arm A rerun, Gemini smoke (cap 5 successful calls), SDXL rows 1-3 | [R3_GPU_BATCH_TASK](R3_GPU_BATCH_TASK.md) |
| Knowledge import (`sonnet-kimport`) | 238, 240, 257 | Running; high-risk, Opus review before merge; imports as drafts only, the curator approves | `R3_KNOWLEDGE_IMPORT_TASK.md` (worktree `r3-kimport`) |
| Planner contract | 261, R-206, R-244 | Design done by `sonnet-plancontract`, result unread by the PM; design-only until the user approves the direction | `R3_PLANNER_CONTRACT_DESIGN.md` (worktree `r3-plancontract`) |
| Native-root nodes (16) and native precision nodes (8) | R-095, R-170 | `not_run`; due at freeze, run before the R3 merge | [R3_INTEGRATION_TASK](R3_INTEGRATION_TASK.md) line 1400 |
| Reference e2e arm B | 257, R-029 | `not_run`: needs the user's curator approvals (minimum Basenji 4, hoopoe 2, Nyckelharpa 3) and an activated index; no substitution with agent-approved images | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Correction-on e2e | R-165 | `not_run`: needs the HTTP adapter | [R3_GPU_BATCH_TASK](R3_GPU_BATCH_TASK.md) |
| Vast option (b) kit | 262 | Not started: adapt `scripts/vast` for the SSH tunnel with service keys; add the e2e step before the rental. The tunnel is a non-loopback hop (CLAUDE.md section 8 requires HTTPS and service keys, or a recorded exception) | [N079](../docs/note/N079-vast-gpu-host.md) |
| Planner re-test with a larger VLM on Vast | 261 | After the rental (L40S, user holds SAM 3 access): Qwen3.8-27B unsloth UD-Q2_K_XL + mmproj-F16, identity verified from the model card | [N079](../docs/note/N079-vast-gpu-host.md) |
| Qwen 1536 HTTP images-edit | R2 requal | Unqualified on this host (the RAM admission refusal is correct); retry only with a fresh output directory per attempt and a wait above budget + tree + margin | [R3_REQUAL_DIAG_TASK](R3_REQUAL_DIAG_TASK.md) |
| `.gitignore` F5 | plan | Lands with the R3 push | [IMPLEMENTATION_PLAN](IMPLEMENTATION_PLAN.md) |

## Done since the code freeze (details in the task files)

| Item | Result | Link |
|---|---|---|
| R3-LINTFIX | 53 flake8 violations fixed; `.flake8` per-file ignores F401/F402 for `config.py` until the next requal | [R3_LINTFIX_TASK](R3_LINTFIX_TASK.md) |
| GPU batch run 1 | FLUX, Qwen-2048 and embedding requalified (profile D); SDXL, Qwen 1536 HTTP and Qwen refs/base routes not; e2e arm A 0 of 5 completed; Gemini smoke 0 calls (`planner_identity_missing`); arm B `not_run` | [R3_GPU_BATCH_TASK](R3_GPU_BATCH_TASK.md) |
| R3-REQUAL-DIAG | Qwen 1536 failure: reused output directory and RAM admission arithmetic; 3 test cases added; no gate lowered | [R3_REQUAL_DIAG_TASK](R3_REQUAL_DIAG_TASK.md) |
| R3-PLANNER-DIAG | The 2B planner does not decompose long prompts (4 of 5 return one global requirement; the fail-closed rule is correct, cause = model capability). `_planner_identity` fixed so such jobs end `completed_unverified` / `ledger_untrusted`, never a pass | [R3_PLANNER_DIAG_TASK](R3_PLANNER_DIAG_TASK.md) |
| R3-CIFIX | 34 local failures fixed (3 stale pins/mirrors, 31 order-dependent); the CI-only error block (about 1641 E Windows, 1699 E Ubuntu) not reproduced: `not_run: needs CI log` | [R3_CIFIX_TASK](R3_CIFIX_TASK.md) |
| R3-HAIKU-PLANNER-DIAG | 10 Haiku 5.5 calls (cap 15; ledger 10/60): Haiku passes the atomic rule on 5 of 5 but yields no trusted ledger on the first reply (0 of 5); two contract/template defects plus a binding-compliance gap | [R3_HAIKU_PLANNER_DIAG_TASK](R3_HAIKU_PLANNER_DIAG_TASK.md) |
| e2e run 2 (no references), user judgement | User: all 11 images pass ("Nói chung đạt hết nha"); the system marked them unverified (planner): the generator is fine, planner and verification are the gap | [R3_E2E_USER_JUDGEMENT](R3_E2E_USER_JUDGEMENT.md) |
| Decisions 258-263 | CI go-ahead rules, merge pre-approval, planner/Haiku/Vast answers, CI limits, live-document budgets and PM hooks | [DECISIONS_INDEX](DECISIONS_INDEX.md) |

## Plan step-3 items neither done nor deferred (plan audit gap)

All four are **not started; the user decided to do all four after the app restart (decision 264).**

| Item | R-IDs |
|---|---|
| R3-ADD-REVIEW-PAGE | R-163 |
| R3-PRES-REPORT | R-059, R-060 |
| R3-H200-PROFILE (CPU part) | R-030, R-111, R-132, R-134, R-167, R-169 |
| R3-AUTO-ADD | R-193..R-195 (decisions 215, 216) |

Also open from the audit: the IMPLEMENTATION_PLAN and the REQUIREMENTS status column are stale (R-164 and R-165 show contradicted/missing although delivered); many 2026-10-10/11 briefs lack the footer, Configuration impact or R-IDs (enforce on every `.msg.md`, delta sends included).

## PM decisions pending user review (consolidated)

- Start the four step-3 items above after the restart (decision 264).
- Planner contract direction (option (a), prompt/template change) once the design is read; no implementation before the user's go.
- Vast SSH tunnel transport (decision 262): record an exception to CLAUDE.md section 8 (HTTPS and service keys on non-loopback hops) or design an alternative.
- ENHANCE-WIRING residual R4 (an unattached addition under a negation or count is still accepted by the additive check; final verification against the original ledger still blocks a false pass): kept as a residual.
- `cpu-ci.yml` comment still says "pending user review" for the CI limits (approved by 261); fix with the next CI-touching commit.
- Evidence produced before a code change is stale for the changed path: the five qualified scope hashes differ from `9b2d54e`; affected routes are requalified in the final GPU batch (run 1 did part; SDXL, Qwen 1536 HTTP and Qwen refs/base routes remain).

## User actions open

- Approve or redirect the planner-contract design; answer the four step-3 items and the Vast tunnel question.
- Curator SPA: approve the imported references (minimum Basenji 4, hoopoe 2, Nyckelharpa 3) after `sonnet-kimport` lands.
- App restart and `claude update`: the PM says "an toàn để restart" when running workers finish and their results are committed.
- Later label rounds (184b, E2E); `takeown` of sandbox-locked dirs in old worktree `.tmp/` trees.

## Open residuals

Timing flake `test_generation_jobs_api::test_a_timed_out_submit_still_owns_its_job`; possible selective-run artifact `test_unowned_library_loader_refuses_before_transformers_import[embedding_gemma2_backend]`; hard kill mid-call loses the in-memory cloud entry (ledger durable); local-route oversized reference ends `internal_error`; GEN-RESUME and GPU-PREP residuals in their task files (the PM note still lists GEN-RESUME A2-1 as open; INT-FIX6 recorded it fixed, decision 254: verify).
