# Implementation Status

Current state only (budget in characters: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json), decision 263). One short row per active, blocked or pending item; no history. Closed history, verbatim: [archive/STATUS_R3_2026-10-23.md](archive/STATUS_R3_2026-10-23.md) (the 2026-10-17 state with every row and the full "PM decisions pending user review" block), [archive/STATUS_R3_2026-10-22.md](archive/STATUS_R3_2026-10-22.md), [archive/STATUS_R3_2026-10-16b.md](archive/STATUS_R3_2026-10-16b.md), [archive/STATUS_R3_2026-10-16.md](archive/STATUS_R3_2026-10-16.md), [archive/STATUS_R3_2026-10-15.md](archive/STATUS_R3_2026-10-15.md), [archive/STATUS_R3_2026-10-14.md](archive/STATUS_R3_2026-10-14.md), [archive/STATUS_R3_2026-10-12.md](archive/STATUS_R3_2026-10-12.md), [archive/STATUS-to-20261011.md](archive/STATUS-to-20261011.md), [archive/STATUS_R3_2026-10-08.md](archive/STATUS_R3_2026-10-08.md), [archive/STATUS_R3_2026-10-07.md](archive/STATUS_R3_2026-10-07.md), [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md), [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md) (applied rows: [archive](archive/DECISIONS_INDEX-applied-20261023.md)). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). PM state: `.tmp/pm-state/pm-continuation.md`.

## Current state (2026-10-23)

