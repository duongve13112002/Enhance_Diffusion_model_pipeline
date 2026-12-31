# R3-FABLE-REVIEW part (a): image-pipeline proposals P1-P20 against R-261

Role `fable-review` (Claude Fable 5.1, effort high, read-only). 2026-10-15. HEAD `b3d6fb7d`. Reviewed: `docs/note/R3-requirement-experiment-assessment.md` (P1-P20, phases A/B/C), `R3-experiment-gap-audit.md` (H1-H6), `R3-pipeline-survey.md`, `R3-branch-audit.md` §5, decisions 340-350, R-258..R-262, the experiment set (`data/requirement_experiment/`, 13 + 26 generation, 14 + 17 edit cases, 16 `infor.txt`), and every claim below against `src/` and `configs/` at HEAD. No code, config, git, test, GPU or paid call was used; no `.secrets/` access. Labels: `verified` = read in source/config/evidence at the cited line; `hypothesis` = reasoned, not measured.

## Step 0

**Unknowns and failure modes**

- U1. Trust rate of the local Qwen3.5-2B planner on the 70 prompts is unmeasured; GPU round 3 shows 0 trusted ledgers (12 of 13 jobs `ledger_untrusted`, one `planner_identity_missing`). Every retrieval, enhancement, correction and count proposal is downstream of a trusted ledger.
- U2. Haiku budget authority: decision 341 / R-258 say 40 per day, 200 total; the committed profile caps 15 per day per host, 25 per key, with no set-total counter.
- U3. No H200 profile runs the full flow (correction, retrieval, enhancement, escalation all off; SDXL the only editor), so T8 cannot be measured as configured.
- U4. No reader/OCR, leak detector, clarification path or request-level size/aspect/image/user-reference field exists in `src/image_correction` (grep, 299 modules).
- U5. 8 GB full-flow latency with model swapping (FLUX Q4 and Qwen3.5-2B cannot co-reside) is unmeasured; p50 65 s was measured with retrieval skipped and enhancement off.

**Ranked questions (proposed answers in section 9)**: Q1 Haiku cap authority; Q2 planner route when the 2B trust rate stays low; Q3 H200 full-flow profile and editor; Q4 count qualification set; Q5 messy-input pairing for T6.

**Plan and finish line**: (1) flow and false-pass entry points; (2) T1-T9 per proposal; (3) hardware fit; (4) verification per requirement kind; (5) operations; (6) risks, phase order, what to measure first; (7) findings F-01..F-24 with evidence; (8) action list; (9) user questions. Finish: every finding has file:line, note section or case ID and a `verified`/`hypothesis` label; the action list orders Phase A0 (measure) before A; at most 5 user questions.

## 1. Flow and data flow (as built, with the proposals overlaid)

Generation job (`docs/generation-pipeline.md:5-12`, `generation_pipeline.py`): `accepted → planning → retrieving → enhancing → generating → verifying → [correcting] → terminal`. Edit job (`edit_e2e_service.py`): source + prompt → planner → audit plan → editor route → technical + visual verification → stored disposition.

| Step | Component | Evidence bound | Where a false pass can enter | Proposal |
|---|---|---|---|---|
| Admission | `GenerationJobRequest` (`generation_jobs_api.py:49-58`): prompt, enhanced_prompt, n, generator_id, seed, allow_cloud | request digest | none | P9, P10 need new fields (F-13) |
| Planning | Qwen3.5-2B `REQUIREMENT_LEDGER_V13`, Haiku escalation (`generation-pipeline.md:91-101`) | ledger digest, `planner_attribution` | untrusted ledger → `ledger_untrusted` cap, retrieval skipped (`generation_pipeline.py:2397-2405`) → never a pass (good), but every keyword feature is dead (F-01) | P6 |
| Keyword gate | `generation_keyword_gate.py` rules 1-4 (`:1-60`); digits never waivable (`:1244`) | ledger offsets | over-refusal, no false pass | P3 |
| Retrieval | FTS5 `unicode61` (`reference_retrieval.py:265-268`) + dense; REF-VERIFY by the same VLM (`generation_reference_verification.py:10-19`) | bundle digest, verdict record | wrong reference kept by the 2B verifier (F-09) | P14, P16 |
| No-record path | `_NO_REFERENCE_REASONS` carry no cap (`auto_reference_evidence.py:100-102`) | none | **pass on VLM memory** (F-16) | P4 (approved, 347) |
| Enhancement | 2 VLM calls, static budget (`generation-pipeline.md:58-64`) | prompt digest | enhanced prompt may drop a requirement; `ledger_check: additive` (:1993-2001) guards | P6 |
| Generation | FLUX.2 Klein 4B GGUF, 1024x1024, 4 steps (`r3-gen-8gb-correction.example.yaml:711`, `dev.yaml:784`) | candidate sha | none | – |
| Verification | V06 visual verifier (`visual_verifier.py:209-296`), technical verifier (`technical_verifier.py:233`), count route `qualify_only` (:2043-2053) | verdict bound to job, candidate, ledger, prompt, references (`generation_pipeline.py:788-817`) | **judge error** (survey: ~0.30 Spearman); count never attests (F-10); text not read (F-03) | P8, P15, P17, P19 |
| Correction | `after_generation`, FLUX edit route, `preservation_mode: semantic`, 2 rounds (:1773-1789) | correction pass must be uncapped (`generation_pipeline.py:842`) | source geometry refused before any edit (F-07) | P1, P5, P7 |
| Terminal | `_terminal_for_verdict` single writer (`:886-903`) | all above | driver writes `deliverable.<ext>` on non-pass (F-04) | P9 |

