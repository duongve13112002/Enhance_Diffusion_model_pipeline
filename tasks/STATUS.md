# Implementation Status

Current state only (budget in characters: [doc_budgets.json](../tools/agent-workflow/doc_budgets.json), decision 263). One short row per active, blocked or pending item; no history. Closed history, verbatim: [archive/STATUS_R3_2026-10-12.md](archive/STATUS_R3_2026-10-12.md) (merged-task rows, closed bullets), [archive/STATUS-to-20261011.md](archive/STATUS-to-20261011.md) (everything to the R3 code freeze, 2026-10-11), [archive/STATUS_R3_2026-10-08.md](archive/STATUS_R3_2026-10-08.md), [archive/STATUS_R3_2026-10-07.md](archive/STATUS_R3_2026-10-07.md), [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md), [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md). Decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md). Snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Plan: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Live PM state (workers, supervisor): `.tmp/pm-state/pm-continuation.md`.

## Current state (2026-10-14 ~19:30 local)

- **Phase:** R3 `TESTING` and `REVIEWING` after code freeze (2026-10-11). Batch branch `r3-batch-20261011`; main fast-forwarded to `696fc426` after CI run 38268524744 (Windows + Ubuntu, coverage gate) passed on `24caf91e`; later commits were docs and task files only.
- **Mode:** Claude Code CLI workers by difficulty (decisions 232, 233; Codex ended, 209). The PM completes R3 per the completion list in `.tmp/pm-state/pm-continuation.md`, acts on every decidable step unprompted (277) and logs new choices below.
- **Merge rule (decision 260):** `r3-batch-20261011` -> main + push is pre-approved once branch CI is green AND the GPU batch is done. The PM runs GitHub Actions without asking but rarely, batching fixes (277, replacing 258); a CI run loops fix -> push -> redispatch until green (259). Repo visibility: public only while a run must execute, then private (270).
- **Plan audit 2026-10-11** (`.tmp/planaudit/PLAN_AUDIT_20261011.md`, Opus): 20 follows, 11 deviations, 6 gaps, 9 risks; no product deviation from the decision gates.

## Active, blocked and pending