- **Phase:** R3 `TESTING` and `REVIEWING`. Main flow order (decision 488): merge, CI, one FLUX requalification and G1-G4, run 439, features E1-E3, full-pipeline Vast kit, the user's go, L40S rental, later the H200 gate round ([plan](IMPLEMENTATION_PLAN.md)). The GPU HOLD (471) is lifted by the user ("GPU ready rùi nha").
- **Heads:** root `r3-batch-20261011` @ `f41597a0` (repo PRIVATE). Merge worktree `r3-merge-20261023` @ `5a5c14ba`: `b572aa55` object-fit (474), `d2b4b01b` residual-P3 (476), `8b41eec2` quality-fixes batch B (475), `5a5c14ba` vlmn-r3 merge (488). This docs refresh is the next, uncommitted change there; then fast-forward the root, push, CI.
- **CI:** run 39950692250 RED: one Windows failure (`test_generation_resume_pipeline.py:804`, `test_rc_two_services_starting_together...`) plus a real fence bypass in `generation_pipeline.py:2621-2627`. The fence fix (worker `sonnet-ci-rc-race`) is uncommitted in the root and needs a high-risk review, then goes into `r3-merge` before the integration push. Actions run rarely, batching fixes (277); loop to green (259); public only while a run executes (270). Known flakes: `test_add_dom_export_executes_offline`, `test_cancel_during_reference_worker_revokes_and_drains` (Win), `test_vast_host_runtime` (Ubuntu).
- **Mode:** Claude Code CLI workers by difficulty (232, 233); the PM acts on decidable steps unprompted (277). Merge rule (260): batch -> main + push once branch CI is green AND the GPU batch is done.

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| Run 439 (generation rerun) | 439, 478, 491; R-261 | 3/13 jobs touched (`req-gen-08`, `01`, `02`); preflight FAIL on all three; paused at `439d-req-gen-02` (Qwen 2B reference verifier dropped the correct reference, 477). Haiku window: 500 calls in total for the generation rerun, including `reference_verify_primary` (24 used earlier). Resumes after merge, CI, FLUX requalification and G1-G4 (`r439e-go`); 13 jobs one at a time with the PM per-image verdict. Edit rerun, 446 and pc_r2 each need their own go and call count | [task](R3_REFVERIFY_B_TASK.md) |
| Merges done | 474-477, 488 | object-fit option (`b572aa55`), residual P3s (`d2b4b01b`), quality-fixes batch B (`8b41eec2`), vlmn-r3 (`5a5c14ba`) | `R3_*_TASK.md` |
| Quality-fixes GPU plan G1-G4 | 475, 488 | After one FLUX requalification. Fix before G4 runs: P3-2 (the G4 bar is not checkable or pre-registered). P3-1: V02 label assert per route. P3-3: an N/A row forces whole-job review; G4 reports the count | [task](R3_QUALITY_FIXES_TASK.md) |
| Features E1-E3 | 342-352, 357, 401, 458, 493 | Branch `r3-features-e1-20261023` from `b572aa55` (worktree `.tmp/worktrees/r3-features-e1`, task `tasks/R3_FEATURES_E_TASK.md` there). E1 request consumers (`input_image`, `user_references`), `reference_as_canvas` (352; separate labelled arm, 493), 349/346 long side, 351, 357. E2 text check `min_agreeing_readers`, strict NFC+exact, 347 model-memory mode, 458 OCR readers `gemini`/`claude`. E3 R-261 HTML three-verdict report, 342 likeness, R-259 plan and 401 bf16 plan for the user. Merge E1 -> E2 -> E3, one after another (all touch `config.py`) | R-258, R-259, R-261 |
| Vast prep (`r3-vast-prep`) | 290, 304, 305, 408, 455, 484-486, 489-492 | Batches A and C done. Batch D `6d2e1819`: registered plans n=1, edit-source approval gate and 30 scene prompts, G13 runner, FP8 manifest, VLM probe and serve for order B (FP8) and A+ (SGLang + GGUF), L40S kit with the 489 order, 480 min session. Schedule 534 vs 480 min: resolve before the go. Batch F not built: 455 flow profiles (every stage `off` today), `run_flow.sh`, 290 overlays, 340/310 set steps, warm-pool files (399, 400). Batches D and F get one review together. No rental before the user's go (417) | [N079](../docs/note/N079-vast-gpu-host.md) |
| Experiments and sets for the kit | 287a, 289a, 290, 304, 305, 484, 490, 492 | Built options (R3-ADD-OPTIONS, R3-COUNT-FIX) are run as pre-registered A/B on the rental; the sets of 490 (120 prompts, 340 set, keyword and cultural cases, 310 count images); extra editor arms Qwen-Image-2.1 and SDXL (492) | R-075, R-218, R-249, R-250 |
| Laptop generate+edit | 463, 464 | Two-call measurement after run 439 (8 GB, report-only) | |
| Edit sources | 485 | 30 FLUX.2 images, the user approves each; after run 439 | |
| Gemini live check | 480 | At most 10 calls, after run 439 | |
| Route A / pc_r2 | 446, 439-442 | Route A shipped as an experimental arm (guard FAIL stays on record, 440-442); the 446 context rerun and pc_r2 need their own go | `R3_ROUTE_A_GUARD_TASK.md` |
| Blind labels | 444 | Batched images for the user's blind labels after run 439 | |
| Alias import | 436, 438, 442 | 16 concepts written and verified (2026-10-22). Index not yet re-embedded (aliases are in the semantic text): GPU step before the run | `R3_VN_ALIASES_IMPORT_TASK.md` |
| Open P3s | 476, 488 | vlmn-r3: the ratchet misses `BaseApiClient`/`_api_client`. Quality-B P3-1..3 above. Concept retrieval R1 (admission lock across a slow load), R2/R3 (untested settling-wait, LRU stamp), R4 (constructor skips member-cap check), R5 (guard scans `*.yaml` only), R6 (idle eviction while a stop would suffice). Haiku-arm: ledger and witness deleted together, another project root, hand-edited key without `hidden_arm_identity` reads legacy | |
| Old branches | | `r3-a2-digest-v2`, `r3-concept-d-exp`, `r3-gpu-quality`: decide or delete after run 439 (evidence into `tasks/` first) | |
| Requalification window, 8 GB | 260, 275 | One FLUX requalification after green CI regenerates stale hash-scoped reports once (gemini-reference, flux-http, qwen-http, served micro-batch, capacity-one, flux2 global-edit, `merged_vlm_*`, plus scopes staled by later code); also the knowledge index build and activation, Qwen 1536 retry, correction-on e2e (R-165); then drop `.flake8` F401/F402 ignores for `config.py` | [runbook](R3_GPU_BATCH_RUNBOOK.md) |
| Reference e2e arm B | 257, R-029, R-234 | `not_run` (GPU round 3); rerun after a planner fix (293) | [runbook](R3_GPU_BATCH_RUNBOOK.md) |
| Planner re-test with a larger VLM on Vast | 261 | After the rental (L40S): Qwen3.8-27B UD-Q2_K_XL + mmproj-F16 | [N079](../docs/note/N079-vast-gpu-host.md) |
| Fable flow audits | 293-297 | After the local-profile regeneration and the GPU round (296c) | [task](R3_HAIKU_USD_BUDGET_TASK.md) |
| Queue after R3 | 272 | claude-mem workflow ideas (digest at SessionStart, FTS5 note search, tool journal, secret filtering, quota-aware skipping); archive the dirty worktrees | `.tmp/claude-mem-research/report.md` |
| `.gitignore` F5 | plan | Lands with the R3 push | [plan](IMPLEMENTATION_PLAN.md) |