The binding chain is sound: `completed` needs a full, uncapped, digest-bound verdict. The false-pass surface is therefore (a) a wrong SATISFIED from the VLM judge, (b) the no-record memory path, (c) unverifiable text or count checks that the verifier does not mark unverifiable. (a) is a model-quality problem that no proposal removes; it is bounded only by T3 measurement (F-14). (b) is closed by P4. (c) is closed by P8/P17 only if "not read" is a distinct, non-passing status (decision 348 allows "text not checked" to pass on other requirements: that is a policy choice, recorded, not a defect).

## 2. Targets T1-T9

| Target | Moves it | Expected effect | Missing / at-risk cases |
|---|---|---|---|
| T1 intent (H200 ≥90, 8 GB ≥70) | P1, P2, P5, P6, P7, P14, P15, P16 | none until the planner is trusted (F-01); then retrieval unblocks every `infor.txt` keyword case | All 28 edit rows blocked by geometry today (F-07). Count cases cannot pass (F-10). V.c pose/relation cases need R-259 permissions (F-06). H200 has no full-flow profile (F-02) |
| T2 ≤1 false pass + reasons | P4, P9, P19 | P4 closes memory passes; P19 gives the binomial bound | The judge itself; 70 cases at 1 allowed false pass needs a false-pass rate below ~1.4%, far below the measured verifier quality (survey §8). Measure before promising (F-14) |
| T3 judge agreement ≥85 | P13, P19 | reportable | No pre-registered rubric, rater set or tie rule; P19 computes statistics on data that does not yet exist (F-14) |
| T4 quality/preservation ≥80 | P1, P7, P15 | pad-canvas unblocks preservation scoring | Pad/crop transform vs `require_same_size` and canvas-bound metric (F-17); `semantic` preservation is a VLM judgement, not pixel evidence |
| T5 cultural accuracy ≥80 | P2, P4, P5, P14, P15, P16 | the 16 records plus prose descriptions ground planner, verifier and editor | `ReferenceConcept` has no description field (`references.py:165-171`); P2 must land prose text in the index and in prompts (F-08); disambiguation (camo tee vs field uniform, phở variants) lives only in prose |
| T6 messy drop ≤10 pts | P14, P6 | diacritic-less queries retrieve | No paired clean/messy cases are defined (F-15); the keyword gate matches accented syllables exactly (`generation_keyword_gate.py:59-60`) |
| T7 zero leaks | P8, P17, P18 | source-vs-output text diff is the right R-262 design | No detector exists (U4); reader accuracy on Vietnamese unmeasured; printed-on-object vs overlay classification needed for V.b.1 (F-18) |
| T8 H200 ≤1 min, 8 GB reported | P13 | reportable | H200 profile cannot run the flow (F-02); 8 GB swap cost unmeasured, estimate 4-8 min (F-19) |
| T9 fully automatic | P9 | clarification only when `ambiguities[]` non-empty | 2B planner may over-ask; clarification must be a labelled non-pass terminal, never a wait (F-12); manual selection and `placement_approval: review_required` (:2011-2023) must be off in the experiment profile |

## 3. Model and hardware fit

