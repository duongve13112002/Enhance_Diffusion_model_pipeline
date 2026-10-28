# Implementation Roadmap and Planning Contract

Live plan (updated 2026-10-09 from the register, gap G-02). The approved Sprint 1-6 specifications, the R1 production-reachability remediation and every R2 work-package plan are archived verbatim in [archive/IMPLEMENTATION_PLAN_THROUGH_R2.md](archive/IMPLEMENTATION_PLAN_THROUGH_R2.md); read it for the original sprint contracts and R2 task plans (anchors of old links resolve there). Per-task plans live in the task files under `tasks/`. Status: [STATUS.md](STATUS.md); snapshot: [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). Rules for this file: CLAUDE.md section 3 (modules, interfaces, configuration, failure handling, tests, docs, risks, steps).

## Delivered (summary)

- **Sprints 1-6:** foundation and contracts; local Qwen vision audit service; SAM 3 segmentation and edit-support service; dual editors, verification and executable correction slice; trusted requirement ledger and editor quality recovery; production knowledge and retrieval.
- **R1:** production-reachability remediation, Gemini planner budgeted live work, private FLUX reference evidence, cross-platform CI closure.
- **R2:** editor runtime pins, FLUX.2 Klein and Qwen-Image-2.1 routes, external Images Edit routes, `deterministic_composite`, independent service deployment, reviewed-ledger admission, missing-object placement and reviewed placement execution, WP8 evaluation, B3 cluster smoke, CI hardening. R2 closed 2026-10-08 (STATUS "R2 close-out"); `.gitignore` F5 lands with the R3 batch push.

## R3 plan (active)

Requirements: [REQUIREMENTS.md](REQUIREMENTS.md) (R-IDs; decisions through 277). Every item runs on its own worktree branch and merges into the batch branch `r3-batch-20261011` after its required review (high-risk: two reviewers); R3 code reaches `main` once, at the batch merge pre-approved by decision 260 (branch CI green and GPU batch done; R-152, R-173).

### Merged into the R3 batch branch (formerly `r3-integration`)

R3-P bounded drift, A1 prompt compiler, A2 auto-retrieval route, A3 orchestration, E1-E3 EmbeddingGemma 2, R3-STORE-1, WeeLLM bump, R3-PREC precision (R-117), R3-DINO service (R-078, R-079). Their acceptance records are in the `tasks/R3_*` task files.

### Open items