| Item | R-IDs / decision | State | Link |
|---|---|---|---|
| Merged 2026-10-14/15 (rows archived verbatim in [archive/STATUS_R3_2026-10-15.md](archive/STATUS_R3_2026-10-15.md)) | | R3-COUNT-ROUTES `37f84502`, R3-EXPLICIT-CONFIG `831163bf`, R3-POLICY-CHOICES, R3-GPU-PREFLIGHT, R3-CONFIG-EFFECT, R3-PHASE-A0 `648de9ad` (queued from it: quality-judge rewording, WebP defect, 349 long side) | |
| Closed 2026-10-16 ([archive](archive/STATUS_R3_2026-10-16.md)) | 364, 372, 346, 351, 336-338, 259 | R3-OCR-READERS, R3-KB-IMPORT P2a, R3-PROCESS-V2, CI sweep, correction-on e2e | |
| R3-SERVICE-RESOURCES | 364, 366, 371; R-254, R-255 | IMPLEMENTING: B0+S0 `c0cc78f5`, S4 `b19684c3` (store Protocols, `scaling.max_replicas`, per-host instance lock); B1 (DINO + embedding on the shared `resources` block, embedding refuses `warm`) MERGED `e8394184` 2026-10-15; B2 (`gpu-lease/3` ledger with holder locks, budgeted DINO+OCR sharing, `host-resources/1`, network-FS refusal, `le=3600` and DINO ceilings removed, F-S1..F-S4) MERGED 2026-10-16 after review RETURN (F1 P2 prune before commit), fix 1, delta ACCEPT, fix 2 (PM merge found an unbounded ledger `json.loads`, review miss). PM decisions pending user review: H200 VRAM total from the datasheet (unmeasured); waiter marker stays `gpu-lease/2`; release writes nothing to the ledger; host-file caps removed; OCR H200 20 GiB per worker; `reranker` kind refused until B4. Queue: wire `snapshot_ledger` into service-info. 167 ignored local profiles fail to load (386(3) helper). Gemini supplementary reviews pending (B1, B2). Next S1, S2, S5, S6, which wait for the user's scaling answers ([scaling note](../docs/note/R3-service-scaling-design.md)) | worktree task |
| R3-REQUEST-V2 | 355, 369(3); R-258, R-260 | IMPLEMENTING (Phase A, F-13): `generation-jobs/2`; B1+B2 `cb5a9d86` (Gemini READY, 3 P3), B3 multipart + B4 durable request images `7b029f23`; Opus B1-B4 + Gemini B3-B4 review running; then B5, B6 (B6 removes the 369(3) deferral) | worktree task |
| R3-WORKFLOW-353 | 352-354 | IMPLEMENTING 2026-10-15: R3-AUDIT-NONHOOK merged `f5e1e16b`; R3-GUARD-HOOKS (P-01/03/04/05/07/12/13/15, PM denies, WP-14) merged `cb56a35c` after two review rounds plus PM replay of 57 probes (residuals: N8 safe-direction block, F13 format characters, new false blocks listed in the tools README; shell reads of `.secrets/` are left to the settings denies); live settings next; R3-MEMORY-HOOKS (WP-02/07/09/10/12/15) merged after two review rounds, `applied:` markers filled for 340-356 (P3 residuals R7 stale settled head, R9 at-most-once events, R10 Windows git hang, a number followed by a quoted word counts as a supersession; `tasks/R3_MEMORY_HOOKS_REVIEW.md`); PM docs WP-01/03/04/05/06/11/13 done, footer lines after AUDIT-NONHOOK; the PM applies live settings after review ([audit](../docs/note/R3-tool-audit.md), [review](../docs/note/R3-fable-workflow-review.md)) | DECISIONS 352-354 |
| R3-CONCEPT-RETRIEVAL | 359-362; R-258, R-261 | STEP 0 APPROVED 2026-10-15 (priority 362): "recognise, then decide" (windows, dense, folded and trigram lexical, RRF, reranker service, abstention, concept cards local Qwen first); evaluation-only mock base of about 500 Gemini-written concepts, tune/negative sets by Gemini, sealed set held by the PM; Gemini pre-mortem before code. IMPLEMENTING `3975493e`: eval tooling, reranker client, mock base `mock-g1` (515 concepts) embedded; local Qwen cards 8/16 accepted. Haiku card run p1 (8 calls) approved by the user (372, cap 80 on 2026-10-15 only); tune queries `tuneq-g1` (1546); `e9f9fb95`: whole-prompt baseline Qwen3 R@10 0.802 (FA 1/393), the 4-word window stage is worse for both embedders (cue over-exclusion, shared 0.75 floor); next: cue-scope fix, per-embedder floors fitted on the tune split, reranker; sealed set held by the PM | `R3_CONCEPT_RETRIEVAL_TASK.md` (worktree) |
| R3-CONFIG-EFFECT-FOLLOWUP | 354; R-254, R-255 | IMPLEMENTING: Batches 1-4 MERGED `8a7c8cc4` (ratchet 92 to 28 exemptions, 14 to 7 pins; B4 Opus ACCEPT 4xP3 fixed, Gemini READY); Batch 5 MERGED `394ee83e` (ratchet 28 to 12 exemptions, 7 to 5 pins; Gemini reference-token admission, feather budget, `transport_retries` with third-party Images Edit retries refused as safety-bound, warm-pool approval, linked weight files refused; Gemini READY, Opus RETURN then ACCEPT; residual D1: the 369(3) deferral row's marker may outlive the fix); 146 ignored local profiles patched (backup `.tmp/local-profile-backup/20261015-160411`; 18 load, 128 still fail for older reasons, 123 of them legacy `requirement_planner.qwen_provider`); `ruamel.yaml` 0.19.1 installed in `.venv` for the PM's local-profile patch script; Batch 6 (retrieval keys) after R3-CONCEPT-RETRIEVAL; ignored local profiles need the patch script before live runs; pre-existing failures to watch in CI: `test_image_generation` smoke and `test_claude_count_route` (`preflight_profile`) | `R3_CONFIG_EFFECT_FOLLOWUP_TASK.md` (worktree) |
| R3-SAM-COUNT-SWEEP | 330-332; R-256 | Dump + recount done on the dev GPU (bf16 60/60; in sample 0 false, held out 3 false: hint only; [note](../docs/note/R3-sam3-counting-analysis.md) section 5); merge approved (332), review running | `R3_SAM_COUNT_SWEEP_TASK.md` (worktree) |
| Open code tasks before the Fable flow audits | 293, 295, 296, 297 | Merged: R3-ADD-OPTIONS `574084d8`, R3-HAIKU-ESCALATION `99fea7ba`, R3-HAIKU-USD-BUDGET (a3). Each stales hash-scoped evidence (lists in their task files); requalified in the GPU round. R3-ADD-EDITOR-PLACED (a2; Opus + Gemini ACCEPT), R3-COUNT-FIX (a4: F1, F4 opt-in, F3 opt-in; Opus + Gemini, then delta checks). Next: CI, local-profile regeneration, GPU round (297b), R3-COUNT-REMOVE (F2). The two Fable 5.1 flow audits run after these merge (296c) | [R3_HAIKU_USD_BUDGET_TASK](R3_HAIKU_USD_BUDGET_TASK.md) |
| Workflow ideas from claude-mem (decision 272) | 272 | Queued after the R3 items: decision digest at SessionStart, FTS5 note search, LLM-free tool journal, secret filtering in hook writes, quota-aware skipping; pushed to GitHub when done | `.tmp/claude-mem-research/report.md` |
| Requalification window, 8 GB GPU (user: "Ok nha bạn cứ chạy") | 260, 275 | After green batch CI: regenerate stale hash-scoped reports once (F2 applied `db574d4e`), knowledge index build and activation, e2e arms A and B, Qwen 1536 retry, correction-on e2e (R-165); then drop the `.flake8` per-file F401/F402 ignores for `config.py` (R3-LINTFIX, [task](R3_LINTFIX_TASK.md)) | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Reference e2e arm B | 257, R-029, R-234 | `not_run` (GPU round 3): index built and active (build-ec0eaa18, 24 records, 180 approved heads; keys re-created 292a); arm B ran 8 jobs: 7 completed_unverified / ledger_untrusted, e2e-041 planner_identity_missing; retrieval never ran (no trusted ledger); wall p50 65.1 s, p95 85.1 s. Rerun after a planner fix (293) | [R3_GPU_BATCH_RUNBOOK](R3_GPU_BATCH_RUNBOOK.md) |
| Planner re-test with a larger VLM on Vast | 261 | After the rental (L40S): Qwen3.8-27B unsloth UD-Q2_K_XL + mmproj-F16 | [N079](../docs/note/N079-vast-gpu-host.md) |
| Qwen 1536 HTTP images-edit | R2 requal | Unqualified on this host; retry in the requalification window with a fresh output directory per attempt | [R3_REQUAL_DIAG_TASK](R3_REQUAL_DIAG_TASK.md) |
| `.gitignore` F5 | plan | Lands with the R3 push | [IMPLEMENTATION_PLAN](IMPLEMENTATION_PLAN.md) |

## Merged since the code freeze

Rows to 2026-10-13: [archive/STATUS_R3_2026-10-14.md](archive/STATUS_R3_2026-10-14.md). R3-DAY-CEILING merged `86090611` (314(1), 315, 321, 322; R-254): Claude and Gemini budget clamps are required profile values (today's numbers), no source caps; cloud logical-call counts editable (today 1, N > 1 refused per route by name).

## PM decisions pending user review (consolidated)

Closed quantity-cap (278), R3-FIX-282-B, R3-COUNT-FIX, editor-placed (300, 302a), 355 (approved in 357) and post-362 (approved in 363) items: [archive](archive/STATUS_R3_2026-10-15.md).

- 2026-10-15 (user away): A0 label page position-match threshold 0.6 (page only, not a pipeline gate); config Batch 5 Gemini `max_tokens_per_reference_image` 2240 per reference (assumption: the two ai.google.dev pages disagree, 1120 approximate vs 258-token tiles; the loader refuses below 1120; no per-job `count_tokens` call). Batch 5 ordering (not a semantics change): the auto-reference admission refusal of 369(3) lands after the Phase A request-v2 merge, as the approved Q5 row says; explicit references are refused now.
- R3-REQUEST-V2 (Phase A, 355; user away): per-request output geometry = optional `aspect_ratio` (key of a per-generator `output_geometry.aspect_sizes` table) or `size` (within generator bounds), never both, default profile `1:1` (342(7)), size above the measured size refused while `batch.status: measured`, Gemini takes aspect only; user references = image bytes plus optional label, request-scoped, purged with the job, counted with the input image against a profile cap (refuse, never trim), sent before automatic references and still REF-VERIFY'd; `text_check` = `lenient|strict|off|null`, a request may tighten but never switch off; automatic references above `max_reference_images` keep the R-225 trim with a visible trim record (375 supersedes the 369(3) refusal). v1 requests refused by name.
- Scaling design (371) open user questions, defaults applied meanwhile: `/ready` stays keyed (ALB uses public `/health`); `NVIDIA_VISIBLE_DEVICES` only under `runtime: container`; latency-gated profiles keep `min_replicas >= 1`; vLLM/SGLang attach-only; drain by SIGTERM and keyed `POST /v1/drain` (uvicorn closes listeners before lifespan shutdown, so SIGTERM alone never shows `draining`).
- R3-SERVICE-RESOURCES (Gemini F2 fix): `gpu_vram_budget_bytes` and `gpu_reserve_bytes` apply per worker process, so a service needs `workers_per_gpu x (budget + reserve)` per GPU (conservative: may refuse a set that fits when workers share one process, never admits one that cannot).
- R3-OCR-READERS O4: the 8 GB OCR examples (Surya, PaddleOCR-VL) use a 5 GiB budget + 1 GiB reserve instead of 6 + 1 (6.85 GiB free under WDDM, measured peak 2.5 GiB).
- Decision 373 (user, 2026-10-15 evening) approved the REQUEST-V2, scaling, OCR 5+1 GiB and per-worker-budget lines above; they stay listed until their tasks merge.
- R3-NAME-IDENTITY: MERGED 2026-10-15 after fix rounds 1-3 and a P3 round (Sonnet reviews ACCEPT; 2097 merge tests passed). Gemini review is pending its quota reset. Ignored local profiles still need the 3 new keys. **PM decisions pending user review** (detail in `implementation-notes.md`):
  - `name_numerals: refuse` keeps the pre-380 behaviour.
  - A plain-ENTITY name numeral is record-gated.
  - An unkeyable name form is refused and capped.
  - A literal `|` is read as a separator.
  - Consecutive numeral pieces (`Audi A8 L`) get no key.
  - Query punctuation ends a word.
- R3-GATE-ACCENT (385, user away for the Step 0): marked Vietnamese syllables whose ASCII skeleton is the liftable English cue `ban`/`non` (`bàn`, `bạn`, `bán`, `nón`) are no longer English cues; the scope is limited to an explicit literal set; replays of earlier runs on such prompts give a different keyword set. Fix round 1 (strict Vietnamese spelling check) running. Follow-ups decided in 385: `no`/`not` syllables, compounds and unmarked words. R3-GATE-NOFAMILY MERGED 2026-10-16 (`83069a71`, Sonnet review 2 ACCEPT, 2242 merge tests). PM decisions under 385/389:
  - only the seven real words `nô nốt nơ nó nở nổ nợ` are freed (NFC + casefold of the raw token);
  - single-letter runs that spell any English cue refuse (accepted over-refusal: `U R B A N`, `N.O.A.A.`).

  R3-GATE-COMPOUNDS MERGED 2026-10-16 (`ca9b3738`, Sonnet review 2 ACCEPT, PM D1 test kills M8, 423 merge tests). PM decisions under 385/389, pending user review:
  - seven-entry closed compound table, bound by position;
  - marked `chân dung` is head-initial;
  - accepted over-refusal: `trên không trung`;
  - residuals: `không khí hậu` and `thiếu nữ trang` are admitted.
- R3-CI-FIX6 MERGED 2026-10-16 (`27c0461b`, Gemini review READY):
  - the pytest safety guard is scoped to win32;
  - Ubuntu shards run with `faulthandler_timeout=900` so a stalled test is named;
  - test pipe and child-process reads are bounded;
  - the enhancer double-deadline label is fixed.

  The next CI run checks the shard-4 hang.
- R3-CI-FIX7 MERGED 2026-10-16 (`cc53c5b8`, PM-reviewed, diagnostics only). CI 38840579565 was cancelled: Ubuntu shard 4 hung at 95% for 1 h with no dump, and it had two `F`s at 31% and 56%. Windows could not reproduce it (9783 passed).
  - On Ubuntu, CI now logs every test id (`-v`).
  - `faulthandler_timeout=600` is set with exit on timeout.
  - A heartbeat is printed every 120 s.
  - The test step has its own time limit.

  CI 38856663744 is running to name the tests.
- R3-CONCEPT-RETRIEVAL B6 part B MERGED 2026-10-16 (`8e5f8e3b`; Sonnet ACCEPT, Gemini READY; 904 merge tests).
  - (d) stays off (decision 403). Shortfall on fit: plain (d) recall 0.114 at <=1 false concept; A2 sibling contrast refused `weak_separation`. The experiment code is on `r3-concept-d-exp-20261016`, kept as evidence and not merged.
  - Warm pool: H200 budget 24 GiB RAM, 6 CPU, 12 GiB VRAM (399); idle LRU eviction; the stopper keeps member and lease on a failed close.
  - A committed warm pool needs an approving decision and explicit budgets.
  - Open: the L40S profile (400) belongs to the Vast kit; bf16 measurement for the reranker and restorer (401).
  - P3 residuals for a follow-up task:
    - R1, one admission lock held across a slow load (latency; settle before a service uses the pool);
    - R2/R3, untested settling-wait and LRU stamp;
    - R4, the constructor skips the member-cap check;
    - R5, the guard scans `*.yaml` only;
    - R6, eviction of an idle member while an in-flight stop would suffice.
- R3-ALWAYS-IMAGE B3b-1 MERGED 2026-10-16 (`5344359c`; fix 2 `e9b9fa4b`).
  - Reviews: two Sonnet rounds, plus Gemini READY in round 2. PM check: route-stamp tests 11/11.
  - Merge tests: 764 passed. The 11 failures came from the PM shell's `ANTHROPIC_BASE_URL`: rerun without it, 98/98 passed.
  - The user mask now goes end to end:
    - one stored-request digest builder;
    - the mask-ordered route chain at every stamp and binding;
    - grey masks (395) and non-identity EXIF masks refused;
    - dilation clipped to the mask (402);
    - a soft guide is never `passed` (397).
  - **PM decision pending user review:** on an editor-placed profile whose first route is mask-free, a masked ADD refuses with G34 (fail-closed). This is revisited in B3b-2.
  - The Gemini supplementary review of B2 (`aacbb0c6`) found:
    - F1 P2: `_finalize_incident` drops an intact candidate 1 when candidate 0 is missing or corrupt (`generation_pipeline.py:4417`);
    - F2/F3 P3.

    These go into B3b-2. The docs for B3b-1 come with B6.
- R3-ALWAYS-IMAGE B3b-2 MERGED (`f3fb2f25`, P3 round `1f597675`). Gemini READY, Sonnet ACCEPT (P3 only); P3 round PM delta check, tests passed (509 + 1197 neighbours), 6/6 mutants killed.
  - E5/E7/E8 best-effort edits behind `correction.best_effort_edit` with gate G39, labelled `unverified` and never `passed`. Production-eligible routes only (404); no best-effort with references; editor failure ends `failed`.
  - A best-effort record refuses any non-best-effort delivery transition.
  - A plan-less edit keeps pose and layout when the request forbids changing them (409).
  - E7 no-route refusals are named.
  - Remaining: B4 (region re-plan) and B6 (docs).
- R3-ALWAYS-IMAGE B4 split by PM decision: a re-plan has no authorization to run on (authorizations are immutable per job and route), and a dropped edit cannot run inside the authorized plan.
  - **B4a MERGED** (`0e2aa68e`). Reviews: Sonnet ACCEPT; Gemini RETURN (P1 automatic accept, P2 denylist), fixed in one round, then delta READY. 528 tests passed.
    - Out-of-region edits are dropped through `dropped_edit_ids`, so a dropped instruction never reaches the editor and the job is never `passed`.
    - The named refusal `out_of_region_unsupported` uses an allowlist (EXISTING, HOST_SUBREGION).
    - A `region_drop` timed stage records the extra SAM run.
    - Residuals: a job with a drop still tries later routes (B4b input). Unfrozen-mode G20 global pass is unchanged (pre-existing policy).
  - B4b next: re-plan at the mint with `region_replan_max_attempts` (378), with its own Step 0 and pre-mortem.
- R3-MERGED-VLM (decisions 406, 407):
  - **M1 MERGED** (`517fe26a`).
  - **M2 MERGED** (`6f3ccba3`). Sonnet ACCEPT, Gemini READY, 688 tests passed. Merged verdicts gate edit and generation references: a reference survives only with one bound concept, no rule exclusion and verdict `wanted`. Drops are evidence bound into the digest. The `merged_vlm_unavailable` cap applies.
  - **M3 Step 0 running** (`sonnet-merged-vlm-m3`): plan and prompt wiring behind `merged_vlm.mode`. Then M4 (escalation) and M5 (GPU round, decision 408).
- R3-CI-FIX9 MERGED (`6bf874de`): CI 38884831356 runs on the pushed head. R3-POOL-CAP MERGED (`dd41004b`).
- R3-CONCEPT-SRC-FIX IN PROGRESS (`sonnet-concept-src-fix`; Gemini `concept-src-g` RETURN on `8e5f8e3b`).
  - Reproduced: F1 class, F2, F3 (36 spaced forms), F4 (synthetic only) and F5. F6 is not reproduced.
  - **PM decisions pending user review** (board `q-405`):
    - every unmarked Vietnamese negator skeleton stays a cue in marked prompts (+13/1142 tune plans and +4/70 requirement prompts lose a clause; check-level recall is unchanged);
    - `hong` and `deo` are never cleared by the restorer;
    - marked slang, removal and replacement markers also exclude plain windows, because (d) is off (403);
    - unmarked `tranh` in a marked prompt stays a non-cue (residual).
- R3-NEGATION-VLM-SPIKE DONE, uncommitted (`sonnet-negation-vlm-spike`; decision 406): 6 of 6 billed Haiku 5.5 calls (0 failed, 0.013093 USD) on a 92-case multilingual set; false `wanted` on excluded concepts 0/66, false `excluded` 0/127, 8 of 9 gold-`unclear` answered `unclear`, spare-call repeat 44/44 identical. Self-labelled easy set, so not an R-261 pass; the local Qwen route is unmeasured. Report: [R3_NEGATION_VLM_SPIKE_TASK](R3_NEGATION_VLM_SPIKE_TASK.md).
- R3-RESIDUAL-P3 in review (Gemini plus Sonnet, `7b7a5656`). **PM decision pending user review:** the new required pool key `load_wait_seconds` is 300.0.
- CI 38856663744 RED: four Ubuntu single failures, and Windows collected 0 items. Shard 4 did not hang. The fix is R3-CI-FIX8 (`sonnet-ci-fix8`).
- R3-NAME-IDENTITY Gemini supplementary review READY. One P3, F-01: `」` is missing from `_CLAUSE_CLOSERS` (`generation_keyword_gate.py:552`). It fails closed and over-refuses `「Landmark 81」`. It joins the follow-up task.
- R3-GATE-SPACED-VI (P1, running): the Gemini supplementary review found that letter-spaced Vietnamese negation (`k h ô n g có mũ`, `c h ư a`, `đ ừ n g`, `k o`) is admitted.
  - The PM reproduced it on `950e9540`.
  - Root cause: the spaced-letter scan knows only the English cue tables. The NOFAMILY handoff raised this as an open question and the PM did not turn it into a task.
  - The fix covers the whole class and derives the spaced table from all the cue tables.
  - Fix 1 `9166546e`: split cues of any piece length. Review 2 came back RETURN from Sonnet (D1 P2, Unicode dash separators) and from Gemini (F1-F5: dashes, slash, spaced apostrophe, clitic `you're move`, middle dot).
  - MERGED 2026-10-16 (`bfd222de`) after fix 2 `a7f30b1d`: one NFKC joinable-gap class and English-cue clitic runs.
    - PM probe: 25/25 split cues refused, 10/10 ordinary prompts admitted.
    - 2294 gate merge tests passed.
    - Experiment prompts: 0 new refusals (70 items, 90 lines; `scripts/gate_overrefusal_measure.py`).
  - **PM decisions pending user review:**
    - accepted over-refusals in `docs/`: 9,110 to 9,115 sentences (e.g. `s in`, `N or`, backtick-`n` + `on`);
    - a comma between pieces stays admitted (a clause boundary; P3);
    - the participles `re`+`moving/moved` and `s`+`kipping` are excluded from clitic runs (P3), so `you're moving the car` is admitted.
- Always deliver the image (375-378, 382, 384): R3-ALWAYS-IMAGE Step 0 approved (`a18e75f9`); B3a accepted (`48ce0ee6`); B5 fix round 1 under delta review (`3451815e`); B1/B2 come next on the merged head. Decided in 384: an optional user `mask` part, failed-with-candidate jobs delivered as `unverified`, and the label-ranked deliverable for generate-then-correct.
  - B2 is MERGED.
  - B3b is split into two sessions:
    - B3b-1 is running: the user mask part end to end, hard-mask routes first, and `best_effort_edit.enabled`;
    - B3b-2 comes later: E5, E7 and E8.
  - PM decisions, pending user review:
    - a grey or anti-aliased mask is refused by name (strict binary PNG, no threshold);
    - a mask-free best-effort edit runs even with `allow_global_edit=false` (378), and its result is never `passed`;
    - a planned support is clipped to the user mask; if nothing is left, the source is returned `not_edited`;
    - forks and placement children of a masked job are refused.


- Claude budgets (2026-10-13; HAIKU-ESCALATION and HAIKU-USD-BUDGET merged): one shared `max_output_tokens` 8192 on the 8 GB profiles; `MAX_PLANNER_ATTEMPTS` 3 to 4; a planner deadline after a recorded attempt reports that attempt's reason; a month without a credit row refuses escalation (from 2026-11-01 until the user gives the November credit); per-host USD credit 8 GB = 100, H200 = 0 until split; evaluation-purpose calls are not priced.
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
- PRES-REPORT (provisional per decision 273, final after live runs): metric = N066 rank 1 (alignment-normalised tiled residual, CPU) approved by the user as a report-only draft (354); calibration rows only from real user-labelled editor outputs (synthetic perturbations are sensitivity tests only); `gate` needs a hash-bound manifest meeting a one-sided 95 % Clopper-Pearson miss-rate bound <= 0.05 (198a style); profiles stay `off`/`report`; a global edit reports `not_applicable`.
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