- **8 GB generation**: FLUX.2 Klein 4B Q4_K_M transformer + Qwen3-4B Q5_K_M text encoder, `weellm_vram_budget_gb 6.0`, 4 steps (`dev.yaml:742-798`), measured `seconds_per_call 57.9` (`tasks/archive/closed-20261231/R3_GPU_ROUND3_TASK.md:48`). Qwen3.5-2B UD-Q2_K_XL + mmproj F16 (`dev.yaml:36-50`). Both cannot be resident together under 8 GB; the profile unloads when idle with zero grace (`generation-pipeline.md:55`). `verified`.
- **8 GB edit**: `source_max_pixels 1572864`, multiple 16 (`:779-782`). `be_trai.webp` 1300x1300 = 1.69 MP exceeds the pixel bound even after padding; `co_gai_ao_dai.jpg` 550x825 and `4_thieu_nien.jpg` 936x623 fail the multiple (`correction_pipeline.py:864-871`). Decision 347 allows refusal only when hardware truly cannot run it; a 1312x1312 FLUX edit on 8 GB is unmeasured. `verified` for the bounds, `hypothesis` for fit.
- **H200**: generator 1024x1024, editors ordered `[sdxl-images-edit]` (`linux-h200.yaml:1161`), correction/retrieval/enhancement off (:1296, :1485, :1509). Decision 283-285 latency (40 s p95 warm) covers generation only. FLUX.2 edit variant for H200 is designed in N072/N073 but not profiled. `verified`.
- **Size rules** (346, 347, 349): P1 pad canvas plus a reference long-side limit (default None, shrink only) are consistent with `SourceGeometryBounds` and `max_total_reference_pixels` (`flux2_editor.py:293-294, 582-587`). `Vinh_ha_long/2-4096x2430.jpg` and `Hon_trong_mai` 3000x2001 exceed any sane reference budget; with the limit at None they are refused, so the experiment profile must set a value (for example 1536) or those two records never contribute. `verified`.
- **VLM reader**: Qwen3.5-2B at Q2_K_XL as the default text reader (347) is the weakest link for Vietnamese diacritics; Surya and PaddleOCR-VL are CPU-runnable for measurement. `hypothesis`.

## 4. Verification design per requirement kind

| Kind | Today | With proposals | Unverifiable but passable? |
|---|---|---|---|
| Cultural identity, record exists | REF-VERIFY keeps references; verifier compares candidate to references | P15 crop-level yes/no per person with the matching reference; P2 prose in prompts | No: a missing reference caps `references_not_verified` |
| Cultural identity, no record | passes on memory (`auto_reference_evidence.py:100-102`) | P4 caps `completed_unverified` | **Yes today** (F-16); closed by P4 |
| Multi-person binding (III.b, V.c) | ledger binding items; one whole-image VLM pass | P15 per-person mask + crop check; SAM 3 via Transformers | Partially: the whole-image judge can mis-assign; crops reduce it. Needs a binding test on `4_thieu_nien` (four distinct persons) |
| Count | `qualify_only`, `enforcement: qualified_route`, min 60 cases, ≤1 false (:2043-2053) | nothing in P1-P20 builds the 60-image set | No pass possible until qualified (F-10) |
| Text lenient/strict | none; quoted text = identity item (`requirement_planner.py:1539-1541`) | P8/P17 readers, `min_agreeing_readers` default 2 | With text check off, passes on other requirements by decision 348 (policy, labelled) |
| Preservation incl. source marks (R-262) | `semantic` mode VLM judgement; technical verifier on canvas | P1 pad, P8 source-vs-output text diff | Printed label vs overlay logo not separable by a reader alone (F-18) |
| Reference leaks (T7) | `STANDARD_PROHIBITED_TRANSFERS` declarative only (`references.py:271-288`) | P8 curated subject box, P17 tile DINO vs references | Today: yes, nothing checks; after P17: unreadable = unverified (correct) |
| Negation | ledger NEGATIVE spans + gate cues (`generation-pipeline.md:125`) | unchanged | kana/Hangul negation ledger-only (residual R-F2) |

## 5. Observability, errors, retries, cost, quality evaluation

- **Observability**: `timing_document` with stage seconds and `driver_wall_seconds` (`run_generation_e2e.py:627-643`), `planner_attribution` classes, `lineage["timing"]` for enhancement. Missing: model-load vs compute split per stage, swap count, reader outcomes, Haiku calls per case in the HTML page. P13 should add these (F-20).
- **Errors/retries**: fail-closed terminals are complete (`generation-pipeline.md:14-26`); correction rounds capped at 2; REF-VERIFY failure drops all references and caps (`generation_reference_verification.py:14-17`). Watermark removal single attempt (R-260) needs a per-kind round cap (P7). `verified`.
- **Cost**: committed `max_calls_per_day 15`, per key 25, per job 3, USD credit 100 for 2026-10 (`r3-gen-8gb-correction.example.yaml:2407-2444`; `generation-pipeline.md:96`). No per-set total counter for the 200 cap; no "no hint-feeding" guard beyond the planner contract. 70 cases × up to 3 calls exceed 15 per day: the set needs 5+ days or ends many jobs `escalation_budget_exhausted` (F-11). `verified`.
- **Quality evaluation**: HTML report with automatic, PM/agent and user verdicts (P13) and agreement statistics (P19). N082 pre-registers the preservation metric only; no pre-registered pass rubric for intent or cultural accuracy exists (F-14).

