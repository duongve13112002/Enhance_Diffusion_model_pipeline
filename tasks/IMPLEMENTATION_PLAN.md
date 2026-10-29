# Implementation Roadmap and Planning Contract

Live plan (updated 2026-10-29). The approved Sprint 1-6 specifications, the R1 and R2 plans are archived verbatim in [archive/IMPLEMENTATION_PLAN_THROUGH_R2.md](archive/IMPLEMENTATION_PLAN_THROUGH_R2.md); the plan as it stood on 2026-10-09 (open-items table, delivery order) is in [archive/IMPLEMENTATION_PLAN-to-20261023.md](archive/IMPLEMENTATION_PLAN-to-20261023.md). Per-task plans live in the task files under `tasks/`. Status: [STATUS.md](STATUS.md); decisions: [DECISIONS_INDEX.md](DECISIONS_INDEX.md); requirements: [REQUIREMENTS.md](REQUIREMENTS.md). Rules for this file: CLAUDE.md section 3.

## Delivered (summary)

- **Sprints 1-6, R1, R2:** foundation, Qwen vision audit, SAM 3, dual editors, trusted ledger, knowledge and retrieval, production reachability, FLUX.2 Klein and Qwen-Image-2.1 routes, independent services, CI hardening (R2 closed 2026-10-08).
- **R3 merged:** the 2026-10-09 line (bounded drift, prompt compiler, auto-retrieval, orchestration, DINO, precision), always-image (375-378), merged VLM (406-408), concept retrieval and route A (359-362, 435-446), service resources and scaling S1-S6 (364-373, 416-419), config cleanup (315, 457, 462), generation output size (467-470), reference verification (477), Gemini VLM provider (454-456, 479), object-fit option (474), residual P3s (476), quality fixes batch B (475).

## Main flow (decisions 488, 475; user: "nhớ đừng quên nữa"). Order is binding; no step is backlog.

| # | Step | Decisions, R-IDs | State and exit |
|---|---|---|---|
| 1 | **Merge** the READY branches into `r3-merge-20261023`: object-fit, residual-p3, quality-fixes, vlmn-r3; this docs commit; the CI race fence fix (high-risk review first) | 437, 488 | Merges done (`5a5c14ba`); docs commit and the fence fix pending; then fast-forward the root |
| 2 | **CI**: push, one batched Actions run, loop to green; repo public only during a run | 259, 270, 277 | Exit: green on the merged head |
| 3 | **One FLUX requalification**, then quality-fixes GPU plan G1-G4 (fix the G4 bar and P3-2 before G4 runs) | 472, 488; R-261 | Exit: reports bound to the final code |
| 4 | **Run 439**: 13 generation jobs one at a time with the PM per-image verdict; Haiku 500 for the generation rerun incl. `reference_verify_primary`. Then, each with its own go and call count: edit rerun, 446 route-A context rerun, pc_r2; also 444 blind labels, 448 requalification reports, 480 Gemini live check (<= 10 calls), 463/464 laptop generate+edit two-call measurement, 485 edit sources (30 FLUX.2 images, user approves each), 474 smart-fit spike | 439, 443-448, 478, 480, 485, 491; R-258, R-261 | 3/13 jobs touched; exit: 13 verdicts and the report |
| 5 | **Features E1-E3** (task file `tasks/R3_FEATURES_E_TASK.md` on branch `r3-features-e1-20261023`), merged E1, E2, E3 in order (all touch `config.py`): E1 request consumers (`input_image`, `user_references`), 352 `reference_as_canvas` (separate labelled arm outside the main T4, 493), 349/346 long side, 351, 357; E2 text check (`min_agreeing_readers`, strict NFC+exact, 347 model-memory mode default off) and 458 OCR readers `gemini`/`claude`; E3 R-261 three-verdict HTML report, 342 likeness, R-259 plan and 401 bf16 plan for the user. Then re-check the 2026-10-09 table in the archive row by row against the code; any unbuilt row becomes a feature batch | 298d, 342-352, 357, 458, 475, 493; R-258, R-259, R-261 | E1 running |
| 6 | **Full-pipeline Vast kit** on `r3-vast-prep` (batches A-D committed, F building): flow profiles with every committed stage on and all local, `run_flow.sh`, warm-pool files (399, 400), VLM through llama.cpp GGUF only (505, 511); experiments of 290 (287a re-plan vs default; 289a VLM vs editor-placed; FLUX references N=1..4, Qwen N=2,4,10; REF-VERIFY on vs off; negation word list vs VLM) and 304/305 per-method speed vs certainty; sets of 490 (120 prompts, 340 set, keyword and cultural cases, 310 count images); three editors (492: FLUX.2 Klein main, Qwen-Image-2.1 and SDXL required extra arms, reported separately); `n` = 1, 480 min, cooldown 10 s (486) | 287a, 289a, 290, 304, 305, 408, 455, 484, 486, 489, 490, 492; R-075, R-218, R-249, R-250, R-253 | Replanned (505, 507, 508): 430 min estimate under the 480 min all-in deadline (commit `3f5e4e9f`, [task](R3_VAST_PREP_TASK.md)); only the go remains |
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
