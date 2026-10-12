# Implementation Status

Current state only (budget in characters: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json), decision 263). One short row per active, blocked or pending item; no history. Closed history, verbatim: [archive/STATUS_R3_2026-10-12.md](archive/STATUS_R3_2026-10-12.md) (merged-task rows, closed bullets), [archive/STATUS-to-20261011.md](archive/STATUS-to-20261011.md) (everything to the R3 code freeze, 2026-10-11), [archive/STATUS_R3_2026-10-08.md](archive/STATUS_R3_2026-10-08.md), [archive/STATUS_R3_2026-10-07.md](archive/STATUS_R3_2026-10-07.md), [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md), [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Live PM state (workers, supervisor): `.tmp/pm-state/pm-continuation.md`.

## Current state (2026-10-11 ~22:00 local)

- **Phase:** R3 `TESTING` and `REVIEWING` after code freeze (2026-10-11). Batch branch `r3-batch-20261011`; main = docs and decisions only (no R3 code).
- **Mode:** Claude Code CLI workers by difficulty (decisions 232, 233; Codex ended, 209). The PM completes R3 per the completion list in `.tmp/pm-state/pm-continuation.md`, acts on every decidable step unprompted (277) and logs new choices below.
- **Merge rule (decision 260):** `r3-batch-20261011` -> main + push is pre-approved once branch CI is green AND the GPU batch is done. The PM runs GitHub Actions without asking but rarely, batching fixes (277, replacing 258); a CI run loops fix -> push -> redispatch until green (259). Repo visibility: public only while a run must execute, then private (270).
- **Plan audit 2026-10-11** (`.tmp/planaudit/PLAN_AUDIT_20261011.md`, Opus): 20 follows, 11 deviations, 6 gaps, 9 risks; no product deviation from the decision gates.

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| CI run 7/8 (batch after the planner, Vast, quantity-caps and requirements merges) | 259, 277 | CI run 6 (38158702607) failed: test doubles and an SDK deadline (fixed `1aa0c310`, `b602535e`) and a real Vast scrub wrong-deletion bug (R3-VAST-SCRUB-FIX); run 7 (38164255745) tests `b602535e`; run 8 follows on the final head | [R3_VAST_SCRUB_FIX_TASK](R3_VAST_SCRUB_FIX_TASK.md) |
| Workflow ideas from claude-mem (decision 272) | 272 | Queued after the R3 items: decision digest at SessionStart, FTS5 note search, LLM-free tool journal, secret filtering in hook writes, quota-aware skipping; pushed to GitHub when done | `.tmp/claude-mem-research/report.md` |
| Requalification window, 8 GB GPU (user: "Ok nha bạn cứ chạy") | 260, 275 | After green batch CI: regenerate stale hash-scoped reports once (F2 applied `db574d4e`), knowledge index build and activation, e2e arms A and B, Qwen 1536 retry, correction-on e2e (R-165); then drop the `.flake8` per-file F401/F402 ignores for `config.py` (R3-LINTFIX, [task](R3_LINTFIX_TASK.md)) | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Reference e2e arm B | 257, R-029, R-234 | `not_run`: references approved 2026-10-11 (Basenji 3, hoopoe 2, Nyckelharpa 2); key file `.secrets/generation-retrieval.api-key` created by the PM 2026-10-12 (decision 279); index build and activation by the PM after the GPU batch | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Correction-on e2e | R-165 | `not_run`: needs the HTTP adapter | [R3_GPU_BATCH_TASK](R3_GPU_BATCH_TASK.md) |
| Planner re-test with a larger VLM on Vast | 261 | After the rental (L40S): Qwen3.8-27B unsloth UD-Q2_K_XL + mmproj-F16 | [N079](../docs/note/N079-vast-gpu-host.md) |
| Qwen 1536 HTTP images-edit | R2 requal | Unqualified on this host; retry in the requalification window with a fresh output directory per attempt | [R3_REQUAL_DIAG_TASK](R3_REQUAL_DIAG_TASK.md) |
| CI hardening sweep residual | 259 | Merged `87619a1a` (45 `time`/`asyncio`/`os` timing and process sites now patch a per-module view); residual: about 40 file-race `os.*` patches and global `select`/`signal`/`subprocess` patches remain process-wide (outside the brief) | [R3_CI_SWEEP_TASK](R3_CI_SWEEP_TASK.md) |
| `.gitignore` F5 | plan | Lands with the R3 push | [IMPLEMENTATION_PLAN](IMPLEMENTATION_PLAN.md) |

## Merged since the code freeze (one line each; details in the task files)

| Task | Result | Link |
|---|---|---|
| R3-LINTFIX, R3-CIFIX, R3-CIFIX2 | Lint/test fixes; CIFIX2 merged `27086e68`; CIFIX CI-only error block `not_run: needs CI log` | [R3_LINTFIX_TASK](R3_LINTFIX_TASK.md), [R3_CIFIX_TASK](R3_CIFIX_TASK.md) |
| GPU batch run 1 | FLUX, Qwen-2048, embedding requalified (profile D); SDXL, Qwen 1536 HTTP, Qwen refs/base not; e2e arm A 0 of 5; Gemini smoke 0 calls; arm B `not_run` | [R3_GPU_BATCH_TASK](R3_GPU_BATCH_TASK.md) |
| R3-REQUAL-DIAG | Qwen 1536: reused output directory and RAM admission arithmetic; no gate lowered | [R3_REQUAL_DIAG_TASK](R3_REQUAL_DIAG_TASK.md) |
| R3-PLANNER-DIAG, R3-HAIKU-PLANNER-DIAG | 2B planner does not decompose long prompts (fail-closed is correct; jobs end `completed_unverified`); Haiku passes the atomic rule 5/5 but no trusted ledger on first reply (10 calls, ledger 10/60) | [R3_PLANNER_DIAG_TASK](R3_PLANNER_DIAG_TASK.md), [R3_HAIKU_PLANNER_DIAG_TASK](R3_HAIKU_PLANNER_DIAG_TASK.md) |
| e2e run 2, user judgement | User: all 11 images pass; the system marked them unverified: planner and verification are the gap | [R3_E2E_USER_JUDGEMENT](R3_E2E_USER_JUDGEMENT.md) |
| Decisions 258-277 | See the index | [DECISIONS_INDEX](DECISIONS_INDEX.md) |
| R3-WFTOOLS-AUDIT, R3-KNOWLEDGE-IMPORT | Merged `1bf1096f`, `b4c2b9ff` (restricted `decide` with the user-set curator PIN, decision 267); label patch F2 applied `db574d4e` (its four `knowledge_api.py` hash-scoped reports regenerate in the requalification window) | `R3_WFTOOLS_AUDIT_TASK.md`, `R3_KNOWLEDGE_IMPORT_TASK.md` |
| R3-H200-PROFILE a2 + 271 | Merged `c868781e`: GPU subset validator, endpoint identity, Qwen-Image-2.1 on one SGLang service | [R3_ADVISOR_AB_REPORT](R3_ADVISOR_AB_REPORT.md) |
| R3-PRES-REPORT | Merged `30d60eaf`: metric v2 (`report`; `gate` needs a calibration manifest), label kit | `R3_PRES_REPORT_TASK.md` |
| R3-WORKFLOW-DOCS (272) | Merged `736cb9ba` | `R3_WORKFLOW_DOCS_TASK.md` |
| R3-QUANTITY-CAPS (278) | Merged `e003e160`, re-pins `11f68fa9`; no product cap on quantities; profile and placement evidence stale until requalification | `R3_QUANTITY_CAPS_TASK.md` |
| R3-VAST-B kit | Merged `61c0ab7f`, fixes `ec0eb1f5`; 8 Opus P3 residuals in the task file and `R3_VAST_B_A2_REREVIEW_CLAUDE.md`; live Vast run `not_run` | `R3_VAST_B_TASK.md` |
| R3-VAST-SCRUB-FIX | PM fix, two review rounds, both ACCEPT; scrub validates every request, refuses links in middle segments | [R3_VAST_SCRUB_FIX_TASK](R3_VAST_SCRUB_FIX_TASK.md) |
| R3-CORRECT-HTTP | Merged `4fd160ed` (a2): generate-then-correct over `correction-serve`. Residuals: R-2 P3 `null` `cloud_generation` counts as zero Gemini calls; R-1 mutants ran in place (footer rule 5). Live correction-on e2e in the FLUX-only GPU round | [R3_CORRECT_HTTP_TASK](R3_CORRECT_HTTP_TASK.md) |
| R3-FIX-282 (B generation, A editing), R3-REF-VERIFY | B merged `3513dfc2` (a2), A merged `5dd47f66` (a3), REF-VERIFY merged (a2). Residuals: B RR-1..RR-5, R-F2, P3-g/h, flake `test_short_caller_deadline_does_not_cancel_compatible_sibling`; A RR3, RR4 (user-accepted VLM-trust residual, 288b, N084), R3-3, scene jitter. Model-gated Qwen preflight doubles repaired (288c). Next: one FLUX-only GPU round, CI runs 1 and 2, main merge, Fable audits | [R3_FIX282_PLAN](R3_FIX282_PLAN.md), [B](R3_FIX282_GEN_TASK.md), [A](R3_FIX282_EDIT_TASK.md) |
| R3-PLANNER-CONTRACT | Merged `12e52988` (a3): strict repair for every provider (276); N3, N5 residuals; planner-hashed evidence stale until requalification | `R3_PLANNER_CONTRACT_TASK.md` |
| R3-AUTO-ADD + ADD-REVIEW-PAGE | Merged `1db6c8ba`: counts only from trusted text, closed ordinals, offline review page | `R3_AUTO_ADD_TASK.md` |
| R3-CI-SWEEP, R3-DOC-AUDIT | Merged `87619a1a`, `dab1923b` | `R3_CI_SWEEP_TASK.md`, `R3_DOC_AUDIT_TASK.md` |

## PM decisions pending user review (consolidated)

- Quantity caps (decision 278, 2026-10-11): user-requested quantities are never refused by a product cap (replaces the AUTO-ADD count cap of 273 and N1); audit done (39 rules, 8 product caps; `R3_QUANTITY_CAPS_TASK.md`), removed (R3-QUANTITY-CAPS merged). The PM's choices for the ambiguous rows (one kind per ADD, 64-box reply, dev `n.max` 4, Images Edit `n=1`) were overturned by the user (decisions 281, 282) and are fixed by R3-FIX-282. Grammar: "twenty one" and "a hundred and one" are accepted as one contiguous numeral (the Gemini pre-mortem proposed failing them closed). Word-form ordinals with a tens word before "second" ("twenty-second", "thirty-second") are not ordinals, because "a thirty-second timer" is ambiguous; they go to review, and digit forms ("22nd") still count.
- R3-FIX-282-B (2026-10-12, `R3_FIX282_GEN_TASK.md`): PM decisions applied in attempt 2 (by 278/282a/282g): `n` is served up to the 4-digit candidate index route (10,000, published before 278; accepted by both reviewers as a route bound); whole-word negation cues only, liftable by a trusted ledger. Q3 Images Edit `n` items run as a bounded loop, not micro-batched (admission slots), proposed for a later task. Q4 the conservative F1 negation readings (closed liftable class, core stems never lifted) and the D3 identical-bytes `invalid_output` rule. Residual R-F2: an untyped non-Latin negation that the planner misses is admitted (ledger quality decides); under review against the false-pass rule.
- R3-REF-VERIFY (R-250): merged with user-approved semantics (decision 286). PM accepted the implementer recommendations: oversize reference refused (not downscaled); mode on with retrieval off is `not_applicable`; an overrun records `calls=0`.
- Decisions 289, 290: optional editor-placed ADD mode and N086 proposals 1-4 go to R3-ADD-OPTIONS (started; Gemini pre-mortem) and R3-VAST-EXPERIMENTS; defaults unchanged. Pass policy (291a): `unverified` default, `visual` optional.
- Decision 287 (2026-10-12): automatic ADD default has no fallback (named reason `fallback_not_applicable_to_placement`). Confirmed by the user (288a): in automatic mode a placement job whose primary editor fails ends `FAILED` or `COMPLETED_UNVERIFIED` with that reason (no per-job human review, R3-AUTO-MODE); in human mode it reaches `NEEDS_REVIEW`. Follow-up task R3-ADD-FALLBACK-REPLAN adds an optional re-plan-on-fallback mode, compared against the default on Vast. The H200 order is FLUX.2, Qwen-Image-2.1, SDXL, and all three must be qualified and exercised in the Vast round.
- Decisions 283-285 (2026-10-12):
  - H200 editor fallback is FLUX.2, then Qwen-Image-2.1, then SDXL.
  - Latency target: 40 s per image end to end, warm models, for editing and generation, normal path, on the H200; measured first on an L40S profile (Vast), reported separately. The percentile is p95 (user, 285).
  - Optional VLM verification of retrieved generation references, on by default. It becomes task R3-REF-VERIFY after the A and B merges and before the GPU round.
  - The dev job budget is not raised.
  - Follow-ups: add the latency requirement to `REQUIREMENTS.md` at integration; add an L40S profile task; plan a latency-profiling and optimization task from the GPU-round stage timings.
- ENHANCE-WIRING residual R4 (an unattached addition under a negation or count is still accepted by the additive check; final verification against the original ledger still blocks a false pass): kept as a residual.
- Evidence produced before a code change is stale for the changed path; affected routes are requalified in the final GPU batch (SDXL rows 1-3 rebound in run 2; Qwen 1536 HTTP and Qwen refs/base routes remain).
- CI sharding (269): files are balanced by size (shard 1 collects about 14.2K tests, shard 2 about 10.4K); rebalance from measured durations only if a shard nears its limit.
- PRES-REPORT (provisional per decision 273, final after live runs): metric = N066 rank 1 (alignment-normalised tiled residual, CPU) pre-registered as a draft for user approval; calibration rows only from real user-labelled editor outputs (synthetic perturbations are sensitivity tests only); `gate` needs a hash-bound manifest meeting a one-sided 95 % Clopper-Pearson miss-rate bound <= 0.05 (198a style); profiles stay `off`/`report`; a global edit reports `not_applicable`.
- Advisor (266): keep `--advisor` off by default; one paired run is not enough for a rule ([R3_ADVISOR_AB_REPORT](R3_ADVISOR_AB_REPORT.md)).
- AUTO-ADD (264) evidence gate: every file the design needs (correction_runtime, placement/authorization/review modules, config, jobs) is hash-scoped by the qualification manifests; PM approved editing now and requalifying in the same GPU window (as R3_ENHANCE_WIRING); the exact stale list is in R3_AUTO_ADD_TASK.md. Provisional per decision 273 (final after Vast runs; the count cap is removed by 278): un-hosted area 0.002-0.25 and aspect 0.25-4.0, unquantified plural terminal, static offline review page in the run output directory.
- Vast (b) kit (262, 265, 271): the kit never calls the Vast API (no Vast key; it stops services, verifies VRAM release, closes the tunnel, scrubs, and tells the user to destroy the instance); per-session service keys generated locally and sent over SSH stdin, deleted at teardown; scrub by `rm -rf` plus instance destruction. User-decided (274): direct and proxy endpoints; host key pinned by the kit (cross-path check, fail closed); VLM, SAM 3 and embedding may stay resident beside at most one diffusion service under 45 GB, measured live; SGLang GGUF else bf16; idle timeout 10 min and session 6 h target / 8 h max (275).

## User actions open

- Curator PIN: set by the user (2026-10-11). Next: review the PRES-REPORT pre-registration draft N082 after the live runs.
- Curator: references approved by the user 2026-10-11, verified in the knowledge store (decision 281): 24 reference-image sources approved by `local-curator` (Basenji 3, hoopoe 2, Nyckelharpa 2, 9 other concepts), 180 approved heads in total, 105 `pending_review`. Never ask the user to approve these again. Next: index build and activation in the requalification window.
- App restart and `claude update`: the PM says "an toàn để restart" when running workers finish and their results are committed.
- Later label rounds (184b, E2E); `takeown` of sandbox-locked dirs in old worktree `.tmp/` trees.

## Open residuals

Local-only (canonical root, not CI): `r3-e2e-knowledge-profile.local.yaml` lacks `prompt_budget` (fails `test_generation_prompt_budget` locally; local profiles are rebuilt from the examples in the GPU round); the excluded `configs/claude-vlm.local.yaml` breaks 4 tracked-profile scans, and 2 `test_editor_route_profiles` cases depend on local `runs/` evidence. H200 profile: `sdxl-images-edit` claims `live_endpoint` with an all-zero digest (pre-existing). Knowledge import: an agent with its own dev profile and PIN could approve as a new dev curator (the dev loopback server already allows that); rule: agents never run `set-pin`. Timing flake `test_generation_jobs_api::test_a_timed_out_submit_still_owns_its_job`; possible selective-run artifact `test_unowned_library_loader_refuses_before_transformers_import[embedding_gemma2_backend]`; hard kill mid-call loses the in-memory cloud entry (ledger durable); local-route oversized reference ends `internal_error`; GEN-RESUME and GPU-PREP residuals in their task files (GEN-RESUME A2-1 is fixed: commit 643c06ce, decision 254).