## 6. Bottlenecks, risks, redundancy, missing controls, phase order

**Critical path**: planner trust (F-01) → retrieval/enhancement/correction → verifier quality (F-14). Everything else is secondary until the first two are measured.

**Redundant or premature**: the optional two-model memory mode (347) and the EmbeddingGemma vs Qwen3-Embedding comparison (346) cannot be discriminated on a 16-record base; defer until the KB holds hundreds of records (F-21). P16 (retrieve on failure) duplicates P5 + correction references; keep as a trial only after P5 is measured. P20 is correctly Phase C.

**Missing controls**: request contract fields (F-13); set-level Haiku counter (F-11); count qualification (F-10); H200 full-flow profile (F-02); canvas transform binding (F-17); clarification terminal (F-12); reference long-side value in the experiment profile (section 3); messy pairs (F-15).

**Phase order (recommended)**: A0 measure (section 8, items 1-4, under 2 GPU-hours) → A (P6 profile with request contract, P1, P2, P3, P4, P13, P14, P19, labelled deliverable from P9) → B (P5, P7, P8+P17, P9 clarification, P10, P15, P18, count qualification, H200 profile) → C (P11, P12, P16, P20). P5 is cheap and could stay in A, but it only pays once the planner is trusted.

## 7. Findings

| ID | Sev | Finding | Evidence | Root cause | Fix | Prio | Label |
|---|---|---|---|---|---|---|---|
| F-01 | P0 | The 2B planner produced no trusted ledger in GPU round 3; retrieval was skipped on every job, correction ended `planning_requires_review`. P2-P5, P14-P16 have no effect until this is fixed | `tasks/STATUS.md` GPU round 3 arms B/C; `tasks/archive/closed-20261231/R3_GPU_ROUND3_TASK.md:133`; `generation_pipeline.py:2397-2405` | Q2_K_XL 2B model vs `REQUIREMENT_LEDGER_V13` contract; escalation not configured in that arm | Measure trust rate on all 70 prompts planner-only; then either prompt/contract repair for the 2B model or profile-routed Haiku planner for the set (Q2) | 1 | verified |
| F-02 | P1 | H200 profile cannot run the full flow: correction, retrieval, enhancement, escalation off; SDXL only editor; T8 gate unmeasurable | `linux-h200.yaml:1161, 1215, 1296, 1485, 1509, 1654` | profile never extended after R3 features | Add an H200 experiment profile (FLUX.2 Klein gen + edit route, retrieval, enhancement, after-generation correction); qualify before the set run | 2 | verified |
| F-03 | P1 | No reader, OCR or leak detector exists; T7 and R-262 are unimplemented | grep `ocr|surya|paddle|watermark` over `src/image_correction`: hits only in `gemini_generator.py`, `generation_registry.py`, `references.py` | feature gap | P8/P17 as specified, with reader runs on source and output, diff = new text, lenient normalisation per 347, `min_agreeing_readers` | 3 | verified |
| F-04 | P2 | Driver writes `deliverable.<ext>` for the selected candidate on non-pass with no label | `run_generation_e2e.py:844-849` | best-effort output pre-dates R-260 | P9: `best_effort.<ext>` + sidecar reasons; `deliverable` only on `completed` | 5 | verified |
| F-05 | P1 | Edit path sends no enhanced prompt, no explicit references, correction references off | `edit_e2e_service.py:300-313`; profile `:2315-2322` | H2 | P5 plus enhancement on the edit path; request-scoped user references with the 349 cap | 4 | verified |
| F-06 | P1 | R-259 change kinds: ATTRIBUTE/ADD/REMOVE/REPLACE unflagged; pose/layout/global need policy flags that the generation correction block sets false | `audit_plan.py:764-805`; profile `:1773-1789` vs `:2011-2023` | permission model predates R-259 | P7 enum bound to verbatim prompt excerpts, profile ceiling; the two permission blocks must agree in the experiment profile | 4 | verified |
| F-07 | P1 | All three edit sources are refused by geometry (multiple of 16; `be_trai` 1.69 MP > 1.57 MP) | `correction_pipeline.py:864-871, 894-906`; PIL sizes 550x825, 1300x1300, 936x623 | H1 | P1 pad canvas; measure a 1312x1312 FLUX edit on 8 GB and set `source_max_pixels` to measured capacity (347) or shrink with label (346) | 2 | verified |
| F-08 | P1 | KB import refuses the set's images (licence regex) and has no field for `infor.txt` prose; `ReferenceConcept` has no description | `knowledge_curator_import.py:103, 118-124`; `references.py:165-171`; branch audit §5 | H4; collector exporter is a template | P2 with an R&D rights class (346), a `description` field indexed in FTS5/dense and injected into planner, enhancer and verifier prompts | 3 | verified |
| F-09 | P1 | FTS5 `unicode61` folds Vietnamese incorrectly; with the gate matching accented syllables exactly, retrieval and gate disagree | `reference_retrieval.py:265-268`; survey probe; `generation_keyword_gate.py:59-60` | tokenizer choice | P14 (fold both sides, `remove_diacritics 2` or trigram) plus a 16-keyword regression set with typo variants; rely on REF-VERIFY and dense rerank for precision | 3 | verified |
| F-10 | P1 | Count cases cannot pass: `qualify_only`, `qualified_route`, 60-case report with ≤1 false required, `set_sha256` zero | profile `:2043-2053`; STATUS "count_verified needs bound passing report" | qualification never run | Build a 60-image labelled count set (about 1 GPU-hour of generations + user labels) or route `claude` count verification (316) within budget | 4 | verified |
| F-11 | P2 | Haiku caps: 15/day per host, 25/key, no 200-total counter; R-258 says 40/day, 200 total | profile `:2407-2444`; `generation-pipeline.md:96` | decision 341 not applied to config | Q1; add `max_calls_per_set` in the e2e driver summary and refuse past it | 5 | verified |
| F-12 | P2 | No clarification path; R-260 requires one only when truly ambiguous, T9 requires no waiting | grep `clarif` 0 hits; `edit_e2e_service.py:14-17` pause never waited | feature gap | P9: `needs_clarification` terminal with best-effort output and the question text; counted as non-pass with reason; never blocks | 6 | verified |
| F-13 | P2 | Request contract lacks size, aspect, input image, user references, text-check mode | `generation_jobs_api.py:49-58` | contract predates R-260 | Version `generation-jobs/2`; durable inputs and resume bindings must include the new fields; do this first in Phase A because every digest binds the request | 2 | verified |
| F-14 | P2 | T2/T3 cannot be claimed: no pre-registered intent rubric, rater set or tie rule; verifier quality ~0.30 Spearman; 1 false pass in 70 needs a false-pass rate under 1.4% | survey §8; N082 covers preservation only | evaluation design gap | Pre-register rubric and raters before any run; measure judge-human agreement on the 13 images already generated (0 GPU) | 1 | verified for the gap, hypothesis for the rate |
| F-15 | P2 | T6 has no paired clean/messy cases | `note.txt`, `extra_cases.txt` (IV has languages, no declared pairs) | set design | Q5: derive messy variants (no diacritics, typos, mixed language) from the 39 generation prompts and pre-register the pairs | 6 | verified |
| F-16 | P2 | No-record identity keyword passes on VLM memory | `auto_reference_evidence.py:100-102`; `docs/retrieval.md:26` | H3 | P4 (approved 347); the cap trigger must be deterministic from the ledger kind, not a second VLM classification | 3 | verified |
| F-17 | P2 | P1 pad/crop vs `require_same_size: true` and the canvas-bound preservation metric | profile `:2011-2023`; `technical_verifier.py:147` | proposal under-specified | Record pad offsets in evidence; crop before technical verification; `deterministic_composite` masks in original coordinates; hashes bound for padded and cropped bytes | 3 | hypothesis |
| F-18 | P2 | V.b.1: "Bernie Baby Fashion" overlay logo must go, "BERNIE KIDS" printed pocket label must stay (R-262(4)); a reader diff cannot tell them apart | `be_trai.webp` inspection; R-262 rules | detector design | P8 region classification (printed-on-object vs overlay) by the VLM with SAM 3 masks; test on this image before the set | 5 | verified for the image, hypothesis for the detector |
| F-19 | P2 | 8 GB full flow with 4+ model swaps is likely 4-8 min, above the 3/5 min reporting targets | p50 65 s with retrieval skipped (`tasks/archive/closed-20261231/R3_GPU_ROUND3_TASK.md:146`); `unload_when_idle`, grace 0 | VRAM 8 GB, two heavy models | Order VLM stages contiguously (plan, retrieve, verify refs, enhance), then generation, then verify, then correct, then verify; measure swap cost; set an idle grace within budget | 4 | hypothesis |
| F-20 | P3 | Reports lack load-vs-compute split, swap count, reader outcomes, Haiku calls per case | `run_generation_e2e.py:627-643` | reporting | Add to P13 | 7 | verified |
| F-21 | P3 | Two-model memory mode and embedding comparison are undecidable on 16 records | decisions 346, 347; `docs/retrieval.md:30` | premature optimisation | Defer to Phase C after KB growth | 8 | hypothesis |
| F-22 | P2 | Experiment profile keeps `placement_approval: review_required` and manual paths that contradict T9 | profile `:2011-2023` | profile | P6 sets automatic placement under the R-259 ceiling; `needs_review` counts as non-pass | 5 | verified |
| F-23 | P2 | Reference long-side limit default None (349) refuses the two largest KB images | `Vinh_ha_long/2-4096x2430.jpg`, `Hon_trong_mai` 3000x2001; `flux2_editor.py:582-587` | profile value unset | Set a value in the experiment profile; shrink only | 6 | verified |
| F-24 | P3 | Phase A as proposed lacks measurement, the request contract and the H200 profile | assessment §phases | ordering | Section 8 | 1 | hypothesis |

