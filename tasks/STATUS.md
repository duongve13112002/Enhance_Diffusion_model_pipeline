# Implementation Status

Current state only (budget in characters: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json), decision 263). One short row per active, blocked or pending item; no history. Closed history, verbatim: [archive/STATUS-to-20261011.md](archive/STATUS-to-20261011.md) (everything to the R3 code freeze, 2026-10-11), [archive/STATUS_R3_2026-10-08.md](archive/STATUS_R3_2026-10-08.md), [archive/STATUS_R3_2026-10-07.md](archive/STATUS_R3_2026-10-07.md), [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md), [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Live PM state (workers, supervisor): `.tmp/pm-state/pm-continuation.md`.

## Current state (2026-10-11 ~22:00 local)

- **Phase:** R3 `TESTING` and `REVIEWING` after code freeze (2026-10-11). Batch branch `r3-batch-20261011`; main = docs and decisions only (no R3 code).
- **Mode:** Claude Code CLI workers by difficulty (decisions 232, 233; Codex ended, 209). The PM completes R3 per the completion list in `.tmp/pm-state/pm-continuation.md`, acts on every decidable step unprompted (277) and logs new choices below.
- **Merge rule (decision 260):** `r3-batch-20261011` -> main + push is pre-approved once branch CI is green AND the GPU batch is done. The PM runs GitHub Actions without asking but rarely, batching fixes (277, replacing 258); a CI run loops fix -> push -> redispatch until green (259). Repo visibility: public only while a run must execute, then private (270).
- **Plan audit 2026-10-11** (`.tmp/planaudit/PLAN_AUDIT_20261011.md`, Opus): 20 follows, 11 deviations, 6 gaps, 9 risks; no product deviation from the decision gates.

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| CI run 6 (batch after the planner, Vast and quantity-caps merges) | 259, 277 | Dispatching; CI run 5 (38146275185) failed only on the depth inventory and the label-kit test encoding, both fixed | [R3_CIFIX_TASK](R3_CIFIX_TASK.md) |
| Workflow ideas from claude-mem (decision 272) | 272 | Queued after the R3 items: decision digest at SessionStart, FTS5 note search, LLM-free tool journal, secret filtering in hook writes, quota-aware skipping; pushed to GitHub when done | `.tmp/claude-mem-research/report.md` |
| Requalification window, 8 GB GPU (user: "Ok nha bạn cứ chạy") | 260, 275 | After the planner and AUTO-ADD merges: F2 label patch, regenerate hash-scoped reports once, import the 285 drafts (the user approves), e2e, Qwen 1536 retry, correction-on e2e (R-165) | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Reference e2e arm B | 257, R-029, R-234 | `not_run`: references approved 2026-10-11 (Basenji 3, hoopoe 2, Nyckelharpa 2); needs the index build and activation in the requalification window | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Correction-on e2e | R-165 | `not_run`: needs the HTTP adapter | [R3_GPU_BATCH_TASK](R3_GPU_BATCH_TASK.md) |
| Planner re-test with a larger VLM on Vast | 261 | After the rental (L40S): Qwen3.8-27B unsloth UD-Q2_K_XL + mmproj-F16 | [N079](../docs/note/N079-vast-gpu-host.md) |
| Qwen 1536 HTTP images-edit | R2 requal | Unqualified on this host; retry in the requalification window with a fresh output directory per attempt | [R3_REQUAL_DIAG_TASK](R3_REQUAL_DIAG_TASK.md) |
| CI hardening sweep residual | 259 | Merged `87619a1a` (45 `time`/`asyncio`/`os` timing and process sites now patch a per-module view); residual: about 40 file-race `os.*` patches and global `select`/`signal`/`subprocess` patches remain process-wide (outside the brief) | [R3_CI_SWEEP_TASK](R3_CI_SWEEP_TASK.md) |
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
| Decisions 258-277 | CI rules, merge pre-approval, planner/Haiku/Vast answers, CI limits, document budgets, step-3 items, planner contract and SSH-tunnel exception, advisor pilot, curator PIN, CI torchvision/shards, repo visibility, Vast answers (274, 275), planner repair and ordinals (276), Actions without asking (277) | [DECISIONS_INDEX](DECISIONS_INDEX.md) |
| R3-DOCS-LEAN2 | Live docs leaner with no rule dropped (Gemini ACCEPT); budgets CLAUDE 27K, footer 4K, PM_POLICY 14.5K | `R3_DOCS_LEAN2_TASK.md` |
| R3-CIFIX2 | CI run 2 classes fixed in tests (lazy Transformers alias scan, PYTHONPATH-free child env, UTF-8 IO guard, 4 POSIX-only fixes); merged 27086e68 | [R3_CIFIX_TASK](R3_CIFIX_TASK.md) |
| R3-WFTOOLS-AUDIT, R3-KNOWLEDGE-IMPORT | Merged 1bf1096f and b4c2b9ff (restricted `decide` with the user-set curator PIN, decision 267); label patch F2 waits for the requalification window | `R3_WFTOOLS_AUDIT_TASK.md`, `R3_KNOWLEDGE_IMPORT_TASK.md` |
| R3-H200-PROFILE a2 + decision 271 | Merged c868781e: GPU subset validator, canonical endpoint identity, Qwen-Image-2.1 generation and edit on one SGLang service | [R3_ADVISOR_AB_REPORT](R3_ADVISOR_AB_REPORT.md) |
| R3-PRES-REPORT | Merged 30d60eaf: metric v2 (`report` mode; `gate` needs a calibration manifest), label kit; Opus N1 (sub-fraction tiles unscored) fixed by the PM in a3 after two review rounds: every tile with usable exterior pixels is scored for flags | `R3_PRES_REPORT_TASK.md` |
| R3-WORKFLOW-DOCS (decision 272) | Merged 736cb9ba: `docs/agent-workflow.md`, Codex jobs page, hook settings template, closed workflow reviews archived | `R3_WORKFLOW_DOCS_TASK.md` |
| R3-QUANTITY-CAPS (decision 278) | Merged `e003e160` (a2; Opus and Gemini ACCEPT; PM fixed N1/N2) plus digest re-pins `11f68fa9`: no product cap on requested quantities, count grammar 1..999, named limits, 64-box reply bound, silent clamps removed; profile and placement evidence stale until the requalification window | `R3_QUANTITY_CAPS_TASK.md` |
| R3-VAST-B kit | Merged `61c0ab7f` (Opus and Gemini ACCEPT a2) plus merge fixes `ec0eb1f5`; 8 Opus P3 notes kept as residuals (reconnect sleep after close, host key-name check looser than the loader, memory-delta fallback, e2e `requires_services` should name `vlm`, README manifest test, a weak refusal assertion, two small teardown windows); live Vast run `not_run` | `R3_VAST_B_TASK.md`, `R3_VAST_B_A2_REREVIEW_CLAUDE.md` |
| R3-PLANNER-CONTRACT | Merged `12e52988` (a3; PM delta review after round 2): strict repair for every provider (276), long items need a same-kind repaired item in their span; N3 and N5 recorded residuals; planner-hashed evidence stale until the requalification window | `R3_PLANNER_CONTRACT_TASK.md` |
| R3-AUTO-ADD + ADD-REVIEW-PAGE | Merged `1db6c8ba` (Opus and Gemini ACCEPT a2; PM residual fixes N1 and P3-A/B/C): counts only from trusted text, closed ordinals, offline review page | `R3_AUTO_ADD_TASK.md` |
| R3-CI-SWEEP, R3-DOC-AUDIT | Merged `87619a1a` and `dab1923b`; the PM applied the audit's proposals and U1-U3 (task file, PM resolution) | `R3_CI_SWEEP_TASK.md`, `R3_DOC_AUDIT_TASK.md` |

## PM decisions pending user review (consolidated)

- Quantity caps (decision 278, 2026-10-11): user-requested quantities are never refused by a product cap (replaces the AUTO-ADD count cap of 273 and N1); audit done (39 rules, 8 product caps; `R3_QUANTITY_CAPS_TASK.md`), removed (R3-QUANTITY-CAPS merged). PM choices for the ambiguous rows: Q1 one object kind per ADD request stays a named capability limit; Q2 the VLM placement reply carries at most 64 boxes (protocol bound, named reason); Q3 the dev profile `n.max` 4 stays a named capability limit; Q4 Images Edit `n=1` stays, with a named message. Grammar: "twenty one" and "a hundred and one" are accepted as one contiguous numeral (the Gemini pre-mortem proposed failing them closed). Word-form ordinals with a tens word before "second" ("twenty-second", "thirty-second") are not ordinals, because "a thirty-second timer" is ambiguous; they go to review, and digit forms ("22nd") still count.
- ENHANCE-WIRING residual R4 (an unattached addition under a negation or count is still accepted by the additive check; final verification against the original ledger still blocks a false pass): kept as a residual.
- Evidence produced before a code change is stale for the changed path; affected routes are requalified in the final GPU batch (SDXL rows 1-3 rebound in run 2; Qwen 1536 HTTP and Qwen refs/base routes remain).
- CI sharding (269): files are balanced by size (shard 1 collects about 14.2K tests, shard 2 about 10.4K); rebalance from measured durations only if a shard nears its limit.
- PRES-REPORT (provisional per decision 273, final after live runs): metric = N066 rank 1 (alignment-normalised tiled residual, CPU) pre-registered as a draft for user approval; calibration rows only from real user-labelled editor outputs (synthetic perturbations are sensitivity tests only); `gate` needs a hash-bound manifest meeting a one-sided 95 % Clopper-Pearson miss-rate bound <= 0.05 (198a style); profiles stay `off`/`report`; a global edit reports `not_applicable`.
- Knowledge import label fix (F2 patch, unapplied): knowledge_api.py is in four evidence hash scopes, so the patch is applied in the GPU requalification window, before the 285 drafts are imported, and the four reports are regenerated once.
- Advisor (266): keep `--advisor` off by default; one paired run is not enough for a rule ([R3_ADVISOR_AB_REPORT](R3_ADVISOR_AB_REPORT.md)).
- AUTO-ADD (264) evidence gate: every file the design needs (correction_runtime, placement/authorization/review modules, config, jobs) is hash-scoped by the qualification manifests; PM approved editing now and requalifying in the same GPU window (as R3_ENHANCE_WIRING); the exact stale list is in R3_AUTO_ADD_TASK.md. Provisional per decision 273 (final after Vast runs; the count cap is removed by 278): un-hosted area 0.002-0.25 and aspect 0.25-4.0, unquantified plural terminal, static offline review page in the run output directory.
- Vast (b) kit (262, 265, 271): the kit never calls the Vast API (no Vast key; it stops services, verifies VRAM release, closes the tunnel, scrubs, and tells the user to destroy the instance); per-session service keys generated locally and sent over SSH stdin, deleted at teardown; scrub by `rm -rf` plus instance destruction. User-decided (274): direct and proxy endpoints; host key pinned by the kit (cross-path check, fail closed); VLM, SAM 3 and embedding may stay resident beside at most one diffusion service under 45 GB, measured live; SGLang GGUF else bf16; idle timeout 10 min and session 6 h target / 8 h max (275).
- CI run 3 fix (PM, fix loop 259): `project_tmp` teardown now runs with the real `os` functions (Linux `rmtree` uses `dir_fd`, so a test-patched `os.open` broke cleanup); the 8 GB example now mirrors the dev SDXL evidence rebind; the Qwen comparison test uses a labelled version double for the uninstalled private runtime; the auto-reference timing tests patch only the module's own `time`/`asyncio` view. The shared-`time` patch sibling sweep is closed by R3-CI-SWEEP (`87619a1a`).

## User actions open

- Curator PIN: set by the user (2026-10-11). Next: approve the references after the import in the requalification window; review the PRES-REPORT pre-registration draft N082 after the live runs.
- Curator: references approved 2026-10-11 (24 groups; Basenji 3, hoopoe 2, Nyckelharpa 2; the other 15 not selected). Next: index build and activation in the requalification window.
- App restart and `claude update`: the PM says "an toàn để restart" when running workers finish and their results are committed.
- Later label rounds (184b, E2E); `takeown` of sandbox-locked dirs in old worktree `.tmp/` trees.

## Open residuals

Local-only (canonical root, not CI): the excluded `configs/claude-vlm.local.yaml` breaks 4 tracked-profile scans, and 2 `test_editor_route_profiles` cases depend on local `runs/` evidence. H200 profile: `sdxl-images-edit` claims `live_endpoint` with an all-zero digest (pre-existing). Knowledge import: an agent with its own dev profile and PIN could approve as a new dev curator (the dev loopback server already allows that); rule: agents never run `set-pin`. Timing flake `test_generation_jobs_api::test_a_timed_out_submit_still_owns_its_job`; possible selective-run artifact `test_unowned_library_loader_refuses_before_transformers_import[embedding_gemma2_backend]`; hard kill mid-call loses the in-memory cloud entry (ledger durable); local-route oversized reference ends `internal_error`; GEN-RESUME and GPU-PREP residuals in their task files (GEN-RESUME A2-1 is fixed: commit 643c06ce, decision 254).