| Item | Requirements | Scope | Acceptance essentials |
|---|---|---|---|
| R3-INTEGRATION residuals | R-095, R-170 | Claude ledger through the SQLite driver chokepoint; R2 authorization re-pin and stale `qwen-local` refusal; A3 cancellation label F1 and parent-lease test N1; closed YAML parser inventory; conftest guard refusing `faulthandler_timeout` | Sol + Claude review; 16 native-root nodes run by the PM at code freeze |
| R3-SEMANTIC-DEFAULT | R-058, 153b | `policy.preservation_mode: semantic` default, `pixel_exact` selectable | Sol + Claude review |
| R3-A3-MULTIPASS | R-031..R-035 | Optional multi-pass reference editing; unverified pass halts; semantic default, composite rule only with `deterministic_composite`; shared extra-VLM budget | Sol + Claude review |
| R3-FLUX2-GEN | R-002, R-003, R-005, R-022, R-164 | FLUX.2 Klein Images Generations beside Images Edit in one service; generation backend selectable (FLUX.2, Qwen-Image-2.1) | Review, then 8 GB GPU qualification in small batches (R-175) before any capability is advertised (R-004) |
| R3-NATIVE-ONLY | R-024, R-025, R-172 | Qwen-Image-2.1 and FLUX.2 Klein routes `native_only`; drift in report mode until calibration; composite selectable; SDXL composite; mixed strategies in one ordered chain | Pre-mortem (Gemini) running; after R3-SEMANTIC-DEFAULT |
| R3-FLUX-REFS | R-029 | FLUX.2 Klein references (2-3 at 1024) qualified on dev | GPU, after R3-FLUX2-GEN |
| R3-E2E collector | R-009, R-114, R-115, R-161, R-174, R-176 | 60 prompts; FLUX.2 Klein generation profile; up to 300 open-licence references (<=600 MB, official APIs, quarantined); Haiku validates about 50; hard cases chosen for pipeline tests | Review before download; the user reviews the rest |
| R3-AUTO-MODE | R-070..R-075, R-160, R-163 | Automatic mode ON by default; every blocking human gate mapped (note N075); unverifiable or ADD results end `completed_unverified` | High-risk review; false-pass target R-075 measured in R3-E2E |
| R3-ADD-REVIEW-PAGE | R-163 | Simple HTML page for the user to verify ADD results | After R3-AUTO-MODE |
| R3-VERIFIER-SELECT | R-076, R-077, R-162 | Verifier selection and independence; Qwen production verifier; 198a bound reported honestly | Pre-mortem done; high-risk review |
| R3-GEN-CORRECT | R-006, R-008, R-165 | One request: optional VLM prompt enhancement, generation, then automatic correction against the original prompt (note N077) | After R3-FLUX2-GEN and R3-AUTO-MODE |
| R3-VLM-SELECT | R-090 | VLM family, model and artifacts selectable by validated configuration | Planned |
| R3-PRES-REPORT | R-059, R-060 | Per-route preservation `off`/`report`/`gate`; perception-oriented metric, pre-registered; small bad-case label round | Gate only after calibration |
| R3-H200-PROFILE | R-030, R-111, R-132, R-134, R-167, R-169 | H200 profile: Qwen-Image-2.1 and FLUX.2 4B/9B routes for generation and editing, selectable VLMs, reference limit about 10, multi-GPU dispatch (notes N076, N078) | CPU part now; live qualification on the H200 |
| A4/A5 calibration | R-057 | Threshold calibration, live qualification, ADD synthesis on/off, `on_vlm_mismatch` versus `always` | After the batch merge (GPU) |
| R3-ADD-OPTIONS (code, before Vast) | R-193..R-195, R-235, R-050, R-248 | Optional modes, defaults unchanged: placement re-plan on the fallback editor (287a); editor-placed ADD for instruction-capable editors, VLM reads and verifies, no mask (289a); FLUX editor reference bound as a validated config value (documented 4; N086 proposal 2); VLM judgement as an alternative to the correction-side negation word list (N086 proposal 4) | High-risk review (false-pass exposure); every option has a non-default override test |
| R3-COUNT-FIX (decision 295, after R3-ADD-OPTIONS) | R-050, R-073, R-195, R-246, R-218 | F1 count observation (integer, exact/at-least/at-most, direction, delta); F2 automatic REMOVE-k of surplus with bounded automatic plural approval; F4 final-count attestation after ADD via F1; F3 count-only reseed or next candidate, config option default off ([N087](../docs/note/N087-count-surplus-deficit-support.md)) | High-risk (authorization of automatic removal, false-pass exposure): Gemini pre-mortem, Opus implementer, Opus + Gemini review; F5 in R3-VAST-EXPERIMENTS |
| R3-VAST-EXPERIMENTS (decision 290) | R-075, R-218, R-249, R-250 | Pre-registered A/B on Vast (thresholds fixed before the run, as N082): 287a default vs re-plan; 289a VLM placement vs editor-placed; FLUX references N=1..4 and Qwen N=2,4,10; REF-VERIFY on vs off (cost, good-reference drop, added seconds); negation word list vs VLM on a multilingual slice. Metrics: user-judged usable rate, false passes with the one-sided 95 % Clopper-Pearson bound, exact count n=1..5, exterior change (report only), p50/p95 vs 40 s ([N086](../docs/note/N086-model-capability-vs-guardrails.md)) | A default changes only with the user's approval after the report; N086 proposal 5 (Gemini 2-3 references) not approved |
| R3-E2E run and report | R-075, R-096, R-111..R-113, R-258..R-261 | 8 GB first, user-judged intent-first target R-261 (decision 344) on the requirement-experiment set plus the GPU-round set, Qwen versus Gemini planner (<=40 calls); H200 separately | Shortfalls proven in writing; gates never relaxed |

## Delivery order

1. Review and merge the running lines into the batch branch.
2. 8 GB FLUX.2 GPU qualification (small batches, one model, cool-down); collector delta, reviewed download, Haiku about 50.
3. R3-NATIVE-ONLY, R3-AUTO-MODE, R3-ADD-REVIEW-PAGE, R3-VERIFIER-SELECT, R3-GEN-CORRECT, R3-H200-PROFILE CPU part, R3-VLM-SELECT, R3-PRES-REPORT.
4. Code freeze: local full suite once, native-root nodes, push the batch branch, CI loop to green (259, 260, 269, 277), then the pre-approved merge into `main` (260); fix or revert on the batch branch before the merge.
5. GPU requalification batch (one heavy model at a time), A4/A5, then R3-E2E on 8 GB and the user's labels; H200 qualification separately.