## 8. Prioritised action list

1. **A0 measure, least GPU first**: (a) judge-human agreement on the 13 existing GPU-round images with the pre-registered rubric (0 GPU); (b) reader accuracy of Surya, PaddleOCR-VL and the 2B VLM on the 16 KB images and 3 edit sources (CPU for the first two); (c) planner-only run of all 70 prompts on the 2B model (about 10 min GPU) and a 15-prompt Haiku sample within today's cap; (d) one 1312x1312 FLUX edit and one full cold-swap cycle on 8 GB (about 5 min GPU).
2. Resolve Q1-Q3 (budget, planner route, H200 profile) before the profile P6 is written.
3. Phase A: request contract v2 (F-13), P6 profile (automatic placement, references limit set, permissions agreed), P1 with transform binding (F-17), P2 with description field and R&D rights class, P3, P4, P14 with regression set, P13 + P19 with pre-registered rubric, labelled best-effort output.
4. Phase B: P5 + edit enhancement, P7, P8 + P17 with region classification, P9 clarification terminal, P10, P15, P18, count qualification set, H200 full-flow profile and qualification.
5. Phase C: P11, P12, P16 trial, P20 trial, embedding comparison once the KB is large.

## 9. Open questions for the user (at most 5)

1. **Haiku cap**: the profile caps 15 calls per day on the 8 GB host (25 per key); decision 341 says 40 per day, 200 total. Proposed: 40 per day on the 8 GB host while H200 is idle, per-key cap 40, plus a 200-call set counter.
2. **Planner route**: if the 2B planner's trust rate on the 70 prompts stays below about 70%, may the experiment run with Haiku as the labelled primary planner within budget, or must T1 be reported with the local planner only? Proposed: local first with escalation, both rates reported.
3. **H200 profile**: approve a Phase B item that builds and qualifies an H200 full-flow profile (FLUX.2 Klein generation and edit, retrieval, enhancement, after-generation correction) so T8 can be measured; editor order FLUX.2 then Qwen-Image-2.1 as in STATUS.
4. **Count qualification**: approve generating and labelling a 60-image count set (about 1 GPU-hour plus your labels), or accept that count cases end `completed_unverified` in round 1.
5. **Messy pairs for T6**: approve deriving pre-registered messy variants from the 39 generation prompts, or supply your own pairs.

