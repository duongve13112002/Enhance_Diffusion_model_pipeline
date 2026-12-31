# Implementation Roadmap and Planning Contract

## Current delivery order (2026-12-21, decisions 1017–1018 and 1041)

1. [EN/VI reports](archive/closed-20261231/R3_LABELS_1008D.md) (1008 D, R-258, R-261) passed QA and cross-language browser checks. Include in the next CI batch.
2. [Prepare L40S](R3_L40S_READINESS.md) against current profiles, role bindings, rental deadline, assets, runtime evidence and all three R-261 flows. Distinguish offline checks from measurements on rented hardware.
3. Audit project requirements, configuration, model boundaries and old unresolved items. Reconcile earlier schedules with later decisions. Resolve confirmed blockers and report remaining limitations.
4. Run the single L40S gate last, subject to the user's rental and explicit go. Keep the original live study closed. Earlier roadmap entries below are historical where superseded.

**Dec 20 (1040).** [Eligible diffusion dispatch](archive/closed-20261231/R3_DISPATCH_PLAN.md) (R-187, R-188, R-260, R-261). One conditional original-text dispatch, source-bound changes and review evidence. See [release status](STATUS.md). External enhancer integration remains future work (1039).

**Dec 20 (1037–1038).** [Reference editing and CI timing](archive/closed-20261231/R3_REFERENCE_ROOT_CAUSES_1037.md) shipped through CI. Bounded evaluation closed. Dispatch remains the priority gap, especially with supplied images. See the [results and proposed tests](../docs/note/R3-flux-ref-laptop.md#laptop-outcomes-at-ee10dc31-dec-20-2026). Keep laptop models and acceptance requirements unchanged. 1011 and 1019 shipped. EN/VI labels, L40S kit, project audit and user-rented run remain separate. The PM owns deadlines and integration.

Live plan (updated 2026-10-30). The approved Sprint 1-6 specifications, the R1 and R2 plans are archived verbatim in [archive/IMPLEMENTATION_PLAN_THROUGH_R2.md](archive/IMPLEMENTATION_PLAN_THROUGH_R2.md); the plan as it stood on 2026-10-09 (open-items table, delivery order) is in [archive/IMPLEMENTATION_PLAN-to-20261023.md](archive/IMPLEMENTATION_PLAN-to-20261023.md). Per-task plans live in the task files under `tasks/`. Status: [STATUS.md](STATUS.md); decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md); requirements: [REQUIREMENTS.md](REQUIREMENTS.md). Rules for this file: CLAUDE.md section 3.

## Delivered (summary)

- **Sprints 1-6, R1, R2:** foundation, Qwen vision audit, SAM 3, dual editors, trusted ledger, knowledge and retrieval, production reachability, FLUX.2 Klein and Qwen-Image-2.1 routes, independent services, CI hardening (R2 closed 2026-10-08).
- **R3 merged:** the 2026-10-09 line (bounded drift, prompt compiler, auto-retrieval, orchestration, DINO, precision), always-image (375-378), merged VLM (406-408), concept retrieval and route A (359-362, 435-446), service resources and scaling S1-S6 (364-373, 416-419), config cleanup (315, 457, 462), generation output size (467-470), reference verification (477), Gemini VLM provider (454-456, 479), object-fit option (474), residual P3s (476), quality fixes batch B (475).

## Main flow (decisions 488, 475; user: "nhớ đừng quên nữa"). Order is binding; no step is backlog.