## Open question for the user

None open. Next: the user's go for the L40S rental (417), asked in plain chat when the Vast kit batches D and F are reviewed. Quality and R-261 come before quota; more agents are fine when justified.

## PM decisions pending user review

- **Local profiles patched (386(3)):** 3 OCR profiles (drain deadline >= 1500 s, user value) and 1 superseded gemma2 profile were moved to `.tmp/local-profile-backup-20261017/unloadable/`.
- **Standing provisional (273):** PRES-REPORT metric N066 rank 1 report-only, `gate` needs a hash-bound manifest (Clopper-Pearson <= 0.05), profiles `off`/`report`; AUTO-ADD un-hosted area 0.002-0.25, aspect 0.25-4.0, static offline review page (stale list in `R3_AUTO_ADD_TASK.md`); advisor (266) off by default; Vast kit (262, 265, 271, 274, 275): never calls the Vast API, per-session keys over SSH stdin, host key pinned, one diffusion service under 45 GB, idle 10 min, session length now 480 min (489; was 6 h / 8 h).
- **Provenance R-238 (T-PROV):** a licence entry is recorded only for attribution or ShareAlike duties; CC0 and `rights-class:*` assets add nothing. An `enhancer_only` reference counts as used (the safe legal error). "Used" in an edit means sent in the delivered chain, deduplicated by `rights_version_id` and merged with the generation list. An edit-only job gets a top-level `licence` list. There is no schema bump.
- **R-259 change kinds (T-R259), PM decision pending user review.**
  - The ceiling is required and has no default.
  - Committed profiles translate today's 3 flags into kinds. Identity, age or gender, expression, viewpoint and text stay off until a measured round.
  - The kind is a closed enum in the existing planner schema, bound to a verbatim prompt excerpt, with no keyword table. `EditOperation.change_kind` is required and must equal its ledger kind.
  - The flags stay real fields, kept consistent with the ceiling. Planner digests are regenerated once; `policy_sha256` is unchanged.
  - Every requirement bound to an operation must share its kind.
  - `structure_verified` (R-028) needs a named calibration record.
  - Ceiling entries are `{kind, scope}`.
- **Auto gaps (T-AUTO-GAPS), PM decision pending user review.**
  - **R-262 source marks:** the VLM lists the source's marks. An uncovered mark is a mandatory preservation goal. Loss outside the permitted change blocks the pass; loss inside the edit, in a background change or in a global edit is advisory; "keep" in the prompt makes it binding.
  - **R-028 structural metrics:** built dark. Thresholds are required profile values, calibrated on the laptop 504 edits and proposed to the user before the L40S.
  - **R-074:** "terminal with a reason" counts as a defined automatic outcome.
  - **R-260:** automatic mode never stops to clarify. It returns the question next to the labelled image.