## 11. Addendum: reference roles and multi-entity logic (PM question, 2026-10-15)

### 11.1 What exists today (verified)

- `ReferenceRole` already has eight roles: `binding_standard`, `identity_reference`, `component_evidence`, `context_reference`, `illustration`, `negative_example`, `verification_only`, `placement_guide` (`references.py:80-88`). Only five reach the editor (`EDITOR_INPUT_ROLES`, `:91-99`); `context_reference`, `negative_example` and `verification_only` are verifier-only. A transfer policy is an explicit allowlist of properties with `STANDARD_PROHIBITED_TRANSFERS` that cannot be removed (`:292-317`), and a record relation `variant_of` exists (`:67`). Nothing stores a subject box, text-mask regions or a variant cluster id on the asset (`ReferenceAsset`, `:251`).
- Object-level multi-pass correction exists: one pass per added entity with its reviewed reference closure (`reference_multipass.py:23-45`), profile `correction.references.multipass.max_passes: 2` (`r3-gen-8gb-correction.example.yaml:2334-2336`). It is a correction facility; generation has no multi-pass.
- Caps: FLUX.2 Klein 4 (`config.py:332`); Qwen-Image-2.1 route accepts 10 (`dev.yaml:1007`) but the qualified editor limit is 2 (`dev.yaml:963`, N052); the 8 GB FLUX edit route has `reference_hard_limit: 0` (`dev.yaml:804`), so reference editing on the laptop is unqualified today.
- Prompt binding: N058 §"Recommended prompt-composition design" (`N058:128-160`) proposes one deterministic compiler per editor: source = image 1, references 2..N in mention order, index + category noun + fit text, no appearance restatement, no index for unsent references, roles `object | identity | landmark | style`. Not implemented; the verifier's reference assignment (`visual_verifier.py:187-193`, `generation_references.py:223, 690`) binds role and roster index per reference.

### 11.2 Assessment of the PM draft