| # | Step | Decisions, R-IDs | State and exit |
|---|---|---|---|
| 1 | **Features first** (S09, 298d; rewritten 2026-10-30 after audit AUDIT-1030-REQS): in the batch `22249623`: E1, E2 incl. E2d, T-VLM-EDIT-NEUTRAL. Now: T-LEGACY-GRANTS-DATA (530, under review), T-RETRIEVAL-UNTRUSTED (531, 532: on in every committed profile with retrieval on, incl. Vast overlays). Then E2e, E3, T-GEMINI-EDIT-VLM, C1/C2, the audit gates (refs-0 preflight S25, question options checked against decisions, S23 sweep test). Details below in step 5 (E1-E3) and `tasks/STATUS.md` | 298d, 437, 488, 514-532; R-259, R-261-R-263 | Exit: every approved feature merged |
| 2 | **Planner diagnosis and fix before the requalification** (a planner prompt change makes FLUX evidence stale): per-attempt detail for gen-vn-02 from the 2B (local `planner_only.py`, no paid call) and Haiku (inside the 525 window, at most 2 calls); the prompt fix only from that evidence; also the 2B trusted-ledger rate on the generation set | 525, 531, S25; R-259, R-261 | Exit: named cause per attempt and a fix with tests |
| 3 | **Merge and CI**: one merge test + QA per batch, push, one Actions run, loop to green; repo public only during a run | 259, 270, 277, 437 | Exit: green on the merged head |
| 4 | **One FLUX requalification**, quality-fixes G1-G4 (fix the G4 bar and P3-2 first), then smoke 517: `smoke517-gen3` and `edit-vn-02`, one job at a time with the per-image verdict on disk; success = references > 0 AND a trusted ledger (or a named, measured planner cause), reported separately | 472, 488, 517, 525, 527; R-261 | Exit: reports bound to the final code, two verdicts |
| 5a | **Run 439**: 13 generation jobs one at a time with the PM per-image verdict; Haiku 500 for the generation rerun incl. `reference_verify_primary`. Then, each with its own go and call count: edit rerun, 446 route-A context rerun, pc_r2; also 444 blind labels, 448 requalification reports, 480 Gemini live check (<= 10 calls), 463/464 laptop generate+edit two-call measurement, 485 edit sources (30 FLUX.2 images, user approves each), 474 smart-fit spike | 439, 443-448, 478, 480, 485, 491; R-258, R-261 | 3/13 jobs touched; exit: 13 verdicts and the report |
| 5 | **Features E1-E3 detail (built in step 1, before 5a)** (task file `tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md` on branch `r3-features-e1-20261023`), merged E1, E2, E3 in order (all touch `config.py`): E1 request consumers (`input_image`, `user_references`), 352 `reference_as_canvas` (separate labelled arm outside the main T4, 493), 349/346 long side, 351, 357; E2 text check (`min_agreeing_readers`, strict NFC+exact, 347 model-memory mode default off) and 458 OCR readers `gemini`/`claude`; E3 R-261 three-verdict HTML report, 342 likeness, R-259 plan and 401 bf16 plan for the user. Then re-check the 2026-10-09 table in the archive row by row against the code; any unbuilt row becomes a feature batch | 298d, 342-352, 357, 458, 475, 493; R-258, R-259, R-261 | E1, E2 (incl. E2d) merged; E2e and E3 open |
| 6 | **Full-pipeline Vast kit** on `r3-vast-prep` (batches A-D committed, F building): flow profiles with every committed stage on and all local, `run_flow.sh`, warm-pool files (399, 400), VLM through llama.cpp GGUF only (505, 511); experiments of 290 (287a re-plan vs default; 289a VLM vs editor-placed; FLUX references N=1..4, Qwen N=2,4,10; REF-VERIFY on vs off; negation word list vs VLM) and 304/305 per-method speed vs certainty; sets of 490 (120 prompts, 340 set, keyword and cultural cases, 310 count images); three editors (492: FLUX.2 Klein main, Qwen-Image-2.1 and SDXL required extra arms, reported separately); `n` = 1, 480 min, cooldown 10 s (486) | 287a, 289a, 290, 304, 305, 408, 455, 484, 486, 489, 490, 492; R-075, R-218, R-249, R-250, R-253 | Replanned (505, 507, 508): 430 min estimate under the 480 min all-in deadline (commit `3f5e4e9f`, [task](archive/closed-20261231/R3_VAST_PREP_TASK.md)); only the go remains |
| 7 | **The user's go** for the rental; no Vast spend before it | 417, 365 | PM asks in plain chat when steps 1-6 are done |
| 8 | **L40S rental = the R-261 gate** (508): one rental of at most 480 min all-in, three flows (generation, edit, generate+edit), at least 30 jobs each, T1-T9 against 30/30/40 s with unchanged thresholds; GGUF for every verified GGUF, labelled safetensors exceptions (511); `trust_all` count verifier with `same_model` label, agreement reported separately (below 85%: verifier of a different model) | 459-461, 483, 489, 505, 508, 511; R-261 | Exit: report, shortfalls proven in writing with measurements, never relaxed |
| 9 | **H200**: no gate round and no kit (505, 508 replace 430); the H200 profile stays a deployment profile, qualified only if the user asks later | 430, 505, 508; R-261 | Not scheduled |

## Other open plan items

| Item | R-IDs | Note |
|---|---|---|
| R3-PRES-REPORT | R-059, R-060 | Preservation `off`/`report`/`gate`; gate only after calibration (273) |
| A4/A5 calibration | R-057 | Threshold calibration and `on_vlm_mismatch` versus `always`, on the GPU round data |
| R3-H200-PROFILE live part | R-030, R-111, R-132, R-134, R-167, R-169 | Not a gate (508); step 9 |
| Old branches `r3-a2-digest-v2`, `r3-concept-d-exp`, `r3-gpu-quality` | | After run 439: copy the needed evidence into `tasks/`, tag, delete |