- **T-PLACE-NA (decision 502 follow-up), PM decision pending user review.**
  - A verifier `not_applicable` counts only on placer-NA rows whose ledger kind is in the required profile list `post_edit_verification.not_applicable_kinds` (today `[global]`).
  - It also needs non-blank evidence and a different-provider verifier outside the placer set, whatever `independence_scope` says.
  - The verifier is blind: the NA option is shown uniformly by kind, never by the placer flag.
  - The prompt moves to V07.
- **E2 text checks (346-348), PM decision pending user review.**
  - The expected text is a TEXT requirement taken verbatim from the prompt; no request field is added.
  - A pass needs at least `min_agreeing_readers` complete readers that match (348).
  - An incomplete or failed read is `unverified`.
  - An empty complete read is a mismatch for a positive text requirement, and a match for "no text".
  - Planner-bypassed jobs label text "not checked".
  - Lenient mode follows the 347 words: NFKD, strip marks, case, spacing, punctuation and format characters; `đ` maps to `d`, as in Vietnamese written without diacritics.
  - Strict mode is NFC, then an exact match.
- **Warm pool (399):** H200 24 GiB RAM, 6 CPU, 12 GiB VRAM; a committed warm pool needs an approving decision and explicit budgets.
- **Budgets and policy:** Claude `max_output_tokens` 8192 on 8 GB profiles, `MAX_PLANNER_ATTEMPTS` 4, a month without a credit row refuses escalation (from 2026-11-01), USD credit 8 GB = 100, H200 = 0 until split. 287/288a: automatic ADD has no fallback, human mode reaches `NEEDS_REVIEW`. 283-285: H200 fallback FLUX.2, Qwen-Image-2.1, SDXL; R3-REF-VERIFY on by default. 289-291a: pass policy `unverified` default, `visual` optional.
- Earlier Step 0 choices (ALWAYS-IMAGE, MERGED-VLM, CONCEPT-WIRING/BUDGET/SRC-FIX, HAIKU-ARM, SKIP-CAPPED, GATE-*, NAME-IDENTITY, SERVICE-RESOURCES, REQUEST-V2): approved in decisions 413, 416, 418, 419 or merged; full text in [archive/STATUS_R3_2026-10-23.md](archive/STATUS_R3_2026-10-23.md).
- Evidence from before a code change is stale for the changed path and is requalified in the final GPU batch.

## User actions open

- Curator PIN set (2026-10-11). Next: review the PRES-REPORT pre-registration draft N082 after the live runs.
- Curator references approved 2026-10-11 (decision 281): 24 sources, 180 approved heads, 105 `pending_review`. Never ask again. Next: index build and activation in the window.
- App restart and `claude update`: the PM says "an toàn để restart" when running workers finish and results are committed.
- Later label rounds (184b, 444, E2E); `takeown` of sandbox-locked dirs in old worktree `.tmp/` trees.

## Open residuals

Local-only (canonical root, not CI): `r3-e2e-knowledge-profile.local.yaml` lacks `prompt_budget`; the excluded `configs/claude-vlm.local.yaml` breaks 4 tracked-profile scans, and 2 `test_editor_route_profiles` cases depend on local `runs/` evidence. H200 profile: `sdxl-images-edit` claims `live_endpoint` with an all-zero digest (pre-existing). Knowledge import: an agent with its own dev profile and PIN could approve as a new dev curator; rule: agents never run `set-pin`. Timing flake `test_generation_jobs_api::test_a_timed_out_submit_still_owns_its_job`; possible selective-run artifact `test_unowned_library_loader_refuses_before_transformers_import[embedding_gemma2_backend]`; hard kill mid-call loses the in-memory cloud entry (ledger durable); local-route oversized reference ends `internal_error`; transliterated or accent-stripped leak copies not caught by the reference-leak check; GEN-RESUME and GPU-PREP residuals in their task files.