| Draft element | Verdict | Reasoning and evidence |
|---|---|---|
| Per-entity role: subject identity / garment-attribute / object-accessory / scene-place / style | **Sound, but map it onto the existing enum instead of a second taxonomy.** | The five draft roles are transfer intents; the existing roles are evidence intents. Proposed mapping: subject identity → `identity_reference`; garment and accessory → `binding_standard` (exact design) or `component_evidence` (a part); scene-place → `context_reference` (verifier) plus `illustration` (editor, soft); style → `illustration`. Keep the editor allowlist as the authority on what may be sent. `hypothesis` for the mapping, `verified` for the enum. |
| Per-role preprocessing (subject crop vs whole scene with people masked) | **Sound in direction; the crop must be a curated artifact, not a runtime guess.** | P8 already proposes a curation-time subject box and masked text regions bound by derived-image hashes. Extend the record with: subject box (garment-only crop for worn/mannequin/flat-lay images), people-mask for scene images, and a `presentation` tag (`worn`, `garment_only`, `mannequin`, `scene`). Runtime derivation by SAM 3 or the VLM without approval re-opens the pixel-integrity and rights questions. Missing today: no field (`references.py:251`). `verified` gap. |
| Prompt binding text ("image k = garment for person A") | **Sound; N058 already specifies it.** | Add the person binding: "Dress the {person descriptor from the ledger binding} in image 1 in the garment from image k". The descriptor must be the ledger's verbatim binding excerpt (left person, red-haired girl) and never a reference index for a person, since persons in references never transfer. Missing: the compiler and a test that every emitted index maps to a sent reference. `verified` gap. |
| Verification method per role | **Partly sound; place verification is the weak point (see 11.3).** | Garment: crop-level VLM yes/no against the `binding_standard` crop (P15). Identity: not applicable in this set (named-person likeness is blocked by default, P12). Place: `context_reference` only, verdict `consistent_with` not `is`. Style: illustration, verifier reports `style_unverified` unless a measurable style criterion exists. |
| Variant clustering, one variant per generation | **Sound and necessary; cluster at curation, not at runtime.** | `variant_of` exists on records (`references.py:67`). Store the variant id on each asset (bánh bột lọc trần vs lá; skirt vs trousers for áo dài variants) and let retrieval return assets of one variant per keyword; when the prompt names no variant, pick the record's default variant and write it into the enhanced prompt so the verifier checks a single, stated variant. Mixing variants in one call is the hybrid risk the user describes; the KB prose (`pho_bo/infor.txt` lists three visual groups) already carries the clusters. `verified` for the data, `hypothesis` for the effect on hybrids. |
| Multi-pass generation when entities exceed the cap | **Sound for edits, not for generation on 8 GB; needs a measurement.** | Correction multi-pass exists (`reference_multipass.py`). For generation: pass 1 generates the scene and persons with the first k references; pass 2..n are reference edits adding the remaining entities with masks from SAM 3. Each extra pass costs one FLUX edit (about 58 s on 8 GB) plus verification, and preservation of the pass-1 result is only `semantic`. Entities should be ordered by verifiability and size (place and persons first, garments, then accessories). On 8 GB the reference edit route is unqualified (`reference_hard_limit: 0`), so this is Phase B at the earliest. `hypothesis`. |

### 11.3 The two user examples

**Place ("1 người đang ở Vịnh Hạ Long").** The Hạ Long record holds scene images (sea, karst, some from land). Role: `context_reference` for the verifier and at most one `illustration` for the editor. Placement of the person: the planner's ledger has no placement authority for a scene; the generation prompt should state a viewpoint ("standing on a boat deck", "on the shore") derived from the chosen reference's `presentation` tag, otherwise the model decides and the verifier cannot judge. People in references (the tourist on Cầu Vàng) must never transfer: `person_identity` is already in `STANDARD_PROHIBITED_TRANSFERS` (`references.py:271-288`), but that is declarative; the only mechanical guards are the curation-time people-mask (11.2) and the P17 tile-similarity check. Verifiability: "this is Hạ Long" cannot be attested by the VLM against a generic karst seascape (Phang Nga, Guilin look alike). The honest verdict is `scene_consistent_with_reference` (karst, water, boats, colour palette) plus `place_identity_unverified`; a pass on the intent "person at Hạ Long" should require only the consistency check, with the place identity reported as unverified. If the user wants `is Hạ Long` to be a pass condition, it needs a distinctive landmark in the reference set (Hòn Trống Mái) and a crop-level match of that landmark. `verified` for the guards, `hypothesis` for the verdict design.

