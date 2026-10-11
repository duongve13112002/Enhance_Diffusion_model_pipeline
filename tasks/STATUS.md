# Implementation Status

Current state only (budget in characters: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json), decision 263). One short row per active, blocked or pending item; no history. Closed history, verbatim: [archive/STATUS-to-20261011.md](archive/STATUS-to-20261011.md) (everything to the R3 code freeze, 2026-10-11), [archive/STATUS_R3_2026-10-08.md](archive/STATUS_R3_2026-10-08.md), [archive/STATUS_R3_2026-10-07.md](archive/STATUS_R3_2026-10-07.md), [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md), [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Live PM state (workers, supervisor): `.tmp/pm-state/pm-continuation.md`.

## Current state (2026-10-11 ~17:50 local)

- **Phase:** R3 `TESTING` and `REVIEWING` after code freeze (2026-10-11). Batch branch `r3-batch-20261011`; main = release 0.23 docs (untouched since 2026-10-07).
- **Mode:** Sonnet-first with Claude Code CLI workers (decisions 213, 232, 233); **user away**: the PM completes R3 per the completion list in `.tmp/pm-state/pm-continuation.md` and logs new choices below.
- **Merge rule (decision 260):** `r3-batch-20261011` -> main + push is pre-approved once branch CI is green AND the GPU batch is done. Anything that starts GitHub Actions needs the user's go-ahead (258); an approved CI run loops fix -> push -> redispatch until green (259). Repo visibility: public only while a run must execute, then private (270).
- **Plan audit 2026-10-11** (`.tmp/planaudit/PLAN_AUDIT_20261011.md`, Opus): 20 follows, 11 deviations, 6 gaps, 9 risks; no product deviation from the decision gates.

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| CI run 3 (2 shards per OS + combined Ubuntu coverage gate) | 259, 261, 268, 269 | Running (38132808821) on `0f87214e`: CIFIX2 test fixes (no torchvision: lazy-import fix, 268), sharding (269), dev golden re-pin | [R3_CIFIX_TASK](R3_CIFIX_TASK.md) |
| Knowledge import a2 (`sonnet-kimport2`) | 238, 240, 257, 267; R-029, R-230, R-240 | Running: restricted `decide` with a user-set curator PIN, honest draft labels, R-230 licences; then Opus + Gemini delta review | `R3_KNOWLEDGE_IMPORT_TASK.md` (worktree `r3-kimport`) |
| Workflow tooling audit a2 (`sonnet-wfaudit2`) | 109, 232, 233 | Running: Gemini F-01 P1 (purge could delete ledgers / busy trees) and F-02..F-08 + Sonnet R-01..R-05 | `R3_WFTOOLS_AUDIT_TASK.md` (worktree `r3-wfaudit`) |
| R3-PRES-REPORT a1 (`sonnet-presreport`) | 169b, 184, 264; R-059, R-060 | Running after a Gemini pre-mortem; report mode only, gate needs a hash-bound calibration manifest | `R3_PRES_REPORT_TASK.md` (worktree `r3-presreport`) |
| R3-H200-PROFILE a1 (A/B arm B kept) | 264, 266; R-030, R-111, R-132, R-134, R-167, R-169 | Gemini review running; A/B result in [R3_ADVISOR_AB_REPORT](R3_ADVISOR_AB_REPORT.md) | worktree `r3-h200-base` |
| Workflow ideas from claude-mem (decision 272) | 272 | Queued after the R3 items: decision digest at SessionStart, FTS5 note search, LLM-free tool journal, secret filtering in hook writes, quota-aware skipping; pushed to GitHub when done | `.tmp/claude-mem-research/report.md` |
| R3-ADD-REVIEW-PAGE, R3-AUTO-ADD | 264, 215, 216; R-163, R-193..R-195 | Queued: Gemini pre-mortem first | [REQUIREMENTS](REQUIREMENTS.md) |
| Planner contract implementation | 265; R-206, R-244 | Queued: Gemini pre-mortem, then implementation and live re-measure (<= 10 Haiku calls on 5 e2e prompts + 2B local on 60) | [R3_PLANNER_CONTRACT_DESIGN](R3_PLANNER_CONTRACT_DESIGN.md) |
| Native-root nodes (16) and native precision nodes (8) | R-095, R-170 | Freeze nodes 24/24 PASS (`.tmp/pm-freeze/freeze-run.log`) | [R3_INTEGRATION_TASK](R3_INTEGRATION_TASK.md) |
| Reference e2e arm B | 257, R-029 | `not_run`: needs the user's PIN and curator approvals (minimum Basenji 4, hoopoe 2, Nyckelharpa 3) and an activated index | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Correction-on e2e | R-165 | `not_run`: needs the HTTP adapter | [R3_GPU_BATCH_TASK](R3_GPU_BATCH_TASK.md) |
| Vast option (b) kit | 262, 265 | Queued: SSH tunnel to loopback services with service keys (section 8 exception, decision 265) + e2e step | [N079](../docs/note/N079-vast-gpu-host.md) |
| Planner re-test with a larger VLM on Vast | 261 | After the rental (L40S): Qwen3.8-27B unsloth UD-Q2_K_XL + mmproj-F16 | [N079](../docs/note/N079-vast-gpu-host.md) |
| Qwen 1536 HTTP images-edit | R2 requal | Unqualified on this host; retry with a fresh output directory per attempt | [R3_REQUAL_DIAG_TASK](R3_REQUAL_DIAG_TASK.md) |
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
| Decisions 258-270 | CI go-ahead rules, merge pre-approval, planner/Haiku/Vast answers, CI limits, document budgets, step-3 items, planner contract and SSH-tunnel exception, advisor pilot, curator PIN, CI torchvision/shards, repo visibility | [DECISIONS_INDEX](DECISIONS_INDEX.md) |
| R3-DOCS-LEAN2 | Live docs leaner with no rule dropped (Gemini ACCEPT); budgets CLAUDE 27K, footer 4K, PM_POLICY 14.5K | `R3_DOCS_LEAN2_TASK.md` |
| R3-CIFIX2 | CI run 2 classes fixed in tests (lazy Transformers alias scan, PYTHONPATH-free child env, UTF-8 IO guard, 4 POSIX-only fixes); merged 27086e68 | [R3_CIFIX_TASK](R3_CIFIX_TASK.md) |

## PM decisions pending user review (consolidated)

- ENHANCE-WIRING residual R4 (an unattached addition under a negation or count is still accepted by the additive check; final verification against the original ledger still blocks a false pass): kept as a residual.
- Evidence produced before a code change is stale for the changed path; affected routes are requalified in the final GPU batch (SDXL rows 1-3 rebound in run 2; Qwen 1536 HTTP and Qwen refs/base routes remain).
- CI sharding (269): files are balanced by size (shard 1 collects about 14.2K tests, shard 2 about 10.4K); rebalance from measured durations only if a shard nears its limit.
- PRES-REPORT (provisional per decision 273, final after live runs): metric = N066 rank 1 (alignment-normalised tiled residual, CPU) pre-registered as a draft for user approval; calibration rows only from real user-labelled editor outputs (synthetic perturbations are sensitivity tests only); `gate` needs a hash-bound manifest meeting a one-sided 95 % Clopper-Pearson miss-rate bound <= 0.05 (198a style); profiles stay `off`/`report`; a global edit reports `not_applicable`.
- Knowledge import label fix (F2 patch, unapplied): knowledge_api.py is in four evidence hash scopes, so the patch is applied in the GPU requalification window, before the 285 drafts are imported, and the four reports are regenerated once.
- Advisor (266): keep `--advisor` off by default; one paired run is not enough for a rule ([R3_ADVISOR_AB_REPORT](R3_ADVISOR_AB_REPORT.md)).
- AUTO-ADD (264) evidence gate: every file the design needs (correction_runtime, placement/authorization/review modules, config, jobs) is hash-scoped by the qualification manifests; PM approved editing now and requalifying in the same GPU window (as R3_ENHANCE_WIRING); the exact stale list is in R3_AUTO_ADD_TASK.md. Provisional per decision 273 (final after Vast runs): count cap 3, un-hosted area 0.002-0.25 and aspect 0.25-4.0, unquantified plural terminal, static offline review page in the run output directory.
- Vast (b) kit (262, 265, 271): the kit never calls the Vast API (no Vast key; it stops services, verifies VRAM release, closes the tunnel, scrubs, and tells the user to destroy the instance); per-session service keys generated locally and sent over SSH stdin, deleted at teardown; scrub by `rm -rf` plus instance destruction. User-decided (274): direct and proxy endpoints; host key pinned by the kit (cross-path check, fail closed); VLM, SAM 3 and embedding may stay resident beside at most one diffusion service under 45 GB, measured live; SGLang GGUF else bf16. Pending: warm-pool idle timeout 10 min.
- CI run 3 fix (PM, fix loop 259): `project_tmp` teardown now runs with the real `os` functions (Linux `rmtree` uses `dir_fd`, so a test-patched `os.open` broke cleanup); the 8 GB example now mirrors the dev SDXL evidence rebind; the Qwen comparison test uses a labelled version double for the uninstalled private runtime; the auto-reference timing tests patch only the module's own `time`/`asyncio` view. Sibling sweep open: about 34 other tests patch the shared `time` module (`monkeypatch.setattr(<module>.time, ...)`) and can record sleeps from unrelated threads; convert them in a follow-up CI-hardening task.

## User actions open

- Curator PIN: set by the user (2026-10-11). Next: approve the references after the import in the requalification window; review the PRES-REPORT pre-registration draft N082 after the live runs.
- Curator SPA: approve the imported references (minimum Basenji 4, hoopoe 2, Nyckelharpa 3) after `sonnet-kimport` lands.
- App restart and `claude update`: the PM says "an toàn để restart" when running workers finish and their results are committed.
- Later label rounds (184b, E2E); `takeown` of sandbox-locked dirs in old worktree `.tmp/` trees.

## Open residuals

Local-only (canonical root, not CI): the excluded `configs/claude-vlm.local.yaml` breaks 4 tracked-profile scans, and 2 `test_editor_route_profiles` cases depend on local `runs/` evidence. H200 profile: `sdxl-images-edit` claims `live_endpoint` with an all-zero digest (pre-existing). Knowledge import: an agent with its own dev profile and PIN could approve as a new dev curator (the dev loopback server already allows that); rule: agents never run `set-pin`. Timing flake `test_generation_jobs_api::test_a_timed_out_submit_still_owns_its_job`; possible selective-run artifact `test_unowned_library_loader_refuses_before_transformers_import[embedding_gemma2_backend]`; hard kill mid-call loses the in-memory cloud entry (ledger durable); local-route oversized reference ends `internal_error`; GEN-RESUME and GPU-PREP residuals in their task files (the PM note still lists GEN-RESUME A2-1 as open; INT-FIX6 recorded it fixed, decision 254: verify).