**Outfit (áo dài, khăn đóng, uniforms).** References mix worn, garment-only and mannequin images. Curation-time `presentation` tag and subject crop decide the use: `garment_only` and `mannequin` crops go to the editor as `binding_standard`; `worn` images go to the verifier as `verification_only` and to the editor only as a garment crop with the face and background removed (SAM 3 garment mask, approved with the record). Face, pose and background transfer is stopped by three layers: the crop itself (no face pixels sent), the prompt rule (N058: "render the garment in image 1's viewpoint and lighting; take nothing else from image k"), and the P17 similarity check against the uncropped reference. The binding "image k = garment for person A" is the compiler sentence above with the ledger's person excerpt; for two persons with different outfits (III.b, V.c with `4_thieu_nien`), each person gets its own sentence and, when the editor cannot hold the binding in one call, its own pass with the per-person SAM 3 mask (P15). `hypothesis`: FLUX Klein with 2-3 garment crops has not been measured for cross-person leakage on this hardware.

**Multi-entity (garment + accessory + place; two persons with two outfits).** Role order for the cap: place illustration (0 or 1) → person-bound garments (1 per person) → accessories. With Klein's 4 and Qwen-Image-2.1's qualified 2, a "two persons, two outfits, one accessory, one place" prompt exceeds the cap on every route; the multi-pass plan is then mandatory, with entities not fitting the first pass added by masked reference edits. Entities with no reference at all are described in text only (N058 rule 2).

### 11.4 What is missing from the draft

1. A curation schema: `presentation` tag, subject box, people-mask, text-mask regions, `variant_id`, per-asset allowed roles, all approved with the record (extends P2 and P8).
2. The prompt compiler with an index-to-sent-reference invariant and a Hypothesis property test (decision 130 class: identity/binding).
3. A verifier verdict vocabulary that distinguishes `is` from `consistent_with` for places, and `unverified` for style.
4. A leakage test on the set's own images: generate with the Cầu Vàng tourist image as the place reference and check that no person from it appears (T7 extension to persons).
5. An explicit statement that the 8 GB FLUX edit route must be qualified with references (`reference_hard_limit` > 0) before any multi-pass or outfit-binding case can run on the laptop.

### 11.5 Measurements needed before design decisions

| Question | Measurement | Cost |
|---|---|---|
| Does a garment-only crop reduce face/background transfer versus the worn image? | 6 FLUX Klein edits on `4_thieu_nien` (crop vs worn, 3 seeds), judged by the user | about 10 min GPU |
| Can the VLM tell Hạ Long from a generic karst seascape? | 2B VLM on the 4 Hạ Long references plus 4 look-alike images (public domain) with the `consistent_with` prompt | CPU or 2 min GPU |
| Hybrid rate when variants are mixed | 4 generations of bánh bột lọc with mixed vs single-variant references | about 8 min GPU |
| Does Klein hold two person-garment bindings in one call? | 4 edits on `4_thieu_nien` with two garment crops and two person excerpts | about 8 min GPU |
| Reference-cap pressure on the set | count entities per case from the ledgers of the planner-only run (section 8, item 1c) | 0 GPU |

Findings added: F-25 (P1, `verified`) no curation schema for presentation, crop, mask and variant; F-26 (P1, `verified`) no prompt compiler, N058 unimplemented; F-27 (P2, `hypothesis`) place identity is not attestable by the VLM, verdict vocabulary needed; F-28 (P2, `verified`) 8 GB FLUX edit route carries `reference_hard_limit: 0`, so outfit binding and multi-pass are unqualified on the laptop; F-29 (P3, `hypothesis`) generation multi-pass cost on 8 GB.

## 12. PM corrections and user answers (2026-10-15, decision 351)

- **F-10 is partly wrong.** The user has already labelled the count set. The ignored local profiles `configs/**/r3-count-*-run.local.yaml` bind `set_sha256 8bdbd364...`. Fable read only the committed example profile, whose `set_sha256` is zero. Before the set run, re-check that each experiment local profile binds the qualified count report.
- **Haiku:** 40 per day plus a 200-call set counter (Q1).
- **Planner:** local first with Haiku escalation, and both trust rates reported (Q2).
- **Full-flow profile:** on a rented L40S first, H200 later (Q3).
- **T6 messy pairs:** derived by the PM (Q5).
- **Conflicts with user decisions:** F-21 (defer the embedding comparison and the two-model memory mode) and F-23 (the reference long-side limit None refuses the two largest KB images) were raised to the user.

## 10. Checks performed and not run

- Read and cross-checked: all files and lines cited above at HEAD `b3d6fb7d`; image sizes via PIL in the project `.venv` (`-I`); three edit sources viewed.
- `not_run`: tests, GPU runs, paid calls, web research (no external claim was needed beyond the survey's cited sources), `recall.py` (budget spent on source verification; no settled point contradicted by this review was found in STATUS or the decisions index).
- Scratch: no temp files created outside this report.
